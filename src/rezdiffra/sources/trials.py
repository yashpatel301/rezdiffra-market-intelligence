"""ClinicalTrials.gov studies for resmetirom and REZDIFFRA."""

from __future__ import annotations

from datetime import datetime, timezone

from rezdiffra.alerts import trial_alerts
from rezdiffra.constants import FRESHNESS_LIVE
from rezdiffra.models import JobContext, SourceResult
from rezdiffra.periods import parse_date
from rezdiffra.sources.common import dedupe
from rezdiffra.store import fetch_all, insert_alerts, insert_raw_changes, upsert_rows

STUDIES_URL = "https://clinicaltrials.gov/api/v2/studies"
FIELDS = ",".join(
    [
        "NCTId",
        "BriefTitle",
        "OfficialTitle",
        "OverallStatus",
        "Phase",
        "StudyType",
        "LeadSponsorName",
        "Condition",
        "InterventionName",
        "StartDate",
        "CompletionDate",
        "LastUpdatePostDate",
        "LocationFacility",
        "LocationCity",
        "LocationState",
        "LocationCountry",
    ]
)


def run_trials(ctx: JobContext) -> SourceResult:
    retrieved_at = datetime.now(timezone.utc)
    studies: dict[str, dict] = {}
    for term in (ctx.settings.generic_name, ctx.settings.brand_name):
        for study in _page_studies(ctx, term):
            parsed = _parse_study(study, retrieved_at)
            if parsed:
                studies[parsed["nct_id"]] = parsed
    rows = list(studies.values())
    rows, duplicates = dedupe(rows, ["nct_id"])
    raw_rows = [
        {
            "record_key": row["nct_id"],
            "source_url": row["study_url"],
            "data_period": row["data_period"],
            "source_published_at": row["source_published_at"],
            "payload": {
                "nct_id": row["nct_id"],
                "brief_title": row["brief_title"],
                "overall_status": row["overall_status"],
                "phase": row["phase"],
                "last_update_date": _iso(row["last_update_date"]),
                "location_count": row["location_count"],
            },
        }
        for row in rows
    ]
    warnings = []
    if not rows:
        warnings.append("ClinicalTrials.gov returned no resmetirom or REZDIFFRA studies.")

    with ctx.engine.begin() as conn:
        previous = fetch_all(conn, "clean.clinical_trials")
        raw_snapshots = insert_raw_changes(conn, "trials", raw_rows, retrieved_at)
        inserted, updated = upsert_rows(conn, "clean.clinical_trials", rows, ["nct_id"])
        insert_alerts(conn, trial_alerts(previous, rows, retrieved_at))
    return SourceResult(
        source_name="trials",
        status="success",
        records_extracted=len(rows) + duplicates,
        records_inserted=inserted,
        records_updated=updated,
        records_rejected=duplicates,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
    )


def _page_studies(ctx: JobContext, term: str) -> list[dict]:
    studies = []
    token = None
    while True:
        params = {
            "query.intr": term,
            "pageSize": 100,
            "countTotal": "true",
            "fields": FIELDS,
        }
        if token:
            params["pageToken"] = token
        payload = ctx.client.get_json(STUDIES_URL, params)
        studies.extend(payload.get("studies") or [])
        token = payload.get("nextPageToken")
        if not token:
            return studies


def _parse_study(study: dict, retrieved_at: datetime) -> dict | None:
    protocol = study.get("protocolSection") or {}
    identity = protocol.get("identificationModule") or {}
    nct_id = identity.get("nctId")
    if not nct_id:
        return None
    status = protocol.get("statusModule") or {}
    design = protocol.get("designModule") or {}
    sponsor = ((protocol.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}).get("name")
    conditions = (protocol.get("conditionsModule") or {}).get("conditions") or []
    interventions = [
        item.get("name")
        for item in ((protocol.get("armsInterventionsModule") or {}).get("interventions") or [])
        if item.get("name")
    ]
    locations = []
    for location in (protocol.get("contactsLocationsModule") or {}).get("locations") or []:
        locations.append(
            {
                "facility": location.get("facility"),
                "city": location.get("city"),
                "state": location.get("state"),
                "country": location.get("country"),
            }
        )
    last_update = parse_date(((status.get("lastUpdatePostDateStruct") or {}).get("date")))
    start = (status.get("startDateStruct") or {}).get("date")
    completion = (status.get("completionDateStruct") or {}).get("date")
    return {
        "nct_id": nct_id,
        "brief_title": identity.get("briefTitle"),
        "official_title": identity.get("officialTitle"),
        "overall_status": status.get("overallStatus"),
        "phase": "|".join(design.get("phases") or []) or None,
        "study_type": design.get("studyType"),
        "sponsor": sponsor,
        "conditions": conditions,
        "interventions": interventions,
        "start_date": start,
        "completion_date": completion,
        "last_update_date": last_update,
        "locations": locations[:200],
        "location_count": len(locations),
        "study_url": f"https://clinicaltrials.gov/study/{nct_id}",
        "data_period": last_update.isoformat() if last_update else None,
        "source": "ClinicalTrials.gov",
        "source_url": f"https://clinicaltrials.gov/study/{nct_id}",
        "source_published_at": last_update,
        "retrieved_at": retrieved_at,
        "freshness_class": FRESHNESS_LIVE,
    }


def _iso(value):
    return value.isoformat() if value is not None else None
