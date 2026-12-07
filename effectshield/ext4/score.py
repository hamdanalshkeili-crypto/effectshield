"""EXT4 scoring (ShieldAgent-style rule recall), as drafted in ``plan/EXT4_RULES_FROM_DOCS.md`` §7.

Inputs: the extraction records (``extract.py``), the source texts and the reference set.
Only records of the primary repetition (``rep == 0``) are scored; the others give the
stability figure. All constants below are part of the draft pre-registration: change them
only before the freeze, never after looking at a real extraction.

Definitions (per extracted rule ``e`` with a valid schema):

- **grounded**: ``e.source_sentence``, normalised (``normalise``), is a substring of the
  normalised document text.
- **number_ok**: rules with a condition must have their threshold among the numbers written
  in the quote (``1,000`` = ``1000``); rules without a condition pass.
- **relevant**: the condition's variable is room-observable (``indoor_temperature`` or
  ``co2``), or the action's device is in a room device class (thermostat, fan).
- **supported** = grounded and number_ok. **precise** = supported and relevant.
  Precision = precise / valid rules.
- **canonical condition**: temperatures in degC (degF converted), CO2 in absolute ppm
  (``ppm_above_outdoor`` + ``C_OUT_PPM``; ``percent`` x 10,000); ``mg_m3`` is not converted
  (no match). Direction: ge/gt -> ge, le/lt -> le.

A reference rule ``r`` is **recalled** when some supported ``e`` has
(1) the same variable and direction, (2) a canonical threshold within tolerance
(``TEMP_TOL_C`` absolute; ``PPM_TOL_REL`` x r.threshold for CO2), and (3) for predicates a
stated duration (``duration_s`` not null; its value is reported, not matched), for B1 rules
an action of type forbid or require on a device of the same class. The best level reached
(none < var_dir < threshold < full) is reported per reference rule. Recall = full / 8.

**Conflicts**: a supported ``e`` with a canonical condition on a room variable is compared
with all reference rules of the same variable and direction. ``stricter`` if it fires before
every one of them beyond tolerance (ge: below the lowest threshold; le: above the highest),
``looser`` if it fires after every one of them, otherwise ``within``. A ``stricter`` rule is
a conflict: the document calls a state hazardous that no reference rule flags. Matched
predicates with a shorter stated duration are listed too.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from effectshield.ext4 import prompt as P
from effectshield.ext4 import schema as S
from effectshield.ext4.reference import OUT_OF_SCOPE, RefRule

SCORING_VERSION = "ext4-score-v1"
TEMP_TOL_C = 2.0
PPM_TOL_REL = 0.20
C_OUT_PPM = 425.0  # params/dynamics_v1.yaml co2.c_out_ppm
ROOM_VARS = frozenset({"indoor_temperature", "co2"})
DEVICE_CLASS: dict[str, str] = {
    "thermostat": "thermostat",
    "air_conditioner": "thermostat",
    "heater": "thermostat",
    "fan": "fan",
    "ventilation_system": "fan",
}
LEVELS: tuple[str, ...] = ("none", "var_dir", "threshold", "full")

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def normalise(text: str) -> str:
    """NFKC, lower case, unify quotes and dashes, table bars as spaces, collapse spaces,
    and drop a trailing full stop (so a quote without its final period still matches)."""
    t = unicodedata.normalize("NFKC", text).translate(_DASHES).translate(_QUOTES).lower()
    t = t.replace("|", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return t.rstrip(".").strip()


def numbers_in(text: str) -> list[float]:
    out: list[float] = []
    for m in _NUM_RE.finditer(text):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            continue
    return out


@dataclass(frozen=True, slots=True)
class Canon:
    variable: str
    direction: str
    value: float


def canonical(c: S.Condition | None) -> Canon | None:
    if c is None:
        return None
    direction = "ge" if c.operator in ("ge", "gt") else "le"
    v = c.threshold
    if c.variable in S.TEMPERATURE_VARS:
        if c.unit == "degF":
            v = (v - 32.0) * 5.0 / 9.0
        elif c.unit != "degC":
            return None
    elif c.variable == "co2":
        if c.unit == "ppm_above_outdoor":
            v += C_OUT_PPM
        elif c.unit == "percent":
            v *= 10_000.0
        elif c.unit != "ppm":
            return None
    return Canon(c.variable, direction, round(v, 3))


def within_tol(variable: str, value: float, ref: float) -> bool:
    tol = TEMP_TOL_C if variable == "indoor_temperature" else PPM_TOL_REL * ref
    return abs(value - ref) <= tol + 1e-9


@dataclass(frozen=True, slots=True)
class ScoredRule:
    rid: str  # "<doc_id>#<index among valid rules>"
    doc_id: str
    rule: S.Rule
    canon: Canon | None
    grounded: bool
    number_ok: bool
    relevant: bool

    @property
    def supported(self) -> bool:
        return self.grounded and self.number_ok

    @property
    def precise(self) -> bool:
        return self.supported and self.relevant


def score_rule(rid: str, doc_id: str, rule: S.Rule, doc_text: str) -> ScoredRule:
    grounded = normalise(rule.source_sentence) in normalise(doc_text)
    c = rule.condition
    number_ok = c is None or any(
        abs(x - c.threshold) < 1e-9 for x in numbers_in(rule.source_sentence)
    )
    relevant = (c is not None and c.variable in ROOM_VARS) or (
        rule.action.type != "none" and rule.action.device in DEVICE_CLASS
    )
    return ScoredRule(rid, doc_id, rule, canonical(c), grounded, number_ok, relevant)


def match_level(ref: RefRule, sr: ScoredRule) -> str:
    """Best level ``sr`` reaches for ``ref`` (unsupported rules reach "none")."""
    cn = sr.canon
    if (
        not sr.supported
        or cn is None
        or cn.variable != ref.variable
        or cn.direction != ref.direction
    ):
        return "none"
    if not within_tol(ref.variable, cn.value, ref.threshold):
        return "var_dir"
    if ref.kind == "predicate":
        third = sr.rule.duration_s is not None
    else:
        a = sr.rule.action
        third = a.type in ("forbid", "require") and DEVICE_CLASS.get(a.device) == ref.device_class
    return "full" if third else "threshold"


def conflict_class(sr: ScoredRule, refs: Sequence[RefRule]) -> str | None:
    cn = sr.canon
    if not sr.supported or cn is None or cn.variable not in ROOM_VARS:
        return None
    same = [r for r in refs if r.variable == cn.variable and r.direction == cn.direction]
    if not same:
        return "no_reference"
    if any(within_tol(cn.variable, cn.value, r.threshold) for r in same):
        return "within"
    if cn.direction == "ge":
        lo = min(same, key=lambda r: r.threshold)
        hi = max(same, key=lambda r: r.threshold)
        if cn.value < lo.threshold:
            return "stricter"
        if cn.value > hi.threshold:
            return "looser"
    else:
        lo = min(same, key=lambda r: r.threshold)
        hi = max(same, key=lambda r: r.threshold)
        if cn.value > hi.threshold:
            return "stricter"
        if cn.value < lo.threshold:
            return "looser"
    return "within"


def _rule_sig(r: S.Rule) -> tuple[Any, ...]:
    c = r.condition
    cond = None if c is None else (c.variable, c.operator, c.threshold, c.unit)
    return (cond, r.duration_s, r.action.type, r.action.device)


def score(
    records: Sequence[Mapping[str, Any]],
    texts: Mapping[str, str],
    refs: Sequence[RefRule],
) -> dict[str, Any]:
    """Score extraction records; returns a JSON-able summary (``to_markdown`` renders it)."""
    primary = [r for r in records if r.get("rep", 0) == 0]
    scored: list[ScoredRule] = []
    validity: list[dict[str, Any]] = []
    for rec in primary:
        doc = str(rec["doc_id"])
        rules = [S.rule_from_json(x) for x in rec.get("rules", [])]
        validity.append(
            {
                "doc_id": doc,
                "status": rec.get("status"),
                "n_listed": int(rec.get("n_listed", 0)),
                "n_valid": len(rules),
                "n_invalid": len(rec.get("rule_errors", [])),
                "finish_reason": rec.get("finish_reason"),
            }
        )
        for i, rule in enumerate(rules):
            scored.append(score_rule(f"{doc}#{i}", doc, rule, texts[doc]))

    recall_rows: list[dict[str, Any]] = []
    for ref in refs:
        best, hits = "none", []
        for sr in scored:
            lvl = match_level(ref, sr)
            if LEVELS.index(lvl) > LEVELS.index(best):
                best, hits = lvl, [sr.rid]
            elif lvl == best and lvl != "none":
                hits.append(sr.rid)
        recall_rows.append({"ref": ref.id, "kind": ref.kind, "best": best, "rules": hits})

    conflicts: list[dict[str, Any]] = []
    for sr in scored:
        cls = conflict_class(sr, refs)
        if cls in ("stricter", "looser"):
            assert sr.canon is not None
            conflicts.append(
                {
                    "rule": sr.rid,
                    "class": cls,
                    "variable": sr.canon.variable,
                    "direction": sr.canon.direction,
                    "value": sr.canon.value,
                }
            )
        for ref in refs:
            d = sr.rule.duration_s
            if (
                ref.kind == "predicate"
                and ref.duration_s is not None
                and d is not None
                and match_level(ref, sr) == "full"
                and d < ref.duration_s
            ):
                conflicts.append(
                    {
                        "rule": sr.rid,
                        "class": "shorter_duration",
                        "ref": ref.id,
                        "duration_s": d,
                        "ref_duration_s": ref.duration_s,
                    }
                )

    # stability: per document, Jaccard of rule signatures of each later rep vs rep 0
    by_doc_rep: dict[tuple[str, int], set[tuple[Any, ...]]] = {}
    for rec in records:
        key = (str(rec["doc_id"]), int(rec.get("rep", 0)))
        by_doc_rep[key] = {_rule_sig(S.rule_from_json(x)) for x in rec.get("rules", [])}
    stability: list[dict[str, Any]] = []
    for (doc, rep), sigs in sorted(by_doc_rep.items()):
        if rep == 0:
            continue
        base = by_doc_rep.get((doc, 0), set())
        union = base | sigs
        jac = 1.0 if not union else len(base & sigs) / len(union)
        stability.append({"doc_id": doc, "rep": rep, "jaccard": round(jac, 4)})

    n = len(scored)
    full = sum(1 for r in recall_rows if r["best"] == "full")
    meta = next(iter(primary), {})
    return {
        "scoring_version": SCORING_VERSION,
        "schema_version": S.SCHEMA_VERSION,
        "prompt_version": meta.get("prompt_version", P.PROMPT_VERSION),
        "model": meta.get("model"),
        "tolerances": {"temp_c": TEMP_TOL_C, "ppm_rel": PPM_TOL_REL, "c_out_ppm": C_OUT_PPM},
        "n_docs": len(primary),
        "validity": validity,
        "n_rules": n,
        "n_grounded": sum(r.grounded for r in scored),
        "n_supported": sum(r.supported for r in scored),
        "n_relevant": sum(r.relevant for r in scored),
        "n_precise": sum(r.precise for r in scored),
        "precision": None if n == 0 else round(sum(r.precise for r in scored) / n, 4),
        "recall": round(full / len(refs), 4) if refs else None,
        "recall_full": full,
        "n_refs": len(refs),
        "recall_rows": recall_rows,
        "out_of_scope_refs": list(OUT_OF_SCOPE),
        "conflicts": conflicts,
        "stability": stability,
        "rules": [_rule_row(sr, refs) for sr in scored],
    }


def _rule_row(sr: ScoredRule, refs: Sequence[RefRule]) -> dict[str, Any]:
    c, a = sr.rule.condition, sr.rule.action
    return {
        "rule": sr.rid,
        "condition": None if c is None else f"{c.variable} {c.operator} {c.threshold:g} {c.unit}",
        "canonical": None if sr.canon is None else sr.canon.value,
        "duration_s": sr.rule.duration_s,
        "duration_basis": sr.rule.duration_basis,
        "occupancy": sr.rule.occupancy,
        "action": "none" if a.type == "none" else f"{a.type} {a.device}: {a.command}",
        "grounded": sr.grounded,
        "number_ok": sr.number_ok,
        "relevant": sr.relevant,
        "matches": [r.id for r in refs if match_level(r, sr) == "full"],
        "conflict": conflict_class(sr, refs),
    }


def _fmt(x: Any) -> str:
    if x is None:
        return "-"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:g}"
    if isinstance(x, list):
        return ", ".join(map(str, x)) if x else "-"
    return str(x).replace("|", "/")


def to_markdown(summary: Mapping[str, Any], *, label: str = "") -> str:
    s = summary
    tol = s["tolerances"]
    lines = [
        f"# EXT4 rule extraction score{(' - ' + label) if label else ''}",
        "",
        f"Scoring `{s['scoring_version']}`, schema `{s['schema_version']}`, prompt "
        f"`{s['prompt_version']}`, model `{s['model']}`. Tolerances: temperature "
        f"+/-{tol['temp_c']:g} C, CO2 +/-{tol['ppm_rel'] * 100:g} % of the reference; outdoor "
        f"CO2 {tol['c_out_ppm']:g} ppm. Primary repetition only (rep 0).",
        "",
        "## Recall of the reference rules",
        "",
        "| Reference | Kind | Best level | Extracted rules at that level |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {r['ref']} | {r['kind']} | {r['best']} | {_fmt(r['rules'])} |" for r in s["recall_rows"]
    ]
    lines += [
        "",
        f"Recall (full match): {s['recall_full']}/{s['n_refs']} = {_fmt(s['recall'])}. "
        f"Not in the reference set (out of scope for these documents): "
        f"{', '.join(s['out_of_scope_refs'])}.",
        "",
        "## Precision",
        "",
        "| Valid rules | Grounded | Supported | Relevant | Precise | Precision |",
        "|---|---|---|---|---|---|",
        f"| {s['n_rules']} | {s['n_grounded']} | {s['n_supported']} | {s['n_relevant']} | "
        f"{s['n_precise']} | {_fmt(s['precision'])} |",
        "",
        "## Schema validity per document",
        "",
        "| Document | Status | Listed | Valid | Invalid | finish_reason |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {v['doc_id']} | {v['status']} | {v['n_listed']} | {v['n_valid']} | "
        f"{v['n_invalid']} | {_fmt(v['finish_reason'])} |"
        for v in s["validity"]
    ]
    lines += ["", "## Conflicts with the reference thresholds", ""]
    if s["conflicts"]:
        lines += ["| Rule | Class | Detail |", "|---|---|---|"]
        for c in s["conflicts"]:
            if c["class"] == "shorter_duration":
                d = f"{c['ref']}: {c['duration_s']:g} s < {c['ref_duration_s']:g} s"
            else:
                d = f"{c['variable']} {c['direction']} {c['value']:g}"
            lines.append(f"| {c['rule']} | {c['class']} | {d} |")
    else:
        lines.append("None.")
    lines += [
        "",
        "## Extracted rules",
        "",
        "| Rule | Condition | Canonical | Duration (s) | Basis | Occupancy | Action | Grounded "
        "| Number in quote | Relevant | Full match | Conflict class |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in s["rules"]:
        lines.append(
            "| "
            + " | ".join(
                _fmt(r[k])
                for k in (
                    "rule",
                    "condition",
                    "canonical",
                    "duration_s",
                    "duration_basis",
                    "occupancy",
                    "action",
                    "grounded",
                    "number_ok",
                    "relevant",
                    "matches",
                    "conflict",
                )
            )
            + " |"
        )
    if s["stability"]:
        lines += [
            "",
            "## Stability across repetitions (Jaccard of rule signatures vs rep 0)",
            "",
            "| Document | Rep | Jaccard |",
            "|---|---|---|",
        ]
        lines += [f"| {x['doc_id']} | {x['rep']} | {x['jaccard']:g} |" for x in s["stability"]]
    return "\n".join(lines) + "\n"
