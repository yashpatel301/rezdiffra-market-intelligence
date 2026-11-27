"""Run the public-source jobs, rebuild KPI tables, and export the dashboard bridge."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from rezdiffra.constants import JOB_CMS_GEOGRAPHY, JOB_CMS_SPENDING, JOB_MEDICAID, JOB_ORDER, JOB_PRODUCT
from rezdiffra.export import write_exports
from rezdiffra.tableau import build_workbook
from rezdiffra.http_client import HttpClient
from rezdiffra.kpi import build_analytics
from rezdiffra.models import JobContext, SourceResult
from rezdiffra.sources.cms import run_cms_geography, run_cms_spending
from rezdiffra.sources.cms_api import fetch_cms_catalog
from rezdiffra.sources.faers import run_faers
from rezdiffra.sources.medicaid import run_medicaid
from rezdiffra.sources.pricing import run_pricing
from rezdiffra.sources.product import run_product
from rezdiffra.sources.regulatory import run_regulatory
from rezdiffra.sources.trials import run_trials
from rezdiffra.store import (
    assert_ready,
    finish_run,
    get_engine,
    labeler_codes_from_products,
    load_clean_data,
    replace_rows,
    start_run,
    upsert_caveats,
)

logger = logging.getLogger(__name__)

RUNNERS = {
    "product": run_product,
    "regulatory": run_regulatory,
    "cms_spending": run_cms_spending,
    "cms_geography": run_cms_geography,
    "medicaid": run_medicaid,
    "faers": run_faers,
    "trials": run_trials,
    "pricing": run_pricing,
}


def rebuild_analytics(engine) -> None:
    with engine.begin() as conn:
        data = load_clean_data(conn)
        tables = build_analytics(data)
        for name, rows in tables.items():
            replace_rows(conn, name, rows)
        upsert_caveats(conn)


def run_pipeline(settings, only: list[str] | None = None, export: bool = True) -> int:
    engine = get_engine(settings)
    assert_ready(engine)
    selected = list(only or JOB_ORDER)
    unknown = sorted(set(selected) - set(JOB_ORDER))
    if unknown:
        raise SystemExit(f"Unknown source: {', '.join(unknown)}")

    ctx = JobContext(settings=settings, client=HttpClient(settings), engine=engine)
    if JOB_CMS_SPENDING in selected or JOB_CMS_GEOGRAPHY in selected:
        logger.info("Loading the CMS data catalog")
        ctx.cms_catalog = fetch_cms_catalog(ctx.client)

    results = []
    for name in JOB_ORDER:
        if name not in selected:
            continue
        if name == JOB_MEDICAID and not ctx.labeler_codes:
            _fill_labelers(ctx)
        logger.info("Starting %s", name)
        result = _execute(ctx, name)
        results.append(result)
        if name == JOB_PRODUCT and result.labeler_codes:
            ctx.labeler_codes = result.labeler_codes
            ctx.labeler_source = "fda"
        for warning in result.warnings:
            logger.warning("%s: %s", name, warning)
        if result.status != "success":
            logger.error("%s failed: %s", name, result.error_message)

    rebuild_analytics(engine)
    if export:
        paths = write_exports(engine, settings.export_dir)
        logger.info("Wrote %s dashboard files to %s", len(paths), settings.export_dir)
        try:
            logger.info("Wrote Tableau workbook %s", build_workbook(settings.export_dir))
        except RuntimeError as exc:
            logger.warning("Skipped Tableau workbook: %s", exc)

    _print_summary(results)
    return 0 if results and all(result.status == "success" for result in results) else 1


def export_current(settings) -> None:
    engine = get_engine(settings)
    assert_ready(engine)
    rebuild_analytics(engine)
    paths = write_exports(engine, settings.export_dir)
    print(f"Wrote {len(paths)} files to {settings.export_dir}")
    try:
        print(f"Wrote Tableau workbook {build_workbook(settings.export_dir)}")
    except RuntimeError as exc:
        print(f"Skipped Tableau workbook: {exc}")


def _fill_labelers(ctx: JobContext) -> None:
    with ctx.engine.begin() as conn:
        codes = labeler_codes_from_products(conn)
    if codes:
        ctx.labeler_codes = codes
        ctx.labeler_source = "database"
        return
    ctx.labeler_codes = list(ctx.settings.bootstrap_labeler_codes)
    ctx.labeler_source = "bootstrap"


def _execute(ctx: JobContext, name: str) -> SourceResult:
    started = datetime.now(timezone.utc)
    with ctx.engine.begin() as conn:
        run_id = start_run(conn, name, started)
    try:
        result = RUNNERS[name](ctx)
    except Exception as exc:
        logger.exception("%s failed", name)
        result = SourceResult(source_name=name, status="failed", error_message=f"{type(exc).__name__}: {exc}")
    with ctx.engine.begin() as conn:
        finish_run(conn, run_id, result, datetime.now(timezone.utc))
    return result


def _print_summary(results: list[SourceResult]) -> None:
    print()
    print(f"{'source':<16} {'status':<10} {'extracted':>10} {'inserted':>9} {'updated':>8} {'rejected':>9}")
    for result in results:
        print(
            f"{result.source_name:<16} {result.status:<10} {result.records_extracted:>10} "
            f"{result.records_inserted:>9} {result.records_updated:>8} {result.records_rejected:>9}"
        )
    print()
