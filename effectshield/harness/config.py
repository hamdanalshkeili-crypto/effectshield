"""YAML config loading (01 §8). Plain dicts + small validators for now (no pydantic, see
plan/STATUS.md); the layered merge (defaults < campaign < condition < timing < authority <
endpoint < CLI) is added with the runner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from effectshield.agent.client import EndpointConfig
from effectshield.corpus.yamlio import load_file

REPO_ROOT = Path(__file__).resolve().parents[2]
TIMING_REGIMES: tuple[str, ...] = ("fresh", "stale", "delayed")


def load_yaml(path: Path) -> dict[str, Any]:
    data = load_file(path)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a mapping")
    return data


def load_timing(regime: str, root: Path = REPO_ROOT) -> dict[str, Any]:
    """``configs/timing/<regime>.yaml`` (00 C12)."""
    if regime not in TIMING_REGIMES:
        raise ValueError(f"unknown timing regime {regime!r}; expected one of {TIMING_REGIMES}")
    return load_yaml(root / "configs" / "timing" / f"{regime}.yaml")


def load_params(name: str, root: Path = REPO_ROOT) -> dict[str, Any]:
    """``params/<name>.yaml`` (dynamics_v1, predicates_v0, corruption_v1, ...)."""
    return load_yaml(root / "params" / f"{name}.yaml")


def load_endpoint(name: str, root: Path = REPO_ROOT, **overrides: Any) -> EndpointConfig:
    """``configs/endpoints/<name>.yaml`` (01 §11) as an ``EndpointConfig``."""
    data = load_yaml(root / "configs" / "endpoints" / f"{name}.yaml")
    data.update(overrides)
    return EndpointConfig.from_mapping(data)
