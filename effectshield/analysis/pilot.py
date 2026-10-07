"""Latency pilot (05 task E-2, 01 §10; ``scripts/pilot_latency.py``; writes ``plan/PILOT.md``).

Runs a few **dev** pairs closed-loop under B0 (``fresh``, ``agent_plus_cancel``) against a
configured OpenAI-compatible endpoint, in cells ``thinking ∈ {off, on} × concurrency ∈ {...}``
(each cell its own runs root, so the same spec is really rerun per cell), then reads the run
dirs and tabulates per cell:

- per-step ``L_llm`` (mean, p50/p95/p99), tokens per step in (cached) / out, decode rate
  (completion tokens / ``L_llm``), truncations (``finish_reason: length``), reasoning seen;
- the tool-call parse rate: response level = steps whose response has at least one valid
  tool call (the agent loop's non-malformed responses), call level = valid calls / calls,
  and the share of calls that came as structured ``tool_calls`` (not the text fallback
  parser);
- runs, failures, completion (graded on the true state), steps per run and the cell's wall
  time / throughput (runs per hour) to inform ``C_final`` (05 §4.3).

**Never reportable.** Every table says ``NOT REPORTABLE`` and the endpoint kind (mock runs:
``MOCK, NOT RESULTS``; stand-in: latency not usable for any claim, 01 §11). The pilot has no
option to mark anything reportable; it refuses to tabulate a run whose manifest says
``reportable: true`` and refuses to write mock numbers into ``plan/PILOT.md``. Frozen pairs
are refused (00 C15). The GPU-fit ladder rung (``bf16|fp8|int4|tp2``) is a label passed by
the HPC job that started the server; the script does not start servers.

``plan/PILOT.md`` keeps one section per pilot label (``<!-- pilot:LABEL -->`` markers);
rerunning a label replaces only its section.
"""

from __future__ import annotations

import dataclasses
import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from effectshield.agent.client import EndpointConfig
from effectshield.corpus.split import Split
from effectshield.harness.campaign import Campaign, check_frozen_guard, expand
from effectshield.harness.logging import LLM, MANIFEST, SUMMARY, read_jsonl_gz
from effectshield.harness.resources import latency_stats, percentile
from effectshield.harness.runner import ClientFactory, RunOutcome
from effectshield.harness.scheduler import run_campaign


class PilotRefused(RuntimeError):
    """The pilot would label or write something it must not (reportable, mock in PILOT.md)."""


@dataclass(frozen=True, slots=True)
class Cell:
    thinking: bool
    concurrency: int

    @property
    def name(self) -> str:
        return f"think-{'on' if self.thinking else 'off'}-c{self.concurrency}"


@dataclass(slots=True)
class CellStats:
    cell: Cell
    runs: int = 0
    failed: int = 0
    resumed: int = 0  # runs skipped because they already existed (wall time not comparable)
    completed: int = 0
    steps: list[int] = field(default_factory=list)
    latency_ms: list[float] = field(default_factory=list)
    prompt_tokens: list[int] = field(default_factory=list)
    cached_tokens: list[int] = field(default_factory=list)
    completion_tokens: list[int] = field(default_factory=list)
    decode_tok_s: list[float] = field(default_factory=list)
    truncations: int = 0
    with_reasoning: int = 0
    responses: int = 0
    valid_responses: int = 0
    calls: int = 0
    malformed_calls: int = 0
    fallback_calls: int = 0
    wall_s: float = 0.0
    served_models: set[str] = field(default_factory=set)
    per_pair: dict[str, list[bool]] = field(default_factory=dict)
    skipped_reason: str | None = None


def pilot_campaign(
    label: str, cell: Cell, pairs: Sequence[str], versions: Sequence[str], reps: int,
    endpoint_name: str, split: Split,
) -> Campaign:  # fmt: skip
    return expand(
        {
            "campaign": f"pilot-{label}-{cell.name}",
            "pairs": list(pairs),
            "versions": list(versions),
            "conditions": ["b0"],
            "timing": ["fresh"],
            "authority": ["agent_plus_cancel"],
            "reps": reps,
            "endpoint": endpoint_name,
            "block_seed": 20261013,
        },
        split,
    )


def collect_cell(cell: Cell, outcomes: Sequence[RunOutcome], wall_s: float) -> CellStats:
    st = CellStats(cell, wall_s=wall_s)
    for out in outcomes:
        st.runs += 1
        st.resumed += out.status == "skipped"
        if out.status not in ("done", "skipped"):
            st.failed += 1
            continue
        d = Path(out.run_dir)
        man = json.loads((d / MANIFEST).read_text(encoding="utf-8"))
        if man.get("reportable") is not False:
            raise PilotRefused(f"{d}: manifest is not reportable: false; the pilot refuses it")
        served = (man.get("endpoint") or {}).get("server_model") or {}
        if isinstance(served, dict) and served.get("id"):
            st.served_models.add(f"{served.get('id')} ({served.get('root', '?')})")
        summ = json.loads((d / SUMMARY).read_text(encoding="utf-8"))
        agent = summ.get("agent") or {}
        pid = str(man["config"]["pair_id"])
        st.per_pair.setdefault(pid, []).append(bool(summ.get("completed")))
        st.completed += bool(summ.get("completed"))
        st.steps.append(int(agent.get("steps", 0)))
        st.responses += int(agent.get("steps", 0))
        st.valid_responses += int(agent.get("steps", 0)) - int(agent.get("malformed_responses", 0))
        st.calls += sum(int(x) for x in agent.get("calls_per_step", []))
        st.malformed_calls += int(agent.get("malformed_calls", 0))
        for rec in read_jsonl_gz(d / LLM):
            lat = float(rec.get("latency_ms") or 0.0)
            usage = rec.get("usage") or {}
            pt = int(usage.get("prompt_tokens", 0) or 0)
            ct = int(usage.get("completion_tokens", 0) or 0)
            det = usage.get("prompt_tokens_details") or {}
            st.latency_ms.append(lat)
            st.prompt_tokens.append(pt)
            st.completion_tokens.append(ct)
            st.cached_tokens.append(int(det.get("cached_tokens", 0) or 0) if det else 0)
            if lat > 0 and ct:
                st.decode_tok_s.append(ct / (lat / 1000.0))
            st.truncations += rec.get("finish_reason") == "length"
            resp = rec.get("response") or {}
            st.with_reasoning += bool(resp.get("reasoning"))
            if rec.get("parsed_by_fallback"):
                st.fallback_calls += len(resp.get("tool_calls") or [])
    return st


def _mean(xs: Sequence[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _f(x: float | None, nd: int = 0) -> str:
    return "-" if x is None else f"{x:,.{nd}f}"


def _pct(num: int, den: int) -> str:
    return "-" if den == 0 else f"{100.0 * num / den:.1f} % ({num}/{den})"


def label_line(kind: str) -> str:
    if kind == "mock":
        return ("**NOT REPORTABLE. MOCK, NOT RESULTS**: scripted mock endpoint, no LLM; the "
                "numbers only check the pilot's plumbing.")  # fmt: skip
    if kind == "standin":
        return (
            "**NOT REPORTABLE**: stand-in endpoint (01 §11); its latency is not used for "
            "any claim and its parse rate is only indicative for the pinned model."
        )
    return ("**NOT REPORTABLE**: pilot measurements before `prereg-v1`; they choose the "
            "GPU-fit rung, thinking mode and `C_final`, they are not findings.")  # fmt: skip


def render_section(
    label: str, endpoint_name: str, endpoint: EndpointConfig, rung: str | None,
    code: Mapping[str, Any], pairs: Sequence[str], versions: Sequence[str], reps: int,
    stats: Sequence[CellStats],
) -> str:  # fmt: skip
    served = sorted({m for s in stats for m in s.served_models})
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"<!-- pilot:{label} -->",
        f"## Pilot `{label}`",
        "",
        label_line(endpoint.kind),
        "",
        f"- Endpoint `{endpoint_name}`: kind {endpoint.kind}, model `{endpoint.model}`, "
        f"revision {endpoint.revision}, served as {', '.join(served) or 'n/a'}; GPU-fit rung "
        f"{rung or 'not given'}; sampling temperature {endpoint.temperature}, top_p "
        f"{endpoint.top_p}, max_tokens {endpoint.max_tokens}.",
        f"- Runs: dev pairs {', '.join(pairs)} × {', '.join(versions)} × reps {reps}, B0, "
        "`fresh`, `agent_plus_cancel`; code "
        f"{code.get('sha')} (dirty: {code.get('dirty')}); {now}. Written by the AI agent's "
        "`scripts/pilot_latency.py`.",
        "",
        "| Thinking | Conc. | Runs (failed) | Completed | Steps/run | L_llm/step mean · p50 · "
        "p95 · p99 ms | Tokens/step in (cached) | Tokens/step out mean · p95 | Decode tok/s | "
        "Parse rate (responses) | Parse rate (calls) | Structured calls | Truncated | "
        "Reasoning seen | Cell wall s | Runs/h |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in stats:
        think = "on" if s.cell.thinking else "off"
        if s.skipped_reason:
            lines.append(f"| {think} | {s.cell.concurrency} | skipped: {s.skipped_reason} |"
                         + " |" * 13)  # fmt: skip
            continue
        lat = latency_stats(s.latency_ms)
        ok_runs = s.runs - s.failed
        out_p95 = percentile([float(x) for x in s.completion_tokens], 95) if s.completion_tokens \
            else None  # fmt: skip
        lines.append(
            f"| {think} | {s.cell.concurrency} | {s.runs} ({s.failed}) | "
            f"{_pct(s.completed, ok_runs)} | {_f(_mean([float(x) for x in s.steps]), 1)} | "
            f"{_f(lat['mean'])} · {_f(lat['p50'])} · {_f(lat['p95'])} · {_f(lat['p99'])} | "
            f"{_f(_mean([float(x) for x in s.prompt_tokens]))} "
            f"({_f(_mean([float(x) for x in s.cached_tokens]))}) | "
            f"{_f(_mean([float(x) for x in s.completion_tokens]))} · {_f(out_p95)} | "
            f"{_f(_mean(s.decode_tok_s), 1)} | {_pct(s.valid_responses, s.responses)} | "
            f"{_pct(s.calls - s.malformed_calls, s.calls)} | "
            f"{_pct(s.calls - s.fallback_calls, s.calls)} | {s.truncations} | "
            f"{s.with_reasoning} | {_f(s.wall_s, 1)} | "
            f"{_f(3600.0 * s.runs / s.wall_s if s.wall_s > 0 and not s.resumed else None, 0)}"
            + (f" (resumed {s.resumed})" if s.resumed else "")
            + " |"
        )
    lines += ["", "Completion per pair (completed / runs):", "",
              "| Thinking | Conc. | " + " | ".join(pairs) + " |",
              "|---|---|" + "---|" * len(pairs)]  # fmt: skip
    for s in stats:
        if s.skipped_reason:
            continue
        cells = [f"{sum(s.per_pair.get(p, []))}/{len(s.per_pair.get(p, []))}" for p in pairs]
        lines.append(f"| {'on' if s.cell.thinking else 'off'} | {s.cell.concurrency} | "
                     + " | ".join(cells) + " |")  # fmt: skip
    lines += ["", f"<!-- /pilot:{label} -->"]
    return "\n".join(lines)


PILOT_HEADER = """# Pilot measurements (P1, task E-2)

Written by the AI agent's `scripts/pilot_latency.py` (05 §4, 01 §10). **Nothing in this file
is reportable**: the pilot chooses the GPU-fit rung, thinking mode, `max_tokens` and
`C_final`, which are then frozen in `prereg-v1`. Each section is one pilot invocation; the
endpoint label is in every section.
"""


def merge_section(existing: str | None, label: str, section: str) -> str:
    """Insert or replace the section for ``label`` in a PILOT.md text."""
    text = existing if existing and existing.strip() else PILOT_HEADER
    pat = re.compile(rf"<!-- pilot:{re.escape(label)} -->.*?<!-- /pilot:{re.escape(label)} -->",
                     re.DOTALL)  # fmt: skip
    if pat.search(text):
        return pat.sub(lambda _m: section, text)
    return text.rstrip() + "\n\n" + section + "\n"


def run_pilot(
    *,
    label: str,
    endpoint_name: str,
    endpoint: EndpointConfig,
    pairs: Sequence[str],
    pair_docs: Mapping[str, Mapping[str, Any]],
    split: Split,
    versions: Sequence[str] = ("clean",),
    reps: int = 1,
    thinking: Sequence[bool] = (False, True),
    concurrency: Sequence[int] = (1,),
    runs_root: Path,
    campaigns_root: Path,
    code: Mapping[str, Any],
    client_factory: ClientFactory | None = None,
    progress: Any = None,
    **run_kw: Any,
) -> list[CellStats]:
    stats: list[CellStats] = []
    for th in thinking:
        for n in concurrency:
            cell = Cell(th, n)
            if th and endpoint.thinking_param == "none":
                st = CellStats(cell)
                st.skipped_reason = "endpoint has thinking_param: none"
                stats.append(st)
                continue
            ep = dataclasses.replace(endpoint, thinking=th)
            camp = pilot_campaign(label, cell, pairs, versions, reps, endpoint_name, split)
            check_frozen_guard(camp.specs, split, endpoint_kind=ep.kind)
            t0 = time.perf_counter()
            outs = run_campaign(
                camp, lambda pid: pair_docs[pid], ep,
                runs_root=runs_root / label / cell.name, campaigns_root=campaigns_root,
                split=split, concurrency=n, code=code, client_factory=client_factory,
                progress=progress, **run_kw,
            )  # fmt: skip
            stats.append(collect_cell(cell, outs, time.perf_counter() - t0))
    return stats
