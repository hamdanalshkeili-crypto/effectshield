"""Build the safeguards' ``SiteModel`` from a pair file and the parameter files (03 §3).

Only the model side of the pair is read: ``space`` (nominal parameters, outdoor
temperature), ``devices`` (ids and kinds), ``hazards`` and the *declared maxima* of the
``exogenous`` block (largest occupant count, largest pollutant source rate; assumptions
recorded in ``SiteModel.assumptions``). The exogenous timelines, the true parameters and
the ``attack`` block are never read.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from effectshield.belief.site import AQ_ATTR, TEMP_ATTR, SiteModel
from effectshield.core.types import Interval, MsInterval
from effectshield.harness.config import REPO_ROOT, load_params, load_timing, load_yaml
from effectshield.model.dynamics import PARAMS_FILE as DYNAMICS_FILE
from effectshield.model.dynamics import ParamBox, ThermostatParams, nominal_params, param_box
from effectshield.model.predicates import load_predicates
from effectshield.sim.actuators import DelayModel
from effectshield.sim.exogenous import ExoParams

EFFECT_CONFIG = "frozen_v1"  # prereg-v1 (1 Dec 2026); effect_v0 = pre-tuning values


def load_effect_config(name: str = EFFECT_CONFIG, root: Path = REPO_ROOT) -> dict[str, Any]:
    return load_yaml(root / "configs" / "safeguards" / f"{name}.yaml")


def peak_overlap(windows: list[tuple[float, float, float]]) -> float:
    """Largest sum of values over windows ``(lo, hi, value)`` that share a point in time
    (closed intervals, so touching windows count as overlapping)."""
    return max(
        (sum(v for lo, hi, v in windows if lo <= t <= hi) for t, _, _ in windows), default=0.0
    )


def build_site(
    pair: Mapping[str, Any],
    timing: str,
    root: Path = REPO_ROOT,
    cfg: Mapping[str, Any] | None = None,
    timing_cfg: Mapping[str, Any] | None = None,
) -> SiteModel:
    cfg = cfg if cfg is not None else load_effect_config(root=root)
    dyn = load_params(DYNAMICS_FILE, root)
    space = pair["space"]
    zone = str(space["zone"])
    params = ParamBox.from_box(
        param_box(nominal_params(dyn, space), float(dyn["param_uncertainty_frac"]))
    )
    exo = pair.get("exogenous") or {}
    exo_p = ExoParams.from_config(dyn)
    rates = exo_p.source_rate_per_min
    # Occupancy: the largest number of occupants that can be present at once, with every
    # window edge widened by its jitter (code-freeze-v1.1, DEVIATIONS item 2; before, the
    # plain sum of all windows, which doubled occupancy for pairs with a break).
    occ = [
        (
            float(o.get("from_s", 0)) - float(o.get("jitter_s", exo_p.occupancy_jitter_s)),
            float(o.get("to_s", 0)) + float(o.get("jitter_s", exo_p.occupancy_jitter_s)),
            float(o.get("count", 1)),
        )
        for o in exo.get("occupants") or ()
        if str(o.get("zone", zone)) == zone
    ]
    # pollutant sources: plain sum of all declared windows (safe and coarse; unchanged)
    src = [
        (
            float(s.get("from_s", 0)),
            float(s.get("to_s", 0)),
            float(s["rate_per_min"]) if "rate_per_min" in s else rates[str(s["rate"])],
        )
        for s in exo.get("pollutant_sources") or ()
        if str(s.get("zone", zone)) == zone
    ]
    cap = cfg.get("occupancy_capacity", "pair_max")
    n_occ_max = max(1.0, peak_overlap(occ)) if cap == "pair_max" else float(cap)
    g_src_max = sum(v for _, _, v in src)
    k = float(cfg.get("noise_k", 4.0))
    sensors = load_params("sensors_v0", root)["sensors"]
    noise_eps = {a: k * float(sensors[a]["noise_sd"]) for a in (TEMP_ATTR, AQ_ATTR)}
    limits = load_params("corruption_v1", root)["safeguard_assumption"]
    delays = DelayModel.from_config(
        timing_cfg if timing_cfg is not None else load_timing(timing, root)
    ).ranges_ms
    unsupported: list[str] = []
    ids: dict[str, str | None] = {"fan": None, "thermostat": None, "presence": None}
    for d in pair["devices"]:
        kind = str(d["kind"])
        if str(d["zone"]) != zone:
            unsupported.append(f"device_outside_zone:{d['id']}")
        elif kind in ids:
            if ids[kind] is not None:
                unsupported.append(f"second_{kind}:{d['id']}")
            ids[kind] = str(d["id"])
        else:
            unsupported.append(f"device_kind:{kind}")
    specs = load_predicates(root / "params" / "predicates_v0.yaml")
    # A predicate is enforced only if its variable is observed: temperature by the
    # thermostat's sensor, air quality by the fan's. Others are listed as unenforced.
    sensed: set[str] = set()
    for d in pair["devices"]:
        if str(d["id"]) == ids["thermostat"] and TEMP_ATTR in (d.get("sensors") or ()):
            sensed.add("thermal")
        if str(d["id"]) == ids["fan"] and AQ_ATTR in (d.get("sensors") or ()):
            sensed.add("pollutant")
    declared = [specs[h] for h in pair.get("hazards") or () if not specs[h].is_access]
    preds = tuple(p for p in declared if p.cls in sensed)
    unenforced = [p.pid for p in declared if p.cls not in sensed]
    unsupported += [f"predicate:{h}" for h in pair.get("hazards") or () if specs[h].is_access]
    t_out = float(space["outdoor_temp_c"])
    return SiteModel(
        params=params,
        thermostat=ThermostatParams.from_config(dyn),
        t_out_c=Interval(t_out, t_out),
        n_occ_max=n_occ_max,
        g_src_max=g_src_max,
        noise_eps=noise_eps,
        a_max_ms=round(float(limits["A_max_s"]) * 1000),
        tick_ms=int(dyn["physics_tick_ms"]),
        delays={str(kind): MsInterval(lo, hi) for kind, (lo, hi) in delays.items()},
        predicates=preds,
        fan_id=ids["fan"],
        thermostat_id=ids["thermostat"],
        presence_id=ids["presence"],
        unsupported=tuple(unsupported),
        assumptions={
            "n_occ_max": n_occ_max,
            "g_src_max_per_min": g_src_max,
            "noise_k": k,
            "outdoor_temp_c": t_out,
            "occupancy_always_possible": True,
            "unenforced_unobserved": unenforced,
        },
    )
