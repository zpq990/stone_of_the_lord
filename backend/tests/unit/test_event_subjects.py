"""Unit tests for bounded NATS subject labels."""

from __future__ import annotations

from app.messaging.subjects import domain_for_type


def test_domain_for_type_uses_the_subject_map() -> None:
    assert domain_for_type("research_report.created") == "research"
    assert domain_for_type("video_task.progress") == "video"
    assert domain_for_type("unknown_entity.created") == "other"
