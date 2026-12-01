"""Safe symbolic calculator built on SymPy (no eval of arbitrary Python)."""
from __future__ import annotations

import re

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

_TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)
_x, _y, _z, _n = sp.symbols("x y z n")
_ALLOWED = {
    "sqrt": sp.sqrt, "log": sp.log, "ln": sp.log, "exp": sp.exp, "sin": sp.sin, "cos": sp.cos,
    "tan": sp.tan, "asin": sp.asin, "acos": sp.acos, "atan": sp.atan, "pi": sp.pi, "E": sp.E,
    "factorial": sp.factorial, "binomial": sp.binomial, "gcd": sp.gcd, "lcm": sp.lcm, "abs": sp.Abs,
    "floor": sp.floor, "ceiling": sp.ceiling, "Rational": sp.Rational, "solve": sp.solve,
    "Eq": sp.Eq, "diff": sp.diff, "integrate": sp.integrate, "simplify": sp.simplify,
    "expand": sp.expand, "factor": sp.factor, "limit": sp.limit, "oo": sp.oo, "Sum": sp.summation,
    "x": _x, "y": _y, "z": _z, "n": _n,
}
_GLOBALS: dict = {k: getattr(sp, k) for k in dir(sp) if not k.startswith("_")}
_GLOBALS.update(_ALLOWED)
_GLOBALS["__builtins__"] = {}
_BANNED = re.compile(r"__|import|lambda|exec|eval|open|os\.|sys\.|subprocess|getattr|globals|locals")


def calculate(expression: str) -> str:
    expr = expression.strip().replace("×", "*").replace("÷", "/").replace("−", "-")
    expr = re.sub(r"(\d),(\d{3})", r"\1\2", expr)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", expr)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    if len(expr) > 300 or _BANNED.search(expr):
        raise ValueError("expression not allowed")
    result = parse_expr(expr, local_dict=_ALLOWED, global_dict=_GLOBALS,
                        transformations=_TRANSFORMS, evaluate=True)
    if isinstance(result, (list, tuple, dict)):
        return str(result)
    if getattr(result, "is_number", False):
        val = sp.N(result, 12)
        if val.is_real:
            f = float(val)
            if f.is_integer() and abs(f) < 1e15:
                return str(int(f))
            return f"{f:.10g}"
        return str(val)
    return str(sp.simplify(result))


_LEAD = re.compile(
    r"^\s*(?:hey\s+|please\s+|quick(?:ly)?\s*:?\s*)*(?:what\s+is|what's|whats|calculate|compute|evaluate|"
    r"solve|how\s+much\s+is|find)\s*", re.I)
_PURE = re.compile(r"^[\d\s.+\-*/()^%×÷−,]+$")


def try_direct(query: str) -> tuple[str, str] | None:
    """If the query is pure arithmetic, return (expression, result) — no LLM needed."""
    q = _LEAD.sub("", query.strip()).rstrip("?=. ").strip()
    q = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", "*", q)
    q_pct = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", q)
    if not q or not _PURE.match(q_pct):
        return None
    if not re.search(r"\d\s*[+\-*/^%×÷−]\s*[\d(]|\)\s*[+\-*/^]", q_pct):
        return None
    try:
        return q, calculate(q)
    except Exception:
        return None


SCHEMA = {
    "type": "function",
    "function": {
        "name": "calculator",
        "description": "Evaluate an exact math expression with SymPy. Use for ANY arithmetic, percentages, "
        "algebra (solve(Eq(2*x+3, 11), x)), calculus, factorials, or unit arithmetic. Input must be a single "
        "expression, e.g. '(1250*0.18)+45' or 'solve(Eq(3*x-7, 20), x)'.",
        "parameters": {
            "type": "object",
            "properties": {"expression": {"type": "string", "description": "math expression"}},
            "required": ["expression"],
        },
    },
}
