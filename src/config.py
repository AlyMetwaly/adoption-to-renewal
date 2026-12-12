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

    _validate_scoring_normalization(scoring.get("normalization", {}))


def _validate_scoring_normalization(normalization: Any) -> None:
    if not isinstance(normalization, dict) or not normalization:
        raise ValueError("scoring.normalization must be a non-empty mapping")

    sponsor_share = normalization.get("sponsor_share")
    if sponsor_share is None or not (0 <= sponsor_share <= 1):
        raise ValueError("scoring.normalization.sponsor_share must be between 0 and 1")

    outcome_best = normalization.get("outcome_best_change")
    outcome_zero = normalization.get("outcome_zero_change")
    if outcome_best is None or outcome_zero is None:
        raise ValueError(
            "scoring.normalization must include outcome_best_change and outcome_zero_change"
        )
    if outcome_best >= outcome_zero:
        raise ValueError(
            "scoring.normalization.outcome_best_change must be less than "
            "outcome_zero_change"
        )

    quality_best = normalization.get("quality_best_change")
    quality_zero = normalization.get("quality_zero_change")
    if quality_best is None or quality_zero is None:
        raise ValueError(
            "scoring.normalization must include quality_best_change and quality_zero_change"
        )
    if quality_best >= quality_zero:
        raise ValueError(
            "scoring.normalization.quality_best_change must be less than "
            "quality_zero_change"
        )

    qbr_full = normalization.get("qbr_full_days")
    qbr_zero = normalization.get("qbr_zero_days")
    if qbr_full is None or qbr_zero is None:
        raise ValueError(
            "scoring.normalization must include qbr_full_days and qbr_zero_days"
        )
    if qbr_full >= qbr_zero:
        raise ValueError(
            "scoring.normalization.qbr_full_days must be less than qbr_zero_days"
        )


def _validate_value_audit(value_audit: Any) -> None:
    if not isinstance(value_audit, dict) or not value_audit:
        raise ValueError("value_audit must be a non-empty mapping")

    skip_positive_only = {"min_measurable_change"}
    for key, value in value_audit.items():
        if not isinstance(value, (int, float)):
            raise ValueError(f"value_audit.{key} must be numeric, got {value!r}")
        if key not in skip_positive_only and value <= 0:
            raise ValueError(f"value_audit.{key} must be greater than 0, got {value}")

    sensitivity_low = value_audit.get("sensitivity_low")
    sensitivity_high = value_audit.get("sensitivity_high")
    if sensitivity_low is None or sensitivity_high is None:
        raise ValueError(
            "value_audit must include sensitivity_low and sensitivity_high"
        )
    if not (0 < sensitivity_low < 1 < sensitivity_high):
        raise ValueError(
            "value_audit requires 0 < sensitivity_low < 1 < sensitivity_high"
        )

    min_measurable_change = value_audit.get("min_measurable_change")
    if min_measurable_change is None:
        raise ValueError("value_audit must include min_measurable_change")
    if not (0 < min_measurable_change <= 0.5):
        raise ValueError(
            "value_audit.min_measurable_change must be between 0 and 0.5"
        )

    working_weeks = value_audit.get("working_weeks_per_year")
    if working_weeks is None:
        raise ValueError("value_audit must include working_weeks_per_year")
    if not (1 <= working_weeks <= 52):
        raise ValueError(
            "value_audit.working_weeks_per_year must be between 1 and 52"
        )