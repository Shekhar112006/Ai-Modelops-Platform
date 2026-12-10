from unittest.mock import MagicMock, call, patch

import pytest

from ml.pipeline import run_model_selection_pipeline


MOCK_CANDIDATES = [
    {
        "candidate": "random_forest",
        "run_id": "run-001",
        "model_id": "model-001",
        "f1": 0.95,
        "roc_auc": 0.96,
        "accuracy": 0.95,
    },
    {
        "candidate": "logistic_regression",
        "run_id": "run-002",
        "model_id": "model-002",
        "f1": 0.92,
        "roc_auc": 0.93,
        "accuracy": 0.92,
    },
]


@patch("ml.pipeline.mark_as_candidate")
@patch("ml.pipeline.register_logged_model")
@patch("ml.pipeline.train_candidates")
def test_pipeline_registers_best_quality_candidate(
    mock_train,
    mock_register,
    mock_mark_candidate,
):
    mock_train.return_value = MOCK_CANDIDATES

    registered_model = MagicMock()
    registered_model.name = "demo-classifier"
    registered_model.version = "8"
    registered_model.status = "READY"

    mock_register.return_value = registered_model

    result = run_model_selection_pipeline()

    mock_register.assert_called_once_with(
        model_id="model-001",
    )

    mock_mark_candidate.assert_called_once_with(
        model_name="demo-classifier",
        model_version="8",
    )

    assert result["model_name"] == "demo-classifier"
    assert result["model_version"] == "8"
    assert result["model_id"] == "model-001"
    assert result["candidate"] == "random_forest"
    assert result["quality_gate_passed"] is True


@patch("ml.pipeline.register_logged_model")
@patch("ml.pipeline.train_candidates")
def test_pipeline_does_not_register_when_quality_gate_fails(
    mock_train,
    mock_register,
):
    mock_train.return_value = [
        {
            "candidate": "weak_model",
            "run_id": "run-003",
            "model_id": "model-003",
            "f1": 0.70,
            "roc_auc": 0.75,
        }
    ]

    with pytest.raises(
        ValueError,
        match="No candidate model passed the quality gate",
    ):
        run_model_selection_pipeline()

    mock_register.assert_not_called()


@patch("ml.pipeline.register_logged_model")
@patch("ml.pipeline.train_candidates")
def test_pipeline_propagates_registration_failure(
    mock_train,
    mock_register,
):
    mock_train.return_value = MOCK_CANDIDATES

    mock_register.side_effect = RuntimeError(
        "MLflow registration failed"
    )

    with pytest.raises(
        RuntimeError,
        match="MLflow registration failed",
    ):
        run_model_selection_pipeline()

    mock_register.assert_called_once_with(
        model_id="model-001",
    )
