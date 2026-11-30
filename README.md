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