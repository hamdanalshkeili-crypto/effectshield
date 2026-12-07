"""EXT4: hazard rules extracted from documents (ShieldAgent-style side study).

Design and draft pre-registration: ``plan/EXT4_RULES_FROM_DOCS.md``. Sources:
``docs/ext4_sources/``. This package does not change any safeguard: it only extracts rules
from short public documents with an LLM and scores them against the hand-written reference
set (``params/predicates_v0.yaml`` and ``configs/safeguards/b1_rules.yaml``).

Modules: ``schema`` (the rule schema and its strict validator), ``prompt`` (the versioned
extraction prompt), ``sources`` (the source manifest), ``extract`` (one LLM call per
document), ``reference`` (the reference rule set), ``score`` (recall, precision, conflicts).
"""
