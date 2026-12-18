"""Interpret a closed, linear JSON subset. Never import or execute generated programs."""

from dataclasses import dataclass
from fractions import Fraction
from math import fsum, inf, isfinite

import highspy as hp


@dataclass(frozen=True)
class Term:
    index: int
    coef: float


@dataclass(frozen=True)
class Row:
    terms: tuple[Term, ...]
    lower: float
    upper: float

    def dot(self, values):
        return fsum(values[t.index] * t.coef for t in self.terms)


@dataclass(frozen=True)
class Variable:
    name: str
    integral: bool
    lower: float
    upper: float


@dataclass(frozen=True)
class Linear:
    variables: tuple[Variable, ...]
    rows: tuple[Row, ...]
    objective: tuple[float, ...]
    maximize: bool
    offset: float

    def evaluate(self, values):
        return self.offset + fsum(x * c for x, c in zip(values, self.objective, strict=True))

    def feasible(self, values):
        if len(values) != len(self.variables) or not all(map(isfinite, values)):
            return False
        for x, var in zip(values, self.variables, strict=True):
            if var.integral and abs(x - round(x)) > 1e-6:
                return False
            if not within(x, var.lower, var.upper):
                return False
        return all(within(r.dot(values), r.lower, r.upper) for r in self.rows)


@dataclass(frozen=True)
class Solution:
    state: str
    answer: float | None = None
    values: tuple[float, ...] = ()


def within(x, lo, hi):
    if not isfinite(x):
        return False
    return x >= lo - 1e-6 * max(1, abs(lo)) - 1e-6 and x <= hi + 1e-6 * max(1, abs(hi)) + 1e-6


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("non-numeric coefficient")
    if isinstance(value, str):
        if len(value) > 128:
            raise ValueError("unexpected coefficient format")
        value = float(Fraction(value)) if "/" in value else float(value)
    if not isfinite(value) or abs(value) >= 1e15 or 0 < abs(value) <= 1e-12:
        raise ValueError("coefficient outside supported scale")
    return float(value)


def read_model(data):
    """Reject unknown fields with mathematical meaning rather than silently dropping them."""
    if not isinstance(data, dict) or set(data) - {
        "name",
        "variables",
        "constraints",
        "objective",
        "description",
    }:
        raise ValueError("unsupported formulation")
    variables = []
    ids = {}
    for var in data["variables"]:
        if not isinstance(var, dict) or set(var) - {"name", "type", "lb", "ub", "description"}:
            raise ValueError("unsupported variable")
        name = var["name"]
        kind = var["type"]
        if (
            not isinstance(name, str)
            or not name
            or name in ids
            or kind not in ("real", "int", "bool")
        ):
            raise ValueError("variable name or domain")
        a = -inf if var.get("lb") is None else number(var["lb"])
        b = inf if var.get("ub") is None else number(var["ub"])
        if kind == "bool":
            a, b = max(a, 0), min(b, 1)
        if a > b:
            raise ValueError("inverted bounds")
        ids[name] = len(ids)
        variables.append(Variable(name, kind != "real", a, b))
    if not variables:
        raise ValueError("no variables")

    def expressions(expr):
        coefficients = {}
        if not isinstance(expr, list) or not expr:
            raise ValueError("empty or non-linear expression")
        for term in expr:
            if not isinstance(term, dict) or set(term) != {"coef", "var"}:
                raise ValueError("unsupported term")
            index = ids[term["var"]]
            coefficients.setdefault(index, []).append(number(term["coef"]))
        return tuple(
            Term(i, number(fsum(v))) for i, v in sorted(coefficients.items()) if fsum(v) != 0
        )

    rows = []
    for row in data["constraints"]:
        if not isinstance(row, dict) or set(row) - {
            "name",
            "lhs",
            "op",
            "rhs",
            "constant",
            "description",
        }:
            raise ValueError("bad row")
        if row["op"] not in ("<=", ">=", "=="):
            raise ValueError("unsupported comparison")
        rhs = number(row["rhs"]) - number(row.get("constant", 0))
        rows.append(
            Row(
                expressions(row["lhs"]),
                -inf if row["op"] == "<=" else rhs,
                inf if row["op"] == ">=" else rhs,
            )
        )
    obj = data["objective"]
    if (
        not isinstance(obj, dict)
        or set(obj) - {"name", "lhs", "sense", "constant", "description"}
        or obj["sense"] not in {"min", "max"}
    ):
        raise ValueError("invalid objective")
    c = [0.0] * len(ids)
    for t in expressions(obj["lhs"]):
        c[t.index] = t.coef
    return Linear(
        tuple(variables),
        tuple(rows),
        tuple(c),
        obj["sense"] == "max",
        number(obj.get("constant", 0)),
    )


def parse(data):
    try:
        return read_model(data)
    except (TypeError, KeyError, ValueError, ZeroDivisionError, OverflowError):
        return None


def solve(model):
    """Compute an optimum with HiGHS; independently evaluate the returned values."""
    s = hp.Highs()
    for option, value in [
        ("output_flag", False),
        ("threads", 1),
        ("random_seed", 0),
        ("mip_max_nodes", 10000),
        ("time_limit", 10.0),
        ("mip_rel_gap", 1e-9),
        ("mip_abs_gap", 1e-9),
        ("small_matrix_value", 1e-12),
        ("allow_unbounded_or_infeasible", False),
    ]:
        if s.setOptionValue(option, value) != hp.HighsStatus.kOk:
            raise RuntimeError(f"unsupported HiGHS option: {option}")
    lp = hp.HighsLp()
    lp.num_col_, lp.num_row_ = len(model.variables), len(model.rows)
    lp.col_cost_ = model.objective
    lp.col_lower_ = [v.lower for v in model.variables]
    lp.col_upper_ = [v.upper for v in model.variables]
    lp.row_lower_ = [r.lower for r in model.rows]
    lp.row_upper_ = [r.upper for r in model.rows]
    if any(v.integral for v in model.variables):
        lp.integrality_ = [
            hp.HighsVarType.kInteger if v.integral else hp.HighsVarType.kContinuous
            for v in model.variables
        ]
    lp.sense_ = hp.ObjSense.kMaximize if model.maximize else hp.ObjSense.kMinimize
    lp.offset_ = model.offset
    lp.a_matrix_.format_ = hp.MatrixFormat.kRowwise
    offsets = [0]
    for r in model.rows:
        offsets.append(offsets[-1] + len(r.terms))
    lp.a_matrix_.start_ = offsets
    lp.a_matrix_.index_ = [t.index for r in model.rows for t in r.terms]
    lp.a_matrix_.value_ = [t.coef for r in model.rows for t in r.terms]
    if s.passModel(lp) != hp.HighsStatus.kOk:
        return Solution("unsupported_matrix")
    if s.run() == hp.HighsStatus.kError:
        return Solution("solver_error")
    status = s.getModelStatus()
    if status != hp.HighsModelStatus.kOptimal:
        return Solution(status.name[1:].lower())
    values = tuple(s.getSolution().col_value)
    if not model.feasible(values):
        return Solution("residual")
    obj = model.evaluate(values)
    if not isfinite(obj) or abs(s.getObjectiveValue() - obj) > 1e-6 * max(1, abs(obj)):
        return Solution("residual")
    return Solution("optimal", obj, values)
