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