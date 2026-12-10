from __future__ import annotations

import logging
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from backend.app.domain.deployment import (
    DeploymentEnvironment,
    DeploymentStatus,
    validate_deployment_transition,
)
from backend.app.models.deployment import Deployment
from backend.app.models.training_job import TrainingJob


logger = logging.getLogger(__name__)

STAGING_ENDPOINT = "http://127.0.0.1:8006"


class StagingDeploymentError(RuntimeError):
    """Raised when automated staging deployment fails."""


def transition_deployment(
    deployment: Deployment,
    target: DeploymentStatus,
) -> None:
    """Validate and apply a deployment lifecycle transition."""

    current = DeploymentStatus(deployment.status)
    validate_deployment_transition(current, target)
    deployment.status = target.value


def deploy_drift_retraining_to_staging(
    session,
    job: TrainingJob,
    runner=None,
) -> Deployment:
    """
    Deploy a successful drift-retraining model to staging.

    Production deployments are never queried or modified.
    """

    if job.workload != "drift-retraining":
        raise ValueError(
            "Automated staging is only allowed for drift-retraining jobs."
        )

    if not job.selected_model_name or not job.selected_model_version:
        raise ValueError(
            "Training job has no selected registered model."
        )

    if not re.fullmatch(
        r"[a-zA-Z0-9._-]+",
        job.selected_model_name,
    ):
        raise ValueError("Selected model name is invalid.")

    if not re.fullmatch(
        r"[1-9][0-9]*",
        str(job.selected_model_version),
    ):
        raise ValueError("Selected model version must be a positive integer.")

    # Lock the training-job deployment record to prevent duplicate execution.
    existing_result = session.execute(
        select(Deployment)
        .where(Deployment.training_job_id == job.id)
        .with_for_update()
    )
    existing = existing_result.scalar_one_or_none()

    if existing is not None:
        if (
            existing.environment == DeploymentEnvironment.STAGING.value
            and existing.status == DeploymentStatus.STAGING.value
        ):
            logger.info(
                "Staging deployment already exists for training job %s",
                job.id,
            )
            return existing

        raise StagingDeploymentError(
            "A deployment record already exists for this training job; "
            "automatic retry is blocked."
        )

    # Lock the active staging record. Production is deliberately excluded.
    previous_result = session.execute(
        select(Deployment)
        .where(
            Deployment.environment == DeploymentEnvironment.STAGING.value,
            Deployment.status == DeploymentStatus.STAGING.value,
        )
        .with_for_update()
        .limit(2)
    )
    previous_records = previous_result.scalars().all()

    if len(previous_records) > 1:
        raise StagingDeploymentError(
            "Multiple active staging deployments were found. "
            "Resolve the staging state before automatic deployment."
        )

    previous = previous_records[0] if previous_records else None

    deployment = Deployment(
        project_id=job.project_id,
        training_job_id=job.id,
        model_name=job.selected_model_name,
        model_version=str(job.selected_model_version),
        environment=DeploymentEnvironment.STAGING.value,
        status=DeploymentStatus.CREATED.value,
        traffic_percentage=0,
        model_endpoint=None,
        started_at=datetime.now(timezone.utc),
    )

    transition_deployment(
        deployment,
        DeploymentStatus.VALIDATING,
    )

    session.add(deployment)
    session.commit()

    project_root = Path(__file__).resolve().parents[3]
    script_path = project_root / "scripts" / "deploy-staging.sh"

    if not script_path.is_file():
        error = StagingDeploymentError(
            f"Staging deployment script not found: {script_path}"
        )
        transition_deployment(
            deployment,
            DeploymentStatus.ROLLBACK,
        )
        transition_deployment(
            deployment,
            DeploymentStatus.ROLLED_BACK,
        )
        deployment.traffic_percentage = 0
        deployment.completed_at = datetime.now(timezone.utc)
        session.commit()
        raise error

    environment = os.environ.copy()
    environment["MODEL_NAME"] = job.selected_model_name
    environment["MODEL_VERSION"] = str(job.selected_model_version)

    if runner is None:
        runner = subprocess.run

    try:
        runner(
            ["bash", str(script_path)],
            cwd=str(project_root),
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            timeout=1800,
        )

    except Exception as exc:
        transition_deployment(
            deployment,
            DeploymentStatus.ROLLBACK,
        )
        transition_deployment(
            deployment,
            DeploymentStatus.ROLLED_BACK,
        )
        deployment.traffic_percentage = 0
        deployment.completed_at = datetime.now(timezone.utc)
        session.commit()

        logger.exception(
            "Automated staging deployment failed for training job %s",
            job.id,
        )

        raise StagingDeploymentError(
            f"Staging deployment failed: {exc}"
        ) from exc

    # Only update the previous database record after script success.
    if previous is not None:
        transition_deployment(
            previous,
            DeploymentStatus.ROLLBACK,
        )
        transition_deployment(
            previous,
            DeploymentStatus.ROLLED_BACK,
        )
        previous.traffic_percentage = 0
        previous.completed_at = datetime.now(timezone.utc)

    transition_deployment(
        deployment,
        DeploymentStatus.APPROVED,
    )
    transition_deployment(
        deployment,
        DeploymentStatus.STAGING,
    )

    deployment.traffic_percentage = 100
    deployment.model_endpoint = STAGING_ENDPOINT
    deployment.completed_at = datetime.now(timezone.utc)

    try:
        session.commit()
    except Exception:
        session.rollback()
        logger.exception(
            "Docker staging switched successfully, but deployment "
            "database finalization failed for training job %s. "
            "Manual reconciliation may be required.",
            job.id,
        )
        raise

    logger.info(
        "Automated staging deployment completed",
        extra={
            "event": "staging_deployment_succeeded",
            "job_id": str(job.id),
            "deployment_id": str(deployment.id),
            "model_name": deployment.model_name,
            "model_version": deployment.model_version,
        },
    )

    return deployment
