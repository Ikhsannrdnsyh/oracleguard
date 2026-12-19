"""Perintah: python -m oracleguard scan ..."""
import argparse
import json
import sys
from dataclasses import asdict

from .scan import scan_file, scan_source, summarize
from .diff import changed_lines, read_at, git
from .verify import verify_test_file
from .strengthen import strengthen_test
from . import dataset


def cmd_scan(args):
    results = []
    if args.repo:
        if not (args.base and args.head):
            sys.exit("--repo butuh --base dan --head")
        for path, lines in sorted(changed_lines(args.repo, args.base, args.head).items()):
            source = read_at(args.repo, args.head, path)
            results += scan_source(source, path, only_lines=lines)
    else:
        for path in args.files:
            results += scan_file(path)

    for r in results:
        flag = "LEMAH" if r.weak else "kuat "
        print(f"[{flag}] {r.file}::{r.name:<26} {r.label:<16} assertions={r.n_assertions}")
    summary = summarize(results)
    print(json.dumps(summary, indent=2))

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"summary": summary, "tests": [asdict(r) for r in results]}, fh, indent=2)
    if args.fail_on_weak and summary["n_weak"]:
        sys.exit(1)


def cmd_verify(args):
    # 1) test mana yang diubah PR + label detektornya
    scanned = []
    changes = changed_lines(args.repo, args.base, args.head)
    for path, lines in sorted(changes.items()):
        scanned += scan_source(read_at(args.repo, args.head, path), path, only_lines=lines)
    if not scanned:
        sys.exit("Tidak ada test yang berubah di PR ini.")

    # 2) checkout versi PR lalu jalankan mutation testing per file test
    git(args.repo, "checkout", "-q", args.head)
    by_file = {}
    for r in scanned:
        by_file.setdefault(r.file, []).append(r)

    rows = []
    for path, tests in by_file.items():
        print(f"[verify] {path} ({len(tests)} test)")
        metrics, mutants = verify_test_file(args.repo, path, [t.name for t in tests], timeout=args.timeout,
                                            log=print if args.verbose else (lambda *_: None))
        label = {t.name: t for t in tests}
        for m in metrics:
            t = label[m["test"]]
            m.update(label=t.label, weak_detector=t.weak, n_assertions=t.n_assertions)
            rows.append(m)

    print(f"\n{'test':<28} {'detektor':<16} {'mutan':>5} {'mentah':>6} {'prefix':>6} {'mutation_score':>14}")
    for m in rows:
        if m["excluded"]:
            print(f"{m['test']:<28} {m['label']:<16} DIKELUARKAN: {m['excluded']}")
        else:
            print(f"{m['test']:<28} {m['label']:<16} {m['n_mutants']:>5} {m['raw_score']!s:>6} "
                  f"{m['prefix_score']!s:>6} {m['mutation_score']!s:>14}")
            if m.get("warning"):
                print(f"{'':<28} ! {m['warning']}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"repo": args.repo, "base": args.base, "head": args.head, "tests": rows}, fh, indent=2)

def _weak_from_verify(path, threshold, min_mutants):
    """Test yang terbukti lemah oleh verify: mutation_score < threshold, dengan mutant cukup."""
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)["tests"]
    out = []
    for m in rows:
        if m.get("excluded") or m.get("mutation_score") is None or m["n_mutants"] < min_mutants:
            continue
        if m["mutation_score"] < threshold:
            out.append(type("T", (), {"file": m["file"], "name": m["test"], "label": m["label"]})())
    return out


def cmd_strengthen(args):
    # 1) pilih test yang akan diperkuat:
    #    --select verify : terbukti lemah oleh verify (mutation score < threshold)  [dipakai di eksperimen]
    #    --select scan   : berlabel lemah oleh scan (materi 6.3 langkah 4; mode cepat untuk CI)
    if args.select == "verify":
        if not args.verify_json:
            sys.exit("--select verify butuh --verify-json (hasil `verify --json`).")
        weak = _weak_from_verify(args.verify_json, args.threshold, args.min_mutants)
    else:
        weak = []
        for path, lines in sorted(changed_lines(args.repo, args.base, args.head).items()):
            weak += [r for r in scan_source(read_at(args.repo, args.head, path), path, only_lines=lines) if r.weak]
    if args.only:
        weak = [r for r in weak if r.name in args.only]
    if not weak:
        sys.exit("Tidak ada test lemah yang perlu diperkuat di PR ini.")

    # 2) checkout versi PR, lalu perkuat satu per satu
    git(args.repo, "checkout", "-q", args.head)
    rows = []
    for r in weak:
        print(f"[strengthen:{args.mode}] {r.file}::{r.name} ({r.label})")
        res = strengthen_test(args.repo, r.file, r.name, r.label, mode=args.mode, rounds=args.rounds,
                              model=args.model, threshold=args.threshold, timeout=args.timeout)
        rows.append(res)

    print(f"\n{'test':<28} {'label':<16} {'sebelum':>7} {'sesudah':>7} {'putaran':>7}  status")
    for x in rows:
        print(f"{x['test']:<28} {x['label']:<16} {x['score_before']!s:>7} {x['score_after']!s:>7} "
              f"{len(x['rounds']):>7}  {x['status']}")
    print(f"token: input {sum(x['tokens_in'] for x in rows)}, output {sum(x['tokens_out'] for x in rows)}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"repo": args.repo, "base": args.base, "head": args.head, "mode": args.mode,
                       "model": args.model, "tests": rows}, fh, indent=2)
            
def cmd_dataset(args):
    if args.action == "schema":
        dataset.show_schema(args.files)
    elif args.action == "candidates":
        dataset.select_candidates(args.pr, args.repos, args.out, per_repo=args.per_repo, limit=args.limit)
    elif args.action == "prepare":
        dataset.prepare(args.candidates, args.out, workspace=args.workspace)
    elif args.action == "batch":
        dataset.batch(args.sample, args.results, args.steps, model=args.model)

def main():
    ap = argparse.ArgumentParser(prog="oracleguard")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="deteksi test dengan oracle lemah")
    s.add_argument("files", nargs="*", help="file test (mode tanpa git)")
    s.add_argument("--repo", help="path repo git (mode PR)")
    s.add_argument("--base", help="commit/branch dasar PR, mis. main")
    s.add_argument("--head", help="commit/branch PR")
    s.add_argument("--json", help="simpan hasil lengkap ke file JSON")
    s.add_argument("--fail-on-weak", action="store_true", help="exit code 1 bila ada test lemah (untuk CI)")
    s.set_defaults(func=cmd_scan)

    v = sub.add_parser("verify", help="mutation testing (mutmut): prefix saja vs test lengkap")
    v.add_argument("--repo", required=True)
    v.add_argument("--base", required=True)
    v.add_argument("--head", required=True)
    v.add_argument("--json", help="simpan hasil ke file JSON")
    v.add_argument("--timeout", type=int, default=60, help="detik per eksekusi pytest")
    v.add_argument("--verbose", action="store_true", help="tampilkan setiap mutant")
    v.set_defaults(func=cmd_verify)

    g = sub.add_parser("strengthen", help="perkuat assertion test lemah dengan Claude (claude -p)")
    g.add_argument("--repo", required=True)
    g.add_argument("--base", required=True)
    g.add_argument("--head", required=True)
    g.add_argument("--mode", choices=["loop", "single"], default="loop",
                   help="loop = umpan balik maks. --rounds putaran; single = satu kali prompt (ablasi)")
    g.add_argument("--rounds", type=int, default=3)
    g.add_argument("--model", default="sonnet", help="alias model Claude, mis. sonnet atau opus")
    g.add_argument("--threshold", type=float, default=0.5, help="mutation score minimal agar dianggap kuat")
    g.add_argument("--only", nargs="*", help="hanya test dengan nama ini")
    g.add_argument("--json", help="simpan hasil ke file JSON")
    g.add_argument("--timeout", type=int, default=60)
    g.add_argument("--select", choices=["scan", "verify"], default="scan",
                   help="pilih test dari label scan, atau dari hasil verify (mutation score < threshold)")
    g.add_argument("--verify-json", help="hasil `verify --json`, dipakai bila --select verify")
    g.add_argument("--min-mutants", type=int, default=5,
                   help="test dengan mutant lebih sedikit dari ini tidak dipilih (skor tidak stabil)")
    g.set_defaults(func=cmd_strengthen)

    d = sub.add_parser("dataset", help="Step 5: pilih PR dari AIDev, siapkan repo, jalankan batch")
    dsub = d.add_subparsers(dest="action", required=True)
    x = dsub.add_parser("schema", help="tampilkan kolom file parquet")
    x.add_argument("files", nargs="+")
    x = dsub.add_parser("candidates", help="pilih PR merged dari repo Python")
    x.add_argument("--pr", default="data/aidev/pull_request.parquet")
    x.add_argument("--repos", default="data/aidev/repository.parquet")
    x.add_argument("--out", default="data/candidates.csv")
    x.add_argument("--per-repo", type=int, default=5)
    x.add_argument("--limit", type=int, default=300)
    x = dsub.add_parser("prepare", help="clone repo, cari base PR, siapkan venv, cek test lulus")
    x.add_argument("--candidates", default="data/candidates.csv")
    x.add_argument("--out", default="data/sample.csv")
    x.add_argument("--workspace", default="workspace")
    x = dsub.add_parser("batch", help="jalankan scan/verify/strengthen untuk semua PR yang siap")
    x.add_argument("--sample", default="data/sample.csv")
    x.add_argument("--results", default="data/results")
    x.add_argument("--steps", nargs="+", default=["scan", "verify", "strengthen_loop", "strengthen_single"],
                   choices=["scan", "verify", "strengthen_loop", "strengthen_single"])
    x.add_argument("--model", default="sonnet")
    d.set_defaults(func=cmd_dataset)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()