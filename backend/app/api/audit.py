from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import require_roles
from backend.app.db.session import get_session
from backend.app.models.audit_log import AuditLog
from backend.app.models.user import User
from backend.app.schemas.audit import AuditLogRead


router = APIRouter()

SessionDep = Annotated[AsyncSession, Depends(get_session)]
AdminUser = Annotated[User, Depends(require_roles("admin"))]


@router.get("", response_model=list[AuditLogRead])
async def list_audit_logs(
    session: SessionDep,
    current_user: AdminUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditLogRead]:
    result = await session.execute(
        select(AuditLog)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )

    return list(result.scalars().all())