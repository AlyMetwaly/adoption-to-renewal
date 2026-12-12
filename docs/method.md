# Method

Every threshold lives in `config.yaml`. This page says what each one does and what the report adds on top.

## Pipeline

1. `src.generate_data` builds 15 synthetic accounts and 26 weeks of telemetry from a seed.
2. `src.score` writes a health score, a tier and risk flags per account.
3. `src.value_audit` writes a modelled capacity value, ROI range and talk track per account.
4. `src.build_report` renders one HTML page from those files.

## Health score

Out of 100. Weights come from `scoring.weights`: breadth 25, depth 20, outcome 25, quality 10, relationship 20. Each component compares the recent window (`windows.recent_weeks`, 4) with an early baseline (`windows.baseline_weeks`, 4). Tiers: green at `scoring.tiers.green_min` (70) or above, amber at `amber_min` (50) or above, red below.

The score never reads the `archetype` label that the generator uses to shape the data.

## Flags

| Flag | Rule | Config keys |
|---|---|---|
| Renewal at risk | Red tier and renewal inside the window | `flags.renewal_at_risk.renewal_days` |
| Competitive risk | Evaluating an alternative and renewal inside the window | `flags.competitive_risk.renewal_days` |
| Champion risk | Active-seat share down by the drop threshold over the lookback, or sponsor not engaged | `flags.champion_risk.breadth_drop`, `lookback_weeks` |
| Silent churn | Seat use at or above the minimum, but depth of use and PR cycle time both flat inside the band | `flags.silent_churn.breadth_min`, `flat_band` |
| Expansion signal | Not red, and either high seat use with cycle time falling, or green with many engineers per seat | `flags.expansion_signal.breadth_min`, `engineers_to_seats_ratio` |

A flag is a hypothesis. The report pairs each queued flag with a "verify first" line for that reason.

## Value audit

1. Compare mean PR cycle time in the baseline window with the recent window.
2. A change smaller than `value_audit.min_measurable_change` (5%) counts as noise and as zero value.
3. Hours saved per active engineer per week = (baseline cycle hours − recent cycle hours) × `hours_saved_factor` (0.15), capped at `max_hours_saved_per_week` (4).
4. FTE-equivalent = weekly hours × mean recent active users × `working_weeks_per_year` (44) ÷ `working_hours_per_year` (1,650).
5. Annual value = FTE-equivalent × `loaded_cost_per_engineer_eur` (€100,000).
6. Low and high cases multiply the base by `sensitivity_low` (0.5) and `sensitivity_high` (1.5).
7. Licence cost = seats purchased × `seat_price_usd_month` ($30) × 12 × `usd_to_eur` (0.92).
8. ROI = value ÷ licence cost, at each of the three points.

The first two steps are the weakest link. PR cycle time is elapsed time. It includes waiting and review. The factor in step 3 is an assumption, not a measurement.

## What the report adds

These rules are in `src/build_report.py`, not in the model.

- **Action queue.** Accounts with a renewal-risk flag (renewal at risk, competitive risk, champion risk) that renew inside `flags.renewal_at_risk.renewal_days`, ranked by annual licence cost, top three. The largest flagged account outside the queue is named under it, so a big account just past the window is not hidden.
- **Urgency label.** 45 days or fewer: act this week. 90 days or fewer: act within two weeks. Otherwise: plan this month.
- **Verify first.** A fixed line per flag, plus facts from the data: a QBR older than `scoring.qbr_stale_days`, a disengaged sponsor, no measurable gain, and the share of seats active.
- **Done when.** A fixed end state per flag, so each action can be closed.
- **Account order.** Flagged and renewing inside the window first, then other flagged accounts, then silent churn, then the rest. Lowest score first inside each group.
- **Upper-bound mark.** A base-case ROI above 10x is labelled "read as an upper bound". The model is not changed.
- **Concentration note.** If one account is more than 40% of the base-case total, the report says so.
- **Headline on the low case.** The headline value and ROI use the low sensitivity point. Base and high are shown as a range.
- **Talk tracks.** Only for accounts with a measurable gain or a place in the queue. They are collapsed by default.
- **Rounding.** Euros to the nearest thousand, ROI to one decimal, FTE to one decimal below 10.

## The interactive parts

The page is progressive. Without JavaScript you still get the radar, the queue, every table and the detail rows, all rendered by the builder. The script adds behaviour on top and loads nothing from the web.

- **Radar.** Plotted from the scores: days to renewal across, health score up, bubble area from licence cost. Queued accounts are ringed and named.
- **Explorer.** Filters and search only hide rows. Sorting reorders them. Nothing is recalculated.
- **Value lab.** For each account the script computes a ratio from the three sliders and multiplies the audit's base value by it:
  - hours ratio = min(cap, cycle hours cut × factor) ÷ the same quantity at the configured factor
  - loaded ratio = loaded cost ÷ configured loaded cost
  - value = base value × hours ratio × loaded ratio × sensitivity × real share
  - ROI = value ÷ licence cost
  - break-even share = licence cost ÷ the value at a real share of 100%
  Because every ratio is 1 at the configured settings, "As modelled" reproduces the audit. A test runs this code in Node and compares it with the Python numbers, and rebuilds the audit formula from scratch for a changed setting.
- **Scenario link.** The settings are written to the URL hash, so a link reopens the same scenario.

## Known limits

- One generator, one seed, 15 accounts.
- No control group, so no attribution of cycle-time change to the assistant.
- No realisation haircut between modelled capacity and cash.
- Licence cost uses a public list price. Enterprise pricing is quote-based.
- The FX rate is a fixed assumption. Update it before reusing the numbers.
