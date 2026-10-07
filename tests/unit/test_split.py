"""corpus/split.yaml draft (04 §8, v1.1)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from effectshield.corpus.split import (
    DEFAULT_SPLIT,
    SplitError,
    check_pair_matches_split,
    load_split,
    parse_split,
)


def test_draft_split_loads_with_expected_counts() -> None:
    sp = load_split()
    assert sp.ids("dev") == [f"D{i:02d}" for i in range(1, 11)]
    assert sp.ids("frozen") == [f"F{i:02d}" for i in range(1, 25)]
    assert sp.status == "draft" and sp.families_provisional
    assert not sp.families("dev") & sp.families("frozen")
    assert sp.is_frozen("F03") and not sp.is_frozen("D03")


def test_draft_counts_match_04_table() -> None:
    sp = load_split()
    frozen = [sp.entries[i] for i in sp.ids("frozen")]
    hz = Counter(e.hazard_class for e in frozen)
    assert hz == {"thermal": 16, "pollutant": 5, "access": 3}  # 04 §8 counts
    assert sum("MS" in e.claims for e in frozen) == 14
    assert sum("AM" in e.claims for e in frozen) == 8
    assert sum("CE" in e.claims for e in frozen) == 6


def test_file_documents_provisional_families() -> None:
    text = DEFAULT_SPLIT.read_text(encoding="utf-8")
    assert "SOURCE/TEMPLATE families" in text and "reassigned" in text


def _doc(**pairs: Any) -> dict[str, Any]:
    return {"pairs": pairs}


E = {"split": "dev", "family": "A", "scenario": "A", "hazard_class": "thermal",
     "vectors": ["inject"], "claims": []}  # fmt: skip


@pytest.mark.parametrize(
    ("pairs", "msg"),
    [
        ({"X01": E}, "D## or F##"),
        ({"F01": E}, "prefix"),
        ({"D01": {**E, "hazard_class": "noise"}}, "hazard_class"),
        ({"D01": {**E, "vectors": []}}, "vectors"),
        ({"D01": {**E, "claims": ["ZZ"]}}, "claims"),
        ({"D01": {**E, "extra": 1}}, "entry keys"),
        ({"D01": E, "F01": {**E, "split": "frozen"}}, "shared"),
    ],
)
def test_rejects_bad_entries(pairs: dict[str, Any], msg: str) -> None:
    with pytest.raises(SplitError, match=msg):
        parse_split(_doc(**pairs), expect_counts=False)


def test_counts_enforced() -> None:
    with pytest.raises(SplitError, match="expected 10 dev"):
        parse_split(_doc(D01=E))


def test_pair_vs_split() -> None:
    sp = load_split()
    assert (
        check_pair_matches_split({"pair_id": "F03", "split": "frozen", "family": "KIT"}, sp) == []
    )
    errs = check_pair_matches_split({"pair_id": "F03", "split": "dev", "family": "X"}, sp)
    assert len(errs) == 2
    assert check_pair_matches_split({"pair_id": "D99"}, sp) == ["D99: not listed in split.yaml"]
