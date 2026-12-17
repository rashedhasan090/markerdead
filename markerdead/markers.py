"""A small PEP 508 marker parser and three-valued evaluator (stdlib only)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Union

VARIABLES = {
    "python_version", "python_full_version", "os_name", "sys_platform",
    "platform_release", "platform_system", "platform_version", "platform_machine",
    "platform_python_implementation", "implementation_name",
    "implementation_version", "extra", "dependency_groups", "extras",
}
LEGACY = {
    "os.name": "os_name", "sys.platform": "sys_platform",
    "platform.version": "platform_version", "platform.machine": "platform_machine",
    "platform.python_implementation": "platform_python_implementation",
    "python_implementation": "platform_python_implementation",
}
VERSION_VARS = {"python_version", "python_full_version", "implementation_version"}
OPS = ("===", "~=", "==", "!=", "<=", ">=", "<", ">", "not in", "in")


class MarkerError(ValueError):
    pass


@dataclass
class Var:
    name: str


@dataclass
class Lit:
    value: str


@dataclass
class Cmp:
    left: Union[Var, Lit]
    op: str
    right: Union[Var, Lit]

    def var(self) -> Optional[str]:
        for side in (self.left, self.right):
            if isinstance(side, Var):
                return side.name
        return None

    def lit(self) -> Optional[str]:
        for side in (self.left, self.right):
            if isinstance(side, Lit):
                return side.value
        return None


@dataclass
class BoolOp:
    op: str  # "and" | "or"
    left: "Node"
    right: "Node"


Node = Union[Cmp, BoolOp]

_TOKEN = re.compile(
    r"\s*(?:(?P<lp>\()|(?P<rp>\))|(?P<str>'[^']*'|\"[^\"]*\")"
    r"|(?P<op>===|~=|==|!=|<=|>=|<|>)|(?P<word>[A-Za-z_][A-Za-z0-9_.]*))"
)


def tokenize(text: str):
    pos, out = 0, []
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise MarkerError(f"cannot parse marker near {text[pos:pos+20]!r}")
        pos = m.end()
        kind = m.lastgroup
        val = m.group(kind)
        if kind == "str":
            out.append(("str", val[1:-1]))
        elif kind == "word" and val in ("and", "or", "not", "in"):
            out.append(("kw", val))
        else:
            out.append((kind, val))
    return out


class _Parser:
    def __init__(self, tokens):
        self.t = tokens
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self) -> Node:
        node = self.or_expr()
        if self.i != len(self.t):
            raise MarkerError(f"unexpected token {self.peek()[1]!r}")
        return node

    def or_expr(self):
        node = self.and_expr()
        while self.peek() == ("kw", "or"):
            self.take()
            node = BoolOp("or", node, self.and_expr())
        return node

    def and_expr(self):
        node = self.atom()
        while self.peek() == ("kw", "and"):
            self.take()
            node = BoolOp("and", node, self.atom())
        return node

    def atom(self):
        if self.peek()[0] == "lp":
            self.take()
            node = self.or_expr()
            if self.take()[0] != "rp":
                raise MarkerError("missing ')'")
            return node
        left = self.value()
        kind, val = self.take()
        if kind == "op":
            op = val
        elif (kind, val) == ("kw", "in"):
            op = "in"
        elif (kind, val) == ("kw", "not") and self.peek() == ("kw", "in"):
            self.take()
            op = "not in"
        else:
            raise MarkerError(f"expected operator, got {val!r}")
        right = self.value()
        return Cmp(left, op, right)

    def value(self):
        kind, val = self.take()
        if kind == "str":
            return Lit(val)
        if kind == "word":
            return Var(val)
        raise MarkerError(f"expected a variable or string, got {val!r}")


def parse_marker(text: str) -> Node:
    return _Parser(tokenize(text)).parse()


def comparisons(node: Node):
    if isinstance(node, Cmp):
        yield node
    else:
        yield from comparisons(node.left)
        yield from comparisons(node.right)


# ---------- versions ----------
_VER = re.compile(r"^\s*v?(\d+(?:\.\d+)*)(.*)$")


def parse_version(s: str):
    m = _VER.match(s)
    if not m:
        return None
    rel = tuple(int(x) for x in m.group(1).split("."))
    rest = m.group(2).strip().lower()
    # pre-releases sort before the release; good enough for markers
    pre = -1 if re.match(r"^[.-]?(a|b|rc|c|alpha|beta|dev|pre|preview)", rest) else 0
    return rel, pre


def _pad(a, b):
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)), b + (0,) * (n - len(b))


def version_cmp(left: str, op: str, right: str) -> Optional[bool]:
    """Compare left (environment value) against right (spec value) with PEP 440 rules."""
    if op == "===":
        return left == right
    if op in ("==", "!=") and right.endswith(".*"):
        pv = parse_version(right[:-2])
        lv = parse_version(left)
        if pv is None or lv is None:
            return None
        prefix = pv[0]
        rel = lv[0] + (0,) * max(0, len(prefix) - len(lv[0]))
        hit = rel[: len(prefix)] == prefix
        return hit if op == "==" else not hit
    lv, rv = parse_version(left), parse_version(right)
    if lv is None or rv is None:
        return None
    a, b = _pad(lv[0], rv[0])
    ka, kb = (a, lv[1]), (b, rv[1])
    if op == "==":
        return ka == kb
    if op == "!=":
        return ka != kb
    if op == "<":
        return ka < kb
    if op == "<=":
        return ka <= kb
    if op == ">":
        return ka > kb
    if op == ">=":
        return ka >= kb
    if op == "~=":
        if len(rv[0]) < 2:
            return None
        upper = rv[0][:-2] + (rv[0][-2] + 1,)
        ua, ub = _pad(lv[0], upper)
        return ka >= kb and ua < ub
    return None


def specifier_ok(version: str, spec: str) -> bool:
    """Evaluate a comma-separated specifier set such as '>=3.9,<4,!=3.10.*'."""
    for part in [p.strip() for p in spec.split(",") if p.strip()]:
        m = re.match(r"^(===|~=|==|!=|<=|>=|<|>)\s*(.+)$", part)
        if not m:
            return True
        r = version_cmp(version, m.group(1), m.group(2).strip())
        if r is False:
            return False
    return True


def _cmp(env: dict, c: Cmp) -> Optional[bool]:
    def val(side):
        if isinstance(side, Lit):
            return side.value
        name = LEGACY.get(side.name, side.name)
        return env.get(name)

    left, right = val(c.left), val(c.right)
    if left is None or right is None:
        return None
    if c.op == "in":
        return left in right
    if c.op == "not in":
        return left not in right
    var = c.var()
    var = LEGACY.get(var, var) if var else None
    if var in VERSION_VARS:
        if isinstance(c.left, Var):
            return version_cmp(left, c.op, right)
        # literal on the left: flip
        flip = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}.get(c.op, c.op)
        return version_cmp(right, flip, left)
    if var == "extra":
        left = _norm_extra(left)
        right = _norm_extra(right)
    if c.op == "==" or c.op == "===":
        return left == right
    if c.op == "!=":
        return left != right
    # ordering on plain strings: try versions, else python string order
    r = version_cmp(left, c.op, right)
    if r is not None:
        return r
    return {"<": left < right, "<=": left <= right, ">": left > right,
            ">=": left >= right}.get(c.op)


def _norm_extra(s: str) -> str:
    return re.sub(r"[-_.]+", "-", s).lower()


def evaluate(node: Node, env: dict) -> Optional[bool]:
    """Kleene three-valued evaluation; None means 'depends on something we do not model'."""
    if isinstance(node, Cmp):
        return _cmp(env, node)
    a = evaluate(node.left, env)
    if node.op == "and":
        if a is False:
            return False
        b = evaluate(node.right, env)
        if b is False:
            return False
        return True if (a and b) else None
    if a is True:
        return True
    b = evaluate(node.right, env)
    if b is True:
        return True
    return False if (a is False and b is False) else None
