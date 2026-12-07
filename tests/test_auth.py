from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import AsyncMock, Mock

import jwt
import pytest

from backend.app.core import security
from backend.app.core.config import settings


def test_password_hash_and_verify() -> None:
    password = "SecureTestPassword123!"
    hashed = security.hash_password(password)

    assert hashed != password
    assert security.verify_password(password, hashed)
    assert not security.verify_password("WrongPassword123!", hashed)


def test_password_rejects_short_input() -> None:
    with pytest.raises(ValueError):
        security.hash_password("short")


def test_access_token_contains_expected_claims() -> None:
    user_id = uuid4()

    token = security.create_access_token(user_id, "developer")
    payload = security.decode_access_token(token)

    assert payload["sub"] == str(user_id)
    assert payload["role"] == "developer"
    assert "iat" in payload
    assert "exp" in payload


def test_access_token_rejects_invalid_role() -> None:
    with pytest.raises(ValueError):
        security.create_access_token(uuid4(), "superuser")


def test_access_token_rejects_expired_token() -> None:
    secret = settings.jwt_secret_key.get_secret_value()

    expired_payload = {
        "sub": str(uuid4()),
        "role": "viewer",
        "iat": datetime.now(timezone.utc) - timedelta(minutes=10),
        "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
    }

    token = jwt.encode(
        expired_payload,
        secret,
        algorithm=settings.jwt_algorithm,
    )

    with pytest.raises(jwt.ExpiredSignatureError):
        security.decode_access_token(token)


def test_access_token_rejects_invalid_signature() -> None:
    token = security.create_access_token(uuid4(), "viewer")

    with pytest.raises(jwt.InvalidTokenError):
        jwt.decode(
            token,
            "incorrect-signing-secret-that-is-long-enough",
            algorithms=["HS256"],
        )


from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException

from backend.app.core.auth import get_current_user, require_roles


def make_user(
    role: str = "developer",
    is_active: bool = True,
):
    return SimpleNamespace(
        id=uuid4(),
        email="developer@example.com",
        password_hash=security.hash_password("SecureTestPassword123!"),
        role=role,
        is_active=is_active,
    )


def make_session(user):
    session = SimpleNamespace()
    result = SimpleNamespace(scalar_one_or_none=lambda: user)
    session.execute = AsyncMock(return_value=result)
    session.add = Mock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    return session


@pytest.mark.asyncio
async def test_get_current_user_accepts_active_user() -> None:
    user = make_user()
    session = make_session(user)
    token = security.create_access_token(user.id, user.role)

    result = await get_current_user(token, session)

    assert result is user
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_current_user_rejects_inactive_user() -> None:
    user = make_user(is_active=False)
    session = make_session(user)
    token = security.create_access_token(user.id, user.role)

    with pytest.raises(HTTPException) as exc:
        await get_current_user(token, session)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_rejects_nonexistent_user() -> None:
    session = make_session(None)
    token = security.create_access_token(uuid4(), "viewer")

    with pytest.raises(HTTPException) as exc:
        await get_current_user(token, session)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_rejects_invalid_token() -> None:
    session = make_session(None)

    with pytest.raises(HTTPException) as exc:
        await get_current_user("invalid.token.value", session)

    assert exc.value.status_code == 401
    assert exc.value.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_require_roles_allows_authorized_role() -> None:
    user = make_user(role="admin")
    checker = require_roles("admin", "developer")

    result = await checker(user)

    assert result is user


@pytest.mark.asyncio
async def test_require_roles_rejects_unauthorized_role() -> None:
    user = make_user(role="viewer")
    checker = require_roles("admin", "developer")

    with pytest.raises(HTTPException) as exc:
        await checker(user)

    assert exc.value.status_code == 403


def test_require_roles_rejects_invalid_configuration() -> None:
    with pytest.raises(ValueError):
        require_roles("superuser")


from fastapi.testclient import TestClient

from backend.app.db.session import get_session
from backend.app.main import app


client = TestClient(app)


def override_session_for_user(user):
    async def override_session():
        session = make_session(user)
        yield session

    return override_session


def test_login_returns_access_token(monkeypatch) -> None:
    user = make_user(role="developer")
    monkeypatch.setattr(
        "backend.app.api.auth.verify_password",
        lambda password, hashed: password == "SecureTestPassword123!",
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)

    try:
        response = client.post(
            "/api/v1/auth/login",
            json={
                "email": " DEVELOPER@example.com ",
                "password": "SecureTestPassword123!",
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["expires_in"] > 0
    assert security.decode_access_token(data["access_token"])["sub"] == str(user.id)


def test_login_rejects_invalid_credentials(monkeypatch) -> None:
    user = make_user()
    monkeypatch.setattr(
        "backend.app.api.auth.verify_password",
        lambda password, hashed: False,
    )

    app.dependency_overrides[get_session] = override_session_for_user(user)

    try:
        response = client.post(
            "/api/v1/auth/login",
            json={
                "email": user.email,
                "password": "WrongPassword123!",
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 401


def test_me_returns_authenticated_user() -> None:
    user = make_user(role="admin")
    app.dependency_overrides[get_session] = override_session_for_user(user)

    token = security.create_access_token(user.id, user.role)

    try:
        response = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {
        "id": str(user.id),
        "email": user.email,
        "role": "admin",
        "is_active": True,
    }


def test_me_rejects_missing_token() -> None:
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
