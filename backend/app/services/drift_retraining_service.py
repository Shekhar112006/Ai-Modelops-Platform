from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.drift_event import DriftEvent
from backend.app.models.training_job import TrainingJob
from backend.app.repositories.training_job_repository import (
    TrainingJobRepository,
)
from backend.app.services.dataset_service import DatasetService
from worker.tasks import run_training_job


class DriftEventNotFoundError(Exception):
    """Raised when a drift event does not exist."""


class DriftRetrainingEligibilityError(Exception):
    """Raised when a drift event is not eligible for retraining."""


class DriftRetrainingDispatchError(Exception):
    """Raised when the training task cannot be dispatched."""


class DriftRetrainingService:
    """Create and dispatch a training job for a detected drift event."""

    def __init__(
        self,
        training_job_repository: TrainingJobRepository | None = None,
        dataset_service: DatasetService | None = None,
    ) -> None:
        self.training_job_repository = (
            training_job_repository or TrainingJobRepository()
        )
        self.dataset_service = dataset_service or DatasetService()

    async def queue_retraining(
        self,
        session: AsyncSession,
        drift_event_id: UUID,
    ) -> TrainingJob:
        """Create one training job and associate it with the drift event."""

        try:
            result = await session.execute(
                select(DriftEvent)
                .where(DriftEvent.id == drift_event_id)
                .with_for_update()
            )
            event = result.scalar_one_or_none()

            if event is None:
                raise DriftEventNotFoundError(
                    f"Drift event '{drift_event_id}' was not found."
                )

            # Repeated requests reuse the existing training job.
            if event.training_job_id is not None:
                existing_job = (
                    await self.training_job_repository.get_by_id(
                        session,
                        event.training_job_id,
                    )
                )

                if existing_job is None:
                    raise DriftRetrainingEligibilityError(
                        "The drift event references a missing training job."
                    )

                await session.commit()
                return existing_job

            if not event.drift_detected or event.status != "detected":
                raise DriftRetrainingEligibilityError(
                    "This drift event is not eligible for retraining."
                )

            if event.dataset_id is None:
                raise DriftRetrainingEligibilityError(
                    "A dataset is required before retraining can be queued."
                )

            dataset = await self.dataset_service.get_dataset(
                session,
                event.dataset_id,
            )

            if dataset.project_id != event.project_id:
                raise DriftRetrainingEligibilityError(
                    "The dataset does not belong to the drift event's project."
                )

            if dataset.status != "ready":
                raise DriftRetrainingEligibilityError(
                    "The dataset is not ready for training."
                )

            job = TrainingJob(
                project_id=event.project_id,
                dataset_id=dataset.id,
                workload="drift-retraining",
                status="queued",
            )

            await self.training_job_repository.create(session, job)

            event.training_job_id = job.id
            event.status = "queued"
            event.error_message = None

            # Job creation and event association are atomic.
            await session.commit()

        except Exception:
            await session.rollback()
            raise

        # Dispatch only after the database transaction has committed.
        try:
            task = run_training_job.delay(str(job.id))

            if not getattr(task, "id", None):
                raise RuntimeError("Celery did not return a task ID.")

        except Exception as exc:
            job.status = "failed"
            job.error_message = f"Failed to dispatch retraining: {exc}"
            event.status = "failed"
            event.error_message = job.error_message

            try:
                await session.commit()
            except Exception:
                await session.rollback()
                raise DriftRetrainingDispatchError(
                    "Dispatch failed and the failure state could not be persisted."
                ) from exc

            raise DriftRetrainingDispatchError(
                "The retraining job could not be dispatched."
            ) from exc

        await self.training_job_repository.set_task_id(
            session,
            job.id,
            task.id,
        )
        job.celery_task_id = task.id

        await session.commit()
        await session.refresh(job)

        return job
