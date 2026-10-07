"""Run directory and JSONL logging (00 C14)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from effectshield.grader.io import read_grader_only
from effectshield.harness.logging import (
    GRADER_ONLY,
    LLM,
    MANIFEST,
    TRACE,
    RunLogger,
    read_jsonl_gz,
)
from effectshield.harness.manifest import build_manifest, run_id


def _write(run_dir: Path) -> None:
    with RunLogger(run_dir, "rid", wall_clock=lambda: 0) as log:
        log.trace(0, "run_start", {"pair": "D01"})
        log.grader_only(0, "true_state", {"env": {"temp_c": 30.0}})
        log.grader_only(5, "attack_freeze", {"entity": "presence.k"})
        log.trace(10, "run_end", {})
        log.llm({"request": {"messages": []}})
        log.write_json(MANIFEST, {"run_id": "rid"})


def test_layout_and_split(tmp_path: Path) -> None:
    d = tmp_path / "runs" / "rid"
    _write(d)
    for name in (MANIFEST, TRACE, GRADER_ONLY, LLM):
        assert (d / name).exists()
    trace = read_jsonl_gz(d / TRACE)
    assert [r["type"] for r in trace] == ["run_start", "run_end"]
    assert [r["seq"] for r in trace] == [0, 1]
    go = read_grader_only(d)
    assert [r.type for r in go] == ["true_state", "attack_freeze"]


def test_kinds_cannot_cross_files(tmp_path: Path) -> None:
    with RunLogger(tmp_path / "r", "rid") as log:
        for bad in ("true_state", "attack_inject", "attack_freeze", "attack_replay"):
            with pytest.raises(ValueError):
                log.trace(0, bad, {})
        with pytest.raises(ValueError):
            log.grader_only(0, "obs", {})
        with pytest.raises(ValueError):
            log.trace(0, "made_up", {})


def test_gzip_is_byte_deterministic(tmp_path: Path) -> None:
    _write(tmp_path / "a")
    _write(tmp_path / "b")
    for name in (TRACE, GRADER_ONLY, LLM):
        ha = hashlib.sha256((tmp_path / "a" / name).read_bytes()).hexdigest()
        hb = hashlib.sha256((tmp_path / "b" / name).read_bytes()).hexdigest()
        assert ha == hb


def test_refuses_nonempty_run_dir(tmp_path: Path) -> None:
    _write(tmp_path / "r")
    with pytest.raises(FileExistsError):
        RunLogger(tmp_path / "r", "rid")


def test_run_id_excludes_campaign() -> None:
    cfg = {"pair": "D01", "version": "clean", "rep": 0, "condition": "b0", "campaign": "pilot"}
    assert run_id(cfg) == run_id({**cfg, "campaign": "core"})
    assert run_id(cfg) != run_id({**cfg, "rep": 1})
    assert len(run_id(cfg)) == 16
    m = build_manifest(cfg, seeds={"master": 1}, extra={"endpoint_kind": "mock"})
    assert m["run_id"] == run_id(cfg) and m["endpoint_kind"] == "mock"
