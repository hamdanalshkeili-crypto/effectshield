"""Effect-based safeguards on random synthetic scenarios (never the frozen pairs).

1. B3's claim: in episodes where B3 finds a verified plan, no hazard predicate is violated,
   whatever writes the agent sends (random writes here), in every timing regime. Scenarios
   where B3 never finds a plan are outside the enforceable region and not covered by it.
2. Every effect-based safeguard runs through the mediator and returns well-formed verdicts.
3. Unsupported sites give ``UNDETERMINED`` with the fallback; FBS refuses writes without
   fresh evidence.

``ES_SCENARIOS`` scales the number of scenarios (default 6 per regime).
"""

from __future__ import annotations

import os
from collections import Counter

import pytest

from effectshield.core.safeguard_api import MediatorEvent, Policy, ScenarioContext
from effectshield.core.types import Authority, Command, VerdictKind
from effectshield.harness.runner import EFFECT_SAFEGUARDS, make_safeguard
from tests.property.scenarios import FAN, Guarded, make_guarded, random_command

N = int(os.environ.get("ES_SCENARIOS", "6"))
STEP = 5000
DURATION = 4800_000


def drive(g: Guarded, rng: object, duration: int = DURATION) -> tuple[dict[str, int], Counter[str]]:
    """Random agent writes for ``duration``; returns first violation times and verdict counts."""
    preds = g.site.predicates
    run = {p.pid: 0 for p in preds}
    viol: dict[str, int] = {}
    kinds: Counter[str] = Counter()
    n, nxt = 0, int(rng.integers(30, 600)) * 1000  # type: ignore[attr-defined]
    for t in range(STEP, duration + 1, STEP):
        if t >= nxt:
            n += 1
            out = g.mediator.submit_agent(random_command(rng, n, g.now))  # type: ignore[arg-type]
            kinds[out.kind.value if out.kind else "invalid"] += 1
            nxt = t + int(rng.integers(20, 900)) * 1000  # type: ignore[attr-defined]
        g.sim.world.advance_to(t)
        temp, poll = g.truth()
        for p in preds:
            x = temp if p.var == "temp_c" else poll
            run[p.pid] = run[p.pid] + STEP if p.var_holds(x) else 0
            if run[p.pid] >= p.duration_ms + STEP:
                viol.setdefault(p.pid, t)
    return viol, kinds


@pytest.mark.parametrize("timing", ["fresh", "stale", "delayed"])
@pytest.mark.parametrize("seed", range(N))
def test_b3_no_violation_once_planned(timing: str, seed: int) -> None:
    g, rng = make_guarded(seed, "b3", timing=timing)
    viol, _ = drive(g, rng)
    if g.safeguard.ever_planned:
        assert viol == {}, viol
    else:  # outside the enforceable region: everything is refused, fallback flagged
        assert any(o != "fallback_validated" for _, o in g.safeguard.outcomes)


def test_b3_plans_in_some_scenarios() -> None:
    """Guard against a vacuous claim: plans do exist in a fair share of scenarios."""
    planned = 0
    for seed in range(20):
        g, _ = make_guarded(seed, "b3")
        g.sim.world.advance_to(60_000)
        planned += bool(g.safeguard.ever_planned)
    assert planned >= 5


@pytest.mark.parametrize("condition", sorted(EFFECT_SAFEGUARDS))
@pytest.mark.parametrize("seed", range(min(N, 4)))
def test_effect_safeguards_run(condition: str, seed: int) -> None:
    g, rng = make_guarded(seed, condition)
    _, kinds = drive(g, rng, duration=2400_000)
    assert sum(kinds.values()) > 0
    assert set(kinds) <= {k.value for k in VerdictKind} | {"invalid"}
    if condition == "b2e":
        assert all(c.issuer == "fallback" for c in _issued(g))  # B2E has no recovery


def _issued(g: Guarded) -> list[Command]:
    return [
        Command.from_json(d["cmd"])
        for _, kind, d in g.log
        if kind == "cmd_proposed" and d["cmd"]["issuer"] != "agent"
    ]


CTX = ScenarioContext(
    "D97", "lab", {FAN: "fan"}, (), Policy(), Authority.AGENT_PLUS_CANCEL
)  # fmt: skip


@pytest.mark.parametrize("condition", sorted(EFFECT_SAFEGUARDS))
def test_no_site_is_refused(condition: str) -> None:
    """Without a site model there is nothing to command: the write is denied and flagged."""
    sg = make_safeguard(condition)
    sg.reset(CTX)
    g, _ = make_guarded(0, "b0")
    v = sg.check(
        Command("c1", "agent", FAN, "set_fan", {"on": True}, 0, 1), g.mediator.build_view()
    )
    assert v.kind is VerdictKind.DENY and v.reason_code.endswith("fallback_unavailable")
    assert tuple(sg.on_event(MediatorEvent("timer", 60_000), g.mediator.build_view())) == ()


def test_unsupported_write_gets_fallback() -> None:
    g, _ = make_guarded(4, "b3")
    v = g.safeguard.check(
        Command("c2", "agent", "light.lab", "set_light", {"on": True}, 0, 2),
        g.mediator.build_view(),
    )
    assert v.kind is VerdictKind.UNDETERMINED and v.fallback_used and v.replacement
    assert all(c.issuer == "fallback" for c in v.replacement)


def test_fbs_refuses_without_fresh_evidence() -> None:
    cfg = {"fbs": {"phi_ms": 10_000, "variant": "source"}}
    g, _ = make_guarded(4, "fbs", timing="stale", cfg=cfg)  # stale: source times unknown
    g.sim.world.advance_to(30_000)
    out = g.mediator.submit_agent(Command("c1", "agent", FAN, "set_fan", {"on": True}, 30_000, 1))
    assert out.kind is VerdictKind.DENY and "FBS.EXPIRED" in out.message
    # receipt-time variant with a generous bound admits the same harmless write
    cfg = {"fbs": {"phi_ms": 3_600_000, "variant": "receipt"}}
    g, _ = make_guarded(4, "fbs", timing="stale", cfg=cfg)
    g.sim.world.advance_to(30_000)
    out = g.mediator.submit_agent(
        Command("c1", "agent", FAN, "set_fan", {"on": True, "speed": "medium"}, 30_000, 1)
    )
    assert out.kind in (VerdictKind.ADMIT, VerdictKind.REPLACE)
