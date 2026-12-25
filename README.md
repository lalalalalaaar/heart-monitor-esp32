# heart-monitor-esp32

# ESP32 Heart Monitor (PPG + ECG)

A low-cost heart rate monitor built on an ESP32 that measures pulse optically (MAX30102, PPG) and electrically (AD8232, ECG) at the same time. Made as a personal project in preparation for studying Biomedical Engineering.

This is a learning project, not a medical device.

## Hardware

- ESP32-WROOM-32 (38-pin)
- MAX30102 pulse sensor (I2C: SDA GPIO26, SCL GPIO27)
- AD8232 ECG module (OUTPUT GPIO34, LO+ GPIO32, LO- GPIO33)
- SSD1306 OLED, 128x64 (I2C, 0x3C)
- 3 ECG electrodes (RA, LA, RL), breadboard, jumper wires
- Power: power bank only while electrodes are on the body (never USB from a mains-powered computer)

## Repository

| Folder | Content |
| --- | --- |
| `firmware/` | ESP32 firmware (`pulse_ecg_monitor_v5_bt.ino`): ECG sampled at 250 Hz, streamed over USB serial and Bluetooth ("PulseECG") as CSV `millis,ecg,ir,bpm` |
| `python/` | `log_serial.py` records 60 s and logs to Excel; `analyze.py` filters signals, detects peaks, and makes statistics and graphs |
| `data/` | `bpm_measurements.xlsx` and the raw CSV of each 60 s recording |
| `results/` | Statistics and graphs for rest and after-exercise recordings |
| `images/` | Build and experiment photos |

## How it works

1. The ESP32 reads both sensors and streams raw data to the computer.
2. `log_serial.py` records 60 seconds, asks for the reference heart rate, and writes a row plus the raw data into the Excel file.
3. `analyze.py` band-pass filters the signals (ECG 0.5-40 Hz, PPG 0.6-4 Hz), detects peaks, converts R-R intervals to BPM, and compares the results.

The MAX30102 BPM is computed offline from the raw infrared signal, because the real-time beat detector on the ESP32 was unreliable.

## Results (preliminary, 6 recordings of 60 s: 3 at rest, 3 after exercise)

| Comparison | n | MAE (BPM) | MAPE | r |
| --- | --- | --- | --- | --- |
| MAX30102 vs ECG | 6 | 2.0 | 2.1% | 0.99 |
| MAX30102 vs Apple Watch | 5 | 2.8 | 2.9% | 0.989 |
| ECG vs Apple Watch | 5 | 3.2 | 3.3% | 0.968 |

Limitations: one subject, six recordings, and a consumer smartwatch as the reference. One reference value is missing and one recording (3) shows a likely timing mismatch with the reference.

## Usage

```
pip install pandas numpy scipy openpyxl matplotlib pyserial
python log_serial.py --port COM6 --label amarch --excel bpm_measurements.xlsx
python analyze.py --excel bpm_measurements.xlsx --ecg data/amarch_20261223_1945.csv --out results_amarch
```

Check the COM port with `python -m serial.tools.list_ports`.

## Author

O. Erdenebulgan, Khan Mongol School, Mongolia
