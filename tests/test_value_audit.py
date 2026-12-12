"""Tests for CFO value audit calculations."""

from pathlib import Path

import pandas as pd
import pytest
import yaml

from src.config import load_config
from src.value_audit import audit_accounts

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
VALUE_AUDIT_SOURCE = ROOT / "src" / "value_audit.py"


@pytest.fixture(name="default_frames")
def fixture_default_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    accounts_df = pd.read_csv(DATA / "accounts.csv")
    telemetry_df = pd.read_csv(DATA / "weekly_telemetry.csv")
    scores_df = pd.read_csv(DATA / "account_scores.csv")
    return accounts_df, telemetry_df, scores_df


def test_a04_hand_calculation_matches_module(default_frames) -> None:
    config = load_config(str(ROOT / "config.yaml"))
    accounts_df, telemetry_df, scores_df = default_frames
    va = config["value_audit"]
    baseline_weeks = int(config["windows"]["baseline_weeks"])
    recent_weeks = int(config["windows"]["recent_weeks"])

    tele = telemetry_df[telemetry_df["account_id"] == "A04"].sort_values("week_index")
    acct = accounts_df[accounts_df["account_id"] == "A04"].iloc[0]

    base = tele.iloc[:baseline_weeks]
    recent = tele.iloc[-recent_weeks:]

    baseline_cycle = float(base["median_pr_cycle_hours"].mean())
    recent_cycle = float(recent["median_pr_cycle_hours"].mean())
    cycle_change = recent_cycle / baseline_cycle - 1.0

    measurable_gain = cycle_change <= -float(va["min_measurable_change"])
    assert measurable_gain

    raw_hours = (baseline_cycle - recent_cycle) * float(va["hours_saved_factor"])
    hours_saved = min(float(va["max_hours_saved_per_week"]), raw_hours)
    recent_active_users = float(recent["weekly_active_users"].mean())

    fte_base = (
        hours_saved
        * recent_active_users
        * float(va["working_weeks_per_year"])
        / float(va["working_hours_per_year"])
    )
    value_base = fte_base * float(va["loaded_cost_per_engineer_eur"])
    licence_cost = (
        int(acct["seats_purchased"])
        * float(va["seat_price_usd_month"])
        * 12
        * float(va["usd_to_eur"])
    )
    roi_base = value_base / licence_cost

    audit_df = audit_accounts(config, accounts_df, telemetry_df, scores_df)
    row = audit_df[audit_df["account_id"] == "A04"].iloc[0]

    assert row["fte_unlocked_base"] == pytest.approx(round(fte_base, 2), abs=0.01)
    assert row["value_eur_base"] == round(value_base)
    assert row["licence_cost_eur"] == round(licence_cost)
    assert row["roi_base"] == pytest.approx(round(roi_base, 2), abs=0.01)


def test_hours_saved_capped_with_high_factor(
    default_frames, tmp_path: Path
) -> None:
    config_path = ROOT / "config.yaml"
    base = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    base["value_audit"]["hours_saved_factor"] = 10
    broken = tmp_path / "high_factor.yaml"
    broken.write_text(yaml.dump(base), encoding="utf-8")

    config = load_config(str(broken))
    accounts_df, telemetry_df, scores_df = default_frames
    audit_df = audit_accounts(config, accounts_df, telemetry_df, scores_df)
    cap = float(config["value_audit"]["max_hours_saved_per_week"])

    assert (audit_df["hours_saved_per_user_week"] <= cap).all()


def test_no_gain_inside_noise_band_has_zero_value(default_frames) -> None:
    config = load_config(str(ROOT / "config.yaml"))
    accounts_df, telemetry_df, scores_df = default_frames
    audit_df = audit_accounts(config, accounts_df, telemetry_df, scores_df)
    min_change = float(config["value_audit"]["min_measurable_change"])

    inside = audit_df[audit_df["cycle_change"] > -min_change]
    assert len(inside) > 0
    for _, row in inside.iterrows():
        assert row["hours_saved_per_user_week"] == 0.0
        assert row["fte_unlocked_base"] == 0.0
        assert row["value_eur_base"] == 0
        assert row["roi_base"] == 0.0


def test_no_negative_values_and_sensitivity_order(default_frames) -> None:
    config = load_config(str(ROOT / "config.yaml"))
    accounts_df, telemetry_df, scores_df = default_frames
    audit_df = audit_accounts(config, accounts_df, telemetry_df, scores_df)

    nonneg = [
        "hours_saved_per_user_week",
        "recent_active_users",
        "fte_unlocked_low",
        "fte_unlocked_base",
        "fte_unlocked_high",
        "value_eur_low",
        "value_eur_base",
        "value_eur_high",
        "licence_cost_eur",
        "roi_low",
        "roi_base",
        "roi_high",
        "expansion_seats",
        "expansion_arr_eur",
    ]
    assert (audit_df[nonneg] >= 0).all().all()

    assert (audit_df["fte_unlocked_low"] <= audit_df["fte_unlocked_base"]).all()
    assert (audit_df["fte_unlocked_base"] <= audit_df["fte_unlocked_high"]).all()
    assert (audit_df["value_eur_low"] <= audit_df["value_eur_base"]).all()
    assert (audit_df["value_eur_base"] <= audit_df["value_eur_high"]).all()
    assert (audit_df["roi_low"] <= audit_df["roi_base"]).all()
    assert (audit_df["roi_base"] <= audit_df["roi_high"]).all()


def test_expansion_seats_only_with_flag(default_frames) -> None:
    config = load_config(str(ROOT / "config.yaml"))
    accounts_df, telemetry_df, scores_df = default_frames
    audit_df = audit_accounts(config, accounts_df, telemetry_df, scores_df)
    scores_by_id = scores_df.set_index("account_id")

    for _, row in audit_df.iterrows():
        flags = str(scores_by_id.loc[row["account_id"], "flags"] or "")
        has_signal = "expansion_signal" in flags.split(";") if flags else False
        if has_signal:
            assert row["expansion_seats"] > 0
        else:
            assert row["expansion_seats"] == 0


def test_cfo_talk_tracks_two_sentences(default_frames) -> None:
    config = load_config(str(ROOT / "config.yaml"))
    accounts_df, telemetry_df, scores_df = default_frames
    audit_df = audit_accounts(config, accounts_df, telemetry_df, scores_df)

    for talk in audit_df["cfo_talk_track"]:
        assert isinstance(talk, str) and talk.strip()
        sentences = [s.strip() for s in talk.split(". ") if s.strip()]
        assert len(sentences) == 2, f"expected 2 sentences, got {len(sentences)}: {talk!r}"


def test_audit_is_deterministic(default_frames) -> None:
    config = load_config(str(ROOT / "config.yaml"))
    accounts_df, telemetry_df, scores_df = default_frames
    first = audit_accounts(config, accounts_df, telemetry_df, scores_df)
    second = audit_accounts(config, accounts_df, telemetry_df, scores_df)
    pd.testing.assert_frame_equal(first, second)


def test_value_audit_source_never_reads_labels() -> None:
    source = VALUE_AUDIT_SOURCE.read_text(encoding="utf-8").lower()
    assert "archetype" not in source