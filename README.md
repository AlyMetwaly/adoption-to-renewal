# Adoption to Renewal

Account health scoring, renewal-risk flags and CFO value audits for AI coding-assistant rollouts. Synthetic data.

Raw usage counts and one-off survey sentiment rarely predict whether an enterprise account will renew. This demo uses telemetry on adoption breadth, depth of use, delivery outcomes, and sponsor engagement to score account health and surface renewal risk before it shows up in a churn report.

**Status:** work in progress.

## How to run

Create a virtual environment, install dependencies, and run the test suite:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest
```

## Data

- `data/accounts.csv` — account_id, name, industry, region, engineers, seats_purchased, seat_tier, contract_start, renewal_date, exec_sponsor, sponsor_engaged, last_qbr_date, evaluating_alternative, archetype.
- `data/weekly_telemetry.csv` — account_id, week_index, week_start, weekly_active_users, agent_sessions, prs_merged, median_pr_cycle_hours, ai_assisted_pr_share, defect_escape_rate, support_tickets.

Account names are invented. Any resemblance to real companies is unintended.

## How scoring works

Health scores combine five components from recent telemetry versus an early baseline window: **breadth** (seat adoption, 25 pts), **depth** (agent sessions per active user, 20 pts), **outcome** (PR cycle-time change, 25 pts), **quality** (defect escape-rate change, 10 pts) and **relationship** (sponsor engagement and QBR recency, 20 pts). Tier is green, amber or red from configured cutoffs.

Risk flags: **renewal_at_risk** — red tier with renewal soon; **competitive_risk** — flagged as evaluating an alternative near renewal; **champion_risk** — sharp breadth drop and/or disengaged sponsor; **silent_churn** — high seat use but flat depth and delivery; **expansion_signal** — strong adoption or engineer/seat ratio with room to grow. Scores use telemetry and account fields only, never the archetype label.

## How the value audit works

For each account, the audit compares mean PR cycle time in the early baseline window to the recent window (`windows.baseline_weeks` and `windows.recent_weeks`). If cycle time improved by more than **`value_audit.min_measurable_change`** (5% by default), the gain is treated as measurable; smaller moves are treated as noise and count as zero value. Hours saved per active engineer per week are modelled as the cycle-time reduction scaled by **`value_audit.hours_saved_factor`**, capped at **`value_audit.max_hours_saved_per_week`**.

Those weekly hours are rolled up using mean recent active users and **`value_audit.working_weeks_per_year`** into an FTE-equivalent capacity figure, then multiplied by **`value_audit.loaded_cost_per_engineer_eur`** for annual value in euros. **`value_audit.sensitivity_low`** and **`value_audit.sensitivity_high`** (0.5 and 1.5 by default) produce low/base/high FTE and value ranges. Licence cost uses **`accounts.seats_purchased`**, **`value_audit.seat_price_usd_month`**, and **`value_audit.usd_to_eur`**. ROI is value divided by licence cost at each sensitivity band. **`expansion_seats`** and expansion ARR apply only when the account carries an **expansion_signal** flag from scoring.

This is a modelled estimate of capacity, not measured time saved.