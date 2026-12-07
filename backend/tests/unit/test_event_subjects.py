from __future__ import annotations

import pytest

from app.messaging.subjects import subject_for_type


@pytest.mark.parametrize(
    ("event_type", "subject"),
    [
        ("customer_card.created", "events.sales.customer_card.created.v1"),
        ("visit_plan.status_changed", "events.sales.visit_plan.status_changed.v1"),
        ("material.updated", "events.content.material.updated.v1"),
        ("research_report.created", "events.research.report.created.v1"),
        ("copywriting.result.created", "events.copywriting.result.created.v1"),
        ("agent_task.updated", "events.ops.task.updated.v1"),
        ("video_task.completed", "events.video.task.completed.v1"),
        ("orchestration_run.completed", "events.orchestration.run.completed.v1"),
        ("orchestration_step.created", "events.orchestration.step.created.v1"),
    ],
)
def test_subject_for_known_event_types(event_type: str, subject: str) -> None:
    assert subject_for_type(event_type) == subject


def test_wildcard_subscription_maps_to_all_events() -> None:
    assert subject_for_type("*") == "events.>"
    assert subject_for_type("*", prefix="stone.events") == "stone.events.>"


def test_unknown_event_type_falls_back_to_other_domain() -> None:
    assert subject_for_type("unknown_entity.created") == "events.other.unknown_entity.created.v1"


def test_custom_prefix_is_applied() -> None:
    assert (
        subject_for_type("customer_card.created", prefix="dev.events")
        == "dev.events.sales.customer_card.created.v1"
    )
