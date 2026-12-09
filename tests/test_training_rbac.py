from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.core import security
from backend.app.db.session import get_session
from backend.app.main import app
from backend.app.api import training

from backend.app.services.dataset_service import DatasetNotFoundError
from backend.app.services.training_service import (
    ProjectNotFoundError,
    TrainingDatasetError,
)

client = TestClient(app)
dataset_id = uuid4()


def make_user(role: str):
    return SimpleNamespace(
        id=uuid4(),
        email=f"{role}@example.com",
        role=role,
        is_active=True,
    )


def make_training_job():
    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        dataset_id=None,
        workload="demo-classification",
        status="queued",
        celery_task_id=None,
        selected_model_name=None,
        selected_model_version=None,
        metrics=None,
        quality_gate_passed=None,
        selected_candidate=None,
        selected_model_id=None,
        error_message=None,
        created_at=datetime.now(timezone.utc),
        started_at=None,
        completed_at=None,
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


@pytest.mark.parametrize("role", ["developer", "admin"])
def test_authorized_roles_can_create_training_jobs(role, monkeypatch):
    user = make_user(role)
    job = make_training_job()

    create_mock = AsyncMock(return_value=job)
    monkeypatch.setattr(
        training.training_service,
        "create_training_job",
        create_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{job.project_id}/training-jobs",
            headers={"Authorization": f"Bearer {token}"},
            json={"workload": "demo-classification",
                   "dataset_id": str(dataset_id),},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    create_mock.assert_awaited_once()
    assert create_mock.await_args.kwargs["dataset_id"] == dataset_id


def test_viewer_cannot_create_training_jobs(monkeypatch):
    user = make_user("viewer")

    create_mock = AsyncMock()
    monkeypatch.setattr(
        training.training_service,
        "create_training_job",
        create_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/training-jobs",
            headers={"Authorization": f"Bearer {token}"},
            json={"workload": "demo-classification"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    create_mock.assert_not_awaited()


def test_training_job_creation_requires_authentication():
    response = client.post(
        f"/api/v1/projects/{uuid4()}/training-jobs",
        json={
            "workload": "demo-classification",
            "dataset_id": str(dataset_id),
        },
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_authenticated_roles_can_get_training_job(role, monkeypatch):
    user = make_user(role)
    job = make_training_job()

    get_mock = AsyncMock(return_value=job)
    monkeypatch.setattr(
        training.training_service.training_job_repository,
        "get_by_id",
        get_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            f"/api/v1/training-jobs/{job.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json()["id"] == str(job.id)
    get_mock.assert_awaited_once()


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_authenticated_roles_can_list_training_jobs(role, monkeypatch):
    user = make_user(role)

    list_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(
        training.training_service.training_job_repository,
        "list_by_project",
        list_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    project_id = uuid4()

    try:
        response = client.get(
            f"/api/v1/projects/{project_id}/training-jobs",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == []
    list_mock.assert_awaited_once()


def test_get_training_job_requires_authentication():
    response = client.get(
        f"/api/v1/training-jobs/{uuid4()}",
    )

    assert response.status_code == 401


def test_list_training_jobs_requires_authentication():
    response = client.get(
        f"/api/v1/projects/{uuid4()}/training-jobs",
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (DatasetNotFoundError("Dataset not found."), 404),
        (TrainingDatasetError("Dataset is not ready for training."), 400),
    ],
)
def test_training_api_maps_dataset_errors(
    error,
    expected_status,
    monkeypatch,
):
    user = make_user("developer")

    create_mock = AsyncMock(side_effect=error)
    monkeypatch.setattr(
        training.training_service,
        "create_training_job",
        create_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/training-jobs",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "workload": "demo-classification",
                "dataset_id": str(uuid4()),
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == expected_status
    create_mock.assert_awaited_once()
