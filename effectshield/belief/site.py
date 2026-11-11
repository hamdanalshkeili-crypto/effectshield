"""What an effect-based safeguard is allowed to know about the site (03 §3; 00 C1).

``SiteModel`` is plain data built by the harness (``harness/site.py``) from the pair file
and the parameter files, and handed to the safeguard when it is constructed. It holds the
*model* side only: the parameter box (scenario nominal ± uncertainty), constants of the
thermostat controller, bounds on the exogenous inputs, the sensor noise bound, the attacker
limits the safeguard assumes, actuator delay ranges and the hazard predicates. It never
holds the true parameters, the exogenous timelines, the attack block or the version.

Single-zone scope (D2 fallback scope): at most one fan and one thermostat. A pair with more
is marked ``unsupported`` and the safeguards answer ``UNDETERMINED``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from effectshield.core.types import Interval, MsInterval, SimMs
from effectshield.model.dynamics import ParamBox, ThermostatParams
from effectshield.model.predicates import PredicateSpec

TEMP_ATTR = "temperature_c"
AQ_ATTR = "air_quality_ppm"
OCC_ATTR = "occupied"


@dataclass(frozen=True, slots=True)
class SiteModel:
    params: ParamBox
    thermostat: ThermostatParams
    t_out_c: Interval
    n_occ_max: float
    """Most occupants the room can hold (assumption; default: the pair's declared maximum)."""
    g_src_max: float
    """Largest pollutant source rate (ppm/min) that can be active (pair's declared maximum)."""
    noise_eps: Mapping[str, float]
    """Sensor attribute -> bound on the absolute sensor noise (k × noise sd)."""
    a_max_ms: SimMs
    """Largest age of an observation whose source time is unknown (attacker limit A_max)."""
    tick_ms: SimMs
    delays: Mapping[str, MsInterval]
    """Device kind -> actuator delay range."""
    predicates: tuple[PredicateSpec, ...]
    """The thermal and pollutant predicates to enforce (access predicates are excluded)."""
    fan_id: str | None = None
    thermostat_id: str | None = None
    presence_id: str | None = None
    door_open: frozenset[bool] = frozenset({False})
    brightness: Interval = field(default_factory=lambda: Interval(0.0, 0.0))
    unsupported: tuple[str, ...] = ()
    assumptions: Mapping[str, object] = field(default_factory=dict)

    def delay_for(self, kind: str) -> MsInterval:
        return self.delays.get(kind, MsInterval(0, 0))
