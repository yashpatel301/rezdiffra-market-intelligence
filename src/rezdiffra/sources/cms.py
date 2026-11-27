"""Medicare Part D spending (quarterly and annual) and prescriber geography."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from rezdiffra.constants import FRESHNESS_LAGGED, FRESHNESS_RECENT
from rezdiffra.models import JobContext, SourceResult
from rezdiffra.numbers import to_decimal
from rezdiffra.periods import parse_cms_period, parse_date
from rezdiffra.sources.cms_api import page_cms
from rezdiffra.sources.common import dataset_api_url, dedupe, require_columns, select_datasets
from rezdiffra.store import insert_raw_changes, upsert_rows

QUARTERLY_PREFIX = "Medicare Quarterly Part D Spending by Drug"
ANNUAL_PREFIX = "Medicare Part D Spending by Drug"
GEO_PREFIX = "Medicare Part D Prescribers - by Geography and Drug"


def run_cms_spending(ctx: JobContext) -> SourceResult:
    if not ctx.cms_catalog:
        raise RuntimeError("CMS catalog was not loaded")
    retrieved_at = datetime.now(timezone.utc)
    warnings: list[str] = []
    quarterly = select_datasets(ctx.cms_catalog, QUARTERLY_PREFIX)
    annual = select_datasets(ctx.cms_catalog, ANNUAL_PREFIX, exclude="Quarterly")
    if not quarterly:
        raise RuntimeError("CMS catalog has no quarterly Part D spending dataset")
    if not annual:
        raise RuntimeError("CMS catalog has no annual Part D spending dataset")

    clean_rows = []
    raw_rows = []
    extracted = 0
    for dataset, kind, freshness in (
        (quarterly[-1], "quarterly", FRESHNESS_RECENT),
        (annual[-1], "annual", FRESHNESS_LAGGED),
    ):
        api_url = dataset_api_url(dataset)
        published = parse_date(dataset.get("modified"))
        rows = page_cms(ctx.client, api_url, {"filter[Gnrc_Name]": "Resmetirom"})
        require_columns(rows, ["Brnd_Name", "Gnrc_Name", "Mftr_Name"], f"CMS {kind} Part D")
        matched = [row for row in rows if ctx.settings.matches_product(row.get("Brnd_Name"), row.get("Gnrc_Name"))]
        extracted += len(matched)
        if not matched:
            warnings.append(f"CMS {kind} Part D returned no Rezdiffra rows.")
        for row in matched:
            raw_rows.append(
                {
                    "record_key": f"{kind}|{row.get('Mftr_Name')}|{row.get('Gnrc_Name')}|{row.get('Year', 'wide')}",
                    "source_url": api_url,
                    "data_period": row.get("Year") or dataset.get("title"),
                    "source_published_at": published,
                    "payload": row,
                }
            )
            if kind == "quarterly":
                clean_rows.append(_quarterly_row(row, api_url, published, retrieved_at, freshness))
            else:
                clean_rows.extend(_annual_rows(row, api_url, published, retrieved_at, freshness))

    clean_rows = [row for row in clean_rows if row is not None]
    clean_rows, duplicates = dedupe(clean_rows, ["dataset_kind", "generic_name", "manufacturer_name", "period_label"])
    if duplicates:
        warnings.append(f"Dropped {duplicates} duplicate CMS spending rows.")

    with ctx.engine.begin() as conn:
        raw_snapshots = insert_raw_changes(conn, "cms_spending", raw_rows, retrieved_at)
        inserted, updated = upsert_rows(
            conn,
            "clean.medicare_usage",
            clean_rows,
            ["dataset_kind", "generic_name", "manufacturer_name", "period_label"],
        )
    return SourceResult(
        source_name="cms_spending",
        status="success",
        records_extracted=extracted,
        records_inserted=inserted,
        records_updated=updated,
        records_rejected=duplicates,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
    )


def run_cms_geography(ctx: JobContext) -> SourceResult:
    if not ctx.cms_catalog:
        raise RuntimeError("CMS catalog was not loaded")
    retrieved_at = datetime.now(timezone.utc)
    datasets = select_datasets(ctx.cms_catalog, GEO_PREFIX, min_year=ctx.settings.approval_year)
    if not datasets:
        raise RuntimeError("CMS catalog has no Part D geography dataset for the approval year or later")

    clean_rows = []
    raw_rows = []
    warnings: list[str] = []
    for dataset in datasets:
        api_url = dataset_api_url(dataset)
        published = parse_date(dataset.get("modified"))
        data_year = _title_year(dataset.get("title") or "")
        rows = page_cms(ctx.client, api_url, {"filter[Gnrc_Name]": "Resmetirom"})
        require_columns(rows, ["Prscrbr_Geo_Lvl", "Gnrc_Name", "Brnd_Name"], "CMS Part D geography")
        matched = [row for row in rows if ctx.settings.matches_product(row.get("Brnd_Name"), row.get("Gnrc_Name"))]
        if not matched:
            warnings.append(f"No Rezdiffra rows in {dataset.get('title')}.")
        for row in matched:
            geo_code = row.get("Prscrbr_Geo_Cd") or ""
            geo_desc = row.get("Prscrbr_Geo_Desc") or ""
            beneficiaries = to_decimal(row.get("Tot_Benes"))
            ge65_beneficiaries = to_decimal(row.get("GE65_Tot_Benes"))
            clean_rows.append(
                {
                    "data_year": data_year,
                    "geo_level": row.get("Prscrbr_Geo_Lvl") or "",
                    "geo_code": geo_code,
                    "geo_desc": geo_desc,
                    "brand_name": row.get("Brnd_Name"),
                    "generic_name": row.get("Gnrc_Name"),
                    "prescribers": to_decimal(row.get("Tot_Prscrbrs")),
                    "claims": to_decimal(row.get("Tot_Clms")),
                    "fills_30day": to_decimal(row.get("Tot_30day_Fills")),
                    "spending": to_decimal(row.get("Tot_Drug_Cst")),
                    "beneficiaries": beneficiaries,
                    "beneficiaries_suppressed": beneficiaries is None,
                    "ge65_claims": to_decimal(row.get("GE65_Tot_Clms")),
                    "ge65_spending": to_decimal(row.get("GE65_Tot_Drug_Cst")),
                    "ge65_beneficiaries": ge65_beneficiaries,
                    "ge65_beneficiaries_suppressed": ge65_beneficiaries is None,
                    "lis_beneficiary_cost_share": to_decimal(row.get("LIS_Bene_Cst_Shr")),
                    "nonlis_beneficiary_cost_share": to_decimal(row.get("NonLIS_Bene_Cst_Shr")),
                    "data_period": str(data_year),
                    "source": "CMS Medicare Part D Prescribers by Geography and Drug",
                    "source_url": api_url,
                    "source_published_at": published,
                    "retrieved_at": retrieved_at,
                    "freshness_class": FRESHNESS_LAGGED,
                }
            )
            raw_rows.append(
                {
                    "record_key": f"{data_year}|{row.get('Prscrbr_Geo_Lvl')}|{geo_code}|{geo_desc}",
                    "source_url": api_url,
                    "data_period": str(data_year),
                    "source_published_at": published,
                    "payload": row,
                }
            )

    clean_rows, duplicates = dedupe(clean_rows, ["data_year", "geo_level", "geo_code", "geo_desc", "generic_name"])
    with ctx.engine.begin() as conn:
        raw_snapshots = insert_raw_changes(conn, "cms_geography", raw_rows, retrieved_at)
        inserted, updated = upsert_rows(
            conn,
            "clean.medicare_geography",
            clean_rows,
            ["data_year", "geo_level", "geo_code", "geo_desc", "generic_name"],
        )
    return SourceResult(
        source_name="cms_geography",
        status="success",
        records_extracted=len(raw_rows),
        records_inserted=inserted,
        records_updated=updated,
        records_rejected=duplicates,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
    )


def _quarterly_row(row, api_url, published, retrieved_at, freshness):
    period = parse_cms_period(str(row.get("Year") or ""))
    return {
        "dataset_kind": "quarterly",
        "brand_name": row.get("Brnd_Name"),
        "generic_name": row.get("Gnrc_Name"),
        "manufacturer_name": row.get("Mftr_Name") or "",
        "period_label": period.label,
        "period_start": period.start,
        "period_end": period.end,
        "period_grain": period.grain,
        "beneficiaries": to_decimal(row.get("Tot_Benes")),
        "claims": to_decimal(row.get("Tot_Clms")),
        "spending": to_decimal(row.get("Tot_Spndng")),
        "avg_spend_per_beneficiary": to_decimal(row.get("Avg_Spnd_Per_Bene")),
        "avg_spend_per_claim": to_decimal(row.get("Avg_Spnd_Per_Clm")),
        "dosage_units": None,
        "outlier_flag": None,
        "data_period": period.label,
        "source": "CMS Medicare Quarterly Part D Spending by Drug",
        "source_url": api_url,
        "source_published_at": published,
        "retrieved_at": retrieved_at,
        "freshness_class": freshness,
    }


def _annual_rows(row, api_url, published, retrieved_at, freshness) -> list[dict]:
    years = set()
    for key in row:
        match = re.fullmatch(r"Tot_Benes_(\d{4})", key)
        if match:
            years.add(int(match.group(1)))
    cleaned = []
    for year in sorted(years):
        beneficiaries = to_decimal(row.get(f"Tot_Benes_{year}"))
        claims = to_decimal(row.get(f"Tot_Clms_{year}"))
        spending = to_decimal(row.get(f"Tot_Spndng_{year}"))
        units = to_decimal(row.get(f"Tot_Dsg_Unts_{year}"))
        if all(value is None for value in (beneficiaries, claims, spending, units)):
            continue
        period = parse_cms_period(str(year))
        cleaned.append(
            {
                "dataset_kind": "annual",
                "brand_name": row.get("Brnd_Name"),
                "generic_name": row.get("Gnrc_Name"),
                "manufacturer_name": row.get("Mftr_Name") or "",
                "period_label": period.label,
                "period_start": period.start,
                "period_end": period.end,
                "period_grain": period.grain,
                "beneficiaries": beneficiaries,
                "claims": claims,
                "spending": spending,
                "avg_spend_per_beneficiary": to_decimal(row.get(f"Avg_Spnd_Per_Bene_{year}")),
                "avg_spend_per_claim": to_decimal(row.get(f"Avg_Spnd_Per_Clm_{year}")),
                "dosage_units": units,
                "outlier_flag": (row.get(f"Outlier_Flag_{year}") or None) or None,
                "data_period": period.label,
                "source": "CMS Medicare Part D Spending by Drug",
                "source_url": api_url,
                "source_published_at": published,
                "retrieved_at": retrieved_at,
                "freshness_class": freshness,
            }
        )
    return cleaned


def _title_year(title: str) -> int:
    match = re.search(r"(\d{4})-\d{2}-\d{2}\s*$", title.strip())
    if not match:
        raise RuntimeError(f"Geography dataset title has no year: {title}")
    return int(match.group(1))
