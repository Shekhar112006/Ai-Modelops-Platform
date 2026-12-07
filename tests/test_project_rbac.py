from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock
from unittest.mock import AsyncMock, Mock
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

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


def override_session_for_user(user):
    async def override_session():
        result = SimpleNamespace(
            scalar_one_or_none=lambda: user,
            scalars=lambda: SimpleNamespace(all=lambda: []),
        )

        async def refresh(project):
            now = datetime.now(timezone.utc)
            project.id = uuid4()
            project.status = "active"
            project.created_at = now
            project.updated_at = now

        session = SimpleNamespace(
            execute=AsyncMock(return_value=result),
            add=Mock(),
            flush=AsyncMock(),
            refresh=refresh,
            commit=AsyncMock(),
            rollback=AsyncMock(),
        )

        yield session

    return override_session


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_authenticated_roles_can_list_projects(role):
    user = make_user(role)
    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == []


def test_viewer_cannot_create_projects():
    user = make_user("viewer")
    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": f"rbac-{uuid4().hex[:8]}",
                "description": "RBAC test",
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403


def test_project_creation_requires_authentication():
    response = client.post(
        "/api/v1/projects",
        json={
            "name": f"rbac-{uuid4().hex[:8]}",
            "description": "Unauthenticated test",
        },
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"

@pytest.mark.parametrize("role", ["developer", "admin"])
def test_authorized_roles_can_create_projects(role):
    user = make_user(role)
    app.dependency_overrides[get_session] = override_session_for_user(user)
    token = security.create_access_token(user.id, user.role)

    try:
        response = client.post(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": f"rbac-{uuid4().hex[:8]}",
                "description": "RBAC test",
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 201
    assert response.json()["status"] == "active"
