"""Job order for `python -m rezdiffra run`."""

from rezdiffra.sources.cms import run_cms_geography, run_cms_spending
from rezdiffra.sources.faers import run_faers
from rezdiffra.sources.medicaid import run_medicaid
from rezdiffra.sources.pricing import run_pricing
from rezdiffra.sources.product import run_product
from rezdiffra.sources.regulatory import run_regulatory
from rezdiffra.sources.trials import run_trials

__all__ = [
    "run_cms_geography",
    "run_cms_spending",
    "run_faers",
    "run_medicaid",
    "run_pricing",
    "run_product",
    "run_regulatory",
    "run_trials",
]
