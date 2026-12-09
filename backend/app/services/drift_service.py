from __future__ import annotations

from uuid import UUID
from pydantic import ValidationError
from backend.app.schemas.drift import DriftDetectionReport

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.models.drift_event import DriftEvent
from backend.app.repositories.project_repository import ProjectRepository
from backend.app.services.dataset_service import (
    DatasetNotFoundError,
    DatasetService,
)


class DriftProjectNotFoundError(Exception):
    """Raised when the requested project does not exist."""


class DriftDatasetError(Exception):
    """Raised when a dataset cannot be associated with a drift event."""


class DriftIdempotencyConflictError(Exception):
    """Raised when an idempotency key belongs to another project."""


class DriftDetectionError(Exception):
    """Raised when the model server cannot complete drift detection."""


class DriftService:
    """Coordinate drift detection and persist its results."""

    def __init__(
        self,
        project_repository: ProjectRepository | None = None,
        dataset_service: DatasetService | None = None,
    ) -> None:
        self.project_repository = (
            project_repository or ProjectRepository()
        )
        self.dataset_service = dataset_service or DatasetService()

    async def detect_drift(
        self,
        session: AsyncSession,
        project_id: UUID,
        samples: list[list[float]],
        idempotency_key: str,
        dataset_id: UUID | None = None,
    ) -> DriftEvent:
        """Detect drift, persist the report, and prevent duplicate events."""

        existing = await self._get_by_idempotency_key(
            session,
            idempotency_key,
        )

        if existing is not None:
            if existing.project_id != project_id:
                raise DriftIdempotencyConflictError(
                    "This idempotency key is already used by another project."
                )
            return existing

        project = await self.project_repository.get_by_id(
            session,
            project_id,
        )

        if project is None:
            raise DriftProjectNotFoundError(
                f"Project '{project_id}' was not found."
            )

        if dataset_id is not None:
            dataset = await self.dataset_service.get_dataset(
                session,
                dataset_id,
            )

            if dataset.project_id != project_id:
                raise DriftDatasetError(
                    "Dataset does not belong to the requested project."
                )

            if dataset.status != "ready":
                raise DriftDatasetError(
                    "Dataset is not ready."
                )

        try:
            async with httpx.AsyncClient(
                timeout=settings.prediction_timeout_seconds,
            ) as client:
                response = await client.post(
                    f"{settings.model_server_url.rstrip('/')}/drift/detect",
                    json={"samples": samples},
                )
                response.raise_for_status()

            report = DriftDetectionReport.model_validate(
                response.json()
            )

        except (
            httpx.HTTPError,
            ValueError,
            ValidationError,
        ) as exc:
            raise DriftDetectionError(
                "The model server returned an invalid drift detection response."
            ) from exc

        report_data = report.model_dump(mode="json")
        drift_detected = report.drift_detected

        if not drift_detected:
            event_status = "completed"
        elif dataset_id is None:
            event_status = "awaiting_dataset"
        else:
            event_status = "detected"

        event = DriftEvent(
            project_id=project_id,
            dataset_id=dataset_id,
            model_name=report.model_name,
            model_version=report.model_version,
            idempotency_key=idempotency_key,
            drift_detected=drift_detected,
            drifted_features=report.drifted_features,
            report=report_data,
            status=event_status,
        )

        session.add(event)

        try:
            await session.commit()
            await session.refresh(event)
            return event

        except IntegrityError:
            await session.rollback()

            existing = await self._get_by_idempotency_key(
                session,
                idempotency_key,
            )

            if existing is None:
                raise

            if existing.project_id != project_id:
                raise DriftIdempotencyConflictError(
                    "This idempotency key is already used by another project."
                )

            return existing

    @staticmethod
    async def _get_by_idempotency_key(
        session: AsyncSession,
        idempotency_key: str,
    ) -> DriftEvent | None:
        result = await session.execute(
            select(DriftEvent).where(
                DriftEvent.idempotency_key == idempotency_key
            )
        )
        return result.scalar_one_or_none()
