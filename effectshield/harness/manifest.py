"""Run identity and manifest (00 C14; 01 §8-9).

``run_id`` is a hash of the effective run config (pair, version, rep, condition, timing,
authority, endpoint pin, code SHA, ...) EXCLUDING the campaign label, so identical runs are
reused across campaigns.
"""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from effectshield.harness.logging import canonical_json

EXCLUDED_FROM_RUN_ID: frozenset[str] = frozenset({"campaign"})


def run_id(effective_config: Mapping[str, Any]) -> str:
    """16-hex-char id: sha256 of the canonical JSON config without the campaign label."""
    cfg = {k: v for k, v in effective_config.items() if k not in EXCLUDED_FROM_RUN_ID}
    return hashlib.sha256(canonical_json(cfg).encode("utf-8")).hexdigest()[:16]


FREEZE_TAGS: tuple[str, ...] = ("corpus-v1.0", "prereg-v1")


def frozen_runs_allowed(repo: Path | None = None, tags: tuple[str, ...] = FREEZE_TAGS) -> bool:
    """00 C15 / 05 §7: frozen pairs may run with an LLM or B2E-FBS only from a commit that
    contains every freeze tag (the corpus release and the pre-registration)."""
    cwd = str(repo) if repo else None
    for tag in tags:
        r = subprocess.run(
            ["git", "merge-base", "--is-ancestor", tag, "HEAD"], cwd=cwd, capture_output=True
        )
        if r.returncode != 0:
            return False
    return True


def git_state(repo: Path | None = None) -> dict[str, Any]:
    """Code git SHA and dirty flag (``{"sha": None}`` outside a git checkout)."""
    cwd = str(repo) if repo else None
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        )
    except (OSError, subprocess.CalledProcessError):
        return {"sha": None, "dirty": None}
    return {"sha": sha, "dirty": dirty}


def build_manifest(
    effective_config: Mapping[str, Any], *, seeds: Mapping[str, Any], extra: Mapping[str, Any]
) -> dict[str, Any]:
    """Minimal manifest; model pin, SPLIT.lock hash, host etc. are added via ``extra``."""
    return {
        "run_id": run_id(effective_config),
        "config": dict(effective_config),
        "seeds": dict(seeds),
        "code": git_state(),
        **dict(extra),
    }
