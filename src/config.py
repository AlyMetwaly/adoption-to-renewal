"""Load and validate project configuration from YAML."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml


def load_config(path: str = "config.yaml") -> dict[str, Any]:
    """Read config from *path*, run validation, and return the parsed dict."""
    config_path = Path(path)
    if not config_path.is_file():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)

    if not isinstance(data, dict):
        raise ValueError("Config root must be a mapping")

    _validate_report_date(data.get("report_date"))
    _validate_scoring(data.get("scoring", {}))
    _validate_value_audit(data.get("value_audit", {}))
    return data


def _validate_report_date(report_date: Any) -> None:
    if report_date is None:
        raise ValueError("report_date is required")
    if not isinstance(report_date, str):
        raise ValueError("report_date must be a string in YYYY-MM-DD format")
    try:
        date.fromisoformat(report_date)
    except ValueError as exc:
        raise ValueError(f"report_date must be a valid date: {report_date!r}") from exc


def _validate_scoring(scoring: Any) -> None:
    if not isinstance(scoring, dict):
        raise ValueError("scoring must be a mapping")

    weights = scoring.get("weights")
    if not isinstance(weights, dict) or not weights:
        raise ValueError("scoring.weights must be a non-empty mapping")

    total = sum(weights.values())
    if total != 100:
        raise ValueError(f"scoring weights must sum to 100, got {total}")

    tiers = scoring.get("tiers", {})
    if not isinstance(tiers, dict):
        raise ValueError("scoring.tiers must be a mapping")

    green_min = tiers.get("green_min")
    amber_min = tiers.get("amber_min")
    if green_min is None or amber_min is None:
        raise ValueError("scoring.tiers must include green_min and amber_min")
    if green_min <= amber_min:
        raise ValueError(
            f"scoring.tiers.green_min ({green_min}) must be greater than "
            f"amber_min ({amber_min})"
        )


def _validate_value_audit(value_audit: Any) -> None:
    if not isinstance(value_audit, dict) or not value_audit:
        raise ValueError("value_audit must be a non-empty mapping")

    for key, value in value_audit.items():
        if not isinstance(value, (int, float)):
            raise ValueError(f"value_audit.{key} must be numeric, got {value!r}")
        if value <= 0:
            raise ValueError(f"value_audit.{key} must be greater than 0, got {value}")