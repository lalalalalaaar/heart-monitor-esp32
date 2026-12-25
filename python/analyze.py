"""
Хэмжилтийн дүн шинжилгээ: статистик тооцоо + график.

Суулгах:
    pip install pandas matplotlib scipy openpyxl

1) Excel-ийн хэмжилт (MAX30102 ба лавлагаа):
    python analyze.py --excel bpm_measurements.xlsx --out results

2) ЭКГ бичлэг (log_serial.py-ийн CSV) нэмж харьцуулах:
    python analyze.py --excel bpm_measurements.xlsx --ecg amarch_01.csv --out results

Excel-д ЗӨВХӨН бодит хэмжилтээ бөглө. "Жишээ" мөр автоматаар алгасагдана.
Гаралт (--out хавтсанд): summary.txt, график PNG файлууд.
"""
import argparse
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.signal import butter, filtfilt, find_peaks

plt.rcParams["font.family"] = "DejaVu Sans"  # кирилл дэмждэг
plt.rcParams["figure.dpi"] = 150


# ---------------------------------------------------------------- Excel хэсэг
def load_excel(path):
    df = pd.read_excel(path, sheet_name="Хэмжилт", header=None, skiprows=4,
                       usecols=[0, 1, 2, 3, 4, 8])
    df.columns = ["no", "date", "cond", "dev", "ref", "ecg_bpm"]
    df = df[df["no"].astype(str).str.strip() != "Жишээ"]  # жишээ мөрийг хасна
    df["dev"] = pd.to_numeric(df["dev"], errors="coerce")
    df["ref"] = pd.to_numeric(df["ref"], errors="coerce")
    df["ecg_bpm"] = pd.to_numeric(df["ecg_bpm"], errors="coerce")
    df = df.dropna(subset=["dev", "ref"]).reset_index(drop=True)
    df["cond"] = df["cond"].fillna("Бусад").astype(str)
    df["diff"] = df["dev"] - df["ref"]
    df["abs"] = df["diff"].abs()
    df["pct"] = df["abs"] / df["ref"] * 100
    return df


def stats(d):
    n = len(d)
    out = {"n": n}
    if n == 0:
        return out
    out["bias"] = d["diff"].mean()
    out["sd"] = d["diff"].std(ddof=1) if n > 1 else float("nan")
    out["mae"] = d["abs"].mean()
    out["mape"] = d["pct"].mean()
    out["rmse"] = float(np.sqrt((d["diff"] ** 2).mean()))
    out["max_abs"] = d["abs"].max()
    out["r"] = d["dev"].corr(d["ref"]) if n > 2 else float("nan")
    if n > 1:
        out["loa_low"] = out["bias"] - 1.96 * out["sd"]
        out["loa_high"] = out["bias"] + 1.96 * out["sd"]
    return out


def fmt_stats(name, s):
    if s["n"] == 0:
        return f"{name}: хэмжилт алга\n"
    lines = [f"{name}  (n = {s['n']})",
             f"  Дундаж зөрүү (чиглэлтэй): {s['bias']:+.2f} BPM",
             f"  Дундаж абсолют зөрүү (MAE): {s['mae']:.2f} BPM",
             f"  Дундаж алдаа (MAPE): {s['mape']:.2f} %",
             f"  RMSE: {s['rmse']:.2f} BPM",
             f"  Хамгийн их абсолют зөрүү: {s['max_abs']:.1f} BPM"]
    if "sd" in s and not np.isnan(s["sd"]):
        lines.append(f"  Зөрүүний стандарт хазайлт: {s['sd']:.2f} BPM")
        lines.append(f"  Bland-Altman 95% хязгаар: {s['loa_low']:+.1f} .. {s['loa_high']:+.1f} BPM")
    if not np.isnan(s.get("r", float("nan"))):
        lines.append(f"  Корреляци (r): {s['r']:.3f}")
    return "\n".join(lines) + "\n"


def plot_excel(df, out):
    conds = list(dict.fromkeys(df["cond"]))
    colors = plt.cm.tab10(np.arange(len(conds)))

    # 1) Тархалт: төхөөрөмж ба лавлагаа
    fig, ax = plt.subplots(figsize=(5, 5))
    lo = min(df["dev"].min(), df["ref"].min()) - 5
    hi = max(df["dev"].max(), df["ref"].max()) + 5
    ax.plot([lo, hi], [lo, hi], "k--", lw=1, label="Төгс таарал (y = x)")
    for c, col in zip(conds, colors):
        m = df["cond"] == c
        ax.scatter(df.loc[m, "ref"], df.loc[m, "dev"], color=col, label=c, s=40)
    ax.set_xlabel("Лавлагаа (BPM)")
    ax.set_ylabel("Миний төхөөрөмж (BPM)")
    ax.set_title("Төхөөрөмж ба лавлагааны харьцуулалт")
    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "1_scatter.png"))
    plt.close(fig)

    # 2) Bland-Altman
    if len(df) > 2:
        mean = (df["dev"] + df["ref"]) / 2
        s = stats(df)
        fig, ax = plt.subplots(figsize=(6, 4))
        for c, col in zip(conds, colors):
            m = df["cond"] == c
            ax.scatter(mean[m], df.loc[m, "diff"], color=col, label=c, s=40)
        ax.axhline(s["bias"], color="k", lw=1, label=f"Дундаж {s['bias']:+.1f}")
        ax.axhline(s["loa_high"], color="gray", ls="--", lw=1, label="±1.96 SD")
        ax.axhline(s["loa_low"], color="gray", ls="--", lw=1)
        ax.set_xlabel("Хоёр хэмжилтийн дундаж (BPM)")
        ax.set_ylabel("Зөрүү: төхөөрөмж − лавлагаа (BPM)")
        ax.set_title("Bland-Altman график")
        ax.legend(fontsize=8)
        ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(os.path.join(out, "2_bland_altman.png"))
        plt.close(fig)

    # 3) Хэмжилт бүрийн харьцуулалт
    fig, ax = plt.subplots(figsize=(7, 4))
    x = np.arange(1, len(df) + 1)
    ax.plot(x, df["ref"], "s-", label="Лавлагаа")
    ax.plot(x, df["dev"], "o-", label="Миний төхөөрөмж")
    ax.set_xlabel("Хэмжилтийн №")
    ax.set_ylabel("BPM")
    ax.set_title("Хэмжилт бүрийн харьцуулалт")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "3_each_measurement.png"))
    plt.close(fig)

    # 4) Нөхцөл бүрийн дундаж алдаа
    fig, ax = plt.subplots(figsize=(5, 4))
    vals = [df.loc[df["cond"] == c, "pct"].mean() for c in conds]
    ax.bar(conds, vals, color=colors)
    ax.set_ylabel("Дундаж алдаа (%)")
    ax.set_title("Нөхцөл бүрийн дундаж алдаа")
    for i, v in enumerate(vals):
        ax.text(i, v, f"{v:.1f}%", ha="center", va="bottom")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "4_error_by_condition.png"))
    plt.close(fig)


# ---------------------------------------------------------------- ЭКГ хэсэг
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


def analyze_ecg(path, out):
    from scipy.signal import butter, filtfilt, find_peaks

    d = pd.read_csv(path)
    d = d.dropna(subset=["millis", "ecg"]).reset_index(drop=True)
    t = (d["millis"].to_numpy() - d["millis"].iloc[0]) / 1000.0
    if len(t) < 100:
        return "ЭКГ: өгөгдөл хэт цөөн байна.\n"
    fs = 1.0 / np.median(np.diff(t))
    dt = np.diff(t)
    lost = int(np.sum(np.round(dt[dt > 1.5 / fs] * fs) - 1))
    gap_note = (f"  Алдагдсан дээж (Bluetooth/програм): ≈{lost} ({100 * lost / (len(t) + lost):.1f}%), "
                f"хамгийн урт завсар {dt.max() * 1000:.0f} мс")

    ecg = d["ecg"].to_numpy().astype(float)
    # Электрод салсан үед код 2048 тогтмол утга хэвлэдэг: тэр хэсгийг хасна
    valid = ecg != 2048
    if valid.sum() < 100:
        return "ЭКГ: бодит дохио алга (электрод салсан байна).\n"

    nyq = fs / 2
    b, a = butter(3, [0.5 / nyq, min(40.0, nyq * 0.9) / nyq], btype="band")
    filt = filtfilt(b, a, ecg - ecg[valid].mean())

    # Электродын байрлалаас хамаарч долгион урвуу гарч болно: тэгвэл эргүүлнэ
    hi_amp = np.percentile(filt[valid], 99.5)
    lo_amp = np.percentile(filt[valid], 0.5)
    if abs(lo_amp) > abs(hi_amp):
        filt = -filt
        hi_amp = -lo_amp

    # R оргил: хамгийн өндөр оргилын 40%-иас дээш, 0.3 секундээс ойр биш
    thr = 0.4 * hi_amp
    peaks, _ = find_peaks(filt, height=thr, distance=int(0.3 * fs),
                          prominence=0.3 * hi_amp)
    peaks = np.array([p for p in peaks if valid[p]])
    if len(peaks) < 3:
        return "ЭКГ: R оргил хангалттай олдсонгүй (дохио муу).\n"

    rr = np.diff(t[peaks])
    rr_ok = rr[(rr > 0.3) & (rr < 2.0)]  # 30..200 BPM
    bpm_inst = 60.0 / rr_ok
    t_inst = t[peaks][1:][(rr > 0.3) & (rr < 2.0)]

    res = [f"ЭКГ бичлэг: {os.path.basename(path)}",
           f"  Хугацаа: {t[-1]:.1f} с, түүвэрлэлт ≈ {fs:.0f} Гц",
           gap_note,
           f"  Олдсон R оргил: {len(peaks)}",
           f"  ЭКГ-ээс дундаж BPM: {bpm_inst.mean():.1f}  (SD {bpm_inst.std(ddof=1):.1f})",
           f"  ЭКГ-ээс медиан BPM: {np.median(bpm_inst):.1f}"]

    # Сэжигтэй интервал: R-R нь медианаас 1.6 дахин урт (оргил алгассан байж болзошгүй)
    # эсвэл 0.6 дахин богино (хуурамч оргил). Эдгээрийг ЭКГ-ийн график дээр нүдээр шалга.
    med_rr = np.median(rr_ok)
    sus = [(i, ts, r) for i, (ts, r) in enumerate(zip(t_inst, rr_ok)) if r > 1.6 * med_rr or r < 0.6 * med_rr]
    clean_bpm = np.array([60.0 / r for r in rr_ok if 0.6 * med_rr <= r <= 1.6 * med_rr])
    res.append(f"  Сэжигтэй R-R интервал (шалгах): {len(sus)} " +
               ("(" + ", ".join(f"{ts:.1f} с" for _, ts, _ in sus) + ")" if sus else ""))
    if len(clean_bpm) > 2:
        res.append(f"  Сэжигтэйг хассан дундаж BPM: {clean_bpm.mean():.1f}  (SD {clean_bpm.std(ddof=1):.1f})")
    if sus:
        n = len(sus)
        fig, axs = plt.subplots(n, 1, figsize=(9, 2.6 * n), squeeze=False)
        for k, (_, ts, r) in enumerate(sus):
            ax = axs[k][0]
            m = (t >= ts - 3) & (t <= ts + 1)
            ax.plot(t[m], filt[m], lw=1)
            pk = [p for p in peaks if m[p]]
            ax.plot(t[pk], filt[pk], "rv")
            ax.set_title(f"Сэжигтэй интервал {ts:.1f} с орчим (R-R = {r:.2f} с, ≈{60/r:.0f} BPM)", fontsize=9)
            ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(os.path.join(out, "7_ecg_suspect.png"))
        plt.close(fig)

    # MAX30102-ийн BPM-тэй харьцуулах: 'ir' дохиог Python-оор боловсруулсан үр дүн
    tp, bp_ppg = ppg_offline(t, d["ir"].to_numpy())
    ppg = d["bpm"].to_numpy().astype(float)
    ppg_ok = ppg[ppg > 0]
    if tp is not None:
        m10 = tp >= 10
        ppg_med = float(np.median(bp_ppg[m10])) if m10.sum() >= 5 else float(np.median(bp_ppg))
        res.append(f"  MAX30102 медиан BPM (ir-ээс Python-оор): {ppg_med:.1f}")
        res.append(f"  Зөрүү (MAX30102 − ЭКГ, медианаар): {ppg_med - float(np.median(bpm_inst)):+.1f} BPM")
        if len(ppg_ok) > 0:
            res.append(f"  (ESP32-ийн бодит цагийн алгоритмын дундаж: {ppg_ok.mean():.1f} BPM, тогтворгүй байж болно)")
    elif len(ppg_ok) > 0:
        res.append(f"  MAX30102 дундаж BPM (ESP32): {ppg_ok.mean():.1f}")
    else:
        res.append("  MAX30102 BPM бичлэгт алга (хуруу тавиагүй байсан).")

    # График 1: ЭКГ долгион (10 с)
    seg = (t >= t[peaks[0]] - 0.5) & (t <= t[peaks[0]] + 10)
    fig, ax = plt.subplots(figsize=(9, 3.5))
    ax.plot(t[seg], filt[seg], lw=1)
    pk = [p for p in peaks if seg[p]]
    ax.plot(t[pk], filt[pk], "rv", label="R оргил")
    ax.set_xlabel("Хугацаа (с)")
    ax.set_ylabel("Шүүсэн ЭКГ (ADC нэгж)")
    ax.set_title("ЭКГ долгион ба R оргил (0.5-40 Гц шүүлтүүр)")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "5_ecg_waveform.png"))
    plt.close(fig)

    # График 2: ЭКГ BPM ба MAX30102 BPM
    fig, ax = plt.subplots(figsize=(9, 3.5))
    ax.plot(t_inst, bpm_inst, "o-", ms=3, lw=1, label="ЭКГ (R-R интервалаас)")
    m = ppg > 0
    if m.any():
        ax.plot(t[m], ppg[m], lw=1, color="0.7", ls="--", label="ESP32-ийн бодит цагийн BPM")
    if tp is not None:
        ax.plot(tp, bp_ppg, "s-", ms=3, lw=1, label="MAX30102 (ir-ээс Python-оор)")
    ax.set_xlabel("Хугацаа (с)")
    ax.set_ylabel("BPM")
    ax.set_title("Зүрхний хэмнэл: ЭКГ ба оптик мэдрэгчийн харьцуулалт")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "6_ecg_vs_ppg.png"))
    plt.close(fig)

    return "\n".join(res) + "\n"


# ---------------------------------------------------------------- main
def main():
    p = argparse.ArgumentParser()
    p.add_argument("--excel", help="bpm_measurements.xlsx")
    p.add_argument("--ecg", help="log_serial.py-ийн CSV")
    p.add_argument("--out", default="results")
    a = p.parse_args()
    os.makedirs(a.out, exist_ok=True)

    text = []
    if a.excel:
        df = load_excel(a.excel)
        if len(df) == 0:
            text.append("Excel-д бөглөсөн хэмжилт алга. 'Хэмжилт' хуудсанд бодит утгаа оруулна уу.\n")
        else:
            text.append(fmt_stats("БҮХ ХЭМЖИЛТ", stats(df)))
            for c in dict.fromkeys(df["cond"]):
                text.append(fmt_stats(f"Нөхцөл: {c}", stats(df[df["cond"] == c])))
            plot_excel(df, a.out)
            df.to_csv(os.path.join(a.out, "clean_data.csv"), index=False)
    if a.ecg:
        text.append(analyze_ecg(a.ecg, a.out))

    summary = "\n".join(text) if text else "Өгөгдөл өгөөгүй. --excel эсвэл --ecg ашиглана уу.\n"
    with open(os.path.join(a.out, "summary.txt"), "w", encoding="utf-8") as f:
        f.write(summary)
    print(summary)
    print(f"Үр дүн: {os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
