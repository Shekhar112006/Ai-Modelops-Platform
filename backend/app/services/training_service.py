from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.training_job import TrainingJob
from backend.app.services.dataset_service import (
    DatasetNotFoundError,
    DatasetService,
)
from backend.app.repositories.project_repository import (
    ProjectRepository,
)
from backend.app.repositories.training_job_repository import (
    TrainingJobRepository,
)
from worker.tasks import run_training_job


class ProjectNotFoundError(Exception):
    """Raised when a requested project does not exist."""


class TrainingDatasetError(Exception):
    """Raised when a dataset cannot be used for project training."""


class TrainingService:
    """Business logic for asynchronous model training."""

    def __init__(
        self,
        project_repository: ProjectRepository | None = None,
        training_job_repository: TrainingJobRepository | None = None,
        dataset_service: DatasetService | None = None,
    ) -> None:
        self.project_repository = (
            project_repository
            or ProjectRepository()
        )

        self.training_job_repository = (
            training_job_repository
            or TrainingJobRepository()
        )
        self.dataset_service = dataset_service or DatasetService()

    async def create_training_job(
        self,
        session: AsyncSession,
        project_id: UUID,
        workload: str,
        dataset_id: UUID | None = None,
    ) -> TrainingJob:
        """Create a queued job and dispatch it to Celery."""

        project = await self.project_repository.get_by_id(
            session,
            project_id,
        )

        if project is None:
            raise ProjectNotFoundError(
                f"Project '{project_id}' was not found."
            )

        if dataset_id is not None:
            dataset = await self.dataset_service.get_dataset(
                session,
                dataset_id,
            )

            if dataset.project_id != project_id:
                raise TrainingDatasetError(
                    "Dataset does not belong to the requested project."
                )

            if dataset.status != "ready":
                raise TrainingDatasetError(
                    "Dataset is not ready for training."
                )

        job = TrainingJob(
            project_id=project_id,
            dataset_id=dataset_id,
            workload=workload,
            status="queued",
        )

        await self.training_job_repository.create(
            session,
            job,
        )

        await session.commit()
        await session.refresh(job)

        try:
            task = run_training_job.delay(
                str(job.id)
            )

        except Exception as exc:
            job.status = "failed"
            job.error_message = (
                f"Failed to queue training job: {exc}"
            )

            await session.commit()
            await session.refresh(job)

            raise

        await self.training_job_repository.set_task_id(
            session=session,
            job_id=job.id,
            task_id=task.id,
        )

        await session.commit()
        await session.refresh(job)

        return job