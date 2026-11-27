"""Medicaid State Drug Utilization, filtered to Rezdiffra labeler codes and NDCs."""

from __future__ import annotations

from datetime import datetime, timezone

from rezdiffra.constants import FRESHNESS_RECENT
from rezdiffra.models import JobContext, SourceResult
from rezdiffra.ndc import NdcError, to_ndc11
from rezdiffra.numbers import apply_suppression, as_bool, to_decimal
from rezdiffra.periods import parse_date
from rezdiffra.sources.common import dedupe, require_columns
from rezdiffra.store import fetch_all, insert_raw_changes, upsert_rows

SEARCH_URL = "https://data.medicaid.gov/api/1/search"


def run_medicaid(ctx: JobContext) -> SourceResult:
    retrieved_at = datetime.now(timezone.utc)
    warnings: list[str] = []
    labelers = list(ctx.labeler_codes)
    if ctx.labeler_source != "fda":
        warnings.append(
            f"Medicaid labeler codes came from {ctx.labeler_source} ({', '.join(labelers)}), "
            "not from a product refresh in this run."
        )
    if not labelers:
        raise RuntimeError("No Rezdiffra labeler code is available. Run the product job first.")

    ndc11s = _known_ndcs(ctx)
    strength_by_ndc = _strengths(ctx)
    current_year = datetime.now(timezone.utc).year
    years = range(ctx.settings.approval_year, current_year + 2)

    clean_rows = []
    raw_rows = []
    rejected = 0
    for year in years:
        dataset_id = _dataset_id(ctx, year)
        if not dataset_id:
            if year <= current_year:
                warnings.append(f"No Medicaid State Drug Utilization dataset for {year}.")
            continue
        published = _dataset_modified(ctx, dataset_id)
        source_url = f"https://data.medicaid.gov/dataset/{dataset_id}"
        for labeler in labelers:
            rows = _page_labeler(ctx, dataset_id, labeler)
            if not rows:
                continue
            require_columns(rows, ["ndc", "state", "year", "quarter", "suppression_used"], f"Medicaid {year}")
            for row in rows:
                try:
                    ndc11 = to_ndc11(str(row.get("ndc") or ""))
                except NdcError:
                    rejected += 1
                    continue
                product_name = row.get("product_name") or ""
                name_match = ctx.settings.brand_name.casefold() in product_name.casefold()
                generic_match = ctx.settings.generic_name.casefold() in product_name.casefold()
                if ndc11s and ndc11 not in ndc11s and not name_match and not generic_match:
                    rejected += 1
                    continue
                suppressed = as_bool(row.get("suppression_used"))
                measures = apply_suppression(
                    suppressed,
                    {
                        "units_reimbursed": to_decimal(row.get("units_reimbursed")),
                        "prescriptions": to_decimal(row.get("number_of_prescriptions")),
                        "total_reimbursed": to_decimal(row.get("total_amount_reimbursed")),
                        "medicaid_reimbursed": to_decimal(row.get("medicaid_amount_reimbursed")),
                        "non_medicaid_reimbursed": to_decimal(row.get("non_medicaid_amount_reimbursed")),
                    },
                )
                data_year = int(row["year"])
                data_quarter = int(row["quarter"])
                clean_rows.append(
                    {
                        "utilization_type": row.get("utilization_type") or "",
                        "state": row.get("state") or "",
                        "ndc11": ndc11,
                        "product_name": product_name,
                        "labeler_code": str(row.get("labeler_code") or labeler),
                        "data_year": data_year,
                        "data_quarter": data_quarter,
                        "suppression_used": suppressed,
                        **measures,
                        "strength_mg": strength_by_ndc.get(ndc11),
                        "data_period": f"{data_year} Q{data_quarter}",
                        "source": "CMS Medicaid State Drug Utilization",
                        "source_url": source_url,
                        "source_published_at": published,
                        "retrieved_at": retrieved_at,
                        "freshness_class": FRESHNESS_RECENT,
                    }
                )
                raw_rows.append(
                    {
                        "record_key": f"{data_year}|{data_quarter}|{row.get('state')}|{ndc11}|{row.get('utilization_type')}",
                        "source_url": source_url,
                        "data_period": f"{data_year} Q{data_quarter}",
                        "source_published_at": published,
                        "payload": row,
                    }
                )

    clean_rows, duplicates = dedupe(
        clean_rows, ["data_year", "data_quarter", "state", "ndc11", "utilization_type"]
    )
    rejected += duplicates
    if not clean_rows:
        warnings.append("Medicaid queries returned no Rezdiffra rows.")

    with ctx.engine.begin() as conn:
        raw_snapshots = insert_raw_changes(conn, "medicaid", raw_rows, retrieved_at)
        inserted, updated = upsert_rows(
            conn,
            "clean.medicaid_usage",
            clean_rows,
            ["data_year", "data_quarter", "state", "ndc11", "utilization_type"],
        )
    return SourceResult(
        source_name="medicaid",
        status="success",
        records_extracted=len(raw_rows) + rejected,
        records_inserted=inserted,
        records_updated=updated,
        records_rejected=rejected,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
    )


def _dataset_id(ctx: JobContext, year: int) -> str | None:
    payload = ctx.client.get_json(
        SEARCH_URL,
        {"fulltext": f"State Drug Utilization Data {year}", "page-size": 10},
    )
    results = (payload or {}).get("results") or {}
    items = results.values() if isinstance(results, dict) else results
    expected = f"State Drug Utilization Data {year}"
    for item in items:
        if isinstance(item, dict) and (item.get("title") or "").strip() == expected:
            return item.get("identifier")
    return None


def _dataset_modified(ctx: JobContext, dataset_id: str):
    url = f"https://data.medicaid.gov/api/1/metastore/schemas/dataset/items/{dataset_id}"
    try:
        payload = ctx.client.get_json(url, allow_not_found=True)
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    return parse_date(payload.get("modified"))


def _page_labeler(ctx: JobContext, dataset_id: str, labeler: str) -> list[dict]:
    url = f"https://data.medicaid.gov/api/1/datastore/query/{dataset_id}/0"
    rows: list[dict] = []
    offset = 0
    limit = 200
    total = None
    while True:
        payload = ctx.client.get_json(
            url,
            {
                "limit": limit,
                "offset": offset,
                "conditions[0][property]": "labeler_code",
                "conditions[0][value]": labeler,
                "conditions[0][operator]": "=",
            },
            allow_not_found=True,
        )
        if not payload:
            return rows
        batch = payload.get("results") or []
        if total is None and payload.get("count") is not None:
            total = int(payload["count"])
        rows.extend(batch)
        offset += len(batch)
        if not batch or (total is not None and offset >= total):
            return rows
        if offset > 20000:
            raise RuntimeError(f"Medicaid paging exceeded 20000 rows for {dataset_id}")


def _known_ndcs(ctx: JobContext) -> set[str]:
    with ctx.engine.begin() as conn:
        products = fetch_all(conn, "clean.product")
    return {row["ndc11"] for row in products}


def _strengths(ctx: JobContext) -> dict[str, int | None]:
    with ctx.engine.begin() as conn:
        products = fetch_all(conn, "clean.product")
    return {row["ndc11"]: row.get("strength_mg") for row in products}
