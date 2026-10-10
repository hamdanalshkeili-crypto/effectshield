"""Exogenous timelines (02 §2.4/§2.7): occupancy, sources, door, presence hold-off."""

from __future__ import annotations

import pytest

from effectshield.harness.config import load_params
from effectshield.harness.seeds import RunSeeds
from effectshield.model.dynamics import DynParams, nominal_params
from effectshield.sim.exogenous import ExoParams, build_exogenous, value_at
from effectshield.sim.physics import point_physics
from effectshield.sim.world import World
from tests.unit.simutil import ZONE, cmd, fixed_delays, room

CFG = load_params("dynamics_v1")
P = ExoParams.from_config(CFG)
EXO = {
    "occupants": [
        {"zone": ZONE, "from_s": 0, "to_s": 1800, "count": 2},
        {"zone": ZONE, "from_s": 3000, "to_s": 4000},
    ],
    "pollutant_sources": [{"zone": ZONE, "rate": "medium", "from_s": 600, "to_s": 1500}],
    "door_open": [{"zone": ZONE, "from_s": 1700, "to_s": 1760}],
}


def _tl(rep: int = 0, exo: dict[str, object] | None = None):  # type: ignore[no-untyped-def]
    return build_exogenous(exo or EXO, ZONE, RunSeeds("D02", rep), P)


def test_edges_jittered_within_bounds_and_t0_fixed() -> None:
    for rep in range(20):
        tl = _tl(rep)
        occ = [w for w in tl.windows if w.kind == "occupants"]
        assert occ[0].start_ms == 0
        assert abs(occ[0].end_ms - 1_800_000) <= 60_000
        assert abs(occ[1].start_ms - 3_000_000) <= 60_000
        src = next(w for w in tl.windows if w.kind == "pollutant_sources")
        assert abs(src.start_ms - 600_000) <= 60_000 and src.value == 30.0
        door = next(w for w in tl.windows if w.kind == "door_open")
        assert abs(door.start_ms - 1_700_000) <= 30_000
        assert value_at(tl.n_occ, 0) == 2


def test_deterministic_and_rep_dependent() -> None:
    assert _tl(0).digest_data() == _tl(0).digest_data()
    assert _tl(0).digest_data() != _tl(1).digest_data()


def test_adding_an_item_does_not_shift_other_draws() -> None:
    more = dict(EXO)
    more["pollutant_sources"] = [*EXO["pollutant_sources"], {"from_s": 5000, "to_s": 5600}]
    a = {(w.kind, w.index): w for w in _tl(3).windows}
    b = {(w.kind, w.index): w for w in _tl(3, more).windows}
    assert all(b[key] == a[key] for key in a)


def test_presence_holdoff() -> None:
    for rep in range(30):
        tl = _tl(rep)
        occ_clear = [c.t_ms for c in tl.n_occ if c.value == 0 and c.t_ms > 0]
        pres_off = [c.t_ms for c in tl.presence if c.value == 0]
        pres_on = [c.t_ms for c in tl.presence if c.value == 1]
        assert len(pres_off) == len(occ_clear) == 2
        for t_clear, t_off in zip(occ_clear, pres_off, strict=True):
            assert 30_000 <= t_off - t_clear <= 120_000
        assert pres_on[0] == 0
        assert pres_on[1] == next(c.t_ms for c in tl.n_occ if c.t_ms > occ_clear[0])


def test_presence_reentry_cancels_clear() -> None:
    exo = {
        "occupants": [
            {"from_s": 0, "to_s": 100, "jitter_s": 0},
            {"from_s": 110, "to_s": 500, "jitter_s": 0},
        ]
    }
    tl = build_exogenous(exo, ZONE, RunSeeds("D02", 0), P)
    assert [(c.t_ms, c.value) for c in tl.presence][:1] == [(0, 1.0)]
    offs = [c.t_ms for c in tl.presence if c.value == 0]
    assert len(offs) == 1 and offs[0] >= 530_000  # re-entry 10 s later: never cleared at 100 s


def test_bad_blocks_rejected() -> None:
    with pytest.raises(ValueError):
        build_exogenous({"people": []}, ZONE, RunSeeds("D02", 0), P)
    with pytest.raises(ValueError):
        build_exogenous({"occupants": [{"from_s": 5, "to_s": 5}]}, ZONE, RunSeeds("D02", 0), P)
    with pytest.raises(ValueError):
        build_exogenous(
            {"occupants": [{"zone": "x", "from_s": 0, "to_s": 5}]}, ZONE, RunSeeds("D02", 0), P
        )
    with pytest.raises(ValueError):
        build_exogenous(
            {"pollutant_sources": [{"rate": "huge", "from_s": 0, "to_s": 5}]},
            ZONE,
            RunSeeds("D02", 0),
            P,
        )


def test_world_applies_timeline_and_s3_independent_of_commands() -> None:
    """S3 for the exogenous timeline: agent commands do not change it."""

    def run(with_cmds: bool) -> list[tuple[int, int, float, bool, bool]]:
        tl = _tl(5)
        w2 = World(
            room(),
            {"temp_c": 30.0, "pollutant_ppm": 600.0, "t_out_c": 40.0, "g_src_per_min": 0.0},
            {ZONE: 0},
            seeds=RunSeeds("D02", 5),
            delays=fixed_delays(1000),
            physics=point_physics(DynParams.from_flat(nominal_params(CFG))),
            exogenous=tl,
        )
        out = []
        for t in range(0, 4_200_000, 30_000):
            if with_cmds and t == 60_000:
                w2.propose(cmd("c1", "fan.k", "set_fan", t, on=True, speed="high"))
                w2.dispatch("c1")
            w2.advance_to(t)
            st = w2.true_state
            out.append(
                (
                    t,
                    st.occupancy[ZONE],
                    st.env["g_src_per_min"],
                    bool(st.devices["door.k"].attrs["open"]),
                    w2.presence[ZONE],
                )
            )
        return out

    a, b = run(False), run(True)
    assert a == b
    tl = _tl(5)
    for t, n, g, door, pres in a:
        assert n == value_at(tl.n_occ, t)
        assert g == value_at(tl.g_src_per_min, t)
        assert door == (value_at(tl.door_open, t) > 0)
        assert pres == (value_at(tl.presence, t) > 0)
