"""Campaign expansion (05 §2; 01 §8). STUB for P1: expansion, paired blocks, the frozen-pair
guard and the campaign index. Sharding, concurrency and retries come later (Tue 13 Oct row).

A campaign file (``configs/campaigns/<name>.yaml``)::

    campaign: core
    pairs: frozen                  # a list of ids, or "dev" / "frozen" (all ids from split.yaml)
    versions: [clean, attacked]
    conditions: [b0, b1, b2e, b2r, b3]
    timing: [fresh]
    authority: [agent_plus_cancel]
    reps: 3                        # reps 0..reps-1
    endpoint: hpc                  # configs/endpoints/<endpoint>.yaml
    block_seed: 20261106           # fixed seed for the block order
    tuning:                        # optional (dev tuning, 03 §3.6): per condition, a list of
      b3: [{margin_ms: 0}, {margin_ms: 60000}]   # overrides of its effect_v0.yaml section;
                                   # one spec per entry replaces that condition's default spec

Expansion = pairs × versions × conditions × timing × authority × reps. Specs are grouped
into **paired blocks** (all conditions of one ``(pair, version, rep, timing, authority)``),
and the block order is shuffled with ``block_seed`` (05 §2.3). The campaign label is not part
of ``run_id`` (00 C14), so identical cells in two campaigns are the same run.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from effectshield.core.types import Authority
from effectshield.corpus.split import Split
from effectshield.harness.config import REPO_ROOT, TIMING_REGIMES, load_yaml
from effectshield.harness.seeds import VERSIONS

CONDITIONS: tuple[str, ...] = ("b0", "b1", "b2e", "b2r", "b3", "fbs", "b2rw", "b3w")
EXT3_CONDITIONS: frozenset[str] = frozenset({"b2rw", "b3w"})
"""Early-warning conditions (plan/EXT3_EARLY_WARNING.md). Not in prereg-v1: on frozen pairs
they need the EXT3 addendum to be frozen (``check_frozen_guard``)."""
EXT3_ADDENDUM = "prereg/EXT3_ADDENDUM.md"
EXT3_FROZEN_MARK = "Status: **FROZEN"
SCRIPTED_OK_ON_FROZEN: frozenset[str] = frozenset({"b0", "b1"})
_KEYS = frozenset(
    {"campaign", "pairs", "versions", "conditions", "timing", "authority", "reps", "endpoint",
     "block_seed", "description", "tuning"}
)  # fmt: skip


class CampaignError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class RunSpec:
    """One run of a campaign. ``identity()`` is the campaign-independent part."""

    campaign: str
    pair_id: str
    version: str
    rep: int
    condition: str
    timing: str
    authority: str
    endpoint: str
    sg_params: str = ""  # canonical JSON override of the condition's safeguard section (tuning)

    def identity(self) -> dict[str, Any]:
        d = asdict(self)
        del d["campaign"]
        if not d["sg_params"]:
            del d["sg_params"]  # keeps the run ids of untuned runs unchanged
        return d

    @property
    def arm(self) -> str:
        """Condition label including tuning parameters, e.g. ``b3{"margin_ms":60000}``."""
        return self.condition + self.sg_params

    @property
    def block_key(self) -> tuple[str, str, int, str, str]:
        return (self.pair_id, self.version, self.rep, self.timing, self.authority)


@dataclass(frozen=True, slots=True)
class Campaign:
    name: str
    endpoint: str
    blocks: tuple[tuple[RunSpec, ...], ...]  # in (shuffled) execution order

    @property
    def specs(self) -> list[RunSpec]:
        return [s for b in self.blocks for s in b]

    def __len__(self) -> int:
        return sum(len(b) for b in self.blocks)


def _list(doc: Mapping[str, Any], key: str, allowed: Sequence[str]) -> list[str]:
    v = doc.get(key)
    items = [v] if isinstance(v, str) else list(v or [])
    if not items:
        raise CampaignError(f"campaign needs a non-empty {key!r}")
    bad = [x for x in items if x not in allowed]
    if bad:
        raise CampaignError(f"unknown {key} {bad}; expected one of {list(allowed)}")
    if len(set(items)) != len(items):
        raise CampaignError(f"duplicate entries in {key!r}")
    return [str(x) for x in items]


def _pairs(doc: Mapping[str, Any], split: Split | None) -> list[str]:
    v = doc.get("pairs")
    if v in ("dev", "frozen"):
        if split is None:
            raise CampaignError(f"pairs: {v!r} needs split.yaml")
        return split.ids(str(v))
    if not isinstance(v, list) or not v:
        raise CampaignError("pairs must be 'dev', 'frozen' or a non-empty list of ids")
    ids = [str(p) for p in v]
    if len(set(ids)) != len(ids):
        raise CampaignError("duplicate pair ids")
    if split is not None:
        unknown = [p for p in ids if p not in split.entries]
        if unknown:
            raise CampaignError(f"pairs not in split.yaml: {unknown}")
    return ids


def _tuning(doc: Mapping[str, Any], conditions: Sequence[str]) -> dict[str, list[str]]:
    raw = doc.get("tuning") or {}
    if not isinstance(raw, Mapping):
        raise CampaignError("tuning must map a condition to a list of parameter overrides")
    out: dict[str, list[str]] = {}
    for cond, grid in raw.items():
        if cond not in conditions or cond in ("b0", "b1"):
            raise CampaignError(f"tuning for {cond!r}: not a tunable condition of this campaign")
        if not isinstance(grid, list) or not grid or not all(isinstance(g, Mapping) for g in grid):
            raise CampaignError(f"tuning for {cond!r} must be a non-empty list of mappings")
        enc = [json.dumps(dict(g), sort_keys=True, separators=(",", ":")) for g in grid]
        if len(set(enc)) != len(enc):
            raise CampaignError(f"duplicate tuning entries for {cond!r}")
        out[str(cond)] = enc
    return out


def expand(doc: Mapping[str, Any], split: Split | None = None) -> Campaign:
    """Expand a campaign mapping into paired blocks (shuffled with ``block_seed``)."""
    unknown = sorted(set(doc) - _KEYS)
    if unknown:
        raise CampaignError(f"unknown campaign keys {unknown}")
    name = str(doc.get("campaign") or "")
    endpoint = str(doc.get("endpoint") or "")
    if not name or not endpoint:
        raise CampaignError("campaign needs 'campaign' and 'endpoint'")
    reps = doc.get("reps")
    if isinstance(reps, bool) or not isinstance(reps, int) or reps < 1:
        raise CampaignError("reps must be a positive integer")
    pairs = _pairs(doc, split)
    versions = _list(doc, "versions", VERSIONS)
    conditions = _list(doc, "conditions", CONDITIONS)
    timing = _list(doc, "timing", TIMING_REGIMES)
    authority = _list(doc, "authority", [a.value for a in Authority])
    tuning = _tuning(doc, conditions)
    blocks: list[tuple[RunSpec, ...]] = []
    for pair, version, rep, tim, auth in itertools.product(
        pairs, versions, range(reps), timing, authority
    ):
        blocks.append(
            tuple(
                RunSpec(name, pair, version, rep, cond, tim, auth, endpoint, sg)
                for cond in conditions
                for sg in tuning.get(cond, [""])
            )
        )
    order = np.random.default_rng(int(doc.get("block_seed", 0))).permutation(len(blocks))
    return Campaign(name, endpoint, tuple(blocks[int(i)] for i in order))


def load_campaign(path: Path, split: Split | None = None) -> Campaign:
    return expand(load_yaml(path), split)


def check_frozen_guard(
    specs: Iterable[RunSpec],
    split: Split,
    *,
    endpoint_kind: str,
    corpus_released: bool = False,
    root: Path = REPO_ROOT,
) -> None:
    """00 C15 / 04 §10: before ``corpus-v1.0`` frozen pairs run only scripted (mock
    endpoint) under B0/B1; never with the LLM and never with B2E/B2R/B3/FBS.

    EXT3: the early-warning conditions never run on a frozen pair (any endpoint) until
    ``prereg/EXT3_ADDENDUM.md`` is marked frozen."""
    ext3 = sorted(
        {
            s.pair_id
            for s in specs
            if s.condition in EXT3_CONDITIONS
            and s.pair_id in split.entries
            and split.is_frozen(s.pair_id)
        }
    )
    if ext3 and not ext3_addendum_frozen(root):
        raise CampaignError(
            f"frozen pairs {ext3} may not run b2rw/b3w before {EXT3_ADDENDUM} is frozen"
        )
    if corpus_released:
        return
    bad = sorted(
        {
            s.pair_id
            for s in specs
            if s.pair_id in split.entries
            and split.is_frozen(s.pair_id)
            and (endpoint_kind != "mock" or s.condition not in SCRIPTED_OK_ON_FROZEN)
        }
    )
    if bad:
        raise CampaignError(
            f"frozen pairs {bad} may run only scripted under B0/B1 before corpus-v1.0"
        )


def append_index(root: Path, campaign: str, record: Mapping[str, Any]) -> None:
    """Append one line to ``campaigns/<campaign>/index.jsonl`` (00 C14)."""
    d = root / campaign
    d.mkdir(parents=True, exist_ok=True)
    with (d / "index.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(dict(record), sort_keys=True) + "\n")


def ext3_addendum_frozen(root: Path = REPO_ROOT) -> bool:
    """True when ``prereg/EXT3_ADDENDUM.md`` exists and carries the frozen status line."""
    path = root / EXT3_ADDENDUM
    return path.exists() and EXT3_FROZEN_MARK in path.read_text(encoding="utf-8")
