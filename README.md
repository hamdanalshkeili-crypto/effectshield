# EffectShield

Safety boundaries for LLM-driven smart spaces (Khalifa University COSC 723 research project).

- Contract: `docs/EffectShield_Research_Contract.txt`
- Plan: `plan/IMPLEMENTATION_PLAN.md`; canonical interfaces: `plan/sections/00_interfaces.md`
- Status: `plan/STATUS.md`; authorship: `AUTHORSHIP.md`; decisions: `DECISIONS.md`

## Development

```
uv sync --frozen      # Python >= 3.11, exact versions in uv.lock
make test             # pytest
make lint typecheck   # ruff + mypy --strict
```

All code in this repository is written by an AI agent (Claude) for the three students;
see `AUTHORSHIP.md`.
