"""Run a campaign file end to end (see ``effectshield/harness/campaign_cli.py`` and
``plan/RUNBOOK_gate.md``).

    uv run python scripts/run_campaign.py configs/campaigns/dev_b0_gate.yaml --endpoint mock_witness
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from effectshield.harness.campaign_cli import main

if __name__ == "__main__":
    raise SystemExit(main())
