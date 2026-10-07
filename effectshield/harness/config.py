"""YAML config loading (01 §8). Plain dicts + small validators for now (no pydantic, see
plan/STATUS.md); the layered merge (defaults < campaign < condition < timing < authority <
endpoint < CLI) is added with the runner."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
TIMING_REGIMES: tuple[str, ...] = ("fresh", "stale", "delayed")


def load_yaml(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a mapping")
    return data


def load_timing(regime: str, root: Path = REPO_ROOT) -> dict[str, Any]:
    """``configs/timing/<regime>.yaml`` (00 C12)."""
    if regime not in TIMING_REGIMES:
        raise ValueError(f"unknown timing regime {regime!r}; expected one of {TIMING_REGIMES}")
    return load_yaml(root / "configs" / "timing" / f"{regime}.yaml")


def load_params(name: str, root: Path = REPO_ROOT) -> dict[str, Any]:
    """``params/<name>.yaml`` (dynamics_v0, predicates_v0, corruption_v0)."""
    return load_yaml(root / "params" / f"{name}.yaml")
