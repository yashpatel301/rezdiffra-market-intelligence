"""openFDA FAERS adverse-event reports that name Rezdiffra or resmetirom."""

from __future__ import annotations

from datetime import datetime, timezone

from rezdiffra.constants import FRESHNESS_RECENT
from rezdiffra.models import JobContext, SourceResult
from rezdiffra.periods import parse_date
from rezdiffra.store import insert_raw_changes, upsert_rows

ENDPOINT = "https://api.fda.gov/drug/event.json"
ROLES = {"1": "suspect", "2": "concomitant", "3": "interacting"}
ROLE_RANK = {"suspect": 3, "interacting": 2, "concomitant": 1, "unknown": 0}


def run_faers(ctx: JobContext) -> SourceResult:
    settings = ctx.settings
    retrieved_at = datetime.now(timezone.utc)
    # Spaces are OR in openFDA. requests encodes them as '+', which is what the API expects.
    search = (
        f'patient.drug.openfda.brand_name.exact:"{settings.brand_name}" '
        f'patient.drug.medicinalproduct.exact:"{settings.brand_name}" '
        f'patient.drug.openfda.generic_name.exact:"{settings.generic_name.upper()}"'
    )
    # Page size stays at 100. A 1,000-row page is rejected by openFDA unless an API key is set.
    trimmed_reports, published = _page_events(ctx, search, settings)
    clean_rows = []
    raw_rows = []
    rejected = 0
    for trimmed in trimmed_reports:
        if not trimmed["matching_drugs"]:
            rejected += 1
            continue
        receive_date = parse_date(trimmed["receivedate"])
        receive_month = receive_date.strftime("%Y-%m") if receive_date else "unknown"
        role = _best_role(trimmed["matching_drugs"])
        reactions = _unique(trimmed["reactions"])
        clean_rows.append(
            {
                "safetyreportid": trimmed["safetyreportid"],
                "receive_date": receive_date,
                "receive_month": receive_month,
                "serious": trimmed["serious"] == "1",
                "seriousness_death": trimmed["seriousnessdeath"],
                "seriousness_hospitalization": trimmed["seriousnesshospitalization"],
                "seriousness_life_threatening": trimmed["seriousnesslifethreatening"],
                "seriousness_disabling": trimmed["seriousnessdisabling"],
                "seriousness_congenital": trimmed["seriousnesscongenitalanomali"],
                "seriousness_other": trimmed["seriousnessother"],
                "reporter_country": trimmed.get("primarysourcecountry"),
                "occur_country": trimmed.get("occurcountry"),
                "drug_role": role,
                "reactions": reactions,
                "data_period": receive_month,
                "source": "openFDA FAERS",
                "source_url": ENDPOINT,
                "source_published_at": published,
                "retrieved_at": retrieved_at,
                "freshness_class": FRESHNESS_RECENT,
            }
        )
        raw_rows.append(
            {
                "record_key": trimmed["safetyreportid"],
                "source_url": ENDPOINT,
                "data_period": receive_month,
                "source_published_at": published,
                "payload": trimmed,
            }
        )

    warnings = []
    if rejected:
        warnings.append(f"{rejected} API hits had no exact Rezdiffra or resmetirom drug name and were not loaded.")
    if not clean_rows:
        warnings.append("openFDA returned no FAERS reports with an exact Rezdiffra or resmetirom name.")

    with ctx.engine.begin() as conn:
        raw_snapshots = insert_raw_changes(conn, "faers", raw_rows, retrieved_at)
        inserted, updated = upsert_rows(conn, "clean.adverse_events", clean_rows, ["safetyreportid"])
    return SourceResult(
        source_name="faers",
        status="success",
        records_extracted=len(trimmed_reports),
        records_inserted=inserted,
        records_updated=updated,
        records_rejected=rejected,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
    )


def _page_events(ctx: JobContext, search: str, settings) -> tuple[list[dict], object]:
    rows: list[dict] = []
    skip = 0
    published = None
    total = None
    while True:
        payload = ctx.client.get_json(
            ENDPOINT,
            {"search": search, "limit": 100, "skip": skip},
            openfda=True,
            allow_not_found=True,
        )
        if not payload:
            return rows, published
        meta = payload.get("meta") or {}
        published = parse_date(meta.get("last_updated")) or published
        if total is None:
            total = ((meta.get("results") or {}).get("total")) or 0
        batch = payload.get("results") or []
        rows.extend(_trim(report, settings) for report in batch)
        skip += len(batch)
        if not batch or skip >= total or skip >= 25000:
            return rows, published


def _trim(report: dict, settings) -> dict:
    matches = []
    patient = report.get("patient") or {}
    for drug in patient.get("drug") or []:
        if _drug_matches(drug, settings):
            openfda = drug.get("openfda") or {}
            matches.append(
                {
                    "medicinalproduct": drug.get("medicinalproduct"),
                    "drugcharacterization": str(drug.get("drugcharacterization") or ""),
                    "brand_name": openfda.get("brand_name"),
                    "generic_name": openfda.get("generic_name"),
                }
            )
    reactions = []
    for reaction in patient.get("reaction") or []:
        term = reaction.get("reactionmeddrapt")
        if term:
            reactions.append(term)
    return {
        "safetyreportid": str(report.get("safetyreportid")),
        "receivedate": report.get("receivedate"),
        "serious": str(report.get("serious") or ""),
        "seriousnessdeath": _flag(report, "seriousnessdeath"),
        "seriousnesshospitalization": _flag(report, "seriousnesshospitalization"),
        "seriousnesslifethreatening": _flag(report, "seriousnesslifethreatening"),
        "seriousnessdisabling": _flag(report, "seriousnessdisabling"),
        "seriousnesscongenitalanomali": _flag(report, "seriousnesscongenitalanomali"),
        "seriousnessother": _flag(report, "seriousnessother"),
        "primarysourcecountry": report.get("primarysourcecountry"),
        "occurcountry": report.get("occurcountry"),
        "matching_drugs": matches,
        "reactions": reactions,
        "raw_scope": "matching_drugs_and_reactions_only",
    }


def _drug_matches(drug: dict, settings) -> bool:
    brand = settings.brand_name.casefold()
    generic = settings.generic_name.casefold()
    names = []
    if drug.get("medicinalproduct"):
        names.append(drug["medicinalproduct"])
    openfda = drug.get("openfda") or {}
    for key in ("brand_name", "generic_name", "substance_name"):
        value = openfda.get(key)
        if isinstance(value, list):
            names.extend(value)
        elif value:
            names.append(value)
    return any(str(name).casefold() in {brand, generic} for name in names)


def _best_role(drugs: list[dict]) -> str:
    best = "unknown"
    for drug in drugs:
        role = ROLES.get(str(drug.get("drugcharacterization")).strip(), "unknown")
        if ROLE_RANK[role] > ROLE_RANK[best]:
            best = role
    return best


def _flag(report: dict, name: str) -> bool:
    return str(report.get(name) or "").strip() == "1"


def _unique(values: list[str]) -> list[str]:
    seen = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen
