from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.training.train_candidates import load_uploaded_dataset
from ml.workloads.demo.dataset import (
    FEATURE_COLUMNS,
    TARGET_COLUMN,
)


def create_valid_dataset() -> pd.DataFrame:
    """Create a small valid binary classification dataset."""

    data = {
        column: np.random.default_rng(42).normal(size=20)
        for column in FEATURE_COLUMNS
    }

    data[TARGET_COLUMN] = [0] * 10 + [1] * 10

    return pd.DataFrame(data)


def save_dataset(
    dataset: pd.DataFrame,
    tmp_path: Path,
) -> Path:
    path = tmp_path / "uploaded.csv"
    dataset.to_csv(path, index=False)
    return path


def test_load_valid_uploaded_dataset(tmp_path: Path) -> None:
    dataset = create_valid_dataset()
    path = save_dataset(dataset, tmp_path)

    loaded = load_uploaded_dataset(path)

    assert len(loaded) == 20
    assert list(loaded.columns) == FEATURE_COLUMNS + [TARGET_COLUMN]


def test_rejects_missing_columns(tmp_path: Path) -> None:
    dataset = create_valid_dataset().drop(columns=[FEATURE_COLUMNS[0]])
    path = save_dataset(dataset, tmp_path)

    with pytest.raises(ValueError, match="exactly these columns"):
        load_uploaded_dataset(path)


def test_rejects_missing_values(tmp_path: Path) -> None:
    dataset = create_valid_dataset()
    dataset.loc[0, FEATURE_COLUMNS[0]] = np.nan
    path = save_dataset(dataset, tmp_path)

    with pytest.raises(ValueError, match="missing values"):
        load_uploaded_dataset(path)


def test_rejects_infinite_features(tmp_path: Path) -> None:
    dataset = create_valid_dataset()
    dataset.loc[0, FEATURE_COLUMNS[0]] = np.inf
    path = save_dataset(dataset, tmp_path)

    with pytest.raises(ValueError, match="non-finite"):
        load_uploaded_dataset(path)


def test_rejects_invalid_target_labels(tmp_path: Path) -> None:
    dataset = create_valid_dataset()
    dataset[TARGET_COLUMN] = [0] * 10 + [2] * 10
    path = save_dataset(dataset, tmp_path)

    with pytest.raises(ValueError, match="binary labels"):
        load_uploaded_dataset(path)


def test_rejects_insufficient_class_samples(tmp_path: Path) -> None:
    dataset = create_valid_dataset()
    dataset[TARGET_COLUMN] = [0] * 18 + [1] * 2
    dataset = dataset.iloc[:10].copy()
    dataset[TARGET_COLUMN] = [0] * 9 + [1]
    path = save_dataset(dataset, tmp_path)

    with pytest.raises(ValueError, match="at least 10 rows"):
        load_uploaded_dataset(path)
