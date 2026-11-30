"""Generate synthetic account telemetry for the demo."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from src.config import load_config

WEEK_1_START = date(2026, 6, 22)

ARCHETYPES: dict[str, dict[str, Any]] = {
    "healthy_expander": {
        "breadth_start": 0.55,
        "breadth_end": 0.90,
        "depth_start": 8.0,
        "depth_end": 18.0,
        "pr_cycle_change_pct": (-0.30, -0.25),
        "sponsor_engaged": True,
        "qbr_days_ago": 45,
        "breadth_curve": "rise",
    },
    "silent_churn": {
        "breadth_start": 0.70,
        "breadth_end": 0.72,
        "depth": 2.5,
        "pr_cycle_change_pct": (-0.03, 0.03),
        "sponsor_engaged": True,
        "qbr_days_ago": 100,
        "breadth_curve": "flat",
    },
    "champion_left": {
        "breadth_peak_week": 14,
        "breadth_start": 0.65,
        "breadth_peak": 0.75,
        "breadth_end": 0.45,
        "depth_start": 10.0,
        "depth_end": 3.0,
        "pr_cycle_change_pct": (-0.10, 0.0),
        "sponsor_engaged": False,
        "qbr_days_ago": 150,
        "breadth_curve": "peak_then_fall",
        "support_spike_half": 2,
    },
    "competitor_evaluation": {
        "breadth_start": 0.60,
        "breadth_end": 0.65,
        "depth": 7.0,
        "pr_cycle_change_pct": (-0.10, -0.05),
        "sponsor_engaged": True,
        "qbr_days_ago": 90,
        "breadth_curve": "mild_rise",
    },
    "flat_stable": {
        "breadth": 0.50,
        "depth": 5.0,
        "pr_cycle_change_pct": (-0.02, 0.02),
        "sponsor_engaged": True,
        "qbr_days_ago": 130,
        "breadth_curve": "flat",
    },
    "fast_ramp": {
        "breadth_start": 0.10,
        "breadth_end": 0.80,
        "depth_start": 4.0,
        "depth_end": 15.0,
        "pr_cycle_change_pct": (-0.30, -0.20),
        "sponsor_engaged": True,
        "qbr_days_ago": 40,
        "breadth_curve": "rise",
    },
    "reorg_decline": {
        "breadth_peak_week": 10,
        "breadth_start": 0.70,
        "breadth_end": 0.40,
        "depth_start": 12.0,
        "depth_end": 4.0,
        "pr_cycle_change_pct": (0.10, 0.20),
        "sponsor_engaged": False,
        "qbr_days_ago": 140,
        "breadth_curve": "peak_then_fall",
        "support_spike_half": 2,
    },
    "small_but_valuable": {
        "breadth": 0.95,
        "depth_start": 15.0,
        "depth_end": 22.0,
        "pr_cycle_change_pct": (-0.40, -0.30),
        "sponsor_engaged": True,
        "qbr_days_ago": 55,
        "breadth_curve": "flat",
        "engineers_seats_ratio_min": 2.0,
    },
}

ACCOUNT_SPECS: list[dict[str, Any]] = [
    {
        "account_id": "A01",
        "name": "Kestrava Freight",
        "industry": "Logistics",
        "region": "Nordics",
        "archetype": "competitor_evaluation",
        "contract_start": date(2026, 1, 15),
        "engineers": 420,
        "seats_purchased": 350,
    },
    {
        "account_id": "A02",
        "name": "Orvane Health",
        "industry": "Healthcare",
        "region": "DACH",
        "archetype": "competitor_evaluation",
        "contract_start": date(2026, 2, 10),
        "engineers": 680,
        "seats_purchased": 500,
    },
    {
        "account_id": "A03",
        "name": "Larkmere Energy",
        "industry": "Energy",
        "region": "UK",
        "archetype": "reorg_decline",
        "contract_start": date(2026, 3, 1),
        "engineers": 950,
        "seats_purchased": 600,
    },
    {
        "account_id": "A04",
        "name": "Tesselby Bank",
        "industry": "Financial Services",
        "region": "Benelux",
        "archetype": "healthy_expander",
        "contract_start": date(2026, 4, 10),
        "engineers": 1200,
        "seats_purchased": 900,
    },
    {
        "account_id": "A05",
        "name": "Vardon Mobility",
        "industry": "Automotive",
        "region": "DACH",
        "archetype": "fast_ramp",
        "contract_start": date(2026, 9, 7),
        "engineers": 310,
        "seats_purchased": 280,
    },
    {
        "account_id": "A06",
        "name": "Quillith Retail",
        "industry": "Retail",
        "region": "UK",
        "archetype": "fast_ramp",
        "contract_start": date(2026, 9, 7),
        "engineers": 180,
        "seats_purchased": 120,
    },
    {
        "account_id": "A07",
        "name": "Morrowen Insurance",
        "industry": "Insurance",
        "region": "Nordics",
        "archetype": "healthy_expander",
        "contract_start": date(2026, 5, 5),
        "engineers": 740,
        "seats_purchased": 520,
    },
    {
        "account_id": "A08",
        "name": "Selkari Games",
        "industry": "Gaming",
        "region": "Nordics",
        "archetype": "silent_churn",
        "contract_start": date(2026, 4, 20),
        "engineers": 220,
        "seats_purchased": 180,
    },
    {
        "account_id": "A09",
        "name": "Haldvik Maritime",
        "industry": "Maritime",
        "region": "Nordics",
        "archetype": "silent_churn",
        "contract_start": date(2026, 5, 12),
        "engineers": 150,
        "seats_purchased": 110,
    },
    {
        "account_id": "A10",
        "name": "Brightfen Telecom",
        "industry": "Telecom",
        "region": "DACH",
        "archetype": "champion_left",
        "contract_start": date(2026, 4, 28),
        "engineers": 1600,
        "seats_purchased": 1100,
    },
    {
        "account_id": "A11",
        "name": "Ashwyn Pharma",
        "industry": "Pharmaceuticals",
        "region": "Benelux",
        "archetype": "champion_left",
        "contract_start": date(2026, 6, 1),
        "engineers": 890,
        "seats_purchased": 650,
    },
    {
        "account_id": "A12",
        "name": "Corvella Media",
        "industry": "Media",
        "region": "UK",
        "archetype": "flat_stable",
        "contract_start": date(2026, 5, 18),
        "engineers": 340,
        "seats_purchased": 250,
    },
    {
        "account_id": "A13",
        "name": "Nyberra Logistics",
        "industry": "Logistics",
        "region": "Benelux",
        "archetype": "flat_stable",
        "contract_start": date(2026, 6, 15),
        "engineers": 520,
        "seats_purchased": 400,
    },
    {
        "account_id": "A14",
        "name": "Pellora Software",
        "industry": "Software",
        "region": "DACH",
        "archetype": "reorg_decline",
        "contract_start": date(2026, 5, 25),
        "engineers": 480,
        "seats_purchased": 380,
    },
    {
        "account_id": "A15",
        "name": "Elsund Automotive",
        "industry": "Automotive",
        "region": "Benelux",
        "archetype": "small_but_valuable",
        "contract_start": date(2026, 4, 22),
        "engineers": 110,
        "seats_purchased": 50,
    },
]

EXEC_SPONSORS = [
    "VP Engineering",
    "CTO",
    "Head of Platform Engineering",
    "Director of Developer Experience",
    "Chief Architect",
]

ACCOUNT_COLUMNS = [
    "account_id",
    "name",
    "industry",
    "region",
    "engineers",
    "seats_purchased",
    "seat_tier",
    "contract_start",
    "renewal_date",
    "exec_sponsor",
    "sponsor_engaged",
    "last_qbr_date",
    "evaluating_alternative",
    "archetype",
]

TELEMETRY_COLUMNS = [
    "account_id",
    "week_index",
    "week_start",
    "weekly_active_users",
    "agent_sessions",
    "prs_merged",
    "median_pr_cycle_hours",
    "ai_assisted_pr_share",
    "defect_escape_rate",
    "support_tickets",
]


def _first_full_week_start(contract_start: date) -> date:
    offset = (7 - contract_start.weekday()) % 7
    if offset == 0:
        return contract_start
    return contract_start + timedelta(days=offset)


def _week_start(week_index: int) -> date:
    return WEEK_1_START + timedelta(days=7 * (week_index - 1))


def _add_months(d: date, months: int) -> date:
    year = d.year + (d.month - 1 + months) // 12
    month = (d.month - 1 + months) % 12 + 1
    day = min(d.day, _days_in_month(year, month))
    return date(year, month, day)


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        nxt = date(year + 1, 1, 1)
    else:
        nxt = date(year, month + 1, 1)
    return (nxt - date(year, month, 1)).days


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * max(0.0, min(1.0, t))


def _archetype_fraction(
    archetype: str,
    params: dict[str, Any],
    week_pos: int,
    total_weeks: int,
    pr_cycle_change: float,
) -> tuple[float, float, float]:
    """Return breadth (0-1), depth (sessions per active user), pr cycle multiplier."""
    t = week_pos / max(total_weeks - 1, 1)
    curve = params["breadth_curve"]

    if curve == "rise":
        breadth = _lerp(params["breadth_start"], params["breadth_end"], t)
        depth = _lerp(params["depth_start"], params["depth_end"], t)
    elif curve == "mild_rise":
        breadth = _lerp(params["breadth_start"], params["breadth_end"], t)
        depth = params["depth"]
    elif curve == "flat":
        breadth = params.get("breadth", params.get("breadth_start", 0.5))
        if "depth_start" in params and "depth_end" in params:
            depth = _lerp(params["depth_start"], params["depth_end"], t)
        else:
            depth = params.get("depth", 5.0)
    elif curve == "peak_then_fall":
        peak_w = params["breadth_peak_week"]
        rel_week = week_pos + 1
        if rel_week <= peak_w:
            phase = rel_week / peak_w
            breadth = _lerp(params["breadth_start"], params.get("breadth_peak", 0.75), phase)
            depth = _lerp(params["depth_start"], params["depth_start"] * 1.05, phase)
        else:
            span = max(total_weeks - peak_w, 1)
            phase = (rel_week - peak_w) / span
            peak_b = params.get("breadth_peak", params["breadth_start"])
            breadth = _lerp(peak_b, params["breadth_end"], phase)
            depth = _lerp(params["depth_start"], params["depth_end"], phase)
    else:
        breadth = 0.5
        depth = 5.0

    t_clamped = max(0.0, min(1.0, t))
    cycle_mult = 1.0 + pr_cycle_change * t_clamped
    return breadth, depth, cycle_mult


def _applicable_week_indices(contract_start: date, total_weeks: int) -> list[int]:
    first_week = _first_full_week_start(contract_start)
    indices: list[int] = []
    for wi in range(1, total_weeks + 1):
        if _week_start(wi) >= first_week:
            indices.append(wi)
    return indices


def generate(config: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build accounts and weekly telemetry DataFrames (no file I/O)."""
    rng = np.random.default_rng(config["seed"])
    report_date = date.fromisoformat(config["report_date"])
    total_weeks = int(config["weeks"])

    account_rows: list[dict[str, Any]] = []
    telemetry_rows: list[dict[str, Any]] = []

    for idx, spec in enumerate(ACCOUNT_SPECS):
        archetype = spec["archetype"]
        params = ARCHETYPES[archetype]
        contract_start = spec["contract_start"]
        renewal_date = _add_months(contract_start, 12)
        last_qbr = report_date - timedelta(days=params["qbr_days_ago"])
        evaluating = archetype == "competitor_evaluation"

        account_rows.append(
            {
                "account_id": spec["account_id"],
                "name": spec["name"],
                "industry": spec["industry"],
                "region": spec["region"],
                "engineers": spec["engineers"],
                "seats_purchased": spec["seats_purchased"],
                "seat_tier": "Premium",
                "contract_start": contract_start,
                "renewal_date": renewal_date,
                "exec_sponsor": EXEC_SPONSORS[idx % len(EXEC_SPONSORS)],
                "sponsor_engaged": params["sponsor_engaged"],
                "last_qbr_date": last_qbr,
                "evaluating_alternative": evaluating,
                "archetype": archetype,
            }
        )

        week_indices = _applicable_week_indices(contract_start, total_weeks)
        n_account_weeks = len(week_indices)
        baseline_cycle = 35.0 + (idx % 6) * 4.0
        lo, hi = params["pr_cycle_change_pct"]
        pr_cycle_change = float(rng.uniform(lo, hi))

        for pos, wi in enumerate(week_indices):
            breadth, depth, cycle_mult = _archetype_fraction(
                archetype, params, pos, n_account_weeks, pr_cycle_change
            )
            noise_b = 1.0 + rng.uniform(-0.05, 0.05)
            breadth = float(np.clip(breadth * noise_b, 0.05, 0.99))

            wau_float = breadth * spec["seats_purchased"]
            wau = int(np.clip(round(wau_float * (1.0 + rng.uniform(-0.03, 0.03))), 0, spec["seats_purchased"]))

            depth_n = depth * (1.0 + rng.uniform(-0.05, 0.05))
            agent_sessions = int(max(0, round(wau * max(depth_n, 0.5))))

            pr_mult = 1.5 + (depth_n / 25.0) * 1.2
            prs_merged = int(max(0, round(wau * pr_mult * (1.0 + rng.uniform(-0.05, 0.05)))))

            cycle_hours = baseline_cycle * cycle_mult * (1.0 + rng.uniform(-0.05, 0.05))
            cycle_hours = float(np.clip(cycle_hours, 8.0, 120.0))

            ai_share = float(np.clip(0.15 + (depth_n / 22.0) * 0.65 + rng.uniform(-0.03, 0.03), 0.0, 1.0))

            defect_base = 0.05 - (cycle_mult - 1.0) * 0.08
            if archetype == "reorg_decline":
                defect_base += 0.02 * (pos / max(n_account_weeks - 1, 1))
            defect_escape_rate = float(np.clip(defect_base + rng.uniform(-0.01, 0.01), 0.02, 0.08))

            lambda_tickets = 3.0
            if archetype in ("champion_left", "reorg_decline"):
                if pos >= n_account_weeks // 2:
                    lambda_tickets = 8.0 + rng.uniform(0, 2)
            support_tickets = int(rng.poisson(lambda_tickets))

            telemetry_rows.append(
                {
                    "account_id": spec["account_id"],
                    "week_index": wi,
                    "week_start": _week_start(wi),
                    "weekly_active_users": wau,
                    "agent_sessions": agent_sessions,
                    "prs_merged": prs_merged,
                    "median_pr_cycle_hours": round(cycle_hours, 2),
                    "ai_assisted_pr_share": round(ai_share, 4),
                    "defect_escape_rate": round(defect_escape_rate, 4),
                    "support_tickets": support_tickets,
                }
            )

    accounts_df = pd.DataFrame(account_rows, columns=ACCOUNT_COLUMNS)
    telemetry_df = pd.DataFrame(telemetry_rows, columns=TELEMETRY_COLUMNS)
    return accounts_df, telemetry_df


def main() -> None:
    config = load_config()
    accounts_df, telemetry_df = generate(config)
    accounts_df.to_csv("data/accounts.csv", index=False)
    telemetry_df.to_csv("data/weekly_telemetry.csv", index=False)


if __name__ == "__main__":
    main()