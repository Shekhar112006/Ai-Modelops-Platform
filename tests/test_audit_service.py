from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from backend.app.models.audit_log import AuditLog
from backend.app.services.audit_service import AuditService


@pytest.mark.asyncio
async def test_record_event_adds_and_flushes_audit_log() -> None:
    session = SimpleNamespace(
        add=Mock(),
        flush=AsyncMock(),
        commit=AsyncMock(),
    )
    actor_id = uuid4()

    event = await AuditService().record_event(
        session,
        action="deployment.create",
        outcome="success",
        actor_id=actor_id,
        actor_email="developer@example.com",
        resource_type="deployment",
        resource_id="deployment-123",
        details={"environment": "staging", "model_version": 5},
        ip_address="127.0.0.1",
    )

    assert isinstance(event, AuditLog)
    assert event.actor_id == actor_id
    assert event.actor_email == "developer@example.com"
    assert event.action == "deployment.create"
    assert event.outcome == "success"
    assert event.details == {
        "environment": "staging",
        "model_version": 5,
    }

    session.add.assert_called_once_with(event)
    session.flush.assert_awaited_once()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_event_rejects_invalid_outcome() -> None:
    session = SimpleNamespace(
        add=Mock(),
        flush=AsyncMock(),
    )

    with pytest.raises(ValueError, match="outcome"):
        await AuditService().record_event(
            session,
            action="auth.login",
            outcome="unknown",
        )

    session.add.assert_not_called()
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_event_rejects_sensitive_detail_keys() -> None:
    session = SimpleNamespace(
        add=Mock(),
        flush=AsyncMock(),
    )

    with pytest.raises(ValueError, match="Unsupported audit detail fields"):
        await AuditService().record_event(
            session,
            action="auth.login",
            outcome="failure",
            details={"password": "DoNotStoreThisPassword"},
        )

    session.add.assert_not_called()
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_event_rejects_nested_details() -> None:
    session = SimpleNamespace(
        add=Mock(),
        flush=AsyncMock(),
    )

    with pytest.raises(ValueError, match="simple JSON value"):
        await AuditService().record_event(
            session,
            action="deployment.create",
            outcome="success",
            details={"reason": {"internal": "value"}},
        )

    session.add.assert_not_called()
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_record_event_rejects_non_finite_numbers() -> None:
    session = SimpleNamespace(
        add=Mock(),
        flush=AsyncMock(),
    )

    with pytest.raises(ValueError, match="finite number"):
        await AuditService().record_event(
            session,
            action="drift.detect",
            outcome="success",
            details={"count": float("nan")},
        )

    session.add.assert_not_called()
    session.flush.assert_not_awaited()
