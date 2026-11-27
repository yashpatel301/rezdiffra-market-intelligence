# Looker Studio: one-page overview

This page puts most of the pipeline's metrics on a single Looker Studio page. Every number keeps its source and reporting period next to it. Medicare and Medicaid stay separate. Nothing is summed into a national patient count.

Build time is about 45 minutes the first time.

## 1. Put the data in one Google Sheet

1. Run `python -m rezdiffra run` (or `python -m rezdiffra export`).
2. Create a Google Sheet named **Rezdiffra MI data**.
3. For each file below, choose **File → Import → Upload**, then **Insert new sheet(s)**. Rename the tab to the name shown.

| Tab name | File |
| --- | --- |
| `cards` | `exports/looker_cards.csv` |
| `snapshot` | `exports/kpi_market_snapshot.csv` |
| `usage` | `exports/kpi_usage_trend.csv` |
| `geography` | `exports/kpi_geography.csv` |
| `safety_trend` | `exports/kpi_safety_trend.csv` |
| `safety_terms` | `exports/kpi_safety_terms.csv` |
| `trials` | `exports/kpi_trials.csv` |
| `regulatory` | `exports/kpi_regulatory.csv` |
| `freshness` | `exports/kpi_freshness.csv` |
| `caveats` | `exports/metric_caveats.csv` |

**Refreshing later:** import the new CSV into the same tab with **Replace current sheet**. The tab name stays the same, so Looker stays connected.

## 2. Add the data sources

In Looker Studio choose **Create → Report**, then **Google Sheets → Rezdiffra MI data**, and pick the `cards` tab. Add each other tab with **Add data**. That gives you ten data sources.

Fix these field types in each data source (**Resource → Manage added data sources → Edit**):

| Data source | Field | Set type to |
| --- | --- | --- |
| cards | `yoy_medicaid_prescriptions`, `qoq_medicaid_prescriptions` | Numeric → Percent |
| cards | `latest_medicare_spending`, `latest_medicaid_reimbursement` | Currency → USD |
| usage | `period_start` | Date → Date |
| usage | `amount` | Currency → USD |
| usage | `yoy_change_utilization`, `qoq_change_utilization` | Numeric → Percent |
| geography | `geo_iso` | Geo → Country subdivision (1st level) |
| geography | `spending` | Currency → USD |
| safety_trend | `receive_month` | Date → Year Month |
| regulatory | `event_date` | Date → Date |

Ratios are stored as fractions. `0.594` means +59.4%. Percent formatting shows that correctly.

## 3. Page layout

Set the canvas under **Theme and layout → Layout → Canvas size: Custom, 1400 × 2600**. Turn on **Grid** and snap to it.

```text
 y
   0  ┌──────────────────────────────────────────────────────────────────────┐
      │ Rezdiffra (resmetirom) Market Intelligence          Last refresh: …  │  header
 100  ├──────────────────────────────────────────────────────────────────────┤
      │ MEDICARE PART D · {period}      │ MEDICAID · {period}                │
      │ [Beneficiaries][Claims][Spend]  │ [Rx][Reimbursement][YoY][QoQ]      │  card row 1
 300  ├──────────────────────────────────────────────────────────────────────┤
      │ MEDICARE PRESCRIBERS · 2024     │ SAFETY & PIPELINE                  │
      │ [Prescribers][States]           │ [FAERS mo][FAERS tot][Trials][Rec] │  card row 2
 500  ├─────────────────────────────────┬────────────────────────────────────┤
      │ Medicaid Rx & reimbursement     │ Medicare Part D by reporting period│
      │ by quarter (combo chart)        │ (table, periods not comparable)    │  adoption
 900  ├─────────────────────────────────┼────────────────────────────────────┤
      │ Medicare claims by state (map)  │ Top 10 states by claims (bar)      │  geography
1350  ├─────────────────────────────────┼────────────────────────────────────┤
      │ FAERS reports by month (line)   │ Top 10 suspect terms (bar)         │  safety
1800  ├─────────────────────────────────┼────────────────────────────────────┤
      │ Trials by status (bar)          │ Regulatory timeline (table)        │  reg & trials
2200  ├─────────────────────────────────┴────────────────────────────────────┤
      │ Data freshness (table)          │ How to read these numbers (table)  │  footer
2600  └──────────────────────────────────────────────────────────────────────┘
```

Left column: x = 20, width 670. Right column: x = 710, width 670.

## 4. Build each element

### Header (y 0–100)

- **Text:** "Rezdiffra (resmetirom) Market Intelligence", 24 pt bold.
- **Subtitle text:** "Public program data only. Each figure is for its own source and period. Not a national patient count."
- **Last refresh**, top right: Table, data source `cards`, dimension `latest_data_refresh_text`, no metric. Under **Style**, hide the header, row numbers, and pagination.

### Card rows (y 100–500)

All scorecards use the **`cards`** data source and need no filters. Use the same style for all of them: compact numbers on, label shown, 28 pt value.

**Period captions.** A scorecard cannot display a text field. Above each group, place a small Table from `cards` whose only dimension is the `_period` field. Hide the header, row numbers, and pagination. Put a text box in front of it with the group name. The caption then updates on refresh. A typed period would go stale.

| Group | Caption field | Scorecard metric → label |
| --- | --- | --- |
| Medicare Part D | `latest_medicare_claims_period` | `latest_reported_medicare_beneficiaries` → "Beneficiaries" |
| | | `latest_medicare_claims` → "Claims" |
| | | `latest_medicare_spending` → "Part D spending" |
| Medicaid | `latest_medicaid_prescriptions_period` | `latest_medicaid_prescriptions` → "Prescriptions" |
| | | `latest_medicaid_reimbursement` → "Reimbursement" |
| | | `yoy_medicaid_prescriptions` → "Rx vs same qtr last yr" |
| | | `qoq_medicaid_prescriptions` → "Rx vs prior qtr" |
| Medicare prescribers | `medicare_prescribers_period` | `medicare_prescribers` → "Part D prescribers" |
| | | `states_with_medicare_claims` → "States with claims" |
| Safety & pipeline | `latest_faers_suspect_reports_period` | `latest_faers_suspect_reports` → "FAERS reports, latest month" |
| | | `faers_suspect_reports_total` → "FAERS reports, all loaded" |
| | | `clinical_trial_count` → "Registered studies" |
| | | `recruiting_trial_count` → "Recruiting studies" |

Leave out Medicare YoY and QoQ cards. The current CMS periods (`2025 (Q1-Q4)` vs `2026 (Q1-Q2)`) cannot be compared, and those values are blank on purpose. The WAC card is also left out until `data/pricing/wac_observations.csv` has a row. If you add these cards later, set **Style → Missing data → Show "—"** so a blank is never shown as 0.

### Adoption (y 500–900)

**Left: Medicaid prescriptions and reimbursement by quarter**, Combo chart, data source `usage`.

- Dimension: `period_start`, granularity Quarter. Sort `period_start` ascending.
- Metrics: `claims_or_prescriptions` (bars, renamed "Prescriptions") and `amount` (line, right axis, renamed "Reimbursement").
- Filter: Include `program` = `medicaid`.
- Optional tooltip metric: `states_with_reported_utilization`.

**Right: Medicare Part D by reporting period**, Table, data source `usage`.

- Dimensions: `period_label`, `dataset_kind`.
- Metrics: `beneficiaries`, `claims_or_prescriptions` ("Claims"), `amount` ("Spending"), `amount_per_beneficiary`.
- Filter: Include `program` = `medicare_part_d`. Sort `period_start` descending.
- A table is used on purpose. The periods are a full year, a half year, and an annual file, so bars side by side would suggest a trend that the data does not show.

### Geography (y 900–1350)

**Left: Medicare claims by state**, Geo chart (filled map), data source `geography`.

- Geo dimension: `geo_iso`. Zoom area: United States.
- Metric: `claims`. Tooltip: `prescribers`, `beneficiaries`, `spending`.
- Filter: Include `geo_level` = `State`.

**Right: Top 10 states by Medicare claims**, Bar chart (horizontal), data source `geography`.

- Dimension: `geo_desc`. Metric: `claims`. Sort `claims` descending. Bars: 10.
- Filter: Include `geo_level` = `State`.

Caption both charts with: "CMS Part D prescriber geography, 2024. Suppressed beneficiary cells are blank, not zero."

### Safety (y 1350–1800)

**Left: FAERS reports by receive month**, Time series, data source `safety_trend`.

- Dimension: `receive_month`. Metrics: `suspect_reports`, `serious_suspect_reports`.
- Filter: `receive_month` ≥ 2024-03 (FDA approval month). This drops a few pre-approval trial reports.

**Right: Top 10 reported terms (suspect)**, Bar chart (horizontal), data source `safety_terms`.

- Dimension: `preferred_term`. Metric: `report_count`. Sort descending. Bars: 10.
- Filter: Include `drug_role_scope` = `suspect`.

Add a text box under both charts: "FAERS reports do not establish that Rezdiffra caused the event. A report is not a unique patient."

### Regulatory and trials (y 1800–2200)

**Left: Registered studies by status**, Bar chart, data source `trials`.

- Dimension: `overall_status`. Metric: Record Count. Breakdown dimension: `phase` (stacked).

**Right: Regulatory timeline**, Table, data source `regulatory`.

- Dimensions: `event_date`, `event_type`, `title`, `summary`. Sort `event_date` descending. Rows per page: 8.

### Footer (y 2200–2600)

**Left: Data freshness**, Table, data source `freshness`.

- Dimensions: `source_name`, `freshness_label`, `data_period`, `last_successful_run`, `last_status`.
- Conditional formatting: `last_status` ≠ `success` shows a red background.

**Right: How to read these numbers**, Table, data source `caveats`.

- Dimensions: `applies_to`, `statement`. Turn on text wrap. Hide row numbers.

## 5. Finishing

- **Theme:** use one accent color for Medicare and one for Medicaid, and keep them the same everywhere on the page. Leave the safety charts neutral gray so they do not look like growth charts.
- **Report-level date range:** none. Every chart uses its own source period.
- **Data freshness in Looker:** each Sheets data source has a cache setting (**Edit → Data freshness**). Set it to 1 hour so a re-imported tab shows up quickly.
- **Sharing:** viewers need access to the report only. They do not need the Sheet, as long as the data sources use owner's credentials, which is the default.
