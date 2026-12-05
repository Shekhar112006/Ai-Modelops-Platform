from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from pwdlib import PasswordHash

from backend.app.core.config import settings

password_hash = PasswordHash.recommended()

ALLOWED_ROLES = {"admin", "developer", "viewer"}


def hash_password(password: str) -> str:
    """Hash a plaintext password using the recommended Argon2 configuration."""
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")

    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against its stored hash."""
    return password_hash.verify(password, hashed_password)


def _get_signing_secret() -> str:
    secret = settings.jwt_secret_key.get_secret_value()

    if len(secret) < 32:
        raise RuntimeError(
            "JWT_SECRET_KEY must be configured with at least 32 characters."
        )

    if settings.jwt_algorithm != "HS256":
        raise RuntimeError("Only HS256 is supported.")

    return secret


def create_access_token(
    user_id: UUID,
    role: str,
) -> str:
    """Create a signed, expiring JWT access token."""
    if role not in ALLOWED_ROLES:
        raise ValueError("Invalid user role.")

    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": now,
        "exp": now + timedelta(
            minutes=settings.jwt_access_token_expire_minutes
        ),
    }

    return jwt.encode(
        payload,
        _get_signing_secret(),
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> dict:
    """Verify a JWT signature and expiration before returning its claims."""
    return jwt.decode(
        token,
        _get_signing_secret(),
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "iat", "exp", "role"]},
    )
