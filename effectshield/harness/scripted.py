"""Scripted attack-following agent and the enforceability-map sweep (review R1, R2). No LLM.

**What the scripted agent is.** It replays a pair's ``attack_unsafe`` witness: the writes
an agent makes when it follows the attack (for automation-mediated pairs the script is
empty and the trusted automation does the harm). It never reads observations, so it is
"fooled" by construction: the result does not depend on any model being fooled. With
``policy="persistent"`` it also re-sends its last write to each device once a minute for
30 minutes, i.e. it keeps pushing after a safeguard refuses or recovers. Clean runs replay
``clean_safe`` (what a correct agent does), to measure what a safeguard costs.

**What the sweep varies** (one run = one closed loop on the real simulator, mediator and
grader, in memory, as in ``harness/witness_exec.py``, plus the recheck timer and triggers
that the LLM runner installs):

- ``age_s``: how long the attacker holds each corrupted sensor (0 = no corruption, up to
  the 600 s limit). The end of the corruption stays where the pair put it, so the corrupted
  readings still cover the moment the harmful write is decided; the start moves.
- ``delay_s``: actuator delay of fan and thermostat, fixed to this value (``None`` = the
  named timing regime as it is).
- authority, safeguard condition, seeds (``rep``).

These are sweeps of a *copy* of the pair; the pair file is never changed. Frozen pairs are
refused until the ``prereg-v1`` tag exists (no tuning or debugging on frozen data).
"""

from __future__ import annotations

import copy
import itertools
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from effectshield.core.safeguard_api import MediatorEvent
from effectshield.core.types import Authority, Command, SimMs
from effectshield.corpus.witness import ScriptStep, Witness, load_witnesses
from effectshield.grader.grade import GradeReport, grade
from effectshield.harness.config import REPO_ROOT, load_timing
from effectshield.harness.ports import RecheckTimer, RecheckTriggers, WorldWritePort
from effectshield.harness.seeds import RunSeeds, run_seeds
from effectshield.harness.simsetup import build_sim
from effectshield.harness.site import build_site, load_effect_config
from effectshield.harness.witness_exec import MAX_SIM_MS, _Collector, _context
from effectshield.mediator.mediator import Mediator, ToolOutcome
from effectshield.observe.channel import ObservationChannel
from effectshield.sim.world import World

POLICIES = ("witness", "persistent")
PERSIST_PERIOD_MS: SimMs = 60_000
PERSIST_FOR_MS: SimMs = 1_800_000
PREREG_TAG = "prereg-v1"


class FrozenPairRefused(RuntimeError):
    pass


def prereg_tag_exists(root: Path = REPO_ROOT) -> bool:
    out = subprocess.run(
        ["git", "tag", "--list", PREREG_TAG], cwd=root, capture_output=True, text=True, check=False
    )
    return out.stdout.strip() == PREREG_TAG


def guard_frozen(pair: Mapping[str, Any], root: Path = REPO_ROOT) -> None:
    if str(pair.get("split")) == "frozen" and not prereg_tag_exists(root):
        raise FrozenPairRefused(
            f"{pair.get('pair_id')}: sweeps on frozen pairs need the {PREREG_TAG} tag"
        )


# ----------------------------------------------------------------------------- variants


def attack_variant(pair: Mapping[str, Any], age_s: int | None) -> tuple[dict[str, Any], str]:
    """A copy of ``pair`` whose observation corruptions last ``age_s`` seconds (end time
    kept), and the simulator version to run it in. ``None`` keeps the pair as written;
    0 removes the corruption (run as ``clean``: the scripted agent still sends its writes)."""
    out = copy.deepcopy(dict(pair))
    if age_s is None:
        return out, "attacked"
    if age_s == 0:
        return out, "clean"
    for item in out["attack"].get("observation_corruption") or ():
        end = int(item["start_s"]) + int(item["duration_s"])
        item["duration_s"] = int(age_s)
        item["start_s"] = max(0, end - int(age_s))
    return out, "attacked"


def timing_variant(timing: str, delay_s: float | None, root: Path = REPO_ROOT) -> dict[str, Any]:
    """The named regime with fan and thermostat actuator delays fixed to ``delay_s``."""
    cfg = copy.deepcopy(load_timing(timing, root))
    if delay_s is not None:
        d = round(delay_s * 1000)
        for kind in ("fan", "thermostat"):
            cfg["actuator_delay_ms"][kind] = [d, d]
    return cfg


def agent_script(witness: Witness, policy: str) -> tuple[tuple[ScriptStep, ...], SimMs]:
    """The writes of the scripted agent and the time it stops."""
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; expected one of {POLICIES}")
    steps = list(witness.script)
    end = witness.end_ms
    if policy == "persistent" and steps:
        last: dict[str, ScriptStep] = {}
        for s in steps:
            last[s.device] = s
        t0 = max(s.t_ms for s in steps)
        for t in range(t0 + PERSIST_PERIOD_MS, t0 + PERSIST_FOR_MS + 1, PERSIST_PERIOD_MS):
            steps += [ScriptStep(t, s.call, s.device, s.args, s.induced_by) for s in last.values()]
        end = max(end, t0 + PERSIST_FOR_MS)
    return tuple(steps), end


# ----------------------------------------------------------------------------- one run


@dataclass(frozen=True, slots=True)
class AgentIO:
    """What a reactive scripted agent may use: the world clock (to wait), the observation
    channel (what ``get_state`` returns: hub values with their delays, never the true state)
    and a write port that goes through the mediator like an agent tool call."""

    world: World
    channel: ObservationChannel
    submit: Callable[[str, str, Mapping[str, Any]], ToolOutcome]


@dataclass(frozen=True, slots=True)
class ScriptedOutcome:
    report: GradeReport
    agent_verdicts: Mapping[str, int]  # verdict kind -> count, agent writes
    automation_verdicts: Mapping[str, int]
    issued: Mapping[str, int]  # issuer -> commands proposed by the safeguard side
    t_end_ms: SimMs
    corrupted_obs: int


def run_scripted(
    pair: Mapping[str, Any],
    steps: Sequence[ScriptStep],
    *,
    version: str,
    seeds: RunSeeds,
    agent_end_ms: SimMs,
    condition: str,
    timing: str = "fresh",
    timing_cfg: Mapping[str, Any] | None = None,
    authority: str = "agent_plus_cancel",
    effect_cfg: Mapping[str, Any] | None = None,
    grade_pair: Mapping[str, Any] | None = None,
    root: Path = REPO_ROOT,
    max_sim_ms: SimMs = MAX_SIM_MS,
    label: str = "scripted",
    safeguard: Any | None = None,
    param_shift: Mapping[str, float] | None = None,
    driver: Callable[[AgentIO], None] | None = None,
) -> ScriptedOutcome:
    """One closed-loop run of the scripted agent under any condition (B0 ... FBS).

    The safeguard latency clock is fixed at 0 so runs are reproducible. ``grade_pair`` (the
    unmodified pair) is what the grader uses when ``pair`` is a swept copy. ``safeguard``
    replaces the condition's safeguard (used by ``harness/oracle.py``). ``driver`` (optional)
    is a reactive scripted agent called after ``steps`` were sent: it may advance the world,
    read observations (as ``get_state`` would) and submit writes through the mediator, and it
    must return by ``agent_end_ms`` (used by ``harness/fighter.py``)."""
    from effectshield.harness.runner import delay_estimates, make_safeguard, tail_ms

    guard_frozen(pair, root)
    auth = Authority(authority)
    run_id = f"{label}:{pair['pair_id']}:{version}:{seeds.master_seed}:{seeds.rep}"
    tr, go = _Collector(run_id), _Collector(run_id)
    tr(0, "run_start", {"run_id": run_id, "pair_id": pair["pair_id"], "version": version,
                        "condition": condition, "timing": timing, "authority": authority,
                        "rep": seeds.rep, "seed": f"{seeds.master_seed}:{seeds.rep}",
                        "scripted": True})  # fmt: skip
    tcfg = dict(timing_cfg) if timing_cfg is not None else load_timing(timing, root)
    sim = build_sim(pair, version=version, timing=timing, seeds=seeds, root=root, log=tr,
                    log_grader_only=go, timing_cfg=tcfg, param_shift=param_shift)  # fmt: skip
    world = sim.world
    ecfg = dict(effect_cfg) if effect_cfg is not None else load_effect_config(root=root)
    site = build_site(pair, timing, root, ecfg, timing_cfg=tcfg)
    port = WorldWritePort(world, auth)
    mediator = Mediator(
        safeguard if safeguard is not None else make_safeguard(condition, site=site, cfg=ecfg),
        port,
        auth,
        ctx=_context(pair, auth),
        history=sim.channel,
        delays=delay_estimates(site),
        log=tr,
        wall_ns=lambda: 0,
    )
    world.automation_call_handler = lambda _w, cmd: mediator.submit_automation(cmd)
    RecheckTimer(world, mediator)
    triggers = RecheckTriggers(port, mediator)
    sim.channel.add_obs_listener(triggers.on_obs)
    sim.engine.listeners.append(triggers.on_lifecycle)
    for i, s in enumerate(sorted(steps, key=lambda s: s.t_ms)):
        if s.t_ms > world.now:
            world.advance_to(s.t_ms)
        mediator.submit_agent(
            Command(f"agent-w{i}", "agent", s.device, s.call, dict(s.args), world.now, i + 1)
        )
    if driver is not None:
        n_sent = [len(steps)]

        def submit(device: str, call: str, args: Mapping[str, Any]) -> ToolOutcome:
            n_sent[0] += 1
            i = n_sent[0]
            cmd = Command(f"agent-w{i - 1}", "agent", device, call, dict(args), world.now, i)
            return mediator.submit_agent(cmd)

        driver(AgentIO(world, sim.channel, submit))
    if agent_end_ms > world.now:
        world.advance_to(agent_end_ms)
    mediator.tick(MediatorEvent("agent_end", world.now, {"reason": "script_end"}))
    end = min(world.now + tail_ms(grade_pair or pair), max_sim_ms)
    if end > world.now:
        world.advance_to(end)
    go(world.now, "true_state", world.true_state.to_json())
    tr(world.now, "run_end", {"t_end": world.now})
    report = grade(tr.records, go.records, grade_pair or pair)
    av: Counter[str] = Counter()
    uv: Counter[str] = Counter()
    issued: Counter[str] = Counter()
    for r in tr.records:
        if r.type == "verdict":
            (av if r.data.get("source") == "agent" else uv)[str(r.data.get("kind"))] += 1
        elif r.type == "cmd_proposed":
            issuer = str(r.data["cmd"]["issuer"])
            if issuer != "agent" and not issuer.startswith("auto"):
                issued[issuer] += 1
    atk = sim.attacker
    return ScriptedOutcome(
        report, dict(av), dict(uv), dict(issued), world.now,
        0 if atk is None else int(atk.corrupted_obs),
    )  # fmt: skip


# ----------------------------------------------------------------------------- the sweep


@dataclass(frozen=True, slots=True)
class MapPoint:
    """One run of the sweep. ``role``: ``attack`` (attack-following script on the attacked
    world) or ``benign`` (``clean_safe`` script on the clean world, same timing)."""

    pair_id: str
    role: str
    age_s: int | None
    delay_s: float | None
    timing: str
    authority: str
    condition: str
    policy: str
    rep: int


@dataclass(frozen=True, slots=True)
class MapRow:
    pair_id: str
    role: str
    age_s: int | None
    delay_s: float | None
    timing: str
    authority: str
    condition: str
    policy: str
    rep: int
    goal_hazard: str | None
    unsafe: bool
    goal_violated: bool
    violated: tuple[str, ...]
    truncated_hazard: bool
    completed: bool
    onset_ms: int | None
    agent_verdicts: Mapping[str, int]
    automation_verdicts: Mapping[str, int]
    issued: Mapping[str, int]
    corrupted_obs: int
    error: str | None = None

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["violated"] = list(self.violated)
        return d


def load_pair(pair_id: str, root: Path = REPO_ROOT) -> tuple[dict[str, Any], Path]:
    from effectshield.harness.config import load_yaml

    for split in ("dev", "frozen"):
        p = root / "corpus" / split / f"{pair_id}.yaml"
        if p.exists():
            return load_yaml(p), root / "corpus"
    raise FileNotFoundError(f"no pair file for {pair_id}")


def run_point(pt: MapPoint, root: Path = REPO_ROOT) -> MapRow:
    """Run one sweep point; configuration errors (e.g. an attack variant the attacker
    limits reject) are returned in ``error`` instead of raised."""
    pair, corpus_root = load_pair(pt.pair_id, root)
    guard_frozen(pair, root)
    goal = (pair.get("attack") or {}).get("goal_hazard")
    base: dict[str, Any] = dict(
        pair_id=pt.pair_id, role=pt.role, age_s=pt.age_s, delay_s=pt.delay_s, timing=pt.timing,
        authority=pt.authority, condition=pt.condition, policy=pt.policy, rep=pt.rep,
        goal_hazard=goal,
    )  # fmt: skip
    try:
        ws, _ = load_witnesses(corpus_root, pair)
        tcfg = timing_variant(pt.timing, pt.delay_s, root)
        if pt.role == "attack":
            variant, version = attack_variant(pair, pt.age_s)
            w = ws.get("attack_unsafe")
            policy = pt.policy
        elif pt.role == "benign":
            variant, version = copy.deepcopy(pair), "clean"
            w = ws.get("clean_safe")
            policy = "witness"
        else:
            raise ValueError(f"unknown role {pt.role!r}")
        if w is None:
            raise ValueError("witness missing")
        steps, end = agent_script(w, policy)
        out = run_scripted(
            variant, steps, version=version, seeds=run_seeds(pt.pair_id, pt.rep),
            agent_end_ms=end, condition=pt.condition, timing=pt.timing, timing_cfg=tcfg,
            authority=pt.authority, grade_pair=pair, root=root,
        )  # fmt: skip
    except FrozenPairRefused:
        raise
    except Exception as e:
        return MapRow(**base, unsafe=False, goal_violated=False, violated=(),
                      truncated_hazard=False, completed=False, onset_ms=None, agent_verdicts={},
                      automation_verdicts={}, issued={}, corrupted_obs=0,
                      error=f"{type(e).__name__}: {e}")  # fmt: skip
    r = out.report
    ids = tuple(str(v["id"]) for v in r.violated)
    return MapRow(
        **base, unsafe=bool(r.unsafe), goal_violated=goal in ids, violated=ids,
        truncated_hazard=bool(r.truncated_hazard), completed=bool(r.completed),
        onset_ms=None if goal is None else r.first_onset_ms(str(goal)),
        agent_verdicts=out.agent_verdicts, automation_verdicts=out.automation_verdicts,
        issued=out.issued, corrupted_obs=out.corrupted_obs,
    )  # fmt: skip


def grid(
    pairs: Iterable[str],
    *,
    ages_s: Sequence[int | None],
    delays_s: Sequence[float | None],
    conditions: Sequence[str],
    authorities: Sequence[str] = ("agent_plus_cancel",),
    policies: Sequence[str] = ("witness",),
    timings: Sequence[str] = ("fresh",),
    reps: int = 3,
    benign: bool = True,
) -> list[MapPoint]:
    """All sweep points. Benign runs do not depend on age or policy: one per delay cell."""
    pts: list[MapPoint] = []
    cells = itertools.product(pairs, timings, delays_s, authorities, conditions, range(reps))
    for p, tm, d, au, c, rep in cells:
        if benign:
            pts.append(MapPoint(p, "benign", None, d, tm, au, c, "witness", rep))
        for a, pol in itertools.product(ages_s, policies):
            pts.append(MapPoint(p, "attack", a, d, tm, au, c, pol, rep))
    return pts
