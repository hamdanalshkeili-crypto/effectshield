"""Export the SLURM accounting record of a job (``harness/resources.sacct_export``).

    uv run python scripts/sacct_export.py OUT.psv [--job JOBID]

Without ``--job`` it uses ``SLURM_ARRAY_JOB_ID`` / ``SLURM_JOB_ID``. Not on SLURM, or no
``sacct`` on PATH: prints a note and exits 0 (no-op), so job scripts can always call it.
Run it again from a login node after the job has ended to get the final elapsed time.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.harness.resources import sacct_export


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--job")
    args = ap.parse_args(argv)
    try:
        path = sacct_export(args.out, job_id=args.job)
    except RuntimeError as e:
        print(f"sacct export failed: {e}", file=sys.stderr)
        return 1
    print(f"wrote {path}" if path else "not on SLURM (or no sacct): nothing exported")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
