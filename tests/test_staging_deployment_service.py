from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4
import subprocess

import pytest

from backend.app.domain.deployment import DeploymentStatus
from backend.app.models.deployment import Deployment
from backend.app.services.staging_deployment_service import (
    StagingDeploymentError,
    deploy_drift_retraining_to_staging,
)


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        if self.value is None:
            return []
        if isinstance(self.value, list):
            return self.value
        return [self.value]

class FakeSession:
    def __init__(self, linked_deployment=None, previous_staging=None):
        self.results = [linked_deployment, previous_staging]
        self.added = []
        self.commits = 0

    def execute(self, statement):
        value = self.results.pop(0)
        return FakeResult(value)

    def add(self, record):
        self.added.append(record)

    def commit(self):
        self.commits += 1


def make_job(workload="drift-retraining"):
    return SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        workload=workload,
        selected_model_name="demo-classifier",
        selected_model_version="9",
    )


def make_active_staging():
    return Deployment(
        id=uuid4(),
        project_id=uuid4(),
        model_name="demo-classifier",
        model_version="8",
        environment="staging",
        status="staging",
        traffic_percentage=100,
        model_endpoint="http://127.0.0.1:8006",
    )


def test_successful_staging_deployment():
    job = make_job()
    previous = make_active_staging()
    session = FakeSession(previous_staging=previous)
    runner = Mock()

    deployment = deploy_drift_retraining_to_staging(
        session,
        job,
        runner=runner,
    )

    assert len(session.added) == 1
    assert deployment is session.added[0]

    assert deployment.training_job_id == job.id
    assert deployment.model_name == job.selected_model_name
    assert deployment.model_version == job.selected_model_version
    assert deployment.environment == "staging"
    assert deployment.status == "staging"
    assert deployment.traffic_percentage == 100
    assert deployment.model_endpoint == "http://127.0.0.1:8006"

    assert previous.status == "rolled_back"
    assert previous.traffic_percentage == 0

    runner.assert_called_once()
    args, kwargs = runner.call_args
    assert args[0][0:2] == ["bash", str(args[0][1])]
    assert args[0][1].endswith("scripts/deploy-staging.sh")
    assert kwargs["env"]["MODEL_NAME"] == "demo-classifier"
    assert kwargs["env"]["MODEL_VERSION"] == "9"
    assert kwargs["check"] is True

    assert session.commits == 2


def test_failed_script_preserves_previous_staging():
    job = make_job()
    previous = make_active_staging()
    session = FakeSession(previous_staging=previous)

    runner = Mock(
        side_effect=subprocess.CalledProcessError(
            1,
            ["bash", "deploy-staging.sh"],
            stderr="candidate health check failed",
        )
    )

    with pytest.raises(StagingDeploymentError, match="Staging deployment failed"):
        deploy_drift_retraining_to_staging(
            session,
            job,
            runner=runner,
        )

    new_deployment = session.added[0]

    assert new_deployment.status == "rolled_back"
    assert new_deployment.traffic_percentage == 0

    assert previous.status == "staging"
    assert previous.traffic_percentage == 100

    runner.assert_called_once()
    assert session.commits == 2


def test_existing_successful_deployment_is_idempotent():
    job = make_job()
    existing = Deployment(
        id=uuid4(),
        project_id=job.project_id,
        training_job_id=job.id,
        model_name=job.selected_model_name,
        model_version=job.selected_model_version,
        environment="staging",
        status="staging",
        traffic_percentage=100,
        model_endpoint="http://127.0.0.1:8006",
    )

    session = FakeSession(linked_deployment=existing)
    runner = Mock()

    result = deploy_drift_retraining_to_staging(
        session,
        job,
        runner=runner,
    )

    assert result is existing
    assert session.added == []
    assert session.commits == 0
    runner.assert_not_called()


def test_existing_failed_deployment_blocks_automatic_retry():
    job = make_job()
    existing = Deployment(
        id=uuid4(),
        project_id=job.project_id,
        training_job_id=job.id,
        model_name=job.selected_model_name,
        model_version=job.selected_model_version,
        environment="staging",
        status="rolled_back",
        traffic_percentage=0,
    )

    session = FakeSession(linked_deployment=existing)
    runner = Mock()

    with pytest.raises(StagingDeploymentError, match="retry is blocked"):
        deploy_drift_retraining_to_staging(
            session,
            job,
            runner=runner,
        )

    runner.assert_not_called()
    assert session.added == []


def test_non_drift_workload_is_rejected():
    job = make_job(workload="demo-classification")
    session = FakeSession()
    runner = Mock()

    with pytest.raises(ValueError, match="only allowed for drift-retraining"):
        deploy_drift_retraining_to_staging(
            session,
            job,
            runner=runner,
        )

    runner.assert_not_called()
    assert session.added == []
    assert session.commits == 0

def test_multiple_active_staging_deployments_block_automation():
    job = make_job()
    active_one = make_active_staging()
    active_two = make_active_staging()

    session = FakeSession(
        previous_staging=[active_one, active_two],
    )
    runner = Mock()

    with pytest.raises(
        StagingDeploymentError,
        match="Multiple active staging deployments",
    ):
        deploy_drift_retraining_to_staging(
            session,
            job,
            runner=runner,
        )

    runner.assert_not_called()
    assert session.added == []
    assert session.commits == 0

    assert active_one.status == "staging"
    assert active_two.status == "staging"
