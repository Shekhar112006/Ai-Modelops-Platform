from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest

import backend.app.services.drift_service as drift_module
from backend.app.services.dataset_service import DatasetNotFoundError
from backend.app.services.drift_service import (
    DriftDatasetError,
    DriftDetectionError,
    DriftIdempotencyConflictError,
    DriftProjectNotFoundError,
    DriftService,
)


def make_report(drift_detected=True):
    return {
        "model_name": "demo-classifier",
        "model_version": "5",
        "drift_detected": drift_detected,
        "reference_samples": 5000,
        "current_samples": 100,
        "features_checked": 10,
        "drifted_feature_count": 1 if drift_detected else 0,
        "drifted_features": ["feature_01"] if drift_detected else [],
        "significance_level": 0.05,
        "feature_results": {},
    }


@pytest.fixture
def drift_setup(monkeypatch):
    project_id = uuid4()
    dataset_id = uuid4()

    project_repository = SimpleNamespace(
        get_by_id=AsyncMock(
            return_value=SimpleNamespace(id=project_id)
        )
    )

    dataset_service = SimpleNamespace(
        get_dataset=AsyncMock(
            return_value=SimpleNamespace(
                id=dataset_id,
                project_id=project_id,
                status="ready",
            )
        )
    )

    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalar_one_or_none=lambda: None
            )
        ),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
        rollback=AsyncMock(),
    )

    response = SimpleNamespace(
        raise_for_status=Mock(),
        json=Mock(return_value=make_report()),
    )

    class FakeAsyncClient:
        def __init__(self):
            self.post = AsyncMock(return_value=response)

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

    client = FakeAsyncClient()

    monkeypatch.setattr(
        drift_module.httpx,
        "AsyncClient",
        lambda **kwargs: client,
    )



    service = DriftService(
        project_repository=project_repository,
        dataset_service=dataset_service,
    )

    return SimpleNamespace(
        service=service,
        session=session,
        project_id=project_id,
        dataset_id=dataset_id,
        project_repository=project_repository,
        dataset_service=dataset_service,
        client=client,
        response=response,
    )


@pytest.mark.asyncio
async def test_detected_drift_is_persisted(drift_setup):
    setup = drift_setup

    event = await setup.service.detect_drift(
        session=setup.session,
        project_id=setup.project_id,
        samples=[[0.1] * 10 for _ in range(20)],
        idempotency_key="drift-test-001",
        dataset_id=setup.dataset_id,
    )

    assert event.drift_detected is True
    assert event.status == "detected"
    assert event.model_name == "demo-classifier"
    assert event.dataset_id == setup.dataset_id
    assert event.drifted_features == ["feature_01"]

    setup.session.add.assert_called_once_with(event)
    setup.session.commit.assert_awaited_once()
    setup.session.refresh.assert_awaited_once_with(event)
    setup.client.post.assert_awaited_once()


@pytest.mark.asyncio
async def test_no_drift_is_persisted_as_completed(drift_setup):
    setup = drift_setup
    setup.response.json.return_value = make_report(False)

    event = await setup.service.detect_drift(
        session=setup.session,
        project_id=setup.project_id,
        samples=[[0.1] * 10 for _ in range(20)],
        idempotency_key="drift-test-002",
    )

    assert event.drift_detected is False
    assert event.status == "completed"
    assert event.drifted_features == []


@pytest.mark.asyncio
async def test_detected_drift_without_dataset_awaits_dataset(drift_setup):
    setup = drift_setup

    event = await setup.service.detect_drift(
        session=setup.session,
        project_id=setup.project_id,
        samples=[[0.1] * 10 for _ in range(20)],
        idempotency_key="drift-test-003",
    )

    assert event.drift_detected is True
    assert event.status == "awaiting_dataset"
    assert event.dataset_id is None


@pytest.mark.asyncio
async def test_existing_idempotency_key_returns_existing_event(drift_setup):
    setup = drift_setup

    existing = SimpleNamespace(
        project_id=setup.project_id,
        status="detected",
    )

    setup.session.execute.return_value = SimpleNamespace(
        scalar_one_or_none=lambda: existing
    )

    result = await setup.service.detect_drift(
        session=setup.session,
        project_id=setup.project_id,
        samples=[[0.1] * 10 for _ in range(20)],
        idempotency_key="drift-existing",
    )

    assert result is existing
    setup.client.post.assert_not_awaited()
    setup.session.add.assert_not_called()


@pytest.mark.asyncio
async def test_idempotency_key_from_another_project_is_rejected(drift_setup):
    setup = drift_setup

    existing = SimpleNamespace(project_id=uuid4())

    setup.session.execute.return_value = SimpleNamespace(
        scalar_one_or_none=lambda: existing
    )

    with pytest.raises(DriftIdempotencyConflictError):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-conflict",
        )

    setup.client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_project_is_rejected(drift_setup):
    setup = drift_setup
    setup.project_repository.get_by_id.return_value = None

    with pytest.raises(DriftProjectNotFoundError):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-no-project",
        )

    setup.client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_dataset_from_another_project_is_rejected(drift_setup):
    setup = drift_setup
    setup.dataset_service.get_dataset.return_value.project_id = uuid4()

    with pytest.raises(DriftDatasetError, match="does not belong"):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-foreign-dataset",
            dataset_id=setup.dataset_id,
        )

    setup.client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_non_ready_dataset_is_rejected(drift_setup):
    setup = drift_setup
    setup.dataset_service.get_dataset.return_value.status = "failed"

    with pytest.raises(DriftDatasetError, match="not ready"):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-invalid-dataset",
            dataset_id=setup.dataset_id,
        )

    setup.client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_dataset_is_rejected(drift_setup):
    setup = drift_setup
    setup.dataset_service.get_dataset.side_effect = DatasetNotFoundError(
        "Dataset not found."
    )

    with pytest.raises(DatasetNotFoundError):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-missing-dataset",
            dataset_id=setup.dataset_id,
        )

    setup.client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_model_server_http_failure_is_handled(drift_setup):
    setup = drift_setup
    setup.client.post.side_effect = httpx.ConnectError(
        "Model server unavailable."
    )

    with pytest.raises(DriftDetectionError):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-server-failure",
        )

    setup.session.add.assert_not_called()
    setup.session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_json_response_is_handled(drift_setup):
    setup = drift_setup
    setup.response.json.side_effect = ValueError("Invalid JSON")

    with pytest.raises(DriftDetectionError):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-invalid-json",
        )

    setup.session.add.assert_not_called()
    setup.session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_incomplete_response_is_rejected(drift_setup):
    setup = drift_setup
    report = make_report()
    report.pop("model_version")
    setup.response.json.return_value = report

    with pytest.raises(DriftDetectionError):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-incomplete-response",
        )

    setup.session.add.assert_not_called()
    setup.session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_response_field_type_is_rejected(drift_setup):
    setup = drift_setup
    report = make_report()
    report["drift_detected"] = "false"
    setup.response.json.return_value = report

    with pytest.raises(DriftDetectionError):
        await setup.service.detect_drift(
            session=setup.session,
            project_id=setup.project_id,
            samples=[[0.1] * 10 for _ in range(20)],
            idempotency_key="drift-invalid-response-type",
        )

    setup.session.add.assert_not_called()
    setup.session.commit.assert_not_awaited()
