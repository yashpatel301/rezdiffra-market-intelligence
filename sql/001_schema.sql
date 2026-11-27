-- Rezdiffra market intelligence schema.
-- Idempotent: safe to run more than once via `python -m rezdiffra init-db`.

CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS clean;
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS meta.data_sources (
    source_name text PRIMARY KEY,
    job_name text NOT NULL,
    source_type text NOT NULL,
    official_url text,
    api_url text,
    access_method text NOT NULL,
    refresh_frequency text,
    freshness_class text NOT NULL,
    terms_checked date,
    last_successful_run timestamptz,
    last_schema_check timestamptz,
    notes text
);

CREATE TABLE IF NOT EXISTS meta.etl_runs (
    etl_run_id bigserial PRIMARY KEY,
    source text NOT NULL,
    started_at timestamptz NOT NULL,
    completed_at timestamptz,
    records_extracted integer,
    records_inserted integer,
    records_updated integer,
    records_rejected integer,
    status text NOT NULL,
    error_message text,
    validation_notes text
);

CREATE INDEX IF NOT EXISTS etl_runs_source_started_idx
    ON meta.etl_runs (source, started_at DESC);

CREATE TABLE IF NOT EXISTS meta.metric_caveats (
    caveat_id text PRIMARY KEY,
    applies_to text NOT NULL,
    statement text NOT NULL
);

CREATE TABLE IF NOT EXISTS raw.records (
    raw_id bigserial PRIMARY KEY,
    source_name text NOT NULL,
    record_key text NOT NULL,
    source_url text,
    data_period text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    payload_hash text NOT NULL,
    payload jsonb NOT NULL
);

CREATE INDEX IF NOT EXISTS raw_records_source_key_idx
    ON raw.records (source_name, record_key, retrieved_at DESC);

CREATE TABLE IF NOT EXISTS clean.product (
    ndc11 text PRIMARY KEY,
    package_ndc text,
    product_ndc text,
    brand_name text NOT NULL,
    generic_name text NOT NULL,
    manufacturer text,
    nda_number text,
    strength_mg integer,
    dosage_form text,
    route text,
    package_description text,
    marketing_start_date date,
    set_id text,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.medicare_usage (
    medicare_usage_id bigserial PRIMARY KEY,
    dataset_kind text NOT NULL,
    brand_name text,
    generic_name text NOT NULL,
    manufacturer_name text NOT NULL,
    period_label text NOT NULL,
    period_start date,
    period_end date,
    period_grain text NOT NULL,
    beneficiaries numeric,
    claims numeric,
    spending numeric,
    avg_spend_per_beneficiary numeric,
    avg_spend_per_claim numeric,
    dosage_units numeric,
    outlier_flag text,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL,
    CONSTRAINT medicare_usage_uq UNIQUE (dataset_kind, generic_name, manufacturer_name, period_label)
);

CREATE TABLE IF NOT EXISTS clean.medicare_geography (
    medicare_geography_id bigserial PRIMARY KEY,
    data_year integer NOT NULL,
    geo_level text NOT NULL,
    geo_code text NOT NULL DEFAULT '',
    geo_desc text NOT NULL DEFAULT '',
    brand_name text,
    generic_name text NOT NULL,
    prescribers numeric,
    claims numeric,
    fills_30day numeric,
    spending numeric,
    beneficiaries numeric,
    beneficiaries_suppressed boolean NOT NULL DEFAULT false,
    ge65_claims numeric,
    ge65_spending numeric,
    ge65_beneficiaries numeric,
    ge65_beneficiaries_suppressed boolean NOT NULL DEFAULT false,
    lis_beneficiary_cost_share numeric,
    nonlis_beneficiary_cost_share numeric,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL,
    CONSTRAINT medicare_geography_uq UNIQUE (data_year, geo_level, geo_code, geo_desc, generic_name)
);

CREATE TABLE IF NOT EXISTS clean.medicaid_usage (
    medicaid_usage_id bigserial PRIMARY KEY,
    utilization_type text NOT NULL,
    state text NOT NULL,
    ndc11 text NOT NULL,
    product_name text,
    labeler_code text,
    data_year integer NOT NULL,
    data_quarter integer NOT NULL,
    suppression_used boolean NOT NULL,
    units_reimbursed numeric,
    prescriptions numeric,
    total_reimbursed numeric,
    medicaid_reimbursed numeric,
    non_medicaid_reimbursed numeric,
    strength_mg integer,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL,
    CONSTRAINT medicaid_usage_uq UNIQUE (data_year, data_quarter, state, ndc11, utilization_type)
);

CREATE TABLE IF NOT EXISTS clean.adverse_events (
    safetyreportid text PRIMARY KEY,
    receive_date date,
    receive_month text,
    serious boolean NOT NULL,
    seriousness_death boolean NOT NULL,
    seriousness_hospitalization boolean NOT NULL,
    seriousness_life_threatening boolean NOT NULL,
    seriousness_disabling boolean NOT NULL,
    seriousness_congenital boolean NOT NULL,
    seriousness_other boolean NOT NULL,
    reporter_country text,
    occur_country text,
    drug_role text NOT NULL,
    reactions jsonb NOT NULL,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.drug_labels (
    set_id text PRIMARY KEY,
    version text,
    effective_date date,
    brand_name text,
    generic_name text,
    application_number text,
    indication text,
    dosage text,
    warnings text,
    contraindications text,
    adverse_reactions text,
    drug_interactions text,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.regulatory_events (
    event_type text NOT NULL,
    event_key text NOT NULL,
    event_date date,
    title text,
    summary text,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL,
    PRIMARY KEY (event_type, event_key)
);

CREATE TABLE IF NOT EXISTS clean.clinical_trials (
    nct_id text PRIMARY KEY,
    brief_title text,
    official_title text,
    overall_status text,
    phase text,
    study_type text,
    sponsor text,
    conditions jsonb,
    interventions jsonb,
    start_date text,
    completion_date text,
    last_update_date date,
    locations jsonb,
    location_count integer,
    study_url text,
    data_period text,
    source text NOT NULL,
    source_url text,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.pricing (
    price_id bigserial PRIMARY KEY,
    price_type text NOT NULL,
    strength_mg integer NOT NULL,
    package_description text NOT NULL DEFAULT '',
    amount numeric NOT NULL,
    currency text NOT NULL DEFAULT 'USD',
    state text NOT NULL DEFAULT '',
    effective_date date NOT NULL,
    publication_date date,
    notes text,
    data_period text,
    source text NOT NULL,
    source_url text NOT NULL,
    source_published_at date,
    retrieved_at timestamptz NOT NULL,
    freshness_class text NOT NULL,
    CONSTRAINT pricing_type_ck CHECK (price_type IN ('wac', 'observed_retail')),
    CONSTRAINT pricing_amount_ck CHECK (amount > 0),
    CONSTRAINT pricing_key_uq UNIQUE (
        price_type, strength_mg, package_description, state, effective_date, source
    )
);

CREATE TABLE IF NOT EXISTS analytics.alerts (
    alert_id bigserial PRIMARY KEY,
    alert_type text NOT NULL,
    detected_at timestamptz NOT NULL,
    subject_key text NOT NULL,
    previous_value text,
    current_value text,
    detail text,
    CONSTRAINT alerts_uq UNIQUE (alert_type, subject_key, previous_value, current_value)
);

CREATE TABLE IF NOT EXISTS analytics.kpi_market_snapshot (
    metric_key text PRIMARY KEY,
    metric_label text NOT NULL,
    value_numeric numeric,
    value_text text,
    unit text,
    data_period text,
    freshness_class text,
    freshness_label text,
    source text,
    source_url text,
    reporting_note text,
    retrieved_at timestamptz
);

CREATE TABLE IF NOT EXISTS analytics.kpi_usage_trend (
    program text NOT NULL,
    dataset_kind text NOT NULL,
    period_label text NOT NULL,
    period_start date,
    period_end date,
    period_grain text,
    beneficiaries numeric,
    claims_or_prescriptions numeric,
    amount numeric,
    amount_label text,
    amount_per_beneficiary numeric,
    amount_per_utilization numeric,
    states_with_reported_utilization integer,
    suppressed_row_count integer,
    reported_row_count integer,
    yoy_change_beneficiaries numeric,
    yoy_change_utilization numeric,
    yoy_change_amount numeric,
    qoq_change_beneficiaries numeric,
    qoq_change_utilization numeric,
    qoq_change_amount numeric,
    growth_note text,
    freshness_class text,
    freshness_label text,
    source text,
    source_url text,
    reporting_note text,
    retrieved_at timestamptz,
    PRIMARY KEY (program, dataset_kind, period_label)
);

CREATE TABLE IF NOT EXISTS analytics.kpi_geography (
    data_year integer NOT NULL,
    geo_level text NOT NULL,
    geo_code text NOT NULL DEFAULT '',
    geo_desc text NOT NULL DEFAULT '',
    prescribers numeric,
    claims numeric,
    spending numeric,
    beneficiaries numeric,
    beneficiaries_suppressed boolean NOT NULL,
    yoy_change_claims numeric,
    yoy_change_spending numeric,
    yoy_change_beneficiaries numeric,
    growth_note text,
    freshness_class text,
    freshness_label text,
    source text,
    source_url text,
    data_period text,
    reporting_note text,
    retrieved_at timestamptz,
    PRIMARY KEY (data_year, geo_level, geo_code, geo_desc)
);

CREATE TABLE IF NOT EXISTS analytics.kpi_safety_trend (
    receive_month text PRIMARY KEY,
    reports_mentioning_drug integer,
    suspect_reports integer,
    serious_suspect_reports integer,
    serious_mention_reports integer,
    freshness_class text,
    freshness_label text,
    source text,
    source_url text,
    data_period text,
    source_published_at date,
    disclaimer text,
    retrieved_at timestamptz
);

CREATE TABLE IF NOT EXISTS analytics.kpi_safety_terms (
    drug_role_scope text NOT NULL,
    preferred_term text NOT NULL,
    report_count integer NOT NULL,
    rank integer NOT NULL,
    disclaimer text,
    PRIMARY KEY (drug_role_scope, preferred_term)
);

CREATE TABLE IF NOT EXISTS analytics.kpi_trials (
    nct_id text PRIMARY KEY,
    brief_title text,
    official_title text,
    overall_status text,
    phase text,
    study_type text,
    sponsor text,
    conditions text,
    interventions text,
    start_date text,
    completion_date text,
    last_update_date date,
    location_count integer,
    study_url text,
    freshness_class text,
    freshness_label text,
    source text,
    source_url text,
    reporting_note text,
    retrieved_at timestamptz
);

CREATE TABLE IF NOT EXISTS analytics.kpi_price_trend (
    price_type text NOT NULL,
    strength_mg integer NOT NULL,
    package_description text NOT NULL DEFAULT '',
    state text NOT NULL DEFAULT '',
    effective_date date NOT NULL,
    publication_date date,
    amount numeric NOT NULL,
    previous_amount numeric,
    amount_change numeric,
    change_ratio numeric,
    currency text,
    freshness_class text,
    freshness_label text,
    source text,
    source_url text,
    reporting_note text,
    retrieved_at timestamptz,
    PRIMARY KEY (price_type, strength_mg, package_description, state, effective_date, source)
);

CREATE TABLE IF NOT EXISTS analytics.kpi_regulatory (
    event_type text NOT NULL,
    event_key text NOT NULL,
    event_date date,
    title text,
    summary text,
    freshness_class text,
    freshness_label text,
    source text,
    source_url text,
    data_period text,
    retrieved_at timestamptz,
    PRIMARY KEY (event_type, event_key)
);

CREATE TABLE IF NOT EXISTS analytics.kpi_freshness (
    source_name text PRIMARY KEY,
    job_name text,
    source_type text,
    freshness_class text,
    freshness_label text,
    refresh_frequency text,
    official_url text,
    data_period text,
    source_published_at date,
    last_successful_run timestamptz,
    last_status text,
    records_extracted integer,
    records_rejected integer,
    validation_notes text
);

COMMENT ON TABLE analytics.kpi_market_snapshot IS
    'Executive cards. Beneficiary figures are reported counts for a named source and period, not live national patient counts.';

INSERT INTO meta.data_sources (
    source_name, job_name, source_type, official_url, api_url, access_method,
    refresh_frequency, freshness_class, notes
) VALUES
(
    'product',
    'product',
    'product_master',
    'https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=e67ea09f-a840-439c-86c8-f98585f978b2',
    'https://api.fda.gov/drug/ndc.json',
    'api',
    'When FDA or DailyMed publishes a label or NDC change',
    'live_near_live',
    'NDC and strength master built from the openFDA NDC Directory and DailyMed packaging. NDCs are refreshed from those sources on each run rather than kept as a fixed list.'
),
(
    'cms_part_d_quarterly',
    'cms_spending',
    'utilization',
    'https://catalog.data.gov/dataset/medicare-quarterly-part-d-spending-by-drug-49c70',
    'https://data.cms.gov/data.json',
    'api',
    'Quarterly, when CMS releases the file',
    'recent_periodic',
    'Preliminary Part D spending. CMS says the quarterly file can change because of claims lag. Periods are stored as published and are not relabeled as live patient counts.'
),
(
    'cms_part_d_annual',
    'cms_spending',
    'utilization',
    'https://data.cms.gov/summary-statistics-on-use-and-payments/medicare-medicaid-spending-by-drug/medicare-part-d-spending-by-drug',
    'https://data.cms.gov/data.json',
    'api',
    'Annual',
    'historical_lagged',
    'Annual Part D spending by drug. Kept as its own series so it is not stitched to a partial quarterly period.'
),
(
    'cms_part_d_geography',
    'cms_geography',
    'utilization',
    'https://data.cms.gov/provider-summary-by-type-of-service/medicare-part-d-prescribers',
    'https://data.cms.gov/data.json',
    'api',
    'Annual',
    'historical_lagged',
    'Prescribers by geography and drug. Suppressed beneficiary cells stay null. Provider-level NPI files are not loaded in this version.'
),
(
    'medicaid_state_drug_utilization',
    'medicaid',
    'utilization',
    'https://www.medicaid.gov/medicaid/prescription-drugs/state-drug-utilization-data/index.html',
    'https://data.medicaid.gov/api/1/datastore/query',
    'api',
    'When CMS posts a state drug utilization year',
    'recent_periodic',
    'State Medicaid utilization for Rezdiffra NDCs. Suppressed rows stay suppressed. Reimbursement is not manufacturer net revenue.'
),
(
    'openfda_faers',
    'faers',
    'safety',
    'https://open.fda.gov/apis/drug/event/',
    'https://api.fda.gov/drug/event.json',
    'api',
    'Quarterly. The public API can lag by three months or more.',
    'recent_periodic',
    'FAERS reports via openFDA. A report does not establish causality and is not a unique patient.'
),
(
    'openfda_label',
    'regulatory',
    'regulatory',
    'https://open.fda.gov/apis/drug/label/',
    'https://api.fda.gov/drug/label.json',
    'api',
    'When the label changes',
    'live_near_live',
    'Current prescribing information. DailyMed SPL history is stored alongside the openFDA label text.'
),
(
    'openfda_drugsfda',
    'regulatory',
    'regulatory',
    'https://www.accessdata.fda.gov/scripts/cder/daf/',
    'https://api.fda.gov/drug/drugsfda.json',
    'api',
    'When FDA posts an application update',
    'live_near_live',
    'Drugs@FDA application history for NDA 217785, including the original approval and later submissions.'
),
(
    'openfda_enforcement',
    'regulatory',
    'regulatory',
    'https://open.fda.gov/apis/drug/enforcement/',
    'https://api.fda.gov/drug/enforcement.json',
    'api',
    'When FDA posts an enforcement report',
    'live_near_live',
    'Recall and enforcement reports. An empty result means openFDA returned no Rezdiffra match, not that every supply signal was checked. Drug-shortage HTML pages are not scraped.'
),
(
    'clinicaltrials',
    'trials',
    'trials',
    'https://clinicaltrials.gov/',
    'https://clinicaltrials.gov/api/v2/studies',
    'api',
    'When the registry record changes',
    'live_near_live',
    'Studies with intervention resmetirom or REZDIFFRA. Registration is not evidence of efficacy or commercial adoption.'
),
(
    'pricing_file',
    'pricing',
    'pricing',
    NULL,
    NULL,
    'manual_file',
    'When an official price file is updated locally',
    'recent_periodic',
    'WAC and observed retail prices stay in separate price_type values. Load only figures taken from a publication whose terms allow use. This version does not scrape pharmacy price pages.'
)
ON CONFLICT (source_name) DO UPDATE SET
    job_name = EXCLUDED.job_name,
    source_type = EXCLUDED.source_type,
    official_url = EXCLUDED.official_url,
    api_url = EXCLUDED.api_url,
    access_method = EXCLUDED.access_method,
    refresh_frequency = EXCLUDED.refresh_frequency,
    freshness_class = EXCLUDED.freshness_class,
    notes = EXCLUDED.notes;
