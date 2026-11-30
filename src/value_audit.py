"""Run CFO-style value audit on scored accounts."""

from __future__ import annotations

from typing import Any

import pandas as pd

from src.config import load_config

EURO_COLUMNS = (
    "value_eur_low",
    "value_eur_base",
    "value_eur_high",
    "licence_cost_eur",
    "expansion_arr_eur",
)


def _round_euro(value: float) -> float:
    return round(value)


def _format_eur_speech(value: float) -> str:
    whole = round(value)
    if whole >= 1_000_000:
        return f"€{whole / 1_000_000:.1f}M"
    if whole >= 1_000:
        return f"€{round(whole / 1_000):,}k".replace(",", "")
    return f"€{whole:,}"


def _has_expansion_signal(flags: str) -> bool:
    if not isinstance(flags, str) or not flags.strip():
        return False
    return "expansion_signal" in {f.strip() for f in flags.split(";")}


def _cfo_talk_track(
    measurable_gain: bool,
    roi_base: float,
    recent_active_users: float,
    cycle_change: float,
    recent_breadth: float,
    fte_base: float,
    value_base: float,
    value_low: float,
    value_high: float,
    licence_cost: float,
) -> str:
    users = int(round(recent_active_users))
    licence = _format_eur_speech(licence_cost)
    improvement_pct = abs(cycle_change) * 100

    if measurable_gain and roi_base >= 3:
        value = _format_eur_speech(value_base)
        low = _format_eur_speech(value_low)
        high = _format_eur_speech(value_high)
        return (
            f"{users} active engineers are shipping with PR cycle time "
            f"{improvement_pct:.0f}% shorter than at the start: an estimated "
            f"{fte_base:.1f} FTE of capacity, worth {value} a year "
            f"(range {low}-{high}), against {licence} in licence cost. "
            "The renewal is a capacity decision, not a software expense."
        )

    if measurable_gain and roi_base < 3:
        value = _format_eur_speech(value_base)
        return (
            f"The gains are real but modest: PR cycle time is "
            f"{improvement_pct:.0f}% shorter, worth an estimated {value} a year "
            f"against {licence} in licence cost. "
            "Before renewal, show where deeper use would grow that number."
        )

    signed_pct = cycle_change * 100
    breadth_pct = recent_breadth * 100
    sign = "+" if signed_pct > 0 else ""
    return (
        f"There is no measurable delivery gain yet: PR cycle time changed "
        f"{sign}{signed_pct:.0f}% while {breadth_pct:.0f}% of seats are active. "
        "Lead the renewal with a recovery plan and a 60-day target, not an ROI case."
    )


def audit_accounts(
    config: dict[str, Any],
    accounts_df: pd.DataFrame,
    telemetry_df: pd.DataFrame,
    scores_df: pd.DataFrame,
) -> pd.DataFrame:
    """Compute per-account CFO value metrics from telemetry and scores."""
    va = config["value_audit"]
    baseline_weeks = int(config["windows"]["baseline_weeks"])
    recent_weeks = int(config["windows"]["recent_weeks"])

    scores_by_id = scores_df.set_index("account_id", drop=False)
    tele_by_account = {
        aid: grp.sort_values("week_index").reset_index(drop=True)
        for aid, grp in telemetry_df.groupby("account_id", sort=False)
    }

    rows: list[dict[str, Any]] = []

    for _, acct in accounts_df.iterrows():
        account_id = acct["account_id"]
        tele = tele_by_account[account_id]
        score_row = scores_by_id.loc[account_id]

        base = tele.iloc[:baseline_weeks]
        recent = tele.iloc[-recent_weeks:]

        baseline_cycle_hours = float(base["median_pr_cycle_hours"].mean())
        recent_cycle_hours = float(recent["median_pr_cycle_hours"].mean())
        cycle_change = (
            recent_cycle_hours / baseline_cycle_hours - 1.0
            if baseline_cycle_hours
            else 0.0
        )

        min_change = float(va["min_measurable_change"])
        measurable_gain = cycle_change <= -min_change

        if measurable_gain:
            raw_hours = (baseline_cycle_hours - recent_cycle_hours) * float(
                va["hours_saved_factor"]
            )
            hours_saved_per_user_week = min(
                float(va["max_hours_saved_per_week"]), raw_hours
            )
        else:
            hours_saved_per_user_week = 0.0

        recent_active_users = float(recent["weekly_active_users"].mean())

        fte_base = (
            hours_saved_per_user_week
            * recent_active_users
            * float(va["working_weeks_per_year"])
            / float(va["working_hours_per_year"])
        )
        fte_low = fte_base * float(va["sensitivity_low"])
        fte_high = fte_base * float(va["sensitivity_high"])

        loaded = float(va["loaded_cost_per_engineer_eur"])
        value_low = fte_low * loaded
        value_base = fte_base * loaded
        value_high = fte_high * loaded

        seats = int(acct["seats_purchased"])
        licence_cost = (
            seats
            * float(va["seat_price_usd_month"])
            * 12
            * float(va["usd_to_eur"])
        )

        roi_low = value_low / licence_cost if licence_cost else 0.0
        roi_base = value_base / licence_cost if licence_cost else 0.0
        roi_high = value_high / licence_cost if licence_cost else 0.0

        flags = str(score_row.get("flags", "") or "")
        if _has_expansion_signal(flags):
            expansion_seats = int(acct["engineers"]) - seats
            expansion_seats = max(0, expansion_seats)
        else:
            expansion_seats = 0

        expansion_arr = (
            expansion_seats
            * float(va["seat_price_usd_month"])
            * 12
            * float(va["usd_to_eur"])
        )

        recent_breadth = float(score_row["recent_breadth"])

        talk = _cfo_talk_track(
            measurable_gain,
            roi_base,
            recent_active_users,
            cycle_change,
            recent_breadth,
            fte_base,
            value_base,
            value_low,
            value_high,
            licence_cost,
        )

        rows.append(
            {
                "account_id": account_id,
                "name": acct["name"],
                "baseline_cycle_hours": round(baseline_cycle_hours, 2),
                "recent_cycle_hours": round(recent_cycle_hours, 2),
                "cycle_change": round(cycle_change, 2),
                "measurable_gain": measurable_gain,
                "hours_saved_per_user_week": round(hours_saved_per_user_week, 2),
                "recent_active_users": round(recent_active_users, 2),
                "fte_unlocked_low": round(fte_low, 2),
                "fte_unlocked_base": round(fte_base, 2),
                "fte_unlocked_high": round(fte_high, 2),
                "value_eur_low": _round_euro(value_low),
                "value_eur_base": _round_euro(value_base),
                "value_eur_high": _round_euro(value_high),
                "licence_cost_eur": _round_euro(licence_cost),
                "roi_low": round(roi_low, 2),
                "roi_base": round(roi_base, 2),
                "roi_high": round(roi_high, 2),
                "expansion_seats": expansion_seats,
                "expansion_arr_eur": _round_euro(expansion_arr),
                "cfo_talk_track": talk,
            }
        )

    df = pd.DataFrame(rows)
    df = df.sort_values("account_id").reset_index(drop=True)
    return df


def main() -> None:
    config = load_config()
    accounts_df = pd.read_csv("data/accounts.csv")
    telemetry_df = pd.read_csv("data/weekly_telemetry.csv")
    scores_df = pd.read_csv("data/account_scores.csv")

    audit_df = audit_accounts(config, accounts_df, telemetry_df, scores_df)
    audit_df.to_csv("data/value_audit.csv", index=False)

    total_value = float(audit_df["value_eur_base"].sum())
    total_licence = float(audit_df["licence_cost_eur"].sum())
    portfolio_roi = total_value / total_licence if total_licence else 0.0
    total_expansion = float(audit_df["expansion_arr_eur"].sum())

    print("Portfolio value audit summary")
    print(f"  total value_eur_base:      €{total_value:,.0f}")
    print(f"  total licence_cost_eur:    €{total_licence:,.0f}")
    print(f"  portfolio ROI (base):      {portfolio_roi:.2f}")
    print(f"  total expansion_arr_eur:   €{total_expansion:,.0f}")


if __name__ == "__main__":
    main()