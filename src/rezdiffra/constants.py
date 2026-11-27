"""Shared labels. KPI copy lives here so the dashboard and the tests use one wording."""

FRESHNESS_LIVE = "live_near_live"
FRESHNESS_RECENT = "recent_periodic"
FRESHNESS_LAGGED = "historical_lagged"

FRESHNESS_LABELS = {
    FRESHNESS_LIVE: "LIVE / NEAR-LIVE",
    FRESHNESS_RECENT: "RECENT / PERIODIC",
    FRESHNESS_LAGGED: "HISTORICAL / LAGGED",
}

JOB_PRODUCT = "product"
JOB_REGULATORY = "regulatory"
JOB_CMS_SPENDING = "cms_spending"
JOB_CMS_GEOGRAPHY = "cms_geography"
JOB_MEDICAID = "medicaid"
JOB_FAERS = "faers"
JOB_TRIALS = "trials"
JOB_PRICING = "pricing"

JOB_ORDER = (
    JOB_PRODUCT,
    JOB_REGULATORY,
    JOB_CMS_SPENDING,
    JOB_CMS_GEOGRAPHY,
    JOB_MEDICAID,
    JOB_FAERS,
    JOB_TRIALS,
    JOB_PRICING,
)

PATIENT_COUNT_NOTE = (
    "Public sources do not provide a live national count of Rezdiffra patients. "
    "Use the reported figure for its source and reporting period."
)

FAERS_DISCLAIMER = (
    "FAERS reports do not establish that Rezdiffra caused the event. "
    "A report is not a unique patient, records can be revised, and the public API "
    "is updated quarterly and can lag by three months or more."
)

TRIAL_NOTE = (
    "A ClinicalTrials.gov registration does not show that the drug is effective "
    "or that it has been adopted in the market."
)

WAC_NOTE = (
    "WAC is a list-price measure. It is not the price paid by a patient, insurer, "
    "pharmacy, or PBM."
)

RETAIL_NOTE = (
    "Observed retail price is stored separately from WAC and from reimbursement. "
    "Do not combine them into one price."
)

MEDICAID_NOTE = (
    "Medicaid reimbursement is not manufacturer net revenue. "
    "Suppressed cells are excluded from totals and are not zeros. "
    "State reporting rules differ."
)

CLAIMS_NOTE = (
    "Claims and prescriptions are program statistics for the named period. "
    "They are not prescriptions filled today."
)

CAVEATS = (
    ("patient_counts", "adoption", PATIENT_COUNT_NOTE),
    ("claims", "adoption", CLAIMS_NOTE),
    (
        "wac",
        "pricing",
        WAC_NOTE,
    ),
    ("observed_retail", "pricing", RETAIL_NOTE),
    ("medicaid", "adoption", MEDICAID_NOTE),
    ("faers", "safety", FAERS_DISCLAIMER),
    ("clinical_trials", "regulatory", TRIAL_NOTE),
    (
        "incomparable_periods",
        "growth",
        "Year-over-year and quarter-over-quarter rates are left blank when the "
        "two periods do not cover the same span. A partial CMS year-to-date "
        "figure is not compared with a full year.",
    ),
)
