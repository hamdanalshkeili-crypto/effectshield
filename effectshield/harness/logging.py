"""Run directory and JSONL logging (plan/sections/00_interfaces.md C14; 01 §9).

Layout::

    runs/<run_id>/manifest.json
                  trace.jsonl.gz         # schema-v1 records; NO true state, NO attack labels
                  grader_only.jsonl.gz   # true_state + attack_{inject,freeze,replay}; grader only
                  llm.jsonl.gz           # full request/response bodies
                  summary.json           # written by the grader
                  resources.json

Gzip output is deterministic (``mtime=0``, no file name in the header), so identical record
streams give byte-identical files. ``wall_ns`` comes from an injectable clock; tests and audit
replays pass a fixed clock.

This module is the only writer of ``grader_only.jsonl.gz``; only ``grader/`` reads it.
"""

from __future__ import annotations

import gzip
import io
import json
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from types import TracebackType
from typing import IO, Any

from effectshield.core.types import (
    GRADER_ONLY_KINDS,
    TRACE_KINDS,
    TRACE_SCHEMA_VERSION,
    SimMs,
    TraceRecord,
    to_jsonable,
)

MANIFEST = "manifest.json"
TRACE = "trace.jsonl.gz"
GRADER_ONLY = "grader_only.jsonl.gz"
LLM = "llm.jsonl.gz"
SUMMARY = "summary.json"
RESOURCES = "resources.json"
RUN_FILES: tuple[str, ...] = (MANIFEST, TRACE, GRADER_ONLY, LLM, SUMMARY, RESOURCES)

WallClock = Callable[[], int]


def canonical_json(obj: Any) -> str:
    """Canonical JSON: sorted keys, no whitespace, UTF-8 preserved."""
    return json.dumps(to_jsonable(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class _GzJsonl:
    """Append-only, deterministic gzip JSONL writer."""

    def __init__(self, path: Path) -> None:
        self._raw: IO[bytes] = open(path, "wb")  # noqa: SIM115 - closed in close()
        self._gz = gzip.GzipFile(filename="", mode="wb", fileobj=self._raw, mtime=0)
        self._text = io.TextIOWrapper(self._gz, encoding="utf-8", newline="\n")

    def write(self, obj: Any) -> None:
        self._text.write(canonical_json(obj))
        self._text.write("\n")

    def close(self) -> None:
        self._text.close()  # closes gz
        self._raw.close()


def read_jsonl_gz(path: Path) -> list[dict[str, Any]]:
    """Read a gzip JSONL file (used for trace.jsonl.gz and llm.jsonl.gz)."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class RunLogger:
    """Writes one run directory. Use as a context manager.

    ``trace(...)`` accepts only trace schema-v1 kinds; ``grader_only(...)`` accepts only
    ``true_state`` and ``attack_*`` kinds. Mixing them raises ``ValueError``.
    """

    def __init__(
        self,
        run_dir: Path,
        run_id: str,
        *,
        wall_clock: WallClock = time.monotonic_ns,
        overwrite: bool = False,
    ) -> None:
        self.run_dir = Path(run_dir)
        self.run_id = run_id
        self._wall = wall_clock
        if self.run_dir.exists() and any(self.run_dir.iterdir()) and not overwrite:
            raise FileExistsError(f"run directory {self.run_dir} exists and is not empty")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._trace = _GzJsonl(self.run_dir / TRACE)
        self._grader = _GzJsonl(self.run_dir / GRADER_ONLY)
        self._llm = _GzJsonl(self.run_dir / LLM)
        self._seq = {"trace": 0, "grader": 0, "llm": 0}
        self._closed = False

    def __enter__(self) -> RunLogger:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def _record(self, stream: str, t: SimMs, kind: str, data: Mapping[str, Any]) -> TraceRecord:
        rec = TraceRecord(
            v=TRACE_SCHEMA_VERSION,
            run_id=self.run_id,
            seq=self._seq[stream],
            t=t,
            wall_ns=self._wall(),
            type=kind,
            data=data,
        )
        self._seq[stream] += 1
        return rec

    def trace(self, t: SimMs, kind: str, data: Mapping[str, Any] | None = None) -> TraceRecord:
        if kind not in TRACE_KINDS:
            raise ValueError(f"{kind!r} is not a trace record kind (grader-only or unknown)")
        rec = self._record("trace", t, kind, data or {})
        self._trace.write(rec)
        return rec

    def grader_only(
        self, t: SimMs, kind: str, data: Mapping[str, Any] | None = None
    ) -> TraceRecord:
        if kind not in GRADER_ONLY_KINDS:
            raise ValueError(f"{kind!r} is not a grader-only record kind")
        rec = self._record("grader", t, kind, data or {})
        self._grader.write(rec)
        return rec

    def llm(self, record: Mapping[str, Any]) -> None:
        """Full LLM request/response body (free-form, one JSON object per line)."""
        self._llm.write({"seq": self._seq["llm"], **record})
        self._seq["llm"] += 1

    def write_json(self, name: str, obj: Any) -> None:
        if name not in (MANIFEST, SUMMARY, RESOURCES):
            raise ValueError(f"{name!r} is not a JSON run file")
        (self.run_dir / name).write_text(
            json.dumps(to_jsonable(obj), sort_keys=True, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if not self._closed:
            self._trace.close()
            self._grader.close()
            self._llm.close()
            self._closed = True
