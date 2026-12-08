"""Map domain events to NATS subjects (design §12.1).

The persisted event envelope does not carry a domain field, so the domain and
entity tokens are derived from ``aggregate_type``. The action is the last
segment of ``event_type``; everything is versioned with ``v1``.
"""

from __future__ import annotations

_SUBJECT_MAP: dict[str, tuple[str, str]] = {
    "customer_card": ("sales", "customer_card"),
    "visit_plan": ("sales", "visit_plan"),
    "visit_record": ("sales", "visit_record"),
    "material": ("content", "material"),
    "research_report": ("research", "report"),
    "copywriting": ("copywriting", "result"),
    "agent_task": ("ops", "task"),
    "video_task": ("video", "task"),
    "orchestration_run": ("orchestration", "run"),
    "orchestration_step": ("orchestration", "step"),
}


def domain_for_type(event_type: str) -> str:
    """Return the bounded domain label for an event type."""
    aggregate_type = event_type.split(".", 1)[0]
    return _SUBJECT_MAP.get(aggregate_type, ("other", aggregate_type))[0]


def subject_for_type(event_type: str, *, prefix: str = "events") -> str:
    """Return the NATS subject for an event or subscription type.

    ``"*"`` is the wildcard subscription used by the indexer and maps to
    ``events.>``.
    """
    if event_type == "*":
        return f"{prefix}.>"
    aggregate_type = event_type.split(".", 1)[0]
    domain, entity = _SUBJECT_MAP.get(aggregate_type, ("other", aggregate_type))
    action = event_type.rsplit(".", 1)[-1]
    return f"{prefix}.{domain}.{entity}.{action}.v1"


__all__ = ["domain_for_type", "subject_for_type"]
