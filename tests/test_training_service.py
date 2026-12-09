from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock, Mock

import pytest

import backend.app.services.training_service as training_module
from backend.app.services.dataset_service import DatasetNotFoundError
from backend.app.services.training_service import (
    TrainingDatasetError,
    TrainingService,
)


@pytest.fixture
def training_setup(monkeypatch):
    project_id = uuid4()
    dataset_id = uuid4()

    project_repository = SimpleNamespace(
        get_by_id=AsyncMock(return_value=SimpleNamespace(id=project_id))
    )

    job_repository = SimpleNamespace(
        create=AsyncMock(),
        set_task_id=AsyncMock(),
    )

    dataset_service = SimpleNamespace(
        get_dataset=AsyncMock()
    )

    session = SimpleNamespace(
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    delay_mock = Mock(return_value=SimpleNamespace(id="task-123"))
    monkeypatch.setattr(
        training_module.run_training_job,
        "delay",
        delay_mock,
    )

    service = TrainingService(
        project_repository=project_repository,
        training_job_repository=job_repository,
        dataset_service=dataset_service,
    )

    return SimpleNamespace(
        service=service,
        session=session,
        project_id=project_id,
        dataset_id=dataset_id,
        project_repository=project_repository,
        job_repository=job_repository,
        dataset_service=dataset_service,
        delay_mock=delay_mock,
    )


@pytest.mark.asyncio
async def test_valid_dataset_is_attached_to_training_job(training_setup):
    setup = training_setup

    setup.dataset_service.get_dataset.return_value = SimpleNamespace(
        id=setup.dataset_id,
        project_id=setup.project_id,
        status="ready",
    )

    async def create_job(session, job):
        job.id = uuid4()
        return job

    setup.job_repository.create.side_effect = create_job

    job = await setup.service.create_training_job(
        session=setup.session,
        project_id=setup.project_id,
        workload="demo-classification",
        dataset_id=setup.dataset_id,
    )

    assert job.dataset_id == setup.dataset_id
    assert job.status == "queued"
    setup.job_repository.create.assert_awaited_once()
    setup.delay_mock.assert_called_once()
    setup.job_repository.set_task_id.assert_awaited_once()


@pytest.mark.asyncio
async def test_missing_dataset_does_not_create_or_dispatch_job(training_setup):
    setup = training_setup
    setup.dataset_service.get_dataset.side_effect = DatasetNotFoundError(
        "Dataset not found."
    )

    with pytest.raises(DatasetNotFoundError):
        await setup.service.create_training_job(
            session=setup.session,
            project_id=setup.project_id,
            workload="demo-classification",
            dataset_id=setup.dataset_id,
        )

    setup.job_repository.create.assert_not_awaited()
    setup.delay_mock.assert_not_called()


@pytest.mark.asyncio
async def test_dataset_from_another_project_is_rejected(training_setup):
    setup = training_setup
    setup.dataset_service.get_dataset.return_value = SimpleNamespace(
        id=setup.dataset_id,
        project_id=uuid4(),
        status="ready",
    )

    with pytest.raises(TrainingDatasetError, match="does not belong"):
        await setup.service.create_training_job(
            session=setup.session,
            project_id=setup.project_id,
            workload="demo-classification",
            dataset_id=setup.dataset_id,
        )

    setup.job_repository.create.assert_not_awaited()
    setup.delay_mock.assert_not_called()


@pytest.mark.asyncio
async def test_non_ready_dataset_is_rejected(training_setup):
    setup = training_setup
    setup.dataset_service.get_dataset.return_value = SimpleNamespace(
        id=setup.dataset_id,
        project_id=setup.project_id,
        status="processing",
    )

    with pytest.raises(TrainingDatasetError, match="not ready"):
        await setup.service.create_training_job(
            session=setup.session,
            project_id=setup.project_id,
            workload="demo-classification",
            dataset_id=setup.dataset_id,
        )

    setup.job_repository.create.assert_not_awaited()
    setup.delay_mock.assert_not_called()
