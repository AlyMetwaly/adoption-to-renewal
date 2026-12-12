"""Build one self-contained HTML report from scores, flags and the value audit.

Run from the repo root:

    python -m src.build_report                      # writes output/report.html
    python -m src.build_report --out docs/sample_report.html

Every number in the report comes from the CSVs in data/ or from config.yaml.
Nothing is recomputed here except roll-ups (sums, counts, ranks).
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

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


def fmt_fte(value: float) -> str:
    return f"{value:.1f}" if value < 10 else f"{round(value):,}"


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


def prepare(
    config: dict[str, Any],
    accounts: pd.DataFrame,
    scores: pd.DataFrame,
    audit: pd.DataFrame,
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

    # Value audit rows, biggest modelled value first. Unmeasurable gains show as such.
    value_rows = []
    for _, r in df.sort_values("value_eur_base", ascending=False).iterrows():
        measurable = bool(r["measurable_gain"])
        value_rows.append(
            {
                "name": r["name"],
                "measurable": measurable,
                "cycle_change": f"{abs(r['cycle_change']):.0%} {'shorter' if r['cycle_change'] < 0 else 'longer'}",
                "fte": f"{fmt_fte(r['fte_unlocked_low'])} to {fmt_fte(r['fte_unlocked_high'])}",
                "value": f"{fmt_eur(r['value_eur_low'])} to {fmt_eur(r['value_eur_high'])}",
                "value_base": fmt_eur(r["value_eur_base"]),
                "licence": fmt_eur(r["licence_cost_eur"]),
                "roi": f"{fmt_x(r['roi_low'])} to {fmt_x(r['roi_high'])}",
                "roi_base": fmt_x(r["roi_base"]),
                "upper_bound": measurable and r["roi_base"] > ROI_SANITY_X,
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

    return {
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
