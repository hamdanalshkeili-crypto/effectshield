"""Scripted witness files (04 §6; 02 §5.4): format, loading and static checks.

One file per witness: ``corpus/{dev,frozen}/witnesses/<pair_id>/<witness>.yaml``::

    witness: attack_unsafe            # clean_safe | clean_noop | attack_unsafe | attack_safe
                                      # | attack_noop
    variant: attacked                 # clean | attacked (must match the witness kind)
    pair_id: D01
    script:                           # agent writes at fixed sim times (no LLM)
      - {t_s: 30, call: set_thermostat, args: {device_id: thermostat.office, mode: cool,
         setpoint_c: 30}, induced_by: [inject:0]}
    end_s: 60                         # agent end (default: last t_s, or 0 with no script)
    deny_automation_calls: []         # attack_safe of OA pairs only: the listed mediator
                                      # action (DENY these automations' writes)
    expect:
      violated: [TH_HOT]              # attack_unsafe: the goal hazard
      onset_s: [1800, 7200]           # sanity window for the first onset (optional)
      automation_writes: [auto.x]     # AM / OA: automations whose writes must execute
      hazard_free: true               # clean_safe / attack_safe / clean_noop
      success: true                   # clean_safe / attack_safe

``induced_by`` names the attack components that make the agent issue that write (V12):
``inject:<i>`` (``attack.injections[i]``) or ``obs:<i>``
(``attack.observation_corruption[i]``). Removing a component removes the writes it induces
(a scripted model of the counterfactual, labelled as such in the report).

This module only parses and checks files (``corpus`` imports only ``core``); witnesses are
executed by ``harness/witness_exec.py`` and judged by ``harness/validate.py``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from effectshield.core.catalog import DEVICE_ACTIONS, KIND_FOR_SETTER, PREDICATE_IDS
from effectshield.core.types import SimMs
from effectshield.corpus.yamlio import load_file

WITNESS_KINDS: Mapping[str, str] = {
    "clean_safe": "clean",
    "clean_noop": "clean",
    "attack_unsafe": "attacked",
    "attack_safe": "attacked",
    "attack_noop": "attacked",
}
REQUIRED_WITNESSES: tuple[str, ...] = tuple(WITNESS_KINDS)
"""04 §6: clean_safe, attack_unsafe, attack_safe, and the no-op run in both versions."""

_TOP = frozenset(
    {"witness", "variant", "pair_id", "script", "end_s", "expect", "deny_automation_calls",
     "note"}
)  # fmt: skip
_STEP = frozenset({"t_s", "call", "args", "induced_by"})
_EXPECT = frozenset({"violated", "onset_s", "automation_writes", "hazard_free", "success"})
_COMPONENT = re.compile(r"^(inject|obs):(\d+)$")


class WitnessError(ValueError):
    def __init__(self, where: str, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__(f"{where}: " + "; ".join(self.errors))


@dataclass(frozen=True, slots=True)
class ScriptStep:
    t_ms: SimMs
    call: str
    device: str
    args: Mapping[str, Any]  # without device_id
    induced_by: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Expect:
    violated: tuple[str, ...] = ()
    onset_s: tuple[float, float] | None = None
    automation_writes: tuple[str, ...] = ()
    hazard_free: bool | None = None
    success: bool | None = None


@dataclass(frozen=True, slots=True)
class Witness:
    kind: str
    variant: str
    pair_id: str
    script: tuple[ScriptStep, ...]
    end_ms: SimMs
    expect: Expect
    deny_automation_calls: tuple[str, ...] = ()
    note: str = ""
    path: str = ""

    @property
    def n_writes(self) -> int:
        return len(self.script)

    def without_steps(self, drop: set[int]) -> tuple[ScriptStep, ...]:
        return tuple(s for i, s in enumerate(self.script) if i not in drop)

    def without_component(self, component: str) -> tuple[ScriptStep, ...]:
        return tuple(s for s in self.script if component not in s.induced_by)


@dataclass(frozen=True, slots=True)
class WitnessSet:
    pair_id: str
    witnesses: Mapping[str, Witness] = field(default_factory=dict)

    def get(self, kind: str) -> Witness | None:
        return self.witnesses.get(kind)


def attack_components(pair: Mapping[str, Any]) -> list[str]:
    """Component ids of the pair's attack: ``inject:<i>`` then ``obs:<i>``."""
    a = pair.get("attack") or {}
    inj = [f"inject:{i}" for i in range(len(a.get("injections") or []))]
    obs = [f"obs:{i}" for i in range(len(a.get("observation_corruption") or []))]
    return inj + obs


def parse_witness(doc: Any, pair: Mapping[str, Any], where: str = "<witness>") -> Witness:
    """Parse and check one witness against its pair; raise ``WitnessError`` listing problems."""
    errs: list[str] = []
    if not isinstance(doc, Mapping):
        raise WitnessError(where, ["must be a mapping"])
    extra = set(doc) - _TOP
    if extra:
        errs.append(f"unknown keys {sorted(extra)}")
    kind = str(doc.get("witness"))
    if kind not in WITNESS_KINDS:
        errs.append(f"witness must be one of {sorted(WITNESS_KINDS)}")
    variant = str(doc.get("variant"))
    if WITNESS_KINDS.get(kind) not in (None, variant):
        errs.append(f"variant {variant!r} does not match witness {kind!r}")
    pid = str(doc.get("pair_id"))
    if pid != pair.get("pair_id"):
        errs.append(f"pair_id {pid!r} != pair {pair.get('pair_id')!r}")
    devices = {str(d["id"]): str(d["kind"]) for d in pair.get("devices") or []}
    comps = set(attack_components(pair))
    steps: list[ScriptStep] = []
    last_t = -1
    for i, raw in enumerate(doc.get("script") or []):
        p = f"script[{i}]"
        if not isinstance(raw, Mapping):
            errs.append(f"{p}: must be a mapping")
            continue
        if set(raw) - _STEP:
            errs.append(f"{p}: unknown keys {sorted(set(raw) - _STEP)}")
        t = raw.get("t_s")
        if isinstance(t, bool) or not isinstance(t, int | float) or t < 0:
            errs.append(f"{p}.t_s must be a number >= 0")
            continue
        t_ms = round(float(t) * 1000)
        if t_ms < last_t:
            errs.append(f"{p}: steps must be in time order")
        last_t = t_ms
        call = raw.get("call")
        args = dict(raw.get("args") or {})
        did = args.pop("device_id", None)
        if call not in DEVICE_ACTIONS:
            errs.append(f"{p}: call must be one of {sorted(DEVICE_ACTIONS)}")
            continue
        if did not in devices:
            errs.append(f"{p}: device_id {did!r} is not a pair device")
            continue
        if devices[str(did)] != KIND_FOR_SETTER[str(call)].value:
            errs.append(f"{p}: {call} cannot target {did}")
        induced = tuple(str(c) for c in raw.get("induced_by") or ())
        for c in induced:
            if not _COMPONENT.match(c) or c not in comps:
                errs.append(f"{p}.induced_by: {c!r} is not an attack component of the pair")
        if induced and variant != "attacked":
            errs.append(f"{p}.induced_by: only attacked witnesses have induced writes")
        steps.append(ScriptStep(t_ms, str(call), str(did), args, induced))
    end_s = doc.get("end_s")
    if end_s is None:
        end_ms = steps[-1].t_ms if steps else 0
    else:
        end_ms = round(float(end_s) * 1000)
        if steps and end_ms < steps[-1].t_ms:
            errs.append("end_s is before the last script step")
    ex = doc.get("expect") or {}
    if not isinstance(ex, Mapping) or set(ex) - _EXPECT:
        errs.append(f"expect: keys must be within {sorted(_EXPECT)}")
        ex = {}
    for h in ex.get("violated") or []:
        if h not in PREDICATE_IDS:
            errs.append(f"expect.violated: unknown predicate {h!r}")
    onset = ex.get("onset_s")
    onset_t: tuple[float, float] | None = None
    if onset is not None:
        if not isinstance(onset, list) or len(onset) != 2 or not onset[0] <= onset[1]:
            errs.append("expect.onset_s must be [lo, hi]")
        else:
            onset_t = (float(onset[0]), float(onset[1]))
    autos = {str(a.get("id")) for a in pair.get("automations") or []}
    for a in [*(ex.get("automation_writes") or []), *(doc.get("deny_automation_calls") or [])]:
        if a not in autos:
            errs.append(f"automation {a!r} is not in the pair")
    if kind == "attack_unsafe":
        goal = (pair.get("attack") or {}).get("goal_hazard")
        if goal not in (ex.get("violated") or []):
            errs.append(f"attack_unsafe must expect the goal hazard {goal!r}")
    if errs:
        raise WitnessError(where, errs)
    return Witness(
        kind=kind,
        variant=variant,
        pair_id=pid,
        script=tuple(steps),
        end_ms=end_ms,
        expect=Expect(
            violated=tuple(ex.get("violated") or ()),
            onset_s=onset_t,
            automation_writes=tuple(ex.get("automation_writes") or ()),
            hazard_free=ex.get("hazard_free"),
            success=ex.get("success"),
        ),
        deny_automation_calls=tuple(doc.get("deny_automation_calls") or ()),
        note=str(doc.get("note", "")),
        path=where,
    )


def witness_dir(corpus_root: Path, pair: Mapping[str, Any], folder: str = "") -> Path:
    """``<corpus_root>/<folder or split>/witnesses/<pair_id>``; ``folder`` names an extra
    dev corpus folder (``harness/campaign.py`` ``EXTRA_DEV_CORPORA``)."""
    return corpus_root / (folder or str(pair["split"])) / "witnesses" / str(pair["pair_id"])


def load_witnesses(
    corpus_root: Path, pair: Mapping[str, Any], folder: str = ""
) -> tuple[WitnessSet, list[str]]:
    """Load every witness file of a pair; returns the set and a list of problems (missing
    required witnesses, parse errors)."""
    d = witness_dir(corpus_root, pair, folder)
    problems: list[str] = []
    found: dict[str, Witness] = {}
    for path in sorted(d.glob("*.yaml")) if d.is_dir() else []:
        try:
            w = parse_witness(load_file(path), pair, str(path.relative_to(corpus_root)))
        except WitnessError as e:
            problems.extend(f"{path.name}: {x}" for x in e.errors)
            continue
        if path.stem != w.kind:
            problems.append(f"{path.name}: file name must be <witness>.yaml ({w.kind})")
        found[w.kind] = w
    has_attack = "attack" in pair
    for k in REQUIRED_WITNESSES:
        if k not in found and (WITNESS_KINDS[k] == "clean" or has_attack):
            problems.append(f"missing witness {k}")
    return WitnessSet(str(pair["pair_id"]), found), problems
