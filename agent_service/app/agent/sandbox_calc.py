"""Isolated arithmetic on projected session rows. The child receives only JSON on stdin."""

import ast
import json
import math
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from types import MappingProxyType, SimpleNamespace


def analyze(code, datasets):
    payload = json.dumps([code, datasets], allow_nan=False).encode()
    if len(payload) > 8_000_000:
        raise ValueError("输入过大，请先筛选结果。")
    try:
        proc = subprocess.run([sys.executable, "-I", "-S", "-B", __file__], input=payload,
                              cwd="/", env={}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=3.0, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("分析超过 3 秒，已停止。") from None
    if proc.returncode:
        raise ValueError("分析语法、资源或输出超出允许范围，请检查公式。")
    return json.loads(proc.stdout)


_FUNCTIONS = {
    f.__name__: f for f in (abs, all, any, bool, dict, enumerate, float, int, len, list, max, min, range,
                            reversed, round, set, sorted, str, sum, tuple, zip, Decimal, Counter, defaultdict,
                            date, timedelta)
}
_MODULES = {
    "math": (math, "sqrt ceil floor log log10 exp fabs fsum isfinite pi e"),
    "statistics": (statistics, "mean median mode stdev variance"),
    "json": (json, "loads dumps"),
}
_CONSTANTS = {
    key: SimpleNamespace(**{field: getattr(module, field) for field in fields.split()})
    for key, (module, fields) in _MODULES.items()
}
_CONSTANTS.update(ROUND_HALF_UP=ROUND_HALF_UP, collections=SimpleNamespace(defaultdict=defaultdict, Counter=Counter),
                  datetime=SimpleNamespace(date=date, timedelta=timedelta))
_ATTRS = set(("get keys values items copy append extend add setdefault most_common quantize normalize "
              "upper lower strip startswith endswith split join replace year month day days isoformat fromisoformat "
              "defaultdict Counter date timedelta").split())
for _, names in _MODULES.values():
    _ATTRS.update(names.split())

_NODES = (
    ast.Module, ast.Assign, ast.AugAssign, ast.Name, ast.Load, ast.Store, ast.Constant, ast.Expr,
    ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Subscript, ast.Slice, ast.Attribute, ast.Call, ast.keyword,
    ast.For, ast.While, ast.If, ast.IfExp, ast.Break, ast.Continue, ast.Pass, ast.comprehension,
    ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp, ast.Compare, ast.Eq, ast.NotEq, ast.Gt,
    ast.GtE, ast.Lt, ast.LtE, ast.In, ast.NotIn, ast.Is, ast.IsNot, ast.BoolOp, ast.Or, ast.And,
    ast.UnaryOp, ast.USub, ast.UAdd, ast.Not, ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv,
)


def _validate(tree):
    protected = {*_FUNCTIONS, *_CONSTANTS, "rows", "datasets"}
    for node in ast.walk(tree):
        if type(node) not in _NODES:
            raise ValueError
        if isinstance(node, ast.Name):
            if node.id.startswith("_") or isinstance(node.ctx, ast.Store) and node.id in protected:
                raise ValueError
        if isinstance(node, ast.Attribute) and (node.attr not in _ATTRS or not isinstance(node.ctx, ast.Load)):
            raise ValueError
        if isinstance(node, ast.keyword) and (not node.arg or node.arg.startswith("_")):
            raise ValueError
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Attribute)
                or isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS):
            raise ValueError
        if isinstance(node, ast.comprehension) and node.is_async:
            raise ValueError
        if isinstance(node, ast.Constant) and type(node.value) not in (int, float, str, bool, type(None)):
            raise ValueError


def _range(*args):
    sequence = range(*args)
    if len(sequence) > 100_000:
        raise ValueError
    return sequence


def _multiply(left, right):
    for value, n in ((left, right), (right, left)):
        if isinstance(value, (str, list, tuple)) and (type(n) is not int or len(value) * n > 100_000):
            raise ValueError
    return left * right


class _BoundSequences(ast.NodeTransformer):
    """Check sequence repetition before allocation, including on macOS without RLIMIT_AS."""

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Mult):
            return ast.copy_location(ast.Call(ast.Name("_multiply", ast.Load()), [node.left, node.right], []), node)
        return node

    def visit_AugAssign(self, node):
        if isinstance(node.op, ast.Mult):
            if not isinstance(node.target, ast.Name):
                raise ValueError
            product = ast.BinOp(ast.Name(node.target.id, ast.Load()), ast.Mult(), node.value)
            return ast.copy_location(ast.Assign([node.target], self.visit(product)), node)
        return self.generic_visit(node)


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(map(_freeze, value))
    return value


def _scalar(value):
    if isinstance(value, Decimal) and value.is_finite():
        value = str(value)
    if isinstance(value, date):
        value = value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError
    if type(value) not in (str, int, float, bool, type(None)) or len(str(value)) > 1000:
        raise ValueError
    return value


def _record(row):
    if not isinstance(row, (dict, MappingProxyType)) or len(row) > 50:
        raise ValueError
    if any(type(k) is not str or not 0 < len(k) <= 64 or k.startswith("_") for k in row):
        raise ValueError
    return {k: _scalar(v) for k, v in row.items()}


def _child():
    import resource

    # Cap address space where supported, in addition to the parent wall clock deadline.
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    code, inputs = json.load(sys.stdin)
    tree = ast.parse(code)
    _validate(tree)
    tree = ast.fix_missing_locations(_BoundSequences().visit(tree))
    datasets = {}
    for i, (ref, data) in enumerate(inputs.items(), 1):
        datasets[ref] = datasets[f"ds{i}"] = _freeze(data)
    scope = {"__builtins__": {}, **_FUNCTIONS, **_CONSTANTS, "range": _range, "_multiply": _multiply,
             "datasets": MappingProxyType(datasets), "rows": datasets["ds1"]}
    if sys.platform == "darwin":
        def check_memory(frame, event, arg):
            if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss > 192 << 20:
                raise MemoryError
            return check_memory
        sys.settrace(check_memory)
    try:
        exec(compile(tree, "<analysis>", "exec"), scope)
    finally:
        sys.settrace(None)
    output = scope["result"]
    if isinstance(output, list):
        output = {"rows": output}
    rows = output["rows"]
    if not isinstance(rows, list) or len(rows) > 500:
        raise ValueError
    title = output.get("title", "")
    if type(title) is not str or len(title) > 120:
        raise ValueError
    records = [_record(row) for row in rows]
    if len({k for row in records for k in row}) > 50:
        raise ValueError
    raw = json.dumps(dict(rows=records, summary=_record(output.get("summary", {})), title=title),
                     allow_nan=False).encode()
    if len(raw) > 2_000_000:
        raise ValueError
    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    _child()
