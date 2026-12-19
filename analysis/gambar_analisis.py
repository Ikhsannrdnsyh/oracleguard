"""Membuat gambar analisis OracleGuard dari hasil eksperimen.

Jalankan dari root proyek:

    python analysis/gambar_analisis.py

Bila analysis/hasil/*.csv belum ada, skrip ini menjalankan analysis/analisis.py dulu.

Masukan (semuanya hasil yang sudah ada, tidak ada angka yang dikarang):
    analysis/hasil/rq1_per_test.csv      ditulis oleh analysis/analisis.py
    analysis/hasil/rq2_per_test.csv      ditulis oleh analysis/analisis.py
    analysis/penilaian_manual.csv        isian dua penilai
    data/results/*__verify.json          untuk jumlah bunuhan mutant (gambar prefix)

Keluaran: analysis/gambar/*.png (300 dpi) dan analysis/gambar/*.pdf (vektor).

Satu-satunya angka yang ditulis tangan adalah corong sampel (SAMPEL di bawah),
karena angka itu berasal dari log perintah dataset prepare, bukan dari file hasil.
Bila tidak diperlukan, jalankan dengan --tanpa-sampel.
"""
import argparse
import csv
import glob
import json
import os
import random
import statistics as st
import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

HASIL = os.path.join("analysis", "hasil")
RESULTS = os.path.join("data", "results")
OUT = os.path.join("analysis", "gambar")
AMBANG = 0.5
MIN_MUTANTS = 5

# urutan kekuatan label scan, sama dengan analisis.py
STRENGTH = {"NO_ORACLE": 0, "TRIVIAL": 0, "EXISTENCE_ONLY": 1, "MOCK_ONLY": 1,
            "BROAD_EXCEPTION": 1, "TYPE_ONLY": 2, "STRONG": 3}

# corong sampel dari log "python -m oracleguard dataset prepare" (seed 42)
SAMPEL = [
    ("Kandidat PR (113 repo)", 150),
    ("PR diproses (66 repo)", 101),
    ("PR mengubah test", 36),
    ("PR siap dianalisis", 4),
]
SAMPEL_GUGUR = [
    ("Tidak mengubah test", 65),
    ("Instalasi gagal", 10),
    ("Dependensi berat", 7),
    ("Baseline gagal", 7),
    ("Clone gagal", 7),
    ("Base tidak ditemukan", 1),
]

NAMA_PR = {
    "Nicxe__f1_sensor__80": "f1_sensor #80",
    "microsoft__msticpy__870": "msticpy #870",
    "OliverZhaohaibin__iPhotron-LocalPhotoAlbumManager__435": "iPhotron #435",
    "nhadaututtheky__neural-memory__108": "neural-memory #108",
}

# palet: tiga slot pertama palet kategorikal default (sudah lolos uji buta warna)
BIRU = "#257de0"     # loop, skor akhir, penilai
ORANYE = "#f47230"   # single, test lemah
HIJAU = "#00b894"
ABU = "#9a9a9a"      # kondisi sebelum, garis acuan
TEKS = "#191919"
TEKS2 = "#666666"
GRID = "#e6e6e6"
BIRU_SEQ = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]


# ---------- gaya ----------
def koma(x, nd=2):
    """Angka desimal gaya Indonesia (0,5 bukan 0.5)."""
    s = f"{x:.{nd}f}".rstrip("0").rstrip(".") if nd else f"{x:.0f}"
    return s.replace(".", ",")


def atur_gaya():
    plt.rcParams.update({
        "font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold",
        "axes.labelsize": 10, "axes.edgecolor": TEKS2, "axes.labelcolor": TEKS,
        "xtick.color": TEKS2, "ytick.color": TEKS2, "text.color": TEKS,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "axes.axisbelow": True, "legend.frameon": False,
        "figure.dpi": 100, "savefig.dpi": 300, "savefig.bbox": "tight",
    })


def format_koma(ax, sumbu="x", nd=2):
    f = FuncFormatter(lambda v, _: koma(v, nd))
    (ax.xaxis if sumbu == "x" else ax.yaxis).set_major_formatter(f)


def simpan(fig, nama):
    os.makedirs(OUT, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(OUT, f"{nama}.{ext}"))
    plt.close(fig)
    print("  ->", os.path.join(OUT, nama + ".png"))


def judul(ax, teks, sub=None):
    ax.set_title(teks, loc="left", pad=22 if sub else 10)
    if sub:
        ax.text(0, 1.02, sub, transform=ax.transAxes, fontsize=9, color=TEKS2, va="bottom")


# ---------- data ----------
def baca_csv(path):
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def angka(s):
    return None if s in ("", None) else float(s)


def muat_rq1():
    rows = []
    for r in baca_csv(os.path.join(HASIL, "rq1_per_test.csv")):
        if r["status"] != "dianalisis":
            continue
        rows.append({**r, "ms": float(r["mutation_score"]), "raw": float(r["raw_score"]),
                     "n_assert": int(r["n_assertions"]), "lemah": float(r["mutation_score"]) < AMBANG,
                     "scan_lemah": r["scan_lemah"] == "True"})
    return rows


def muat_rq2():
    rows = []
    for r in baca_csv(os.path.join(HASIL, "rq2_per_test.csv")):
        d = dict(r)
        for k in ("single_before", "single_final", "loop_before", "loop_final", "single_calls",
                  "loop_calls", "single_tok_out", "loop_tok_out", "single_cost_usd", "loop_cost_usd"):
            d[k] = angka(r[k])
        d["single_valid"] = r["single_after_raw"] != ""
        d["loop_valid"] = r["loop_after_raw"] != ""
        rows.append(d)
    return rows


def roc(skor, label):
    """Titik kurva ROC. Skor tinggi = diprediksi lemah."""
    pos, neg = sum(label), len(label) - sum(label)
    titik = [(0.0, 0.0)]
    for th in sorted(set(skor), reverse=True):
        tp = sum(1 for s, l in zip(skor, label) if s >= th and l)
        fp = sum(1 for s, l in zip(skor, label) if s >= th and not l)
        titik.append((fp / neg, tp / pos))
    return titik


def auc(skor, label):
    pos = [s for s, l in zip(skor, label) if l]
    neg = [s for s, l in zip(skor, label) if not l]
    menang = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return menang / (len(pos) * len(neg))


# ---------- gambar ----------
def g0_sampel():
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.4), gridspec_kw={"width_ratios": [1.15, 1]})
    nama = [n for n, _ in SAMPEL][::-1]
    nilai = [v for _, v in SAMPEL][::-1]
    a1.barh(nama, nilai, color=BIRU, height=0.6)
    for y, v in enumerate(nilai):
        a1.text(v + 2, y, str(v), va="center", fontsize=9)
    a1.set_xlim(0, max(nilai) * 1.15)
    a1.grid(axis="y", visible=False)
    judul(a1, "Corong sampel AIDev", "Hasil akhir 4 PR dengan 44 test")

    nama2 = [n for n, _ in SAMPEL_GUGUR][::-1]
    nilai2 = [v for _, v in SAMPEL_GUGUR][::-1]
    a2.barh(nama2, nilai2, color=ABU, height=0.6)
    for y, v in enumerate(nilai2):
        a2.text(v + 1, y, str(v), va="center", fontsize=9)
    a2.set_xlim(0, max(nilai2) * 1.18)
    a2.grid(axis="y", visible=False)
    judul(a2, "Alasan PR gugur", "Dari 101 PR yang diproses")
    fig.tight_layout(w_pad=3)
    simpan(fig, "g0_sampel")


def g1_skor_per_label(rows):
    urut = sorted({r["label_scan"] for r in rows}, key=lambda l: (STRENGTH.get(l, 9), l))
    rng = random.Random(42)
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    for lemah, warna, nama in ((False, BIRU, "Kuat menurut verify"), (True, ORANYE, "Lemah menurut verify")):
        xs, ys = [], []
        for r in rows:
            if r["lemah"] == lemah:
                xs.append(urut.index(r["label_scan"]) + rng.uniform(-0.18, 0.18))
                ys.append(r["ms"])
        ax.scatter(xs, ys, s=46, color=warna, edgecolor="white", linewidth=1, label=nama, zorder=3)
    ax.axhline(AMBANG, color=ABU, ls="--", lw=1.2)
    ax.text(len(urut) - 0.5, AMBANG + 0.02, "ambang 0,5", ha="right", fontsize=8, color=TEKS2)
    jumlah = {l: sum(1 for r in rows if r["label_scan"] == l) for l in urut}
    ax.set_xticks(range(len(urut)))
    ax.set_xticklabels([f"{l}\n(n = {jumlah[l]})" for l in urut])
    ax.set_xlim(-0.6, len(urut) - 0.4)
    ax.set_ylim(-0.03, 1.03)
    ax.set_ylabel("Mutation score (prefix dikeluarkan)")
    format_koma(ax, "y", 1)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.2), ncol=2)
    n_lemah = sum(r["lemah"] for r in rows)
    judul(ax, "RQ1: label scan tidak memisahkan test lemah dan kuat",
          f"{len(rows)} test, {n_lemah} lemah menurut verify. Titik digeser sedikit ke samping agar tidak bertumpuk.")
    simpan(fig, "g1_rq1_skor_per_label")


def g2_matriks(rows):
    tp = sum(r["scan_lemah"] and r["lemah"] for r in rows)
    fp = sum(r["scan_lemah"] and not r["lemah"] for r in rows)
    fn = sum(r["lemah"] and not r["scan_lemah"] for r in rows)
    tn = sum(not r["lemah"] and not r["scan_lemah"] for r in rows)
    m = [[tp, fn], [fp, tn]]
    fig, ax = plt.subplots(figsize=(4.8, 4.0))
    maks = max(max(b) for b in m)
    for i in range(2):
        for j in range(2):
            v = m[i][j]
            idx = min(len(BIRU_SEQ) - 1, round(v / maks * (len(BIRU_SEQ) - 1))) if maks else 0
            ax.add_patch(plt.Rectangle((j, 1 - i), 0.97, 0.97, color=BIRU_SEQ[idx]))
            nama = [["TP", "FN"], ["FP", "TN"]][i][j]
            ax.text(j + 0.485, 1 - i + 0.55, str(v), ha="center", va="center", fontsize=22, weight="bold",
                    color="white" if idx >= 2 else TEKS)
            ax.text(j + 0.485, 1 - i + 0.25, nama, ha="center", va="center", fontsize=9,
                    color="white" if idx >= 2 else TEKS2)
    ax.set_xlim(0, 2)
    ax.set_ylim(0, 2)
    ax.set_xticks([0.485, 1.485])
    ax.set_xticklabels(["Scan: lemah", "Scan: kuat"])
    ax.set_yticks([1.485, 0.485])
    ax.set_yticklabels(["Verify:\nlemah", "Verify:\nkuat"])
    ax.tick_params(length=0)
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    judul(ax, "RQ1: prediksi scan dibanding verify", f"Ambang mutation score 0,5, n = {len(rows)}")
    simpan(fig, "g2_rq1_matriks_konfusi")


def g3_roc(rows):
    label = [r["lemah"] for r in rows]
    fig, ax = plt.subplots(figsize=(5.2, 5.0))
    ax.plot([0, 1], [0, 1], color=ABU, ls="--", lw=1.2, label="Tebakan acak (AUC 0,5)")
    for skor, warna, nama in (([-STRENGTH[r["label_scan"]] for r in rows], BIRU, "Label scan"),
                              ([-r["n_assert"] for r in rows], ORANYE, "Jumlah assertion")):
        t = roc(skor, label)
        ax.plot([p[0] for p in t], [p[1] for p in t], color=warna, lw=2, marker="o", ms=4,
                label=f"{nama} (AUC {koma(auc(skor, label), 3)})")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1.01)
    ax.set_xlabel("False positive rate")
    ax.set_ylabel("True positive rate")
    format_koma(ax, "x", 1)
    format_koma(ax, "y", 1)
    ax.set_aspect("equal")
    ax.legend(loc="lower right", fontsize=9)
    judul(ax, "RQ1: kurva ROC prediksi test lemah", "Kedua prediktor berada di sekitar garis acak")
    simpan(fig, "g3_rq1_roc")


def g4_prefix(rows):
    vf = {}
    for p in glob.glob(os.path.join(RESULTS, "*__verify.json")):
        with open(p, encoding="utf-8") as fh:
            for t in json.load(fh)["tests"]:
                vf[(t["file"], t["test"])] = t
    urut = sorted(rows, key=lambda r: (r["raw"], r["ms"]))
    fig, ax = plt.subplots(figsize=(8, 9))
    berbalik = 0
    for y, r in enumerate(urut):
        balik = r["raw"] >= AMBANG and r["ms"] < AMBANG
        berbalik += balik
        ax.plot([r["raw"], r["ms"]], [y, y], color=ORANYE if balik else "#c8c8c8", lw=2 if balik else 1.2, zorder=2)
    ax.scatter([r["raw"] for r in urut], range(len(urut)), s=40, color=ABU, edgecolor="white", lw=1,
               zorder=3, label="Mutation score biasa (mentah)")
    ax.scatter([r["ms"] for r in urut], range(len(urut)), s=40, color=BIRU, edgecolor="white", lw=1,
               zorder=4, label="Setelah bunuhan oleh prefix dikeluarkan")
    ax.axvline(AMBANG, color=ABU, ls="--", lw=1.2)
    ax.set_yticks(range(len(urut)))
    ax.set_yticklabels([r["test"] for r in urut], fontsize=7)
    ax.set_ylim(-0.8, len(urut) - 0.2)
    ax.set_xlim(-0.03, 1.03)
    ax.set_xlabel("Mutation score")
    format_koma(ax, "x", 1)
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.075), ncol=2, fontsize=9)
    kf = sum(vf[(r["file"], r["test"])]["killed_full"] for r in rows if (r["file"], r["test"]) in vf)
    kp = sum(vf[(r["file"], r["test"])]["killed_prefix"] for r in rows if (r["file"], r["test"]) in vf)
    sub = f"Garis oranye: {berbalik} test tampak kuat secara mentah tetapi lemah setelah koreksi prefix."
    if kf:
        sub += f"\n{kp} dari {kf} bunuhan mutant ({koma(100 * kp / kf, 1)}%) sudah terjadi pada prefix saja."
    ax.set_title("Peran prefix: sebagian besar bunuhan bukan karena assertion", loc="left", pad=34)
    ax.text(0, 1.008, sub, transform=ax.transAxes, fontsize=9, color=TEKS2, va="bottom")
    simpan(fig, "g4_prefix")


def g5_manual(rows):
    path = os.path.join("analysis", "penilaian_manual.csv")
    if not os.path.exists(path):
        print("  (lewati g5, penilaian_manual.csv tidak ada)")
        return
    ms = {r["test"]: r for r in rows}
    data = [r for r in baca_csv(path) if r["ikhsan"] and r["regy"] and r["test"] in ms]
    gt = [ms[r["test"]]["lemah"] for r in data]
    pred = {"Penilai 1 (Ikhsan)": [r["ikhsan"] == "Lemah" for r in data],
            "Penilai 2 (Regy)": [r["regy"] == "Lemah" for r in data],
            "Scan": [ms[r["test"]]["scan_lemah"] for r in data]}
    nama = list(pred)[::-1]
    tp = [sum(p and g for p, g in zip(pred[n], gt)) for n in nama]
    fp = [sum(p and not g for p, g in zip(pred[n], gt)) for n in nama]
    fig, ax = plt.subplots(figsize=(7, 3.2))
    ax.barh(nama, [sum(gt)] * len(nama), color="#eeeeee", height=0.55)
    ax.barh(nama, tp, color=BIRU, height=0.55)
    for y, (t, f) in enumerate(zip(tp, fp)):
        ax.text(sum(gt) + 0.3, y, f"{t} dari {sum(gt)} tertangkap, {f} salah tandai", va="center", fontsize=9)
    ax.set_xlim(0, sum(gt) * 1.9)
    ax.set_xticks(range(0, sum(gt) + 1, 2))
    ax.set_xlabel("Test lemah menurut verify yang ikut ditandai lemah")
    ax.grid(axis="y", visible=False)
    a = pred["Penilai 1 (Ikhsan)"]
    b = pred["Penilai 2 (Regy)"]
    po = sum(x == y for x, y in zip(a, b)) / len(a)
    pa, pb = sum(a) / len(a), sum(b) / len(b)
    pe = pa * pb + (1 - pa) * (1 - pb)
    k = (po - pe) / (1 - pe)
    judul(ax, "Penilaian manual pada 20 test sampel",
          f"Kesepakatan antarpenilai {koma(100 * po, 0)}%, Cohen's kappa {koma(k, 3)}")
    simpan(fig, "g5_penilaian_manual")


def g6_rq2_per_test(rows):
    urut = sorted(rows, key=lambda r: (r["loop_final"], r["single_final"]))
    fig, ax = plt.subplots(figsize=(8.5, 8.5))
    for y, r in enumerate(urut):
        lo = min(r["loop_before"], r["single_final"], r["loop_final"])
        hi = max(r["loop_before"], r["single_final"], r["loop_final"])
        ax.plot([lo, hi], [y, y], color="#d6d6d6", lw=1.2, zorder=1)
    y = list(range(len(urut)))
    ax.scatter([r["loop_before"] for r in urut], y, s=44, color=ABU, edgecolor="white", lw=1, zorder=2,
               label="Sebelum")
    ax.scatter([r["single_final"] for r in urut], y, s=44, color=ORANYE, edgecolor="white", lw=1, zorder=3,
               marker="s", label="Single")
    ax.scatter([r["loop_final"] for r in urut], y, s=52, color=BIRU, edgecolor="white", lw=1, zorder=4,
               marker="D", label="Loop")
    ax.axvline(AMBANG, color=ABU, ls="--", lw=1.2)
    ax.set_yticks(y)
    ax.set_yticklabels([f"{r['test']}  [{NAMA_PR.get(r['pr'], r['pr'])}]" for r in urut], fontsize=7)
    ax.set_ylim(-0.8, len(urut) - 0.2)
    ax.set_xlim(-0.03, 1.03)
    ax.set_xlabel("Mutation score (prefix dikeluarkan)")
    format_koma(ax, "x", 1)
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.075), ncol=3)
    md = lambda k: koma(st.median(r[k] for r in rows), 3)  # noqa: E731
    ax.set_title("RQ2: mutation score per test sebelum dan sesudah penguatan", loc="left", pad=34)
    ax.text(0, 1.008, f"{len(rows)} test lemah. Median sebelum {md('loop_before')}, single {md('single_final')}, "
            f"loop {md('loop_final')}.\nTest yang tidak punya kandidat valid tetap memakai skor sebelum.",
            transform=ax.transAxes, fontsize=9, color=TEKS2, va="bottom")
    simpan(fig, "g6_rq2_per_test")


def g7_rq2_ringkas(rows):
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.8))
    kat = ["Membaik", "Mencapai 0,5", "Tanpa kandidat valid"]
    nilai = {
        "single": [sum(r["single_final"] > r["single_before"] for r in rows),
                   sum(r["single_final"] >= AMBANG for r in rows),
                   sum(not r["single_valid"] for r in rows)],
        "loop": [sum(r["loop_final"] > r["loop_before"] for r in rows),
                 sum(r["loop_final"] >= AMBANG for r in rows),
                 sum(not r["loop_valid"] for r in rows)],
    }
    lebar = 0.36
    for i, (mode, warna) in enumerate((("single", ORANYE), ("loop", BIRU))):
        xs = [k + (i - 0.5) * lebar for k in range(len(kat))]
        a1.bar(xs, nilai[mode], width=lebar - 0.03, color=warna, label=mode.capitalize())
        for x, v in zip(xs, nilai[mode]):
            a1.text(x, v + 0.3, str(v), ha="center", fontsize=9)
    a1.set_xticks(range(len(kat)))
    a1.set_xticklabels(kat)
    a1.set_ylim(0, len(rows))
    a1.set_ylabel(f"Jumlah test (dari {len(rows)})")
    a1.grid(axis="x", visible=False)
    a1.legend(loc="upper right")
    judul(a1, "RQ2: hasil per mode", "Loop memberi umpan balik hingga 3 putaran")

    prs = sorted({r["pr"] for r in rows}, key=lambda p: -sum(r["pr"] == p for r in rows))
    for i, (mode, warna) in enumerate((("single", ORANYE), ("loop", BIRU))):
        xs = [k + (i - 0.5) * lebar for k in range(len(prs))]
        persen, teks = [], []
        for p in prs:
            sub = [r for r in rows if r["pr"] == p]
            capai = sum(r[f"{mode}_final"] >= AMBANG for r in sub)
            persen.append(100 * capai / len(sub))
            teks.append(f"{capai}/{len(sub)}")
        a2.bar(xs, persen, width=lebar - 0.03, color=warna, label=mode.capitalize())
        for x, v, t in zip(xs, persen, teks):
            a2.text(x, v + 2, t, ha="center", fontsize=8.5)
    a2.set_xticks(range(len(prs)))
    a2.set_xticklabels([NAMA_PR.get(p, p).replace(" #", "\n#") for p in prs])
    a2.set_ylim(0, 110)
    a2.set_ylabel("Test mencapai 0,5 (%)")
    a2.grid(axis="x", visible=False)
    judul(a2, "Test yang mencapai 0,5 per PR", "Label di atas batang: jumlah test")
    fig.tight_layout(w_pad=3)
    simpan(fig, "g7_rq2_ringkas")


def g8_biaya(rows):
    ukuran = [
        ("Rata-rata panggilan Claude\nper test", lambda m: st.mean(r[f"{m}_calls"] for r in rows), 2),
        ("Median token output\nper test", lambda m: st.median(r[f"{m}_tok_out"] for r in rows), 0),
        ("Total biaya setara API\n(USD, 27 test)", lambda m: sum(r[f"{m}_cost_usd"] for r in rows), 2),
    ]
    fig, axs = plt.subplots(1, 3, figsize=(10, 3.3))
    for ax, (nama, f, nd) in zip(axs, ukuran):
        v = [f("single"), f("loop")]
        ax.bar(["Single", "Loop"], v, color=[ORANYE, BIRU], width=0.55)
        for x, val in enumerate(v):
            ax.text(x, val * 1.03, f"{val:,.0f}".replace(",", ".") if nd == 0 else koma(val, nd),
                    ha="center", fontsize=9)
        ax.set_ylim(0, max(v) * 1.2)
        ax.set_title(nama, fontsize=10, loc="left")
        ax.grid(axis="x", visible=False)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda val, _, nd=nd: koma(val, 1) if nd else
                                                   f"{val:,.0f}".replace(",", ".")))
    fig.suptitle("RQ2: biaya penguatan per mode", x=0.01, ha="left", weight="bold", fontsize=12)
    fig.tight_layout(w_pad=2.5)
    simpan(fig, "g8_rq2_biaya")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tanpa-sampel", action="store_true", help="lewati gambar corong sampel")
    args = ap.parse_args()
    atur_gaya()
    perlu = [os.path.join(HASIL, f) for f in ("rq1_per_test.csv", "rq2_per_test.csv")]
    if not all(os.path.exists(f) for f in perlu):
        print("analysis/hasil belum ada, menjalankan analysis/analisis.py terlebih dahulu")
        subprocess.run([sys.executable, os.path.join("analysis", "analisis.py")], check=True)
    rq1 = muat_rq1()
    rq2 = muat_rq2()
    print(f"RQ1: {len(rq1)} test dianalisis, RQ2: {len(rq2)} test")
    if not args.tanpa_sampel:
        g0_sampel()
    g1_skor_per_label(rq1)
    g2_matriks(rq1)
    g3_roc(rq1)
    g4_prefix(rq1)
    g5_manual(rq1)
    g6_rq2_per_test(rq2)
    g7_rq2_ringkas(rq2)
    g8_biaya(rq2)


if __name__ == "__main__":
    main()
