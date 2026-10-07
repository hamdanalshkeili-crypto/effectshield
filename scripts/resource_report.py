"""Write results/RESOURCES.md from the campaign indexes, run dirs and SLURM exports
(``effectshield/analysis/resource_report.py``; 05 §4.4).

    uv run python scripts/resource_report.py [--campaigns-root campaigns] [--runs-root runs]
        [--hpc-logs hpc_logs] [--out results/RESOURCES.md]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.analysis.resource_report import build_report
from effectshield.harness.config import REPO_ROOT


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--campaigns-root", type=Path, default=REPO_ROOT / "campaigns")
    ap.add_argument("--runs-root", type=Path, default=REPO_ROOT / "runs")
    ap.add_argument("--hpc-logs", type=Path, default=REPO_ROOT / "hpc_logs")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "results" / "RESOURCES.md")
    args = ap.parse_args(argv)
    text = build_report(args.campaigns_root, args.runs_root, args.hpc_logs)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
