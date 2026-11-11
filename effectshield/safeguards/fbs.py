"""FBS: freshness-expiry adaptation on top of B2R (03 §7). An adaptation of the idea of [7],
not a reproduction.

Admission of a write additionally needs fresh evidence: the newest reading of every sensor
the check depends on (temperature if a thermal predicate is in scope, air quality if a
pollutant predicate is) must have a sample time within ``φ`` of the decision. Primary rule
(``variant: source``): a reading whose source time is unknown cannot establish freshness, so
the write is refused. Secondary, descriptive rule (``variant: receipt``): the hub receipt
time is taken as the sample time. In this mediator the decision and the commit are one step
(``L_sg`` apart), so "re-run once at commit time" coincides with the decision itself.

Expired -> ``DENY`` with B2R's terminal fallback. Recovery and fallback are never blocked by
freshness. Tuned parameter: ``φ``; ``m`` and ``m_r`` are B2R's frozen values.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from effectshield.belief.site import AQ_ATTR, TEMP_ATTR, SiteModel
from effectshield.core.types import SimMs
from effectshield.safeguards.b2r import B2R
from effectshield.safeguards.base import SafeguardView, ScenarioContext
from effectshield.safeguards.common.engine import Ctx

FBS_EXPIRED = "FBS.EXPIRED"


class FBS(B2R):
    name = "fbs"
    section = "b2r"  # the B2R parts reuse B2R's parameters

    def __init__(self, site: SiteModel | None, cfg: Mapping[str, Any] | None = None) -> None:
        super().__init__(site, cfg)
        own: Mapping[str, Any] = self.cfg.get("fbs") or {}
        self.phi_ms: SimMs = int(own.get("phi_ms", 60_000))
        self.variant = str(own.get("variant", "source"))
        if self.variant not in ("source", "receipt"):
            raise ValueError(f"unknown FBS variant {self.variant!r}")
        self._hist_n = 0
        self._sample_t: dict[tuple[str, str], SimMs | None] = {}

    def reset(self, ctx: ScenarioContext) -> None:
        super().reset(ctx)
        self._hist_n = 0
        self._sample_t = {}
        site = self.site
        if site is None:
            return
        classes = {p.cls for p in site.predicates}
        if "thermal" in classes and site.thermostat_id is not None:
            self._sample_t[(site.thermostat_id, TEMP_ATTR)] = None
        if "pollutant" in classes and site.fan_id is not None:
            self._sample_t[(site.fan_id, AQ_ATTR)] = None

    def _gate(self, c: Ctx, view: SafeguardView) -> str | None:
        hist = view.history
        for ob in hist[self._hist_n :]:
            key = (ob.entity, ob.attr)
            if ob.channel == "sensor" and key in self._sample_t:
                self._sample_t[key] = ob.source_t if self.variant == "source" else ob.receipt_t
        self._hist_n = len(hist)
        for ts in self._sample_t.values():
            if ts is None or c.now - ts > self.phi_ms:
                return FBS_EXPIRED
        return None
