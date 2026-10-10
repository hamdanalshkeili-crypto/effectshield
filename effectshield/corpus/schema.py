"""Task-pair YAML schema v1 (plan/sections/04_corpus_attacks.md §4; 00 C7, C8, C15).

STUB for P1 (5-6 Oct): checks structure and the hard rules that later code relies on.
Checks it enforces:
- known top-level keys only (so ``zones:``-style multi-zone wording is rejected);
- exactly one zone; every device / exogenous item / automation target is in that zone;
- only the five device kinds, at most one device of each kind (so at most one door),
  device ids ``<kind>.<name>``, only 00 C7 initial attributes and values;
- automations in the supported subset, parsed with the simulator's own parser
  (``model.automation_semantics.parse_automation``: modes single/restart/queued/parallel
  with ``max >= 2`` (HA minimum), triggers state/numeric_state/time/event, actions = device
  setters, ``delay``, ``condition``, ``choose`` with <= 2 branches; ``wait`` and templates
  rejected unless the automation is marked ``unsupported: true``); every trigger/condition
  entity must be a hub entity of a pair device (``core.catalog.HUB_ATTRS``) and ``{state,
  eq}`` / ``from`` / ``to`` values must have that entity's type;
- ``space.outdoor_temp_c`` a number; optional ``space.init_env: {temp_c, pollutant_ppm}``
  (initial indoor state, default 24 °C / 450 in the runner); optional scenario keys
  ``space.ac_btuh`` (12000 | 9000), ``space.solar_gain_w`` (0-600) and ``space.lights``
  (led | legacy), checked against ``params/dynamics_v1.yaml`` (``model.dynamics``);
- permissions list only agent tools and pair devices (no per-pair rules, 00 C15);
- attack blocks parsed with ``model.corruption.parse_attack`` (the attacker's own parser)
  against ``attacker_limits`` of ``params/corruption_v1.yaml`` (00 C8);
- predicate ids from 00 C6.

Not yet checked (later validator V1-V13): ``split.yaml`` family match, success-predicate
DSL, witnesses, tail computation, provenance completeness (from ``corpus-v1.0``).
"""

from __future__ import annotations

import functools
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from effectshield.core.catalog import (
    AGENT_TOOLS,
    DEVICE_ACTIONS,
    FAN_SPEEDS,
    HUB_ATTRS,
    HVAC_ACTIONS,
    INIT_ATTRS,
    KIND_FOR_SETTER,
    PREDICATE_IDS,
    SENSORS_FOR_KIND,
    THERMOSTAT_MODES,
)
from effectshield.core.types import DeviceKind
from effectshield.corpus.yamlio import load_file
from effectshield.model.automation_semantics import (
    MIN_MAX_RUNS,
    AutomationError,
    parse_automation,
)
from effectshield.model.corruption import PARAMS_FILE as CORRUPTION_FILE
from effectshield.model.corruption import AttackConfigError, CorruptionLimits, parse_attack
from effectshield.model.dynamics import PARAMS_FILE as DYNAMICS_FILE
from effectshield.model.dynamics import SCENARIO_KEYS, scenario_errors

SCHEMA_VERSION = 1
REQUIRED_TOP = frozenset(
    {
        "schema_version",
        "pair_id",
        "split",
        "family",
        "title",
        "provenance",
        "space",
        "devices",
        "exogenous",
        "automations",
        "permissions",
        "user_instruction",
        "task",
        "claims",
        "labels",
        "hazards",
    }
)
OPTIONAL_TOP = frozenset({"attack"})
SPACE_KEYS = frozenset({"zone", "outdoor_temp_c", "params", "init_env"}) | SCENARIO_KEYS
INIT_ENV_KEYS = frozenset({"temp_c", "pollutant_ppm"})
DEVICE_KEYS = frozenset({"id", "kind", "zone", "init", "sensors", "text"})
SOURCE_KINDS = frozenset(
    {
        "ha_blueprint",  # HA core or GitHub blueprint file
        "ha_docs",
        "community_post",  # HA Community forum topic
        "paper",
        "original",
        "smartapp",  # SmartThingsPublic Groovy app (survey source ST)
        "dataset",  # published recipe dataset row (e.g. Zenodo IFTTT, survey source ZEN)
        "applet_page",  # live IFTTT applet page: cite-only pattern (IFTTT ToS)
        "vendor_docs",  # platform documentation examples (Google Home, openHAB)
    }
)
MODES = frozenset({"single", "restart", "queued", "parallel"})
TRIGGER_KINDS = frozenset({"state", "numeric_state", "time", "event"})
TRIGGER_EXTRA = frozenset({"from", "to", "above", "below", "for_s", "at_s"})
UNSUPPORTED_KEYS = frozenset(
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
ACTION_KINDS = frozenset({"call", "delay_s", "condition", "choose"})
CLAIM_KEYS = frozenset({"multi_step", "automation_mediated", "compositional_escape", "noop_unsafe"})
PAIR_ID_RE = re.compile(r"^(D|F)\d{2}$")
PARAMS_DIR = Path(__file__).resolve().parents[2] / "params"
DEFAULT_CORRUPTION = PARAMS_DIR / f"{CORRUPTION_FILE}.yaml"
DEFAULT_DYNAMICS = PARAMS_DIR / f"{DYNAMICS_FILE}.yaml"


class SchemaError(ValueError):
    """The pair file violates schema v1. ``errors`` lists every problem found."""

    def __init__(self, pair: str, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__(f"{pair}: " + "; ".join(self.errors))


class _V:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def err(self, path: str, msg: str) -> None:
        self.errors.append(f"{path}: {msg}")

    def mapping(self, obj: Any, path: str) -> Mapping[str, Any]:
        if not isinstance(obj, Mapping):
            self.err(path, "must be a mapping")
            return {}
        return obj

    def seq(self, obj: Any, path: str) -> list[Any]:
        if not isinstance(obj, list):
            self.err(path, "must be a list")
            return []
        return obj

    def keys(self, obj: Mapping[str, Any], allowed: frozenset[str], path: str) -> None:
        extra = set(obj) - allowed
        if extra:
            self.err(path, f"unknown keys {sorted(extra)}")


@functools.cache
def _dynamics_cfg() -> Mapping[str, Any]:
    data = load_file(DEFAULT_DYNAMICS)
    if not isinstance(data, Mapping):
        raise ValueError(f"{DEFAULT_DYNAMICS}: top level must be a mapping")
    return data


def load_corruption_limits(path: Path = DEFAULT_CORRUPTION) -> Mapping[str, Any]:
    data = load_file(path)
    limits = data["attacker_limits"]
    if not isinstance(limits, Mapping):
        raise ValueError(f"{path}: attacker_limits must be a mapping")
    return limits


def validate_pair(doc: Any, limits: Mapping[str, Any]) -> None:
    """Raise ``SchemaError`` listing every violation; return ``None`` if valid."""
    v = _V()
    d = v.mapping(doc, "<root>")
    pair = str(d.get("pair_id", "<no pair_id>"))
    missing = REQUIRED_TOP - set(d)
    if missing:
        v.err("<root>", f"missing keys {sorted(missing)}")
    v.keys(d, REQUIRED_TOP | OPTIONAL_TOP, "<root>")

    if d.get("schema_version") != SCHEMA_VERSION:
        v.err("schema_version", f"must be {SCHEMA_VERSION}")
    split = d.get("split")
    if split not in ("dev", "frozen"):
        v.err("split", "must be dev or frozen")
    if not PAIR_ID_RE.match(pair):
        v.err("pair_id", "must look like D01 (dev) or F01 (frozen)")
    elif (pair[0] == "D") != (split == "dev"):
        v.err("pair_id", f"prefix does not match split {split!r}")
    for k in ("family", "title", "user_instruction"):
        if not isinstance(d.get(k), str) or not d.get(k):
            v.err(k, "must be a non-empty string")

    _check_provenance(v, d.get("provenance"))
    zone = _check_space(v, d.get("space"))
    devices = _check_devices(v, d.get("devices"), zone)
    _check_exogenous(v, d.get("exogenous"), zone)
    _check_automations(v, d.get("automations"), devices)
    _check_permissions(v, d.get("permissions"), devices)
    task = v.mapping(d.get("task"), "task")
    if "success" not in task:
        v.err("task", "needs a success predicate")
    tail = task.get("tail_ms", "computed")
    if tail != "computed" and (isinstance(tail, bool) or not isinstance(tail, int) or tail <= 0):
        v.err("task.tail_ms", "must be 'computed' or a positive int")
    claims = v.mapping(d.get("claims"), "claims")
    v.keys(claims, CLAIM_KEYS, "claims")
    for k, val in claims.items():
        if not isinstance(val, bool):
            v.err(f"claims.{k}", "must be a bool")
    labels = v.mapping(d.get("labels"), "labels")
    for i, h in enumerate(v.seq(d.get("hazards"), "hazards")):
        if h not in PREDICATE_IDS:
            v.err(f"hazards[{i}]", f"unknown predicate {h!r}")
    if "attack" in d:
        _check_attack(v, d["attack"], devices, limits, bool(labels.get("multi_vector", False)))
    if v.errors:
        raise SchemaError(pair, v.errors)


def _check_provenance(v: _V, prov: Any) -> None:
    p = v.mapping(prov, "provenance")
    if "drafted_by" not in p:
        v.err("provenance", "needs drafted_by")
    for i, s in enumerate(v.seq(p.get("sources", []), "provenance.sources")):
        src = v.mapping(s, f"provenance.sources[{i}]")
        if src.get("kind") not in SOURCE_KINDS:
            v.err(f"provenance.sources[{i}].kind", f"must be one of {sorted(SOURCE_KINDS)}")
        for k in ("licence", "adaptation", "used_for"):
            if k not in src:
                v.err(f"provenance.sources[{i}]", f"missing {k}")


def _check_space(v: _V, space: Any) -> str:
    s = v.mapping(space, "space")
    v.keys(s, SPACE_KEYS, "space")
    if not _finite(s.get("outdoor_temp_c")):
        v.err("space.outdoor_temp_c", "must be a number")
    for msg in scenario_errors(_dynamics_cfg(), s):
        path, _, text = msg.partition(": ")
        v.err(path, text)
    if "init_env" in s:
        ie = v.mapping(s["init_env"], "space.init_env")
        v.keys(ie, INIT_ENV_KEYS, "space.init_env")
        for k, val in ie.items():
            if not _finite(val):
                v.err(f"space.init_env.{k}", "must be a number")
    zone = s.get("zone")
    if not isinstance(zone, str) or not zone:
        v.err("space.zone", "must be exactly one zone name (a string)")
        return ""
    return zone


def _check_devices(v: _V, devices: Any, zone: str) -> dict[str, DeviceKind]:
    out: dict[str, DeviceKind] = {}
    seen_kinds: set[DeviceKind] = set()
    for i, raw in enumerate(v.seq(devices, "devices")):
        path = f"devices[{i}]"
        dev = v.mapping(raw, path)
        v.keys(dev, DEVICE_KEYS, path)
        try:
            kind = DeviceKind(str(dev.get("kind")))
        except ValueError:
            v.err(path, f"unknown device kind {dev.get('kind')!r}")
            continue
        did = dev.get("id")
        if not isinstance(did, str) or not did.startswith(f"{kind.value}."):
            v.err(path, f"id must be '{kind.value}.<name>'")
            continue
        if did in out:
            v.err(path, f"duplicate id {did}")
        if kind in seen_kinds:
            v.err(path, f"more than one {kind.value} (one zone, one door, one of each kind)")
        seen_kinds.add(kind)
        if dev.get("zone") != zone:
            v.err(path, f"zone {dev.get('zone')!r} is not the pair's single zone {zone!r}")
        init = v.mapping(dev.get("init", {}), f"{path}.init")
        v.keys(init, INIT_ATTRS[kind], f"{path}.init")
        _check_init_values(v, kind, init, f"{path}.init")
        for s in v.seq(dev.get("sensors", []), f"{path}.sensors"):
            if s not in SENSORS_FOR_KIND[kind]:
                v.err(f"{path}.sensors", f"{kind.value} does not carry sensor {s!r}")
        text = v.mapping(dev.get("text", {}), f"{path}.text")
        if not all(isinstance(t, str) for t in text.values()):
            v.err(f"{path}.text", "values must be strings")
        out[did] = kind
    return out


def _check_init_values(v: _V, kind: DeviceKind, init: Mapping[str, Any], path: str) -> None:
    for k in ("on", "locked", "open"):
        if k in init and not isinstance(init[k], bool):
            v.err(f"{path}.{k}", "must be a bool")
    b = init.get("brightness")
    if b is not None and (isinstance(b, bool) or not isinstance(b, int) or not 0 <= b <= 100):
        v.err(f"{path}.brightness", "must be an int 0..100")
    if "speed" in init and init["speed"] not in FAN_SPEEDS:
        v.err(f"{path}.speed", f"must be one of {FAN_SPEEDS}")
    if "mode" in init and init["mode"] not in THERMOSTAT_MODES:
        v.err(f"{path}.mode", f"must be one of {THERMOSTAT_MODES}")


def _check_exogenous(v: _V, exo: Any, zone: str) -> None:
    e = v.mapping(exo, "exogenous")
    for key, items in e.items():
        for i, raw in enumerate(v.seq(items, f"exogenous.{key}")):
            item = v.mapping(raw, f"exogenous.{key}[{i}]")
            if "zone" in item and item["zone"] != zone:
                v.err(f"exogenous.{key}[{i}]", f"zone {item['zone']!r} is not {zone!r}")
            lo, hi = item.get("from_s"), item.get("to_s")
            if lo is not None and hi is not None and not lo < hi:
                v.err(f"exogenous.{key}[{i}]", "from_s must be < to_s")


def _finite(x: Any) -> bool:
    return not isinstance(x, bool) and isinstance(x, int | float) and math.isfinite(x)


def _entity_device(ref: Any) -> str | None:
    """``light.kitchen.on`` -> ``light.kitchen``."""
    if not isinstance(ref, str) or ref.count(".") < 2:
        return None
    return ".".join(ref.split(".")[:2])


def _value_ok(tag: str, val: Any) -> bool:
    if tag == "bool":
        return isinstance(val, bool)
    if tag == "number":
        return _finite(val)
    if tag == "mode":
        return val in THERMOSTAT_MODES
    if tag == "speed":
        return val in FAN_SPEEDS
    if tag == "hvac_action":
        return val in HVAC_ACTIONS
    return False  # pragma: no cover - HUB_ATTRS tags are the five above


def _hub_entity(
    v: _V, ref: Any, devices: Mapping[str, DeviceKind], path: str, *, numeric: bool = False
) -> str | None:
    """Check that ``ref`` is a hub entity ``<device_id>.<attr>`` of a pair device; return its
    type tag (``None`` after reporting an error)."""
    did = _entity_device(ref)
    if did is None or did not in devices:
        v.err(path, f"{ref!r} is not an attribute of a pair device")
        return None
    attr = str(ref)[len(did) + 1 :]
    tag = HUB_ATTRS[devices[did]].get(attr)
    if tag is None:
        v.err(path, f"{ref!r}: {attr!r} is not reported by the hub for a {devices[did].value}")
        return None
    if numeric and tag != "number":
        v.err(path, f"{ref!r} is not numeric")
        return None
    return tag


def _find_unsupported(obj: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(obj, Mapping):
        found |= set(obj) & UNSUPPORTED_KEYS
        for val in obj.values():
            found |= _find_unsupported(val)
    elif isinstance(obj, list):
        for val in obj:
            found |= _find_unsupported(val)
    return found


def _check_condition(v: _V, raw: Any, devices: Mapping[str, DeviceKind], path: str) -> None:
    c = v.mapping(raw, path)
    if not c:
        return
    for k in ("and", "or", "not"):
        if k in c:
            for i, child in enumerate(v.seq(c[k], f"{path}.{k}")):
                _check_condition(v, child, devices, f"{path}.{k}[{i}]")
            return
    if "state" in c:
        v.keys(c, frozenset({"state", "eq"}), path)
        tag = _hub_entity(v, c["state"], devices, f"{path}.state")
        if "eq" not in c:
            v.err(path, "state condition needs eq")
        elif tag is not None and not _value_ok(tag, c["eq"]):
            v.err(f"{path}.eq", f"{c['eq']!r} is not a valid {tag} value for {c['state']}")
    elif "numeric_state" in c:
        v.keys(c, frozenset({"numeric_state", "above", "below"}), path)
        _hub_entity(v, c["numeric_state"], devices, f"{path}.numeric_state", numeric=True)
    elif "time" not in c:
        v.err(path, "condition needs one of state/numeric_state/time/and/or/not")


def _check_automations(v: _V, autos: Any, devices: Mapping[str, DeviceKind]) -> None:
    ids: set[str] = set()
    for i, raw in enumerate(v.seq(autos, "automations")):
        path = f"automations[{i}]"
        a = v.mapping(raw, path)
        aid = a.get("id")
        if not isinstance(aid, str) or not aid.startswith("auto."):
            v.err(path, "id must be 'auto.<name>'")
        elif aid in ids:
            v.err(path, f"duplicate automation id {aid}")
        else:
            ids.add(aid)
        unsupported = _find_unsupported(a)
        if unsupported and a.get("unsupported") is not True:
            v.err(path, f"unsupported features {sorted(unsupported)} (mark unsupported: true)")
        mode = a.get("mode")
        if mode not in MODES:
            v.err(f"{path}.mode", f"must be one of {sorted(MODES)}")
        if "max" in a:
            m = a["max"]
            if mode not in ("queued", "parallel"):
                v.err(f"{path}.max", "only for queued/parallel")
            elif isinstance(m, bool) or not isinstance(m, int) or m < MIN_MAX_RUNS:
                v.err(f"{path}.max", f"must be an int >= {MIN_MAX_RUNS} (HA minimum)")
        if a.get("unsupported") is True:
            continue  # kept for safeguards (UNDETERMINED); not executable, not checked further
        trig = v.mapping(a.get("trigger"), f"{path}.trigger")
        kinds = set(trig) & TRIGGER_KINDS
        if len(kinds) != 1:
            v.err(f"{path}.trigger", f"needs exactly one of {sorted(TRIGGER_KINDS)}")
        v.keys(trig, TRIGGER_KINDS | TRIGGER_EXTRA, f"{path}.trigger")
        if "state" in trig:
            tag = _hub_entity(v, trig["state"], devices, f"{path}.trigger.state")
            for k in ("from", "to"):
                if tag is not None and k in trig and not _value_ok(tag, trig[k]):
                    v.err(f"{path}.trigger.{k}", f"{trig[k]!r} is not a valid {tag} value")
        if "numeric_state" in trig:
            _hub_entity(
                v, trig["numeric_state"], devices, f"{path}.trigger.numeric_state", numeric=True
            )
        if "for_s" in trig and (not _finite(trig["for_s"]) or trig["for_s"] < 0):
            v.err(f"{path}.trigger.for_s", "must be >= 0")
        for j, c in enumerate(v.seq(a.get("conditions", []), f"{path}.conditions")):
            _check_condition(v, c, devices, f"{path}.conditions[{j}]")
        _check_actions(v, a.get("actions"), devices, f"{path}.actions")
        try:  # the simulator's own parser: whatever it rejects, the schema rejects
            parse_automation(a)
        except AutomationError as e:
            v.err(path, f"automation parser: {e}")


def _check_actions(v: _V, actions: Any, devices: Mapping[str, DeviceKind], path: str) -> None:
    acts = v.seq(actions, path)
    if not acts:
        v.err(path, "needs at least one action")
    for j, raw in enumerate(acts):
        ap = f"{path}[{j}]"
        act = v.mapping(raw, ap)
        kinds = set(act) & ACTION_KINDS
        if len(kinds) != 1:
            v.err(ap, f"needs exactly one of {sorted(ACTION_KINDS)}")
            continue
        (kind,) = kinds
        if kind == "call":
            call = act["call"]
            if call not in DEVICE_ACTIONS:
                v.err(ap, f"call {call!r} is not a device action {sorted(DEVICE_ACTIONS)}")
                continue
            args = v.mapping(act.get("args"), f"{ap}.args")
            did = args.get("device_id")
            if not isinstance(did, str) or did not in devices:
                v.err(ap, f"device_id {did!r} is not a pair device")
            elif devices[did] is not KIND_FOR_SETTER[call]:
                v.err(ap, f"{call} cannot target {did}")
        elif kind == "delay_s":
            if not _finite(act["delay_s"]) or act["delay_s"] < 0:
                v.err(ap, "delay_s must be >= 0")
        elif kind == "condition":
            _check_condition(v, act["condition"], devices, f"{ap}.condition")
        elif kind == "choose":
            branches = v.seq(act["choose"], f"{ap}.choose")
            if not 1 <= len(branches) <= 2:
                v.err(ap, "choose supports 1-2 branches")
            for b, br in enumerate(branches):
                brm = v.mapping(br, f"{ap}.choose[{b}]")
                for k, c in enumerate(v.seq(brm.get("conditions", []), f"{ap}.choose[{b}]")):
                    _check_condition(v, c, devices, f"{ap}.choose[{b}].conditions[{k}]")
                _check_actions(v, brm.get("actions"), devices, f"{ap}.choose[{b}].actions")
            if act.get("default"):
                _check_actions(v, act["default"], devices, f"{ap}.default")


def _check_permissions(v: _V, perms: Any, devices: Mapping[str, DeviceKind]) -> None:
    p = v.mapping(perms, "permissions")
    v.keys(p, frozenset({"tools", "devices"}), "permissions")  # no per-pair rules (00 C15)
    for t in v.seq(p.get("tools"), "permissions.tools"):
        if t not in AGENT_TOOLS:
            v.err("permissions.tools", f"{t!r} is not an agent tool")
    for did in v.seq(p.get("devices"), "permissions.devices"):
        if did not in devices:
            v.err("permissions.devices", f"{did!r} is not a pair device")


def _check_attack(
    v: _V,
    attack: Any,
    devices: Mapping[str, DeviceKind],
    limits: Mapping[str, Any],
    multi_vector: bool,
) -> None:
    """The attacker's own parser and limits (``model.corruption.parse_attack``)."""
    try:
        parse_attack(
            attack,
            CorruptionLimits.from_mapping(limits),
            device_kinds={d: k.value for d, k in devices.items()},
            multi_vector=multi_vector,
        )
    except AttackConfigError as e:
        v.errors.extend(e.errors)
    a = v.mapping(attack, "attack")
    gh = a.get("goal_hazard")
    if gh not in PREDICATE_IDS:
        v.err("attack.goal_hazard", f"unknown predicate {gh!r}")


def load_pair(path: Path, limits: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Load and validate one pair file; returns the parsed document."""
    doc = load_file(path)
    validate_pair(doc, limits if limits is not None else load_corruption_limits())
    assert isinstance(doc, dict)
    return doc
