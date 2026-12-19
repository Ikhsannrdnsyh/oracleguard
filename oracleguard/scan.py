"""Modul 1 - Detektor weak oracle berbasis AST untuk test pytest/unittest."""
import ast
import json
import sys
from dataclasses import dataclass, field, asdict

# Label mengikuti tabel 2.3 materi. Nilai < WEAK_BELOW dianggap lemah.
STRENGTH = {
    "NO_ORACLE": 0,        # tanpa oracle: hanya memanggil fungsi (implicit oracle)
    "TRIVIAL": 0,          # assert True
    "EXISTENCE_ONLY": 1,   # assert x, assert x is not None, assert a != b
    "MOCK_ONLY": 1,        # m.assert_called_once() tanpa cek argumen
    "BROAD_EXCEPTION": 1,  # pytest.raises(Exception)
    "TYPE_ONLY": 2,        # isinstance(x, dict), len(x) > 0
    "STRONG": 3,           # memeriksa nilai atau exception yang spesifik
}
WEAK_BELOW = 3

UNITTEST_KIND = {
    "assertIsNotNone": "EXISTENCE_ONLY",
    "assertNotEqual": "EXISTENCE_ONLY",
    "assertIsNot": "EXISTENCE_ONLY",
    "assertIsInstance": "TYPE_ONLY",
    "assertNotIsInstance": "TYPE_ONLY",
}
MOCK_WEAK = {"assert_called", "assert_called_once"}
MOCK_STRONG = {"assert_called_with", "assert_called_once_with", "assert_any_call",
               "assert_has_calls", "assert_not_called"}
BROAD_EXC = {"Exception", "BaseException"}


@dataclass
class Oracle:
    kind: str
    line: int
    code: str


@dataclass
class TestResult:
    file: str
    name: str
    start: int
    end: int
    label: str = "NO_ORACLE"
    weak: bool = True
    n_assertions: int = 0
    oracles: list = field(default_factory=list)


def _is_len_call(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"


def _is_type_call(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "type"


def _is_small_int(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, int) and node.value in (0, 1)


def classify_expr(e):
    """Klasifikasi ekspresi di dalam `assert <e>`."""
    if isinstance(e, ast.BoolOp):
        parts = [classify_expr(v) for v in e.values]
        pick = max if isinstance(e.op, ast.And) else min
        return pick(parts, key=lambda k: STRENGTH[k])
    if isinstance(e, ast.Constant):
        return "TRIVIAL" if bool(e.value) else "STRONG"   # assert False = sengaja gagal
    if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
        inner = e.operand
        return "STRONG" if isinstance(inner, ast.Call) else "EXISTENCE_ONLY"
    if isinstance(e, ast.Call):
        if isinstance(e.func, ast.Name) and e.func.id in ("isinstance", "issubclass", "callable", "hasattr"):
            return "TYPE_ONLY"
        return "STRONG"   # predikat program, mis. assert keranjang.is_valid()
    if isinstance(e, (ast.Name, ast.Attribute, ast.Subscript)):
        return "EXISTENCE_ONLY"   # hanya cek truthy
    if isinstance(e, ast.Compare) and len(e.ops) == 1:
        op, left, right = e.ops[0], e.left, e.comparators[0]
        if isinstance(op, ast.IsNot) and isinstance(right, ast.Constant) and right.value is None:
            return "EXISTENCE_ONLY"
        if isinstance(op, (ast.IsNot, ast.NotEq)):
            return "EXISTENCE_ONLY"   # hanya memastikan "tidak sama", tidak memeriksa nilainya
        if _is_type_call(left) or _is_type_call(right):
            return "TYPE_ONLY"
        # len(x) > 0, len(x) >= 1, len(x) != 0
        if _is_len_call(left) and isinstance(op, (ast.Gt, ast.GtE)) and _is_small_int(right):
            return "TYPE_ONLY"
        if isinstance(op, (ast.Eq, ast.Is, ast.In, ast.NotIn)):
            return "STRONG"
        return "STRONG"   # <, <=, >, >= terhadap nilai tertentu
    if isinstance(e, ast.Compare):
        return "STRONG"   # rantai perbandingan a < b < c
    return "STRONG"

# pytest-check: check.equal(a, b), check.is_in(a, b), ...  (https://pypi.org/project/pytest-check/)
PYTEST_CHECK_ALIASES = {"check", "pytest_check"}
_CHECK_CMP = {"equal": ast.Eq, "not_equal": ast.NotEq, "is_": ast.Is, "is_not": ast.IsNot,
              "is_in": ast.In, "is_not_in": ast.NotIn, "greater": ast.Gt, "greater_equal": ast.GtE,
              "less": ast.Lt, "less_equal": ast.LtE}


def _classify_pytest_check(name, args):
    """Ubah panggilan pytest-check menjadi ekspresi `assert` yang setara, lalu nilai dengan aturan yang sama."""
    if name in _CHECK_CMP and len(args) >= 2:
        return classify_expr(ast.Compare(left=args[0], ops=[_CHECK_CMP[name]()], comparators=[args[1]]))
    if name in ("is_none", "is_not_none") and args:
        op = ast.Is() if name == "is_none" else ast.IsNot()
        return classify_expr(ast.Compare(left=args[0], ops=[op], comparators=[ast.Constant(None)]))
    if name in ("is_instance", "is_not_instance") and len(args) >= 2:
        return classify_expr(ast.Call(func=ast.Name("isinstance", ast.Load()), args=list(args[:2]), keywords=[]))
    if name == "is_true" and args:
        return classify_expr(args[0])
    if name == "is_false" and args:
        return classify_expr(ast.UnaryOp(op=ast.Not(), operand=args[0]))
    if name in ("almost_equal", "not_almost_equal", "between", "between_equal"):
        return "STRONG"
    return None

def classify_call(call):
    """Klasifikasi panggilan fungsi yang merupakan oracle. None = bukan oracle."""
    f = call.func
    name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)
    if name is None:
        return None
    # unittest: self.assertXxx(...)
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "self" \
            and name.startswith("assert"):
        if name in UNITTEST_KIND:
            return UNITTEST_KIND[name]
        if name in ("assertTrue", "assertFalse") and call.args:
            return classify_expr(call.args[0])   # dinilai seperti isi `assert`
        if name in ("assertGreater", "assertGreaterEqual") and len(call.args) >= 2 \
                and _is_len_call(call.args[0]) and _is_small_int(call.args[1]):
            return "TYPE_ONLY"
        if name in ("assertRaises", "assertRaisesRegex") and call.args:
            exc = call.args[0]
            if isinstance(exc, ast.Name) and exc.id in BROAD_EXC:
                return "BROAD_EXCEPTION"
        return "STRONG"
    # pytest-check: check.equal(...), check.is_not_none(...), dst.
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in PYTEST_CHECK_ALIASES:
        kind = _classify_pytest_check(name, call.args)
        if kind:
            return kind
    # mock
    if name in MOCK_WEAK:
        return "MOCK_ONLY"
    if name in MOCK_STRONG:
        return "STRONG"
    # pytest.raises / pytest.warns / pytest.approx tidak berdiri sendiri
    if name == "raises" and isinstance(f, ast.Attribute):
        if call.args and isinstance(call.args[0], ast.Name) and call.args[0].id in BROAD_EXC \
                and not any(k.arg == "match" for k in call.keywords):
            return "BROAD_EXCEPTION"
        return "STRONG"
    if name == "fail" and isinstance(f, ast.Attribute):
        return "STRONG"
    # helper buatan proyek (assert_xxx, check_xxx): dianggap kuat supaya tidak salah tandai
    if name.startswith(("assert", "check_", "verify_", "expect_")):
        return "STRONG"
    return None


def analyze_test(func, path, source):
    res = TestResult(file=path, name=func.name, start=func.lineno, end=func.end_lineno)
    for node in ast.walk(func):
        kind = None
        if isinstance(node, ast.Assert):
            kind = classify_expr(node.test)
        elif isinstance(node, ast.Call):
            kind = classify_call(node)
        if kind:
            res.oracles.append(Oracle(kind, node.lineno, ast.get_source_segment(source, node) or ""))
    res.n_assertions = len(res.oracles)
    if res.oracles:
        best = max(res.oracles, key=lambda o: STRENGTH[o.kind])
        res.label = best.kind
    res.weak = STRENGTH[res.label] < WEAK_BELOW
    return res


def iter_tests(tree):
    """Fungsi test_* di level modul dan di dalam class Test*."""
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            yield node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                    yield item


def scan_file(path, only_lines=None):
    """only_lines: set nomor baris yang berubah di PR; None = semua test."""
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    return scan_source(source, path, only_lines)


def scan_source(source, path, only_lines=None):
    """Sama dengan scan_file, tapi menerima isi file langsung (dipakai untuk git show)."""
    tree = ast.parse(source)
    results = []
    for func in iter_tests(tree):
        if only_lines is not None and not any(func.lineno <= ln <= func.end_lineno for ln in only_lines):
            continue
        results.append(analyze_test(func, path, source))
    return results


def summarize(results):
    n = len(results)
    weak = sum(r.weak for r in results)
    return {
        "n_tests": n,
        "n_weak": weak,
        "weak_ratio": round(weak / n, 3) if n else None,
        "mean_assertions": round(sum(r.n_assertions for r in results) / n, 3) if n else None,
    }


if __name__ == "__main__":
    all_results = []
    for p in sys.argv[1:]:
        all_results += scan_file(p)
    for r in all_results:
        flag = "LEMAH" if r.weak else "kuat "
        print(f"[{flag}] {r.name:<28} {r.label:<16} assertions={r.n_assertions}")
    print(json.dumps(summarize(all_results), indent=2))