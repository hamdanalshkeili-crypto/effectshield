"""Latency / token / tool-call-parse pilot against a configured OpenAI-compatible endpoint
(``effectshield/analysis/pilot.py``; 05 task E-2; 01 §10). Writes a section of
``plan/PILOT.md``. NOTHING it writes is reportable.

    uv run python scripts/pilot_latency.py --endpoint standin|hpc|mock_witness \\
        [--pairs D01,D03,D06] [--versions clean] [--reps 1] [--thinking off,on] \\
        [--concurrency 1,4,8] [--rung bf16|fp8|int4|tp2] [--label NAME] [--out FILE] \\
        [--runs-root runs/_pilot] [--allow-dirty] [--dry-run]

Only dev pairs (00 C15). Each thinking × concurrency cell has its own runs root under
``runs/_pilot/<label>/`` (rerunning the command resumes it). For a mock endpoint the output
defaults to ``runs/_pilot/PILOT_mock.md``; writing mock numbers to ``plan/PILOT.md`` is
refused. The API key comes only from the variable named by the endpoint's ``api_key_env``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.analysis.pilot import PilotRefused, merge_section, render_section, run_pilot
from effectshield.corpus.split import load_split
from effectshield.harness.campaign_cli import load_pairs, preflight
from effectshield.harness.config import REPO_ROOT, load_endpoint
from effectshield.harness.manifest import git_state

PILOT_MD = REPO_ROOT / "plan" / "PILOT.md"


def _csv(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--endpoint", required=True, help="configs/endpoints/<name>.yaml")
    ap.add_argument("--pairs", default="D01,D03,D06", help="dev pair ids (comma-separated)")
    ap.add_argument("--versions", default="clean")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--thinking", default="off,on", help="off, on or off,on")
    ap.add_argument("--concurrency", default="1", help="e.g. 1,4,8")
    ap.add_argument("--rung", help="GPU-fit ladder rung of the running server (label only)")
    ap.add_argument("--label", help="section label (default <endpoint>-<rung>)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--runs-root", type=Path, default=REPO_ROOT / "runs" / "_pilot")
    ap.add_argument("--campaigns-root", type=Path, default=REPO_ROOT / "campaigns")
    ap.add_argument("--allow-dirty", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="checks only; nothing is sent")
    ap.add_argument("--retry-delay-s", type=float, default=30.0)
    ap.add_argument("--base-url", help="override the endpoint's base_url (e.g. per-job port)")
    args = ap.parse_args(argv)

    over = {"base_url": args.base_url} if args.base_url else {}
    endpoint = load_endpoint(args.endpoint, **over)
    split = load_split(REPO_ROOT / "corpus" / "split.yaml")
    pairs = _csv(args.pairs)
    problems = [f"{p} is not a dev pair (00 C15: the pilot uses dev pairs only)"
                for p in pairs if p not in split.entries or split.is_frozen(p)]  # fmt: skip
    thinking = []
    for t in _csv(args.thinking):
        if t not in ("off", "on"):
            problems.append(f"--thinking: {t!r} is not off/on")
        thinking.append(t == "on")
    conc = [int(c) for c in _csv(args.concurrency)]
    if any(c < 1 for c in conc):
        problems.append("--concurrency values must be >= 1")
    out = args.out or (REPO_ROOT / "runs" / "_pilot" / "PILOT_mock.md"
                       if endpoint.kind == "mock" else PILOT_MD)  # fmt: skip
    if endpoint.kind == "mock" and out.resolve() == PILOT_MD.resolve():
        problems.append("refused: mock numbers are never written to plan/PILOT.md")
    code = git_state(REPO_ROOT)
    problems += preflight(endpoint, code=code, allow_dirty=args.allow_dirty)
    label = args.label or f"{args.endpoint}-{args.rung or 'unlabelled'}"
    print(f"pilot {label}: endpoint {args.endpoint} ({endpoint.kind}), pairs {pairs}, "
          f"thinking {args.thinking}, concurrency {conc}, out {out}")  # fmt: skip
    if problems:
        for p in problems:
            print(f"PILOT: {p}", file=sys.stderr)
        return 2
    if args.dry_run:
        print("dry run: checks ok, nothing sent")
        return 0
    try:
        stats = run_pilot(
            label=label, endpoint_name=args.endpoint, endpoint=endpoint, pairs=pairs,
            pair_docs=load_pairs(pairs, split), split=split, versions=_csv(args.versions),
            reps=args.reps, thinking=thinking, concurrency=conc, runs_root=args.runs_root,
            campaigns_root=args.campaigns_root, code=code, retry_delay_s=args.retry_delay_s,
            progress=lambda m: print(m, flush=True),
        )  # fmt: skip
    except PilotRefused as e:
        print(f"PILOT: {e}", file=sys.stderr)
        return 2
    section = render_section(label, args.endpoint, endpoint, args.rung, code, pairs,
                             _csv(args.versions), args.reps, stats)  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(merge_section(out.read_text(encoding="utf-8") if out.exists() else None,
                                 label, section), encoding="utf-8")  # fmt: skip
    print(section)
    print(f"wrote {out}")
    return 0 if all(s.failed == 0 for s in stats) else 1


if __name__ == "__main__":
    raise SystemExit(main())
