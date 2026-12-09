from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

import backend.app.services.drift_retraining_service as module
from backend.app.services.drift_retraining_service import (
    DriftEventNotFoundError,
    DriftRetrainingDispatchError,
    DriftRetrainingEligibilityError,
    DriftRetrainingService,
)


@pytest.fixture
def setup(monkeypatch):
    project_id = uuid4()
    dataset_id = uuid4()
    event_id = uuid4()

    event = SimpleNamespace(
        id=event_id,
        project_id=project_id,
        dataset_id=dataset_id,
        training_job_id=None,
        drift_detected=True,
        status="detected",
        error_message=None,
    )

    dataset = SimpleNamespace(
        id=dataset_id,
        project_id=project_id,
        status="ready",
    )

    job_repository = SimpleNamespace(
        create=AsyncMock(),
        get_by_id=AsyncMock(),
        set_task_id=AsyncMock(),
    )

    dataset_service = SimpleNamespace(
        get_dataset=AsyncMock(return_value=dataset),
    )

    result = SimpleNamespace(
        scalar_one_or_none=Mock(return_value=event),
    )

    session = SimpleNamespace(
        execute=AsyncMock(return_value=result),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        refresh=AsyncMock(),
    )

    async def create_job(db_session, job):
        job.id = uuid4()
        return job

    job_repository.create.side_effect = create_job

    delay = Mock(return_value=SimpleNamespace(id="task-123"))
    monkeypatch.setattr(module.run_training_job, "delay", delay)

    service = DriftRetrainingService(
        training_job_repository=job_repository,
        dataset_service=dataset_service,
    )

    return SimpleNamespace(
        service=service,
        event=event,
        dataset=dataset,
        session=session,
        result=result,
        job_repository=job_repository,
        dataset_service=dataset_service,
        delay=delay,
        project_id=project_id,
        dataset_id=dataset_id,
        event_id=event_id,
    )


@pytest.mark.asyncio
async def test_successful_retraining_creates_and_dispatches_job(setup):
    result = await setup.service.queue_retraining(
        setup.session,
        setup.event_id,
    )

    assert result.status == "queued"
    assert result.workload == "drift-retraining"
    assert result.dataset_id == setup.dataset_id
    assert result.celery_task_id == "task-123"

    assert setup.event.status == "queued"
    assert setup.event.training_job_id == result.id

    setup.job_repository.create.assert_awaited_once()
    setup.delay.assert_called_once_with(str(result.id))
    setup.job_repository.set_task_id.assert_awaited_once()
    assert setup.session.commit.await_count == 2


@pytest.mark.asyncio
async def test_existing_training_job_is_returned_without_dispatch(setup):
    existing_job = SimpleNamespace(id=uuid4(), status="running")
    setup.event.training_job_id = existing_job.id
    setup.job_repository.get_by_id.return_value = existing_job

    result = await setup.service.queue_retraining(
        setup.session,
        setup.event_id,
    )

    assert result is existing_job
    setup.job_repository.create.assert_not_awaited()
    setup.delay.assert_not_called()


@pytest.mark.asyncio
async def test_missing_drift_event_is_rejected(setup):
    setup.result.scalar_one_or_none.return_value = None

    with pytest.raises(DriftEventNotFoundError):
        await setup.service.queue_retraining(
            setup.session,
            setup.event_id,
        )

    setup.session.rollback.assert_awaited_once()
    setup.job_repository.create.assert_not_awaited()
    setup.delay.assert_not_called()


@pytest.mark.asyncio
async def test_event_without_detected_drift_is_rejected(setup):
    setup.event.drift_detected = False

    with pytest.raises(DriftRetrainingEligibilityError):
        await setup.service.queue_retraining(
            setup.session,
            setup.event_id,
        )

    setup.session.rollback.assert_awaited_once()
    setup.job_repository.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_event_without_dataset_is_rejected(setup):
    setup.event.dataset_id = None

    with pytest.raises(
        DriftRetrainingEligibilityError,
        match="dataset is required",
    ):
        await setup.service.queue_retraining(
            setup.session,
            setup.event_id,
        )

    setup.dataset_service.get_dataset.assert_not_awaited()
    setup.job_repository.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_dataset_from_another_project_is_rejected(setup):
    setup.dataset.project_id = uuid4()

    with pytest.raises(
        DriftRetrainingEligibilityError,
        match="does not belong",
    ):
        await setup.service.queue_retraining(
            setup.session,
            setup.event_id,
        )

    setup.job_repository.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_dataset_not_ready_is_rejected(setup):
    setup.dataset.status = "failed"

    with pytest.raises(
        DriftRetrainingEligibilityError,
        match="not ready",
    ):
        await setup.service.queue_retraining(
            setup.session,
            setup.event_id,
        )

    setup.job_repository.create.assert_not_awaited()


@pytest.mark.asyncio
async def test_dispatch_failure_marks_job_and_event_failed(setup):
    setup.delay.side_effect = RuntimeError("Broker unavailable")

    with pytest.raises(DriftRetrainingDispatchError):
        await setup.service.queue_retraining(
            setup.session,
            setup.event_id,
        )

    assert setup.event.status == "failed"
    assert "Broker unavailable" in setup.event.error_message
    assert setup.session.commit.await_count == 2


@pytest.mark.asyncio
async def test_event_with_missing_linked_job_is_rejected(setup):
    setup.event.training_job_id = uuid4()
    setup.job_repository.get_by_id.return_value = None

    with pytest.raises(
        DriftRetrainingEligibilityError,
        match="missing training job",
    ):
        await setup.service.queue_retraining(
            setup.session,
            setup.event_id,
        )

    setup.job_repository.create.assert_not_awaited()
    setup.delay.assert_not_called()
