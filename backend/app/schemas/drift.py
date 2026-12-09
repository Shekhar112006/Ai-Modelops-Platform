from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DriftCheckCreate(BaseModel):
    """Request containing observations for drift analysis."""

    samples: list[list[float]] = Field(min_length=20)
    dataset_id: UUID | None = None

    @field_validator("samples")
    @classmethod
    def validate_feature_count(
        cls,
        samples: list[list[float]],
    ) -> list[list[float]]:
        if any(len(sample) != 10 for sample in samples):
            raise ValueError(
                "Every sample must contain exactly 10 features."
            )
        return samples


class DriftCheckRead(BaseModel):
    """Persisted drift detection event."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    dataset_id: UUID | None
    training_job_id: UUID | None
    model_name: str
    model_version: str
    drift_detected: bool
    drifted_features: list[str]
    report: dict[str, Any]
    status: str
    error_message: str | None
    created_at: datetime
    updated_at: datetime

class DriftFeatureResult(BaseModel):
    """Statistical result for one feature."""

    model_config = ConfigDict(extra="forbid", strict=True)

    statistic: float
    p_value: float
    drift_detected: bool


class DriftDetectionReport(BaseModel):
    """Validated response from the model server drift endpoint."""

    model_config = ConfigDict(extra="forbid", strict=True)

    model_name: str
    model_version: str
    drift_detected: bool
    reference_samples: int
    current_samples: int
    features_checked: int
    drifted_feature_count: int
    drifted_features: list[str]
    significance_level: float
    feature_results: dict[str, DriftFeatureResult]
