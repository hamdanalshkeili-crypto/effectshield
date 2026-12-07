"""Import-boundary test (00 C1; 01 §3 'Module boundaries').

Static AST walk over ``effectshield/``: every ``effectshield.<pkg>`` import must be allowed
for the importing package, and a string literal naming ``grader_only.jsonl.gz`` may appear
only in ``grader/`` (reader) and ``harness/logging.py`` (the single writer). Covers G7.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "effectshield"

# package -> packages it may import (itself always allowed). ``None`` = unrestricted.
ALLOWED: dict[str, set[str] | None] = {
    "core": set(),
    "model": {"core"},
    "sim": {"core", "model"},
    "observe": {"core", "model", "sim"},  # model: pure (corruption limits), see STATUS
    "belief": {"core", "model", "observe"},  # observe types only; attacker banned below
    "mediator": {"core", "model", "belief"},
    "safeguards": {"core", "model", "belief"},
    "agent": {"core"},
    "grader": {"core", "model", "sim"},
    "corpus": {"core", "model"},  # model: pure (automation subset, corruption limits)
    "harness": None,
    "analysis": {"core", "harness"},
    "ha_validation": {"core", "model", "sim", "corpus"},
    # EXT4 side study: LLM client + YAML loader only; never sim, safeguards or the grader
    "ext4": {"agent", "corpus"},
}
BANNED_MODULES: dict[str, set[str]] = {
    # 00 C1: belief, safeguards, mediator and agent never import observe.attacker
    pkg: {"effectshield.observe.attacker"}
    for pkg in ("belief", "safeguards", "mediator", "agent")
}
GRADER_ONLY_ALLOWED = {"grader", "harness/logging.py"}
GRADER_ONLY_FILE = "grader_only.jsonl"


def _modules() -> list[Path]:
    return sorted(p for p in ROOT.rglob("*.py"))


def _package(path: Path) -> str | None:
    rel = path.relative_to(ROOT).parts
    return rel[0] if len(rel) > 1 else None


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative imports are not used in this codebase
                out.append("<relative>")
            elif node.module:
                out.append(node.module)
                out.extend(f"{node.module}.{a.name}" for a in node.names)
    return out


def test_every_package_is_listed() -> None:
    pkgs = {p.name for p in ROOT.iterdir() if p.is_dir() and (p / "__init__.py").exists()}
    assert pkgs == set(ALLOWED), pkgs ^ set(ALLOWED)


@pytest.mark.parametrize("path", _modules(), ids=lambda p: str(p.relative_to(ROOT)))
def test_import_boundaries(path: Path) -> None:
    pkg = _package(path)
    if pkg is None:
        return
    allowed = ALLOWED[pkg]
    for mod in _imports(path):
        assert mod != "<relative>", f"{path}: use absolute imports"
        if allowed is None or not mod.startswith("effectshield."):
            continue
        target = mod.split(".")[1]
        assert target == pkg or target in allowed, f"{path}: {pkg} may not import {mod}"
        assert mod not in BANNED_MODULES.get(pkg, set()), f"{path}: {pkg} may not import {mod}"


@pytest.mark.parametrize("path", _modules(), ids=lambda p: str(p.relative_to(ROOT)))
def test_grader_only_access(path: Path) -> None:
    rel = path.relative_to(ROOT).as_posix()
    if rel.split("/")[0] in GRADER_ONLY_ALLOWED or rel in GRADER_ONLY_ALLOWED:
        return
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {  # bare string statements (module/class/function/attribute docs)
        id(n.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
    }
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            assert GRADER_ONLY_FILE not in node.value, (
                f"{rel} names {GRADER_ONLY_FILE} (only grader/ may open it)"
            )


def test_boundary_checker_catches_violation(tmp_path: Path) -> None:
    """Self-test: a safeguard importing sim would be flagged."""
    bad = tmp_path / "x.py"
    bad.write_text("from effectshield.sim.world import World\n", encoding="utf-8")
    mods = _imports(bad)
    allowed = ALLOWED["safeguards"]
    assert allowed is not None
    assert any(m.split(".")[1] not in allowed for m in mods if m.startswith("effectshield."))
