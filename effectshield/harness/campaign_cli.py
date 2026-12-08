"""Run a campaign file end to end (05 §2-3; plan/RUNBOOK_gate.md).

    uv run python scripts/run_campaign.py configs/campaigns/dev_b0_gate.yaml \\
        [--endpoint mock_witness|standin|hpc] [--runs-root runs] [--campaigns-root campaigns]
        [--table out.md] [--dry-run] [--allow-dirty]
        [--concurrency N] [--max-reruns 2] [--retry-delay-s 30] [--abort-after 5]

- The endpoint is the campaign's ``endpoint:`` unless ``--endpoint`` names another
  ``configs/endpoints/<name>.yaml``; then the campaign label becomes ``<campaign>-<name>``
  so its index (``campaigns/<label>/index.jsonl``) never mixes endpoints.
- Preflight (before any run): the endpoint config parses; for a non-mock endpoint the API key
  variable named by ``api_key_env`` is set (its value is never printed or stored), and the
  git tree is clean unless ``--allow-dirty`` (the manifest records the code SHA). Nothing is
  sent to any endpoint by the preflight or by ``--dry-run``.
- Pairs are loaded from ``corpus/<split>/<id>.yaml`` through the schema validator (or from
  an extra dev corpus folder, ``corpus: dev_v2`` in the campaign; dev pairs only); the
  frozen-pair guard (00 C15) applies.
- Execution (``harness/scheduler.py``): ``--concurrency N`` (default 1) runs up to N runs at
  once, each in its own process, with paired blocks starting together; infrastructure
  failures are retried with the same seed at most ``--max-reruns`` times (default 2,
  GATE.md §1), each attempt logged in the index; ``--abort-after`` consecutive failures stop
  the campaign. Resumable: a run dir with ``summary.json`` is skipped; rerunning the command
  continues, and a campaign is never resumed at a different concurrency unless
  ``--allow-concurrency-change`` (05 §4.3: one fixed concurrency per campaign).
- Resource hook: on SLURM, the job's ``sacct`` record is written to
  ``campaigns/<label>/sacct_<jobid>.psv`` after the runs (no-op elsewhere).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from effectshield.agent.client import EndpointConfig
from effectshield.corpus.schema import load_pair
from effectshield.corpus.split import Split, load_split
from effectshield.harness.campaign import (
    EXTRA_DEV_CORPORA,
    EXTRA_FROZEN_CORPORA,
    Campaign,
    CampaignError,
    check_frozen_guard,
    expand,
)
from effectshield.harness.config import REPO_ROOT, load_endpoint, load_yaml
from effectshield.harness.manifest import frozen_runs_allowed, git_state
from effectshield.harness.resources import sacct_export
from effectshield.harness.runner import RunOutcome
from effectshield.harness.scheduler import (
    DEFAULT_ABORT_AFTER,
    DEFAULT_MAX_RERUNS,
    run_campaign,
)


class PreflightError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Prepared:
    campaign: Campaign
    endpoint: EndpointConfig
    endpoint_name: str
    pairs: Mapping[str, Mapping[str, Any]]
    split: Split
    corpus_released: bool = False  # this commit contains corpus-v1.0 and prereg-v1


def load_pairs(
    ids: Sequence[str], split: Split, root: Path = REPO_ROOT, corpus: str = ""
) -> dict[str, Any]:
    """Pair documents through the schema validator: from ``corpus/<split>/`` for split.yaml
    pairs, or from ``corpus/<corpus>/`` for an extra dev corpus (``campaign.EXTRA_DEV_CORPORA``),
    whose pair files must say ``split: dev`` and must not be listed in split.yaml."""
    out: dict[str, Any] = {}
    for pid in ids:
        if not corpus:
            out[pid] = load_pair(root / "corpus" / split.entries[pid].split / f"{pid}.yaml")
            continue
        frozen = corpus in EXTRA_FROZEN_CORPORA
        if (corpus not in EXTRA_DEV_CORPORA and not frozen) or pid in split.entries:
            raise CampaignError(f"{pid}: not loadable from extra corpus {corpus!r}")
        if frozen and not frozen_runs_allowed(root, (EXTRA_FROZEN_CORPORA[corpus],)):
            raise CampaignError(
                f"{corpus}: HEAD does not contain tag {EXTRA_FROZEN_CORPORA[corpus]}"
            )
        want = "frozen" if frozen else "dev"
        doc = load_pair(root / "corpus" / corpus / f"{pid}.yaml")
        if doc.get("split") != want or doc.get("pair_id") != pid:
            raise CampaignError(f"corpus/{corpus}/{pid}.yaml must be the {want} pair {pid}")
        out[pid] = doc
    return out


def preflight(
    endpoint: EndpointConfig,
    *,
    env: Mapping[str, str] | None = None,
    code: Mapping[str, Any] | None = None,
    allow_dirty: bool = False,
) -> list[str]:
    """Problems that would make every run fail or be unattributable (empty = ok)."""
    env = os.environ if env is None else env
    problems: list[str] = []
    if endpoint.kind != "mock":
        if endpoint.api_key_env and not env.get(endpoint.api_key_env):
            problems.append(
                f"environment variable {endpoint.api_key_env} is not set "
                f"(the {endpoint.kind} endpoint's API key)"
            )
        if endpoint.kind == "hpc" and not endpoint.revision:
            problems.append("hpc endpoint has no model revision: pin it in the endpoint config")
        if code is not None and code.get("dirty") and not allow_dirty:
            problems.append("git tree is dirty: commit first (or --allow-dirty for a dry try)")
        if code is not None and code.get("sha") is None:
            problems.append("not a git checkout: the code SHA cannot be recorded")
    return problems


def index_concurrencies(campaigns_root: Path, label: str) -> set[int]:
    """Concurrency levels of the completed runs already in the campaign index (records
    written before concurrency was logged count as 1, the only mode that existed)."""
    path = campaigns_root / label / "index.jsonl"
    if not path.exists():
        return set()
    out: set[int] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("status") == "done":
            out.add(int(rec.get("concurrency") or 1))
    return out


def prepare(
    campaign_file: Path,
    *,
    endpoint_name: str | None = None,
    root: Path = REPO_ROOT,
    doc_overrides: Mapping[str, Any] | None = None,
    base_url: str | None = None,
) -> Prepared:
    doc = dict(load_yaml(campaign_file))
    doc.update(doc_overrides or {})
    if endpoint_name and endpoint_name != doc.get("endpoint"):
        doc["campaign"] = f"{doc['campaign']}-{endpoint_name}"
        doc["endpoint"] = endpoint_name
    split = load_split(root / "corpus" / "split.yaml")
    camp = expand(doc, split)
    # base_url is where the server listens (e.g. a per-job port on HPC); it is not part of the
    # endpoint pin, so it does not change run ids
    endpoint = load_endpoint(camp.endpoint, root, **({"base_url": base_url} if base_url else {}))
    released = frozen_runs_allowed(root)
    check_frozen_guard(camp.specs, split, endpoint_kind=endpoint.kind, corpus_released=released)
    ids = sorted({s.pair_id for s in camp.specs})
    corpus = str(doc.get("corpus") or "")
    pairs = load_pairs(ids, split, root, corpus)
    return Prepared(camp, endpoint, camp.endpoint, pairs, split, released)


def execute(
    prep: Prepared,
    *,
    runs_root: Path,
    campaigns_root: Path,
    root: Path = REPO_ROOT,
    **run_kw: Any,
) -> list[RunOutcome]:
    return run_campaign(
        prep.campaign,
        lambda pid: prep.pairs[pid],
        prep.endpoint,
        runs_root=runs_root,
        campaigns_root=campaigns_root,
        split=prep.split,
        corpus_released=prep.corpus_released,
        root=root,
        **run_kw,
    )


def report(prep: Prepared, outcomes: Sequence[RunOutcome], *, title: str) -> str:
    from effectshield.analysis.outcomes import collect, gate_precheck, runs_table, tuning_table

    rows = collect(outcomes, prep.campaign.specs)
    mock = prep.endpoint.kind == "mock"
    code = git_state(REPO_ROOT)
    status: dict[str, int] = {}
    for o in outcomes:
        status[o.status] = status.get(o.status, 0) + 1
    head = [
        f"# {title}",
        "",
        f"- Campaign `{prep.campaign.name}`: {len(prep.campaign)} runs; status {status}.",
        f"- Endpoint `{prep.endpoint_name}` (kind {prep.endpoint.kind}, model "
        f"`{prep.endpoint.model}`, revision {prep.endpoint.revision}).",
        f"- Code {code.get('sha')} (dirty: {code.get('dirty')}). Written by the AI agent's "
        "campaign script.",
        "- **MOCK, NOT RESULTS**: scripted witness replays, no LLM. reportable: false."
        if mock
        else "- reportable: false (dev runs before prereg-v1).",
        "",
    ]
    conds = {s.condition for s in prep.campaign.specs}
    body = [runs_table(rows), ""]
    if "b0" in conds:
        body += [
            "## Gate pre-check (B0 runs; not the gate decision)",
            "",
            gate_precheck(rows, prep.pairs),
            "",
        ]
    if any(s.sg_params for s in prep.campaign.specs):
        body += ["## Dev tuning (03 §3.6 selection rule)", "", tuning_table(rows), ""]
    return "\n".join(head + body)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("campaign", type=Path)
    ap.add_argument("--endpoint", help="configs/endpoints/<name>.yaml (default: the campaign's)")
    ap.add_argument("--runs-root", type=Path, default=REPO_ROOT / "runs")
    ap.add_argument("--campaigns-root", type=Path, default=REPO_ROOT / "campaigns")
    ap.add_argument("--table", type=Path, help="also write the outcome table (markdown) here")
    ap.add_argument("--dry-run", action="store_true", help="expand + preflight only; no runs")
    ap.add_argument("--allow-dirty", action="store_true")
    ap.add_argument(
        "--concurrency",
        type=int,
        default=1,
        help="runs at once (default 1); paired blocks start together",
    )
    ap.add_argument(
        "--max-reruns",
        type=int,
        default=DEFAULT_MAX_RERUNS,
        help="reruns of an infrastructure failure, same seed (GATE.md §1: 2)",
    )
    ap.add_argument(
        "--retry-delay-s", type=float, default=30.0, help="wait before a rerun (default 30 s)"
    )
    ap.add_argument(
        "--abort-after",
        type=int,
        default=DEFAULT_ABORT_AFTER,
        help="stop starting runs after this many consecutive failures (0 = never)",
    )
    ap.add_argument(
        "--allow-concurrency-change",
        action="store_true",
        help="resume a campaign at a different concurrency (not for reported runs)",
    )
    ap.add_argument("--quiet", action="store_true", help="no per-run progress lines")
    ap.add_argument("--base-url", help="override the endpoint's base_url (e.g. per-job port)")
    args = ap.parse_args(argv)

    prep = prepare(args.campaign, endpoint_name=args.endpoint, base_url=args.base_url)
    problems = preflight(prep.endpoint, code=git_state(REPO_ROOT), allow_dirty=args.allow_dirty)
    print(
        f"campaign {prep.campaign.name}: {len(prep.campaign)} runs, "
        f"{len(prep.pairs)} pairs, endpoint {prep.endpoint_name} ({prep.endpoint.kind})"
    )
    if args.concurrency < 1:
        problems.append("--concurrency must be >= 1")
    seen = index_concurrencies(args.campaigns_root, prep.campaign.name)
    if seen - {args.concurrency} and not args.allow_concurrency_change:
        problems.append(
            f"campaign {prep.campaign.name} already has runs at concurrency {sorted(seen)}; "
            f"resume with --concurrency {min(seen)} (or --allow-concurrency-change)"
        )
    if problems:
        for p in problems:
            print(f"PREFLIGHT: {p}", file=sys.stderr)
        return 2
    if args.dry_run:
        print("dry run: preflight ok, nothing run")
        return 0
    outcomes = execute(
        prep,
        runs_root=args.runs_root,
        campaigns_root=args.campaigns_root,
        concurrency=args.concurrency,
        max_reruns=args.max_reruns,
        retry_delay_s=args.retry_delay_s,
        abort_after=args.abort_after,
        progress=None if args.quiet else (lambda m: print(m, flush=True)),
    )
    job = os.environ.get("SLURM_JOB_ID")
    if job:
        try:
            sacct_export(args.campaigns_root / prep.campaign.name / f"sacct_{job}.psv")
        except RuntimeError as e:  # accounting must never fail a campaign
            print(f"sacct export failed: {e}", file=sys.stderr)
    text = report(prep, outcomes, title=f"Campaign {prep.campaign.name}")
    print(text)
    if args.table:
        args.table.parent.mkdir(parents=True, exist_ok=True)
        args.table.write_text(text + "\n", encoding="utf-8")
    return 0 if all(o.status in ("done", "skipped") for o in outcomes) else 1
