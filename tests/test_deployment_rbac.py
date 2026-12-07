from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.api import deployment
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


def make_deployment():
    now = datetime.now(timezone.utc)

    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        model_name="demo-classifier",
        model_version="5",
        environment="staging",
        status="created",
        traffic_percentage=0,
        model_endpoint=None,
        created_at=now,
        updated_at=now,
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
def test_authorized_roles_can_create_deployments(role, monkeypatch):
    user = make_user(role)
    deployment_record = make_deployment()

    create_mock = AsyncMock(return_value=deployment_record)
    monkeypatch.setattr(
        deployment.deployment_service,
        "create_deployment",
        create_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{deployment_record.project_id}/deployments",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "model_name": "demo-classifier",
                "model_version": "5",
                "environment": "staging",
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 201
    assert response.json()["id"] == str(deployment_record.id)
    create_mock.assert_awaited_once()


def test_viewer_cannot_create_deployments(monkeypatch):
    user = make_user("viewer")

    create_mock = AsyncMock()
    monkeypatch.setattr(
        deployment.deployment_service,
        "create_deployment",
        create_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            f"/api/v1/projects/{uuid4()}/deployments",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "model_name": "demo-classifier",
                "model_version": "5",
                "environment": "staging",
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    create_mock.assert_not_awaited()


def test_deployment_creation_requires_authentication():
    response = client.post(
        f"/api/v1/projects/{uuid4()}/deployments",
        json={
            "model_name": "demo-classifier",
            "model_version": "5",
            "environment": "staging",
        },
    )

    assert response.status_code == 401


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_authenticated_roles_can_get_deployment(role, monkeypatch):
    user = make_user(role)
    deployment_record = make_deployment()

    get_mock = AsyncMock(return_value=deployment_record)
    monkeypatch.setattr(
        deployment.deployment_service,
        "get_deployment",
        get_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            f"/api/v1/deployments/{deployment_record.id}",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json()["id"] == str(deployment_record.id)
    get_mock.assert_awaited_once()


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_authenticated_roles_can_list_deployments(role, monkeypatch):
    user = make_user(role)

    list_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(
        deployment.deployment_service,
        "list_project_deployments",
        list_mock,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    project_id = uuid4()

    try:
        response = client.get(
            f"/api/v1/projects/{project_id}/deployments",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == []
    list_mock.assert_awaited_once()


def test_get_deployment_requires_authentication():
    response = client.get(f"/api/v1/deployments/{uuid4()}")

    assert response.status_code == 401


def test_list_deployments_requires_authentication():
    response = client.get(f"/api/v1/projects/{uuid4()}/deployments")

    assert response.status_code == 401
