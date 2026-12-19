"""Step 5 - data: memilih PR buatan AI agent dari AIDev, lalu menyiapkan repo dan env-nya.

Sesuai materi 6.2: Python, PR berstatus merged, PR yang mengubah file test, dan repo yang bisa
dijalankan dengan pip install + pytest tanpa layanan eksternal.
"""
import csv
import os
import re
import shutil
import subprocess
import sys

from .diff import changed_lines, git, read_at
from .scan import scan_source


# ---------- 5a. melihat skema parquet ----------
def show_schema(paths):
    import pyarrow.parquet as pq
    for p in paths:
        f = pq.ParquetFile(p)
        print(f"\n== {p}  ({f.metadata.num_rows:,} baris)")
        for field in f.schema_arrow:
            print(f"   {field.name:<28} {field.type}")


def _col(names, *candidates):
    low = {n.lower(): n for n in names}
    for c in candidates:
        if c.lower() in low:
            return low[c.lower()]
    return None


# ---------- 5b. memilih kandidat PR ----------
def select_candidates(pr_path, repo_path, out_csv, language="Python", per_repo=5, limit=300, seed=42,
                      min_stars=100, max_stars=5000):
    import pandas as pd
    import pyarrow.parquet as pq

    pr_names = pq.ParquetFile(pr_path).schema_arrow.names
    c = {k: _col(pr_names, *v) for k, v in {
        "id": ["id"], "number": ["number"], "agent": ["agent"], "merged_at": ["merged_at"],
        "created_at": ["created_at"], "repo_url": ["repo_url"], "html_url": ["html_url"]}.items()}
    missing = [k for k, v in c.items() if v is None]
    if missing:
        sys.exit(f"Kolom tidak ditemukan di pull_request: {missing}. Jalankan `dataset schema` dan kirim hasilnya.")
    pr = pd.read_parquet(pr_path, columns=list(c.values())).rename(columns={v: k for k, v in c.items()})

    repo_names = pq.ParquetFile(repo_path).schema_arrow.names
    r_url = _col(repo_names, "url", "repo_url")
    r_lang = _col(repo_names, "language", "primary_language")
    r_stars = _col(repo_names, "stars", "stargazers_count", "stargazers")
    if not (r_url and r_lang):
        sys.exit(f"Kolom url/language tidak ditemukan di repository: {repo_names}")
    repo = pd.read_parquet(repo_path, columns=[x for x in (r_url, r_lang, r_stars) if x])
    repo = repo.rename(columns={r_url: "repo_url", r_lang: "language", **({r_stars: "stars"} if r_stars else {})})

    df = pr.merge(repo, on="repo_url", how="inner")
    df = df[df["merged_at"].notna() & (df["language"].astype(str).str.lower() == language.lower())]
    df["repo"] = df["repo_url"].str.replace("https://api.github.com/repos/", "", regex=False)
    # repo menengah: repo raksasa (pytorch, vllm, ...) berat dipasang dan bisa menghabiskan memori
    if "stars" in df:
        df = df[df["stars"].between(min_stars, max_stars)]
    # buang repo daftar link (awesome-*, *-books, *-list): tidak punya test
    df = df[~df["repo"].str.lower().str.contains(r"awesome|books|[-_]list\b", regex=True)]
    df = df.sample(frac=1, random_state=seed)                      # acak, tapi bisa diulang (seed)
    df = df.groupby("repo", group_keys=False).head(per_repo)       # batasi per repo agar beragam
    df = df.head(limit)                                            # urutan tetap acak, tidak diurutkan stars
    cols = ["id", "repo", "number", "agent", "created_at", "merged_at", "html_url"] + (["stars"] if "stars" in df else [])
    df[cols].to_csv(out_csv, index=False)
    print(f"{len(df)} kandidat PR dari {df['repo'].nunique()} repo -> {out_csv}")
    print(df["agent"].value_counts().to_string())


# ---------- 5c. clone, cari base PR, siapkan venv, cek baseline ----------
def _run(cmd, cwd=None, timeout=600):
    """Jalankan perintah. Hasil: (kode keluar, teks).
    Kalau berhasil: stdout. Kalau gagal: stdout + stderr untuk pesan error."""
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        return 127, f"tidak ditemukan: {e.filename}"
    except subprocess.TimeoutExpired:
        return 124, f"timeout setelah {timeout} detik"
    if p.returncode == 0:
        return 0, (p.stdout or "").strip()
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def clone_repo(full_name, workspace):
    path = os.path.join(workspace, full_name.replace("/", "__"))
    if not os.path.isdir(os.path.join(path, ".git")):
        code, out = _run(["git", "clone", "-q", "--filter=blob:none", "--no-tags",
                          f"https://github.com/{full_name}.git", path], timeout=1800)
        if code:
            shutil.rmtree(path, ignore_errors=True)
            return None, f"clone gagal: {out.strip()[-200:]}"
    return path, None


def locate_pr(repo, number, created_at):
    """Ambil head PR (refs/pull/N/head) dan hitung base = titik cabang saat PR dibuat."""
    head = f"og-pr-{number}"
    code, out = _run(["git", "-C", repo, "fetch", "-q", "origin", f"pull/{number}/head:{head}"], timeout=600)
    if code:
        return None, None, "ref PR tidak bisa diambil"
    default = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").strip()
    main_then = git(repo, "rev-list", "-1", f"--before={created_at}", default).strip()
    if not main_then:
        return None, None, "branch utama saat PR dibuat tidak ditemukan"
    code, base_sha = _run(["git", "-C", repo, "merge-base", main_then, head])
    if code:
        return None, None, "merge-base tidak ditemukan"
    base = f"og-base-{number}"
    git(repo, "branch", "-f", base, base_sha.strip())
    return base, head, None

TEST_PLUGINS = ["pytest", "mutmut", "pytest-asyncio", "anyio", "pytest-mock"]
HEAVY_DEPS = ("torch", "tensorflow", "jax", "vllm", "triton", "deepspeed", "cuda")


def _heavy_dep(repo):
    """Cari dependensi ML/GPU berat di file konfigurasi. Hasil: namanya, atau None."""
    names = ["pyproject.toml", "setup.py", "setup.cfg"]
    names += [f for f in os.listdir(repo) if f.lower().startswith("requirements") and f.endswith(".txt")]
    req_dir = os.path.join(repo, "requirements")
    if os.path.isdir(req_dir):
        names += [os.path.join("requirements", f) for f in os.listdir(req_dir) if f.endswith(".txt")]
    for name in names:
        path = os.path.join(repo, name)
        if not os.path.isfile(path):
            continue
        text = open(path, encoding="utf-8", errors="ignore").read().lower()
        for dep in HEAVY_DEPS:
            if re.search(rf"[\"'\s,\[(]{dep}\b", text):
                return dep
    return None

def setup_venv(repo, venvs_dir):
    """Satu venv per repo (di luar folder repo agar git status tetap bersih).
    File penanda .og_ok hanya ditulis kalau semua instalasi wajib berhasil,
    jadi venv setengah jadi tidak dianggap siap."""
    repo = os.path.abspath(repo)
    venvs_dir = os.path.abspath(venvs_dir)
    venv = os.path.join(venvs_dir, os.path.basename(repo))
    py = os.path.join(venv, "bin", "python")
    ok_flag = os.path.join(venv, ".og_ok")
    if os.path.exists(ok_flag):
        return py, None
    heavy = _heavy_dep(repo)
    if heavy:
        return None, f"dependensi berat ({heavy})"
    code, _ = _run([sys.executable, "-m", "venv", "--clear", venv])
    if code:
        return None, "gagal membuat venv"
    pip = [py, "-m", "pip", "install", "-q", "--prefer-binary", "--no-cache-dir"]
    _run([py, "-m", "pip", "install", "-q", "--upgrade", "pip"])
    code, _ = _run(pip + TEST_PLUGINS)
    if code:
        return None, "gagal install pytest/mutmut"
    code, _ = _run(pip + ["-e", "."], cwd=repo, timeout=1800)
    if code:
        return None, "pip install -e . gagal"
    # dependensi test: extras, dependency groups (PEP 735), dan requirements test/dev (boleh gagal)
    for name in ("test", "tests", "testing", "dev"):
        _run(pip + ["-e", f".[{name}]"], cwd=repo, timeout=1800)
        _run(pip + ["--group", name], cwd=repo, timeout=1800)
    req_dir = os.path.join(repo, "requirements")
    files = os.listdir(repo) + ([os.path.join("requirements", f) for f in os.listdir(req_dir)]
                                if os.path.isdir(req_dir) else [])
    for name in files:
        low = name.lower()
        if low.endswith((".txt", ".in")) and "requirement" in low and any(k in low for k in ("test", "dev")):
            _run(pip + ["-r", name], cwd=repo, timeout=1800)
    open(ok_flag, "w").close()
    return py, None

EXTRA_FIELDS = ["repo_dir", "base", "head", "n_tests", "python", "status", "note"]


def _save(out_csv, fields, rows):
    tmp = out_csv + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, out_csv)


def _remove(path, workspace):
    """Hapus folder hanya kalau berada di dalam workspace (clone/venv buatan tool)."""
    path, ws = os.path.abspath(path), os.path.abspath(workspace)
    if path.startswith(ws + os.sep) and os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)


def prepare(candidates_csv, out_csv, workspace="workspace", venvs_dir=None, target_tests=40, cleanup=True):
    venvs_dir = venvs_dir or os.path.join(workspace, "_venvs")
    os.makedirs(venvs_dir, exist_ok=True)
    rows = list(csv.DictReader(open(candidates_csv, encoding="utf-8")))
    fields = list(rows[0].keys()) + EXTRA_FIELDS

    # lanjutkan dari hasil sebelumnya kalau ada
    out_rows = list(csv.DictReader(open(out_csv, encoding="utf-8"))) if os.path.exists(out_csv) else []
    done = {(r["repo"], str(r["number"])) for r in out_rows}
    n_ready = sum(int(r["n_tests"] or 0) for r in out_rows if r["status"] == "siap")
    if done:
        print(f"melanjutkan: {len(done)} PR sudah diproses, {n_ready} fungsi test siap")

    by_repo = {}
    for r in rows:
        if (r["repo"], str(r["number"])) not in done:
            by_repo.setdefault(r["repo"], []).append(r)

    for full_name, prs in by_repo.items():
        free_gb = shutil.disk_usage(os.path.abspath(workspace)).free / 1e9
        if free_gb < 4:
            print(f"\nruang disk tinggal {free_gb:.1f} GB, berhenti supaya Mac tidak penuh.")
            break
        if n_ready >= target_tests:
            print(f"\ntarget {target_tests} fungsi test tercapai, berhenti.")
            break
        print(f"\n[{full_name}] {len(prs)} PR")
        repo, err = clone_repo(full_name, workspace)
        if err:
            out_rows += [dict(r, status="dilewati", note=err) for r in prs]
            _save(out_csv, fields, out_rows)
            print("  " + err)
            continue
        py, venv_err = None, None
        for r in prs:
            rec = dict(r, repo_dir=repo, base="", head="", n_tests=0, python="", status="dilewati", note="")
            base, head, err = locate_pr(repo, r["number"], r["created_at"])
            if err:
                rec["note"] = err
            else:
                rec.update(base=base, head=head)
                tests = []
                for path, lines in changed_lines(repo, base, head).items():
                    try:
                        tests += scan_source(read_at(repo, head, path), path, only_lines=lines)
                    except SyntaxError:
                        pass
                rec["n_tests"] = len(tests)
                if not tests:
                    rec["note"] = "tidak ada fungsi test yang berubah"
                else:
                    if py is None and venv_err is None:      # coba pasang sekali per repo
                        py, venv_err = setup_venv(repo, venvs_dir)
                    if venv_err:
                        rec["note"] = venv_err
                    else:
                        rec["python"] = py
                        git(repo, "checkout", "-q", "-f", head)
                        files = sorted({t.file for t in tests})
                        code, out = _run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-x", *files],
                                         cwd=repo, timeout=600)
                        if code == 0:
                            rec["status"] = "siap"
                            n_ready += len(tests)
                        else:
                            rec["status"] = "baseline gagal"
                            rec["note"] = out.splitlines()[-1][:150] if out else ""
            print(f"  PR #{r['number']:<6} {rec['status']:<15} test={rec['n_tests']:<3} {rec['note']}")
            out_rows.append(rec)
            _save(out_csv, fields, out_rows)                 # simpan tiap PR: aman kalau terhenti
        if cleanup and not any(x["repo"] == full_name and x["status"] == "siap" for x in out_rows):
            _remove(repo, workspace)                         # repo tanpa PR siap: hapus clone + venv
            _remove(os.path.join(venvs_dir, os.path.basename(repo)), workspace)

    ready = [r for r in out_rows if r["status"] == "siap"]
    n = sum(int(r["n_tests"]) for r in ready)
    print(f"\n{len(ready)} PR siap ({n} fungsi test) dari {len(out_rows)} PR diproses -> {out_csv}")

# ---------- 5d. menjalankan scan/verify/strengthen untuk semua PR yang siap ----------
def batch(sample_csv, results_dir, steps, model="sonnet", rounds=3):
    os.makedirs(results_dir, exist_ok=True)
    rows = [r for r in csv.DictReader(open(sample_csv, encoding="utf-8")) if r["status"] == "siap"]
    me = [sys.executable, "-m", "oracleguard"]
    for i, r in enumerate(rows, 1):
        tag = f"{r['repo'].replace('/', '__')}__{r['number']}"
        env = dict(os.environ, OG_PYTHON=r["python"])
        common = ["--repo", r["repo_dir"], "--base", r["base"], "--head", r["head"]]
        # strengthen memilih test yang terbukti lemah oleh verify (butuh hasil verify PR ini)
        pick = ["--select", "verify", "--verify-json", os.path.join(results_dir, f"{tag}__verify.json")]
        jobs = {"scan": me + ["scan", *common],
                "verify": me + ["verify", *common],
                "strengthen_loop": me + ["strengthen", *common, *pick, "--mode", "loop", "--rounds", str(rounds),
                                         "--model", model],
                "strengthen_single": me + ["strengthen", *common, *pick, "--mode", "single", "--model", model]}
        for step in steps:
            out = os.path.join(results_dir, f"{tag}__{step}.json")
            if os.path.exists(out):
                continue   # sudah pernah selesai: lewati (bisa dilanjutkan kalau terputus)
            print(f"[{i}/{len(rows)}] {tag} {step}")
            code = subprocess.run(jobs[step] + ["--json", out], env=env).returncode
            if code not in (0, 1):   # 1 = ada test lemah (scan), bukan error
                print(f"   ! {step} berhenti dengan kode {code}")