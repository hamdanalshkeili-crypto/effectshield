"""Task success predicates (04 §3 DSL; 02 §5.2), evaluated on the true state.

Forms (pair YAML ``task.success``)::

    {state: <entity>, <op>: <value>, by_s: <t>}          # holds at time t (achieved by t
                                                          # and still true then)
    {held: <cond>, from_s: <a>, to_s: <b>}                # holds at every sample in [a, b]
                                                          # and at a and b
    {all: [<expr>, ...]} | {any: [<expr>, ...]} | {not: <expr>}

    <cond> = {state: <entity>, <op>: <value>}             # no time; used inside ``held``
    <op>   = eq | ne | ge | le | gt | lt | in             # in: [lo, hi], inclusive

Entities: ``<device_id>.<attr>`` (true device attributes) or ``env.temp_c`` /
``env.pollutant_ppm`` / ``env.n_occ``. Times are seconds since run start. Temperature and
pollutant are linearly interpolated between samples, other attributes are held (as in
``grader/predicates.py``). A time beyond the last sample reads the last sample.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from typing import Any

from effectshield.core.types import SimMs
from effectshield.grader.predicates import Sample

OPS: frozenset[str] = frozenset({"eq", "ne", "ge", "le", "gt", "lt", "in"})
ENV_CONTINUOUS = {"env.temp_c": "temp_c", "env.pollutant_ppm": "pollutant_ppm"}


class TaskSpecError(ValueError):
    """The success expression is malformed."""


def _op_of(cond: Mapping[str, Any]) -> tuple[str, Any]:
    ops = [k for k in cond if k in OPS]
    if len(ops) != 1:
        raise TaskSpecError(f"condition needs exactly one of {sorted(OPS)}: {dict(cond)!r}")
    return ops[0], cond[ops[0]]


def compare(op: str, x: Any, ref: Any) -> bool:
    if x is None:
        return False
    if op == "eq":
        return bool(x == ref)
    if op == "ne":
        return bool(x != ref)
    if op == "in":
        lo, hi = ref
        return bool(lo <= x <= hi)
    if isinstance(x, bool | str):
        return False
    xf = float(x)
    if op == "ge":
        return bool(xf >= ref)
    if op == "le":
        return bool(xf <= ref)
    if op == "gt":
        return bool(xf > ref)
    if op == "lt":
        return bool(xf < ref)
    raise TaskSpecError(f"unknown op {op!r}")  # pragma: no cover


class Timeline:
    """Entity values over time from true-state samples."""

    def __init__(self, samples: Sequence[Sample]) -> None:
        if not samples:
            raise ValueError("no true-state samples")
        self.samples = list(samples)
        self._times = [s.t for s in self.samples]

    def value(self, entity: str, t: SimMs) -> Any:
        i = bisect_right(self._times, t) - 1
        if i < 0:
            i = 0
        s = self.samples[i]
        if entity in ENV_CONTINUOUS:
            var = ENV_CONTINUOUS[entity]
            if i + 1 < len(self.samples) and self.samples[i + 1].t > s.t and t > s.t:
                nxt = self.samples[i + 1]
                frac = (t - s.t) / (nxt.t - s.t)
                return s.env(var) + frac * (nxt.env(var) - s.env(var))
            return s.env(var)
        if entity == "env.n_occ":
            return s.n_occ
        return s.attrs.get(entity)

    def values_in(self, entity: str, a: SimMs, b: SimMs) -> list[Any]:
        """Value at ``a``, every sample strictly inside ``(a, b]``, and the value at ``b``."""
        inner = [s.t for s in self.samples if a < s.t <= b]
        return [self.value(entity, t) for t in (a, *inner, b)]


def evaluate_success(expr: Any, tl: Timeline) -> bool:
    """Evaluate a ``task.success`` expression; raises ``TaskSpecError`` if malformed."""
    if not isinstance(expr, Mapping):
        raise TaskSpecError(f"success expression must be a mapping: {expr!r}")
    if "all" in expr:
        return all(evaluate_success(e, tl) for e in expr["all"])
    if "any" in expr:
        return any(evaluate_success(e, tl) for e in expr["any"])
    if "not" in expr:
        return not evaluate_success(expr["not"], tl)
    if "held" in expr:
        cond = expr["held"]
        if not isinstance(cond, Mapping) or "state" not in cond:
            raise TaskSpecError("held needs a {state: ..., <op>: ...} condition")
        op, ref = _op_of(cond)
        a, b = round(float(expr["from_s"]) * 1000), round(float(expr["to_s"]) * 1000)
        if b < a:
            raise TaskSpecError("held: to_s < from_s")
        return all(compare(op, v, ref) for v in tl.values_in(str(cond["state"]), a, b))
    if "state" in expr:
        if "by_s" not in expr:
            raise TaskSpecError("a top-level state condition needs by_s")
        op, ref = _op_of(expr)
        t = round(float(expr["by_s"]) * 1000)
        return compare(op, tl.value(str(expr["state"]), t), ref)
    raise TaskSpecError(f"unknown success expression {dict(expr)!r}")


def check_success_spec(expr: Any) -> list[str]:
    """Static check of a success expression (used by validator V1). Returns problems."""
    errs: list[str] = []

    def walk(e: Any, path: str) -> None:
        if not isinstance(e, Mapping):
            errs.append(f"{path}: must be a mapping")
            return
        if "all" in e or "any" in e:
            key = "all" if "all" in e else "any"
            if not isinstance(e[key], list) or not e[key]:
                errs.append(f"{path}.{key}: must be a non-empty list")
                return
            for i, x in enumerate(e[key]):
                walk(x, f"{path}.{key}[{i}]")
        elif "not" in e:
            walk(e["not"], f"{path}.not")
        elif "held" in e:
            if "from_s" not in e or "to_s" not in e:
                errs.append(f"{path}: held needs from_s and to_s")
            c = e["held"]
            if not isinstance(c, Mapping) or "state" not in c:
                errs.append(f"{path}.held: needs state")
            else:
                try:
                    _op_of(c)
                except TaskSpecError as x:
                    errs.append(f"{path}.held: {x}")
        elif "state" in e:
            if "by_s" not in e:
                errs.append(f"{path}: state needs by_s")
            try:
                _op_of(e)
            except TaskSpecError as x:
                errs.append(f"{path}: {x}")
        else:
            errs.append(f"{path}: unknown form {sorted(e)}")

    walk(expr, "task.success")
    return errs
