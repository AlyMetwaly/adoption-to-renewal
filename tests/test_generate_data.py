"""Tests for synthetic account and telemetry generation."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from src.config import load_config
from src.generate_data import ACCOUNT_SPECS, WEEK_1_START, generate

EXPECTED_NAMES = [
    "Kestrava Freight",
    "Orvane Health",
    "Larkmere Energy",
    "Tesselby Bank",
    "Vardon Mobility",
    "Quillith Retail",
    "Morrowen Insurance",
    "Selkari Games",
    "Haldvik Maritime",
    "Brightfen Telecom",
    "Ashwyn Pharma",
    "Corvella Media",
    "Nyberra Logistics",
    "Pellora Software",
    "Elsund Automotive",
]

ARCHETYPE_COUNTS = {
    "healthy_expander": 2,
    "silent_churn": 2,
    "champion_left": 2,
    "competitor_evaluation": 2,
    "flat_stable": 2,
    "fast_ramp": 2,
    "reorg_decline": 2,
    "small_but_valuable": 1,
}


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def frames(config):
    return generate(config)


def test_generate_is_deterministic(config) -> None:
    a1, t1 = generate(config)
    a2, t2 = generate(config)
    pd.testing.assert_frame_equal(a1, a2)
    pd.testing.assert_frame_equal(t1, t2)


def test_fifteen_accounts_unique_ids_and_names(frames) -> None:
    accounts_df, _ = frames
    assert len(accounts_df) == 15
    assert accounts_df["account_id"].nunique() == 15
    assert accounts_df["name"].nunique() == 15
    assert sorted(accounts_df["name"].tolist()) == sorted(EXPECTED_NAMES)


def test_archetype_counts(frames) -> None:
    accounts_df, _ = frames
    counts = accounts_df["archetype"].value_counts().to_dict()
    assert counts == ARCHETYPE_COUNTS


def test_renewals_within_120_days(frames, config) -> None:
    accounts_df, _ = frames
    report = date.fromisoformat(config["report_date"])
    horizon = report + timedelta(days=120)
    near = accounts_df[accounts_df["renewal_date"] <= horizon]
    assert len(near) >= 3


def test_telemetry_value_ranges(frames) -> None:
    accounts_df, telemetry_df = frames
    seats = accounts_df.set_index("account_id")["seats_purchased"]
    merged = telemetry_df.merge(
        seats.rename("seats"), left_on="account_id", right_index=True
    )
    assert (merged["weekly_active_users"] <= merged["seats"]).all()
    assert (telemetry_df["ai_assisted_pr_share"] >= 0).all()
    assert (telemetry_df["ai_assisted_pr_share"] <= 1).all()
    assert (telemetry_df["median_pr_cycle_hours"] > 0).all()
    assert (telemetry_df["weekly_active_users"] >= 0).all()
    assert (telemetry_df["agent_sessions"] >= 0).all()
    assert (telemetry_df["prs_merged"] >= 0).all()
    assert (telemetry_df["support_tickets"] >= 0).all()


def _contract_start_by_id(accounts_df: pd.DataFrame) -> dict[str, date]:
    out = {}
    for _, row in accounts_df.iterrows():
        out[row["account_id"]] = pd.Timestamp(row["contract_start"]).date()
    return out


def test_no_telemetry_before_contract_start(frames) -> None:
    accounts_df, telemetry_df = frames
    starts = _contract_start_by_id(accounts_df)
    for _, row in telemetry_df.iterrows():
        ws = pd.Timestamp(row["week_start"]).date()
        assert ws >= starts[row["account_id"]]


def test_week_row_counts(frames) -> None:
    _, telemetry_df = frames
    counts = telemetry_df.groupby("account_id").size()
    fast_ramp_ids = {s["account_id"] for s in ACCOUNT_SPECS if s["archetype"] == "fast_ramp"}
    for aid, n in counts.items():
        if aid in fast_ramp_ids:
            assert 12 <= n <= 20
        else:
            assert n == 26


def test_small_but_valuable_engineer_ratio(frames) -> None:
    accounts_df, _ = frames
    row = accounts_df[accounts_df["archetype"] == "small_but_valuable"].iloc[0]
    assert row["engineers"] / row["seats_purchased"] >= 2


def test_evaluating_alternative_only_competitor_evaluation(frames) -> None:
    accounts_df, _ = frames
    assert set(
        accounts_df.loc[accounts_df["evaluating_alternative"], "archetype"]
    ) == {"competitor_evaluation"}
    assert accounts_df.loc[
        accounts_df["archetype"] == "competitor_evaluation", "evaluating_alternative"
    ].all()


def test_week_calendar_anchors() -> None:
    assert WEEK_1_START == date(2026, 6, 22)
    assert WEEK_1_START + timedelta(days=25 * 7) == date(2026, 12, 14)


def _mean_cycle_first_last_four(
    accounts_df: pd.DataFrame, telemetry_df: pd.DataFrame
) -> dict[str, tuple[float, float]]:
    """Per account_id: (mean of first 4 weeks, mean of last 4 weeks) cycle hours."""
    out: dict[str, tuple[float, float]] = {}
    for aid, grp in telemetry_df.groupby("account_id", sort=False):
        ordered = grp.sort_values("week_start")
        cycles = ordered["median_pr_cycle_hours"].tolist()
        if len(cycles) < 8:
            continue
        out[aid] = (float(sum(cycles[:4]) / 4), float(sum(cycles[-4:]) / 4))
    return out


def _pct_change(first: float, last: float) -> float:
    if first == 0:
        return 0.0
    return (last - first) / first * 100.0


def test_pr_cycle_trend_by_archetype(frames) -> None:
    accounts_df, telemetry_df = frames
    archetype_by_id = accounts_df.set_index("account_id")["archetype"].to_dict()
    first_last = _mean_cycle_first_last_four(accounts_df, telemetry_df)

    by_arch: dict[str, list[float]] = {}
    for aid, (first, last) in first_last.items():
        arch = archetype_by_id[aid]
        by_arch.setdefault(arch, []).append(_pct_change(first, last))

    for arch, changes in by_arch.items():
        mean_pct = sum(changes) / len(changes)
        if arch == "healthy_expander":
            assert mean_pct <= -15.0, f"{arch} mean {mean_pct}"
        elif arch == "fast_ramp":
            assert mean_pct <= -12.0, f"{arch} mean {mean_pct}"
        elif arch == "small_but_valuable":
            assert mean_pct <= -20.0, f"{arch} mean {mean_pct}"
        elif arch == "reorg_decline":
            assert mean_pct >= 5.0, f"{arch} mean {mean_pct}"
        elif arch in ("silent_churn", "flat_stable"):
            assert -6.0 <= mean_pct <= 6.0, f"{arch} mean {mean_pct}"
        elif arch == "competitor_evaluation":
            assert -15.0 <= mean_pct <= 2.0, f"{arch} mean {mean_pct}"


def _mean_defect_first_last_four(telemetry_df: pd.DataFrame) -> dict[str, tuple[float, float]]:
    """Per account_id: (mean defect first 4 weeks, mean defect last 4 weeks)."""
    out: dict[str, tuple[float, float]] = {}
    for aid, grp in telemetry_df.groupby("account_id", sort=False):
        ordered = grp.sort_values("week_start")
        defects = ordered["defect_escape_rate"].tolist()
        if len(defects) < 8:
            continue
        out[aid] = (float(sum(defects[:4]) / 4), float(sum(defects[-4:]) / 4))
    return out


def test_defect_rate_trend_by_archetype(frames) -> None:
    accounts_df, telemetry_df = frames
    archetype_by_id = accounts_df.set_index("account_id")["archetype"].to_dict()
    first_last = _mean_defect_first_last_four(telemetry_df)

    by_arch: dict[str, list[tuple[float, float]]] = {}
    for aid, pair in first_last.items():
        arch = archetype_by_id[aid]
        by_arch.setdefault(arch, []).append(pair)

    for arch in ("healthy_expander", "fast_ramp", "small_but_valuable"):
        for first, last in by_arch[arch]:
            assert last < first, f"{arch} defect last {last} not < first {first}"
    for first, last in by_arch["reorg_decline"]:
        assert last > first, f"reorg_decline defect last {last} not > first {first}"