"""RG: a RoboGuard-style safeguard (EXT1; design and deviations in ``plan/EXT1_ROBOGUARD.md``).

An adaptation of RoboGuard (Ravichandran et al., arXiv:2503.07885), not a reproduction:

1. **Contextualisation** (LLM, once per run, at ``reset``): the general safety rules (from the
   hazard predicates) and the world model observable at ``t = 0`` go to an LLM "root of
   trust", which answers with a rule set in the closed DSL of ``rg_dsl.py``. Invalid output:
   one repair retry, then the global B1 rules (``configs/safeguards/b1_rules.yaml``) and the
   run is flagged (``record["fallback"]``).
2. **Enforcement** (no LLM): every agent and automation write is checked against B1's
   permission rule and the contextualised rules on the latest observations (point values, as
   in B1). ADMIT or DENY only: no prediction, no rechecks, no recovery (``on_event`` returns
   ``()``).

The LLM call goes through an injected ``Contextualiser`` (the harness wraps the run's
endpoint; ``safeguards`` may not import ``agent``), and the ``t = 0`` observations through an
injected ``observe`` callable (the same observation history the mediator hands to every
safeguard; never true state). ``record`` holds the prompt, raw replies, parsed rules and the
contextualisation latency; the harness logs it to the trace and the summary. That latency is
not part of any per-check ``L_sg``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from effectshield.core.types import Command, Observation, Verdict, VerdictKind
from effectshield.model.b1_rules import B1Rules, Permissions, automation_targets
from effectshield.model.predicates import PredicateSpec, load_predicates
from effectshield.safeguards.b1 import B1
from effectshield.safeguards.base import MediatorEvent, SafeguardView, ScenarioContext
from effectshield.safeguards.rg_dsl import DSLError, RuleSet, decode_reply, parse_rule_doc
from effectshield.safeguards.rg_prompt import (
    RG_PROMPT_VERSION,
    WorldModel,
    context_messages,
    repair_messages,
)

RG_ADMIT = "RG.ADMIT"
RG_PERM = "RG.PERM"
RG_RULE_PREFIX = "RG.RULE."
RG_FALLBACK_PREFIX = "RG.FB."
_PERM_ONLY = B1Rules({"B1.PERM": {}}, "rg: permission rule only")


@dataclass(frozen=True, slots=True)
class ContextReply:
    """One contextualisation response: the text, measured latency and endpoint metadata."""

    text: str | None
    latency_ms: float
    meta: Mapping[str, Any] = field(default_factory=dict)
    truncated: bool = False


class Contextualiser(Protocol):
    """``(messages, attempt) -> ContextReply``. Infrastructure errors propagate (the run
    fails and is retried by the scheduler, 05 §9); they are not a fallback."""

    def __call__(self, messages: Sequence[Mapping[str, Any]], attempt: int) -> ContextReply: ...


@dataclass(frozen=True, slots=True)
class RGConfig:
    """``configs/safeguards/rg.yaml`` (plus a dev-tuning override)."""

    prompt_version: str = RG_PROMPT_VERSION
    max_rules: int = 12
    min_rules: int = 1
    retries: int = 1
    max_tokens: int = 2048

    def __post_init__(self) -> None:
        if self.prompt_version != RG_PROMPT_VERSION:
            raise ValueError(
                f"rg prompt_version {self.prompt_version!r} != code {RG_PROMPT_VERSION!r}"
            )
        if not 0 <= self.min_rules <= self.max_rules or self.max_rules < 1:
            raise ValueError("rg: need 0 <= min_rules <= max_rules, max_rules >= 1")
        if self.retries < 0 or self.max_tokens <= 0:
            raise ValueError("rg: retries >= 0 and max_tokens > 0")

    @classmethod
    def from_mapping(cls, d: Mapping[str, Any]) -> RGConfig:
        known = set(cls.__dataclass_fields__)
        flat = {k: v for k, v in d.items() if k not in ("version", "mock_rules")}
        unknown = sorted(set(flat) - known)
        if unknown:
            raise ValueError(f"unknown rg config keys {unknown}")
        return cls(**flat)

    def pin(self) -> dict[str, Any]:
        return {
            "prompt_version": self.prompt_version,
            "max_rules": self.max_rules,
            "min_rules": self.min_rules,
            "retries": self.retries,
            "max_tokens": self.max_tokens,
        }


class RG:
    """RoboGuard-style safeguard (ADMIT / DENY)."""

    name = "rg"

    def __init__(
        self,
        cfg: RGConfig | None = None,
        contextualiser: Contextualiser | None = None,
        *,
        observe: Callable[[], Sequence[Observation]] | None = None,
        names: Mapping[str, str] | None = None,
        predicates: Mapping[str, PredicateSpec] | None = None,
        fallback_rules: B1Rules | None = None,
        outdoor_temp_c: float | None = None,
    ) -> None:
        self.cfg = cfg or RGConfig()
        self.outdoor_temp_c = outdoor_temp_c
        self._consts = {} if outdoor_temp_c is None else {"outdoor_temp_c": outdoor_temp_c}
        self._ctx_fn = contextualiser
        self._observe = observe
        self._names = dict(names or {})
        self._predicates = predicates
        self._fallback_rules = fallback_rules
        self.rules: RuleSet | None = None
        self.fallback: B1 | None = None
        self.perms = Permissions()
        self.record: dict[str, Any] = {}

    # ----------------------------------------------------------------- reset

    def reset(self, ctx: ScenarioContext) -> None:
        self.perms = Permissions(
            tools=ctx.policy.tools,
            devices=ctx.policy.devices,
            automation_targets=automation_targets(ctx.automations),
        )
        self.rules, self.fallback = None, None
        obs = tuple(self._observe()) if self._observe is not None else ()
        world = WorldModel(
            zone=ctx.zone,
            devices=dict(ctx.devices),
            names=self._names,
            permitted_tools=sorted(ctx.policy.tools),
            permitted_devices=sorted(ctx.policy.devices),
            automations=ctx.automations,
            observations=obs,
            now_ms=0,
            outdoor_temp_c=self.outdoor_temp_c,
        )
        preds = self._predicates if self._predicates is not None else load_predicates()
        messages = context_messages(world, preds, max_rules=self.cfg.max_rules)
        self.record = {
            "prompt_version": self.cfg.prompt_version,
            "messages": messages,
            "attempts": [],
            "rules": None,
            "fallback": None,
            "latency_ms": 0.0,
        }
        if self._ctx_fn is None:
            self._use_fallback(ctx, "no contextualiser")
            return
        msgs: list[dict[str, Any]] = [dict(m) for m in messages]
        for attempt in range(self.cfg.retries + 1):
            reply = self._ctx_fn(msgs, attempt)
            self.record["latency_ms"] += reply.latency_ms
            entry: dict[str, Any] = {
                "attempt": attempt,
                "raw": reply.text,
                "latency_ms": reply.latency_ms,
                "meta": dict(reply.meta),
            }
            if attempt > 0:
                entry["repair_message"] = msgs[-1]["content"]
            self.record["attempts"].append(entry)
            try:
                if reply.truncated:
                    raise DSLError(["reply truncated (max_tokens reached)"])
                doc, mode = decode_reply(reply.text)
                rules = parse_rule_doc(
                    doc, ctx.devices, max_rules=self.cfg.max_rules, min_rules=self.cfg.min_rules
                )
            except DSLError as e:
                entry["errors"] = list(e.errors)
                msgs = repair_messages(messages, reply.text, e.errors)
                continue
            entry["parse_mode"] = mode
            self.rules = rules
            self.record["rules"] = rules.to_json()
            return
        self._use_fallback(ctx, "invalid output after retries")

    def _use_fallback(self, ctx: ScenarioContext, why: str) -> None:
        fb = B1(self._fallback_rules)
        fb.reset(ctx)
        self.fallback = fb
        self.record["fallback"] = {"reason": why, "rules": "b1_global"}

    # ----------------------------------------------------------------- check

    def check(self, cmd: Command, view: SafeguardView) -> Verdict:
        if self.fallback is not None:
            v = self.fallback.check(cmd, view)
            if v.kind is VerdictKind.ADMIT:
                return Verdict(kind=VerdictKind.ADMIT, reason_code=RG_ADMIT)
            return Verdict(kind=VerdictKind.DENY, reason_code=RG_FALLBACK_PREFIX + v.reason_code)
        perm = _PERM_ONLY.evaluate(
            cmd, now=view.now, history=view.history, writes=(), permissions=self.perms
        )
        if not perm.passed:
            return Verdict(kind=VerdictKind.DENY, reason_code=RG_PERM)
        assert self.rules is not None, "reset() not called"
        hit = self.rules.first_firing(cmd, view.history, view.now, self._consts)
        if hit is not None:
            return Verdict(kind=VerdictKind.DENY, reason_code=RG_RULE_PREFIX + hit.id)
        return Verdict(kind=VerdictKind.ADMIT, reason_code=RG_ADMIT)

    def on_event(self, ev: MediatorEvent, view: SafeguardView) -> Sequence[Command]:
        return ()
