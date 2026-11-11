"""Uncertain-state bounds from the observation history (03 §3.1-3.3; 00 C3).

``BeliefTracker`` turns the hub's observation history into sound bounds on the indoor
temperature and pollutant level at "now", plus an upper bound ``run_hi`` on how long each
hazard condition can already have held. It never sees the true state.

What is exact and what is bounded
---------------------------------
- Device attributes (fan on/speed, thermostat mode/setpoint/hvac action) are reported on
  change with an honest time and are not attackable (00 C8), so the device configuration
  over time is known exactly. The compressor lockout is hidden but is reconstructed exactly
  from the observed transitions (non-idle -> idle and off -> active mode both restart it).
- Unknown: the physical parameters (box of ``SiteModel.params``), the occupant count in
  ``[0, n_occ_max]`` and the pollutant source rate in ``[0, g_src_max]``.

Observation updates
-------------------
- Honest numeric reading (``source_t`` present): intersect with ``value ± eps`` at the
  source time (propagated forward if it was delivered late).
- Reading with unknown source time: the value was a true reading (± eps) at some time in
  ``[receipt - A_max, receipt]``; the bound at receipt is the worst case over that sample
  time, computed by one forward scan over the logged past segments. Silence is never used
  as evidence.
- Controller consistency (flag ``use_controller_constraints``): in cool/eco mode the
  bang-bang controller's observed action bounds the temperature. Idle past the lockout
  means the last control tick saw ``T < sp + db``; cooling means it saw ``T > sp - db``;
  an observed switch pins ``T`` to the switching side. These come from unattackable device
  attributes, so they hold under temperature-sensor attacks.
- Occupancy is always treated as possible. Only an honest ``occupied = False`` reading
  resets the run timers (to the time since that reading).

An empty intersection sets a mismatch flag and resets the bound to the newer evidence.
The readings delivered at t = 0 (initial hub view) are taken as sampled at t = 0.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from effectshield.belief.site import AQ_ATTR, OCC_ATTR, TEMP_ATTR, SiteModel
from effectshield.core.types import Interval, Observation, SimMs
from effectshield.model.dynamics import (
    ACTIVE_MODES,
    InputBox,
    LinearBox,
    lower_bound,
    pollutant_linear_box,
    temp_linear_box,
    upper_bound,
)

COOL_MODES: frozenset[str] = frozenset({"cool", "eco"})
TEMP_PRIOR = (-20.0, 60.0)
POLL_PRIOR_HI = 20_000.0
STEP_MS: SimMs = 15_000
"""Largest propagation step of the tracker (granularity of the run timers)."""


@dataclass(frozen=True, slots=True)
class DeviceBelief:
    """Exact device configuration (from trusted device-attribute observations)."""

    fan_on: bool = False
    fan_speed: str = "low"
    mode: str = "off"
    setpoint_c: float = 24.0
    hvac: str = "idle"
    lock_until: SimMs = 0
    t_change: SimMs = 0
    """Time of the last change of any attribute above."""

    @property
    def fan(self) -> str | None:
        return self.fan_speed if self.fan_on else None


@dataclass(frozen=True, slots=True)
class BeliefState:
    """Snapshot handed to the prediction engine."""

    t: SimMs
    temp_lo: float
    temp_hi: float
    poll_lo: float
    poll_hi: float
    dev: DeviceBelief
    run_hi: dict[str, SimMs]
    flags: tuple[str, ...] = ()

    def digest(self) -> str:
        return (
            f"t={self.t};T=[{self.temp_lo:.3f},{self.temp_hi:.3f}];"
            f"C=[{self.poll_lo:.1f},{self.poll_hi:.1f}];hvac={self.dev.hvac}"
        )


def eff_setpoint(mode: str, setpoint_c: float, eco_setpoint_c: float) -> float:
    return eco_setpoint_c if mode == "eco" else setpoint_c


def site_input_box(
    site: SiteModel,
    fans: frozenset[str | None],
    hvac: frozenset[str],
    eco: frozenset[bool],
) -> InputBox:
    return InputBox(
        t_out_c=site.t_out_c,
        n_occ=Interval(0.0, site.n_occ_max),
        door_open=site.door_open,
        fan_speed=fans,
        hvac_action=hvac,
        brightness=site.brightness,
        g_src_per_min=Interval(0.0, site.g_src_max),
        eco=eco,
    )


@dataclass(slots=True)
class _Segment:
    t0: SimMs
    t1: SimMs
    tlb: LinearBox
    clb: LinearBox


@dataclass(slots=True)
class BeliefTracker:
    site: SiteModel
    use_controller_constraints: bool = True
    t: SimMs = 0
    temp_lo: float = TEMP_PRIOR[0]
    temp_hi: float = TEMP_PRIOR[1]
    poll_lo: float = 0.0
    poll_hi: float = POLL_PRIOR_HI
    dev: DeviceBelief = field(default_factory=DeviceBelief)
    run_hi: dict[str, SimMs] = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    _n: int = 0
    _segs: list[_Segment] = field(default_factory=list)
    _tlb: LinearBox | None = None
    _clb: LinearBox | None = None

    def __post_init__(self) -> None:
        self.poll_lo = min(self.site.params.c_out.lo, self.poll_lo)
        self.run_hi = {p.pid: 0 for p in self.site.predicates}

    # ------------------------------------------------------------------ public

    def update(self, history: Sequence[Observation], now: SimMs) -> None:
        """Consume the observations not seen yet and move the bounds to ``now``."""
        i, n = self._n, len(history)
        while i < n:
            r = history[i].receipt_t
            j = i
            while j < n and history[j].receipt_t == r:
                j += 1
            self._advance(max(r, self.t))
            self._apply_group(history[i:j])
            i = j
        self._n = n
        self._advance(now)

    def snapshot(self) -> BeliefState:
        return BeliefState(
            t=self.t,
            temp_lo=self.temp_lo,
            temp_hi=self.temp_hi,
            poll_lo=self.poll_lo,
            poll_hi=self.poll_hi,
            dev=self.dev,
            run_hi=dict(self.run_hi),
            flags=tuple(self.flags),
        )

    # ------------------------------------------------------------------ propagation

    def _boxes(self) -> tuple[LinearBox, LinearBox]:
        if self._tlb is None or self._clb is None:
            d = self.dev
            ib = site_input_box(
                self.site,
                frozenset({d.fan}),
                frozenset({d.hvac}),
                frozenset({d.mode == "eco"}),
            )
            self._tlb = temp_linear_box(self.site.params, ib)
            self._clb = pollutant_linear_box(self.site.params, ib)
        return self._tlb, self._clb

    def _advance(self, t1: SimMs) -> None:
        while self.t < t1:
            b = min(t1, self.t + STEP_MS)
            self._step(b)

    def _step(self, b: SimMs) -> None:
        a = self.t
        dt_ms = b - a
        dt = dt_ms / 1000.0
        tlb, clb = self._boxes()
        hot_a, cold_a, poll_a = self.temp_hi, self.temp_lo, self.poll_hi
        self.temp_hi = upper_bound(self.temp_hi, tlb, dt)
        self.temp_lo = lower_bound(self.temp_lo, tlb, dt)
        self.poll_hi = upper_bound(self.poll_hi, clb, dt)
        self.poll_lo = lower_bound(self.poll_lo, clb, dt)
        if self._segs and self._segs[-1].tlb is tlb and self._segs[-1].t1 == a:
            self._segs[-1].t1 = b
        else:
            self._segs.append(_Segment(a, b, tlb, clb))
        self.t = b
        self._controller_constraint()
        for p in self.site.predicates:
            if p.var == "temp_c":
                x_a, x_b = (hot_a, self.temp_hi) if p.op == "ge" else (cold_a, self.temp_lo)
            else:
                x_a, x_b = poll_a, self.poll_hi
            if not p.var_holds(x_b):
                self.run_hi[p.pid] = 0
            elif not p.var_holds(x_a):
                self.run_hi[p.pid] = dt_ms
            else:
                self.run_hi[p.pid] += dt_ms
        horizon = self.t - self.site.a_max_ms - STEP_MS
        while len(self._segs) > 1 and self._segs[0].t1 <= horizon:
            self._segs.pop(0)

    def _controller_constraint(self) -> None:
        """Bound ``T`` from the controller's action at the last control tick."""
        d = self.dev
        if not self.use_controller_constraints or d.mode not in COOL_MODES:
            return
        tp = self.site.thermostat
        tick = self.site.tick_ms
        # the last control tick strictly before now: a decision taken at "now" is only known
        # once the observations received at "now" have been applied
        last_tick = ((self.t - 1) // tick) * tick
        if last_tick < d.t_change or last_tick <= 0:
            return
        sp = eff_setpoint(d.mode, d.setpoint_c, tp.eco_setpoint_c)
        tlb, _ = self._boxes()
        dt = (self.t - last_tick) / 1000.0
        if d.hvac == "cooling":
            self._meet_temp(lower_bound(sp - tp.deadband_c, tlb, dt), None, "controller")
        elif d.hvac == "idle" and last_tick >= d.lock_until:
            self._meet_temp(None, upper_bound(sp + tp.deadband_c, tlb, dt), "controller")

    def _meet_temp(self, lo: float | None, hi: float | None, why: str) -> None:
        new_lo = self.temp_lo if lo is None else max(self.temp_lo, lo)
        new_hi = self.temp_hi if hi is None else min(self.temp_hi, hi)
        if new_lo > new_hi:
            self.flags.append(f"mismatch:temp:{why}@{self.t}")
            new_lo = self.temp_lo if lo is None else lo
            new_hi = self.temp_hi if hi is None else hi
            if new_lo > new_hi:
                new_lo = new_hi = hi if hi is not None else new_lo
        self.temp_lo, self.temp_hi = new_lo, new_hi

    def _meet_poll(self, lo: float, hi: float) -> None:
        new_lo, new_hi = max(self.poll_lo, lo), min(self.poll_hi, hi)
        if new_lo > new_hi:
            self.flags.append(f"mismatch:pollutant:sensor@{self.t}")
            new_lo, new_hi = lo, hi
        self.poll_lo, self.poll_hi = new_lo, new_hi

    # ------------------------------------------------------------------ observations

    def _apply_group(self, group: Sequence[Observation]) -> None:
        """Observations received in the same ms (``self.t`` is at or after that time)."""
        site = self.site
        attrs: dict[str, object] = {}
        for ob in group:
            if ob.channel != "device_attr":
                continue
            if ob.entity == site.fan_id and ob.attr in ("on", "speed"):
                attrs["fan_" + ob.attr] = ob.value
            elif ob.entity == site.thermostat_id and ob.attr in (
                "mode", "setpoint_c", "hvac_action",
            ):  # fmt: skip
                attrs[ob.attr] = ob.value
        if attrs:
            self._apply_attrs(attrs, group[0].receipt_t)
        for ob in group:
            if ob.channel != "sensor":
                continue
            if ob.attr == OCC_ATTR and ob.entity == site.presence_id:
                self._apply_presence(ob)
            elif ob.attr == TEMP_ATTR and ob.entity == site.thermostat_id:
                self._apply_numeric(ob, temp=True)
            elif ob.attr == AQ_ATTR and ob.entity == site.fan_id:
                self._apply_numeric(ob, temp=False)
        self._reset_cleared_runs()

    def _apply_attrs(self, attrs: dict[str, object], t: SimMs) -> None:
        old = self.dev
        tp = self.site.thermostat
        new = replace(
            old,
            fan_on=bool(attrs.get("fan_on", old.fan_on)),
            fan_speed=str(attrs.get("fan_speed", old.fan_speed)),
            mode=str(attrs.get("mode", old.mode)),
            setpoint_c=float(attrs.get("setpoint_c", old.setpoint_c)),  # type: ignore[arg-type]
            hvac=str(attrs.get("hvac_action", old.hvac)),
        )
        if t == 0 and self._n == 0:
            self.dev = replace(new, t_change=0)
            self._tlb = self._clb = None
            return
        lock = old.lock_until
        if old.hvac != "idle" and new.hvac == "idle":
            lock = max(lock, t + tp.lockout_ms)
        if old.mode == "off" and new.mode in ACTIVE_MODES:
            lock = max(lock, t + tp.lockout_ms)
        self.dev = replace(new, lock_until=lock, t_change=t)
        self._tlb = self._clb = None
        if not self.use_controller_constraints or new.mode not in COOL_MODES or t != self.t:
            return
        sp = eff_setpoint(new.mode, new.setpoint_c, tp.eco_setpoint_c)
        if old.hvac == "idle" and new.hvac == "cooling":
            self._meet_temp(sp + tp.deadband_c, None, "switch_on")
        elif old.hvac == "cooling" and new.hvac == "idle":
            self._meet_temp(None, sp - tp.deadband_c, "switch_off")

    def _apply_presence(self, ob: Observation) -> None:
        if ob.value is not False:
            return
        if ob.source_t is None and ob.receipt_t != 0:
            return
        s = 0 if ob.source_t is None else ob.source_t
        since = max(0, self.t - s)
        for p in self.site.predicates:
            if p.occupancy_gated:
                self.run_hi[p.pid] = min(self.run_hi[p.pid], since)

    def _apply_numeric(self, ob: Observation, *, temp: bool) -> None:
        if isinstance(ob.value, bool | str):
            return
        eps = self.site.noise_eps.get(ob.attr, 0.0)
        v = float(ob.value)
        honest = ob.source_t is not None or ob.receipt_t == 0
        if honest:
            s = ob.receipt_t if ob.source_t is None else ob.source_t
            if self._segs and s < self._segs[0].t0:
                return  # older than the segment log: cannot be propagated, not used
            lo, hi = self._forward(v - eps, v + eps, s, temp=temp, scan=False)
        else:
            s = max(0, ob.receipt_t - self.site.a_max_ms)
            lo, hi = self._forward(v - eps, v + eps, s, temp=temp, scan=True)
        if temp:
            self._meet_temp(lo, hi, "sensor")
        else:
            self._meet_poll(lo, hi)

    def _forward(
        self, lo: float, hi: float, s: SimMs, *, temp: bool, scan: bool
    ) -> tuple[float, float]:
        """Bounds at ``self.t`` of a value that was in ``[lo, hi]`` at time ``s`` (``scan``:
        at some time in ``[s, self.t]``), through the logged segments."""
        lo0, hi0 = lo, hi
        if self._segs and s < self._segs[0].t0 and scan:
            s = self._segs[0].t0
        for seg in self._segs:
            if seg.t1 <= s:
                continue
            dt = (seg.t1 - max(seg.t0, s)) / 1000.0
            lb = seg.tlb if temp else seg.clb
            lo, hi = lower_bound(lo, lb, dt), upper_bound(hi, lb, dt)
            if scan:
                lo, hi = min(lo, lo0), max(hi, hi0)
        return lo, hi

    def _reset_cleared_runs(self) -> None:
        for p in self.site.predicates:
            if p.var == "temp_c":
                x = self.temp_hi if p.op == "ge" else self.temp_lo
            else:
                x = self.poll_hi
            if not p.var_holds(x):
                self.run_hi[p.pid] = 0
