"""EXT4: score an extraction against the reference rule set (plan/EXT4_RULES_FROM_DOCS.md §7).

    uv run python scripts/ext4_score.py results/ext4/<label>/extraction.jsonl [--out score.md]

Writes ``score.md`` (Markdown tables) and ``score.json`` next to the extraction unless
``--out`` is given. Source texts are re-checked against their SHA-256 and against the hash
recorded in each extraction record.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.ext4.extract import load_records
from effectshield.ext4.reference import load_reference
from effectshield.ext4.score import score, to_markdown
from effectshield.ext4.sources import load_sources


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("extraction", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="Markdown output path")
    ap.add_argument("--label", default="")
    args = ap.parse_args(argv)

    records = load_records(args.extraction)
    sources = {s.id: s for s in load_sources()}
    for rec in records:
        src = sources.get(rec["doc_id"])
        if src is None or src.excerpt_sha256 != rec["excerpt_sha256"]:
            print(
                f"refusing: record for {rec['doc_id']} was made from another source text",
                file=sys.stderr,
            )
            return 2
    manifest_path = args.extraction.parent / "manifest.json"
    label = args.label
    if not label and manifest_path.exists():
        m = json.loads(manifest_path.read_text())
        label = (
            "MOCK, NOT RESULTS"
            if m.get("mock")
            else ("" if m.get("reportable") else "NOT REPORTABLE (dirty tree)")
        )
    summary = score(records, {k: v.text for k, v in sources.items()}, load_reference())
    md = to_markdown(summary, label=label)
    out = args.out or args.extraction.parent / "score.md"
    out.write_text(md)
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
