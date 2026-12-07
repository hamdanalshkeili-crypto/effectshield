"""Safeguards (03). Built: ``base`` (interface, re-exported from ``core.safeguard_api``) and
``b0`` (admit all). B1, B2E, B2R, B3 and FBS implement the same ``Safeguard`` protocol.
EXT1 adds ``rg`` (RoboGuard-style: LLM-contextualised rules, non-LLM enforcement;
``rg.py``, ``rg_dsl.py``, ``rg_prompt.py``). Conditions are registered in
``harness/runner.py`` and ``harness/campaign.CONDITIONS``."""
