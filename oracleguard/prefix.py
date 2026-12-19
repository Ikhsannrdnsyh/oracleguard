"""Membuat versi 'prefix saja' dari test: semua oracle dibuang, pemanggilan kode tetap jalan."""
import ast

from .scan import classify_call


def _keep_args(call):
    """Ganti self.assertEqual(a, b) dengan (a, b): argumen tetap dievaluasi, tidak ada pengecekan."""
    vals = list(call.args) + [k.value for k in call.keywords]
    return ast.Expr(ast.Tuple(elts=vals, ctx=ast.Load()))


def _is_raises_ctx(item):
    c = item.context_expr
    return isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in ("raises", "assertRaises",
                                                                                            "assertRaisesRegex", "warns")


class _Strip(ast.NodeTransformer):
    def visit_Assert(self, node):
        return ast.copy_location(ast.Expr(node.test), node)   # tetap dievaluasi, tidak dicek

    def visit_Expr(self, node):
        self.generic_visit(node)
        if isinstance(node.value, ast.Call) and classify_call(node.value):
            return ast.copy_location(_keep_args(node.value), node)
        return node

    def visit_With(self, node):
        self.generic_visit(node)
        if any(_is_raises_ctx(i) for i in node.items):
            # oracle exception dibuang: exception apa pun ditelan
            handler = ast.ExceptHandler(type=ast.Name("BaseException", ast.Load()), name=None, body=[ast.Pass()])
            return ast.copy_location(ast.Try(body=node.body, handlers=[handler], orelse=[], finalbody=[]), node)
        return node


def strip_oracles(source):
    tree = _Strip().visit(ast.parse(source))
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)