from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app.core.auth import get_current_user
from backend.app.main import app


client = TestClient(app)


@pytest.fixture(autouse=True)
def authenticated_developer():
    user = SimpleNamespace(
        id=uuid4(),
        email="developer@example.com",
        role="developer",
        is_active=True,
    )

    app.dependency_overrides[get_current_user] = lambda: user

    yield

    app.dependency_overrides.pop(get_current_user, None)


def sample_activity():
    return {
        "id": str(uuid4()),
        "event_type": "project",
        "title": "Project created",
        "description": "Project 'demo-project' was created.",
        "status": "active",
        "project_name": "demo-project",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@pytest.mark.parametrize("role", ["viewer", "developer", "admin"])
def test_all_authenticated_roles_can_read_activity(role):
    user = SimpleNamespace(
        id=uuid4(),
        email=f"{role}@example.com",
        role=role,
        is_active=True,
    )

    app.dependency_overrides[get_current_user] = lambda: user

    try:
        with patch(
            "backend.app.api.activity.activity_service.get_recent_activities",
            new_callable=AsyncMock,
            return_value=[sample_activity()],
        ) as mock_service:
            response = client.get("/api/v1/activity")

        mock_service.assert_awaited_once()
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["event_type"] == "project"


def test_activity_requires_authentication():
    app.dependency_overrides.pop(get_current_user, None)

    response = client.get("/api/v1/activity")

    assert response.status_code == 401


def test_activity_respects_limit_parameter():
    with patch(
        "backend.app.api.activity.activity_service.get_recent_activities",
        new_callable=AsyncMock,
        return_value=[],
    ) as mock_service:
        response = client.get("/api/v1/activity?limit=5")

    assert response.status_code == 200
    assert mock_service.await_args.kwargs["limit"] == 5


def test_activity_rejects_invalid_limit():
    response = client.get("/api/v1/activity?limit=100")

    assert response.status_code == 422