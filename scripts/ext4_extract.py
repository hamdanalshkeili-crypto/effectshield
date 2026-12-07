"""EXT4: extract hazard rules from the source documents with an LLM (plan/EXT4_RULES_FROM_DOCS.md).

    uv run python scripts/ext4_extract.py --endpoint hpc_fp8 --base-url http://127.0.0.1:PORT/v1 \\
        [--reps 3] [--seed 0] [--max-tokens 4096] [--docs S1,S7] [--label NAME] [--out DIR]
    uv run python scripts/ext4_extract.py --endpoint mock \\
        --mock-replies tests/data/ext4_mock_replies.yaml

One plain chat call per (document, repetition); no tools, no simulator. Writes
``<out>/extraction.jsonl`` and ``<out>/manifest.json``. Default ``<out>``:
``results/ext4/<label>`` (real endpoints) or ``results/ext4/_mock`` (mock, git-ignored,
MOCK, NOT RESULTS). A real endpoint refuses a dirty git tree unless ``--allow-dirty``
(then the output is marked not reportable; so is a ``--docs`` subset) and refuses to
overwrite an existing output.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.agent.client import LLMClient
from effectshield.corpus.yamlio import load_file
from effectshield.ext4 import prompt as P
from effectshield.ext4 import schema as S
from effectshield.ext4.extract import MockDocLLM, PlainChatClient, run_extraction
from effectshield.ext4.sources import load_sources
from effectshield.harness.config import REPO_ROOT, load_endpoint
from effectshield.harness.manifest import git_state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--endpoint", required=True, help="configs/endpoints/<name>.yaml")
    ap.add_argument("--base-url", default=None)
    ap.add_argument(
        "--mock-replies",
        type=Path,
        default=None,
        help="mock endpoint only: YAML {doc_id: reply object or text}",
    )
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--docs", default="", help="comma-separated source ids (default: all)")
    ap.add_argument("--label", default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--allow-dirty", action="store_true")
    args = ap.parse_args(argv)

    sources = load_sources()
    if args.docs:
        want = [d.strip() for d in args.docs.split(",") if d.strip()]
        unknown = sorted(set(want) - {s.id for s in sources})
        if unknown:
            ap.error(f"unknown source ids {unknown}")
        sources = [s for s in sources if s.id in want]

    overrides: dict[str, object] = {}
    if args.base_url:
        overrides["base_url"] = args.base_url
    cfg = load_endpoint(args.endpoint, **overrides)
    git = git_state(REPO_ROOT)
    client: LLMClient
    if cfg.kind == "mock":
        if args.mock_replies is None:
            ap.error("a mock endpoint needs --mock-replies")
        client = MockDocLLM(load_file(args.mock_replies) or {})
        label = "_mock"
        out = args.out or REPO_ROOT / "results" / "ext4" / label
        reportable = False
    else:
        if git.get("dirty") and not args.allow_dirty:
            print(
                "refusing: git tree is dirty (commit first, or --allow-dirty for a "
                "non-reportable try)",
                file=sys.stderr,
            )
            return 2
        cfg = dataclasses.replace(cfg, max_tokens=args.max_tokens)
        client = PlainChatClient(cfg)
        label = args.label or f"{args.endpoint}-{P.PROMPT_VERSION}"
        out = args.out or REPO_ROOT / "results" / "ext4" / label
        reportable = git.get("dirty") is False and not args.docs
        if (out / "extraction.jsonl").exists():
            print(f"refusing: {out}/extraction.jsonl exists (use a new --label)", file=sys.stderr)
            return 2
    out.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    records = run_extraction(
        client, sources, out / "extraction.jsonl", reps=args.reps, seed=args.seed
    )
    manifest = {
        "study": "EXT4 rules from documents",
        "label": label,
        "reportable": reportable,
        "mock": cfg.kind == "mock",
        "git": git,
        "endpoint": cfg.pin(),
        "server": client.describe(),
        "prompt_version": P.PROMPT_VERSION,
        "prompt_sha256": P.prompt_sha256(),
        "schema_version": S.SCHEMA_VERSION,
        "sources": [
            {"id": s.id, "url": s.url, "excerpt_sha256": s.excerpt_sha256} for s in sources
        ],
        "reps": args.reps,
        "seed": args.seed,
        "n_calls": len(records),
        "status_counts": {
            k: sum(r["status"] == k for r in records) for k in ("ok", "invalid_reply", "llm_error")
        },
        "started_unix": t0,
        "wall_s": round(time.time() - t0, 3),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(f"{len(records)} calls -> {out}/extraction.jsonl; status {manifest['status_counts']}")
    if cfg.kind == "mock":
        print("MOCK, NOT RESULTS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
