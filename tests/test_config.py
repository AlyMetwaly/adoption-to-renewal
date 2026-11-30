"""Tests for configuration loading and validation."""

from pathlib import Path

import pytest
import yaml

from src.config import load_config

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.yaml"


def test_config_loads() -> None:
    cfg = load_config(str(DEFAULT_CONFIG))
    assert cfg["seed"] == 42
    assert cfg["report_date"] == "2026-12-15"


def test_weights_sum_to_100() -> None:
    cfg = load_config(str(DEFAULT_CONFIG))
    weights = cfg["scoring"]["weights"]
    assert sum(weights.values()) == 100


def test_invalid_weights_sum_raises_value_error(tmp_path: Path) -> None:
    base = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    base["scoring"]["weights"] = {
        "breadth": 25,
        "depth": 20,
        "outcome": 25,
        "quality": 10,
        "relationship": 10,
    }
    broken = tmp_path / "broken_config.yaml"
    broken.write_text(yaml.dump(base), encoding="utf-8")

    with pytest.raises(ValueError, match="must sum to 100"):
        load_config(str(broken))