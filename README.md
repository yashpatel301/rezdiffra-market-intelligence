# Rezdiffra Market Intelligence

A local pipeline that watches publicly available Rezdiffra (resmetirom) data and turns it into source-labeled tables for a market-monitoring dashboard.

Rezdiffra is Madrigal Pharmaceuticals' oral therapy for noncirrhotic metabolic dysfunction-associated steatohepatitis (MASH) with moderate to advanced fibrosis. There is no public, real-time feed of how many people in the United States are taking it. This project does not estimate that number. Every utilization figure stays attached to the program that published it and to the period that program reported. A Medicare beneficiary count for "2026 (Q1-Q2)" is labeled as that. It is not shown as a current national patient count.

The first version runs entirely on a laptop. PostgreSQL, Python, Google Sheets, and Looker Studio are the intended stack, and none of them need a paid plan.

## What it collects

| Question | Public source | How fresh it is |
| --- | --- | --- |
| Which packs and strengths exist? | openFDA NDC Directory and DailyMed | Live / near-live. NDCs are read again on each run. |
| What does the label say, and what has FDA approved? | openFDA label, DailyMed history, Drugs@FDA (NDA 217785) | Live / near-live |
| Any recalls in openFDA? | openFDA enforcement | Live / near-live. An empty result means no match, not a shortage check. |
| Medicare spending, claims, and beneficiaries? | CMS quarterly and annual Part D spending by drug | Quarterly file: recent / periodic. Annual file: historical / lagged. |
| Where did Medicare prescribers use it? | CMS Part D prescribers by geography and drug | Historical / lagged. Suppressed beneficiary cells stay blank. |
| Medicaid prescriptions and reimbursement by state? | Medicaid State Drug Utilization | Recent / periodic. Suppressed rows are not treated as zeros. |
| What adverse-event reports mention it? | openFDA FAERS | Recent / periodic. Reports are not confirmed reactions and are not patients. |
| Which studies are registered? | ClinicalTrials.gov | Live / near-live registry status. A registration is not evidence of efficacy or uptake. |
| What list price was published? | A local CSV you fill from an official price document | Only as current as that file. WAC and observed retail are stored as different price types. |

CMS, Medicaid, FDA, DailyMed, and ClinicalTrials.gov are read through their official APIs or data catalogs. The pipeline does not scrape pharmacy-price sites.

## How the data is stored

```text
Public APIs
    |
    v
Python jobs
    |
    +--> raw.records          source payload, kept when it changes
    |
    +--> clean.*              one current row per source key
    |
    v
analytics.kpi_*              cards, trends, geography, safety, trials, prices, freshness
    |
    v
exports/*.csv                Google Sheets bridge
    |
    v
Looker Studio                built in your Google account
```

PostgreSQL is the source of truth. The CSV files are only a bridge. Looker Studio can refresh a Google Sheet on its own schedule. Pointing Looker at a cloud Postgres instance later does not require a different table layout.

Each clean row keeps `source`, `source_url`, `retrieved_at`, and the reporting period. KPI rows repeat the freshness class:

- **LIVE / NEAR-LIVE** — label, NDC directory, Drugs@FDA, ClinicalTrials.gov
- **RECENT / PERIODIC** — quarterly Part D, Medicaid, FAERS, a price file
- **HISTORICAL / LAGGED** — annual Part D and the prescriber geography file

Year-over-year and quarter-over-quarter rates are left blank when the two periods do not cover the same months. The current quarterly CMS extract publishes spans such as `2025 (Q1-Q4)` and `2026 (Q1-Q2)`. Those are not compared with each other. Medicaid quarters are compared with the same quarter last year and with the immediately previous quarter. A missing quarter is not filled in.

Manufacturer "Overall" and the named-manufacturer row in the CMS spending file are both stored. KPIs use Overall so the same dollars are not counted twice.

## Dashboard files

Upload these CSVs to Google Sheets, then connect Looker Studio to the sheet. Put `metric_caveats.csv` on the report as text, not as a chart series.

| Looker page | File |
| --- | --- |
| Executive overview | `kpi_market_snapshot.csv`, `kpi_freshness.csv`, `metric_caveats.csv` |
| Adoption and usage | `kpi_usage_trend.csv` |
| Geographic adoption | `kpi_geography.csv` |
| Pricing | `kpi_price_trend.csv` |
| Prescriber intelligence | `kpi_geography.csv` (prescriber and claim columns) |
| Safety | `kpi_safety_trend.csv`, `kpi_safety_terms.csv` |
| Regulatory and clinical | `kpi_regulatory.csv`, `kpi_trials.csv` |
| Change log | `alerts.csv` |

For a single page that shows most of these metrics together, follow [docs/looker_studio_overview.md](docs/looker_studio_overview.md). It uses `looker_cards.csv`, a one-row version of the snapshot that is easier to put on scorecards, and the `geo_iso` column (`US-AL`) on `kpi_geography.csv` for the state map.

**Tableau:** every `run` and `export` also writes `exports/rezdiffra_overview.twbx`, a packaged workbook with a one-page Overview dashboard and its data inside. Rebuild it from the existing CSVs, with no database, using `python -m rezdiffra tableau`. The data inside is stored as Hyper extracts, so the workbook can be saved to Tableau Public as is. Building it needs the optional Hyper API: `pip install -e ".[tableau]"`. Without it, `run` and `export` skip the workbook and still write the CSVs.

The executive cards split Medicare and Medicaid on purpose. "Latest prescriptions" is not one national number.

FAERS charts should say that a report does not establish causality. The safety files already carry that disclaimer.

## Run it locally

From this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
docker compose up -d --wait
python -m rezdiffra init-db
python -m rezdiffra run
```

`make db init etl` does the same three last steps once the virtualenv is active.

The database listens on port **54329**, so it does not take over a Postgres already using 5432. The default URL is in `.env.example`.

A full run reads the CMS catalog, Medicaid years from 2024 onward, the openFDA label and NDC records, FAERS reports that name Rezdiffra or resmetirom, and ClinicalTrials.gov. The first FAERS pull is the slow step. Later runs store a new raw snapshot only when the payload changed.

Check a job on its own with:

```bash
python -m rezdiffra run --only product --only medicaid
python -m rezdiffra export
```

`export` rebuilds the KPI tables from whatever is already in Postgres and rewrites `exports/`.

### Prices

`data/pricing/wac_observations.csv` ships with a header and no prices. Add a row only from a document you are allowed to use. Do not invent a WAC.

```text
price_type,strength_mg,package_description,amount,currency,state,effective_date,publication_date,source,source_url,notes
wac,60,30 tablets,0.00,USD,,2024-04-01,2024-04-01,Publisher name,https://official-document,optional note
```

`price_type` is `wac` or `observed_retail`. Amounts must be positive. Each row needs a source name and a source URL. After editing the file, run `python -m rezdiffra run --only pricing`.

A later change in the latest amount for the same strength, pack, and source writes an alert. The first time a price is loaded, it is the baseline and does not alert. The same rule applies to a new FDA label version, a new or changed trial status, and a new enforcement report.

### Optional openFDA key

Anonymous openFDA calls are enough for the label, NDC, and Drugs@FDA requests. FAERS is paged 100 reports at a time because a 1,000-row page is rejected without a key. Put a key in `.env` as `OPENFDA_API_KEY` if you refresh often. Create one at [open.fda.gov/apis/authentication](https://open.fda.gov/apis/authentication/).

## Tests

```bash
python -m pytest
```

The tests cover NDC conversion, the rule that a partial CMS period is not a full year, suppressed Medicaid cells, separate WAC and retail series, and the FAERS suspect-report count. They do not call the network.

## What this version does not do

- It does not build the Looker Studio report. That stays in your Google account after the CSVs are in a Sheet.
- It does not scrape GoodRx or other pharmacy pages.
- It does not download the NPI-level Part D prescriber file. Geography is the prescriber source.
- It does not scrape the FDA drug-shortage website. Enforcement reports come from openFDA.
- It does not schedule itself. A later version can call `python -m rezdiffra run` from cron.
- It does not need a paid database. Moving the same schema to hosted Postgres is a hosting change, not a model change.

## Layout

```text
sql/001_schema.sql          raw, clean, analytics, and the source registry
src/rezdiffra/sources/      one module per public source
src/rezdiffra/kpi.py        dashboard metrics and growth rules
src/rezdiffra/alerts.py     price, label, trial, and recall changes
src/rezdiffra/pipeline.py   job runner
exports/                    CSV files written by a run
data/pricing/               optional official price observations
rezdiffra_market_intelligence_project_outline.md
```

Job history is in `meta.etl_runs`. Source URLs, refresh expectations, and freshness class are in `meta.data_sources`.

## Reading a number

Use the reporting note on the row.

- Medicare beneficiaries are beneficiaries in that Part D extract, for that period.
- Medicaid prescriptions are prescriptions in the state file. Reimbursement is not the manufacturer's net revenue.
- A blank CMS or Medicaid count was suppressed. It is not zero, and it is not used in a total.
- WAC is a list price. It is not the price a patient, plan, pharmacy, or PBM paid.
- A FAERS report is not proof the drug caused the event, and it is not one patient.
- A clinical trial record is not evidence the drug works or that it is selling.
