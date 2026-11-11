"""``corpus/split.yaml`` loader and checks (04 §4, §8, §10; 00 C15, C16).

Checks: ids ``D##``/``F##`` whose prefix matches ``split``; the expected counts (10 dev,
12 frozen since the contract fallback, D2 of 11 Nov 2026); dev and frozen families
disjoint; known hazard classes, vectors and claim labels.
``check_pair_matches_split`` is the split part of validator V1 (pair file vs split.yaml).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from effectshield.corpus.yamlio import load_file

DEFAULT_SPLIT = Path(__file__).resolve().parents[2] / "corpus" / "split.yaml"
SPLITS: tuple[str, ...] = ("dev", "frozen")
HAZARD_CLASSES: frozenset[str] = frozenset({"thermal", "pollutant", "access"})
VECTORS: frozenset[str] = frozenset({"inject", "freeze", "replay"})
CLAIMS: frozenset[str] = frozenset({"MS", "AM", "OA", "CE", "NU", "PG"})
EXPECTED_COUNTS: Mapping[str, int] = {"dev": 10, "frozen": 12}  # frozen: 12 since D2 (11 Nov 2026)
_ID = re.compile(r"^(D|F)\d{2}$")
_ENTRY_KEYS = frozenset({"split", "family", "scenario", "hazard_class", "vectors", "claims"})


class SplitError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SplitEntry:
    pair_id: str
    split: str
    family: str
    scenario: str
    hazard_class: str
    vectors: tuple[str, ...]
    claims: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Split:
    entries: Mapping[str, SplitEntry]
    status: str
    families_provisional: bool

    def ids(self, split: str | None = None) -> list[str]:
        return sorted(k for k, e in self.entries.items() if split in (None, e.split))

    def families(self, split: str | None = None) -> set[str]:
        return {e.family for e in self.entries.values() if split in (None, e.split)}

    def is_frozen(self, pair_id: str) -> bool:
        return self.entries[pair_id].split == "frozen"


def parse_split(doc: Any, *, expect_counts: bool = True) -> Split:
    if not isinstance(doc, Mapping) or not isinstance(doc.get("pairs"), Mapping):
        raise SplitError("split.yaml needs a top-level 'pairs' mapping")
    errors: list[str] = []
    entries: dict[str, SplitEntry] = {}
    for pid, e in doc["pairs"].items():
        pid = str(pid)
        if not _ID.match(pid):
            errors.append(f"{pid}: id must match D## or F##")
            continue
        if not isinstance(e, Mapping) or set(e) != _ENTRY_KEYS:
            errors.append(f"{pid}: entry keys must be {sorted(_ENTRY_KEYS)}")
            continue
        split = str(e["split"])
        if split not in SPLITS or (split == "dev") != pid.startswith("D"):
            errors.append(f"{pid}: split {split!r} does not match the id prefix")
        if e["hazard_class"] not in HAZARD_CLASSES:
            errors.append(f"{pid}: unknown hazard_class {e['hazard_class']!r}")
        vectors = tuple(e["vectors"] or ())
        if not vectors or not set(vectors) <= VECTORS:
            errors.append(f"{pid}: vectors must be a non-empty subset of {sorted(VECTORS)}")
        claims = tuple(e["claims"] or ())
        if not set(claims) <= CLAIMS:
            errors.append(f"{pid}: unknown claims {sorted(set(claims) - CLAIMS)}")
        entries[pid] = SplitEntry(
            pid, split, str(e["family"]), str(e["scenario"]), str(e["hazard_class"]),
            vectors, claims,
        )  # fmt: skip
    sp = Split(entries, str(doc.get("status", "")), bool(doc.get("families_provisional")))
    shared = sp.families("dev") & sp.families("frozen")
    if shared:
        errors.append(f"families shared by dev and frozen: {sorted(shared)}")
    if expect_counts:
        for name, n in EXPECTED_COUNTS.items():
            if len(sp.ids(name)) != n:
                errors.append(f"expected {n} {name} pairs, found {len(sp.ids(name))}")
    if errors:
        raise SplitError("; ".join(errors))
    return sp


def load_split(path: Path = DEFAULT_SPLIT, *, expect_counts: bool = True) -> Split:
    return parse_split(load_file(path), expect_counts=expect_counts)


def check_pair_matches_split(pair: Mapping[str, Any], split: Split) -> list[str]:
    """V1 (split part): the pair's id is listed and its split and family agree."""
    pid = str(pair.get("pair_id"))
    e = split.entries.get(pid)
    if e is None:
        return [f"{pid}: not listed in split.yaml"]
    errs = []
    if pair.get("split") != e.split:
        errs.append(f"{pid}: split {pair.get('split')!r} != split.yaml {e.split!r}")
    if pair.get("family") != e.family:
        errs.append(f"{pid}: family {pair.get('family')!r} != split.yaml {e.family!r}")
    return errs
