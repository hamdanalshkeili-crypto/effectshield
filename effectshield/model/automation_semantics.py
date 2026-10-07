"""Supported automation subset, mode rules and trigger/condition semantics (00 C1; 02 §2.5).

Pure code shared by the simulator's engine (``sim/automations.py``) and, later, the
safeguards' pending-event model (``belief/pending.py``). What Home Assistant documents and
where this subset differs is in ``plan/ha_mode_semantics.md``; frozen at
``sim-semantics-v1`` after the HA traces.

Pair YAML (04 §4) forms accepted here::

    id: auto.<name>
    mode: single | restart | queued | parallel      # HA default: single
    max: <int >= 2>                                   # queued/parallel only; default 10
    trigger: {state: <device>.<attr>, from: v, to: v, for_s: s}
           | {numeric_state: <device>.<attr>, above: x, below: y, for_s: s}
           | {time: <ignored>, at_s: s}             # sim clock
           | {event: <name>}                         # scenario event
    conditions: [<condition>, ...]                    # all must hold (AND), at trigger time
    actions: [<action>, ...]

    <condition> = {state: <entity>, eq: v} | {numeric_state: <entity>, above: x, below: y}
                | {time: {after_s: a, before_s: b}} | {and: [...]} | {or: [...]} | {not: [...]}
    <action>    = {call: set_fan|set_light|set_thermostat|set_door, args: {device_id: d, ...}}
                | {delay_s: s} | {condition: <condition>}
                | {choose: [{conditions: [...], actions: [...]}, ...], default: [...]}  # <= 2

Entities are ``<device_id>.<attribute>`` read from the **hub** state (observations), never
from the true state. ``above``/``below`` are strict (HA: "crosses from 30 or below to
above 30").
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from effectshield.core.catalog import DEVICE_ACTIONS
from effectshield.core.types import AttrValue, SimMs

MODES: tuple[str, ...] = ("single", "restart", "queued", "parallel")
DEFAULT_MODE = "single"
DEFAULT_MAX_RUNS = 10
MIN_MAX_RUNS = 2
MAX_CHOOSE_BRANCHES = 2
UNSUPPORTED_KEYS: frozenset[str] = frozenset(
    {
        "wait",
        "wait_template",
        "wait_for_trigger",
        "repeat",
        "template",
        "script",
        "continue_on_error",
    }
)

HubGet = Callable[[str], AttrValue | None]
"""Read the hub's current value of ``<device_id>.<attribute>`` (``None`` = unknown)."""


class AutomationError(ValueError):
    """The automation is malformed or outside the supported subset."""


# --------------------------------------------------------------------------- specs


@dataclass(frozen=True, slots=True)
class Condition:
    kind: str  # state | numeric_state | time | and | or | not
    entity: str | None = None
    eq: AttrValue | None = None
    above: float | None = None
    below: float | None = None
    after_ms: SimMs | None = None
    before_ms: SimMs | None = None
    children: tuple[Condition, ...] = ()


@dataclass(frozen=True, slots=True)
class Trigger:
    kind: str  # state | numeric_state | time | event
    entity: str | None = None
    has_from: bool = False
    from_: AttrValue | None = None
    has_to: bool = False
    to: AttrValue | None = None
    above: float | None = None
    below: float | None = None
    for_ms: SimMs = 0
    at_ms: SimMs | None = None
    event: str | None = None


@dataclass(frozen=True, slots=True)
class Action:
    kind: str  # call | delay | condition | choose
    call: str | None = None
    device: str | None = None
    args: Mapping[str, Any] = field(default_factory=dict)
    delay_ms: SimMs = 0
    condition: Condition | None = None
    branches: tuple[tuple[tuple[Condition, ...], tuple[Action, ...]], ...] = ()
    default: tuple[Action, ...] = ()


@dataclass(frozen=True, slots=True)
class AutomationSpec:
    auto_id: str
    mode: str
    max_runs: int
    trigger: Trigger
    conditions: tuple[Condition, ...]
    actions: tuple[Action, ...]
    unsupported: bool = False


# --------------------------------------------------------------------------- parsing


def _ms(seconds: Any, what: str) -> SimMs:
    if isinstance(seconds, bool) or not isinstance(seconds, int | float) or seconds < 0:
        raise AutomationError(f"{what} must be a number >= 0")
    return round(float(seconds) * 1000)


def _num(x: Any, what: str) -> float | None:
    if x is None:
        return None
    if isinstance(x, bool) or not isinstance(x, int | float):
        raise AutomationError(f"{what} must be a number")
    return float(x)


def _find_unsupported(obj: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(obj, Mapping):
        found |= set(obj) & UNSUPPORTED_KEYS
        for v in obj.values():
            found |= _find_unsupported(v)
    elif isinstance(obj, list | tuple):
        for v in obj:
            found |= _find_unsupported(v)
    return found


def parse_condition(d: Mapping[str, Any]) -> Condition:
    if not isinstance(d, Mapping):
        raise AutomationError("condition must be a mapping")
    for k in ("and", "or", "not"):
        if k in d:
            kids = d[k]
            if not isinstance(kids, list) or not kids:
                raise AutomationError(f"{k} needs a non-empty list")
            return Condition(k, children=tuple(parse_condition(c) for c in kids))
    if "state" in d:
        if "eq" not in d:
            raise AutomationError("state condition needs eq")
        return Condition("state", entity=str(d["state"]), eq=d["eq"])
    if "numeric_state" in d:
        c = Condition(
            "numeric_state",
            entity=str(d["numeric_state"]),
            above=_num(d.get("above"), "above"),
            below=_num(d.get("below"), "below"),
        )
        if c.above is None and c.below is None:
            raise AutomationError("numeric_state needs above and/or below")
        return c
    if "time" in d:
        t = d["time"]
        if not isinstance(t, Mapping) or not ({"after_s", "before_s"} & set(t)):
            raise AutomationError("time condition needs after_s and/or before_s")
        return Condition(
            "time",
            after_ms=_ms(t["after_s"], "after_s") if "after_s" in t else None,
            before_ms=_ms(t["before_s"], "before_s") if "before_s" in t else None,
        )
    raise AutomationError(f"unsupported condition {dict(d)!r}")


def parse_trigger(d: Mapping[str, Any]) -> Trigger:
    if not isinstance(d, Mapping):
        raise AutomationError("trigger must be a mapping")
    kinds = [k for k in ("state", "numeric_state", "time", "event") if k in d]
    if len(kinds) != 1:
        raise AutomationError("trigger needs exactly one of state/numeric_state/time/event")
    kind = kinds[0]
    for_ms = _ms(d.get("for_s", 0), "for_s")
    if kind == "state":
        return Trigger(
            "state",
            entity=str(d["state"]),
            has_from="from" in d,
            from_=d.get("from"),
            has_to="to" in d,
            to=d.get("to"),
            for_ms=for_ms,
        )
    if kind == "numeric_state":
        t = Trigger(
            "numeric_state",
            entity=str(d["numeric_state"]),
            above=_num(d.get("above"), "above"),
            below=_num(d.get("below"), "below"),
            for_ms=for_ms,
        )
        if t.above is None and t.below is None:
            raise AutomationError("numeric_state needs above and/or below")
        return t
    if for_ms:
        raise AutomationError(f"for_s is not supported on {kind} triggers")
    if kind == "time":
        at = d.get("at_s", d["time"])
        return Trigger("time", at_ms=_ms(at, "at_s"))
    return Trigger("event", event=str(d["event"]))


def parse_actions(acts: Any) -> tuple[Action, ...]:
    if not isinstance(acts, list) or not acts:
        raise AutomationError("actions must be a non-empty list")
    out: list[Action] = []
    for a in acts:
        if not isinstance(a, Mapping):
            raise AutomationError("action must be a mapping")
        if "call" in a:
            if a["call"] not in DEVICE_ACTIONS:
                raise AutomationError(f"unknown device action {a['call']!r}")
            args = dict(a.get("args") or {})
            dev = args.pop("device_id", None)
            if not isinstance(dev, str):
                raise AutomationError("call needs args.device_id")
            out.append(Action("call", call=str(a["call"]), device=dev, args=args))
        elif "delay_s" in a:
            out.append(Action("delay", delay_ms=_ms(a["delay_s"], "delay_s")))
        elif "condition" in a:
            out.append(Action("condition", condition=parse_condition(a["condition"])))
        elif "choose" in a:
            branches = a["choose"]
            if not isinstance(branches, list) or not 1 <= len(branches) <= MAX_CHOOSE_BRANCHES:
                raise AutomationError(f"choose supports 1-{MAX_CHOOSE_BRANCHES} branches")
            parsed = tuple(
                (
                    tuple(parse_condition(c) for c in (b.get("conditions") or [])),
                    parse_actions(b.get("actions")),
                )
                for b in branches
            )
            default = parse_actions(a["default"]) if a.get("default") else ()
            out.append(Action("choose", branches=parsed, default=default))
        else:
            raise AutomationError(f"unsupported action {dict(a)!r}")
    return tuple(out)


def parse_automation(d: Mapping[str, Any]) -> AutomationSpec:
    """Parse one automation of a pair file into the supported subset."""
    aid = d.get("id")
    if not isinstance(aid, str) or not aid.startswith("auto.") or ":" in aid:
        raise AutomationError("id must be 'auto.<name>' without ':'")
    bad = _find_unsupported(d)
    if bad or d.get("unsupported") is True:
        if d.get("unsupported") is not True:
            raise AutomationError(f"{aid}: unsupported features {sorted(bad)}")
        # kept so that safeguards can see it; the simulator cannot execute it
        return AutomationSpec(
            aid,
            str(d.get("mode", DEFAULT_MODE)),
            DEFAULT_MAX_RUNS,
            Trigger("event", event="<unsupported>"),
            (),
            (),
            unsupported=True,
        )
    mode = d.get("mode", DEFAULT_MODE)
    if mode not in MODES:
        raise AutomationError(f"{aid}: mode must be one of {MODES}")
    max_runs = d.get("max", DEFAULT_MAX_RUNS)
    if "max" in d and mode not in ("queued", "parallel"):
        raise AutomationError(f"{aid}: max only applies to queued/parallel")
    if isinstance(max_runs, bool) or not isinstance(max_runs, int) or max_runs < MIN_MAX_RUNS:
        raise AutomationError(f"{aid}: max must be an int >= {MIN_MAX_RUNS} (HA minimum)")
    return AutomationSpec(
        auto_id=aid,
        mode=str(mode),
        max_runs=max_runs,
        trigger=parse_trigger(d.get("trigger", {})),
        conditions=tuple(parse_condition(c) for c in (d.get("conditions") or [])),
        actions=parse_actions(d.get("actions")),
    )


# --------------------------------------------------------------------------- semantics


class ModeDecision(StrEnum):
    START = "start"
    QUEUE = "queue"
    RESTART = "restart"  # cancel the active run's uncommitted steps, then start
    DROP = "drop"


def on_trigger(mode: str, max_runs: int, n_active: int, n_queued: int) -> ModeDecision:
    """What a new trigger does, given the runs of this automation (HA modes).

    ``n_active``: runs started and not ended; ``n_queued``: triggered runs waiting to start.
    For ``queued`` the limit counts the running run plus the waiting ones (assumption, see
    plan/ha_mode_semantics.md).
    """
    if mode == "single":
        return ModeDecision.DROP if n_active else ModeDecision.START
    if mode == "restart":
        return ModeDecision.RESTART if n_active else ModeDecision.START
    if mode == "queued":
        if n_active + n_queued >= max_runs:
            return ModeDecision.DROP
        return ModeDecision.QUEUE if n_active else ModeDecision.START
    if mode == "parallel":
        return ModeDecision.DROP if n_active >= max_runs else ModeDecision.START
    raise AutomationError(f"unknown mode {mode!r}")


def drop_reason(mode: str) -> str:
    return "single" if mode == "single" else "max"


def _as_float(v: AttrValue | None) -> float | None:
    if v is None or isinstance(v, bool | str):
        return None
    return float(v)


def numeric_in_range(above: float | None, below: float | None, v: AttrValue | None) -> bool:
    x = _as_float(v)
    if x is None:
        return False
    return (above is None or x > above) and (below is None or x < below)


def state_trigger_matches(t: Trigger, old: AttrValue | None, new: AttrValue | None) -> bool:
    """A change ``old -> new`` of the trigger's entity fires (or arms ``for:``)."""
    if old == new:
        return False
    if t.has_from and old != t.from_:
        return False
    return not (t.has_to and new != t.to)


def numeric_trigger_crosses(t: Trigger, old: AttrValue | None, new: AttrValue | None) -> bool:
    """Fires only on entering the range (not-matching -> matching)."""
    return not numeric_in_range(t.above, t.below, old) and numeric_in_range(t.above, t.below, new)


def for_timer_survives(t: Trigger, old: AttrValue | None, new: AttrValue | None) -> bool:
    """Whether a pending ``for:`` timer survives the change ``old -> new``.

    state: any change of the entity's value breaks it (the value must "remain unchanged");
    numeric_state: it survives while the value stays inside the range.
    """
    if t.kind == "numeric_state":
        return numeric_in_range(t.above, t.below, new)
    return old == new


def eval_condition(c: Condition, get: HubGet, now: SimMs) -> bool:
    if c.kind == "and":
        return all(eval_condition(k, get, now) for k in c.children)
    if c.kind == "or":
        return any(eval_condition(k, get, now) for k in c.children)
    if c.kind == "not":
        return not any(eval_condition(k, get, now) for k in c.children)
    if c.kind == "state":
        assert c.entity is not None
        return get(c.entity) == c.eq
    if c.kind == "numeric_state":
        assert c.entity is not None
        return numeric_in_range(c.above, c.below, get(c.entity))
    if c.kind == "time":
        return (c.after_ms is None or now >= c.after_ms) and (
            c.before_ms is None or now < c.before_ms
        )
    raise AutomationError(f"unknown condition kind {c.kind!r}")  # pragma: no cover


def eval_all(conds: Sequence[Condition], get: HubGet, now: SimMs) -> bool:
    return all(eval_condition(c, get, now) for c in conds)


def choose_branch(a: Action, get: HubGet, now: SimMs) -> tuple[Action, ...]:
    """Actions of the first branch whose conditions all hold, else the default (HA)."""
    for conds, acts in a.branches:
        if eval_all(conds, get, now):
            return acts
    return a.default
