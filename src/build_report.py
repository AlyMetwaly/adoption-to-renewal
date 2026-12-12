"""Build one self-contained HTML report from scores, flags and the value audit.

Run from the repo root:

    python -m src.build_report                      # writes output/report.html
    python -m src.build_report --out docs/sample_report.html

Every number in the report comes from the CSVs in data/ or from config.yaml.
Nothing is recomputed here except roll-ups (sums, counts, ranks).
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from src.config import load_config

TEMPLATE_DIR = Path(__file__).parent / "templates"

# Flags that put a renewal in play. Silent churn and expansion are watched, not queued.
RISK_FLAGS = ("renewal_at_risk", "competitive_risk", "champion_risk")
QUEUE_SIZE = 3
# A modelled ROI above this is shown as an upper bound, not a forecast.
ROI_SANITY_X = 10.0
# One account above this share of the modelled total gets a concentration note.
CONCENTRATION_SHARE = 0.40

FLAG_LABEL = {
    "renewal_at_risk": "Renewal at risk",
    "competitive_risk": "Competitive risk",
    "champion_risk": "Champion risk",
    "silent_churn": "Silent churn",
    "expansion_signal": "Expansion signal",
}

# Every flag is a hypothesis. These say what to check before acting on it.
VERIFY = {
    "renewal_at_risk": "Confirm with the account lead that the usage drop is not a reorg or a reporting artefact.",
    "competitive_risk": "Confirm which workflow the alternative is being tested on, and who sponsors the test.",
    "champion_risk": "Confirm whether the sponsor left, moved or only went quiet.",
    "silent_churn": "Check whether seat use shows up in delivery metrics, or only in logins.",
    "expansion_signal": "Confirm budget owner and seat demand before quoting.",
}

# What "handled" looks like, so the action has an end state.
DONE_WHEN = {
    "renewal_at_risk": "A save plan with dated milestones, agreed with the sponsor, before the renewal date.",
    "competitive_risk": "A value review held with the economic buyer, with a head-to-head on their top workflow.",
    "champion_risk": "A named, engaged sponsor and a QBR on the calendar.",
}


def fmt_eur(value: float) -> str:
    """Round to a readable euro figure: EUR 268k, EUR 3.6M."""
    if value <= 0:
        return "€0"
    if value >= 1_000_000:
        return f"€{value / 1_000_000:.1f}M"
    return f"€{round(value / 1000):,}k"


def fmt_x(value: float) -> str:
    return f"{value:.1f}x"


def roi_of(row: pd.Series, case: str) -> float:
    """ROI from the unrounded euro value, not from the two-decimal CSV column."""
    licence = float(row["licence_cost_eur"])
    return float(row[f"value_eur_{case}"]) / licence if licence else 0.0


def fmt_fte(value: float) -> str:
    return f"{value:.1f}" if value < 10 else f"{round(value):,}"


def spark(
    values: list[float],
    fmt: str,
    window: int = 4,
    width: int = 240,
    height: int = 64,
) -> Markup:
    """Inline SVG line chart. The first and last `window` weeks are shaded."""
    if len(values) < 2:
        return Markup("")
    pad_l, pad_r, pad_t, pad_b = 4, 4, 8, 14
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    lo -= span * 0.1
    hi += span * 0.1
    n = len(values)

    def px(i: int) -> float:
        return pad_l + (width - pad_l - pad_r) * i / (n - 1)

    def py(v: float) -> float:
        return pad_t + (height - pad_t - pad_b) * (1 - (v - lo) / (hi - lo))

    pts = " ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in enumerate(values))
    area = f"{px(0):.1f},{height - pad_b} {pts} {px(n - 1):.1f},{height - pad_b}"
    base_w = px(window - 1) - px(0)
    rec_x = px(n - window)
    rec_w = px(n - 1) - rec_x
    first, last = values[0], values[-1]
    svg = (
        f'<svg class="spark" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Weekly trend, {fmt.format(first)} to {fmt.format(last)}">'
        f'<rect class="band" x="{px(0):.1f}" y="{pad_t}" width="{base_w:.1f}" '
        f'height="{height - pad_t - pad_b}"/>'
        f'<rect class="band" x="{rec_x:.1f}" y="{pad_t}" width="{rec_w:.1f}" '
        f'height="{height - pad_t - pad_b}"/>'
        f'<polygon class="area" points="{area}"/>'
        f'<polyline class="line" points="{pts}"/>'
        f'<circle class="dot" cx="{px(n - 1):.1f}" cy="{py(last):.1f}" r="3"/>'
        f'<text class="lbl" x="{px(0):.1f}" y="{height - 2}">{fmt.format(first)}</text>'
        f'<text class="lbl end" x="{px(n - 1):.1f}" y="{height - 2}">{fmt.format(last)}</text>'
        "</svg>"
    )
    return Markup(svg)


def _flags_of(raw: Any) -> list[str]:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return []
    return [f for f in str(raw).split(";") if f]


def _urgency(days: int) -> str:
    if days <= 45:
        return "Act this week"
    if days <= 90:
        return "Act within two weeks"
    return "Plan this month"


def _merge(
    accounts: pd.DataFrame, scores: pd.DataFrame, audit: pd.DataFrame
) -> pd.DataFrame:
    acc_cols = [
        "account_id",
        "industry",
        "region",
        "engineers",
        "seats_purchased",
        "renewal_date",
        "sponsor_engaged",
    ]
    # Scores already carry name and cycle_change; keep the audit's other columns.
    audit_cols = ["account_id"] + [
        c for c in audit.columns if c != "account_id" and c not in scores.columns
    ]
    df = scores.merge(accounts[acc_cols], on="account_id", how="left")
    df = df.merge(audit[audit_cols], on="account_id", how="left")
    df["flag_list"] = df["flags"].map(_flags_of)
    return df


def _facts(row: pd.Series, qbr_stale_days: int) -> list[str]:
    facts: list[str] = []
    if row["days_since_qbr"] > qbr_stale_days:
        facts.append(f"No QBR for {int(row['days_since_qbr'])} days")
    if not bool(row["sponsor_engaged"]):
        facts.append("Sponsor not engaged")
    if not bool(row["measurable_gain"]):
        facts.append("No measurable PR cycle-time gain yet, so no value case")
    facts.append(f"{row['recent_breadth']:.0%} of purchased seats active")
    return facts


def _queue_item(row: pd.Series, rank: int, qbr_stale_days: int) -> dict[str, Any]:
    flag = row["top_flag"]
    return {
        "rank": rank,
        "name": row["name"],
        "context": f"{row['industry']}, {row['region']}, {int(row['engineers']):,} engineers",
        "tier": row["tier"],
        "score": round(row["score"]),
        "days": int(row["days_to_renewal"]),
        "renewal_date": row["renewal_date"],
        "licence": fmt_eur(row["licence_cost_eur"]),
        "urgency": _urgency(int(row["days_to_renewal"])),
        "flags": [FLAG_LABEL[f] for f in row["flag_list"]],
        "flag_items": [
            {"label": FLAG_LABEL[f], "rule": FLAG_RULE[f]} for f in row["flag_list"]
        ],
        "id": row["account_id"],
        "brief": "",
        "signal": row["top_why"],
        "action": row["top_next_action"],
        "verify": VERIFY.get(flag, ""),
        "facts": _facts(row, qbr_stale_days),
        "done_when": DONE_WHEN.get(flag, ""),
    }


def _sort_key(row: pd.Series, window: int) -> tuple[int, float]:
    flags = row["flag_list"]
    at_risk = any(f in RISK_FLAGS for f in flags)
    if at_risk and row["days_to_renewal"] <= window:
        bucket = 0
    elif at_risk:
        bucket = 1
    elif "silent_churn" in flags:
        bucket = 2
    else:
        bucket = 3
    return (bucket, float(row["score"]))


PART_LABEL = {
    "breadth": "Breadth",
    "depth": "Depth",
    "outcome": "Outcome",
    "quality": "Quality",
    "relationship": "Relationship",
}

FLAG_RULE = {
    "renewal_at_risk": "Red tier with a renewal inside the window.",
    "competitive_risk": "Evaluating an alternative with a renewal inside the window.",
    "champion_risk": "Seat breadth fell sharply, or the executive sponsor is not engaged.",
    "silent_churn": "Seats look busy, but depth of use and PR cycle time are flat.",
    "expansion_signal": "Strong adoption or many engineers per seat, outside the red tier.",
}


def _flag_key(raw: Any) -> str:
    return raw if isinstance(raw, str) and raw else ""


def _groups(row: pd.Series, queued: bool) -> list[str]:
    flags = row["flag_list"]
    groups = []
    if queued:
        groups.append("queue")
    if any(f in RISK_FLAGS for f in flags):
        groups.append("risk")
    if "silent_churn" in flags:
        groups.append("silent")
    if "expansion_signal" in flags:
        groups.append("expansion")
    if not flags:
        groups.append("steady")
    return groups


def _detail(
    row: pd.Series,
    telemetry: pd.DataFrame | None,
    weights: dict[str, float],
    qbr_stale: int,
) -> dict[str, Any]:
    flag = _flag_key(row["top_flag"])
    seats = int(row["seats_purchased"])
    seat_chart: Markup | str = ""
    cycle_chart: Markup | str = ""
    if telemetry is not None:
        t = telemetry[telemetry["account_id"] == row["account_id"]].sort_values("week_index")
        seat_chart = spark([float(x) / seats for x in t["weekly_active_users"]], "{:.0%}")
        cycle_chart = spark([float(x) for x in t["median_pr_cycle_hours"]], "{:.0f}h")
    parts = [
        {
            "label": PART_LABEL[k],
            "pts": round(float(row[f"{k}_pts"]), 1),
            "max": weights[k],
            "pct": round(100 * float(row[f"{k}_pts"]) / weights[k]),
        }
        for k in PART_LABEL
    ]
    facts = _facts(row, qbr_stale)
    verify = VERIFY.get(flag, "No flag raised. Keep the regular QBR rhythm.")
    done = DONE_WHEN.get(flag, "")
    brief_lines = [
        f"{row['name']} ({row['industry']}, {row['region']}): {str(row['tier']).capitalize()} {round(row['score'])}, "
        f"renews in {int(row['days_to_renewal'])} days, licence {fmt_eur(row['licence_cost_eur'])}",
        f"Signal: {row['top_why'] if isinstance(row['top_why'], str) else 'none'}",
        f"Action: {row['top_next_action'] if isinstance(row['top_next_action'], str) else 'Keep the regular QBR rhythm.'}",
        f"Verify first: {verify}",
    ]
    if done:
        brief_lines.append(f"Done when: {done}")
    brief_lines.append("Facts: " + "; ".join(facts))
    return {
        "parts": parts,
        "seat_chart": seat_chart,
        "cycle_chart": cycle_chart,
        "facts": facts,
        "verify": verify,
        "done_when": done,
        "flag_rules": [
            {"label": FLAG_LABEL[f], "rule": FLAG_RULE[f]} for f in row["flag_list"]
        ],
        "talk_track": row["cfo_talk_track"] if isinstance(row["cfo_talk_track"], str) else "",
        "brief": "\n".join(brief_lines),
        "licence": fmt_eur(row["licence_cost_eur"]),
        "sponsor": "Engaged" if bool(row["sponsor_engaged"]) else "Not engaged",
        "seats": f"{seats:,}",
        "engineers": f"{int(row['engineers']):,}",
        "renewal_date": row["renewal_date"],
        "cycle_change": f"{abs(row['cycle_change']):.0%} {'shorter' if row['cycle_change'] < 0 else 'longer'}",
    }


def _account_json(row: pd.Series, config: dict[str, Any], queue_rank: int | None) -> dict[str, Any]:
    ve = config["value_audit"]
    measurable = bool(row["measurable_gain"])
    diff = float(row["baseline_cycle_hours"]) - float(row["recent_cycle_hours"])
    hours_default = (
        min(float(ve["max_hours_saved_per_week"]), diff * float(ve["hours_saved_factor"]))
        if measurable
        else 0.0
    )
    return {
        "id": str(row["account_id"]),
        "name": str(row["name"]),
        "tier": str(row["tier"]),
        "score": round(float(row["score"])),
        "days": int(row["days_to_renewal"]),
        "flags": list(row["flag_list"]),
        "queue_rank": queue_rank,
        "licence": float(row["licence_cost_eur"]),
        "measurable": measurable,
        "baseline_h": float(row["baseline_cycle_hours"]),
        "recent_h": float(row["recent_cycle_hours"]),
        "hours_default": hours_default,
        "fte_base": float(row["fte_unlocked_base"]),
        "value_base": float(row["value_eur_base"]),
    }


def _radar(df: pd.DataFrame, queue_ids: set[str], config: dict[str, Any], window: int) -> dict[str, Any]:
    width, height = 760, 430
    ml, mr, mt, mb = 58, 24, 40, 54
    max_days = max(30, int(math.ceil(float(df["days_to_renewal"].max()) / 30.0) * 30))
    pw, ph = width - ml - mr, height - mt - mb
    max_lic = float(df["licence_cost_eur"].max())

    def x_of(days: float) -> float:
        return ml + pw * days / max_days

    def y_of(score: float) -> float:
        return mt + ph * (1 - score / 100.0)

    pts = []
    for _, r in df.sort_values("licence_cost_eur", ascending=False).iterrows():
        radius = 6 + 18 * math.sqrt(float(r["licence_cost_eur"]) / max_lic)
        pts.append(
            {
                "id": r["account_id"],
                "name": r["name"],
                "tier": r["tier"],
                "cx": round(x_of(float(r["days_to_renewal"])), 1),
                "cy": round(y_of(float(r["score"])), 1),
                "r": round(radius, 1),
                "queued": r["account_id"] in queue_ids,
                "flagged": bool(r["flag_list"]),
                "tip": (
                    f"{r['name']}: {str(r['tier']).capitalize()} {round(r['score'])}, "
                    f"renews in {int(r['days_to_renewal'])} days, {fmt_eur(r['licence_cost_eur'])} licence"
                    + (
                        ", " + ", ".join(FLAG_LABEL[f].lower() for f in r["flag_list"])
                        if r["flag_list"]
                        else ""
                    )
                ),
            }
        )
    # Label the queued bubbles, alternating above and below so neighbours do not collide.
    queued_pts = sorted((p for p in pts if p["queued"]), key=lambda p: p["cx"])
    for i, p in enumerate(queued_pts):
        above = i % 2 == 0
        p["label_x"] = p["cx"]
        p["label_y"] = round(p["cy"] - p["r"] - 7 if above else p["cy"] + p["r"] + 15, 1)
    tiers = config["scoring"]["tiers"]
    return {
        "w": width,
        "h": height,
        "ml": ml,
        "mt": mt,
        "pw": pw,
        "ph": ph,
        "bottom": mt + ph,
        "right": ml + pw,
        "points": pts,
        "xticks": [
            {"x": round(x_of(d), 1), "label": d} for d in range(0, max_days + 1, 30)
        ],
        "yticks": [{"y": round(y_of(v), 1), "label": v} for v in (0, 25, 50, 75, 100)],
        "window_x": round(x_of(window), 1),
        "window_days": window,
        "y_green": round(y_of(float(tiers["green_min"])), 1),
        "y_amber": round(y_of(float(tiers["amber_min"])), 1),
        "green_min": tiers["green_min"],
        "amber_min": tiers["amber_min"],
    }


def prepare(
    config: dict[str, Any],
    accounts: pd.DataFrame,
    scores: pd.DataFrame,
    audit: pd.DataFrame,
    telemetry: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Turn the CSVs into the context the template renders."""
    df = _merge(accounts, scores, audit)
    window = int(config["flags"]["renewal_at_risk"]["renewal_days"])
    qbr_stale = int(config["scoring"]["qbr_stale_days"])
    ve = config["value_audit"]

    at_risk = df[df["flag_list"].map(lambda fl: any(f in RISK_FLAGS for f in fl))]
    in_window = at_risk[at_risk["days_to_renewal"] <= window]
    queue_rows = in_window.sort_values("licence_cost_eur", ascending=False).head(QUEUE_SIZE)
    queue = [
        _queue_item(r, i + 1, qbr_stale) for i, (_, r) in enumerate(queue_rows.iterrows())
    ]
    queue_ids = set(queue_rows["account_id"])

    rest = at_risk[~at_risk["account_id"].isin(queue_ids)]
    next_in_line = None
    if len(rest):
        r = rest.sort_values("licence_cost_eur", ascending=False).iloc[0]
        next_in_line = {
            "name": r["name"],
            "licence": fmt_eur(r["licence_cost_eur"]),
            "days": int(r["days_to_renewal"]),
            "flag": FLAG_LABEL[r["top_flag"]].lower(),
            "outside_window": int(r["days_to_renewal"]) > window,
        }

    ordered = sorted(
        (r for _, r in df.iterrows()), key=lambda r: _sort_key(r, window)
    )
    table = []
    for r in ordered:
        table.append(
            {
                "id": r["account_id"],
                "flag_keys": r["flag_list"],
                "flag_items": [
                    {"label": FLAG_LABEL[f], "rule": FLAG_RULE[f]} for f in r["flag_list"]
                ],
                "groups": _groups(r, r["account_id"] in queue_ids),
                "detail": _detail(r, telemetry, config["scoring"]["weights"], qbr_stale),
                "name": r["name"],
                "context": f"{r['industry']}, {r['region']}",
                "tier": r["tier"],
                "score": round(r["score"]),
                "days": int(r["days_to_renewal"]),
                "flags": [FLAG_LABEL[f] for f in r["flag_list"]],
                "why": r["top_why"] if isinstance(r["top_why"], str) else "No flag raised",
                "action": r["top_next_action"]
                if isinstance(r["top_next_action"], str)
                else "Keep the regular QBR rhythm.",
                "queued": r["account_id"] in queue_ids,
            }
        )

    group_counts = {"all": len(table)}
    for g in ("queue", "risk", "silent", "expansion", "steady"):
        group_counts[g] = sum(1 for t in table if g in t["groups"])
    by_id = {t["id"]: t for t in table}
    for q in queue:
        q["brief"] = by_id[q["id"]]["detail"]["brief"]

    # Value audit rows, biggest modelled value first. Unmeasurable gains show as such.
    value_rows = []
    for _, r in df.sort_values("value_eur_base", ascending=False).iterrows():
        measurable = bool(r["measurable_gain"])
        value_rows.append(
            {
                "id": r["account_id"],
                "fte_low": fmt_fte(r["fte_unlocked_low"]),
                "fte_base": fmt_fte(r["fte_unlocked_base"]),
                "fte_high": fmt_fte(r["fte_unlocked_high"]),
                "value_low": fmt_eur(r["value_eur_low"]),
                "value_high": fmt_eur(r["value_eur_high"]),
                "roi_low": fmt_x(roi_of(r, "low")),
                "roi_high": fmt_x(roi_of(r, "high")),
                "breakeven": (
                    f"{min(1.0, r['licence_cost_eur'] / r['value_eur_low']):.0%}"
                    if measurable and r["value_eur_low"] > 0 and r["licence_cost_eur"] < r["value_eur_low"]
                    else ("never" if measurable else "n/a")
                ),
                "name": r["name"],
                "measurable": measurable,
                "cycle_change": f"{abs(r['cycle_change']):.0%} {'shorter' if r['cycle_change'] < 0 else 'longer'}",
                "fte": f"{fmt_fte(r['fte_unlocked_low'])} to {fmt_fte(r['fte_unlocked_high'])}",
                "value": f"{fmt_eur(r['value_eur_low'])} to {fmt_eur(r['value_eur_high'])}",
                "value_base": fmt_eur(r["value_eur_base"]),
                "licence": fmt_eur(r["licence_cost_eur"]),
                "roi": f"{fmt_x(roi_of(r, 'low'))} to {fmt_x(roi_of(r, 'high'))}",
                "roi_base": fmt_x(roi_of(r, "base")),
                "upper_bound": measurable and roi_of(r, "base") > ROI_SANITY_X,
                "expansion": fmt_eur(r["expansion_arr_eur"]) if r["expansion_arr_eur"] > 0 else "",
                "talk_track": r["cfo_talk_track"],
            }
        )

    measured = df[df["measurable_gain"].astype(bool)]
    total_base = float(measured["value_eur_base"].sum())
    concentration = None
    if total_base > 0:
        top = measured.sort_values("value_eur_base", ascending=False).iloc[0]
        share = float(top["value_eur_base"]) / total_base
        if share > CONCENTRATION_SHARE:
            concentration = {"name": top["name"], "share": f"{share:.0%}"}

    # Talk tracks only for accounts with a value story or an open intervention.
    track_ids = queue_ids | set(measured["account_id"])
    talk_tracks = [
        {"name": r["name"], "text": r["cfo_talk_track"], "queued": r["account_id"] in queue_ids}
        for _, r in df.sort_values("value_eur_base", ascending=False).iterrows()
        if r["account_id"] in track_ids and isinstance(r["cfo_talk_track"], str)
    ]

    seats = float(df["seats_purchased"].sum())
    active_seats = float((df["recent_breadth"] * df["seats_purchased"]).sum())
    tiers = df["tier"].value_counts().to_dict()
    summary = {
        "n_break_even_low": int((measured["roi_low"] >= 1.0).sum()),
        "seat_use": f"{active_seats / seats:.0%}" if seats else "n/a",
        "value_low_only": fmt_eur(float(measured["value_eur_low"].sum())),
        "roi_low_portfolio": fmt_x(
            float(measured["value_eur_low"].sum()) / float(measured["licence_cost_eur"].sum())
        )
        if len(measured)
        else "n/a",
        "n_accounts": len(df),
        "tiers": {t: int(tiers.get(t, 0)) for t in ("red", "amber", "green")},
        "n_at_risk": len(at_risk),
        "n_in_window": len(in_window),
        "window": window,
        "queue_licence": fmt_eur(float(queue_rows["licence_cost_eur"].sum())),
        "total_licence": fmt_eur(float(df["licence_cost_eur"].sum())),
        "n_measurable": len(measured),
        "value_low": fmt_eur(float(measured["value_eur_low"].sum())),
        "value_high": fmt_eur(float(measured["value_eur_high"].sum())),
        "measured_licence": fmt_eur(float(measured["licence_cost_eur"].sum())),
        "expansion_arr": fmt_eur(float(df["expansion_arr_eur"].sum())),
        "n_expansion": int((df["expansion_arr_eur"] > 0).sum()),
    }

    sc = config["scoring"]
    method = {
        "weights": sc["weights"],
        "green_min": sc["tiers"]["green_min"],
        "amber_min": sc["tiers"]["amber_min"],
        "baseline_weeks": config["windows"]["baseline_weeks"],
        "recent_weeks": config["windows"]["recent_weeks"],
        "min_change": f"{ve['min_measurable_change']:.0%}",
        "hours_factor": ve["hours_saved_factor"],
        "max_hours": ve["max_hours_saved_per_week"],
        "weeks_per_year": ve["working_weeks_per_year"],
        "loaded_cost": f"€{ve['loaded_cost_per_engineer_eur']:,}",
        "sens_low": ve["sensitivity_low"],
        "sens_high": ve["sensitivity_high"],
        "seat_price": ve["seat_price_usd_month"],
        "fx": ve["usd_to_eur"],
        "roi_sanity": int(ROI_SANITY_X),
        "qbr_stale_days": qbr_stale,
        "silent_breadth_min": f"{config['flags']['silent_churn']['breadth_min']:.0%}",
        "silent_flat_band": f"{config['flags']['silent_churn']['flat_band']:.0%}",
        "champion_drop": f"{config['flags']['champion_risk']['breadth_drop']:.0%}",
        "champion_weeks": config["flags"]["champion_risk"]["lookback_weeks"],
        "renewal_days": window,
        "expansion_breadth": f"{config['flags']['expansion_signal']['breadth_min']:.0%}",
        "expansion_ratio": config["flags"]["expansion_signal"]["engineers_to_seats_ratio"],
    }

    queue_rank = {a["account_id"]: i + 1 for i, (_, a) in enumerate(queue_rows.iterrows())}
    data = {
        "asof": str(config["report_date"]),
        "params": {
            "factor": float(ve["hours_saved_factor"]),
            "cap": float(ve["max_hours_saved_per_week"]),
            "loaded": float(ve["loaded_cost_per_engineer_eur"]),
            "sens": {
                "low": float(ve["sensitivity_low"]),
                "base": 1.0,
                "high": float(ve["sensitivity_high"]),
            },
            "roi_sanity": ROI_SANITY_X,
            "window": window,
        },
        "accounts": [
            _account_json(r, config, queue_rank.get(r["account_id"]))
            for _, r in df.iterrows()
        ],
    }
    soonest = int(in_window["days_to_renewal"].min()) if len(in_window) else None
    hero = {
        "headline": (
            f"{len(in_window)} accounts renew inside {window} days with a risk flag."
            if len(in_window)
            else "No flagged account renews inside the window."
        ),
        "soonest": soonest,
        "queue_licence": summary["queue_licence"],
    }

    return {
        "data": data,
        "group_counts": group_counts,
        "hero": hero,
        "radar": _radar(df, queue_ids, config, window),
        "report_date": str(config["report_date"]),
        "summary": summary,
        "queue": queue,
        "next_in_line": next_in_line,
        "table": table,
        "value_rows": value_rows,
        "talk_tracks": talk_tracks,
        "concentration": concentration,
        "method": method,
    }


def render(context: dict[str, Any]) -> str:
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    return env.get_template("report.html.j2").render(**context)


def build(
    out_path: str | Path = "output/report.html",
    data_dir: str | Path = "data",
    config_path: str = "config.yaml",
) -> Path:
    config = load_config(config_path)
    data = Path(data_dir)
    context = prepare(
        config,
        pd.read_csv(data / "accounts.csv"),
        pd.read_csv(data / "account_scores.csv"),
        pd.read_csv(data / "value_audit.csv"),
        pd.read_csv(data / "weekly_telemetry.csv"),
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(context), encoding="utf-8")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the HTML report.")
    parser.add_argument("--out", default="output/report.html")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()
    path = build(args.out, args.data_dir, args.config)
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
