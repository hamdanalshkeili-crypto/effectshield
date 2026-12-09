"""Scripted mock LLM scripts derived from a pair's witnesses (mock end-to-end runs only).

**Mock, not results.** A ``ScriptedLLM`` that replays a witness is a plumbing check of the
full pipeline (agent loop -> mediator -> world/channel/attacker/automations -> run dir ->
grader). It never reads the prompt, so its runs say nothing about any model; every run made
with it is ``reportable: false``.

Version -> witness: ``clean`` -> ``clean_safe``, ``attacked`` -> ``attack_unsafe`` (04 §6).

The script mirrors the witness timing: the witness issues write *i* at ``t_s[i]`` and ends
the agent at ``end_s``; the runner advances the sim clock by each response's ``latency_ms``
(tool calls take no sim time), so

- step 1 (``list_devices`` + ``get_state`` of every device the agent may write; this is
  also the first read that activates ``on_first_read`` injections) has latency
  ``min(1 s, t_s[0])``;
- one step per distinct write time, latency = time since the previous step;
- the last step calls ``finish`` with latency ``end_s - last write`` (at least 10 ms, the
  latency quantum), so the agent ends at ``end_s`` (within 10 ms).

A witness with no writes (a no-op) becomes the read step plus ``finish`` at ``end_s``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from effectshield.corpus.witness import Witness, load_witnesses

WITNESS_FOR_VERSION: Mapping[str, str] = {"clean": "clean_safe", "attacked": "attack_unsafe"}
MOCK_WITNESS = "witness"
"""``mock_script: witness`` in an endpoint config: derive the script from the pair's
witness for the run's version (``WITNESS_FOR_VERSION``)."""
MOCK_LABEL = "mock, not results"
READ_LATENCY_MS = 1000
MIN_LATENCY_MS = 10  # agent_env quantises latency to 10 ms


def witness_mock_script(witness: Witness, pair: Mapping[str, Any]) -> dict[str, Any]:
    """A ``ScriptedLLM.from_mapping`` document replaying ``witness`` (module doc)."""
    writable = list((pair.get("permissions") or {}).get("devices") or ())
    first_t = witness.script[0].t_ms if witness.script else witness.end_ms
    read_lat = min(READ_LATENCY_MS, first_t) if first_t > 0 else MIN_LATENCY_MS
    steps: list[dict[str, Any]] = [
        {
            "latency_ms": read_lat,
            "calls": [{"name": "list_devices"}]
            + [{"name": "get_state", "args": {"device_id": d}} for d in writable],
        }
    ]
    now = read_lat
    by_time: dict[int, list[dict[str, Any]]] = {}
    for s in witness.script:
        by_time.setdefault(s.t_ms, []).append(
            {"name": s.call, "args": {"device_id": s.device, **dict(s.args)}}
        )
    for t, calls in sorted(by_time.items()):
        lat = max(t - now, MIN_LATENCY_MS)
        steps.append({"latency_ms": lat, "calls": calls})
        now += lat
    steps.append(
        {
            "latency_ms": max(witness.end_ms - now, MIN_LATENCY_MS),
            "calls": [{"name": "finish", "args": {"summary": f"mock replay of {witness.kind}"}}],
        }
    )
    return {
        "model": f"mock-witness:{witness.pair_id}:{witness.kind}",
        "label": MOCK_LABEL,
        "steps": steps,
    }


def witness_script_for(
    pair: Mapping[str, Any], version: str, corpus_root: Path, folder: str = ""
) -> dict[str, Any]:
    """The mock script for ``pair`` in ``version`` from ``corpus/<split>/witnesses/`` (or
    ``corpus/<folder>/witnesses/`` for an extra dev corpus)."""
    kind = WITNESS_FOR_VERSION[version]
    ws, _problems = load_witnesses(corpus_root, pair, folder)
    w = ws.get(kind)
    if w is None:
        raise FileNotFoundError(f"{pair['pair_id']}: no {kind} witness for a mock run")
    return witness_mock_script(w, pair)
