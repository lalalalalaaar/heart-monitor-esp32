/*
  Pulse + ECG Monitor
  Board : ESP32-WROOM-32 (38-pin)
  Sensors: MAX30102 (pulse, I2C), AD8232 (ECG, analog), SSD1306 OLED (I2C)

  Libraries to install (Arduino IDE > Library Manager):
    - SparkFun MAX3010x Pulse and Proximity Sensor Library
    - Adafruit SSD1306
    - Adafruit GFX Library

  Wiring:
    MAX30102 : VIN->3V3  GND->GND  SDA->GPIO26  SCL->GPIO27
    OLED     : VCC->3V3  GND->GND  SDA->GPIO26  SCL->GPIO27
    AD8232   : 3.3V->3V3 GND->GND  OUTPUT->GPIO34  LO+->GPIO32  LO-->GPIO33

  Serial output (115200 baud): millis,ecg,ir,bpm  (CSV, for plotting in Python/Excel)
  v5: sender wakes only for >=200-byte batches (v4 sent ~1 line per call and was too slow).
  v4: samples go through a 16 KB ring buffer and are sent in chunks (no lost samples over Bluetooth).
  v3: also streams the CSV over Bluetooth (name PulseECG). Tools > Partition Scheme > Huge APP.
  v2: ECG sampled at exact 250 Hz in a separate task (core 0); OLED/MAX30102 run in loop().

  NOT a medical device. For learning and demonstration only.
*/

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "MAX30105.h"
#include "heartRate.h"
#include "BluetoothSerial.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"
BluetoothSerial SerialBT;
StreamBufferHandle_t outBuf;   // ring buffer: sampling never waits for Bluetooth/USB   // classic Bluetooth serial (SPP), device name "PulseECG"

// ---------- Pins ----------
const int ECG_PIN      = 34;  // AD8232 OUTPUT (ADC1, input only)
const int LO_PLUS_PIN  = 32;  // AD8232 LO+
const int LO_MINUS_PIN = 33;  // AD8232 LO-

// ---------- OLED ----------
#define SCREEN_W 128
#define SCREEN_H 64
Adafruit_SSD1306 display(SCREEN_W, SCREEN_H, &Wire, -1);

// ---------- MAX30102 ----------
MAX30105 particleSensor;
volatile long irShared = 0;   // shared with the ECG task for CSV output
const long FINGER_THRESHOLD = 50000;  // IR below this = no finger
const byte RATE_SIZE = 4;             // average over last 4 beats
byte  rates[RATE_SIZE];
byte  rateSpot = 0;
long  lastBeat = 0;
volatile int bpmAvg = 0;
float bpmInst  = 0;

// ---------- ECG buffer ----------
volatile int ecgBuf[SCREEN_W];
volatile int ecgIdx = 0;

// ---------- Timing ----------
const unsigned long ECG_INTERVAL_MS  = 4;   // 250 Hz ECG sampling
const unsigned long DRAW_INTERVAL_MS = 50;  // ~20 fps display
const int DISPLAY_DECIM = 4;   // OLED shows every 4th sample: 128 px = ~2 s of ECG (1 = 0.5 s, 8 = 4 s)
unsigned long lastDraw = 0;

// ---------- ECG task: exact 250 Hz sampling on core 0 (not blocked by the OLED) ----------
void ecgTask(void*) {
  TickType_t last = xTaskGetTickCount();
  for (;;) {
    vTaskDelayUntil(&last, pdMS_TO_TICKS(ECG_INTERVAL_MS));
    bool leadsOff = digitalRead(LO_PLUS_PIN) == HIGH || digitalRead(LO_MINUS_PIN) == HIGH;
    int ecg = leadsOff ? 2048 : analogRead(ECG_PIN);

    static int decimCount = 0;
    if (++decimCount >= DISPLAY_DECIM) {   // slow down the OLED sweep only; CSV stays 250 Hz
      decimCount = 0;
      ecgBuf[ecgIdx] = ecg;
      ecgIdx = (ecgIdx + 1) % SCREEN_W;
    }

    char line[48];
    snprintf(line, sizeof(line), "%lu,%d,%ld,%d\n", millis(), ecg, (long)irShared, (int)bpmAvg);
    xStreamBufferSend(outBuf, line, strlen(line), 0);   // non-blocking; Bluetooth/USB sent by sendTask
  }
}

// ---------- Sender task: drains the ring buffer to USB and Bluetooth in chunks ----------
void sendTask(void*) {
  uint8_t chunk[240];
  for (;;) {
    size_t n = xStreamBufferReceive(outBuf, chunk, sizeof(chunk), pdMS_TO_TICKS(40));
    if (n == 0) continue;
    Serial.write(chunk, n);
    if (SerialBT.hasClient()) SerialBT.write(chunk, n);
  }
}

void setup() {
  Serial.begin(115200);
  SerialBT.begin("PulseECG");   // pair this name in Windows / phone
  Wire.begin(26, 27);  // SDA = GPIO26, SCL = GPIO27
  Wire.setClock(400000);

  pinMode(LO_PLUS_PIN, INPUT);
  pinMode(LO_MINUS_PIN, INPUT);
  analogReadResolution(12);

  if (!display.begin(SSD1306_SWITCHCAPVCC, 0x3C)) {
    Serial.println("OLED not found (check wiring / address 0x3C)");
    while (true) delay(1000);
  }
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);
  display.setTextSize(1);
  display.setCursor(0, 0);
  display.println("Pulse + ECG Monitor");
  display.display();

  if (!particleSensor.begin(Wire, I2C_SPEED_FAST)) {
    Serial.println("MAX30102 not found (check wiring)");
    display.println("MAX30102 not found");
    display.display();
    while (true) delay(1000);
  }
  particleSensor.setup();                    // default settings
  particleSensor.setPulseAmplitudeRed(0x0A); // low red = "sensor on" indicator
  particleSensor.setPulseAmplitudeGreen(0);  // green off

  for (int i = 0; i < SCREEN_W; i++) ecgBuf[i] = 2048;
  Serial.println("millis,ecg,ir,bpm");
  outBuf = xStreamBufferCreate(16384, 200);   // wake the sender only when >=200 bytes (about 9 lines) are waiting
  xTaskCreatePinnedToCore(sendTask, "send", 4096, nullptr, 1, nullptr, 0);
  xTaskCreatePinnedToCore(ecgTask, "ecg", 4096, nullptr, 2, nullptr, 0);
}

void loop() {
  unsigned long now = millis();

  // ---- Pulse (MAX30102): poll as fast as possible for reliable beat detection ----
  long ir = particleSensor.getIR();
  irShared = ir;
  bool finger = ir > FINGER_THRESHOLD;

  if (finger) {
    if (checkForBeat(ir)) {
      long delta = now - lastBeat;
      lastBeat = now;
      bpmInst = 60.0 / (delta / 1000.0);
      if (bpmInst > 20 && bpmInst < 255) {
        rates[rateSpot++] = (byte)bpmInst;
        rateSpot %= RATE_SIZE;
        int sum = 0;
        for (byte i = 0; i < RATE_SIZE; i++) sum += rates[i];
        bpmAvg = sum / RATE_SIZE;
      }
    }
  } else {
    bpmAvg = 0;
    bpmInst = 0;
    for (byte i = 0; i < RATE_SIZE; i++) rates[i] = 0;
  }

  // ---- Display ----
  if (now - lastDraw >= DRAW_INTERVAL_MS) {
    lastDraw = now;
    drawScreen(finger);
  }
}

void drawScreen(bool finger) {
  display.clearDisplay();

  // Top line: BPM
  display.setTextSize(1);
  display.setCursor(0, 0);
  display.print("BPM:");
  display.setTextSize(2);
  display.setCursor(30, 0);
  if (finger && bpmAvg > 0) display.print(bpmAvg);
  else if (finger)          display.print("...");
  else                      display.print("--");

  // Lead status (right side)
  display.setTextSize(1);
  display.setCursor(86, 0);
  bool leadsOff = digitalRead(LO_PLUS_PIN) == HIGH || digitalRead(LO_MINUS_PIN) == HIGH;
  display.print(leadsOff ? "ECG:off" : "ECG:ok");
  display.setCursor(86, 8);
  display.print(finger ? "Finger" : "No fng");

  // ECG waveform in lower area (y = 20..63)
  int mn = 4095, mx = 0;
  for (int i = 0; i < SCREEN_W; i++) {
    if (ecgBuf[i] < mn) mn = ecgBuf[i];
    if (ecgBuf[i] > mx) mx = ecgBuf[i];
  }
  if (mx - mn < 200) { mn -= 100; mx += 100; }  // avoid over-amplifying noise

  int prevY = -1;
  for (int x = 0; x < SCREEN_W; x++) {
    int idx = (ecgIdx + x) % SCREEN_W;  // oldest sample on the left
    int y = map(ecgBuf[idx], mn, mx, 63, 22);
    if (prevY >= 0) display.drawLine(x - 1, prevY, x, y, SSD1306_WHITE);
    prevY = y;
  }

  display.display();
}
