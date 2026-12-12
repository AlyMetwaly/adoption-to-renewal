"""Compute account health scores from telemetry."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from src.config import load_config

FLAG_PRIORITY = {
    "renewal_at_risk": 0,
    "competitive_risk": 1,
    "champion_risk": 2,
    "silent_churn": 3,
    "expansion_signal": 4,
}

NEXT_ACTIONS = {
    "renewal_at_risk": (
        "Escalate to the account lead and AE this week; agree a save plan with dated milestones."
    ),
    "competitive_risk": (
        "Book a value review with the economic buyer before renewal; "
        "bring the value audit and a head-to-head on their top workflow."
    ),
    "champion_risk": (
        "Identify and brief a new champion; book an executive sponsor reset within two weeks."
    ),
    "silent_churn": (
        "Run a workflow audit with three teams to find where use stops at autocomplete; "
        "launch enablement on one agent workflow."
    ),
    "expansion_signal": (
        "Take an expansion proposal to the AE: seats for unlicensed engineers, "
        "backed by outcome data."
    ),
}


def _clip01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _pct(value: float) -> str:
    return f"{value * 100:+.0f}%" if abs(value) >= 0.005 else f"{value * 100:+.0f}%"


def _qbr_recency(days_since_qbr: int, qbr_full_days: int, qbr_zero_days: int) -> float:
    if days_since_qbr <= qbr_full_days:
        return 1.0
    if days_since_qbr >= qbr_zero_days:
        return 0.0
    span = qbr_zero_days - qbr_full_days
    return 1.0 - (days_since_qbr - qbr_full_days) / span


def _tier(score: float, green_min: float, amber_min: float) -> str:
    if score >= green_min:
        return "green"
    if score >= amber_min:
        return "amber"
    return "red"


def _breadth_window_mean(breadths: list[float], end_index: int, width: int = 4) -> float:
    start = end_index - width + 1
    if start < 0:
        start = 0
    return float(sum(breadths[start : end_index + 1]) / (end_index - start + 1))


def _why_silent_churn(
    recent_breadth: float, depth_trend: float, cycle_change: float
) -> str:
    return (
        f"{recent_breadth * 100:.0f}% of seats active, but sessions per user flat "
        f"({_pct(depth_trend)}) and PR cycle time flat ({_pct(cycle_change)})"
    )


def _why_champion_risk(breadth_drop: float, sponsor_engaged: bool) -> str:
    parts = [f"active-seat share dropped {breadth_drop * 100:.0f}% vs lookback window"]
    if not sponsor_engaged:
        parts.append("executive sponsor disengaged")
    return "; ".join(parts)


def _why_competitive_risk(days_to_renewal: int) -> str:
    return f"evaluating an alternative with renewal in {days_to_renewal} days"


def _why_renewal_at_risk(score: float, days_to_renewal: int) -> str:
    return f"health score {score:.0f} (red) with renewal in {days_to_renewal} days"


def _why_expansion_signal(
    recent_breadth: float,
    cycle_change: float,
    engineers: int,
    seats: int,
    tier: str,
) -> str:
    ratio = engineers / seats
    if tier == "green" and ratio >= 1.5:
        return (
            f"{recent_breadth * 100:.0f}% seat adoption at green tier; "
            f"{ratio:.1f}x engineers to licensed seats"
        )
    return (
        f"{recent_breadth * 100:.0f}% seat adoption with improving delivery "
        f"({_pct(cycle_change)} cycle time)"
    )


def score_accounts(
    config: dict[str, Any],
    accounts_df: pd.DataFrame,
    telemetry_df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Score accounts and emit risk flags from telemetry and account fields."""
    report_date = date.fromisoformat(config["report_date"])
    baseline_weeks = int(config["windows"]["baseline_weeks"])
    recent_weeks = int(config["windows"]["recent_weeks"])
    weights = config["scoring"]["weights"]
    tiers = config["scoring"]["tiers"]
    norm = config["scoring"]["normalization"]
    flag_cfg = config["flags"]

    score_rows: list[dict[str, Any]] = []
    flag_rows: list[dict[str, Any]] = []

    tele_by_account = {
        aid: grp.sort_values("week_index").reset_index(drop=True)
        for aid, grp in telemetry_df.groupby("account_id", sort=False)
    }

    for _, acct in accounts_df.iterrows():
        account_id = acct["account_id"]
        seats = float(acct["seats_purchased"])
        tele = tele_by_account[account_id]
        wau = tele["weekly_active_users"].astype(float)
        sessions = tele["agent_sessions"].astype(float)
        breadths = (wau / seats).tolist()
        depths = (sessions / wau.clip(lower=1)).tolist()

        base = tele.iloc[:baseline_weeks]
        recent = tele.iloc[-recent_weeks:]

        recent_breadth = float((recent["weekly_active_users"] / seats).mean())
        recent_depth = float(
            (recent["agent_sessions"] / recent["weekly_active_users"].clip(lower=1)).mean()
        )

        base_cycle = float(base["median_pr_cycle_hours"].mean())
        recent_cycle = float(recent["median_pr_cycle_hours"].mean())
        cycle_change = recent_cycle / base_cycle - 1.0 if base_cycle else 0.0

        base_defect = float(base["defect_escape_rate"].mean())
        recent_defect = float(recent["defect_escape_rate"].mean())
        defect_change = recent_defect / base_defect - 1.0 if base_defect else 0.0

        base_depth = float(
            (base["agent_sessions"] / base["weekly_active_users"].clip(lower=1)).mean()
        )
        recent_depth_mean = float(
            (recent["agent_sessions"] / recent["weekly_active_users"].clip(lower=1)).mean()
        )
        depth_trend = recent_depth_mean / base_depth - 1.0 if base_depth else 0.0

        last_qbr = pd.Timestamp(acct["last_qbr_date"]).date()
        renewal = pd.Timestamp(acct["renewal_date"]).date()
        days_since_qbr = (report_date - last_qbr).days
        days_to_renewal = (renewal - report_date).days
        sponsor_engaged = bool(acct["sponsor_engaged"])

        breadth_frac = _clip01(recent_breadth / norm["breadth_full"])
        depth_frac = _clip01(recent_depth / norm["depth_full"])
        outcome_span = norm["outcome_zero_change"] - norm["outcome_best_change"]
        outcome_frac = _clip01(
            (norm["outcome_zero_change"] - cycle_change) / outcome_span
        )
        quality_span = norm["quality_zero_change"] - norm["quality_best_change"]
        quality_frac = _clip01(
            (norm["quality_zero_change"] - defect_change) / quality_span
        )
        recency = _qbr_recency(
            days_since_qbr, norm["qbr_full_days"], norm["qbr_zero_days"]
        )
        rel_frac = norm["sponsor_share"] * float(sponsor_engaged) + (
            1.0 - norm["sponsor_share"]
        ) * recency

        breadth_pts = weights["breadth"] * breadth_frac
        depth_pts = weights["depth"] * depth_frac
        outcome_pts = weights["outcome"] * outcome_frac
        quality_pts = weights["quality"] * quality_frac
        relationship_pts = weights["relationship"] * rel_frac
        score = (
            breadth_pts + depth_pts + outcome_pts + quality_pts + relationship_pts
        )
        tier = _tier(score, tiers["green_min"], tiers["amber_min"])

        last_idx = len(breadths) - 1
        lookback = int(flag_cfg["champion_risk"]["lookback_weeks"])
        prior_end = last_idx - lookback
        prior_breadth = _breadth_window_mean(breadths, prior_end, 4)
        breadth_drop = 1.0 - recent_breadth / prior_breadth if prior_breadth > 0 else 0.0

        sc_cfg = flag_cfg["silent_churn"]
        exp_cfg = flag_cfg["expansion_signal"]
        flat_band = float(sc_cfg["flat_band"])

        flags: list[str] = []
        whys: dict[str, str] = {}

        if (
            recent_breadth >= sc_cfg["breadth_min"]
            and abs(depth_trend) <= flat_band
            and abs(cycle_change) <= flat_band
        ):
            flags.append("silent_churn")
            whys["silent_churn"] = _why_silent_churn(
                recent_breadth, depth_trend, cycle_change
            )

        if breadth_drop >= flag_cfg["champion_risk"]["breadth_drop"] or not sponsor_engaged:
            flags.append("champion_risk")
            whys["champion_risk"] = _why_champion_risk(breadth_drop, sponsor_engaged)

        if bool(acct["evaluating_alternative"]) and days_to_renewal <= flag_cfg[
            "competitive_risk"
        ]["renewal_days"]:
            flags.append("competitive_risk")
            whys["competitive_risk"] = _why_competitive_risk(days_to_renewal)

        if tier == "red" and days_to_renewal <= flag_cfg["renewal_at_risk"]["renewal_days"]:
            flags.append("renewal_at_risk")
            whys["renewal_at_risk"] = _why_renewal_at_risk(score, days_to_renewal)

        if tier != "red" and (
            (
                recent_breadth >= exp_cfg["breadth_min"]
                and cycle_change <= -flat_band
            )
            or (
                acct["engineers"] / acct["seats_purchased"]
                >= exp_cfg["engineers_to_seats_ratio"]
                and tier == "green"
            )
        ):
            flags.append("expansion_signal")
            whys["expansion_signal"] = _why_expansion_signal(
                recent_breadth,
                cycle_change,
                int(acct["engineers"]),
                int(acct["seats_purchased"]),
                tier,
            )

        for flag in flags:
            flag_rows.append(
                {
                    "account_id": account_id,
                    "flag": flag,
                    "priority": FLAG_PRIORITY[flag],
                    "why": whys[flag],
                    "next_action": NEXT_ACTIONS[flag],
                }
            )

        top_flag = ""
        top_why = ""
        top_next = ""
        if flags:
            top_flag = min(flags, key=lambda f: FLAG_PRIORITY[f])
            top_why = whys[top_flag]
            top_next = NEXT_ACTIONS[top_flag]

        score_rows.append(
            {
                "account_id": account_id,
                "name": acct["name"],
                "score": round(score, 2),
                "tier": tier,
                "breadth_pts": round(breadth_pts, 2),
                "depth_pts": round(depth_pts, 2),
                "outcome_pts": round(outcome_pts, 2),
                "quality_pts": round(quality_pts, 2),
                "relationship_pts": round(relationship_pts, 2),
                "recent_breadth": round(recent_breadth, 2),
                "recent_depth": round(recent_depth, 2),
                "depth_trend": round(depth_trend, 2),
                "cycle_change": round(cycle_change, 2),
                "defect_change": round(defect_change, 2),
                "days_since_qbr": days_since_qbr,
                "days_to_renewal": days_to_renewal,
                "flags": ";".join(flags),
                "top_flag": top_flag,
                "top_why": top_why,
                "top_next_action": top_next,
                "_sort_priority": FLAG_PRIORITY.get(top_flag, 99),
            }
        )

    scores_df = pd.DataFrame(score_rows)
    scores_df = scores_df.sort_values(
        ["_sort_priority", "score"], ascending=[True, True]
    ).drop(columns=["_sort_priority"])

    score_columns = [
        "account_id",
        "name",
        "score",
        "tier",
        "breadth_pts",
        "depth_pts",
        "outcome_pts",
        "quality_pts",
        "relationship_pts",
        "recent_breadth",
        "recent_depth",
        "depth_trend",
        "cycle_change",
        "defect_change",
        "days_since_qbr",
        "days_to_renewal",
        "flags",
        "top_flag",
        "top_why",
        "top_next_action",
    ]
    scores_df = scores_df[score_columns].reset_index(drop=True)

    flags_df = pd.DataFrame(flag_rows)
    if not flags_df.empty:
        flags_df = flags_df.sort_values(
            ["priority", "account_id"], ascending=[True, True]
        ).reset_index(drop=True)
    else:
        flags_df = pd.DataFrame(
            columns=["account_id", "flag", "priority", "why", "next_action"]
        )

    return scores_df, flags_df


def main() -> None:
    config = load_config()
    accounts_df = pd.read_csv("data/accounts.csv")
    telemetry_df = pd.read_csv("data/weekly_telemetry.csv")
    accounts_df["contract_start"] = pd.to_datetime(accounts_df["contract_start"])
    accounts_df["renewal_date"] = pd.to_datetime(accounts_df["renewal_date"])
    accounts_df["last_qbr_date"] = pd.to_datetime(accounts_df["last_qbr_date"])
    telemetry_df["week_start"] = pd.to_datetime(telemetry_df["week_start"])

    scores_df, flags_df = score_accounts(config, accounts_df, telemetry_df)
    scores_df.to_csv("data/account_scores.csv", index=False)
    flags_df.to_csv("data/account_flags.csv", index=False)


if __name__ == "__main__":
    main()