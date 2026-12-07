from __future__ import annotations

import math
from typing import Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.audit_log import AuditLog


_ALLOWED_DETAIL_KEYS = {
    "reason",
    "role",
    "status_code",
    "environment",
    "previous_status",
    "new_status",
    "count",
    "resource_name",
    "model_name",
    "model_version",
    "deployment_id",
    "dataset_id",
    "training_job_id",
    "drift_detected",
    "features_drifted",
}


class AuditService:
    """Record security-sensitive platform events."""

    async def record_event(
        self,
        session: AsyncSession,
        *,
        action: str,
        outcome: str,
        actor_id: UUID | None = None,
        actor_email: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        details: Mapping[str, str | int | float | bool | None] | None = None,
        ip_address: str | None = None,
    ) -> AuditLog:
        """Add an audit event and flush it without committing the transaction."""

        if not action or len(action) > 100:
            raise ValueError("Audit action must contain 1–100 characters.")

        if outcome not in {"success", "failure"}:
            raise ValueError("Audit outcome must be success or failure.")

        if resource_type is not None and len(resource_type) > 50:
            raise ValueError("Resource type cannot exceed 50 characters.")

        if resource_id is not None and len(resource_id) > 100:
            raise ValueError("Resource ID cannot exceed 100 characters.")

        if actor_email is not None and len(actor_email) > 320:
            raise ValueError("Actor email cannot exceed 320 characters.")

        if ip_address is not None and len(ip_address) > 45:
            raise ValueError("IP address cannot exceed 45 characters.")

        safe_details: dict[str, str | int | float | bool | None] | None = None

        if details is not None:
            unknown_keys = set(details) - _ALLOWED_DETAIL_KEYS
            if unknown_keys:
                raise ValueError(
                    f"Unsupported audit detail fields: {sorted(unknown_keys)}"
                )

            safe_details = {}

            for key, value in details.items():
                if not isinstance(value, (str, int, float, bool, type(None))):
                    raise ValueError(
                        f"Audit detail '{key}' must be a simple JSON value."
                    )

                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError(
                        f"Audit detail '{key}' must be a finite number."
                    )

                if isinstance(value, str) and len(value) > 500:
                    raise ValueError(
                        f"Audit detail '{key}' cannot exceed 500 characters."
                    )

                safe_details[key] = value

        event = AuditLog(
            actor_id=actor_id,
            actor_email=actor_email,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            details=safe_details,
            ip_address=ip_address,
        )

        session.add(event)
        await session.flush()

        return event
