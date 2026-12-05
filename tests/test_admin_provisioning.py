from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from backend.scripts import create_admin


class FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class FakeSession:
    def __init__(self, user_count: int):
        self.scalar = AsyncMock(return_value=user_count)
        self.execute = AsyncMock()
        self.flush = AsyncMock()
        self.add = Mock()
        self.user_count = user_count

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def begin(self):
        return FakeTransaction()


def configure_inputs(monkeypatch, email, password, confirmation):
    monkeypatch.setattr("builtins.input", lambda _: email)

    passwords = iter([password, confirmation])
    monkeypatch.setattr(
        create_admin.getpass,
        "getpass",
        lambda _: next(passwords),
    )


@pytest.mark.asyncio
async def test_rejects_invalid_email(monkeypatch):
    configure_inputs(
        monkeypatch,
        "admin@",
        "SecureAdminPassword123!",
        "SecureAdminPassword123!",
    )

    factory = Mock()
    monkeypatch.setattr(create_admin, "AsyncSessionFactory", factory)

    with pytest.raises(ValueError, match="valid email"):
        await create_admin.create_admin()

    factory.assert_not_called()


@pytest.mark.asyncio
async def test_rejects_mismatched_passwords(monkeypatch):
    configure_inputs(
        monkeypatch,
        "admin@example.com",
        "SecureAdminPassword123!",
        "DifferentPassword123!",
    )

    factory = Mock()
    monkeypatch.setattr(create_admin, "AsyncSessionFactory", factory)

    with pytest.raises(ValueError, match="Passwords do not match"):
        await create_admin.create_admin()

    factory.assert_not_called()


@pytest.mark.asyncio
async def test_rejects_provisioning_when_users_exist(monkeypatch):
    configure_inputs(
        monkeypatch,
        "admin@example.com",
        "SecureAdminPassword123!",
        "SecureAdminPassword123!",
    )

    session = FakeSession(user_count=1)
    monkeypatch.setattr(
        create_admin,
        "AsyncSessionFactory",
        lambda: session,
    )

    with pytest.raises(RuntimeError, match="users table is not empty"):
        await create_admin.create_admin()

    session.add.assert_not_called()


@pytest.mark.asyncio
async def test_creates_admin_when_users_table_is_empty(monkeypatch):
    configure_inputs(
        monkeypatch,
        "admin@example.com",
        "SecureAdminPassword123!",
        "SecureAdminPassword123!",
    )

    session = FakeSession(user_count=0)
    monkeypatch.setattr(
        create_admin,
        "AsyncSessionFactory",
        lambda: session,
    )

    await create_admin.create_admin()

    session.add.assert_called_once()
    created_user = session.add.call_args.args[0]

    assert created_user.email == "admin@example.com"
    assert created_user.role == "admin"
    assert created_user.is_active is True
    assert created_user.password_hash != "SecureAdminPassword123!"
    assert create_admin.hash_password(
        "SecureAdminPassword123!"
    ) != created_user.password_hash
    session.flush.assert_awaited_once()
