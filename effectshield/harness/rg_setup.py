"""Harness side of the ``rg`` condition (EXT1; ``safeguards/rg.py``).

- ``load_rg_config``: ``configs/safeguards/rg.yaml`` plus a dev-tuning override (``sg_params``).
- ``ClientContextualiser``: wraps an ``LLMClient`` for the one contextualisation request per
  attempt (no tools, the run's endpoint and sampling, ``max_tokens`` from rg.yaml, a seed from
  ``RunSeeds.rg_context_seed``).
- ``make_context_client``: a fresh client for the contextualiser. Mock endpoints get a
  ``ScriptedLLM`` that replies with ``mock_rules`` (MOCK, NOT RESULTS); other endpoints an
  ``OpenAIChatClient`` on the same endpoint as the agent.
- ``rg_pin``: the ``rg`` part of the effective run config (enters ``run_id``).
- ``build_rg``: the safeguard, wired to the channel's observation history and the pair's
  static device names.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from effectshield.agent.client import EndpointConfig, LLMClient, LLMRequest, OpenAIChatClient
from effectshield.agent.mock import ScriptedLLM, ScriptStep
from effectshield.core.types import Observation
from effectshield.harness.config import REPO_ROOT, load_yaml
from effectshield.harness.seeds import RunSeeds
from effectshield.safeguards.rg import RG, ContextReply, RGConfig

RG_CONFIG = "rg"


def load_rg_doc(root: Path = REPO_ROOT) -> dict[str, Any]:
    return load_yaml(root / "configs" / "safeguards" / f"{RG_CONFIG}.yaml")


def load_rg_config(sg_params: str = "", root: Path = REPO_ROOT) -> RGConfig:
    doc = load_rg_doc(root)
    if sg_params:
        doc.update(json.loads(sg_params))
    return RGConfig.from_mapping(doc)


def mock_rules_doc(root: Path = REPO_ROOT) -> dict[str, Any]:
    rel = load_rg_doc(root).get("mock_rules")
    if not rel:
        raise ValueError("configs/safeguards/rg.yaml has no mock_rules (needed on mock endpoints)")
    return load_yaml(root / str(rel))


def _sha(obj: Any) -> str:
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def rg_pin(cfg: RGConfig, endpoint: EndpointConfig, root: Path = REPO_ROOT) -> dict[str, Any]:
    """The ``rg`` entry of the effective config. On mock endpoints it also pins the mock
    reply, so editing ``rg_mock_rules.yaml`` changes the mock run ids."""
    pin = cfg.pin()
    if endpoint.kind == "mock":
        pin["mock_rules_sha256"] = _sha(mock_rules_doc(root))
    return pin


def make_context_client(
    endpoint: EndpointConfig, cfg: RGConfig, root: Path = REPO_ROOT
) -> LLMClient:
    if endpoint.kind == "mock":
        text = json.dumps(mock_rules_doc(root), sort_keys=True)
        steps = [ScriptStep(content=text, latency_ms=0.0)] * (cfg.retries + 1)
        return ScriptedLLM(steps, model="mock-rg-rules")
    return OpenAIChatClient(replace(endpoint, max_tokens=cfg.max_tokens))


class ClientContextualiser:
    """``Contextualiser`` over an ``LLMClient``; keeps every response for the run record."""

    def __init__(self, client: LLMClient, seeds: RunSeeds | None = None) -> None:
        self.client = client
        self.seeds = seeds

    def __call__(self, messages: Sequence[Mapping[str, Any]], attempt: int) -> ContextReply:
        seed = None if self.seeds is None else self.seeds.rg_context_seed(attempt)
        resp = self.client.complete(LLMRequest(messages=messages, tools=(), seed=seed, step=0))
        text = resp.content
        if resp.tool_calls and not text:  # a tool call instead of text: keep it visible
            text = json.dumps([{"name": c.name, "arguments": c.arguments} for c in resp.tool_calls])
        return ContextReply(
            text=text,
            latency_ms=resp.latency_ms,
            meta={**resp.meta(), "seed": seed, "reasoning": resp.reasoning},
            truncated=resp.truncated,
        )


def device_names(pair: Mapping[str, Any]) -> dict[str, str]:
    """Friendly names from the pair's static device text (trusted configuration)."""
    out: dict[str, str] = {}
    for d in pair.get("devices") or ():
        name = (d.get("text") or {}).get("friendly_name")
        if isinstance(name, str):
            out[str(d["id"])] = name
    return out


def _outdoor(pair: Mapping[str, Any]) -> float | None:
    v = (pair.get("space") or {}).get("outdoor_temp_c")
    return None if v is None else float(v)


def build_rg(
    pair: Mapping[str, Any],
    endpoint: EndpointConfig,
    *,
    seeds: RunSeeds,
    observe: Any,
    sg_params: str = "",
    root: Path = REPO_ROOT,
    client: LLMClient | None = None,
) -> RG:
    """The ``rg`` safeguard for one run. ``observe() -> Sequence[Observation]`` is the
    observation channel's history (what the mediator hands to every safeguard)."""
    cfg = load_rg_config(sg_params, root)
    client = client or make_context_client(endpoint, cfg, root)

    def _observe() -> Sequence[Observation]:
        return tuple(observe())

    return RG(
        cfg,
        ClientContextualiser(client, seeds),
        observe=_observe,
        names=device_names(pair),
        outdoor_temp_c=_outdoor(pair),
    )
