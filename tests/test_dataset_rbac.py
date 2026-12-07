from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.api import datasets
from backend.app.core import security
from backend.app.db.session import get_session
from backend.app.main import app


client = TestClient(app)


def make_user(role: str):
    return SimpleNamespace(
        id=uuid4(),
        email=f"{role}@example.com",
        role=role,
        is_active=True,
    )


def make_dataset():
    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        name="RBAC test dataset",
        original_filename="test.csv",
        content_type="text/csv",
        file_size_bytes=128,
        row_count=10,
        column_count=2,
        columns=["feature_1", "feature_2"],
        sha256="a" * 64,
        status="validated",
        created_at=datetime.now(timezone.utc),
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
def test_authorized_roles_can_upload_datasets(role, monkeypatch):
    user = make_user(role)
    dataset = make_dataset()

    upload_mock = AsyncMock(return_value=dataset)
    monkeypatch.setattr(
        datasets.dataset_service,
        "upload_dataset",
        upload_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{dataset.project_id}/datasets",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("test.csv", "feature_1,feature_2\n1,2\n", "text/csv")},
            data={"name": dataset.name},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 201
    assert response.json()["id"] == str(dataset.id)
    upload_mock.assert_awaited_once()


def test_viewer_cannot_upload_datasets(monkeypatch):
    user = make_user("viewer")

    upload_mock = AsyncMock()
    monkeypatch.setattr(
        datasets.dataset_service,
        "upload_dataset",
        upload_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/datasets",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("test.csv", "a,b\n1,2\n", "text/csv")},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    upload_mock.assert_not_awaited()


def test_dataset_upload_requires_authentication():
    response = client.post(
        f"/api/v1/projects/{uuid4()}/datasets",
        files={"file": ("test.csv", "a,b\n1,2\n", "text/csv")},
    )

    assert response.status_code == 401


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_roles_can_list_project_datasets(role, monkeypatch):
    user = make_user(role)

    list_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(
        datasets.dataset_service,
        "list_project_datasets",
        list_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    project_id = uuid4()

    try:
        response = client.get(
            f"/api/v1/projects/{project_id}/datasets",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == []
    list_mock.assert_awaited_once()


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_roles_can_list_all_datasets(role, monkeypatch):
    user = make_user(role)

    list_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(
        datasets.dataset_service,
        "list_datasets",
        list_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            "/api/v1/datasets",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == []
    list_mock.assert_awaited_once()


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_roles_can_get_dataset(role, monkeypatch):
    user = make_user(role)
    dataset = make_dataset()

    get_mock = AsyncMock(return_value=dataset)
    monkeypatch.setattr(
        datasets.dataset_service,
        "get_dataset",
        get_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            f"/api/v1/datasets/{dataset.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json()["id"] == str(dataset.id)
    get_mock.assert_awaited_once()


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_roles_can_preview_dataset(role, monkeypatch):
    user = make_user(role)
    dataset = make_dataset()

    preview_mock = AsyncMock(
        return_value=(dataset, [{"feature_1": "1", "feature_2": "2"}])
    )
    monkeypatch.setattr(
        datasets.dataset_service,
        "preview_dataset",
        preview_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            f"/api/v1/datasets/{dataset.id}/preview",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json()["dataset_id"] == str(dataset.id)
    preview_mock.assert_awaited_once()


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_roles_can_validate_dataset(role, monkeypatch):
    user = make_user(role)
    dataset_id = uuid4()

    report = {
        "dataset_id": dataset_id,
        "name": "RBAC test dataset",
        "is_valid": True,
        "summary": {
            "total_rows": 10,
            "total_columns": 2,
            "missing_cells": 0,
            "duplicate_rows": 0,
        },
        "columns": [],
        "issues": [],
    }

    validate_mock = AsyncMock(return_value=report)
    monkeypatch.setattr(
        datasets.dataset_service,
        "validate_dataset",
        validate_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            f"/api/v1/datasets/{dataset_id}/validate",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json()["dataset_id"] == str(dataset_id)
    validate_mock.assert_awaited_once()


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/datasets",
        f"/api/v1/datasets/{uuid4()}",
        f"/api/v1/datasets/{uuid4()}/preview",
        f"/api/v1/datasets/{uuid4()}/validate",
        f"/api/v1/projects/{uuid4()}/datasets",
    ],
)
def test_dataset_read_routes_require_authentication(path):
    response = client.get(path)

    assert response.status_code == 401
