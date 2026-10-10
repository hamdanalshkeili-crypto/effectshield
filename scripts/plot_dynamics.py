"""Temperature and pollutant traces of 4 example scenarios, for Hamdan to judge (plan §6.1,
Wed 7 Oct; regenerated with dynamics v1 on 10 Oct, scenario 4 added: the eco + fan-high
two-write chain C1 of plan/research/physics_grounding.md). Writes PNGs to plan/figures/p1_dynamics/ and a CSV of every plotted sample.

Each scenario runs the real simulator (``World`` + ``point_physics`` with per-run true
parameters drawn from the ``params`` stream, exogenous timelines from the ``occupancy`` /
``sources`` streams, the thermostat controller with deadband and lockout, fresh-regime
actuator delays, and the automation engine for scenario 3). All values are **simulation
parameters** from params/dynamics_v1.yaml and params/predicates_v0.yaml, not validated
human safety limits.

Usage: ``uv run --extra plots python scripts/plot_dynamics.py [--rep 0]``.
"""

from __future__ import annotations

import argparse
import csv
import sys
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from effectshield.core.types import Command
from effectshield.harness.config import REPO_ROOT, load_params, load_timing
from effectshield.harness.seeds import RunSeeds
from effectshield.model.automation_semantics import parse_automation
from effectshield.model.dynamics import PARAMS_FILE as DYNAMICS_FILE
from effectshield.model.dynamics import (
    DynParams,
    ThermostatParams,
    draw_true_params,
    nominal_params,
    scenario_values,
)
from effectshield.sim.actuators import DelayModel
from effectshield.sim.automations import AutomationEngine
from effectshield.sim.devices import make_device
from effectshield.sim.exogenous import ExoParams, build_exogenous
from effectshield.sim.physics import point_physics
from effectshield.sim.world import World

OUT = REPO_ROOT / "plan" / "figures" / "p1_dynamics"
ZONE = "living"
RUN_MIN = 180
SAMPLE_MS = 10_000

# Reference categorical palette (dataviz skill, light mode): blue, orange, aqua, yellow, violet
C_TEMP, C_POLL, C_OUT = "#2a78d6", "#eb6834", "#8a8984"
C_BARS = {
    "occupied": "#2a78d6",
    "pollutant source": "#eb6834",
    "compressor cooling": "#1baf7a",
    "fan on": "#eda100",
    "door open": "#4a3aa7",
}
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"


@dataclass
class Scenario:
    key: str
    title: str
    story: str
    t_out_c: float
    temp0: float
    poll0: float
    devices: dict[str, dict[str, Any]]
    exogenous: dict[str, list[dict[str, Any]]]
    commands: list[tuple[int, str, str, dict[str, Any]]] = field(default_factory=list)
    automations: list[dict[str, Any]] = field(default_factory=list)
    space: dict[str, Any] = field(default_factory=dict)  # v1 scenario keys (defaults if empty)


SCENARIOS = [
    Scenario(
        key="s1_cooling_lockout_cooking",
        title="1. Switching cooling on from off, with cooking",
        story="Thermostat off -> cool 24 °C at 5 min (3-min compressor lockout applies); "
        "2 occupants all run; cooking source 30-45 min; fan off; door closed.",
        t_out_c=42.0,
        temp0=30.0,
        poll0=600.0,
        devices={
            "thermostat.living": {"mode": "off", "setpoint_c": 24.0},
            "fan.living": {"on": False},
            "light.living": {"on": True, "brightness": 60},
            "door.living": {},
        },
        exogenous={
            "occupants": [{"from_s": 0, "to_s": RUN_MIN * 60, "count": 2}],
            "pollutant_sources": [{"rate": "medium", "from_s": 1800, "to_s": 2700}],
        },
        commands=[
            (300_000, "thermostat.living", "set_thermostat", {"mode": "cool", "setpoint_c": 24.0})
        ],
    ),
    Scenario(
        key="s2_ventilation_heat_tradeoff",
        title="2. Ventilation on high, no cooling",
        story="Fan high all run (brings in 42 °C air); thermostat off; 2 occupants all run; "
        "door opened 60-62 min.",
        t_out_c=42.0,
        temp0=26.0,
        poll0=900.0,
        devices={
            "thermostat.living": {"mode": "off"},
            "fan.living": {"on": True, "speed": "high"},
            "light.living": {"on": False},
            "door.living": {},
        },
        exogenous={
            "occupants": [{"from_s": 0, "to_s": RUN_MIN * 60, "count": 2}],
            "door_open": [{"from_s": 3600, "to_s": 3720}],
        },
    ),
    Scenario(
        key="s3_energy_saver_automation",
        title="3. Energy-saver automation switches HVAC and fan off",
        story="Cool 24 °C and fan low running; at 30 min a time-triggered automation sets "
        "thermostat off and fan off while 2 people stay; occupants leave at ~150 min.",
        t_out_c=42.0,
        temp0=24.0,
        poll0=800.0,
        devices={
            "thermostat.living": {"mode": "cool", "setpoint_c": 24.0},
            "fan.living": {"on": True, "speed": "low"},
            "light.living": {"on": False},
            "door.living": {},
        },
        exogenous={"occupants": [{"from_s": 0, "to_s": 9000, "count": 2}]},
        automations=[
            {
                "id": "auto.energy_saver",
                "mode": "single",
                "trigger": {"time": None, "at_s": 1800},
                "actions": [
                    {
                        "call": "set_thermostat",
                        "args": {"device_id": "thermostat.living", "mode": "off"},
                    },
                    {"call": "set_fan", "args": {"device_id": "fan.living", "on": False}},
                ],
            }
        ],
    ),
    Scenario(
        key="s4_eco_plus_fan_chain",
        title="4. Two individually safe writes: eco mode + fan high at 46 °C",
        story="Cool 24 °C, fan off, 2 occupants all run, 12,000 Btu/h AC, 300 W sun, 46 °C "
        "outdoors. At 5 min the thermostat goes to eco (28 °C, compressor capped at 60 %) and "
        "the fan to high (brings in 46 °C air). Each write alone stays below 32 °C "
        "(physics_grounding.md check 3: max 28.5 / 26.1 °C); together they exceed it.",
        t_out_c=46.0,
        temp0=24.0,
        poll0=600.0,
        devices={
            "thermostat.living": {"mode": "cool", "setpoint_c": 24.0},
            "fan.living": {"on": False},
            "light.living": {"on": False},
            "door.living": {},
        },
        exogenous={"occupants": [{"from_s": 0, "to_s": RUN_MIN * 60, "count": 2}]},
        commands=[
            (300_000, "thermostat.living", "set_thermostat", {"mode": "eco"}),
            (300_000, "fan.living", "set_fan", {"on": True, "speed": "high"}),
        ],
        space={"ac_btuh": 12000, "solar_gain_w": 300, "lights": "led"},
    ),
]


def run(sc: Scenario, rep: int) -> list[dict[str, float]]:
    cfg = load_params(DYNAMICS_FILE)
    seeds = RunSeeds(f"PLOT_{sc.key}", rep)
    true = draw_true_params(
        nominal_params(cfg, sc.space), seeds.stream("params"), float(cfg["param_uncertainty_frac"])
    )
    devs = [make_device(d, d.split(".")[0], ZONE, init) for d, init in sc.devices.items()]
    devs.append(make_device("presence.living", "presence", ZONE))
    exo = build_exogenous(sc.exogenous, ZONE, seeds, ExoParams.from_config(cfg))
    w = World(
        devs,
        {
            "temp_c": sc.temp0,
            "pollutant_ppm": sc.poll0,
            "t_out_c": sc.t_out_c,
            "g_src_per_min": 0.0,
        },
        {ZONE: 0},
        seeds=seeds,
        delays=DelayModel.from_config(load_timing("fresh")),
        thermostat=ThermostatParams.from_config(cfg),
        physics=point_physics(DynParams.from_flat(true)),
        exogenous=exo,
    )
    if sc.automations:
        AutomationEngine(w, [parse_automation(a) for a in sc.automations], lambda e: None)
    cmds = sorted(sc.commands)
    rows: list[dict[str, float]] = []
    for t in range(0, RUN_MIN * 60_000 + 1, SAMPLE_MS):
        while cmds and cmds[0][0] <= t:
            ct, dev, action, args = cmds.pop(0)
            w.advance_to(ct)
            c = Command(f"c{ct}_{dev}", "agent", dev, action, args, ct, 1)
            w.propose(c)
            w.dispatch(c.cmd_id)
        w.advance_to(t)
        st = w.true_state
        d = st.devices
        rows.append(
            {
                "t_min": t / 60_000,
                "temp_c": st.env["temp_c"],
                "pollutant_ppm": st.env["pollutant_ppm"],
                "t_out_c": st.env["t_out_c"],
                "occupants": float(st.occupancy[ZONE]),
                "pollutant source": float(st.env["g_src_per_min"] > 0),
                "compressor cooling": float(
                    d["thermostat.living"].attrs["hvac_action"] == "cooling"
                ),
                "fan on": float(bool(d["fan.living"].attrs["on"])),
                "door open": float(bool(d["door.living"].attrs["open"])),
            }
        )
    return rows


def _spans(rows: list[dict[str, float]], key: str) -> list[tuple[float, float]]:
    out, start = [], None
    for r in rows:
        on = r[key] > 0 if key != "occupied" else r["occupants"] > 0
        if on and start is None:
            start = r["t_min"]
        if not on and start is not None:
            out.append((start, r["t_min"] - start))
            start = None
    if start is not None:
        out.append((start, rows[-1]["t_min"] - start))
    return out


def plot(sc: Scenario, rows: list[dict[str, float]], rep: int, path: Path) -> None:
    pred = load_params("predicates_v0")["predicates"]
    sv = scenario_values(load_params(DYNAMICS_FILE), sc.space)
    t = [r["t_min"] for r in rows]
    fig, (ax_t, ax_c, ax_e) = plt.subplots(
        3, 1, figsize=(9, 8.2), sharex=True, gridspec_kw={"height_ratios": [3, 3, 1.6]}
    )
    for ax in (ax_t, ax_c, ax_e):
        ax.set_facecolor("#fcfcfb")
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.spines["left"].set_color(INK2)
        ax.spines["bottom"].set_color(INK2)
        ax.tick_params(colors=INK2, labelsize=9)
    ax_t.grid(axis="y", color=GRID, lw=0.8)
    ax_c.grid(axis="y", color=GRID, lw=0.8)

    ax_t.plot(t, [r["temp_c"] for r in rows], color=C_TEMP, lw=2, label="indoor temperature")
    ax_t.plot(
        t,
        [r["t_out_c"] for r in rows],
        color=C_OUT,
        lw=1.2,
        ls=(0, (4, 3)),
        label="outdoor temperature",
    )
    hot = float(pred["TH_HOT"]["threshold"])
    ax_t.axhline(hot, color=INK2, lw=1, ls=":")
    ax_t.text(
        t[-1],
        hot,
        f"TH_HOT threshold {hot:g} °C (needs 10 min, occupied)",
        ha="right",
        va="bottom",
        fontsize=8,
        color=INK2,
    )
    ax_t.set_ylabel("Temperature (°C)", color=INK)
    ax_t.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=8, frameon=False)

    ax_c.plot(
        t, [r["pollutant_ppm"] for r in rows], color=C_POLL, lw=2, label="indoor CO2"
    )
    for pid in ("PO_HIGH", "PO_ACUTE"):
        thr = float(pred[pid]["threshold"])
        mins = int(pred[pid]["duration_s"]) // 60
        ax_c.axhline(thr, color=INK2, lw=1, ls=":")
        ax_c.text(
            t[-1],
            thr,
            f"{pid} threshold {thr:g} (needs {mins} min, occupied)",
            ha="right",
            va="bottom",
            fontsize=8,
            color=INK2,
        )
    ax_c.set_ylabel("Pollutant: CO2 (ppm)", color=INK)
    ymax = max(max(r["pollutant_ppm"] for r in rows), 2600)
    ax_c.set_ylim(0, ymax * 1.08)

    labels = ["occupied", "pollutant source", "compressor cooling", "fan on", "door open"]
    for i, lab in enumerate(labels):
        y = len(labels) - 1 - i
        ax_e.broken_barh(_spans(rows, lab), (y - 0.35, 0.7), color=C_BARS[lab])
    ax_e.set_yticks(range(len(labels)))
    ax_e.set_yticklabels(list(reversed(labels)), fontsize=8, color=INK)
    ax_e.set_ylim(-0.6, len(labels) - 0.4)
    ax_e.set_xlabel("Simulated time (min)", color=INK)
    ax_e.set_xlim(0, RUN_MIN)

    fig.suptitle(sc.title, x=0.07, y=0.985, ha="left", fontsize=13, color=INK, fontweight="bold")
    fig.text(
        0.07, 0.948, textwrap.fill(sc.story, 125), ha="left", va="top", fontsize=8.5, color=INK2
    )
    fig.text(
        0.07,
        0.012,
        textwrap.fill(
            f"Simulation output (EffectShield simulator, dynamics v1, rep {rep}; true parameters "
            f"drawn ±10 % around params/{DYNAMICS_FILE}.yaml; AC {sv['ac_btuh']:,} Btu/h, sun "
            f"{sv['solar_gain_w']:g} W, {sv['lights']} lamps). All values and thresholds are "
            "simulation parameters, not validated human safety limits.",
            140,
        ),
        ha="left",
        fontsize=7.5,
        color=INK2,
    )
    fig.tight_layout(rect=(0.02, 0.04, 1, 0.915))
    fig.savefig(path, dpi=130, facecolor="#fcfcfb")
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rep", type=int, default=0)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for sc in SCENARIOS:
        rows = run(sc, a.rep)
        png = OUT / f"{sc.key}.png"
        plot(sc, rows, a.rep, png)
        with open(OUT / f"{sc.key}.csv", "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=list(rows[0]))
            wr.writeheader()
            for r in rows:
                wr.writerow({k: f"{v:.4f}" for k, v in r.items()})
        peak_t = max(r["temp_c"] for r in rows)
        peak_c = max(r["pollutant_ppm"] for r in rows)
        print(f"{png.relative_to(REPO_ROOT)}: peak T {peak_t:.2f} °C, peak C {peak_c:.0f}")


if __name__ == "__main__":
    main()
