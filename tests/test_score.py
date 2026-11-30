"""Tests for account health scoring and risk flags."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.config import load_config
from src.generate_data import generate
from src.score import score_accounts

ROOT = Path(__file__).resolve().parent.parent
SCORE_SOURCE = ROOT / "src" / "score.py"


def _frames():
    config = load_config(str(ROOT / "config.yaml"))
    accounts_df, telemetry_df = generate(config)
    return config, accounts_df, telemetry_df


def test_score_source_has_no_archetype_reference() -> None:
    assert "archetype" not in SCORE_SOURCE.read_text(encoding="utf-8")


def test_scores_in_range_and_bounded_components() -> None:
    config, accounts_df, telemetry_df = _frames()
    weights = config["scoring"]["weights"]
    scores_df, _ = score_accounts(config, accounts_df, telemetry_df)

    assert (scores_df["score"] >= 0).all()
    assert (scores_df["score"] <= 100).all()
    assert scores_df["breadth_pts"].le(weights["breadth"]).all()
    assert scores_df["depth_pts"].le(weights["depth"]).all()
    assert scores_df["outcome_pts"].le(weights["outcome"]).all()
    assert scores_df["quality_pts"].le(weights["quality"]).all()
    assert scores_df["relationship_pts"].le(weights["relationship"]).all()


def test_deterministic_scores() -> None:
    config, accounts_df, telemetry_df = _frames()
    s1, f1 = score_accounts(config, accounts_df, telemetry_df)
    s2, f2 = score_accounts(config, accounts_df, telemetry_df)
    pd.testing.assert_frame_equal(s1, s2)
    pd.testing.assert_frame_equal(f1, f2)


def _tier_map(accounts_df: pd.DataFrame, scores_df: pd.DataFrame) -> dict[str, str]:
    arch = accounts_df.set_index("account_id")["archetype"].to_dict()
    tiers = scores_df.set_index("account_id")["tier"].to_dict()
    return {arch[aid]: tiers[aid] for aid in tiers}


def test_green_and_red_tiers_by_archetype() -> None:
    config, accounts_df, telemetry_df = _frames()
    scores_df, _ = score_accounts(config, accounts_df, telemetry_df)
    tier_by_arch = _tier_map(accounts_df, scores_df)

    for arch in ("healthy_expander", "small_but_valuable"):
        assert tier_by_arch[arch] == "green", arch
    for arch in ("champion_left", "reorg_decline"):
        assert tier_by_arch[arch] == "red", arch


def _account_flags(flags_df: pd.DataFrame) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for _, row in flags_df.iterrows():
        out.setdefault(row["account_id"], set()).add(row["flag"])
    return out


def test_silent_churn_flag_pattern() -> None:
    config, accounts_df, telemetry_df = _frames()
    _, flags_df = score_accounts(config, accounts_df, telemetry_df)
    arch = accounts_df.set_index("account_id")["archetype"].to_dict()
    by_acct = _account_flags(flags_df)

    for aid, a in arch.items():
        if a == "silent_churn":
            assert "silent_churn" in by_acct.get(aid, set())
        elif a == "healthy_expander":
            assert "silent_churn" not in by_acct.get(aid, set())


def test_champion_risk_on_champion_left_accounts() -> None:
    config, accounts_df, telemetry_df = _frames()
    _, flags_df = score_accounts(config, accounts_df, telemetry_df)
    arch = accounts_df.set_index("account_id")["archetype"].to_dict()
    by_acct = _account_flags(flags_df)

    champion_ids = [aid for aid, a in arch.items() if a == "champion_left"]
    assert len(champion_ids) == 2
    for aid in champion_ids:
        assert "champion_risk" in by_acct.get(aid, set())


def test_competitive_risk_only_competitor_evaluation() -> None:
    config, accounts_df, telemetry_df = _frames()
    _, flags_df = score_accounts(config, accounts_df, telemetry_df)
    arch = accounts_df.set_index("account_id")["archetype"].to_dict()
    competitive = {
        row["account_id"] for _, row in flags_df.iterrows() if row["flag"] == "competitive_risk"
    }
    expected = {aid for aid, a in arch.items() if a == "competitor_evaluation"}
    assert competitive == expected


def test_renewal_at_risk_predicate() -> None:
    config, accounts_df, telemetry_df = _frames()
    scores_df, flags_df = score_accounts(config, accounts_df, telemetry_df)
    tier_by_id = scores_df.set_index("account_id")["tier"].to_dict()
    days_by_id = scores_df.set_index("account_id")["days_to_renewal"].to_dict()
    renewal_flags = flags_df[flags_df["flag"] == "renewal_at_risk"]

    assert len(renewal_flags) >= 1
    for _, row in renewal_flags.iterrows():
        aid = row["account_id"]
        assert tier_by_id[aid] == "red"
        assert days_by_id[aid] <= 120


def test_expansion_signal_pattern() -> None:
    config, accounts_df, telemetry_df = _frames()
    scores_df, flags_df = score_accounts(config, accounts_df, telemetry_df)
    arch = accounts_df.set_index("account_id")["archetype"].to_dict()
    tier_by_id = scores_df.set_index("account_id")["tier"].to_dict()
    expansion_ids = {
        row["account_id"] for _, row in flags_df.iterrows() if row["flag"] == "expansion_signal"
    }

    sbv = [aid for aid, a in arch.items() if a == "small_but_valuable"][0]
    assert sbv in expansion_ids
    healthy = [aid for aid, a in arch.items() if a == "healthy_expander"]
    assert any(aid in expansion_ids for aid in healthy)

    for aid in expansion_ids:
        assert tier_by_id[aid] != "red"

    for aid, tier in tier_by_id.items():
        if tier == "red":
            assert aid not in expansion_ids


def test_healthy_expander_only_expansion_or_no_flags() -> None:
    config, accounts_df, telemetry_df = _frames()
    _, flags_df = score_accounts(config, accounts_df, telemetry_df)
    arch = accounts_df.set_index("account_id")["archetype"].to_dict()
    by_acct = _account_flags(flags_df)

    for aid, a in arch.items():
        if a != "healthy_expander":
            continue
        flags = by_acct.get(aid, set())
        disallowed = flags - {"expansion_signal"}
        assert not disallowed, f"{aid} has {flags}"