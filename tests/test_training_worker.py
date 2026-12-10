from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4
from backend.app.models.drift_event import DriftEvent

import pytest

import worker.tasks as task_module
from backend.app.models.dataset import Dataset
from backend.app.models.training_job import TrainingJob


class FakeSession:
    def __init__(self, job, dataset=None, drift_event=None):
        self.job = job
        self.dataset = dataset
        self.drift_event = drift_event
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def get(self, model, record_id):
        if model is TrainingJob:
            return self.job
        if model is Dataset:
            return self.dataset
        return None

    def execute(self, statement):
        event = self.drift_event

        if event is not None and event.training_job_id != self.job.id:
            event = None

        return SimpleNamespace(
            scalar_one_or_none=lambda: event
        )

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def setup_worker(
    monkeypatch,
    dataset_id=None,
    dataset=None,
    drift_event=None,
    workload="demo-classification",
):
    job = SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        dataset_id=dataset_id,
        status="queued",
        workload=workload,
        started_at=None,
        completed_at=None,
        selected_model_name=None,
        selected_model_version=None,
        selected_candidate=None,
        selected_model_id=None,
        metrics=None,
        quality_gate_passed=None,
        error_message=None,
    )

    if drift_event is not None:
        drift_event.training_job_id = job.id

    session = FakeSession(job, dataset, drift_event)


    pipeline_mock = Mock(
        return_value={
            "model_name": "demo-classifier",
            "model_version": "8",
            "model_id": "model-123",
            "candidate": "random_forest",
            "metrics": {
                "accuracy": 0.95,
                "f1": 0.94,
            },
            "quality_gate_passed": True,
        }
    )

    monkeypatch.setattr(
        task_module,
        "get_session",
        lambda: session,
    )

    monkeypatch.setattr(
        task_module,
        "run_model_selection_pipeline",
        pipeline_mock,
    )

    return job, session, pipeline_mock


def execute_task(job):
    return task_module.run_training_job.run(str(job.id))


def test_worker_preserves_demo_training(monkeypatch):
    job, session, pipeline = setup_worker(monkeypatch)

    result = execute_task(job)

    pipeline.assert_called_once_with()
    assert result["model_version"] == "8"
    assert job.status == "succeeded"
    assert job.quality_gate_passed is True
    assert job.metrics["f1"] == 0.94
    assert session.closed


def test_worker_trains_with_uploaded_dataset(monkeypatch):
    dataset_id = uuid4()
    dataset = SimpleNamespace(
        id=dataset_id,
        project_id=uuid4(),
        status="ready",
        sha256="a" * 64,
    )

    job, session, pipeline = setup_worker(
        monkeypatch,
        dataset_id=dataset_id,
        dataset=dataset,
    )

    dataset.project_id = job.project_id

    expected_path = Path("/safe/datasets/upload.csv")

    class FakeDatasetService:
        def resolve_dataset_path(self, record):
            assert record is dataset
            return expected_path

    monkeypatch.setattr(
        task_module,
        "DatasetService",
        FakeDatasetService,
    )

    execute_task(job)

    pipeline.assert_called_once_with(
        dataset_path=expected_path,
        dataset_id=str(dataset_id),
        dataset_sha256="a" * 64,
    )

    assert job.status == "succeeded"
    assert session.closed


def test_worker_rejects_missing_dataset(monkeypatch):
    dataset_id = uuid4()

    job, session, pipeline = setup_worker(
        monkeypatch,
        dataset_id=dataset_id,
        dataset=None,
    )

    with pytest.raises(ValueError, match="was not found"):
        execute_task(job)

    pipeline.assert_not_called()
    assert job.status == "failed"
    assert session.closed


def test_worker_rejects_dataset_from_another_project(monkeypatch):
    dataset_id = uuid4()
    dataset = SimpleNamespace(
        id=dataset_id,
        project_id=uuid4(),
        status="ready",
        sha256="b" * 64,
    )

    job, session, pipeline = setup_worker(
        monkeypatch,
        dataset_id=dataset_id,
        dataset=dataset,
    )

    with pytest.raises(ValueError, match="does not belong"):
        execute_task(job)

    pipeline.assert_not_called()
    assert job.status == "failed"
    assert session.closed


def test_worker_rejects_dataset_not_ready(monkeypatch):
    dataset_id = uuid4()
    dataset = SimpleNamespace(
        id=dataset_id,
        project_id=None,
        status="uploaded",
        sha256="c" * 64,
    )

    job, session, pipeline = setup_worker(
        monkeypatch,
        dataset_id=dataset_id,
        dataset=dataset,
    )

    dataset.project_id = job.project_id

    with pytest.raises(ValueError, match="not ready"):
        execute_task(job)

    pipeline.assert_not_called()
    assert job.status == "failed"
    assert session.closed


def test_worker_marks_drift_event_completed(monkeypatch):
    drift_event = SimpleNamespace(
        training_job_id=None,
        status="queued",
        error_message=None,
    )

    job, session, pipeline = setup_worker(
        monkeypatch,
        drift_event=drift_event,
    )

    execute_task(job)

    assert job.status == "succeeded"
    assert drift_event.status == "completed"
    assert drift_event.error_message is None
    assert session.closed


def test_worker_marks_drift_event_failed(monkeypatch):
    drift_event = SimpleNamespace(
        training_job_id=None,
        status="queued",
        error_message=None,
    )

    job, session, pipeline = setup_worker(
        monkeypatch,
        drift_event=drift_event,
    )

    pipeline.side_effect = RuntimeError(
        "Candidate training failed."
    )

    with pytest.raises(
        RuntimeError,
        match="Candidate training failed",
    ):
        execute_task(job)

    assert job.status == "failed"
    assert drift_event.status == "failed"
    assert drift_event.error_message == "Candidate training failed."
    assert session.closed


@pytest.mark.parametrize(
    "quality_gate_result",
    [False, None],
)
def test_worker_rejects_unconfirmed_quality_gate(
    monkeypatch,
    quality_gate_result,
):
    job, session, pipeline = setup_worker(monkeypatch)

    pipeline.return_value["quality_gate_passed"] = quality_gate_result

    with pytest.raises(
        ValueError,
        match="did not confirm that the quality gate passed",
    ):
        execute_task(job)

    assert job.status == "failed"
    assert job.quality_gate_passed is None
    assert job.error_message is not None
    assert session.closed


def test_ordinary_training_does_not_trigger_staging(monkeypatch):
    job, session, pipeline = setup_worker(monkeypatch)

    staging = Mock()
    monkeypatch.setattr(
        task_module,
        "deploy_drift_retraining_to_staging",
        staging,
    )

    execute_task(job)

    staging.assert_not_called()
    assert job.status == "succeeded"
    assert session.closed


def test_drift_retraining_triggers_staging(monkeypatch):
    job, session, pipeline = setup_worker(
        monkeypatch,
        workload="drift-retraining",
    )

    deployment = SimpleNamespace(
        id=uuid4(),
        status="staging",
    )
    staging = Mock(return_value=deployment)

    monkeypatch.setattr(
        task_module,
        "deploy_drift_retraining_to_staging",
        staging,
    )

    result = execute_task(job)

    staging.assert_called_once_with(session, job)
    assert result["quality_gate_passed"] is True
    assert job.status == "succeeded"
    assert session.closed


def test_staging_failure_does_not_fail_successful_training(monkeypatch):
    drift_event = SimpleNamespace(
        training_job_id=None,
        status="queued",
        error_message=None,
    )

    job, session, pipeline = setup_worker(
        monkeypatch,
        drift_event=drift_event,
        workload="drift-retraining",
    )

    staging = Mock(
        side_effect=RuntimeError("Staging deployment failed.")
    )

    monkeypatch.setattr(
        task_module,
        "deploy_drift_retraining_to_staging",
        staging,
    )

    result = execute_task(job)

    staging.assert_called_once_with(session, job)
    assert result["quality_gate_passed"] is True
    assert job.status == "succeeded"
    assert drift_event.status == "completed"
    assert session.closed
