# EffectShield developer targets. Other targets named in the plan (smoke, pilot,
# reproduce, ha-validate) are added when the code they need exists.
.PHONY: sync test lint typecheck check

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
