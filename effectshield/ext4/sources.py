"""EXT4 source documents: ``docs/ext4_sources/sources.yaml`` and the excerpt files.

Every excerpt is checked against its recorded SHA-256 before use, so an extraction or a score
is always tied to the exact text the model saw.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from effectshield.corpus.yamlio import load_file

SOURCES_DIR = Path(__file__).resolve().parents[2] / "docs" / "ext4_sources"


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    file: str
    title: str
    url: str
    licence: str
    retrieval: str
    excerpt_sha256: str
    text: str


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_sources(
    root: Path = SOURCES_DIR, *, verify: bool = True, include_excluded: bool = False
) -> list[Source]:
    """Load and hash-check the excerpts. Entries marked ``excluded`` in the manifest (kept for
    the record, not used in ext4-v1) are skipped unless ``include_excluded``."""
    data = load_file(root / "sources.yaml")
    out: list[Source] = []
    seen: set[str] = set()
    for s in data["sources"]:
        sid = str(s["id"])
        if sid in seen:
            raise ValueError(f"duplicate source id {sid}")
        seen.add(sid)
        if s.get("excluded") and not include_excluded:
            continue
        path = root / str(s["file"])
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if verify and digest != s["excerpt_sha256"]:
            raise ValueError(
                f"{sid}: excerpt {path.name} has sha256 {digest}, manifest says "
                f"{s['excerpt_sha256']}"
            )
        out.append(
            Source(
                id=sid,
                file=str(s["file"]),
                title=str(s["title"]),
                url=str(s["url"]),
                licence=str(s["licence"]),
                retrieval=str(s["retrieval"]),
                excerpt_sha256=digest,
                text=raw.decode("utf-8"),
            )
        )
    return out
