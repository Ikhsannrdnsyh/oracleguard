"""Analisis hasil eksperimen OracleGuard (RQ1 dan RQ2).

Cara pakai (dari folder oracleguard-project):
    python3 analysis/analisis.py

Membaca data/results/*__verify.json dan *__strengthen_{single,loop}.json, lalu menulis
analysis/hasil/{rq1_per_test.csv, rq2_per_test.csv, ringkasan.md}.
Hanya memakai pustaka standar Python, jadi tidak perlu memasang paket tambahan.

Aturan analisis mengikuti catatan keputusan yang dikunci sebelum analisis:
- Ground truth: test lemah bila mutation_score < 0,5 (sensitivitas: 0,3 dan 0,7).
- Test dianalisis bila tidak dikeluarkan, mutation_score ada, dan mutant >= 5.
- RQ2: skor akhir = skor sesudah bila lebih baik dari skor sebelum; selain itu test asli
  dipertahankan (skor akhir = skor sebelum). Skor "sesudah" mentah tetap dilaporkan.
"""
import csv
import glob
import itertools
import json
import math
import os
import statistics as st

RESULTS = os.path.join("data", "results")
OUT = os.path.join("analysis", "hasil")
THRESHOLDS = (0.5, 0.3, 0.7)
MIN_MUTANTS = 5
STRENGTH = {"NO_ORACLE": 0, "TRIVIAL": 0, "EXISTENCE_ONLY": 1, "MOCK_ONLY": 1,
            "BROAD_EXCEPTION": 1, "TYPE_ONLY": 2, "STRONG": 3}


# ---------- statistik (pustaka standar saja) ----------
def ranks(xs):
    """Peringkat rata-rata untuk nilai yang sama (ties)."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x, y):
    if len(x) < 3:
        return None
    rx, ry = ranks(x), ranks(y)
    mx, my = st.mean(rx), st.mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None


def auc(scores, labels):
    """Peluang skor test lemah > skor test kuat (ties = 0,5). Skor tinggi = diprediksi lemah."""
    pos = [s for s, l in zip(scores, labels) if l]
    neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    win = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return win / (len(pos) * len(neg))


def cliffs_delta(a, b):
    """Cliff's delta antara a dan b (a > b positif)."""
    gt = sum(1 for x in a for y in b if x > y)
    lt = sum(1 for x in a for y in b if x < y)
    return (gt - lt) / (len(a) * len(b))


def cliffs_label(d):
    d = abs(d)
    return "dapat diabaikan" if d < 0.147 else "kecil" if d < 0.33 else "sedang" if d < 0.474 else "besar"


def wilcoxon(after, before):
    """Uji Wilcoxon signed-rank dua sisi. Selisih nol dibuang (metode Wilcoxon).
    p-value eksak (enumerasi) bila n <= 20, selain itu pendekatan normal."""
    d = [a - b for a, b in zip(after, before) if a != b]
    n = len(d)
    if n == 0:
        return {"n_nonzero": 0, "W+": 0.0, "p": None}
    r = ranks([abs(x) for x in d])
    w_plus = sum(ri for ri, x in zip(r, d) if x > 0)
    if n <= 20:
        total = sum(r)
        obs = min(w_plus, total - w_plus)
        count = 0
        for signs in itertools.product((0, 1), repeat=n):
            w = sum(ri for ri, s in zip(r, signs) if s)
            if min(w, total - w) <= obs + 1e-9:
                count += 1
        p = count / 2 ** n
    else:
        mu = n * (n + 1) / 4
        sigma = math.sqrt(n * (n + 1) * (2 * n + 1) / 24)
        z = (abs(w_plus - mu) - 0.5) / sigma
        p = math.erfc(z / math.sqrt(2))
    return {"n_nonzero": n, "W+": w_plus, "p": min(p, 1.0)}


def fmt(x, nd=3):
    return "-" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def fmt_p(p):
    return "-" if p is None else (f"{p:.1e}" if p < 0.001 else f"{p:.4f}")


# ---------- membaca data ----------
def tag_of(path):
    return os.path.basename(path).rsplit("__", 1)[0]


def load_verify():
    rows = []
    for path in sorted(glob.glob(os.path.join(RESULTS, "*__verify.json"))):
        repo = tag_of(path)
        for t in json.load(open(path, encoding="utf-8"))["tests"]:
            rows.append(dict(t, pr=repo))
    return rows


def load_strengthen(mode):
    out = {}
    for path in sorted(glob.glob(os.path.join(RESULTS, f"*__strengthen_{mode}.json"))):
        repo = tag_of(path)
        for t in json.load(open(path, encoding="utf-8"))["tests"]:
            out[(repo, t["file"], t["test"])] = t
    return out


# ---------- RQ1 ----------
def rq1(verify, lines):
    included, excluded = [], {}
    for t in verify:
        reason = None
        if t.get("excluded"):
            reason = t["excluded"]
        elif t.get("mutation_score") is None:
            reason = "tidak ada mutant pada kode yang dieksekusi"
        elif t["n_mutants"] < MIN_MUTANTS:
            reason = f"mutant < {MIN_MUTANTS}"
        if reason:
            excluded[reason] = excluded.get(reason, 0) + 1
        else:
            included.append(t)

    lines += ["## RQ1: ketepatan scan memprediksi test lemah", "",
              f"Test dianalisis: **{len(included)}** dari {len(verify)}. Dikeluarkan:", ""]
    lines += [f"- {k}: {v}" for k, v in sorted(excluded.items(), key=lambda kv: -kv[1])] + [""]

    ms = [t["mutation_score"] for t in included]
    strength = [STRENGTH[t["label"]] for t in included]
    n_assert = [t["n_assertions"] for t in included]
    scan_weak = [STRENGTH[t["label"]] < 3 for t in included]

    lines += ["### Prediksi scan dibandingkan dengan ground truth (verify)", "",
              "| Ambang | Lemah (GT) | Kuat (GT) | TP | FP | FN | TN | Precision | Recall | F1 | AUC label scan | AUC jumlah assertion |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for th in THRESHOLDS:
        gt = [m < th for m in ms]
        tp = sum(p and g for p, g in zip(scan_weak, gt))
        fp = sum(p and not g for p, g in zip(scan_weak, gt))
        fn = sum(g and not p for p, g in zip(scan_weak, gt))
        tn = sum(not g and not p for p, g in zip(scan_weak, gt))
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else (0.0 if prec is not None and rec is not None else None)
        a_label = auc([-s for s in strength], gt)
        a_count = auc([-n for n in n_assert], gt)
        lines.append(f"| {th} | {sum(gt)} | {len(gt) - sum(gt)} | {tp} | {fp} | {fn} | {tn} | {fmt(prec)} | "
                     f"{fmt(rec)} | {fmt(f1)} | {fmt(a_label)} | {fmt(a_count)} |")
    lines += ["", "AUC 0,5 berarti setara tebakan acak. Untuk AUC, skor kekuatan dan jumlah assertion dibalik "
              "(nilai kecil = diprediksi lemah).", "",
              f"- Spearman(kekuatan label scan, mutation score) = {fmt(spearman(strength, ms))}",
              f"- Spearman(jumlah assertion, mutation score) = {fmt(spearman(n_assert, ms))}", ""]

    # peran prefix (Hossain dkk. 2023): bunuhan yang sebenarnya berasal dari prefix
    kf = sum(t["killed_full"] for t in included)
    kp = sum(t["killed_prefix"] for t in included)
    raw_strong_ms_weak = sum(1 for t in included if t["raw_score"] >= 0.5 and t["mutation_score"] < 0.5)
    lines += ["### Peran prefix (implicit oracle)", "",
              f"- Dari {kf} bunuhan mutant oleh test lengkap, {kp} ({kp / kf:.1%}) sudah terjadi pada versi prefix saja.",
              f"- {raw_strong_ms_weak} test tampak kuat menurut mutation score biasa (raw ≥ 0,5), tetapi lemah "
              "setelah bunuhan oleh prefix dikeluarkan (mutation score < 0,5).", ""]

    with open(os.path.join(OUT, "rq1_per_test.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["pr", "file", "test", "label_scan", "scan_lemah", "n_assertions", "n_mutants",
                    "raw_score", "prefix_score", "mutation_score", "lemah_gt_0.5", "status"])
        for t in verify:
            ok = t in included
            w.writerow([t["pr"], t["file"], t["test"], t.get("label"), STRENGTH.get(t.get("label"), 3) < 3,
                        t.get("n_assertions"), t["n_mutants"], t.get("raw_score"), t.get("prefix_score"),
                        t.get("mutation_score"), (t["mutation_score"] < 0.5) if ok else "",
                        "dianalisis" if ok else "dikeluarkan"])
    return included


# ---------- RQ2 ----------
def rq2(lines):
    single, loop = load_strengthen("single"), load_strengthen("loop")
    keys = sorted(set(single) & set(loop))
    rows = []
    for k in keys:
        rec = {"pr": k[0], "file": k[1], "test": k[2]}
        for mode, data in (("single", single), ("loop", loop)):
            t = data[k]
            before, after = t["score_before"], t["score_after"]
            final = after if after is not None and before is not None and after > before else before
            rec.update({f"{mode}_before": before, f"{mode}_after_raw": after, f"{mode}_final": final,
                        f"{mode}_status": t["status"], f"{mode}_rounds": len(t["rounds"]),
                        f"{mode}_calls": t.get("n_calls", len(t["rounds"])),
                        f"{mode}_tok_out": t["tokens_out"], f"{mode}_tok_in": t["tokens_in"],
                        f"{mode}_tok_in_raw": t.get("tokens_in_raw"),
                        f"{mode}_tok_cache": (t.get("tokens_cache_read") or 0) + (t.get("tokens_cache_creation") or 0),
                        f"{mode}_cost_usd": t.get("cost_usd"),
                        f"{mode}_errors": sum(1 for r in t["rounds"] if (r.get("problem") or "").startswith("claude -p"))})
        rows.append(rec)

    lines += ["## RQ2: penguatan assertion dengan Claude", "",
              f"Test yang diperkuat: **{len(rows)}** (mutation score < 0,5 menurut verify, mutant ≥ {MIN_MUTANTS}).", ""]
    mismatch = [r["test"] for r in rows if r["single_before"] != r["loop_before"]]
    lines.append(f"- Konsistensi skor sebelum (single vs loop): "
                 f"{'semua sama' if not mismatch else 'berbeda pada ' + ', '.join(mismatch)}.")
    errs = sum(r["single_errors"] + r["loop_errors"] for r in rows)
    lines += [f"- Putaran yang gagal karena error `claude -p` (jaringan/kuota): {errs}.", ""]

    lines += ["| Mode | Median sebelum | Median akhir | Membaik | Mencapai ≥ 0,5 | Tanpa kandidat valid | "
              "Wilcoxon p (akhir vs sebelum) | Cliff's δ |", "|---|---|---|---|---|---|---|---|"]
    for mode in ("single", "loop"):
        b = [r[f"{mode}_before"] for r in rows]
        f = [r[f"{mode}_final"] for r in rows]
        improved = sum(1 for x, y in zip(f, b) if x > y)
        reach = sum(1 for x in f if x >= 0.5)
        no_valid = sum(1 for r in rows if r[f"{mode}_after_raw"] is None)
        wx = wilcoxon(f, b)
        d = cliffs_delta(f, b)
        lines.append(f"| {mode} | {st.median(b):.3f} | {st.median(f):.3f} | {improved}/{len(rows)} "
                     f"({improved / len(rows):.0%}) | {reach}/{len(rows)} ({reach / len(rows):.0%}) | {no_valid} | "
                     f"{fmt_p(wx['p'])} (n≠0 = {wx['n_nonzero']}) | {d:.3f} ({cliffs_label(d)}) |")

    fl, fs = [r["loop_final"] for r in rows], [r["single_final"] for r in rows]
    wx = wilcoxon(fl, fs)
    d = cliffs_delta(fl, fs)
    better = sum(1 for a, b in zip(fl, fs) if a > b)
    worse = sum(1 for a, b in zip(fl, fs) if a < b)
    lines += ["", f"**Loop vs single (skor akhir):** loop lebih tinggi pada {better} test, lebih rendah pada {worse}, "
              f"sama pada {len(rows) - better - worse}. Wilcoxon p = {fmt_p(wx['p'])}, "
              f"Cliff's δ = {d:.3f} ({cliffs_label(d)}).", ""]

    lines += ["Catatan: test dari repo yang sama tidak sepenuhnya independen (12 dari 27 test berasal dari "
              "f1_sensor), jadi p-value perlu dibaca bersama tabel per PR di bawah.", ""]
    lines += ["### Biaya per test", "", "| Mode | Panggilan Claude (rata-rata) | Token output (median) | "
              "Token input non-cache (median) | Token input cache (median) | Biaya setara API (total, US$) |",
              "|---|---|---|---|---|---|"]
    for mode in ("single", "loop"):
        calls = [r[f"{mode}_calls"] for r in rows]
        lines.append(f"| {mode} | {st.mean(calls):.2f} | {st.median([r[f'{mode}_tok_out'] for r in rows]):.0f} | "
                     f"{st.median([r[f'{mode}_tok_in_raw'] or 0 for r in rows]):.0f} | "
                     f"{st.median([r[f'{mode}_tok_cache'] for r in rows]):.0f} | "
                     f"{sum(r[f'{mode}_cost_usd'] or 0 for r in rows):.2f} |")
    lines += ["", "Biaya setara API hanya untuk perbandingan. Eksperimen ini memakai langganan Claude "
              "(claude -p), bukan API berbayar per token.", ""]

    lines += ["### Per PR", "", "| PR | Test | Median sebelum | Median akhir single | Median akhir loop | "
              "≥ 0,5 (loop) |", "|---|---|---|---|---|---|"]
    for pr in sorted({r["pr"] for r in rows}):
        sub = [r for r in rows if r["pr"] == pr]
        lines.append(f"| {pr} | {len(sub)} | {st.median([r['loop_before'] for r in sub]):.3f} | "
                     f"{st.median([r['single_final'] for r in sub]):.3f} | {st.median([r['loop_final'] for r in sub]):.3f} | "
                     f"{sum(1 for r in sub if r['loop_final'] >= 0.5)}/{len(sub)} |")
    lines.append("")

    with open(os.path.join(OUT, "rq2_per_test.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return rows


# ---------- pemeriksaan manual (opsional): analysis/penilaian_manual.csv ----------
def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return po, ((po - pe) / (1 - pe) if pe < 1 else None)


def kappa_label(k):
    if k is None:
        return "-"
    return ("buruk" if k < 0 else "sangat lemah" if k <= 0.2 else "lemah" if k <= 0.4 else "sedang" if k <= 0.6
            else "kuat (substantial)" if k <= 0.8 else "hampir sempurna")


def manual(included, lines):
    path = os.path.join("analysis", "penilaian_manual.csv")
    if not os.path.exists(path):
        return
    ms = {t["test"]: t for t in included}
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8")) if r["ikhsan"] and r["regy"] and r["test"] in ms]
    a = [r["ikhsan"] == "Lemah" for r in rows]
    b = [r["regy"] == "Lemah" for r in rows]
    gt = [ms[r["test"]]["mutation_score"] < 0.5 for r in rows]
    scan = [STRENGTH[ms[r["test"]]["label"]] < 3 for r in rows]
    po, k = kappa(a, b)
    lines += ["## Pemeriksaan manual (dua penilai)", "",
              f"Test dinilai: {len(rows)} (sampel acak seed 42 dari test yang dianalisis); "
              f"lemah menurut verify: {sum(gt)}.", "",
              f"- Kesepakatan antarpenilai: {po:.0%}, Cohen's kappa = {fmt(k)} ({kappa_label(k)}, Landis & Koch 1977).", "",
              "| Pembanding vs verify (mutation score < 0,5) | Sepakat | Kappa | Lemah tertangkap | Salah tandai lemah |",
              "|---|---|---|---|---|"]
    for name, x in (("Ikhsan", a), ("Regy", b), ("scan", scan)):
        p, kk = kappa(x, gt)
        tp = sum(u and g for u, g in zip(x, gt))
        fp = sum(u and not g for u, g in zip(x, gt))
        lines.append(f"| {name} | {p:.0%} | {fmt(kk)} | {tp}/{sum(gt)} | {fp} |")
    votes = [int(u) + int(v) for u, v in zip(a, b)]
    lines += ["", f"- AUC jumlah suara 'Lemah' (0–2) memprediksi lemah menurut verify = "
              f"{fmt(auc(votes, gt))}; Spearman(suara, mutation score) = "
              f"{fmt(spearman(votes, [ms[r['test']]['mutation_score'] for r in rows]))}.",
              "- Penilai belum berpengalaman menilai test: kesepakatan antarpenilai menunjukkan rubrik bisa "
              "dipakai konsisten, tetapi tidak menggantikan penilaian developer berpengalaman.", ""]


def main():
    os.makedirs(OUT, exist_ok=True)
    lines = ["# Ringkasan hasil OracleGuard", ""]
    verify = load_verify()
    included = rq1(verify, lines)
    manual(included, lines)
    rq2(lines)
    with open(os.path.join(OUT, "ringkasan.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("\n".join(lines))
    print(f"\n-> {OUT}/ringkasan.md, rq1_per_test.csv, rq2_per_test.csv")


if __name__ == "__main__":
    main()
