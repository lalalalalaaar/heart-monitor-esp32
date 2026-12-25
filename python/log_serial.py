"""
ESP32-ийн серийн өгөгдлийг CSV-д хадгалаад, хүсвэл үр дүнг (MAX30102 BPM, ЭКГ BPM) Excel-д АВТОМАТААР нэмнэ.

Зөвхөн CSV хадгалах:
    python log_serial.py --port COM6 --seconds 60 --label amarch --out amarch_01.csv

CSV хадгалаад, үр дүнг харуулж, асуусны дараа Excel-д нэмэх:
    python log_serial.py --port COM6 --label amarch --excel bpm_measurements.xlsx --ref 84
    python log_serial.py --port COM6 --label dasgal --excel bpm_measurements.xlsx --ref 112

--label  : amarch (амарч байхад) эсвэл dasgal (дасгалын дараа). Excel-ийн "Нөхцөл" үүнээс гарна.
--out    : өгөхгүй бол data/<label>_<огноо_цаг>.csv нэрээр хадгална.
--ref    : лавлагаа BPM (ухаалаг цаг, гараар тоолсон). Байхгүй бол орхино.
--yes    : асуулгүй шууд Excel-д нэмнэ (анхдагчаар эхлээд асууна).
--no-raw : Excel-д 60 секундийн түүхий өгөгдлийн хуудас нэмэхгүй (зөвхөн нэг мөр).
Excel-ийг ХААСАН байх ёстой. Эхлээд .bak нөөц хуулбар үүснэ.
Port: Windows дээр COM6 гэх мэт. Serial Monitor-ыг ХААСАН байх ёстой.
"""
import argparse
import csv
import datetime
import os
import time
import types
import numpy as np
import pandas as pd
import openpyxl
import shutil
from scipy.signal import butter, filtfilt, find_peaks

COND = {"amarch": "Амарч байхад", "dasgal": "Дасгалын дараа"}
FIRST, LAST = 6, 35


def ecg_bpm(d):
    t = (d["millis"].to_numpy() - d["millis"].iloc[0]) / 1000.0
    fs = 1.0 / np.median(np.diff(t))
    ecg = d["ecg"].to_numpy().astype(float)
    valid = ecg != 2048
    if valid.sum() < 100:
        return None, 0
    nyq = fs / 2
    b, a = butter(3, [0.5 / nyq, min(40.0, nyq * 0.9) / nyq], btype="band")
    filt = filtfilt(b, a, ecg - ecg[valid].mean())
    hi, lo = np.percentile(filt[valid], 99.5), np.percentile(filt[valid], 0.5)
    if abs(lo) > abs(hi):
        filt, hi = -filt, -lo
    peaks, _ = find_peaks(filt, height=0.4 * hi, distance=int(0.3 * fs), prominence=0.3 * hi)
    peaks = np.array([p for p in peaks if valid[p]])
    if len(peaks) < 3:
        return None, len(peaks)
    rr = np.diff(t[peaks])
    rr = rr[(rr > 0.3) & (rr < 2.0)]
    med = np.median(rr)
    rr = rr[(rr > 0.6 * med) & (rr < 1.6 * med)]  # алдагдсан дээжээс үүссэн сэжигтэйг хасна
    return float(np.median(60.0 / rr)), len(peaks)


def ppg_offline(t, ir, thr=20000):
    """MAX30102-ийн 'ir' дохиог Python-оор боловсруулж цохилт тоолно (ESP32-ийн бодит цагийн алгоритмаас найдвартай).
    Буцаах: (оргилын хугацаа, оргил хоорондын BPM) эсвэл (None, None) хэрэв хуруу тавиагүй/дохио муу бол."""
    ir = np.asarray(ir, dtype=float)
    if ir.mean() < thr:
        return None, None
    fs = 1.0 / np.median(np.diff(t))
    tg = np.arange(0, t[-1], 1.0 / fs)            # алдагдсан дээжийг нөхөж жигд сүлжээнд оруулна
    x = np.interp(tg, t, ir)
    b, a = butter(2, [0.6 / (fs / 2), 4.0 / (fs / 2)], btype="band")
    x = filtfilt(b, a, x)
    best = None
    for sgn in (1, -1):                            # дохионы чиглэл тодорхойгүй тул хоёуланг нь туршина
        y = sgn * x
        pk, _ = find_peaks(y, distance=int(0.30 * fs), prominence=0.4 * np.std(y))
        if len(pk) < 5:
            continue
        rr = np.diff(tg[pk])
        ok = (rr > 0.3) & (rr < 1.5)
        if ok.sum() < 4:
            continue
        score = np.median(np.abs(rr[ok] - np.median(rr[ok]))) / np.median(rr[ok])
        if best is None or score < best[0]:
            best = (score, pk)
    if best is None:
        return None, None
    pk = best[1]
    tp = tg[pk]
    bpm = 60.0 / np.diff(tp)
    keep = (bpm > 30) & (bpm < 200)
    return tp[1:][keep], bpm[keep]


def ppg_bpm(d, skip_s=10):
    """MAX30102 BPM: 'ir' баганаас Python-оор бодсон медиан (эхний skip_s секундгүй)."""
    t = (d["millis"].to_numpy() - d["millis"].iloc[0]) / 1000.0
    tp, bpm = ppg_offline(t, d["ir"].to_numpy())
    if tp is None:
        return None
    m = tp >= skip_s
    return float(np.median(bpm[m])) if m.sum() >= 5 else None


def add_to_excel(a):
    """a: .excel .csv .cond .date .ref .note .no_raw"""
    import numpy as np, pandas as pd, openpyxl, datetime, shutil
    d = pd.read_csv(a.csv).dropna(subset=["millis", "ecg"]).reset_index(drop=True)
    e_bpm, n_peaks = ecg_bpm(d)
    p_bpm = ppg_bpm(d)
    dt = np.diff(d["millis"].to_numpy() / 1000.0)
    fs = 1.0 / np.median(dt)
    lost = int(np.sum(np.round(dt[dt > 1.5 / fs] * fs) - 1))
    lost_pct = 100 * lost / (len(d) + lost)

    shutil.copy(a.excel, a.excel + ".bak")
    wb = openpyxl.load_workbook(a.excel)
    ws, sm = wb["Хэмжилт"], wb["Дүн"]

    row = next((r for r in range(FIRST, LAST + 1)
                if all(ws.cell(r, c).value is None for c in (2, 3, 4, 5, 9))), None)
    if row is None:
        raise SystemExit("Хэмжилтийн хуудас дүүрсэн (6–35 мөр).")

    stem = os.path.splitext(os.path.basename(a.csv))[0]
    raw_name = ("Түүхий_" + stem)[:31]
    k = 2
    while raw_name in wb.sheetnames:
        raw_name = (("Түүхий_" + stem)[:28] + f"_{k}")
        k += 1

    ws.cell(row, 2).value = datetime.datetime.fromisoformat(a.date)
    ws.cell(row, 2).number_format = "yyyy-mm-dd"
    ws.cell(row, 3).value = a.cond
    if p_bpm is not None:
        ws.cell(row, 4).value = round(p_bpm)
    if a.ref is not None:
        ws.cell(row, 5).value = a.ref
    if e_bpm is not None:
        ws.cell(row, 9).value = round(e_bpm, 1)
    ws.cell(row, 10).value = (f"{a.note} | файл: {os.path.basename(a.csv)} | алдагдсан дээж {lost_pct:.1f}% "
                              f"{'' if a.no_raw else '| хуудас: ' + raw_name}").strip(" |")

    if not a.no_raw:
        raw = wb.create_sheet(raw_name)
        raw.append(["millis", "ecg", "ir", "bpm"])
        for rec in d[["millis", "ecg", "ir", "bpm"]].itertuples(index=False):
            raw.append([int(rec[0]), int(rec[1]), int(rec[2]), int(rec[3])])
        raw.freeze_panes = "A2"

    wb.save(a.excel)
    print(f"Нэмлээ: мөр {row} ('Хэмжилт')" + ("" if a.no_raw else f", хуудас '{raw_name}' ({len(d)} мөр)"))
    print(f"  MAX30102 (медиан, эхний 10 с-гүй): {p_bpm}")
    print(f"  ЭКГ-ээс (медиан): {e_bpm if e_bpm is None else round(e_bpm, 1)}  (R оргил {n_peaks})")
    print(f"  Алдагдсан дээж: {lost_pct:.1f}%")
    if a.ref is None:
        print("  Лавлагаа (E багана) хоосон: Excel-д гараар бичиж болно.")




def record(port, baud, seconds, label, out):
    import serial  # pip install pyserial
    ser = serial.Serial(port, baud, timeout=1)
    time.sleep(2)  # ESP32 дахин асахыг хүлээнэ
    ser.reset_input_buffer()
    n = 0
    t0 = time.time()
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["millis", "ecg", "ir", "bpm", "label"])
        print(f"Бичиж байна: {out} ({seconds} секунд). Зогсоох: Ctrl+C")
        try:
            while time.time() - t0 < seconds:
                line = ser.readline().decode("utf-8", errors="ignore").strip()
                parts = line.split(",")
                if len(parts) != 4:
                    continue  # гарчиг эсвэл эвдэрсэн мөр
                try:
                    vals = [int(float(x)) for x in parts]
                except ValueError:
                    continue
                w.writerow(vals + [label])
                n += 1
        except KeyboardInterrupt:
            print("Гараар зогсоов.")
    ser.close()
    print(f"Дууслаа: {n} мөр хадгаллаа -> {out}")
    return n


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", required=True)
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--seconds", type=int, default=60)
    p.add_argument("--label", default="amarch", help="amarch / dasgal")
    p.add_argument("--out", default=None)
    p.add_argument("--excel", default=None, help="bpm_measurements.xlsx (өгвөл үр дүнг нэмнэ)")
    p.add_argument("--ref", type=float, default=None)
    p.add_argument("--note", default="")
    p.add_argument("--no-raw", action="store_true")
    p.add_argument("--yes", action="store_true", help="Асуулгүй шууд Excel-д нэм")
    a = p.parse_args()

    out = a.out
    if out is None:
        os.makedirs("data", exist_ok=True)
        out = os.path.join("data", f"{a.label}_{datetime.datetime.now():%Y%m%d_%H%M}.csv")
    n = record(a.port, a.baud, a.seconds, a.label, out)

    if a.excel:
        if n < a.seconds * 200:
            raise SystemExit(f"Бичлэг дутуу ({n} мөр, ≈{a.seconds * 250} байх ёстой). "
                             f"Excel-д нэмсэнгүй. Файл: {out}. Холболтыг шалгаад дахин бич.")
        d = pd.read_csv(out).dropna(subset=["millis", "ecg"]).reset_index(drop=True)
        e_bpm, n_peaks = ecg_bpm(d)
        p_bpm = ppg_bpm(d)
        cond = COND.get(a.label, a.label)
        print("\n--- Бичлэгийн үр дүн ---")
        print(f"  Нөхцөл:                 {cond}")
        print(f"  MAX30102 BPM (медиан):  {p_bpm}")
        print(f"  ЭКГ BPM (медиан):       {None if e_bpm is None else round(e_bpm, 1)}  (R оргил {n_peaks})")
        ref = a.ref
        if not a.yes:
            if ref is None:
                while True:
                    s = input("Лавлагаа BPM (ухаалаг цаг, гараар тоолсон) бичнэ үү. Байхгүй бол Enter: ").strip()
                    if not s:
                        break
                    try:
                        ref = float(s.replace(",", "."))
                        break
                    except ValueError:
                        print("  Зөвхөн тоо бичнэ үү (жишээ нь 84), эсвэл Enter дарна уу.")
            ans = input(f"'{a.excel}'-д нэмэх үү? (y = тийм, n = үгүй): ").strip().lower()
            if ans not in ("y", "yes", "т", "тийм"):
                print(f"Excel-д нэмсэнгүй. CSV хадгалагдсан: {out}")
                return
        add_to_excel(types.SimpleNamespace(
            excel=a.excel, csv=out, cond=cond,
            date=datetime.date.today().isoformat(), ref=ref, note=a.note, no_raw=a.no_raw))


if __name__ == "__main__":
    main()
