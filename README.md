# Adoption to Renewal

Account health scoring, renewal-risk flags and CFO value audits for AI coding-assistant rollouts. Synthetic data.

Raw usage counts and one-off survey sentiment rarely predict whether an enterprise account will renew. This demo uses telemetry on adoption breadth, depth of use, delivery outcomes, and sponsor engagement to score account health and surface renewal risk before it shows up in a churn report. It then turns the signals into decisions: a ranked action queue, what to verify first, and what done looks like. It also prices the gain in a way a skeptical CFO can check.

**Status:** v1. Scoring, flags, value audit and the HTML report are built and tested.

## See the result

**[View the report](https://alymetwaly.github.io/adoption-to-renewal/sample_report.html)**. The data is synthetic: 15 invented accounts.

[![First screen of the report: headline, key figures and the start of the renewal radar](docs/img/report-first-screen.png)](https://alymetwaly.github.io/adoption-to-renewal/sample_report.html)

The same file is in the repo as [`docs/sample_report.html`](docs/sample_report.html). It is one self-contained page: a small inline script and nothing loaded from the web, so it also works offline.

What you can do on the page:

- **Renewal radar.** Every account plotted by health score against days to renewal. Hover, tab or click a bubble to read the account.
- **Action queue.** The three accounts to act on first, each with signal, action, what to verify first and what done looks like. Copy a brief for any account.
- **Account explorer.** Filter, search (press `/`), sort and open any row for the score breakdown, 26-week seat and cycle-time trends, and the CFO talk track.
- **Value lab.** Switch the low, base or high case and change three assumptions: the share of the gain that is real, the hours saved per cycle hour cut, and the loaded cost per engineer. The ROI chart, the table and the verdict update live. Presets include a skeptical-CFO view. Copy a link to share a scenario.
- Light and dark themes, keyboard access, and a print layout.

## How to run

Create a virtual environment, install dependencies, and run the test suite:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest
```

Build the data, the scores, the audit and the report, in this order:

```bash
python -m src.generate_data
python -m src.score
python -m src.value_audit
python -m src.build_report            # writes output/report.html
python -m src.build_report --out docs/sample_report.html
```

The data is seeded (`seed` in `config.yaml`), so every run gives the same files.

## Data

- `data/accounts.csv`: account_id, name, industry, region, engineers, seats_purchased, seat_tier, contract_start, renewal_date, exec_sponsor, sponsor_engaged, last_qbr_date, evaluating_alternative, archetype.
- `data/weekly_telemetry.csv`: account_id, week_index, week_start, weekly_active_users, agent_sessions, prs_merged, median_pr_cycle_hours, ai_assisted_pr_share, defect_escape_rate, support_tickets.
- `data/account_scores.csv`, `data/account_flags.csv`: output of `src.score`.
- `data/value_audit.csv`: output of `src.value_audit`.

Account names are invented. Any resemblance to real companies is unintended.

## How scoring works

Health scores combine five components from recent telemetry versus an early baseline window: **breadth** (seat adoption, 25 pts), **depth** (agent sessions per active user, 20 pts), **outcome** (PR cycle-time change, 25 pts), **quality** (defect escape-rate change, 10 pts) and **relationship** (sponsor engagement and QBR recency, 20 pts). Tier is green, amber or red from configured cutoffs.

Risk flags: **renewal_at_risk** (red tier with renewal soon), **competitive_risk** (flagged as evaluating an alternative near renewal), **champion_risk** (sharp breadth drop and/or disengaged sponsor), **silent_churn** (high seat use but flat depth and delivery) and **expansion_signal** (strong adoption or engineer/seat ratio with room to grow). Scores use telemetry and account fields only, never the archetype label.

## How the value audit works

For each account, the audit compares mean PR cycle time in the early baseline window to the recent window (`windows.baseline_weeks` and `windows.recent_weeks`). If cycle time improved by more than **`value_audit.min_measurable_change`** (5% by default), the gain is treated as measurable; smaller moves are treated as noise and count as zero value. Hours saved per active engineer per week are modelled as the cycle-time reduction scaled by **`value_audit.hours_saved_factor`**, capped at **`value_audit.max_hours_saved_per_week`**.

Those weekly hours are rolled up using mean recent active users and **`value_audit.working_weeks_per_year`** into an FTE-equivalent capacity figure, then multiplied by **`value_audit.loaded_cost_per_engineer_eur`** for annual value in euros. **`value_audit.sensitivity_low`** and **`value_audit.sensitivity_high`** (0.5 and 1.5 by default) produce low/base/high FTE and value ranges. Licence cost uses **`accounts.seats_purchased`**, **`value_audit.seat_price_usd_month`**, and **`value_audit.usd_to_eur`**. ROI is value divided by licence cost at each sensitivity band. **`expansion_seats`** and expansion ARR apply only when the account carries an **expansion_signal** flag from scoring.

This is a modelled estimate of capacity, not measured time saved.

## How the report is built

`src/build_report.py` reads the CSVs and `config.yaml`, then renders `src/templates/report.html.j2` with Jinja2. It recomputes nothing except roll-ups. The value lab rescales the audit's own numbers in the browser, so "As modelled" matches the audit exactly. The rules it adds are small and written down in [`docs/method.md`](docs/method.md): how the action queue is ranked, when a modelled ROI is shown as an upper bound, and which accounts get a talk track.

## What this does not prove

- PR cycle time is elapsed time, not labour. The model converts it to hours with a stated factor.
- FTE-equivalent is capacity, not a saving. It becomes money only if it produces output, avoids a hire or cuts spend.
- The synthetic data has no control group, so nothing is attributed to the assistant.
- Flags are signals to check, not probabilities of churn.

The report says the same on the page.

## Layout

```
config.yaml        every threshold and assumption
data/              inputs and outputs, all CSV
src/               generate_data, score, value_audit, build_report, config
src/templates/     the report template
tests/             pytest, 56 tests (a Node check keeps the page maths equal to the Python numbers)
docs/              method.md and the sample report
```

## Licence

MIT. See `LICENSE`.
