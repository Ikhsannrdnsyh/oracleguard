"""Modul 3 - strengthen: Claude memperkuat assertion test yang lemah, prefix tidak diubah.

Sesuai materi bagian 5: hasil divalidasi (bisa di-parse, prefix tetap, lulus pada kode PR,
mutation score dihitung ulang). Kalau gagal, Claude diberi umpan balik, maksimal 3 putaran.
Arah ini mengikuti future work TOGLL (Section IV-A): umpan balik dimasukkan ke prompt perbaikan.
"""
import ast
import json
import os
import re
import subprocess
import sys
import textwrap

from .scan import classify_call
from .verify import focal_modules, python_exe, verify_test_file

CLAUDE_BIN = os.environ.get("OG_CLAUDE_BIN", "claude")
SCHEMA = {"type": "object",
          "properties": {"test_code": {"type": "string"}, "alasan": {"type": "string"}},
          "required": ["test_code"]}

PROMPT = """You are strengthening the test oracle (the assertions) of an existing Python unit test.

Rules:
1. Do NOT change the test prefix: keep every non-assertion statement, call, argument and their order.
   You may store the return value of an existing call in a variable (for example `result = f(x)` instead of `f(x)`).
2. Only add, remove or change assertions: `assert`, `self.assertX(...)`, `pytest.raises(...)`, mock `assert_*` calls.
3. Assertions must check concrete expected values (==, pytest.approx, specific exception types, `match=`),
   based on the intended behaviour described by the docstrings and the implementation below.
4. The test must pass on the current implementation.
5. Keep the same function name and parameters. Put the complete test function (only that function,
   including decorators) in `test_code`, and one short sentence in `alasan`.

Code under test:
```python
{focal}
```

Test to strengthen (detector label: {label}):
```python
{test}
```
{feedback}"""


# ---------- memanggil Claude lewat Claude Code (memakai login langganan, tanpa API key) ----------
def ask_claude(prompt, model):
    cmd = [CLAUDE_BIN, "-p", prompt, "--output-format", "json", "--json-schema", json.dumps(SCHEMA),
           "--tools", "", "--no-session-persistence", "--model", model]
    proc = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=900)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude -p tidak mengembalikan JSON: {proc.stderr.strip()[:300]}")
    if data.get("is_error"):
        raise RuntimeError(f"claude -p error: {data.get('result')}")
    out = data.get("structured_output") or {}
    code = out.get("test_code", "")
    if not code:   # cadangan: ambil blok kode dari teks jawaban
        m = re.search(r"```(?:python)?\n(.*?)```", data.get("result", ""), re.S)
        code = m.group(1) if m else ""
    u = data.get("usage", {})
    usage = {"input_tokens": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
             + u.get("cache_creation_input_tokens", 0),
             "output_tokens": u.get("output_tokens", 0), "cost_usd": data.get("total_cost_usd", 0),
             # rincian: sebagian besar input adalah cache (prompt sistem Claude Code), bukan prompt kita
             "input_raw": u.get("input_tokens", 0), "cache_read": u.get("cache_read_input_tokens", 0),
             "cache_creation": u.get("cache_creation_input_tokens", 0)}
    return code, usage


# ---------- membaca dan mengganti fungsi test di file ----------
def _find_test(tree, name):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name:
                    return item
    return None


def _span(node):
    first = min([d.lineno for d in node.decorator_list] + [node.lineno])
    return first, node.end_lineno


def get_test_source(source, name):
    node = _find_test(ast.parse(source), name)
    a, b = _span(node)
    return textwrap.dedent("\n".join(source.splitlines()[a - 1:b])), node.col_offset


def replace_test(source, name, new_func_code):
    node = _find_test(ast.parse(source), name)
    a, b = _span(node)
    lines = source.splitlines()
    body = textwrap.indent(textwrap.dedent(new_func_code).strip("\n"), " " * node.col_offset).splitlines()
    return "\n".join(lines[:a - 1] + body + lines[b:]) + "\n"


# ---------- kode yang diuji (beserta docstring) untuk konteks prompt ----------
def _called_names(func_node):
    out = set()
    for n in ast.walk(func_node):
        if isinstance(n, ast.Call):
            out.add(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None))
    out.discard(None)
    return out


def focal_source(repo, test_source, name, max_chars=12000):
    called = _called_names(_find_test(ast.parse(test_source), name))
    parts = []
    for mod in focal_modules(repo, test_source):
        src = open(os.path.join(repo, mod), encoding="utf-8").read()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in called:
                parts.append(f"# {mod}\n" + ast.get_source_segment(src, node))
    return "\n\n".join(parts)[:max_chars] or "# (kode yang diuji tidak ditemukan)"


# ---------- validasi: prefix tidak boleh berubah ----------
class _DropOracles(ast.NodeTransformer):
    """Sisakan prefix saja: assertion dibuang, `x = f()` disamakan dengan `f()`."""

    def visit_Assert(self, node):
        return None

    def visit_Expr(self, node):
        self.generic_visit(node)
        if isinstance(node.value, ast.Call) and classify_call(node.value):
            return None
        return node

    def visit_Assign(self, node):
        self.generic_visit(node)
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call):
            return ast.copy_location(ast.Expr(node.value), node)
        return node

    def visit_With(self, node):
        self.generic_visit(node)
        if any(isinstance(i.context_expr, ast.Call) and isinstance(i.context_expr.func, ast.Attribute)
               and i.context_expr.func.attr in ("raises", "assertRaises", "assertRaisesRegex", "warns")
               for i in node.items):
            return node.body
        return node


def prefix_signature(func_code):
    tree = _DropOracles().visit(ast.parse(textwrap.dedent(func_code)))
    func = tree.body[0]
    for n in ast.walk(func):   # blok kosong setelah assertion dibuang -> pass
        for field in ("body", "orelse", "finalbody"):
            if isinstance(getattr(n, field, None), list) and field == "body" and not n.body:
                n.body = [ast.Pass()]
    ast.fix_missing_locations(tree)
    return [ast.unparse(s) for s in func.body]


# ---------- menjalankan satu test untuk melihat pesan gagalnya ----------
def run_single(repo, nodeid, timeout=120):
    proc = subprocess.run([python_exe(), "-m", "pytest", nodeid, "-q", "--tb=short", "-p", "no:cacheprovider"],
                          cwd=repo, capture_output=True, text=True, timeout=timeout,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    return proc.returncode == 0, "\n".join(proc.stdout.splitlines()[-25:])


def _survivors(mutants, name, limit=10):
    out = []
    for m in mutants:
        k = m.get("killed", {}).get(name)
        if k and not k["full"] and not k["prefix"]:
            out.append(f"- line {m['line']}: `{m['before']}`  ->  `{m['after']}`")
    return out[:limit]


# ---------- loop penguatan untuk satu test ----------
def strengthen_test(repo, test_path, name, label, mode="loop", rounds=3, model="sonnet",
                    threshold=0.5, timeout=60, log=print):
    repo = os.path.realpath(repo)
    path_abs = os.path.join(repo, test_path)
    original_file = open(path_abs, encoding="utf-8").read()
    original_test, _ = get_test_source(original_file, name)
    focal = focal_source(repo, original_file, name)
    want_prefix = prefix_signature(original_test)
    cls = next((n.name for n in ast.parse(original_file).body if isinstance(n, ast.ClassDef)
                and any(getattr(i, "name", None) == name for i in n.body)), None)
    nodeid = "::".join([test_path] + ([cls] if cls else []) + [name])

    before, _ = verify_test_file(repo, test_path, [name], timeout=timeout, log=lambda *a: None)
    result = {"test": name, "file": test_path, "label": label, "mode": mode,
              "score_before": before[0]["mutation_score"], "rounds": [], "score_after": None,
              "best_code": None, "status": "gagal", "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
              "tokens_in_raw": 0, "tokens_cache_read": 0, "tokens_cache_creation": 0, "n_calls": 0}
    max_rounds = 1 if mode == "single" else rounds
    feedback = ""
    try:
        for r in range(1, max_rounds + 1):
            prompt = PROMPT.format(focal=focal, label=label, test=original_test, feedback=feedback)
            rec = {"round": r, "ok": False, "score": None, "problem": None}
            try:
                code, usage = ask_claude(prompt, model)
            except Exception as exc:   # gangguan jaringan/login: catat dan berhenti
                rec["problem"] = str(exc)
                result["rounds"].append(rec)
                break
            result["tokens_in"] += usage["input_tokens"]
            result["tokens_out"] += usage["output_tokens"]
            result["cost_usd"] += usage["cost_usd"] or 0
            result["tokens_in_raw"] += usage["input_raw"]
            result["tokens_cache_read"] += usage["cache_read"]
            result["tokens_cache_creation"] += usage["cache_creation"]
            result["n_calls"] += 1
            rec["code"] = code

            # validasi 1: bisa di-parse dan nama fungsi sama
            try:
                tree = ast.parse(textwrap.dedent(code))
                ok_name = tree.body and getattr(tree.body[0], "name", None) == name
            except SyntaxError as exc:
                ok_name, rec["problem"] = False, f"SyntaxError: {exc}"
            if not rec["problem"] and not ok_name:
                rec["problem"] = f"test_code harus berisi satu fungsi bernama {name}"
            # validasi 2: prefix tidak berubah
            if not rec["problem"] and prefix_signature(code) != want_prefix:
                rec["problem"] = ("The test prefix was changed. Keep exactly these non-assertion statements "
                                  "in this order:\n" + "\n".join(want_prefix))
            # validasi 3: lulus pada kode PR
            if not rec["problem"]:
                with open(path_abs, "w", encoding="utf-8") as fh:
                    fh.write(replace_test(original_file, name, code))
                passed, output = run_single(repo, nodeid)
                if not passed:
                    rec["problem"] = "The test fails on the current implementation:\n" + output
            # validasi 4: mutation score dihitung ulang
            if not rec["problem"]:
                after, mutants = verify_test_file(repo, test_path, [name], timeout=timeout, log=lambda *a: None)
                score = after[0]["mutation_score"]
                rec["score"] = score
                if result["score_after"] is None or (score or 0) > (result["score_after"] or 0):
                    result["score_after"], result["best_code"] = score, code
                if score is not None and score >= threshold:
                    rec["ok"] = True
                else:
                    surv = _survivors(mutants, name)
                    rec["problem"] = (f"Mutation score is {score}, below {threshold}. "
                                      "These injected bugs were NOT detected by your assertions:\n" + "\n".join(surv))
            with open(path_abs, "w", encoding="utf-8") as fh:   # kembalikan file asli setiap putaran
                fh.write(original_file)

            result["rounds"].append({k: v for k, v in rec.items() if k != "code"} | {"code": code})
            log(f"    putaran {r}: " + ("BERHASIL" if rec["ok"] else (rec["problem"] or "").splitlines()[0])
                + (f" (score {rec['score']})" if rec["score"] is not None else ""))
            if not rec["ok"] and rec["problem"]:   # tampilkan baris error pytest ("E ...") agar penyebabnya terlihat
                for line in [x for x in rec["problem"].splitlines() if x.lstrip().startswith("E ")][:4]:
                    log(f"        {line.strip()[:160]}")
            if rec["ok"]:
                result["status"] = "berhasil"
                break
            feedback = (f"\nYour previous attempt (round {r}):\n```python\n{code}\n```\n"
                        f"Problem:\n{rec['problem']}\nPlease fix it.\n")
    finally:
        with open(path_abs, "w", encoding="utf-8") as fh:
            fh.write(original_file)
    if result["status"] != "berhasil" and result["score_after"] is not None:
        result["status"] = "membaik" if (result["score_after"] or 0) > (result["score_before"] or 0) else "gagal"
    return result