from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.auth import CurrentUser
from backend.app.core.security import (
    create_access_token,
    verify_password,
)
from backend.app.db.session import get_session
from backend.app.models.user import User
from backend.app.services.audit_service import AuditService
from backend.app.schemas.auth import (
    LoginRequest,
    TokenResponse,
    UserRead,
)


router = APIRouter()

SessionDep = Annotated[
    AsyncSession,
    Depends(get_session),
]

audit_service = AuditService()


@router.post(
    "/login",
    response_model=TokenResponse,
)
async def login(
    payload: LoginRequest,
    request: Request,
    session: SessionDep,
) -> TokenResponse:
    """Authenticate a user and issue a JWT access token."""

    email = payload.email.strip().lower()

    result = await session.execute(
        select(User).where(User.email == email)
    )
    user = result.scalar_one_or_none()

    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        await audit_service.record_event(
            session,
            action="auth.login",
            outcome="failure",
            actor_id=user.id if user is not None else None,
            actor_email=email,
            resource_type="user",
            resource_id=str(user.id) if user is not None else None,
            details={"reason": "invalid_credentials"},
            ip_address=request.client.host if request.client else None,
        )
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    await audit_service.record_event(
        session,
        action="auth.login",
        outcome="success",
        actor_id=user.id,
        actor_email=user.email,
        resource_type="user",
        resource_id=str(user.id),
        details={"role": user.role},
        ip_address=request.client.host if request.client else None,
    )
    await session.commit()

    access_token = create_access_token(
        user_id=user.id,
        role=user.role,
    )

    return TokenResponse(
        access_token=access_token,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


@router.get(
    "/me",
    response_model=UserRead,
)
async def get_me(
    user: CurrentUser,
) -> UserRead:
    """Return the currently authenticated user's public profile."""

    return UserRead(
        id=str(user.id),
        email=user.email,
        role=user.role,
        is_active=user.is_active,
    )
