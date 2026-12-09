"""Unit tests for orchestration step owner fencing."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from app.common.errors import LeaseLost
from app.common.principal import Principal
from app.orchestration.run_runner import OrchestrationRunner
from app.orchestration.run_service import OrchestrationService


class RecordingDataLayer:
    """Captures data-layer calls and can fail selected entities on demand."""

    def __init__(
        self,
        *,
        steps: list[dict[str, Any]] | None = None,
        fail_step_updates: bool = False,
    ) -> None:
        self.creates: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []
        self._steps = steps or []
        self._fail_step_updates = fail_step_updates

    async def create(self, entity, tenant_id, user_id, data, **kwargs):
        self.creates.append(
            {"entity": entity, "data": data, "data_copy": dict(data), "kwargs": kwargs}
        )
        return {"id": str(uuid4()), **data}

    async def update(self, entity, entity_id, tenant_id, user_id, data, **kwargs):
        self.updates.append(
            {"entity": entity, "id": entity_id, "data": dict(data), "kwargs": kwargs}
        )
        if entity == "orchestration_step" and isinstance(kwargs.get("expected"), dict):
            expected_status = kwargs["expected"].get("status")
            if self._fail_step_updates and set(expected_status or ()) == {
                "queued",
                "running",
            }:
                # Simulate a step that finished between the read and the write.
                raise LeaseLost()
        return {"id": str(entity_id), **data}

    async def list(self, entity, tenant_id, user_id, page, filters):
        return SimpleNamespace(items=list(self._steps))


def _principal() -> Principal:
    return Principal(user_id=uuid4(), tenant_id=uuid4(), role="member")


def _runner(settings, data_layer: RecordingDataLayer) -> OrchestrationRunner:
    return OrchestrationRunner(
        settings=settings,
        data_layer=data_layer,  # type: ignore[arg-type]
        video_service=SimpleNamespace(),  # type: ignore[arg-type]
    )


def _service(settings, data_layer: RecordingDataLayer) -> OrchestrationService:
    return OrchestrationService(
        settings=settings,
        data_layer=data_layer,  # type: ignore[arg-type]
        video_service=SimpleNamespace(),  # type: ignore[arg-type]
        runner=SimpleNamespace(),  # type: ignore[arg-type]
    )


async def test_runner_step_writes_require_owner_and_active_status(settings):
    data_layer = RecordingDataLayer()
    runner = _runner(settings, data_layer)
    step_id = uuid4()

    await runner._set_step(_principal(), step_id, {"status": "running"}, trace_id=None)

    call = data_layer.updates[-1]
    assert call["entity"] == "orchestration_step"
    expected = call["kwargs"]["expected"]
    assert expected["owner_id"] == settings.instance_id
    assert set(expected["status"]) == {"queued", "running"}


async def test_create_steps_records_owner(settings):
    data_layer = RecordingDataLayer()
    service = _service(settings, data_layer)

    await service._create_steps(
        _principal(), uuid4(), customer_count=2, visit_count=3, trace_id=None
    )

    assert len(data_layer.creates) == 2
    for call in data_layer.creates:
        assert call["data_copy"]["owner_id"] == settings.instance_id
        assert call["kwargs"]["allow_system_fields"] is True


async def test_cancel_does_not_clobber_step_that_finished_first(settings):
    step_id = str(uuid4())
    data_layer = RecordingDataLayer(
        steps=[{"id": step_id, "status": "running"}], fail_step_updates=True
    )
    service = _service(settings, data_layer)
    run_id = uuid4()
    task_id = uuid4()

    await service._mark_cancelled(
        _principal(),
        {
            "id": str(run_id),
            "agent_task_id": str(task_id),
            "result": {},
            "video_task_id": None,
        },
        trace_id=None,
    )

    step_updates = [call for call in data_layer.updates if call["entity"] == "orchestration_step"]
    assert len(step_updates) == 1
    expected = step_updates[0]["kwargs"]["expected"]
    assert set(expected["status"]) == {"queued", "running"}
    # The run and task terminal writes still happen after the step race.
    assert any(call["entity"] == "orchestration_run" for call in data_layer.updates)
    assert any(call["entity"] == "agent_task" for call in data_layer.updates)


async def test_cleanup_does_not_clobber_step_that_finished_first(settings):
    step_id = str(uuid4())
    data_layer = RecordingDataLayer(
        steps=[{"id": step_id, "status": "running"}], fail_step_updates=True
    )
    service = _service(settings, data_layer)
    run_id = uuid4()
    task_id = uuid4()

    await service._cleanup_failed_creation(
        _principal(),
        {"id": str(task_id)},
        {"id": str(run_id)},
        trace_id=None,
    )

    step_updates = [call for call in data_layer.updates if call["entity"] == "orchestration_step"]
    assert step_updates
    expected = step_updates[0]["kwargs"]["expected"]
    assert set(expected["status"]) == {"queued", "running"}
