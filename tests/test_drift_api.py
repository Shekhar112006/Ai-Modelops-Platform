from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.core import security
from backend.app.db.session import get_session
from backend.app.main import app
from backend.app.api import drift
from backend.app.services.dataset_service import DatasetNotFoundError
from backend.app.services.drift_service import (
    DriftDatasetError,
    DriftDetectionError,
    DriftIdempotencyConflictError,
    DriftProjectNotFoundError,
)


client = TestClient(app)


def make_user(role: str):
    return SimpleNamespace(
        id=uuid4(),
        email=f"{role}@example.com",
        role=role,
        is_active=True,
    )


def make_drift_event():
    now = datetime.now(timezone.utc)

    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        dataset_id=None,
        training_job_id=None,
        model_name="demo-classifier",
        model_version="v5",
        drift_detected=True,
        drifted_features=["feature_01"],
        report={
            "drift_detected": True,
            "drifted_features": ["feature_01"],
        },
        status="awaiting_dataset",
        error_message=None,
        created_at=now,
        updated_at=now,
    )


def override_session_for_user(user):
    async def override_session():
        result = SimpleNamespace(
            scalar_one_or_none=lambda: user,
        )

        session = SimpleNamespace(
            execute=AsyncMock(return_value=result),
        )

        yield session

    return override_session


def valid_payload():
    return {
        "samples": [
            [float(index)] * 10
            for index in range(20)
        ],
    }


@pytest.mark.parametrize("role", ["developer", "admin"])
def test_authorized_roles_can_create_drift_check(role, monkeypatch):
    user = make_user(role)
    event = make_drift_event()
    project_id = event.project_id

    detect_mock = AsyncMock(return_value=event)
    monkeypatch.setattr(
        drift.drift_service,
        "detect_drift",
        detect_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{project_id}/drift-checks",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": "drift-test-001",
            },
            json=valid_payload(),
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json()["id"] == str(event.id)
    assert response.json()["status"] == "awaiting_dataset"

    detect_mock.assert_awaited_once()
    assert detect_mock.await_args.kwargs["project_id"] == project_id
    assert detect_mock.await_args.kwargs["idempotency_key"] == "drift-test-001"


def test_viewer_cannot_create_drift_check(monkeypatch):
    user = make_user("viewer")

    detect_mock = AsyncMock()
    monkeypatch.setattr(
        drift.drift_service,
        "detect_drift",
        detect_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/drift-checks",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": "drift-test-002",
            },
            json=valid_payload(),
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    detect_mock.assert_not_awaited()


def test_drift_check_requires_authentication():
    response = client.post(
        f"/api/v1/projects/{uuid4()}/drift-checks",
        headers={"Idempotency-Key": "drift-test-003"},
        json=valid_payload(),
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (DriftProjectNotFoundError("Project not found."), 404),
        (DatasetNotFoundError("Dataset not found."), 404),
        (DriftDatasetError("Dataset is not ready."), 400),
        (DriftIdempotencyConflictError("Key conflict."), 409),
        (DriftDetectionError("Model server unavailable."), 503),
    ],
)
def test_drift_api_maps_service_errors(
    error,
    expected_status,
    monkeypatch,
):
    user = make_user("developer")

    detect_mock = AsyncMock(side_effect=error)
    monkeypatch.setattr(
        drift.drift_service,
        "detect_drift",
        detect_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/drift-checks",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": "drift-test-004",
            },
            json=valid_payload(),
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == expected_status
    detect_mock.assert_awaited_once()


def test_drift_check_requires_idempotency_key(monkeypatch):
    user = make_user("developer")

    detect_mock = AsyncMock()
    monkeypatch.setattr(
        drift.drift_service,
        "detect_drift",
        detect_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/drift-checks",
            headers={"Authorization": f"Bearer {token}"},
            json=valid_payload(),
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 422
    detect_mock.assert_not_awaited()


@pytest.mark.parametrize(
    "samples",
    [
        [[1.0] * 10 for _ in range(19)],
        [[1.0] * 9 for _ in range(20)],
    ],
)
def test_drift_check_rejects_invalid_samples(samples, monkeypatch):
    user = make_user("developer")

    detect_mock = AsyncMock()
    monkeypatch.setattr(
        drift.drift_service,
        "detect_drift",
        detect_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/drift-checks",
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": "drift-test-005",
            },
            json={"samples": samples},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 422
    detect_mock.assert_not_awaited()


def make_training_job():
    now = datetime.now(timezone.utc)

    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        dataset_id=uuid4(),
        workload="drift-retraining",
        status="queued",
        celery_task_id="celery-task-123",
        selected_model_name=None,
        selected_model_version=None,
        metrics=None,
        quality_gate_passed=None,
        selected_candidate=None,
        selected_model_id=None,
        error_message=None,
        created_at=now,
        started_at=None,
        completed_at=None,
    )


def test_developer_can_queue_drift_retraining(monkeypatch):
    user = make_user("developer")
    job = make_training_job()
    event_id = uuid4()

    queue_mock = AsyncMock(return_value=job)
    monkeypatch.setattr(
        drift.drift_retraining_service,
        "queue_retraining",
        queue_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/drift-checks/{event_id}/retrain",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 202
    assert response.json()["id"] == str(job.id)
    assert response.json()["status"] == "queued"
    assert response.json()["celery_task_id"] == "celery-task-123"

    queue_mock.assert_awaited_once()
    assert queue_mock.await_args.kwargs["drift_event_id"] == event_id


def test_viewer_cannot_queue_drift_retraining(monkeypatch):
    user = make_user("viewer")

    queue_mock = AsyncMock()
    monkeypatch.setattr(
        drift.drift_retraining_service,
        "queue_retraining",
        queue_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/drift-checks/{uuid4()}/retrain",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    queue_mock.assert_not_awaited()


def test_drift_retraining_requires_authentication():
    response = client.post(
        f"/api/v1/drift-checks/{uuid4()}/retrain",
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (
            __import__(
                "backend.app.services.drift_retraining_service",
                fromlist=["DriftEventNotFoundError"],
            ).DriftEventNotFoundError("Drift event not found."),
            404,
        ),
        (
            __import__(
                "backend.app.services.drift_retraining_service",
                fromlist=["DriftRetrainingEligibilityError"],
            ).DriftRetrainingEligibilityError("Dataset is required."),
            409,
        ),
        (
            __import__(
                "backend.app.services.drift_retraining_service",
                fromlist=["DriftRetrainingDispatchError"],
            ).DriftRetrainingDispatchError("Celery dispatch failed."),
            503,
        ),
        (
            DatasetNotFoundError("Dataset not found."),
            404,
        ),
    ],
)
def test_drift_retraining_api_maps_service_errors(
    error,
    expected_status,
    monkeypatch,
):
    user = make_user("developer")

    queue_mock = AsyncMock(side_effect=error)
    monkeypatch.setattr(
        drift.drift_retraining_service,
        "queue_retraining",
        queue_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/drift-checks/{uuid4()}/retrain",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == expected_status
    queue_mock.assert_awaited_once()
