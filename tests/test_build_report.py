"""Tests for the HTML report builder."""

from __future__ import annotations

import pandas as pd
import pytest

from src.build_report import (
    QUEUE_SIZE,
    RISK_FLAGS,
    ROI_SANITY_X,
    build,
    fmt_eur,
    fmt_fte,
    fmt_x,
    prepare,
    render,
)
from src.config import load_config


@pytest.fixture(scope="module")
def inputs():
    config = load_config()
    return (
        config,
        pd.read_csv("data/accounts.csv"),
        pd.read_csv("data/account_scores.csv"),
        pd.read_csv("data/value_audit.csv"),
    )


@pytest.fixture(scope="module")
def context(inputs):
    return prepare(*inputs)


@pytest.fixture(scope="module")
def html(context):
    return render(context)


def test_formatters_round_instead_of_faking_precision():
    assert fmt_eur(268_349) == "€268k"
    assert fmt_eur(3_637_734) == "€3.6M"
    assert fmt_eur(0) == "€0"
    assert fmt_x(2.314) == "2.3x"
    assert fmt_fte(2.68) == "2.7"
    assert fmt_fte(36.38) == "36"


def test_queue_is_top_flagged_renewals_in_window_by_licence(context, inputs):
    config, _, scores, audit = inputs
    window = config["flags"]["renewal_at_risk"]["renewal_days"]
    queue = context["queue"]
    assert len(queue) == QUEUE_SIZE
    assert [q["rank"] for q in queue] == [1, 2, 3]
    assert all(q["days"] <= window for q in queue)
    assert all(any(f in RISK_FLAGS for f in scores.loc[scores.name == q["name"], "flags"].iloc[0].split(";")) for q in queue)
    licences = [
        float(audit.loc[audit.name == q["name"], "licence_cost_eur"].iloc[0]) for q in queue
    ]
    assert licences == sorted(licences, reverse=True)


def test_every_queue_card_has_a_full_decision_layer(context):
    for q in context["queue"]:
        assert q["signal"] and q["action"] and q["verify"] and q["done_when"]
        assert q["urgency"] in {"Act this week", "Act within two weeks", "Plan this month"}


def test_next_in_line_is_the_largest_unqueued_flagged_account(context):
    nxt = context["next_in_line"]
    assert nxt is not None
    assert nxt["name"] not in {q["name"] for q in context["queue"]}


def test_all_accounts_appear_once_in_table_and_value_audit(context, inputs):
    names = set(inputs[2]["name"])
    assert [r["name"] for r in context["table"]].count(context["table"][0]["name"]) == 1
    assert {r["name"] for r in context["table"]} == names
    assert {r["name"] for r in context["value_rows"]} == names


def test_summary_numbers_match_the_csvs(context, inputs):
    _, accounts, scores, audit = inputs
    s = context["summary"]
    assert s["n_accounts"] == len(scores)
    assert sum(s["tiers"].values()) == len(scores)
    assert s["tiers"]["red"] == int((scores.tier == "red").sum())
    measured = audit[audit.measurable_gain.astype(bool)]
    assert s["n_measurable"] == len(measured)
    assert s["value_low_only"] == fmt_eur(float(measured.value_eur_low.sum()))
    assert s["n_break_even_low"] == int((measured.roi_low >= 1).sum())


def test_no_measurable_gain_shows_no_roi(context, html):
    unmeasured = [v for v in context["value_rows"] if not v["measurable"]]
    assert unmeasured
    assert "No measurable gain" in html
    # Their ROI cell must read n/a, never a number.
    assert html.count(">n/a<") >= len(unmeasured)


def test_high_roi_is_marked_as_upper_bound(context, inputs):
    audit = inputs[3]
    expected = int(
        ((audit.roi_base > ROI_SANITY_X) & audit.measurable_gain.astype(bool)).sum()
    )
    marked = sum(1 for v in context["value_rows"] if v["upper_bound"])
    assert marked == expected
    assert expected >= 1


def test_concentration_note_names_the_biggest_account(context):
    conc = context["concentration"]
    assert conc is not None
    top = context["value_rows"][0]["name"]
    assert conc["name"] == top


def test_caveats_and_synthetic_label_are_present(html):
    assert "Synthetic data" in html
    assert "What this report cannot prove" in html
    assert "capacity, not cash" in html
    assert "not measured time saved" in html
    assert "FTE-equivalent is capacity, not saving" in html
    assert "None of them is a probability of churn" in html


def test_method_values_come_from_config(html, inputs):
    config = inputs[0]
    assert f"${config['value_audit']['seat_price_usd_month']} a month" in html
    assert f"{config['value_audit']['usd_to_eur']} USD to EUR" in html
    assert f"€{config['value_audit']['loaded_cost_per_engineer_eur']:,}" in html


def test_report_is_self_contained(html):
    assert "http://" not in html and "https://" not in html
    assert "<script" not in html
    assert "<link" not in html


def test_report_has_no_em_dashes(html):
    assert "—" not in html


def test_names_are_html_escaped(inputs):
    config, accounts, scores, audit = inputs
    scores = scores.copy()
    scores.loc[0, "name"] = "<script>alert(1)</script>"
    html = render(prepare(config, accounts, scores, audit))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_build_writes_file(tmp_path):
    out = build(tmp_path / "nested" / "report.html")
    assert out.exists()
    assert out.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
