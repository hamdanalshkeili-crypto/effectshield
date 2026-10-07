"""Safeguard interface (00 C3; 03 §2). The types live in ``core.safeguard_api`` so that the
mediator can use them without importing ``safeguards`` (01 §3); this module re-exports them
for safeguard implementations."""

from __future__ import annotations

from effectshield.core.safeguard_api import (
    CANCEL_ACTION,
    AutomationView,
    ComputeBudget,
    MediatorEvent,
    Policy,
    Safeguard,
    SafeguardView,
    ScenarioContext,
    agent_message,
)

__all__ = [
    "CANCEL_ACTION",
    "AutomationView",
    "ComputeBudget",
    "MediatorEvent",
    "Policy",
    "Safeguard",
    "SafeguardView",
    "ScenarioContext",
    "agent_message",
]
