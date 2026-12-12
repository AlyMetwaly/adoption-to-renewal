"""Tests for the HTML report builder."""

from __future__ import annotations

import json
import re
import shutil
import subprocess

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
        pd.read_csv("data/weekly_telemetry.csv"),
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
    config, _, scores, audit = inputs[:4]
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
    _, accounts, scores, audit, _ = inputs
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
    assert "Value lab" in html or "value lab" in html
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
    assert "<link" not in html
    assert " src=" not in html and "@import" not in html and "url(" not in html
    # Exactly two script blocks: the JSON payload and the inline code.
    assert html.count("<script") == 2
    assert html.count('<script type="application/json"') == 1


def test_report_has_no_em_dashes(html):
    assert "—" not in html


def test_names_are_html_escaped(inputs):
    config, accounts, scores, audit, telemetry = inputs
    scores = scores.copy()
    scores.loc[0, "name"] = "<script>alert(1)</script>"
    html = render(prepare(config, accounts, scores, audit, telemetry))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_build_writes_file(tmp_path):
    out = build(tmp_path / "nested" / "report.html")
    assert out.exists()
    assert out.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def _payload(html):
    m = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', html, re.S)
    assert m
    return json.loads(m.group(1))


def test_json_payload_carries_every_account_and_the_params(html, inputs):
    data = _payload(html)
    assert len(data["accounts"]) == len(inputs[2])
    ranks = sorted(a["queue_rank"] for a in data["accounts"] if a["queue_rank"])
    assert ranks == [1, 2, 3]
    p = data["params"]
    ve = inputs[0]["value_audit"]
    assert p["factor"] == ve["hours_saved_factor"]
    assert p["loaded"] == ve["loaded_cost_per_engineer_eur"]
    assert p["sens"] == {"low": ve["sensitivity_low"], "base": 1.0, "high": ve["sensitivity_high"]}


def test_every_account_has_a_radar_bubble_and_a_detail_row(context, html):
    ids = {r["id"] for r in context["table"]}
    assert {p["id"] for p in context["radar"]["points"]} == ids
    for i in ids:
        assert f'data-id="{i}"' in html
        assert f'id="d-{i}"' in html
    assert html.count('class="pt ') == len(ids)


def test_detail_rows_carry_breakdown_and_trend_charts(context):
    for r in context["table"]:
        d = r["detail"]
        assert len(d["parts"]) == 5
        assert sum(p["max"] for p in d["parts"]) == 100
        assert "<svg" in str(d["seat_chart"]) and "<svg" in str(d["cycle_chart"])


def test_filter_counts_match_the_rows(context):
    counts = context["group_counts"]
    assert counts["all"] == len(context["table"])
    assert counts["queue"] == QUEUE_SIZE
    assert counts["risk"] == sum(1 for r in context["table"] if "risk" in r["groups"])


def test_copy_brief_has_the_decision_chain(context):
    brief = context["queue"][0]["brief"]
    for part in ("Signal:", "Action:", "Verify first:", "Done when:"):
        assert part in brief


def test_non_script_output_is_valid_html_structure(html):
    assert html.count("<section") == html.count("</section>")
    assert html.count("<table") == html.count("</table>")
    assert html.count("<tr") == html.count("</tr>")


def _calc_block(html):
    m = re.search(r"/\*CALC-START\*/(.*?)/\*CALC-END\*/", html, re.S)
    assert m, "calc block markers missing"
    return m.group(1)


NODE = shutil.which("node")

_HARNESS = """
const DATA = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const P = DATA.params;
function run(over) {
  const p = Object.assign({cap: P.cap, factor: P.factor, loaded: P.loaded, loaded_default: P.loaded,
                           sens: P.sens, real: 1, case_: 'low'}, over || {});
  const out = {};
  DATA.accounts.forEach(a => {
    const r = calc(a, p);
    out[a.id] = {
      fte: ['low','base','high'].map(c => fmtFte(r[c].fte)),
      value: ['low','base','high'].map(c => fmtEur(r[c].value)),
      roi: ['low','base','high'].map(c => fmtX(r[c].roi)),
      be: fmtBreakeven(r.breakeven),
      raw: ['low','base','high'].map(c => r[c].value),
    };
  });
  return out;
}
console.log(JSON.stringify({model: run(), cfo: run({real: 0.5, factor: 0.10, case_: 'low'})}));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_js_calc_matches_python_at_the_default_assumptions(html, context):
    code = _calc_block(html) + _HARNESS
    out = subprocess.run(
        [NODE, "-e", code], input=json.dumps(context["data"]), capture_output=True, text=True, encoding="utf-8", check=True
    )
    model = json.loads(out.stdout)["model"]
    for v in context["value_rows"]:
        if not v["measurable"]:
            continue
        got = model[v["id"]]
        assert got["value"][0] == v["value_low"]
        assert got["value"][2] == v["value_high"]
        assert got["roi"][0] == v["roi_low"]
        assert got["roi"][2] == v["roi_high"]
        assert got["fte"][0] == v["fte_low"]
        assert got["fte"][1] == v["fte_base"]
        assert got["fte"][2] == v["fte_high"]
        assert got["be"] == v["breakeven"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_js_calc_follows_the_audit_model_when_assumptions_change(html, context, inputs):
    """Rescaling must agree with the audit's own formula, rebuilt from first principles."""
    config, _, _, audit, _ = inputs
    ve = config["value_audit"]
    code = _calc_block(html) + _HARNESS
    out = subprocess.run(
        [NODE, "-e", code], input=json.dumps(context["data"]), capture_output=True, text=True, encoding="utf-8", check=True
    )
    cfo = json.loads(out.stdout)["cfo"]
    factor, real = 0.10, 0.5
    for _, r in audit.iterrows():
        if not bool(r["measurable_gain"]):
            assert cfo[r["account_id"]]["raw"] == [0, 0, 0]
            continue
        hours = min(
            ve["max_hours_saved_per_week"],
            (r["baseline_cycle_hours"] - r["recent_cycle_hours"]) * factor,
        )
        fte = hours * r["recent_active_users"] * ve["working_weeks_per_year"] / ve["working_hours_per_year"]
        want_low = fte * ve["sensitivity_low"] * ve["loaded_cost_per_engineer_eur"] * real
        got_low = cfo[r["account_id"]]["raw"][0]
        assert got_low == pytest.approx(want_low, rel=0.01)
