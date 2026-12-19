"""Modul 2 - verify: mutation testing dengan mutmut, per fungsi test.

Sesuai materi (bagian 5 dan 6.3): mutant dibuat oleh mutmut, lalu setiap test dijalankan
dalam versi lengkap dan versi prefix saja. Mutant yang sudah terbunuh oleh prefix saja
dikeluarkan sebelum mutation score dihitung (Hossain dkk. 2023, Lesson 1; TOGLL III-D).
"""
import ast
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from .prefix import strip_oracles

PREFIX_SUFFIX = "__ogprefix"
TOOL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # agar plugin bisa di-import
def python_exe():
    """Python milik repo yang diuji (venv-nya sendiri); default: Python yang menjalankan tool."""
    return os.environ.get("OG_PYTHON", sys.executable)
MUTANT_LINE = re.compile(r"^\s*(\S+__mutmut_\d+):\s*(.+)$")


# ---------- menemukan modul yang diuji ----------
def _module_to_path(repo, dotted):
    parts = dotted.split(".")
    for root in (repo, os.path.join(repo, "src")):
        for cand in (os.path.join(root, *parts) + ".py", os.path.join(root, *parts, "__init__.py")):
            if os.path.isfile(cand):
                return os.path.relpath(cand, repo)
    return None


def focal_modules(repo, test_source):
    """File kode (bukan test) yang di-import oleh file test."""
    found = set()
    for node in ast.walk(ast.parse(test_source)):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        for n in names:
            p = _module_to_path(repo, n)
            if p and "test" not in os.path.basename(p):
                found.add(p)
        # modul yang dimuat lewat path, mis. spec_from_file_location(..., Path("pkg/mod.py"))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.endswith(".py"):
            p = os.path.normpath(node.value)
            if not os.path.isabs(p) and os.path.isfile(os.path.join(repo, p)) \
                    and "test" not in os.path.basename(p):
                found.add(p)
    return sorted(found)


def test_nodes(test_source):
    """{nama_test: nama_class_atau_None}"""
    out = {}
    for node in ast.parse(test_source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            out[node.name] = None
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    out[item.name] = node.name
    return out


# ---------- menjalankan pytest ----------
def _nodeid(path, cls, name):
    return "::".join([path] + ([cls] if cls else []) + [name])


def _classname(path, cls):
    base = path[:-3].replace(os.sep, ".")
    return f"{base}.{cls}" if cls else base


LAST_OUTPUT = ""   # output pytest terakhir, untuk menjelaskan kenapa sebuah test dikeluarkan


def run_pytest(cwd, nodeids, timeout, extra_env=None, plugin=None, paths=(), bytecode=False):
    """{(classname, nama): 'passed'|'failed'|'skipped'} atau 'timeout'.
    `paths` diletakkan paling depan di PYTHONPATH, agar kode di folder mutants/ yang di-import,
    bukan kode asli yang terpasang lewat `pip install -e .`."""
    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as fh:
        xml_path = fh.name
    env = dict(os.environ)
    if not bytecode:   # di repo asli: jangan tinggalkan file .pyc. Di mutants/ boleh (folder dihapus nanti)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join([*paths, cwd, TOOL_ROOT, os.environ.get("PYTHONPATH", "")])
    env.update(extra_env or {})
    # --rootdir: tanpa ini, di folder mutants/ pytest bisa memakai pytest.ini milik repo (folder induk)
    # sebagai rootdir, sehingga nama test di laporan junit berubah menjadi "mutants.tests...".
    cmd = [python_exe(), "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", f"--rootdir={cwd}",
           f"--junitxml={xml_path}"]
    if plugin:
        cmd += ["-p", plugin]
    global LAST_OUTPUT
    try:
        proc = subprocess.run(cmd + nodeids, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        LAST_OUTPUT = (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        LAST_OUTPUT = "timeout"
        return "timeout"
    results = {}
    try:
        for tc in ET.parse(xml_path).getroot().iter("testcase"):
            key = (tc.get("classname"), tc.get("name").split("[")[0])
            failed = any(child.tag in ("failure", "error") for child in tc)
            if failed or key not in results:
                results[key] = "failed" if failed else ("skipped" if tc.find("skipped") is not None else "passed")
    except ET.ParseError:
        return "timeout"   # pytest crash, diperlakukan sama dengan timeout
    finally:
        os.remove(xml_path)
    return results


# ---------- mutmut ----------
def _mutmut(repo, *args, timeout=3600):
    return subprocess.run([python_exe(), "-m", "mutmut", *args], cwd=repo,
                          capture_output=True, text=True, timeout=timeout)


GENERATE_ONLY = "__oracleguard_generate_only__.py"   # sengaja tidak ada: mutmut berhenti setelah membuat mutant


def _write_mutmut_config(repo, modules):
    """Tambah bagian [mutmut] ke setup.cfg; kembalikan isi lama agar bisa dipulihkan.
    mutmut hanya dipakai untuk MEMBUAT mutant. Pemilihan test menunjuk file yang tidak ada,
    jadi mutmut berhenti di tahap statistik dan tidak menjalankan semua mutant
    (itu dikerjakan sendiri di bawah, hanya untuk mutant yang dieksekusi test)."""
    cfg = os.path.join(repo, "setup.cfg")
    old = open(cfg, encoding="utf-8").read() if os.path.exists(cfg) else None
    section = ("\n[mutmut]\nsource_paths=\n" + "".join(f"    {m}\n" for m in modules)
               + f"pytest_add_cli_args_test_selection=\n    {GENERATE_ONLY}\n")
    with open(cfg, "w", encoding="utf-8") as fh:
        fh.write((old or "") + section)
    return old


def _load_mutants(mutants_dir):
    """Semua mutant dari file .meta buatan mutmut: [{name, module, line}].
    Baris diambil dari source_span_by_key, yaitu nomor baris ABSOLUT di file asli.
    (`mutmut show` menomori baris relatif terhadap awal fungsi, jadi tidak bisa dipakai.)"""
    out = []
    for root, _, files in os.walk(mutants_dir):
        for f in files:
            if not f.endswith(".py.meta"):
                continue
            meta_path = os.path.join(root, f)
            module = os.path.relpath(meta_path, mutants_dir)[:-len(".meta")]
            with open(meta_path, encoding="utf-8") as fh:
                meta = json.load(fh)
            spans = meta.get("source_span_by_key", {})
            for name in meta.get("exit_code_by_key", {}):
                span = spans.get(name)
                out.append({"name": name, "module": module, "line": span[0] if span else None})
    return sorted(out, key=lambda m: (m["module"], m["line"] or 0, m["name"]))


def _mutant_after(repo, name):
    """Isi baris sesudah mutasi (untuk log dan umpan balik strengthen)."""
    diff = _mutmut(repo, "show", name, timeout=120).stdout.splitlines()
    return next((d[1:].strip() for d in diff if d.startswith("+") and not d.startswith("+++")), "")


def _package_root(repo, module):
    """(folder induk yang masuk sys.path, folder paket teratas) untuk sebuah file modul.
    src/neural_memory/x.py -> ("src", "src/neural_memory"); msticpy/a/b.py -> ("", "msticpy")."""
    d = os.path.dirname(module)
    top = None
    while d and os.path.isfile(os.path.join(repo, d, "__init__.py")):
        top, d = d, os.path.dirname(d)
    if top is None:                       # bukan paket (modul tunggal atau dimuat lewat path)
        return os.path.dirname(module), os.path.dirname(module) or None
    return os.path.dirname(top), top


PYTEST_FILES = ("pytest.ini", "tox.ini", "conftest.py", ".env")


def _fill_mutants_dir(repo, mutants_dir, modules):
    """mutmut hanya menyalin file yang dimutasi. Salin sisa file paketnya (tanpa menimpa) agar
    paket di mutants/ lengkap, lalu kembalikan folder yang harus paling depan di PYTHONPATH."""
    for f in PYTEST_FILES:                       # mutmut hanya menyalin setup.cfg/pyproject.toml
        s, d = os.path.join(repo, f), os.path.join(mutants_dir, f)
        if os.path.isfile(s) and not os.path.exists(d):
            shutil.copy2(s, d)
    paths = []
    for m in modules:
        root, top = _package_root(repo, m)
        if top:
            src_top = os.path.join(repo, top)
            for dirpath, dirs, files in os.walk(src_top):
                # __pycache__ ikut disalin: paket besar tidak perlu dikompilasi ulang di setiap run.
                # .pyc milik file yang dimutasi otomatis diabaikan Python (mtime/ukuran sumber berbeda).
                dirs[:] = [x for x in dirs if not x.startswith(".")]
                for f in files:
                    s = os.path.join(dirpath, f)
                    d = os.path.join(mutants_dir, os.path.relpath(s, repo))
                    if not os.path.exists(d):
                        os.makedirs(os.path.dirname(d), exist_ok=True)
                        shutil.copy2(s, d)
        p = os.path.join(mutants_dir, root) if root else mutants_dir
        if p not in paths:
            paths.append(p)
    return paths


# ---------- verifikasi satu file test ----------
def verify_test_file(repo, test_path, test_names, timeout=60, log=print, max_mutants=150, seed=42):
    """Mutation testing untuk test-test dalam satu file.
    max_mutants: batas mutant yang dijalankan per file (sampel acak dengan seed tetap) dari
    mutant yang dieksekusi test; None = semua."""
    repo = os.path.realpath(repo)
    with open(os.path.join(repo, test_path), encoding="utf-8") as fh:
        test_source = fh.read()
    nodes = test_nodes(test_source)
    test_names = [t for t in test_names if t in nodes]
    modules = focal_modules(repo, test_source)

    per_test = {t: {"test": t, "file": test_path, "excluded": None, "n_reached": 0, "n_mutants": 0,
                    "killed_full": 0, "killed_prefix": 0, "killed_by_oracle": 0, "warning": None}
                for t in test_names}
    if not modules:
        for t in test_names:
            per_test[t]["excluded"] = "modul yang diuji tidak ditemukan"
        return list(per_test.values()), []

    prefix_path = test_path[:-3] + PREFIX_SUFFIX + ".py"
    with open(os.path.join(repo, prefix_path), "w", encoding="utf-8") as fh:
        fh.write(strip_oracles(test_source))

    ids, keys = [], {}
    for t in test_names:
        for variant, path in (("full", test_path), ("prefix", prefix_path)):
            ids.append(_nodeid(path, nodes[t], t))
            keys[(variant, t)] = (_classname(path, nodes[t]), t)

    def exclude_failed(res, reason, tests):
        before = sum(1 for t in tests if per_test[t]["excluded"])
        for t in tests:
            if res == "timeout":
                per_test[t]["excluded"] = f"{reason}: timeout"
            elif res.get(keys[("full", t)]) != "passed":
                per_test[t]["excluded"] = f"{reason}: test asli tidak lulus"
            elif res.get(keys[("prefix", t)]) != "passed":
                per_test[t]["excluded"] = f"{reason}: versi prefix tidak lulus"
        if sum(1 for t in tests if per_test[t]["excluded"]) > before:
            tail = [x for x in LAST_OUTPUT.splitlines() if x.strip()][-12:]
            log(f"  ! {reason}: ada test yang gagal. Potongan output pytest:")
            for x in tail:
                log(f"    | {x}")

    mutants_dir = os.path.join(repo, "mutants")
    old_cfg, mutant_log = None, []
    try:
        # 1) baseline di kode asli: kedua versi harus lulus + catat baris yang dieksekusi tiap test
        trace_out = tempfile.mktemp(suffix=".json")
        base = run_pytest(repo, ids, timeout, plugin="oracleguard.trace_plugin", extra_env={
            "OG_TRACE_FILES": os.pathsep.join(os.path.join(repo, m) for m in modules),
            "OG_TRACE_OUT": trace_out})
        covered, runtime_name = {}, {}   # (test, modul) -> set(baris); modul -> nama modul saat jalan
        if os.path.exists(trace_out):
            with open(trace_out, encoding="utf-8") as fh:
                data = json.load(fh)
            for f, name in data.pop("__modules__", {}).items():
                runtime_name[os.path.relpath(f, repo)] = name
            for nodeid, files in data.items():
                if PREFIX_SUFFIX not in nodeid:
                    for f, ls in files.items():
                        covered.setdefault((nodeid.split("::")[-1], os.path.relpath(f, repo)), set()).update(ls)
            os.remove(trace_out)
        exclude_failed(base, "baseline", test_names)
        active = [t for t in test_names if not per_test[t]["excluded"]]
        if not active:
            return list(per_test.values()), mutant_log

        # 2) mutmut membuat mutant untuk modul yang diuji (hanya membuat, tidak menjalankan)
        shutil.rmtree(mutants_dir, ignore_errors=True)
        old_cfg = _write_mutmut_config(repo, modules)
        log("  mutmut: membuat mutant ...")
        _mutmut(repo, "run")
        mutants = _load_mutants(mutants_dir)
        log(f"  {len(mutants)} mutant dibuat oleh mutmut")
        for m in mutants:
            m["reached_by"] = [t for t in active if m["line"] in covered.get((t, m["module"]), ())]
            for t in m["reached_by"]:
                per_test[t]["n_reached"] += 1
        reached = [m for m in mutants if m["reached_by"]]
        if max_mutants and len(reached) > max_mutants:
            reached = sorted(random.Random(seed).sample(reached, max_mutants),
                             key=lambda m: (m["module"], m["line"], m["name"]))
        log(f"  {sum(1 for m in mutants if m['reached_by'])} mutant dieksekusi test, {len(reached)} dijalankan")
        if not reached:
            return list(per_test.values()), mutant_log

        # 3) lengkapi paket di mutants/ dan pastikan test lulus di sana tanpa mutant aktif
        paths = _fill_mutants_dir(repo, mutants_dir, modules)
        # run pertama di mutants/ diberi waktu lebih (kompilasi .pyc file yang dimutasi)
        clean = run_pytest(mutants_dir, [x for x in ids if x.split("::")[-1] in active], timeout * 5,
                           extra_env={"MUTANT_UNDER_TEST": "oracleguard.none.x__mutmut_0"}, paths=paths,
                           bytecode=True)
        exclude_failed(clean, "di folder mutants", active)
        active = [t for t in active if not per_test[t]["excluded"]]

        # 4) setiap mutant dijalankan pada test yang mengeksekusi barisnya, versi lengkap & prefix
        src_lines = {}
        for i, m in enumerate(reached, 1):
            reach = [t for t in m["reached_by"] if t in active]
            if not reach:
                continue
            if m["module"] not in src_lines:
                with open(os.path.join(repo, m["module"]), encoding="utf-8") as fh:
                    src_lines[m["module"]] = fh.read().splitlines()
            lines = src_lines[m["module"]]
            m["before"] = lines[m["line"] - 1].strip() if m["line"] and m["line"] <= len(lines) else ""
            m["after"] = _mutant_after(repo, m["name"])
            # nama mutant memakai nama modul saat dijalankan (mis. "src.pkg.x" bila test meng-import lewat "src.")
            short = m["name"].rpartition(".")[2]
            mod_name = runtime_name.get(m["module"]) or m["name"].rpartition(".")[0]
            reach_ids = [x for x in ids if x.split("::")[-1] in reach]
            res = run_pytest(mutants_dir, reach_ids, timeout,
                             extra_env={"MUTANT_UNDER_TEST": f"{mod_name}.{short}"}, paths=paths, bytecode=True)
            m["killed"] = {}
            for t in reach:
                if res == "timeout":
                    kf = kp = True
                else:
                    kf = res.get(keys[("full", t)]) == "failed"
                    kp = res.get(keys[("prefix", t)]) == "failed"
                s = per_test[t]
                s["n_mutants"] += 1
                s["killed_full"] += kf
                s["killed_prefix"] += kp
                s["killed_by_oracle"] += kf and not kp
                m["killed"][t] = {"full": kf, "prefix": kp}
            log(f"  [{i}/{len(reached)}] {m['module']}:{m['line']}: {m['before']}  ->  {m['after']}")
            mutant_log.append(m)
    finally:
        os.remove(os.path.join(repo, prefix_path))
        shutil.rmtree(mutants_dir, ignore_errors=True)
        cfg = os.path.join(repo, "setup.cfg")
        if old_cfg is None:
            if os.path.exists(cfg) and "[mutmut]" in open(cfg, encoding="utf-8").read():
                os.remove(cfg)
        else:
            with open(cfg, "w", encoding="utf-8") as fh:
                fh.write(old_cfg)

    for s in per_test.values():
        n, kp = s["n_mutants"], s["killed_prefix"]
        s["raw_score"] = round(s["killed_full"] / n, 3) if n else None        # mutation score biasa
        s["prefix_score"] = round(kp / n, 3) if n else None                    # jasa implicit oracle
        # mutation score versi materi: mutant yang terbunuh oleh prefix saja dikeluarkan
        s["mutation_score"] = round(s["killed_by_oracle"] / (n - kp), 3) if n and n > kp else None
        if n >= 10 and s["killed_full"] == 0:
            s["warning"] = "tidak ada mutant yang terbunuh oleh test lengkap: periksa apakah mutant aktif"
    return list(per_test.values()), mutant_log
