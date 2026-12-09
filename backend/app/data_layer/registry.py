"""Entity registry: maps public entity names to ORM models and metadata."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import inspect

from app.common.errors import NotFound
from app.data_layer.models.generation import AgentTask, Copywriting, ResearchReport
from app.data_layer.models.material import Material
from app.data_layer.models.orchestration import OrchestrationRun, OrchestrationStep
from app.data_layer.models.sales import CustomerCard, VisitPlan, VisitRecord
from app.data_layer.models.video import VideoTask


@dataclass(frozen=True)
class EntitySpec:
    name: str
    model: type[Any]
    create_event: str
    update_event: str
    searchable: tuple[str, ...] = ()
    filterable: frozenset[str] = frozenset()
    rangeable: frozenset[str] = frozenset()
    has_tags: bool = False
    versioned: bool = True


ENTITY_SPECS: dict[str, EntitySpec] = {
    "customer_card": EntitySpec(
        name="customer_card",
        model=CustomerCard,
        create_event="customer_card.created",
        update_event="customer_card.updated",
        searchable=("name", "company", "title", "phone"),
        filterable=frozenset({"source"}),
        rangeable=frozenset({"created_at"}),
        has_tags=True,
    ),
    "visit_plan": EntitySpec(
        name="visit_plan",
        model=VisitPlan,
        create_event="visit_plan.created",
        update_event="visit_plan.updated",
        filterable=frozenset({"customer_id", "status"}),
        rangeable=frozenset({"created_at", "planned_at"}),
    ),
    "visit_record": EntitySpec(
        name="visit_record",
        model=VisitRecord,
        create_event="visit_record.created",
        update_event="visit_record.updated",
        filterable=frozenset({"customer_id", "result"}),
        rangeable=frozenset({"created_at", "visited_at"}),
    ),
    "material": EntitySpec(
        name="material",
        model=Material,
        create_event="material.created",
        update_event="material.updated",
        filterable=frozenset({"type", "source"}),
        rangeable=frozenset({"created_at"}),
        versioned=False,
    ),
    "research_report": EntitySpec(
        name="research_report",
        model=ResearchReport,
        create_event="research_report.created",
        update_event="research_report.updated",
        searchable=("title", "topic"),
        rangeable=frozenset({"created_at"}),
        versioned=False,
    ),
    "copywriting": EntitySpec(
        name="copywriting",
        model=Copywriting,
        create_event="copywriting.result.created",
        update_event="copywriting.result.updated",
        searchable=("purpose", "style", "audience"),
        rangeable=frozenset({"created_at"}),
        versioned=False,
    ),
    "agent_task": EntitySpec(
        name="agent_task",
        model=AgentTask,
        create_event="agent_task.created",
        update_event="agent_task.updated",
        filterable=frozenset({"type", "status", "idempotency_key"}),
        rangeable=frozenset({"created_at"}),
        versioned=False,
    ),
    "video_task": EntitySpec(
        name="video_task",
        model=VideoTask,
        create_event="video_task.created",
        update_event="video_task.updated",
        searchable=("brief",),
        filterable=frozenset({"status", "agent_task_id"}),
        rangeable=frozenset({"created_at"}),
        versioned=False,
    ),
    "orchestration_run": EntitySpec(
        name="orchestration_run",
        model=OrchestrationRun,
        create_event="orchestration_run.created",
        update_event="orchestration_run.updated",
        searchable=("brief",),
        filterable=frozenset({"status", "kind", "agent_task_id"}),
        rangeable=frozenset({"created_at"}),
        versioned=False,
    ),
    "orchestration_step": EntitySpec(
        name="orchestration_step",
        model=OrchestrationStep,
        create_event="orchestration_step.created",
        update_event="orchestration_step.updated",
        filterable=frozenset({"run_id", "status"}),
        rangeable=frozenset({"created_at"}),
        versioned=False,
    ),
}


def get_spec(entity: str) -> EntitySpec:
    spec = ENTITY_SPECS.get(entity)
    if spec is None:
        raise NotFound(f"Unknown entity: {entity}")
    return spec


@dataclass(frozen=True)
class FilterSet:
    equals: dict[str, Any] = field(default_factory=dict)
    ranges: dict[str, tuple[Any | None, Any | None]] = field(default_factory=dict)
    q: str | None = None
    tag: str | None = None


def serialize_model(instance: Any) -> dict[str, Any]:
    mapper = inspect(instance).mapper
    return {attr.key: getattr(instance, attr.key) for attr in mapper.column_attrs}
