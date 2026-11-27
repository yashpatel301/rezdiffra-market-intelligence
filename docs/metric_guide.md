# Metric guide: what every number on the dashboard means

Figures below are from the run on 2026-11-27. Each one stays attached to the source and period that published it.

## The data sources (9 public feeds)

| # | Source | Who publishes it | How the pipeline reads it | What it feeds on the dashboard | Freshness |
| --- | --- | --- | --- | --- | --- |
| 1 | **Medicare Part D Spending by Drug, quarterly** | CMS (data.cms.gov) | CMS data API, filtered to generic name *Resmetirom*, "Overall" manufacturer row | Medicare beneficiaries, claims, spending cards; Medicare table | Recent / periodic. Year-to-date spans, e.g. `2026 (Q1-Q2)` |
| 2 | **Medicare Part D Spending by Drug, annual** | CMS | Same API, annual file | 2024 row of the Medicare table | Historical / lagged (about 18 months) |
| 3 | **Medicare Part D Prescribers by Geography and Drug** | CMS | CMS data API, national and state rows | Prescribers and states cards, state map, top 10 states | Historical / lagged. Latest is 2024 |
| 4 | **Medicaid State Drug Utilization (SDUD)** | CMS (data.medicaid.gov) | One dataset per year since 2024, filtered by Rezdiffra's NDC labeler code | All Medicaid cards and the quarterly bar chart | Recent / periodic. Latest is 2026 Q2 |
| 5 | **FAERS (adverse event reports)** | FDA, through the openFDA `drug/event` API | Reports naming Rezdiffra or resmetirom, paged 100 at a time | FAERS cards, FAERS monthly line, top 10 terms | Recent / periodic. Updated quarterly, lags 3+ months |
| 6 | **ClinicalTrials.gov** | NIH / NLM | API v2, intervention search for *resmetirom* and *Rezdiffra* | Studies cards and trials chart | Live / near-live |
| 7 | **DailyMed SPL history and openFDA label** | NLM / FDA | DailyMed version history and the openFDA label API | Regulatory timeline (label versions) | Live / near-live |
| 8 | **Drugs@FDA, NDA 217785** | FDA, through openFDA | Application submissions and supplements | Regulatory timeline (approvals) | Live / near-live |
| 9 | **openFDA NDC Directory** | FDA | Package NDCs and labeler code | Not shown directly. Supplies the NDC and labeler code used to find Rezdiffra in Medicaid | Live / near-live |

There is also an optional manual price file (`data/pricing/wac_observations.csv`) for list price (WAC). It is empty, so no price appears on the dashboard.

How it flows: public APIs → Python jobs → PostgreSQL (`raw` payloads, then `clean` tables, then `analytics.kpi_*`) → CSV exports → Tableau workbook with Hyper extracts.

## Top cards

The dashboard shows seven cards: **Medicare beneficiaries, Medicare spending, Medicare prescribers, Medicaid prescriptions, Medicaid Rx vs last year, Medicaid Rx vs prior quarter, Recruiting studies.** The other metrics below are still calculated and exported, but were taken off the dashboard because they repeated another element or could mislead on their own. They are kept here so you can answer questions about them.

### Medicare Part D (source 1, period `2026 (Q1-Q2)`)

| Card | Value | What it is | How it's computed | Watch out for |
| --- | --- | --- | --- | --- |
| **Medicare beneficiaries** | 22,271 | Unique Part D enrollees with at least one Rezdiffra claim from January to June 2026 | CMS `Tot_Benes` on the "Overall" manufacturer row | Not a national patient count; Medicare only. Half-year figure, so it can't be compared with the full-year 2025 figure (17,590). It is still notable that six months already exceed all of 2025. |
| **Medicare claims** | 93,714 | Prescription fills paid by Part D in that span | `Tot_Clms` | A claim is a fill, not a patient. Fills can be 30 or 90 days. |
| **Medicare spending** | $408.1M | Gross Part D drug spending | `Tot_Spndng` | Gross, before manufacturer rebates. It is what plans and enrollees paid at the pharmacy, not Madrigal's revenue. |

**Why "Overall":** CMS publishes one row per manufacturer plus an "Overall" row. The KPIs use only "Overall" so the same dollars aren't counted twice.

### Medicaid (source 4, period `2026 Q2`)

| Card | Value | What it is | How it's computed | Watch out for |
| --- | --- | --- | --- | --- |
| **Medicaid prescriptions** | 8,766 | Prescriptions reimbursed by state Medicaid programs in the quarter, fee-for-service and managed care | `number_of_prescriptions` from CMS's national-total row (state code `XX`). If a quarter has no complete national row, it falls back to the sum of reporting states. | Medicaid only. Prescriptions, not patients. |
| **Medicaid reimbursement** | $39.5M | What Medicaid paid pharmacies for those prescriptions | `medicaid_amount_reimbursed` from the same national row | Pre-rebate. Medicaid gets large statutory rebates afterwards, so this is not manufacturer net revenue. |
| **Medicaid Rx vs last year** | +57.7% | Change in prescriptions vs 2025 Q2 | (8,766 ÷ 5,557) − 1 | Only computed when both quarters exist. Same quarter, so no seasonal effect. |
| **Medicaid Rx vs prior quarter** | +2.4% | Change vs 2026 Q1 | (8,766 ÷ 8,557) − 1 | Growth has flattened in 2026: +5.5% in Q1 and +2.4% in Q2, after +14 to 46% per quarter in 2025. |

**Suppression:** CMS blanks any state cell under 11 prescriptions. Blanks are never counted as zero. The national row includes those suppressed states, which is why it's used as the total. In 2024 Q2 (launch quarter), part of the national row was itself suppressed, so that quarter shows only the reporting states (135) and understates the true figure.

> **Correction made on 2026-11-27:** before this date the pipeline added the national row to the state rows, so every Medicaid total was roughly doubled (2026 Q2 showed 17,279). The fix is in `src/rezdiffra/kpi.py` and has a test.

### Medicare prescriber geography (source 3, period `2024`)

| Card | Value | What it is | Watch out for |
| --- | --- | --- | --- |
| **Medicare prescribers** | 2,420 | Clinicians with at least one Rezdiffra Part D claim in 2024, from the national row (`Tot_Prscrbrs`) | 2024 was the launch year (approved March 2024). Medicare only; doesn't count prescribers who only wrote commercial or Medicaid scripts. |
| **States with Medicare claims** | 47 | States with a reported claim count in the 2024 file | States below CMS's reporting threshold are missing, not zero. |

### Safety and pipeline (sources 5 and 6)

| Card | Value | What it is | Watch out for |
| --- | --- | --- | --- |
| **FAERS reports, latest month** | 225 (2026-09) | FAERS reports received in the latest month that list Rezdiffra as the suspect drug | Very volatile: March, June and September spike (203, 183, 225), with other months around 60 to 80. That pattern likely reflects batched quarterly submissions rather than a safety signal. |
| **FAERS reports, all loaded** | 2,127 | All suspect-drug reports in the extract, mostly since approval | A report is not a patient and does not show the drug caused the event. Records can be revised or duplicated. |
| **Registered studies** | 25 | ClinicalTrials.gov studies with resmetirom or Rezdiffra as an intervention | Includes completed phase 1 studies and other sponsors' trials. Not evidence of efficacy or uptake. |
| **Recruiting studies** | 7 | Of those, studies with status `RECRUITING` | Status as of the last registry update. |

**"Suspect drug":** each FAERS report lists drugs with a role. Role 1 is *suspect*, meaning the reporter thinks it may have caused the event. Roles 2 and 3 are *concomitant* (also being taken) and *interacting*. The headline counts use only reports where Rezdiffra is suspect.

## Charts

| Chart | Source | What it shows | Talking point |
| --- | --- | --- | --- |
| **Medicaid prescriptions by quarter** | 4 | Prescriptions per quarter from 2024 Q2. The tooltip shows reimbursement and the number of states reporting. | Steady growth through 2025, flattening in 2026. The 2024 Q2 bar is understated (see suppression above). |
| **Medicare Part D by reporting period** | 1, 2 | Beneficiaries, claims, spending and spend per beneficiary for each CMS file | Shown as a table on purpose. 2026 is six months and 2025 is twelve, so bars would suggest a trend that isn't real. |
| **Medicare claims by state (map)** | 3 | One circle per state, sized by 2024 Part D claims | Volume follows population plus liver-specialist density. |
| **Top 10 states** | 3 | States ranked by 2024 claims | Texas, California, Florida and New York lead. |
| **FAERS by month** | 5 | Suspect reports and serious suspect reports per receive month, from approval (2024-03) | The quarter-end spikes, and that "serious" is a reporter-assigned regulatory flag (death, hospitalisation and so on), not a clinical grade. |
| **Top 10 reported terms** | 5 | Most frequent MedDRA reaction terms in suspect reports | Diarrhoea, nausea and pruritus lead. Diarrhoea and nausea are the most common adverse reactions on the label. One report can list several terms. |
| **Trials by status and phase** | 6 | Study counts by status, coloured by phase | Mostly completed phase 1, with 7 recruiting. Phase 4 studies are post-marketing. |
| **FDA approval and label events** | 7, 8 | Drugs@FDA approvals (original NDA 217785 and labeling supplements) and DailyMed label versions, newest first | Label version 4 (July 2026) and labeling supplements. |
| **Data freshness** | pipeline metadata | Each source's freshness class (Live, Periodic, Lagged), newest data period, last run and status | Shows the freshness discipline: each figure is labelled with how current it is. |

## Questions to expect

- **"How many patients are on Rezdiffra?"** No public source says. The dashboard reports program-level counts: Medicare beneficiaries over a stated period, and Medicaid prescriptions per quarter. Commercial insurance has no public feed.
- **"Why not add Medicare and Medicaid?"** The units differ (unique beneficiaries vs prescriptions), so do the periods (half year vs quarter), and some patients are in both programs.
- **"Is spending revenue?"** No. Both are gross amounts before rebates.
- **"How fresh is this?"** It ranges from live (labels, trials) to about 18 months behind (Medicare annual and geography). The freshness table shows this for each source.
- **"How would you automate it?"** Schedule `python -m rezdiffra run`, host Postgres, and point Tableau Cloud at the `analytics` tables with a scheduled extract refresh. Alerts come from `meta.etl_runs` and the change log.
