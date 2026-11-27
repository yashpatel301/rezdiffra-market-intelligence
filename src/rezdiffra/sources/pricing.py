"""Manufacturer and observed prices loaded from a local CSV, never mixed together.

The pipeline does not scrape pharmacy-price websites. Add a row only when the
number comes from a publication whose terms allow that use.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pandas as pd

from rezdiffra.alerts import pricing_alerts
from rezdiffra.constants import FRESHNESS_RECENT
from rezdiffra.models import JobContext, SourceResult
from rezdiffra.periods import parse_date
from rezdiffra.sources.common import dedupe
from rezdiffra.store import fetch_all, insert_alerts, insert_raw_changes, upsert_rows

ALLOWED_TYPES = {"wac", "observed_retail"}
COLUMNS = [
    "price_type",
    "strength_mg",
    "package_description",
    "amount",
    "currency",
    "state",
    "effective_date",
    "publication_date",
    "source",
    "source_url",
    "notes",
]


def run_pricing(ctx: JobContext) -> SourceResult:
    retrieved_at = datetime.now(timezone.utc)
    path = ctx.settings.pricing_csv
    warnings: list[str] = []
    if not path.exists():
        warnings.append(f"Pricing file {path} does not exist. No prices were loaded.")
        return SourceResult(source_name="pricing", status="success", warnings=warnings)

    frame = pd.read_csv(path, dtype=str).fillna("")
    missing = [column for column in COLUMNS if column not in frame.columns]
    if missing:
        raise RuntimeError(f"Pricing file is missing columns: {', '.join(missing)}")
    if frame.empty:
        warnings.append(
            "Pricing file has no observations. Add official WAC rows before the dashboard can show a list price."
        )
        return SourceResult(source_name="pricing", status="success", warnings=warnings)

    accepted = []
    rejected = 0
    for record in frame.to_dict(orient="records"):
        price_type = str(record["price_type"]).strip().casefold()
        if price_type not in ALLOWED_TYPES:
            rejected += 1
            warnings.append(f"Rejected price_type {price_type!r}. Use wac or observed_retail.")
            continue
        try:
            strength = int(str(record["strength_mg"]).strip())
            amount = Decimal(str(record["amount"]).strip())
        except Exception:
            rejected += 1
            warnings.append("Rejected a price row with a non-numeric strength or amount.")
            continue
        if amount <= 0:
            rejected += 1
            warnings.append(f"Rejected non-positive price for {strength} mg.")
            continue
        effective = parse_date(record["effective_date"])
        if effective is None:
            rejected += 1
            warnings.append(f"Rejected {strength} mg row without an effective date.")
            continue
        source = str(record["source"]).strip()
        source_url = str(record["source_url"]).strip()
        if not source or not source_url:
            rejected += 1
            warnings.append(f"Rejected {strength} mg row without a source and source URL.")
            continue
        if strength not in ctx.settings.expected_strengths_mg:
            warnings.append(f"Price row uses unexpected strength {strength} mg. It was stored.")
        package = str(record["package_description"]).strip()
        state = str(record["state"]).strip()
        accepted.append(
            {
                "price_type": price_type,
                "strength_mg": strength,
                "package_description": package,
                "amount": amount,
                "currency": str(record["currency"]).strip() or "USD",
                "state": state,
                "effective_date": effective,
                "publication_date": parse_date(record["publication_date"]),
                "notes": str(record["notes"]).strip() or None,
                "data_period": effective.isoformat(),
                "source": source,
                "source_url": source_url,
                "source_published_at": parse_date(record["publication_date"]),
                "retrieved_at": retrieved_at,
                "freshness_class": FRESHNESS_RECENT,
            }
        )

    accepted, duplicates = dedupe(
        accepted,
        ["price_type", "strength_mg", "package_description", "state", "effective_date", "source"],
    )
    rejected += duplicates
    raw_rows = [
        {
            "record_key": "|".join(
                [
                    row["price_type"],
                    str(row["strength_mg"]),
                    row["package_description"],
                    row["state"],
                    row["effective_date"].isoformat(),
                    row["source"],
                ]
            ),
            "source_url": row["source_url"],
            "data_period": row["data_period"],
            "source_published_at": row["source_published_at"],
            "payload": {
                **{key: (value.isoformat() if hasattr(value, "isoformat") else str(value) if isinstance(value, Decimal) else value) for key, value in row.items()},
            },
        }
        for row in accepted
    ]

    with ctx.engine.begin() as conn:
        previous = fetch_all(conn, "clean.pricing")
        raw_snapshots = insert_raw_changes(conn, "pricing", raw_rows, retrieved_at)
        inserted, updated = upsert_rows(
            conn,
            "clean.pricing",
            accepted,
            ["price_type", "strength_mg", "package_description", "state", "effective_date", "source"],
        )
        insert_alerts(conn, pricing_alerts(previous, accepted, retrieved_at))

    return SourceResult(
        source_name="pricing",
        status="success",
        records_extracted=len(frame),
        records_inserted=inserted,
        records_updated=updated,
        records_rejected=rejected,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
    )
