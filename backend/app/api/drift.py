from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import require_roles
from backend.app.db.session import get_session
from backend.app.models.user import User
from backend.app.schemas.drift import DriftCheckCreate, DriftCheckRead
from backend.app.schemas.training_job import TrainingJobRead
from backend.app.services.dataset_service import DatasetNotFoundError
from backend.app.services.drift_service import (
    DriftDatasetError,
    DriftDetectionError,
    DriftIdempotencyConflictError,
    DriftProjectNotFoundError,
    DriftService,
)
from backend.app.services.drift_retraining_service import (
    DriftEventNotFoundError,
    DriftRetrainingDispatchError,
    DriftRetrainingEligibilityError,
    DriftRetrainingService,
)

router = APIRouter()

SessionDep = Annotated[
    AsyncSession,
    Depends(get_session),
]

DeveloperOrAdmin = Annotated[
    User,
    Depends(require_roles("developer", "admin")),
]

drift_service = DriftService()
drift_retraining_service = DriftRetrainingService()


@router.post(
    "/projects/{project_id}/drift-checks",
    response_model=DriftCheckRead,
    status_code=status.HTTP_200_OK,
)
async def create_drift_check(
    project_id: UUID,
    payload: DriftCheckCreate,
    session: SessionDep,
    current_user: DeveloperOrAdmin,
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=1,
            max_length=255,
        ),
    ],
) -> DriftCheckRead:
    """Run drift detection and persist its report."""

    try:
        event = await drift_service.detect_drift(
            session=session,
            project_id=project_id,
            samples=payload.samples,
            idempotency_key=idempotency_key,
            dataset_id=payload.dataset_id,
        )

    except DriftProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    except DatasetNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    except DriftDatasetError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except DriftIdempotencyConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except DriftDetectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return DriftCheckRead.model_validate(event)



@router.post(
    "/drift-checks/{drift_event_id}/retrain",
    response_model=TrainingJobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
async def queue_drift_retraining(
    drift_event_id: UUID,
    session: SessionDep,
    current_user: DeveloperOrAdmin,
) -> TrainingJobRead:
    """Queue a training job for an eligible drift event."""

    try:
        job = await drift_retraining_service.queue_retraining(
            session=session,
            drift_event_id=drift_event_id,
        )

    except (DriftEventNotFoundError, DatasetNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    except DriftRetrainingEligibilityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except DriftRetrainingDispatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return TrainingJobRead.model_validate(job)
