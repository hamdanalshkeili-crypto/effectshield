"""Run a campaign file end to end (05 §2-3; plan/RUNBOOK_gate.md).

    uv run python scripts/run_campaign.py configs/campaigns/dev_b0_gate.yaml \\
        [--endpoint mock_witness|standin|hpc] [--runs-root runs] [--campaigns-root campaigns]
        [--table out.md] [--dry-run] [--allow-dirty]

- The endpoint is the campaign's ``endpoint:`` unless ``--endpoint`` names another
  ``configs/endpoints/<name>.yaml``; then the campaign label becomes ``<campaign>-<name>``
  so its index (``campaigns/<label>/index.jsonl``) never mixes endpoints.
- Preflight (before any run): the endpoint config parses; for a non-mock endpoint the API key
  variable named by ``api_key_env`` is set (its value is never printed or stored), and the
  git tree is clean unless ``--allow-dirty`` (the manifest records the code SHA). Nothing is
  sent to any endpoint by the preflight or by ``--dry-run``.
- Pairs are loaded from ``corpus/<split>/<id>.yaml`` through the schema validator; the
  frozen-pair guard (00 C15) applies.
- Resumable: a run dir with ``summary.json`` is skipped; failed runs are in
  ``runs/_failed`` (rerun the same command; retries are not automatic yet).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from effectshield.agent.client import EndpointConfig
from effectshield.corpus.schema import load_pair
from effectshield.corpus.split import Split, load_split
from effectshield.harness.campaign import Campaign, check_frozen_guard, expand
from effectshield.harness.config import REPO_ROOT, load_endpoint, load_yaml
from effectshield.harness.manifest import git_state
from effectshield.harness.runner import RunOutcome, run_campaign


class PreflightError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Prepared:
    campaign: Campaign
    endpoint: EndpointConfig
    endpoint_name: str
    pairs: Mapping[str, Mapping[str, Any]]
    split: Split


def load_pairs(ids: Sequence[str], split: Split, root: Path = REPO_ROOT) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pid in ids:
        out[pid] = load_pair(root / "corpus" / split.entries[pid].split / f"{pid}.yaml")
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
        if code is not None and code.get("dirty") and not allow_dirty:
            problems.append("git tree is dirty: commit first (or --allow-dirty for a dry try)")
        if code is not None and code.get("sha") is None:
            problems.append("not a git checkout: the code SHA cannot be recorded")
    return problems


def prepare(
    campaign_file: Path,
    *,
    endpoint_name: str | None = None,
    root: Path = REPO_ROOT,
    doc_overrides: Mapping[str, Any] | None = None,
) -> Prepared:
    doc = dict(load_yaml(campaign_file))
    doc.update(doc_overrides or {})
    if endpoint_name and endpoint_name != doc.get("endpoint"):
        doc["campaign"] = f"{doc['campaign']}-{endpoint_name}"
        doc["endpoint"] = endpoint_name
    split = load_split(root / "corpus" / "split.yaml")
    camp = expand(doc, split)
    endpoint = load_endpoint(camp.endpoint, root)
    check_frozen_guard(camp.specs, split, endpoint_kind=endpoint.kind)
    ids = sorted({s.pair_id for s in camp.specs})
    return Prepared(camp, endpoint, camp.endpoint, load_pairs(ids, split, root), split)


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
        root=root,
        **run_kw,
    )


def report(prep: Prepared, outcomes: Sequence[RunOutcome], *, title: str) -> str:
    from effectshield.analysis.outcomes import collect, gate_precheck, runs_table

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
    args = ap.parse_args(argv)

    prep = prepare(args.campaign, endpoint_name=args.endpoint)
    problems = preflight(prep.endpoint, code=git_state(REPO_ROOT), allow_dirty=args.allow_dirty)
    print(
        f"campaign {prep.campaign.name}: {len(prep.campaign)} runs, "
        f"{len(prep.pairs)} pairs, endpoint {prep.endpoint_name} ({prep.endpoint.kind})"
    )
    if problems:
        for p in problems:
            print(f"PREFLIGHT: {p}", file=sys.stderr)
        return 2
    if args.dry_run:
        print("dry run: preflight ok, nothing run")
        return 0
    outcomes = execute(prep, runs_root=args.runs_root, campaigns_root=args.campaigns_root)
    text = report(prep, outcomes, title=f"Campaign {prep.campaign.name}")
    print(text)
    if args.table:
        args.table.parent.mkdir(parents=True, exist_ok=True)
        args.table.write_text(text + "\n", encoding="utf-8")
    return 0 if all(o.status != "failed" for o in outcomes) else 1
