# Rezdiffra Market Intelligence & Monitoring Dashboard

## 1. Project Overview

Build a Python-based data ingestion and analytics pipeline that collects publicly available Rezdiffra (resmetirom) data, stores normalized data in PostgreSQL, calculates market/adoption metrics, and exposes selected reporting tables to Looker Studio.

### Primary goals

- Track Rezdiffra utilization and adoption using public claims/utilization data.
- Track prescription volume, beneficiaries, spending, and geographic distribution where publicly available.
- Monitor publicly observable pricing/list-price changes.
- Track FDA safety/regulatory information and adverse-event reports.
- Track clinical-trial activity.
- Distinguish true/current observations from lagged historical datasets.
- Maintain source history and retrieval timestamps so the dashboard can function as a monitoring system rather than a one-time report.

### Important limitation

There is no public real-time US patient-count feed for Rezdiffra. The project must label patient/utilization figures according to their source and reporting period rather than presenting them as live national patient counts.

---

## 2. High-Level Architecture

```text
Public Data Sources
       |
       v
Python ingestion / scraping / APIs
       |
       v
Raw PostgreSQL tables
       |
       v
Cleaning + normalization + validation
       |
       v
Analytics / KPI tables and views
       |
       +----------------------+
       |                      |
       v                      v
Local PostgreSQL        Google Sheets bridge
                              |
                              v
                       Looker Studio
                              |
                              v
                  Rezdiffra Intelligence Dashboard
```

### V1 cost target

$0.

- PostgreSQL: local machine
- Python: local
- Looker Studio: free
- Google Sheets: free bridge if required
- No paid cloud database initially

PostgreSQL can later be moved to a cloud provider without redesigning the core data model.

---

# 3. Core Data Sources

## 3.1 CMS Medicare Part D

### A. Medicare Quarterly Part D Spending by Drug

Purpose:
- Drug-level spending
- prescription/claim-related utilization
- beneficiary metrics where available
- quarterly trend monitoring

Source:
- CMS / Data.gov

Official dataset:
https://catalog.data.gov/dataset/medicare-quarterly-part-d-spending-by-drug-49c70

CMS states that the quarterly dataset contains preliminary Part D spending data beyond the latest annual dataset, is updated each quarter, and can change because of claims lag.

Priority: HIGH

Refresh:
- Quarterly / according to CMS release

Key fields to capture:
- drug/product name
- brand/generic
- quarter/year
- total spending
- claim/utilization measures available in the release
- beneficiary measures available in the release
- manufacturer
- source/reporting date

---

### B. CMS Prescription Drug Profiles Public Use Files

Purpose:
- Additional aggregated prescription utilization
- beneficiary demographics
- plan characteristics
- prescriber characteristics
- patient-pay information where available

Official CMS:
https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files/prescription-drug-profiles-puf

Priority: MEDIUM

Use only if the data structure provides useful Rezdiffra-level records for the selected reporting period.

---

### C. CMS Part D Prescriber / utilization data

Purpose:
- Prescriber-level utilization
- geographic analysis
- provider/NPI analysis
- top prescribers
- prescriber growth

Start by identifying the current CMS public-use dataset/API that exposes drug-level prescriber information.

Priority: HIGH if accessible for the target Rezdiffra records.

Important:
- Respect CMS suppression rules.
- Do not infer individual patients from suppressed/aggregated cells.

---

## 3.2 Medicaid State Drug Utilization Data

Purpose:
- Medicaid prescriptions
- reimbursement/spending
- state-level adoption
- state comparisons
- fee-for-service and managed-care utilization where reported

Source:
CMS Medicaid State Drug Utilization Data:
https://www.medicaid.gov/medicaid/prescription-drugs/state-drug-utilization-data/index.html

Useful dimensions:
- state
- quarter
- NDC/product
- prescriptions
- units
- reimbursement
- utilization type

Use FDA NDC information to map Rezdiffra/resmetirom NDCs to the Medicaid records.

Priority: HIGH

Refresh:
- Depends on CMS/state reporting schedule

Caution:
- Suppressed counts must remain suppressed.
- Reimbursement is not the same as manufacturer net revenue.
- Rebates and other price concessions can affect interpretation.

---

## 3.3 FDA / openFDA

### A. Drug Adverse Events / FAERS

Purpose:
- Adverse-event monitoring
- report counts
- event categories
- seriousness indicators
- temporal trend

Official API:
https://open.fda.gov/apis/drug/event/

The openFDA adverse-event API is based on FAERS. FDA states that the public API is updated quarterly and can lag by three months or more.

Priority: HIGH

Important limitation:
- A report does not establish causality.
- Reports are not a count of unique patients.
- Records may be updated/revised.
- Never present FAERS reports as confirmed Rezdiffra adverse reactions.

Suggested metrics:
- total reports
- serious reports
- event counts by preferred term
- reporting month/quarter
- reporter/source where appropriate
- trend vs previous period

---

### B. FDA Drug Labeling

Purpose:
- Current prescribing information
- label revision monitoring
- indication
- dosage
- warnings
- adverse reactions
- drug interactions

Official openFDA:
https://open.fda.gov/apis/drug/label/

Official DailyMed Rezdiffra record:
https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=e67ea09f-a840-439c-86c8-f98585f978b2

Current known DailyMed record:
- REZDIFFRA / resmetirom
- NDCs include 82576-060, 82576-080, 82576-100
- effective date shown by DailyMed: 2026-07-29

Priority: HIGH

Suggested stored fields:
- label effective date
- label version/update date
- indication text
- dosage strengths
- warnings
- contraindications
- NDCs
- source URL
- retrieval timestamp

---

### C. FDA Drugs@FDA / regulatory information

Purpose:
- approval information
- NDA
- approval history
- regulatory changes

Official FDA:
https://www.accessdata.fda.gov/scripts/cder/daf/

Known Rezdiffra NDA:
- NDA 217785

Priority: MEDIUM

---

### D. FDA Drug Shortages / Recalls

Purpose:
- Detect product availability issues
- recall/enforcement activity
- manufacturing/supply signals

Sources:
https://open.fda.gov/apis/drug/
https://www.fda.gov/drugs/drug-safety-and-availability/drug-shortages

Priority: MEDIUM

---

# 4. Rezdiffra Product / NDC Master Data

Create a canonical drug table.

Suggested fields:

```text
product_id
brand_name
generic_name
manufacturer
nda_number
ndc
strength_mg
dosage_form
route
effective_date
source
source_url
retrieved_at
```

Known Rezdiffra strengths:
- 60 mg
- 80 mg
- 100 mg

Known labeler:
- Madrigal Pharmaceuticals, Inc.

Known NDA:
- 217785

Do not hard-code NDCs forever. Refresh them from FDA/DailyMed and preserve historical changes.

---

# 5. Pricing Monitoring

## 5.1 Manufacturer price-transparency information

Monitor official Madrigal/Rezdiffra price-transparency publications where available.

Potential metrics:
- WAC/list price
- strength
- package size
- state
- effective date
- publication date
- source document
- retrieval timestamp

Priority: HIGH

Important:
WAC is a list-price measure, not necessarily the price paid by a patient, insurer, pharmacy, or PBM.

---

## 5.2 Retail / observed price sources

Potential sources:
- GoodRx
- other publicly visible pharmacy-price pages
- publicly available insurer or state price information where permitted

Priority: OPTIONAL / SECONDARY

Use these only if the source terms permit automated collection.

Suggested metric:

```text
observed_price
source
location
strength
package
observed_at
```

Do not combine observed retail prices and WAC into one "price" field.

---

# 6. ClinicalTrials.gov

Purpose:
- Track resmetirom/Rezdiffra studies
- recruiting studies
- study status
- phase
- locations
- sponsors
- study dates

Official source:
https://clinicaltrials.gov/

API documentation:
https://clinicaltrials.gov/data-api/api

Priority: MEDIUM

Search strategy:
- intervention = resmetirom
- optionally search REZDIFFRA
- retain study ID as the primary key

Suggested fields:

```text
study_id
brief_title
official_title
overall_status
phase
study_type
sponsor
conditions
interventions
start_date
completion_date
last_update_date
locations
source
retrieved_at
```

Do not treat a registered clinical trial as evidence of efficacy or market adoption.

---

# 7. FDA / DailyMed Product Information

Create a product-information layer containing:

- approval date
- current indication
- strengths
- dosage
- NDCs
- label revision date
- warnings
- contraindications
- major adverse reactions
- drug interactions

This is primarily informational rather than an adoption metric.

---

# 8. Metrics / KPI Layer

## Market adoption

```text
Medicare beneficiaries
Medicare claims/utilization
Medicare spending
Medicaid prescriptions
Medicaid spending/reimbursement
Unique prescribers
States with reported utilization
```

## Growth

```text
QoQ beneficiary growth
YoY beneficiary growth
QoQ prescription growth
YoY prescription growth
QoQ spending growth
YoY spending growth
Prescriber growth
State growth
```

## Economics

```text
spend_per_beneficiary
spend_per_claim
reimbursement_per_prescription
WAC
WAC_change
observed_retail_price
```

## Geographic

```text
prescriptions by state
beneficiaries by state
spending by state
prescribers by state
growth by state
```

## Safety

```text
FAERS report count
serious report count
top reported events
event trend
```

## Regulatory

```text
latest label date
latest FDA update
latest recall
latest shortage status
```

---

# 9. Data Freshness Model

Every dataset must contain:

```text
data_period
source_published_at
retrieved_at
last_updated_at
```

Dashboard labels:

### LIVE / NEAR-LIVE

Examples:
- website-observed pricing
- FDA product information changes
- selected API observations

### RECENT / PERIODIC

Examples:
- Medicaid utilization
- FDA FAERS

### HISTORICAL / LAGGED

Examples:
- annual Medicare utilization
- older CMS datasets

Never label a lagged CMS beneficiary figure as a current national patient count.

---

# 10. PostgreSQL Schema

Suggested structure:

```text
rezdiffra_product
rezdiffra_pricing
medicare_usage
medicare_prescribers
medicaid_usage
prescribers
geographic_usage
fda_adverse_events
fda_regulatory_events
clinical_trials
data_sources
etl_runs
```

Every table should contain source/provenance fields where practical:

```text
source
source_url
retrieved_at
```

---

# 11. ETL Pipeline

```text
Extract
  |
  +-- CMS
  +-- Medicaid
  +-- FDA/openFDA
  +-- DailyMed
  +-- ClinicalTrials.gov
  +-- Pricing sources
  |
  v
Raw layer
  |
  v
Normalize
  |
  v
Validate
  |
  v
PostgreSQL
  |
  v
KPI calculations
  |
  v
Dashboard tables/views
```

Recommended Python libraries:

```text
requests
httpx
pandas
sqlalchemy
psycopg2-binary
beautifulsoup4
lxml
pydantic
python-dotenv
tenacity
```

Optional:

```text
APScheduler
pytest
great_expectations
```

---

# 12. Database Layers

Use three logical layers.

## Raw

Store source data with minimal transformation.

```text
raw_cms_*
raw_medicaid_*
raw_fda_*
raw_trials_*
raw_pricing_*
```

## Clean

Normalize names, dates, NDCs, states, strengths, etc.

```text
clean_usage
clean_pricing
clean_events
clean_trials
```

## Analytics

Dashboard-ready tables/views.

```text
kpi_market_snapshot
kpi_usage_trend
kpi_price_trend
kpi_geography
kpi_safety
kpi_trials
```

---

# 13. Looker Studio

Recommended V1:

```text
Local PostgreSQL
       |
       v
Python export
       |
       v
Google Sheets
       |
       v
Looker Studio
```

Use PostgreSQL as the source of truth.

Google Sheets is only the dashboard bridge.

Google's Looker Studio documentation states that Google Sheets can refresh every 15 minutes, while PostgreSQL can support minute-level freshness options when directly connected.

Official:
https://docs.cloud.google.com/data-studio/manage-data-freshness

Later:

```text
Cloud PostgreSQL
       |
       v
Looker Studio
```

No database migration should be necessary at the logical schema level.

---

# 14. Dashboard Pages

## Page 1 — Executive Overview

Cards:

- Latest reported beneficiaries
- Latest prescriptions
- Latest spending
- Latest WAC
- YoY growth
- QoQ growth
- Latest safety-report count
- Latest data refresh

Include a clear data-freshness indicator.

---

## Page 2 — Adoption & Usage

Charts:

- beneficiaries over time
- prescriptions over time
- spending over time
- spending per beneficiary
- Medicare vs Medicaid
- QoQ / YoY growth

---

## Page 3 — Geographic Adoption

Charts:

- US state map
- top states by utilization
- top states by spending
- fastest-growing states

---

## Page 4 — Pricing

Charts:

- WAC history
- WAC by strength
- observed retail price history
- price change alerts

Clearly distinguish:
- WAC
- retail observed price
- reimbursement
- patient cost

---

## Page 5 — Prescriber Intelligence

Charts:

- unique prescribers
- top prescribers
- prescriber growth
- geographic prescriber concentration

Only use publicly available aggregated information.

---

## Page 6 — Safety Monitor

Charts:

- FAERS reports over time
- serious vs non-serious reports
- top reported events
- latest reporting period

Include a prominent disclaimer that FAERS reports do not establish causality.

---

## Page 7 — Regulatory & Clinical

Display:

- latest FDA label
- label changes
- approval information
- NDCs
- clinical trial count
- recruiting trials
- trial status
- latest regulatory events

---

# 15. Data Quality / Validation

Every ETL job should validate:

- duplicate records
- missing dates
- invalid NDCs
- unexpected strengths
- negative/zero prices
- abnormal utilization changes
- source schema changes
- suppressed CMS/Medicaid values
- duplicate clinical-trial IDs

Create an ETL log:

```text
etl_run_id
source
started_at
completed_at
records_extracted
records_inserted
records_updated
records_rejected
status
error_message
```

---

# 16. Alerts

Later versions can add:

```text
WAC price change
New FDA label
New clinical trial
Clinical trial status change
Large utilization change
New recall
Drug shortage
Large adverse-event reporting change
```

Example:

```text
IF current_wac != previous_wac
THEN price_change_alert = TRUE
```

---

# 17. Source Priority

## Must Have

1. CMS Medicare Part D
2. CMS Medicaid State Drug Utilization
3. FDA/openFDA adverse events
4. FDA/DailyMed product information
5. Manufacturer pricing information

## Strongly Recommended

6. ClinicalTrials.gov
7. FDA regulatory information
8. FDA NDC Directory

## Optional

9. GoodRx / publicly visible retail pricing
10. Other public insurer/state pricing sources
11. Public news/company announcements

---

# 18. Source Governance

For every source maintain:

```text
source_name
source_type
official_url
api_url
access_method
refresh_frequency
terms_checked
last_successful_run
last_schema_check
```

Prefer official APIs/downloads over scraping HTML.

Do not scrape a site when an official API/download is available.

Respect:
- robots.txt where applicable
- API terms
- rate limits
- attribution requirements
- website terms of service

---

# 19. Important Analytical Caveats

### Patient counts

Do not claim to know the total number of current US Rezdiffra patients from these public datasets.

Use:

> "Reported beneficiaries in [source/reporting period]"

rather than:

> "Current Rezdiffra patients"

### Claims

Claims/utilization are not necessarily prescriptions filled today.

### WAC

WAC is not the same as actual transaction price or patient out-of-pocket cost.

### Medicaid

State reporting and suppression rules vary.

### FAERS

Adverse-event reports do not prove causality and are not unique-patient counts.

### ClinicalTrials.gov

A registered study does not mean the drug is effective or commercially successful.

---

# 20. Suggested MVP

Build in this order.

### Phase 1

- PostgreSQL setup
- Rezdiffra product/NDC master
- CMS ingestion
- Medicaid ingestion
- FDA/openFDA ingestion
- source metadata
- ETL logging

### Phase 2

- pricing monitor
- ClinicalTrials.gov ingestion
- KPI calculations
- historical snapshots
- data-quality checks

### Phase 3

- Google Sheets dashboard bridge
- Looker Studio dashboard
- freshness indicators
- charts and filters

### Phase 4

- automated scheduled ETL
- alerts
- anomaly detection
- cloud deployment if desired

---

# 21. Final MVP Architecture

```text
                 PUBLIC SOURCES
                      |
        +-------------+-------------+
        |             |             |
       CMS           FDA       ClinicalTrials
        |             |             |
        |        DailyMed           |
        |             |             |
        +-------------+-------------+
                      |
                      v
               Python ETL
                      |
                      v
             PostgreSQL (LOCAL)
                      |
          +-----------+-----------+
          |                       |
       Raw/Clean               Analytics
          |                       |
          +-----------+-----------+
                      |
                      v
                Google Sheets
                      |
                      v
                Looker Studio
                      |
                      v
        REZDIFFRA MARKET INTELLIGENCE
```

---

# 22. Official Reference Sources

- CMS Part D Claims Data:
  https://www.cms.gov/medicare/coverage/prescription-drug-coverage/part-d-claims-data

- CMS Medicare Quarterly Part D Spending by Drug:
  https://catalog.data.gov/dataset/medicare-quarterly-part-d-spending-by-drug-49c70

- CMS Prescription Drug Profiles PUF:
  https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files/prescription-drug-profiles-puf

- CMS Medicaid State Drug Utilization:
  https://www.medicaid.gov/medicaid/prescription-drugs/state-drug-utilization-data/index.html

- openFDA:
  https://open.fda.gov/apis/

- openFDA Drug APIs:
  https://open.fda.gov/apis/drug/

- openFDA Drug Adverse Events:
  https://open.fda.gov/apis/drug/event/

- DailyMed Rezdiffra:
  https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=e67ea09f-a840-439c-86c8-f98585f978b2

- FDA Drugs@FDA:
  https://www.accessdata.fda.gov/scripts/cder/daf/

- ClinicalTrials.gov:
  https://clinicaltrials.gov/

- ClinicalTrials.gov API:
  https://clinicaltrials.gov/data-api/api

- Looker Studio data freshness:
  https://docs.cloud.google.com/data-studio/manage-data-freshness

---

# 23. Success Criteria

The project is considered MVP-complete when:

- [ ] Rezdiffra product/NDC master exists
- [ ] At least 3 public sources are ingested automatically
- [ ] Raw data is preserved
- [ ] Clean normalized tables exist
- [ ] Historical snapshots are maintained
- [ ] Usage/adoption KPIs calculate automatically
- [ ] Pricing changes can be detected
- [ ] FDA safety data can be refreshed
- [ ] Clinical-trial status can be refreshed
- [ ] Source freshness is visible
- [ ] Looker Studio dashboard works
- [ ] Every metric has source + reporting-period metadata
- [ ] Dashboard clearly distinguishes live/near-live vs lagged data
- [ ] No paid infrastructure is required for V1
