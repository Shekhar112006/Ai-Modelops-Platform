from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.core.auth import get_current_user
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


def sample_audit_log():
    return SimpleNamespace(
        id=uuid4(),
        actor_id=uuid4(),
        actor_email="admin@example.com",
        action="auth.login",
        resource_type="user",
        resource_id="user-123",
        outcome="success",
        details={"reason": "login_success"},
        ip_address="127.0.0.1",
        created_at=datetime.now(timezone.utc),
    )


def setup_dependencies(role: str):
    user = make_user(role)
    record = sample_audit_log()

    result = SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: [record])
    )

    session = SimpleNamespace(
        execute=AsyncMock(return_value=result)
    )

    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_session] = lambda: session

    return session, record


def clear_dependencies():
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_session, None)


def test_admin_can_read_audit_logs():
    session, record = setup_dependencies("admin")

    try:
        response = client.get("/api/v1/audit-logs")
    finally:
        clear_dependencies()

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["action"] == "auth.login"
    assert response.json()[0]["outcome"] == "success"
    session.execute.assert_awaited_once()


@pytest.mark.parametrize("role", ["viewer", "developer"])
def test_non_admin_cannot_read_audit_logs(role):
    setup_dependencies(role)

    try:
        response = client.get("/api/v1/audit-logs")
    finally:
        clear_dependencies()

    assert response.status_code == 403


def test_audit_logs_require_authentication():
    clear_dependencies()

    response = client.get("/api/v1/audit-logs")

    assert response.status_code == 401


def test_audit_logs_respect_pagination():
    session, _ = setup_dependencies("admin")

    try:
        response = client.get(
            "/api/v1/audit-logs?limit=10&offset=20"
        )
    finally:
        clear_dependencies()

    assert response.status_code == 200
    session.execute.assert_awaited_once()

    statement = session.execute.await_args.args[0]
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))

    assert "LIMIT 10" in compiled
    assert "OFFSET 20" in compiled


@pytest.mark.parametrize(
    "query",
    [
        "?limit=0",
        "?limit=101",
        "?offset=-1",
    ],
)
def test_audit_logs_reject_invalid_pagination(query):
    setup_dependencies("admin")

    try:
        response = client.get(f"/api/v1/audit-logs{query}")
    finally:
        clear_dependencies()

    assert response.status_code == 422