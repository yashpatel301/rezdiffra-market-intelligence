"""FDA label, Drugs@FDA history, DailyMed version history, and enforcement reports."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import text

from rezdiffra.constants import FRESHNESS_LIVE
from rezdiffra.models import JobContext, SourceResult
from rezdiffra.periods import parse_date
from rezdiffra.sources.common import dedupe, join_sections
from rezdiffra.store import fetch_all, insert_alerts, insert_raw_changes, upsert_rows

from rezdiffra.alerts import enforcement_alerts, label_alerts

OPENFDA_LABEL = "https://api.fda.gov/drug/label.json"
OPENFDA_DRUGSFDA = "https://api.fda.gov/drug/drugsfda.json"
OPENFDA_ENFORCEMENT = "https://api.fda.gov/drug/enforcement.json"
DAILYMED_HISTORY = "https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{set_id}/history.json"


def run_regulatory(ctx: JobContext) -> SourceResult:
    settings = ctx.settings
    retrieved_at = datetime.now(timezone.utc)
    warnings: list[str] = []
    failures: list[str] = []
    set_id = _known_set_id(ctx) or settings.bootstrap_set_id
    search = f'openfda.brand_name:"{settings.brand_name}"'

    labels = []
    label_rows = []
    try:
        payload = ctx.client.get_json(
            OPENFDA_LABEL,
            {"search": search, "limit": 5},
            openfda=True,
            allow_not_found=True,
        )
        results = (payload or {}).get("results") or []
        published = parse_date((payload or {}).get("meta", {}).get("last_updated")) if payload else None
        for item in results:
            openfda = item.get("openfda") or {}
            if not settings.matches_product(_first(openfda.get("brand_name")), _first(openfda.get("generic_name"))):
                continue
            set_id = item.get("set_id") or set_id
            effective = parse_date(item.get("effective_time"))
            label_rows.append(
                {
                    "set_id": set_id,
                    "version": str(item.get("version")) if item.get("version") is not None else None,
                    "effective_date": effective,
                    "brand_name": _first(openfda.get("brand_name")),
                    "generic_name": _first(openfda.get("generic_name")),
                    "application_number": _first(openfda.get("application_number")),
                    "indication": join_sections(item.get("indications_and_usage")),
                    "dosage": join_sections(item.get("dosage_and_administration")),
                    "warnings": join_sections(item.get("boxed_warning") or item.get("warnings_and_cautions")),
                    "contraindications": join_sections(item.get("contraindications")),
                    "adverse_reactions": join_sections(item.get("adverse_reactions")),
                    "drug_interactions": join_sections(item.get("drug_interactions")),
                    "data_period": effective.isoformat() if effective else None,
                    "source": "openFDA drug label",
                    "source_url": f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}",
                    "source_published_at": published,
                    "retrieved_at": retrieved_at,
                    "freshness_class": FRESHNESS_LIVE,
                }
            )
            labels.append(item)
    except Exception as exc:  # network and schema errors stay attached to this job
        failures.append(f"label: {exc}")

    events = []
    for row in label_rows:
        events.append(
            _event(
                "label",
                f"{row['set_id']}:{row['version']}",
                row["effective_date"],
                f"Prescribing information version {row['version']}",
                "Current openFDA label text is stored on clean.drug_labels.",
                row["source_published_at"],
                row["source_url"],
                retrieved_at,
            )
        )

    try:
        history_url = DAILYMED_HISTORY.format(set_id=set_id)
        history = ctx.client.get_json(history_url, allow_not_found=True)
        for item in ((history or {}).get("data") or {}).get("history") or []:
            published = parse_date(item.get("published_date"))
            version = item.get("spl_version")
            events.append(
                _event(
                    "label_history",
                    f"{set_id}:v{version}",
                    published,
                    f"DailyMed SPL version {version}",
                    f"DailyMed published version {version}.",
                    published,
                    history_url,
                    retrieved_at,
                )
            )
    except Exception as exc:
        failures.append(f"dailymed history: {exc}")

    drugsfda_raw = None
    try:
        drugsfda_raw = ctx.client.get_json(
            OPENFDA_DRUGSFDA,
            {"search": search, "limit": 5},
            openfda=True,
            allow_not_found=True,
        )
        published = parse_date(((drugsfda_raw or {}).get("meta") or {}).get("last_updated"))
        for application in (drugsfda_raw or {}).get("results") or []:
            app_no = application.get("application_number")
            for submission in application.get("submissions") or []:
                submitted = parse_date(submission.get("submission_status_date"))
                kind = submission.get("submission_type") or "submission"
                number = submission.get("submission_number") or ""
                description = submission.get("submission_class_code_description") or ""
                status = submission.get("submission_status") or ""
                events.append(
                    _event(
                        "drugsfda",
                        f"{app_no}:{kind}:{number}",
                        submitted,
                        f"{app_no} {kind} {number}".strip(),
                        f"Status {status}. {description}".strip(),
                        published,
                        "https://api.fda.gov/drug/drugsfda.json",
                        retrieved_at,
                    )
                )
    except Exception as exc:
        failures.append(f"drugsfda: {exc}")

    enforcement_raw = None
    try:
        enforcement_raw = ctx.client.get_json(
            OPENFDA_ENFORCEMENT,
            {"search": f'product_description:"{settings.brand_name}"', "limit": 100},
            openfda=True,
            allow_not_found=True,
        )
        published = parse_date(((enforcement_raw or {}).get("meta") or {}).get("last_updated"))
        for report in (enforcement_raw or {}).get("results") or []:
            recall_number = report.get("recall_number") or report.get("event_id")
            if not recall_number:
                continue
            report_date = parse_date(report.get("report_date"))
            events.append(
                _event(
                    "recall",
                    str(recall_number),
                    report_date,
                    (report.get("product_description") or "Enforcement report")[:240],
                    report.get("reason_for_recall"),
                    published,
                    "https://api.fda.gov/drug/enforcement.json",
                    retrieved_at,
                )
            )
    except Exception as exc:
        failures.append(f"enforcement: {exc}")

    if not label_rows and not events:
        raise RuntimeError("Regulatory sources failed. " + "; ".join(failures))
    warnings.extend(failures)

    events, duplicate_events = dedupe(events, ["event_type", "event_key"])
    label_rows, _ = dedupe(label_rows, ["set_id"])
    raw_rows = [
        {
            "record_key": f"{row['event_type']}:{row['event_key']}",
            "source_url": row["source_url"],
            "data_period": row["data_period"],
            "source_published_at": row["source_published_at"],
            "payload": {
                "event_type": row["event_type"],
                "event_key": row["event_key"],
                "event_date": _iso(row["event_date"]),
                "title": row["title"],
                "summary": row["summary"],
            },
        }
        for row in events
    ]

    with ctx.engine.begin() as conn:
        previous_labels = fetch_all(conn, "clean.drug_labels")
        previous_events = fetch_all(conn, "clean.regulatory_events")
        raw_snapshots = insert_raw_changes(conn, "regulatory", raw_rows, retrieved_at)
        label_inserted, label_updated = upsert_rows(conn, "clean.drug_labels", label_rows, ["set_id"])
        event_inserted, event_updated = upsert_rows(
            conn, "clean.regulatory_events", events, ["event_type", "event_key"]
        )
        alerts = label_alerts(previous_labels, label_rows, retrieved_at)
        alerts.extend(enforcement_alerts(previous_events, events, retrieved_at))
        insert_alerts(conn, alerts)

    return SourceResult(
        source_name="regulatory",
        status="success",
        records_extracted=len(label_rows) + len(events),
        records_inserted=label_inserted + event_inserted,
        records_updated=label_updated + event_updated,
        records_rejected=duplicate_events,
        raw_snapshots=raw_snapshots,
        warnings=warnings,
    )


def _known_set_id(ctx: JobContext) -> str | None:
    with ctx.engine.begin() as conn:
        row = conn.execute(text("SELECT set_id FROM clean.product WHERE set_id IS NOT NULL LIMIT 1")).first()
    return row.set_id if row else None


def _event(event_type, event_key, event_date, title, summary, published, source_url, retrieved_at) -> dict:
    return {
        "event_type": event_type,
        "event_key": event_key,
        "event_date": event_date,
        "title": title,
        "summary": summary,
        "data_period": event_date.isoformat() if event_date else None,
        "source": "FDA / DailyMed",
        "source_url": source_url,
        "source_published_at": published,
        "retrieved_at": retrieved_at,
        "freshness_class": FRESHNESS_LIVE,
    }


def _first(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _iso(value):
    if value is None:
        return None
    return value.isoformat()
