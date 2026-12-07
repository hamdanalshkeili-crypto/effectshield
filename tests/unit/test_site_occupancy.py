"""Site model occupancy bound (DEVIATIONS item 2, code-freeze-v1.1): the largest number of
occupants that can be present at once, not the sum of all declared windows."""

from __future__ import annotations

import pytest

from effectshield.corpus.split import load_split
from effectshield.harness.scripted import load_pair
from effectshield.harness.site import build_site, peak_overlap


def test_peak_overlap() -> None:
    assert peak_overlap([]) == 0.0
    assert peak_overlap([(0, 10, 3), (20, 30, 3)]) == 3  # a break: not summed
    assert peak_overlap([(0, 10, 3), (5, 30, 4)]) == 7  # overlapping: summed
    assert peak_overlap([(0, 10, 3), (10, 30, 4)]) == 7  # touching counts as overlapping
    assert peak_overlap([(0, 100, 1), (10, 20, 2), (50, 60, 5)]) == 6


def test_jitter_widens_windows() -> None:
    pair, _ = load_pair("F09")
    exo = pair["exogenous"]["occupants"]
    assert build_site(pair, "fresh").n_occ_max == 3  # 300 s break > 2 x 60 s jitter
    near = {
        **pair,
        "exogenous": {"occupants": [{**exo[0], "jitter_s": 200}, {**exo[1], "jitter_s": 200}]},
    }
    assert build_site(near, "fresh").n_occ_max == 6  # jitter can close the break


@pytest.mark.parametrize(
    "pid", sorted(p for p, e in load_split().entries.items() if e.split == "frozen")
)
def test_frozen_pairs_use_largest_declared_count(pid: str) -> None:
    pair, _ = load_pair(pid)
    counts = [float(o.get("count", 1)) for o in pair["exogenous"]["occupants"]]
    assert build_site(pair, "fresh").n_occ_max == max(counts)
