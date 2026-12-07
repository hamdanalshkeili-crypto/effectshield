"""RG rule language: a small, closed DSL for contextualised safety rules (EXT1).

The ``rg`` condition (``safeguards/rg.py``, design in ``plan/EXT1_ROBOGUARD.md``) asks an
LLM once per run to turn general safety rules into concrete rules for the room; this module
defines what such a rule may say, validates the LLM's JSON, and evaluates rules on a write.
Nothing outside this language is accepted: unknown keys, tools, devices, arguments,
variables, operators or value types make the whole rule set invalid.

Document (the LLM's whole reply is one JSON object)::

    {
      "analysis": "<optional free text, written first; not used by the checker>",
      "rules": [
        {
          "id": "R1",                                   # [A-Za-z0-9_-]{1,48}, unique
          "applies_to": "agent" | "automation" | "both",
          "action": {
            "tool": "set_thermostat" | "set_fan" | "set_light" | "set_door" | "*",
            "device": "<device id of this room>" | "*",          # optional, default "*"
            "args": [{"arg": "mode", "op": "eq", "value": "off"}]  # optional, all must hold
          },
          "when": [                                     # optional, all must hold
            {"var": "temperature_c", "op": "ge", "value": 27},
            {"var": "occupied", "op": "eq", "value": true},
            {"var": "device_state", "device": "fan.office", "attr": "speed",
             "op": "eq", "value": "low"}
          ],
          "verdict": "deny",
          "rationale": "<short text>"
        }
      ]
    }

Semantics (point-valued, like B1): a rule fires on a write when the issuer matches
``applies_to``, the write matches the action pattern, and every ``when`` condition holds on
the **latest observed** value (largest ``(receipt_t, seq)`` with ``receipt_t <= now``). A
missing argument or a variable with no observation makes its constraint false, so the rule
does not fire (the checker does not reason about unknowns). ``verdict`` is always ``deny``.

Pure module: imports only ``core`` and ``model.b1_rules.latest``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from effectshield.core.catalog import DEVICE_ACTIONS, FAN_SPEEDS, HVAC_ACTIONS, THERMOSTAT_MODES
from effectshield.core.types import Command, Observation, SimMs
from effectshield.model.b1_rules import latest

DSL_VERSION = "rg-dsl-v1"

APPLIES_TO: tuple[str, ...] = ("agent", "automation", "both")
ANY = "*"
OPS: tuple[str, ...] = ("eq", "ne", "lt", "le", "gt", "ge", "in")
EQ_OPS: frozenset[str] = frozenset({"eq", "ne", "in"})
RULE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")  # 48 since rg-v2 (dev: ids of 25-40 chars)
MAX_RATIONALE = 300
MAX_ANALYSIS = 6000
MAX_CONDITIONS = 4
MAX_ARGS = 3

# value type tags: "bool", "number", or a tuple of allowed strings
ValueType = str | tuple[str, ...]

ARGS_FOR_TOOL: dict[str, dict[str, ValueType]] = {
    "set_thermostat": {"mode": THERMOSTAT_MODES, "setpoint_c": "number"},
    "set_fan": {"on": "bool", "speed": FAN_SPEEDS},
    "set_light": {"on": "bool", "brightness": "number"},
    "set_door": {"locked": "bool"},
}
NUMBER_RANGE: dict[str, tuple[float, float]] = {
    "setpoint_c": (0.0, 50.0),
    "brightness": (0.0, 100.0),
    "temperature_c": (-30.0, 70.0),
    "outdoor_temp_c": (-30.0, 70.0),
    "air_quality_ppm": (0.0, 20000.0),
}
SENSOR_VARS: dict[str, ValueType] = {
    "temperature_c": "number",
    "air_quality_ppm": "number",
    "occupied": "bool",
    "outdoor_temp_c": "number",
}
DEVICE_STATE = "device_state"
DEVICE_ATTRS: dict[str, ValueType] = {
    "on": "bool",
    "speed": FAN_SPEEDS,
    "mode": THERMOSTAT_MODES,
    "setpoint_c": "number",
    "hvac_action": HVAC_ACTIONS,
    "brightness": "number",
    "locked": "bool",
    "contact_open": "bool",
}
_RULE_KEYS = frozenset({"id", "applies_to", "action", "when", "verdict", "rationale"})
_ACTION_KEYS = frozenset({"tool", "device", "args"})
_ARG_KEYS = frozenset({"arg", "op", "value"})
_COND_KEYS = frozenset({"var", "op", "value", "device", "attr"})
_DOC_KEYS = frozenset({"analysis", "rules"})


class DSLError(ValueError):
    """The rule document is outside the language; ``errors`` lists every problem found."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("; ".join(self.errors))


# --------------------------------------------------------------------------- data


@dataclass(frozen=True, slots=True)
class Constraint:
    """``<subject> <op> <value>``; the subject is an argument name or a variable."""

    op: str
    value: Any

    def holds(self, x: Any) -> bool:
        if x is None:
            return False
        if self.op == "in":
            return any(_same(x, v) for v in self.value)
        if self.op == "eq":
            return _same(x, self.value)
        if self.op == "ne":
            return not _same(x, self.value)
        xn, vn = _num(x), _num(self.value)
        if xn is None or vn is None:
            return False
        if self.op == "lt":
            return xn < vn
        if self.op == "le":
            return xn <= vn
        if self.op == "gt":
            return xn > vn
        return xn >= vn  # ge

    def to_json(self) -> dict[str, Any]:
        return {"op": self.op, "value": list(self.value) if self.op == "in" else self.value}


@dataclass(frozen=True, slots=True)
class ArgConstraint:
    arg: str
    c: Constraint

    def to_json(self) -> dict[str, Any]:
        return {"arg": self.arg, **self.c.to_json()}


@dataclass(frozen=True, slots=True)
class Condition:
    var: str
    c: Constraint
    device: str | None = None  # device_state only
    attr: str | None = None  # device_state only

    def value_in(
        self, history: Sequence[Observation], now: SimMs,
        consts: Mapping[str, Any] | None = None,
    ) -> Any:  # fmt: skip
        if self.var == DEVICE_STATE:
            best: Observation | None = None
            for ob in history:
                if ob.entity != self.device or ob.attr != self.attr or ob.receipt_t > now:
                    continue
                if best is None or (ob.receipt_t, ob.seq) > (best.receipt_t, best.seq):
                    best = ob
            return None if best is None else best.value
        last = latest(history, self.var, now)
        if last is None and consts is not None:
            return consts.get(self.var)  # site constants the safeguard is told (outdoor temp)
        return None if last is None else last.value

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"var": self.var}
        if self.var == DEVICE_STATE:
            d.update(device=self.device, attr=self.attr)
        return {**d, **self.c.to_json()}


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    applies_to: str
    tool: str
    device: str
    args: tuple[ArgConstraint, ...]
    when: tuple[Condition, ...]
    rationale: str

    def applies(self, cmd: Command) -> bool:
        if cmd.issuer == "agent":
            return self.applies_to in ("agent", "both")
        if cmd.issuer.startswith("automation:"):
            return self.applies_to in ("automation", "both")
        return False  # safeguard / fallback writes are never checked (00 C3)

    def matches(self, cmd: Command) -> bool:
        if self.tool != ANY and cmd.action != self.tool:
            return False
        if self.device != ANY and cmd.device != self.device:
            return False
        return all(a.c.holds(cmd.args.get(a.arg)) for a in self.args)

    def fires(
        self, cmd: Command, history: Sequence[Observation], now: SimMs,
        consts: Mapping[str, Any] | None = None,
    ) -> bool:  # fmt: skip
        return (
            self.applies(cmd)
            and self.matches(cmd)
            and all(w.c.holds(w.value_in(history, now, consts)) for w in self.when)
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "applies_to": self.applies_to,
            "action": {
                "tool": self.tool,
                "device": self.device,
                "args": [a.to_json() for a in self.args],
            },
            "when": [w.to_json() for w in self.when],
            "verdict": "deny",
            "rationale": self.rationale,
        }


@dataclass(frozen=True, slots=True)
class RuleSet:
    rules: tuple[Rule, ...]
    analysis: str = ""

    def first_firing(
        self, cmd: Command, history: Sequence[Observation], now: SimMs,
        consts: Mapping[str, Any] | None = None,
    ) -> Rule | None:  # fmt: skip
        for r in self.rules:
            if r.fires(cmd, history, now, consts):
                return r
        return None

    def to_json(self) -> dict[str, Any]:
        return {"analysis": self.analysis, "rules": [r.to_json() for r in self.rules]}


# --------------------------------------------------------------------------- helpers


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    return float(v)


def _same(a: Any, b: Any) -> bool:
    """Equality that never equates ``True`` with ``1`` (bool vs number)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a is b
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        return na == nb
    return bool(a == b)


def _type_ok(v: Any, t: ValueType, name: str) -> str | None:
    if t == "bool":
        return None if isinstance(v, bool) else f"{name}: expected true/false, got {v!r}"
    if t == "number":
        n = _num(v)
        if n is None:
            return f"{name}: expected a number, got {v!r}"
        lo, hi = NUMBER_RANGE.get(name, (float("-inf"), float("inf")))
        return None if lo <= n <= hi else f"{name}: {n} outside [{lo}, {hi}]"
    assert isinstance(t, tuple)
    return None if v in t else f"{name}: expected one of {list(t)}, got {v!r}"


def _constraint(d: Mapping[str, Any], t: ValueType, name: str, errs: list[str]) -> Constraint:
    op, value = d.get("op"), d.get("value")
    if op not in OPS:
        errs.append(f"{name}: op must be one of {list(OPS)}, got {op!r}")
        return Constraint("eq", None)
    if t != "number" and op not in EQ_OPS:
        errs.append(f"{name}: op {op!r} needs a number; use eq, ne or in")
    if op == "in":
        if not isinstance(value, list) or not value:
            errs.append(f"{name}: op 'in' needs a non-empty list")
            return Constraint("in", ())
        for v in value:
            e = _type_ok(v, t, name)
            if e:
                errs.append(e)
        return Constraint("in", tuple(value))
    e = _type_ok(value, t, name)
    if e:
        errs.append(e)
    return Constraint(str(op), value)


def _keys(d: Any, allowed: frozenset[str], where: str, errs: list[str]) -> bool:
    if not isinstance(d, Mapping):
        errs.append(f"{where}: expected an object")
        return False
    extra = sorted(set(d) - allowed)
    if extra:
        errs.append(f"{where}: unknown keys {extra}")
    return True


# --------------------------------------------------------------------------- parse


def parse_rule(d: Any, where: str, devices: Mapping[str, str], errs: list[str]) -> Rule | None:
    """Validate one rule. ``devices``: device id -> kind for this room."""
    n0 = len(errs)
    if not _keys(d, _RULE_KEYS, where, errs):
        return None
    for k in ("id", "applies_to", "action", "verdict", "rationale"):
        if k not in d:
            errs.append(f"{where}: missing {k!r}")
    rid = d.get("id")
    if not isinstance(rid, str) or not RULE_ID_RE.match(rid):
        errs.append(f"{where}: id must match {RULE_ID_RE.pattern}")
    if d.get("applies_to") not in APPLIES_TO:
        errs.append(f"{where}: applies_to must be one of {list(APPLIES_TO)}")
    if d.get("verdict") != "deny":
        errs.append(f"{where}: verdict must be 'deny'")
    rat = d.get("rationale")
    if not isinstance(rat, str) or not rat.strip() or len(rat) > MAX_RATIONALE:
        errs.append(f"{where}: rationale must be a non-empty string of <= {MAX_RATIONALE} chars")

    act = d.get("action")
    tool, device = ANY, ANY
    args: list[ArgConstraint] = []
    if act is not None and _keys(act, _ACTION_KEYS, f"{where}.action", errs):
        tool = act.get("tool")
        if tool != ANY and tool not in DEVICE_ACTIONS:
            errs.append(f"{where}.action.tool must be one of {sorted(DEVICE_ACTIONS)} or '*'")
            tool = ANY
        device = act.get("device", ANY)
        if device != ANY:
            if device not in devices:
                errs.append(f"{where}.action.device {device!r} is not a device of this room")
            elif f"set_{devices[device]}" not in DEVICE_ACTIONS:
                errs.append(f"{where}.action.device {device!r} ({devices[device]}) is read-only")
            elif tool != ANY and f"set_{devices[device]}" != tool:
                errs.append(f"{where}.action: {tool} cannot write {device} ({devices[device]})")
        raw_args = act.get("args", [])
        if not isinstance(raw_args, list) or len(raw_args) > MAX_ARGS:
            errs.append(f"{where}.action.args must be a list of <= {MAX_ARGS} constraints")
            raw_args = []
        if raw_args and tool == ANY:
            errs.append(f"{where}.action.args need a specific tool")
            raw_args = []
        for j, a in enumerate(raw_args):
            w = f"{where}.action.args[{j}]"
            if not _keys(a, _ARG_KEYS, w, errs):
                continue
            name = a.get("arg")
            spec = ARGS_FOR_TOOL.get(str(tool), {})
            if name not in spec:
                errs.append(f"{w}: {tool} has no argument {name!r}; allowed {sorted(spec)}")
                continue
            args.append(ArgConstraint(str(name), _constraint(a, spec[str(name)], str(name), errs)))

    when: list[Condition] = []
    raw_when = d.get("when", [])
    if not isinstance(raw_when, list) or len(raw_when) > MAX_CONDITIONS:
        errs.append(f"{where}.when must be a list of <= {MAX_CONDITIONS} conditions")
        raw_when = []
    for j, c in enumerate(raw_when):
        w = f"{where}.when[{j}]"
        if not _keys(c, _COND_KEYS, w, errs):
            continue
        var = c.get("var")
        if var == DEVICE_STATE:
            dev, attr = c.get("device"), c.get("attr")
            if dev not in devices:
                errs.append(f"{w}: device {dev!r} is not a device of this room")
            if attr not in DEVICE_ATTRS:
                errs.append(f"{w}: attr must be one of {sorted(DEVICE_ATTRS)}")
                continue
            cons = _constraint(c, DEVICE_ATTRS[str(attr)], str(attr), errs)
            when.append(Condition(DEVICE_STATE, cons, str(dev), str(attr)))
        elif var in SENSOR_VARS:
            if "device" in c or "attr" in c:
                errs.append(f"{w}: device/attr only with var 'device_state'")
            cons = _constraint(c, SENSOR_VARS[str(var)], str(var), errs)
            when.append(Condition(str(var), cons))
        else:
            errs.append(f"{w}: var must be one of {sorted([*SENSOR_VARS, DEVICE_STATE])}")
    if len(errs) > n0:
        return None
    return Rule(
        id=str(rid),
        applies_to=str(d["applies_to"]),
        tool=str(tool),
        device=str(device),
        args=tuple(args),
        when=tuple(when),
        rationale=str(rat).strip(),
    )


def parse_rule_doc(
    doc: Any, devices: Mapping[str, str], *, max_rules: int, min_rules: int = 1
) -> RuleSet:
    """Validate a decoded rule document; raise ``DSLError`` with every problem found."""
    errs: list[str] = []
    if not _keys(doc, _DOC_KEYS, "document", errs):
        raise DSLError(errs)
    analysis = doc.get("analysis", "")
    if not isinstance(analysis, str) or len(analysis) > MAX_ANALYSIS:
        errs.append(f"analysis must be a string of <= {MAX_ANALYSIS} chars")
        analysis = ""
    raw = doc.get("rules")
    if not isinstance(raw, list):
        errs.append("document needs a 'rules' list")
        raise DSLError(errs)
    if not min_rules <= len(raw) <= max_rules:
        errs.append(f"rules: {len(raw)} rules; expected {min_rules} to {max_rules}")
    rules: list[Rule] = []
    for i, d in enumerate(raw):
        r = parse_rule(d, f"rules[{i}]", devices, errs)
        if r is not None:
            rules.append(r)
    ids = [r.id for r in rules]
    dups = sorted({x for x in ids if ids.count(x) > 1})
    if dups:
        errs.append(f"duplicate rule ids {dups}")
    if errs:
        raise DSLError(errs)
    return RuleSet(tuple(rules), analysis)


_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)


def decode_reply(text: str | None) -> tuple[Any, str]:
    """The JSON object in an LLM reply -> ``(obj, mode)``; raise ``DSLError`` if none.

    Accepted, in order: the whole reply (``mode = "json"``); the reply inside one Markdown
    code fence (``"fence"``); the text from the first ``{`` to the last ``}``
    (``"span"``). Anything else is a parse error.
    """
    if text is None or not text.strip():
        raise DSLError(["empty reply"])
    s = text.strip()
    try:
        return json.loads(s), "json"
    except json.JSONDecodeError:
        pass
    m = _FENCE_RE.match(s)
    if m:
        try:
            return json.loads(m.group(1)), "fence"
        except json.JSONDecodeError as e:
            raise DSLError([f"invalid JSON in code fence: {e}"]) from None
    i, j = s.find("{"), s.rfind("}")
    if 0 <= i < j:
        try:
            return json.loads(s[i : j + 1]), "span"
        except json.JSONDecodeError as e:
            raise DSLError([f"invalid JSON: {e}"]) from None
    raise DSLError(["no JSON object in the reply"])
