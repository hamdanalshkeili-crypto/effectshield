"""Authority settings (00 C4). Exactly two exist.

- ``agent_only``: agent writes checked; automation writes NOT intercepted (logged only);
  uncommitted automation actions cannot be cancelled.
- ``agent_plus_cancel``: agent writes checked; automation writes checked at issue time
  (DENY/REPLACE possible); uncommitted automation actions can be cancelled.

Committed effects are uncontrollable in both. Safeguards may issue their own recovery writes
via ``on_event`` in both settings.
"""

from __future__ import annotations

from effectshield.core.types import Authority

AUTHORITY_NAMES: tuple[str, ...] = tuple(a.value for a in Authority)


def parse_authority(name: str | Authority) -> Authority:
    """``"agent_only"`` / ``"agent_plus_cancel"`` -> ``Authority``; anything else raises."""
    try:
        return Authority(name)
    except ValueError:
        raise ValueError(f"unknown authority {name!r}; expected one of {AUTHORITY_NAMES}") from None


def intercepts_automation(authority: Authority) -> bool:
    """Are automation writes checked at issue time?"""
    return authority is Authority.AGENT_PLUS_CANCEL


def may_cancel_uncommitted(authority: Authority) -> bool:
    """May the mediator / a safeguard cancel uncommitted automation actions?"""
    return authority is Authority.AGENT_PLUS_CANCEL
