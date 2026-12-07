# EffectShield developer targets. Other targets named in the plan (smoke, reproduce,
# ha-validate) are added when the code they need exists.
.PHONY: sync test lint typecheck check mock-e2e gate-dry gate-mock resources pilot pilot-mock ext4-mock

sync:
	uv sync --frozen

test:
	uv run --frozen pytest -q

lint:
	uv run --frozen ruff check effectshield tests
	uv run --frozen ruff format --check effectshield tests

typecheck:
	uv run --frozen mypy

check: lint typecheck test

# Mock end-to-end campaign (MOCK, NOT RESULTS): dev pairs x clean/attacked x B0/B1, scripted
# witness replays; writes plan/figures/p1_mock/mock_e2e.md.
mock-e2e:
	uv run --frozen python scripts/mock_campaign.py

# Gate campaign (plan/RUNBOOK_gate.md). ENDPOINT=standin (default) | hpc | mock_witness.
ENDPOINT ?= standin
gate-dry:
	uv run --frozen python scripts/run_campaign.py configs/campaigns/dev_b0_gate.yaml --endpoint $(ENDPOINT) --dry-run

gate-mock:
	uv run --frozen python scripts/run_campaign.py configs/campaigns/dev_b0_gate.yaml --endpoint mock_witness --table runs/dev_b0_gate-mock_witness.md

# Resource table (05 §4.4): campaigns/*/index.jsonl + runs/*/resources.json + SLURM exports.
resources:
	uv run --frozen python scripts/resource_report.py

# Latency pilot (scripts/pilot_latency.py; NOT REPORTABLE). ENDPOINT=standin|hpc writes a
# section of plan/PILOT.md; pilot-mock is the plumbing check (runs/_pilot/PILOT_mock.md).
pilot:
	uv run --frozen python scripts/pilot_latency.py --endpoint $(ENDPOINT)

pilot-mock:
	uv run --frozen python scripts/pilot_latency.py --endpoint mock_witness --pairs D01,D03 --allow-dirty

# EXT4 rules from documents (plan/EXT4_RULES_FROM_DOCS.md): plumbing check with hand-written
# mock replies (MOCK, NOT RESULTS) -> results/ext4/_mock/ (git-ignored).
ext4-mock:
	uv run --frozen python scripts/ext4_extract.py --endpoint mock --mock-replies tests/data/ext4_mock_replies.yaml --reps 2
	uv run --frozen python scripts/ext4_score.py results/ext4/_mock/extraction.jsonl > /dev/null
	@echo "wrote results/ext4/_mock/score.md (MOCK, NOT RESULTS)"
