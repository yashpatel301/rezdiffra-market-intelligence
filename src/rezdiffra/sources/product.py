"""Rezdiffra product and NDC master from openFDA and DailyMed."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from rezdiffra.models import JobContext, SourceResult
from rezdiffra.ndc import NdcError, labeler_code, to_ndc11
from rezdiffra.numbers import parse_strength_mg
from rezdiffra.periods import parse_date
from rezdiffra.sources.common import dedupe
from rezdiffra.store import insert_raw_changes, upsert_rows

logger = logging.getLogger(__name__)

OPENFDA_NDC = "https://api.fda.gov/drug/ndc.json"
DAILYMED_PACKAGING = "https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{set_id}/packaging.json"


def run_product(ctx: JobContext) -> SourceResult:
    settings = ctx.settings
    retrieved_at = datetime.now(timezone.utc)
    warnings: list[str] = []
    packages: dict[str, dict] = {}
    published = None
    set_id = settings.bootstrap_set_id

    search = f'brand_name:"{settings.brand_name}"'
    ndc_payload = ctx.client.get_json(
        OPENFDA_NDC,
        {"search": search, "limit": 100},
        openfda=True,
        allow_not_found=True,
    )
    if ndc_payload and ndc_payload.get("results"):
        openfda_meta = (ndc_payload.get("meta") or {}).get("last_updated")
        published = parse_date(openfda_meta) or published
        for product in ndc_payload["results"]:
            if not settings.matches_product(product.get("brand_name"), product.get("generic_name")):
                continue
            strength = _strength_from_ingredients(product.get("active_ingredients"))
            for package in product.get("packaging") or []:
                package_ndc = package.get("package_ndc")
                if not package_ndc:
                    continue
                try:
                    ndc11 = to_ndc11(package_ndc)
                except NdcError as exc:
                    warnings.append(str(exc))
                    continue
                packages[ndc11] = {
                    "ndc11": ndc11,
                    "package_ndc": package_ndc,
                    "product_ndc": product.get("product_ndc"),
                    "brand_name": product.get("brand_name") or settings.brand_name,
                    "generic_name": product.get("generic_name") or settings.generic_name,
                    "manufacturer": product.get("labeler_name"),
                    "nda_number": product.get("application_number"),
                    "strength_mg": strength,
                    "dosage_form": product.get("dosage_form"),
                    "route": ", ".join(product.get("route") or []),
                    "package_description": package.get("description"),
                    "marketing_start_date": parse_date(product.get("marketing_start_date")),
                    "set_id": set_id,
                }
    else:
        warnings.append("openFDA NDC search returned no Rezdiffra products. DailyMed is the fallback.")

    packaging_url = DAILYMED_PACKAGING.format(set_id=set_id)
    dailymed = ctx.client.get_json(packaging_url, allow_not_found=True)
    dailymed_published = None
    if dailymed and dailymed.get("data"):
        data = dailymed["data"]
        set_id = data.get("setid") or set_id
        dailymed_published = parse_date(data.get("published_date")) or parse_date(
            (dailymed.get("metadata") or {}).get("db_published_date")
        )
        for product in data.get("products") or []:
            strength = _strength_from_ingredients(product.get("active_ingredients"))
            for package in product.get("packaging") or []:
                package_ndc = package.get("ndc")
                if not package_ndc:
                    continue
                try:
                    ndc11 = to_ndc11(package_ndc)
                except NdcError as exc:
                    warnings.append(str(exc))
                    continue
                current = packages.get(ndc11, {})
                description = "; ".join(package.get("package_descriptions") or [])
                packages[ndc11] = {
                    "ndc11": ndc11,
                    "package_ndc": package_ndc,
                    "product_ndc": current.get("product_ndc") or product.get("product_code"),
                    "brand_name": current.get("brand_name") or product.get("product_name") or settings.brand_name,
                    "generic_name": current.get("generic_name") or product.get("product_name_generic") or settings.generic_name,
                    "manufacturer": current.get("manufacturer") or "Madrigal Pharmaceuticals, Inc.",
                    "nda_number": current.get("nda_number") or settings.application_number,
                    "strength_mg": current.get("strength_mg") or strength,
                    "dosage_form": current.get("dosage_form"),
                    "route": current.get("route") or "ORAL",
                    "package_description": current.get("package_description") or description,
                    "marketing_start_date": current.get("marketing_start_date"),
                    "set_id": set_id,
                }
    elif not packages:
        raise RuntimeError("Neither openFDA nor DailyMed returned Rezdiffra package NDCs.")

    source_url = f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}"
    clean_rows = []
    raw_rows = []
    for row in packages.values():
        strength = row.get("strength_mg")
        if strength is not None and strength not in settings.expected_strengths_mg:
            warnings.append(f"Unexpected strength {strength} mg for NDC {row['ndc11']}. Stored and flagged.")
        clean_rows.append(
            {
                **row,
                "data_period": f"setid {set_id}",
                "source": "openFDA NDC Directory + DailyMed",
                "source_url": source_url,
                "source_published_at": dailymed_published or published,
                "retrieved_at": retrieved_at,
            }
        )
        raw_rows.append(
            {
                "record_key": row["ndc11"],
                "source_url": source_url,
                "data_period": f"setid {set_id}",
                "source_published_at": dailymed_published or published,
                "payload": {key: _jsonable(value) for key, value in row.items()},
            }
        )

    clean_rows, duplicate_count = dedupe(clean_rows, ["ndc11"])
    if duplicate_count:
        warnings.append(f"Dropped {duplicate_count} duplicate package rows.")

    with ctx.engine.begin() as conn:
        raw_snapshots = insert_raw_changes(conn, "product", raw_rows, retrieved_at)
        inserted, updated = upsert_rows(conn, "clean.product", clean_rows, ["ndc11"])

    codes = sorted({labeler_code(row["ndc11"]) for row in clean_rows})
    logger.info("Product master has %s package NDCs and labelers %s", len(clean_rows), ", ".join(codes))
    return SourceResult(
        source_name="product",
        status="success",
        records_extracted=len(packages),
        records_inserted=inserted,
        records_updated=updated,
        records_rejected=0,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
        labeler_codes=codes,
    )


def _strength_from_ingredients(ingredients) -> int | None:
    if not ingredients:
        return None
    return parse_strength_mg(ingredients[0].get("strength"))


def _jsonable(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
