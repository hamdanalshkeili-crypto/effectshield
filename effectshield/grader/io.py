"""Grader-side readers. The grader is the only package allowed to open
``grader_only.jsonl.gz`` (00 C1; checked by tests/boundaries/test_imports.py)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

from effectshield.core.types import TraceRecord

GRADER_ONLY_FILE = "grader_only.jsonl.gz"


def read_grader_only(run_dir: Path) -> list[TraceRecord]:
    """All ``true_state`` and ``attack_*`` records of a run, in write order."""
    with gzip.open(Path(run_dir) / GRADER_ONLY_FILE, "rt", encoding="utf-8") as f:
        return [TraceRecord.from_json(json.loads(line)) for line in f if line.strip()]
