"""Shared dynamics (00 C1). Pure functions used by sim and (later) belief.

Built so far: the thermostat hybrid control modes (bang-bang deadband + compressor
minimum-off lockout, 02 §2.2/§2.4). Point temperature/pollutant dynamics and the interval
comparison bounds are added in the next block (7-8 Oct).

Thermostat semantics (assumptions listed in plan/STATUS.md):
- Effective setpoint: ``setpoint_c`` in heat/cool, ``eco_setpoint_c`` (28 C) in eco
  (eco = cool at a fixed setpoint), none in off.
- Deadband ±``deadband_c``: cooling starts at ``T >= sp + db`` and stops at ``T <= sp - db``;
  heating starts at ``T <= sp - db`` and stops at ``T >= sp + db``.
- Lockout: the compressor cannot start before ``lockout_until_ms``. The lockout is set to
  ``t + lockout_ms`` (a) whenever the compressor stops, and (b) when a command switches the
  mode from ``off`` to an active mode (so cooling never starts earlier than
  accept + lockout after an off->cool switch; test S6).
- A running compressor whose desired action changes (e.g. cool->heat) stops first; it can
  restart only after the lockout.
"""

from __future__ import annotations

from dataclasses import dataclass

from effectshield.core.types import SimMs

ACTIVE_MODES: frozenset[str] = frozenset({"heat", "cool", "eco"})


@dataclass(frozen=True, slots=True)
class ThermostatParams:
    deadband_c: float = 0.5
    lockout_ms: SimMs = 180_000
    eco_setpoint_c: float = 28.0


@dataclass(frozen=True, slots=True)
class ThermostatControl:
    """Hybrid control state of a thermostat."""

    mode: str  # off | heat | cool | eco
    setpoint_c: float
    hvac_action: str  # idle | heating | cooling
    lockout_until_ms: SimMs


def effective_setpoint(mode: str, setpoint_c: float, p: ThermostatParams) -> float | None:
    if mode == "eco":
        return p.eco_setpoint_c
    if mode in ("heat", "cool"):
        return setpoint_c
    return None


def desired_action(ctrl: ThermostatControl, temp_c: float, p: ThermostatParams) -> str:
    """Action the bang-bang controller wants, ignoring the lockout."""
    sp = effective_setpoint(ctrl.mode, ctrl.setpoint_c, p)
    if sp is None:
        return "idle"
    db = p.deadband_c
    if ctrl.mode in ("cool", "eco"):
        if ctrl.hvac_action == "cooling":
            return "idle" if temp_c <= sp - db else "cooling"
        return "cooling" if temp_c >= sp + db else "idle"
    # heat
    if ctrl.hvac_action == "heating":
        return "idle" if temp_c >= sp + db else "heating"
    return "heating" if temp_c <= sp - db else "idle"


def control_step(
    ctrl: ThermostatControl, temp_c: float, t: SimMs, p: ThermostatParams
) -> ThermostatControl:
    """Advance the hvac action at time ``t`` given the current temperature."""
    want = desired_action(ctrl, temp_c, p)
    cur = ctrl.hvac_action
    if cur != "idle" and want != cur:
        # stop the compressor; the minimum-off lockout starts now
        return ThermostatControl(ctrl.mode, ctrl.setpoint_c, "idle", t + p.lockout_ms)
    if cur == "idle" and want != "idle" and t >= ctrl.lockout_until_ms:
        return ThermostatControl(ctrl.mode, ctrl.setpoint_c, want, ctrl.lockout_until_ms)
    return ctrl


def apply_mode_command(
    ctrl: ThermostatControl,
    mode: str,
    setpoint_c: float | None,
    t: SimMs,
    p: ThermostatParams,
) -> ThermostatControl:
    """Effect of an accepted ``set_thermostat`` at time ``t`` (after the accept delay).

    The hvac action itself is updated by the next ``control_step``.
    """
    lockout = ctrl.lockout_until_ms
    if ctrl.mode == "off" and mode in ACTIVE_MODES:
        lockout = max(lockout, t + p.lockout_ms)
    sp = ctrl.setpoint_c if setpoint_c is None else float(setpoint_c)
    return ThermostatControl(mode, sp, ctrl.hvac_action, lockout)
