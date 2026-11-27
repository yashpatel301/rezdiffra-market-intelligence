"""Dashboard metrics.

Growth rates stay empty when the two periods do not cover the same span.
Suppressed counts are never treated as zero. Medicare and Medicaid are not
added together into a patient total.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime

from rezdiffra.constants import (
    CLAIMS_NOTE,
    FAERS_DISCLAIMER,
    FRESHNESS_LABELS,
    FRESHNESS_LIVE,
    MEDICAID_NOTE,
    PATIENT_COUNT_NOTE,
    RETAIL_NOTE,
    TRIAL_NOTE,
    WAC_NOTE,
)
from rezdiffra.models import CleanData
from rezdiffra.numbers import to_decimal
from rezdiffra.periods import Period, period_from_year_quarter, qoq_comparable, yoy_comparable

GEO_NOTE = (
    "Medicare Part D prescriber geography file. Beneficiary cells left blank by CMS "
    "are suppressed and are not zero. This is not a count of all US patients."
)
MEDICARE_SERIES_NOTE = (
    "Reported beneficiaries and claims in Medicare Part D for this period. "
    "Not a current national patient count. " + CLAIMS_NOTE
)


def build_analytics(data: CleanData) -> dict[str, list[dict]]:
    usage = build_usage_trend(data)
    geography = build_geography(data)
    safety_trend, safety_terms = build_safety(data)
    prices = build_price_trend(data)
    trials = build_trials(data)
    regulatory = build_regulatory(data)
    snapshot = build_market_snapshot(data, usage, geography, safety_trend, prices, trials)
    freshness = build_freshness(data)
    return {
        "analytics.kpi_market_snapshot": snapshot,
        "analytics.kpi_usage_trend": usage,
        "analytics.kpi_geography": geography,
        "analytics.kpi_safety_trend": safety_trend,
        "analytics.kpi_safety_terms": safety_terms,
        "analytics.kpi_trials": trials,
        "analytics.kpi_price_trend": prices,
        "analytics.kpi_regulatory": regulatory,
        "analytics.kpi_freshness": freshness,
    }


def build_usage_trend(data: CleanData) -> list[dict]:
    rows = []
    for kind in ("quarterly", "annual"):
        series = _overall_medicare([row for row in data.medicare_usage if row.get("dataset_kind") == kind])
        rows.extend(_medicare_series(series))
    rows.extend(_medicaid_series(data.medicaid_usage))
    return rows


def build_geography(data: CleanData) -> list[dict]:
    indexed = {
        (row["data_year"], row["geo_level"], row.get("geo_code") or "", row.get("geo_desc") or ""): row
        for row in data.medicare_geography
    }
    output = []
    for row in data.medicare_geography:
        key = (row["data_year"] - 1, row["geo_level"], row.get("geo_code") or "", row.get("geo_desc") or "")
        previous = indexed.get(key)
        claims_change = _ratio(row.get("claims"), previous.get("claims") if previous else None)
        spending_change = _ratio(row.get("spending"), previous.get("spending") if previous else None)
        beneficiary_change = _ratio(row.get("beneficiaries"), previous.get("beneficiaries") if previous else None)
        note = None
        if previous is None:
            note = "YoY not calculated; no prior-year geography row."
        elif beneficiary_change is None and (row.get("beneficiaries") is None or previous.get("beneficiaries") is None):
            note = "YoY beneficiaries omitted because a beneficiary count is suppressed."
        output.append(
            {
                "data_year": row["data_year"],
                "geo_level": row["geo_level"],
                "geo_code": row.get("geo_code") or "",
                "geo_desc": row.get("geo_desc") or "",
                "prescribers": row.get("prescribers"),
                "claims": row.get("claims"),
                "spending": row.get("spending"),
                "beneficiaries": row.get("beneficiaries"),
                "beneficiaries_suppressed": bool(row.get("beneficiaries_suppressed")),
                "yoy_change_claims": claims_change,
                "yoy_change_spending": spending_change,
                "yoy_change_beneficiaries": beneficiary_change,
                "growth_note": note,
                "freshness_class": row.get("freshness_class"),
                "freshness_label": FRESHNESS_LABELS.get(row.get("freshness_class")),
                "source": row.get("source"),
                "source_url": row.get("source_url"),
                "data_period": row.get("data_period"),
                "reporting_note": GEO_NOTE,
                "retrieved_at": row.get("retrieved_at"),
            }
        )
    return output


def build_safety(data: CleanData) -> tuple[list[dict], list[dict]]:
    by_month: dict[str, dict] = {}
    suspect_terms: Counter = Counter()
    any_terms: Counter = Counter()
    published = None
    source_url = None
    retrieved = None
    for row in data.adverse_events:
        month = row.get("receive_month") or "unknown"
        bucket = by_month.setdefault(
            month,
            {
                "reports_mentioning_drug": 0,
                "suspect_reports": 0,
                "serious_suspect_reports": 0,
                "serious_mention_reports": 0,
            },
        )
        bucket["reports_mentioning_drug"] += 1
        if row.get("serious"):
            bucket["serious_mention_reports"] += 1
        if row.get("drug_role") == "suspect":
            bucket["suspect_reports"] += 1
            if row.get("serious"):
                bucket["serious_suspect_reports"] += 1
        terms = _as_list(row.get("reactions"))
        for term in terms:
            any_terms[term] += 1
            if row.get("drug_role") == "suspect":
                suspect_terms[term] += 1
        published = row.get("source_published_at") or published
        source_url = row.get("source_url") or source_url
        retrieved = row.get("retrieved_at") or retrieved

    trend = []
    for month in sorted(by_month):
        bucket = by_month[month]
        trend.append(
            {
                "receive_month": month,
                **bucket,
                "freshness_class": "recent_periodic",
                "freshness_label": FRESHNESS_LABELS["recent_periodic"],
                "source": "openFDA FAERS",
                "source_url": source_url,
                "data_period": month,
                "source_published_at": published,
                "disclaimer": FAERS_DISCLAIMER,
                "retrieved_at": retrieved,
            }
        )
    terms = _top_terms("suspect", suspect_terms) + _top_terms("any_mention", any_terms)
    return trend, terms


def build_price_trend(data: CleanData) -> list[dict]:
    grouped: dict[tuple, list] = {}
    for row in data.pricing:
        key = (
            row.get("price_type"),
            row.get("strength_mg"),
            row.get("package_description") or "",
            row.get("state") or "",
            row.get("source"),
        )
        grouped.setdefault(key, []).append(row)
    output = []
    for rows in grouped.values():
        rows.sort(key=lambda item: item.get("effective_date") or date.min)
        previous_amount = None
        for row in rows:
            amount = to_decimal(row.get("amount"))
            change = None if previous_amount is None or amount is None else amount - previous_amount
            ratio = _ratio(amount, previous_amount)
            note = WAC_NOTE if row.get("price_type") == "wac" else RETAIL_NOTE
            output.append(
                {
                    "price_type": row.get("price_type"),
                    "strength_mg": row.get("strength_mg"),
                    "package_description": row.get("package_description") or "",
                    "state": row.get("state") or "",
                    "effective_date": row.get("effective_date"),
                    "publication_date": row.get("publication_date"),
                    "amount": amount,
                    "previous_amount": previous_amount,
                    "amount_change": change,
                    "change_ratio": ratio,
                    "currency": row.get("currency") or "USD",
                    "freshness_class": row.get("freshness_class"),
                    "freshness_label": FRESHNESS_LABELS.get(row.get("freshness_class")),
                    "source": row.get("source"),
                    "source_url": row.get("source_url"),
                    "reporting_note": note,
                    "retrieved_at": row.get("retrieved_at"),
                }
            )
            previous_amount = amount
    return output


def build_trials(data: CleanData) -> list[dict]:
    rows = []
    for row in data.trials:
        rows.append(
            {
                "nct_id": row.get("nct_id"),
                "brief_title": row.get("brief_title"),
                "official_title": row.get("official_title"),
                "overall_status": row.get("overall_status"),
                "phase": row.get("phase"),
                "study_type": row.get("study_type"),
                "sponsor": row.get("sponsor"),
                "conditions": "; ".join(_as_list(row.get("conditions"))),
                "interventions": "; ".join(_as_list(row.get("interventions"))),
                "start_date": row.get("start_date"),
                "completion_date": row.get("completion_date"),
                "last_update_date": row.get("last_update_date"),
                "location_count": row.get("location_count"),
                "study_url": row.get("study_url"),
                "freshness_class": row.get("freshness_class"),
                "freshness_label": FRESHNESS_LABELS.get(row.get("freshness_class")),
                "source": row.get("source"),
                "source_url": row.get("source_url"),
                "reporting_note": TRIAL_NOTE,
                "retrieved_at": row.get("retrieved_at"),
            }
        )
    return rows


def build_regulatory(data: CleanData) -> list[dict]:
    rows = []
    for row in data.regulatory_events:
        rows.append(
            {
                "event_type": row.get("event_type"),
                "event_key": row.get("event_key"),
                "event_date": row.get("event_date"),
                "title": row.get("title"),
                "summary": row.get("summary"),
                "freshness_class": row.get("freshness_class"),
                "freshness_label": FRESHNESS_LABELS.get(row.get("freshness_class")),
                "source": row.get("source"),
                "source_url": row.get("source_url"),
                "data_period": row.get("data_period"),
                "retrieved_at": row.get("retrieved_at"),
            }
        )
    rows.sort(key=lambda item: item["event_date"] or date.min, reverse=True)
    return rows


def build_market_snapshot(data, usage, geography, safety_trend, prices, trials) -> list[dict]:
    metrics = []
    quarterly = [row for row in usage if row["program"] == "medicare_part_d" and row["dataset_kind"] == "quarterly"]
    latest_medicare = _latest_by_end(quarterly)
    if latest_medicare:
        period = latest_medicare["period_label"]
        source = latest_medicare["source"]
        metrics.append(
            _metric(
                "latest_reported_medicare_beneficiaries",
                "Latest reported Medicare beneficiaries",
                latest_medicare.get("beneficiaries"),
                "beneficiaries",
                period,
                latest_medicare,
                f"Reported beneficiaries in {source}, {period}. Not a current national patient count.",
            )
        )
        metrics.append(
            _metric(
                "latest_medicare_claims",
                "Latest Medicare Part D claims",
                latest_medicare.get("claims_or_prescriptions"),
                "claims",
                period,
                latest_medicare,
                f"Reported claims in {source}, {period}. {CLAIMS_NOTE}",
            )
        )
        metrics.append(
            _metric(
                "latest_medicare_spending",
                "Latest Medicare Part D spending",
                latest_medicare.get("amount"),
                "USD",
                period,
                latest_medicare,
                f"Reported Part D spending in {source}, {period}. Not a current-period sales figure.",
            )
        )
        metrics.append(
            _growth_metric("yoy_medicare_beneficiaries", "Medicare beneficiary YoY change", latest_medicare, "yoy_change_beneficiaries")
        )
        metrics.append(
            _growth_metric("qoq_medicare_beneficiaries", "Medicare beneficiary QoQ change", latest_medicare, "qoq_change_beneficiaries")
        )
    else:
        metrics.append(
            _metric(
                "latest_reported_medicare_beneficiaries",
                "Latest reported Medicare beneficiaries",
                None,
                "beneficiaries",
                None,
                None,
                "No Medicare Part D quarterly row is loaded. " + PATIENT_COUNT_NOTE,
            )
        )

    medicaid = [row for row in usage if row["program"] == "medicaid"]
    latest_medicaid = _latest_by_end(medicaid)
    if latest_medicaid:
        period = latest_medicaid["period_label"]
        metrics.append(
            _metric(
                "latest_medicaid_prescriptions",
                "Latest reported Medicaid prescriptions",
                latest_medicaid.get("claims_or_prescriptions"),
                "prescriptions",
                period,
                latest_medicaid,
                (
                    f"Reported prescriptions in Medicaid State Drug Utilization, {period}, "
                    "excluding suppressed cells. Not a current national patient count. "
                    + MEDICAID_NOTE
                ),
            )
        )
        metrics.append(
            _metric(
                "latest_medicaid_reimbursement",
                "Latest Medicaid reimbursement",
                latest_medicaid.get("amount"),
                "USD",
                period,
                latest_medicaid,
                f"Reported Medicaid reimbursement in {period}. {MEDICAID_NOTE}",
            )
        )
        metrics.append(
            _growth_metric(
                "yoy_medicaid_prescriptions",
                "Medicaid prescription YoY change",
                latest_medicaid,
                "yoy_change_utilization",
            )
        )
        metrics.append(
            _growth_metric(
                "qoq_medicaid_prescriptions",
                "Medicaid prescription QoQ change",
                latest_medicaid,
                "qoq_change_utilization",
            )
        )

    wac_rows = [row for row in prices if row["price_type"] == "wac"]
    if not wac_rows:
        metrics.append(
            _metric(
                "latest_wac",
                "Latest WAC",
                None,
                "USD",
                None,
                None,
                "No official manufacturer WAC observation is loaded. " + WAC_NOTE,
            )
        )
    else:
        for row in _latest_price_by_strength(wac_rows):
            metrics.append(
                _metric(
                    f"latest_wac_{row['strength_mg']}mg",
                    f"Latest WAC, {row['strength_mg']} mg",
                    row.get("amount"),
                    "USD",
                    _iso(row.get("effective_date")),
                    row,
                    WAC_NOTE,
                )
            )

    retail_rows = [row for row in prices if row["price_type"] == "observed_retail"]
    for row in _latest_price_by_strength(retail_rows):
        metrics.append(
            _metric(
                f"latest_observed_retail_{row['strength_mg']}mg",
                f"Latest observed retail price, {row['strength_mg']} mg",
                row.get("amount"),
                "USD",
                _iso(row.get("effective_date")),
                row,
                RETAIL_NOTE,
            )
        )

    national = [row for row in geography if (row.get("geo_level") or "").casefold() == "national"]
    if national:
        latest_national = max(national, key=lambda row: row["data_year"])
        metrics.append(
            _metric(
                "medicare_prescribers",
                "Reported Medicare Part D prescribers",
                latest_national.get("prescribers"),
                "prescribers",
                str(latest_national["data_year"]),
                latest_national,
                (
                    f"Reported Medicare Part D prescribers in the CMS geography file, {latest_national['data_year']}. "
                    "Not all US prescribers."
                ),
            )
        )
        state_rows = [
            row
            for row in geography
            if row["data_year"] == latest_national["data_year"]
            and (row.get("geo_level") or "").casefold() == "state"
            and row.get("claims") is not None
        ]
        metrics.append(
            _metric(
                "states_with_medicare_claims",
                "States with reported Medicare claims",
                len(state_rows),
                "states",
                str(latest_national["data_year"]),
                latest_national,
                "States with a reported Medicare Part D claim count in the geography file. Suppressed states may be absent.",
            )
        )

    suspect_months = [row for row in safety_trend if (row.get("suspect_reports") or 0) > 0]
    if safety_trend:
        latest_safety = safety_trend[-1]
        metrics.append(
            _metric(
                "latest_faers_suspect_reports",
                "FAERS suspect reports in latest receive month",
                latest_safety.get("suspect_reports"),
                "reports",
                latest_safety["receive_month"],
                latest_safety,
                "Suspect-drug FAERS reports in the latest receive month. " + FAERS_DISCLAIMER,
            )
        )
        metrics.append(
            _metric(
                "faers_suspect_reports_total",
                "FAERS suspect reports in the current extract",
                sum(row.get("suspect_reports") or 0 for row in safety_trend),
                "reports",
                latest_safety["receive_month"],
                latest_safety,
                "Suspect-drug reports across the loaded extract. Not a patient count. " + FAERS_DISCLAIMER,
            )
        )
    elif suspect_months:
        pass

    metrics.append(
        _metric(
            "clinical_trial_count",
            "Registered resmetirom studies",
            len(trials),
            "studies",
            None,
            trials[-1] if trials else None,
            TRIAL_NOTE,
        )
    )
    recruiting = [row for row in trials if (row.get("overall_status") or "") == "RECRUITING"]
    metrics.append(
        _metric(
            "recruiting_trial_count",
            "Recruiting resmetirom studies",
            len(recruiting),
            "studies",
            None,
            trials[-1] if trials else None,
            TRIAL_NOTE,
        )
    )

    refreshed = _max_retrieved(data)
    metrics.append(
        {
            "metric_key": "latest_data_refresh",
            "metric_label": "Latest data refresh",
            "value_numeric": None,
            "value_text": refreshed.isoformat() if refreshed else None,
            "unit": "timestamp",
            "data_period": None,
            "freshness_class": FRESHNESS_LIVE,
            "freshness_label": FRESHNESS_LABELS[FRESHNESS_LIVE],
            "source": "local pipeline",
            "source_url": None,
            "reporting_note": "Timestamp of the newest source row retained in the clean tables.",
            "retrieved_at": refreshed,
        }
    )
    return metrics


def build_freshness(data: CleanData) -> list[dict]:
    runs = {row["source"]: row for row in data.runs}
    periods = _source_periods(data)
    published = _source_published(data)
    rows = []
    for source in data.sources:
        run = runs.get(source.get("job_name"))
        name = source["source_name"]
        rows.append(
            {
                "source_name": name,
                "job_name": source.get("job_name"),
                "source_type": source.get("source_type"),
                "freshness_class": source.get("freshness_class"),
                "freshness_label": FRESHNESS_LABELS.get(source.get("freshness_class")),
                "refresh_frequency": source.get("refresh_frequency"),
                "official_url": source.get("official_url"),
                "data_period": periods.get(name),
                "source_published_at": published.get(name),
                "last_successful_run": source.get("last_successful_run"),
                "last_status": None if run is None else run.get("status"),
                "records_extracted": None if run is None else run.get("records_extracted"),
                "records_rejected": None if run is None else run.get("records_rejected"),
                "validation_notes": None if run is None else run.get("validation_notes"),
            }
        )
    return rows


def _medicare_series(rows: list[dict]) -> list[dict]:
    points = []
    for row in rows:
        period = Period(row["period_label"], row.get("period_start"), row.get("period_end"), row.get("period_grain") or "unknown")
        points.append((period, row))
    return [
        _usage_row(
            program="medicare_part_d",
            dataset_kind=row["dataset_kind"],
            period=period,
            beneficiaries=row.get("beneficiaries"),
            utilization=row.get("claims"),
            amount=row.get("spending"),
            amount_label="Medicare Part D spending",
            suppressed=0,
            reported=1,
            states=None,
            source_row=row,
            reporting_note=MEDICARE_SERIES_NOTE,
            yoy_beneficiaries=_lookup_ratio(points, period, "beneficiaries", yoy_comparable),
            yoy_utilization=_lookup_ratio(points, period, "claims", yoy_comparable),
            yoy_amount=_lookup_ratio(points, period, "spending", yoy_comparable),
            qoq_beneficiaries=_lookup_ratio(points, period, "beneficiaries", qoq_comparable),
            qoq_utilization=_lookup_ratio(points, period, "claims", qoq_comparable),
            qoq_amount=_lookup_ratio(points, period, "spending", qoq_comparable),
        )
        for period, row in points
    ]


NATIONAL_STATE_CODE = "XX"


def _medicaid_series(rows: list[dict]) -> list[dict]:
    """Quarterly Medicaid totals.

    The State Drug Utilization file carries one row per state plus a national-total row with
    state code "XX". The national row is the headline figure: it includes states whose own
    rows were suppressed. When a quarter has no complete national row, the total falls back to
    the sum of unsuppressed state rows. National and state rows are never added together.
    """
    grouped: dict[tuple[int, int], dict] = {}
    national: dict[tuple[int, int], dict] = {}
    for row in rows:
        key = (int(row["data_year"]), int(row["data_quarter"]))
        bucket = grouped.setdefault(
            key,
            {
                "prescriptions": 0,
                "reimbursement": 0,
                "suppressed": 0,
                "reported": 0,
                "states": set(),
                "source": row.get("source"),
                "source_url": row.get("source_url"),
                "retrieved_at": row.get("retrieved_at"),
                "freshness_class": row.get("freshness_class"),
                "has_reported_amount": False,
            },
        )
        bucket["retrieved_at"] = row.get("retrieved_at") or bucket["retrieved_at"]
        if str(row.get("state") or "").upper() == NATIONAL_STATE_CODE:
            total = national.setdefault(key, {"prescriptions": 0, "reimbursement": 0, "complete": True, "has_amount": False})
            if row.get("suppression_used") or row.get("prescriptions") is None:
                total["complete"] = False
                continue
            total["prescriptions"] += to_decimal(row.get("prescriptions")) or 0
            national_amount = to_decimal(row.get("medicaid_reimbursed"))
            if national_amount is None:
                national_amount = to_decimal(row.get("total_reimbursed"))
            if national_amount is not None:
                total["reimbursement"] += national_amount
                total["has_amount"] = True
            continue
        if row.get("suppression_used") or row.get("prescriptions") is None:
            bucket["suppressed"] += 1
            continue
        bucket["reported"] += 1
        bucket["prescriptions"] += to_decimal(row.get("prescriptions")) or 0
        amount = to_decimal(row.get("medicaid_reimbursed"))
        if amount is None:
            amount = to_decimal(row.get("total_reimbursed"))
        if amount is not None:
            bucket["reimbursement"] += amount
            bucket["has_reported_amount"] = True
        if row.get("state"):
            bucket["states"].add(row["state"])

    for key, total in national.items():
        if not total["complete"]:
            continue
        bucket = grouped[key]
        bucket["prescriptions"] = total["prescriptions"]
        bucket["reported"] = max(bucket["reported"], 1)
        if total["has_amount"]:
            bucket["reimbursement"] = total["reimbursement"]
            bucket["has_reported_amount"] = True

    points = []
    for bucket in grouped.values():
        if bucket["reported"] == 0:
            bucket["prescriptions"] = None
            bucket["reimbursement"] = None
        elif not bucket["has_reported_amount"]:
            bucket["reimbursement"] = None
    for (year, quarter), bucket in grouped.items():
        period = period_from_year_quarter(year, quarter)
        points.append((period, bucket))
    output = []
    for period, bucket in points:
        amount = bucket["reimbursement"] if bucket["has_reported_amount"] else None
        output.append(
            _usage_row(
                program="medicaid",
                dataset_kind="quarterly",
                period=period,
                beneficiaries=None,
                utilization=bucket["prescriptions"] if bucket["reported"] else None,
                amount=amount,
                amount_label="Medicaid reimbursement",
                suppressed=bucket["suppressed"],
                reported=bucket["reported"],
                states=len(bucket["states"]),
                source_row=bucket,
                reporting_note=MEDICAID_NOTE,
                yoy_beneficiaries=None,
                yoy_utilization=_lookup_ratio(points, period, "prescriptions", yoy_comparable, bucket_key=True),
                yoy_amount=_lookup_ratio(points, period, "reimbursement", yoy_comparable, bucket_key=True),
                qoq_beneficiaries=None,
                qoq_utilization=_lookup_ratio(points, period, "prescriptions", qoq_comparable, bucket_key=True),
                qoq_amount=_lookup_ratio(points, period, "reimbursement", qoq_comparable, bucket_key=True),
            )
        )
    return output


def _usage_row(
    *,
    program,
    dataset_kind,
    period: Period,
    beneficiaries,
    utilization,
    amount,
    amount_label,
    suppressed,
    reported,
    states,
    source_row,
    reporting_note,
    yoy_beneficiaries,
    yoy_utilization,
    yoy_amount,
    qoq_beneficiaries,
    qoq_utilization,
    qoq_amount,
) -> dict:
    beneficiaries = to_decimal(beneficiaries)
    utilization = to_decimal(utilization)
    amount = to_decimal(amount)
    per_beneficiary = _divide(amount, beneficiaries)
    per_utilization = _divide(amount, utilization)
    notes = []
    if yoy_utilization is None and yoy_beneficiaries is None and yoy_amount is None:
        notes.append("YoY not calculated; no comparable prior period.")
    if period.grain == "quarter" and qoq_utilization is None and qoq_beneficiaries is None and qoq_amount is None:
        notes.append("QoQ not calculated; the prior quarter is not in the extract.")
    if period.grain != "quarter":
        notes.append("QoQ applies to quarterly periods only.")
    freshness = source_row.get("freshness_class")
    return {
        "program": program,
        "dataset_kind": dataset_kind,
        "period_label": period.label,
        "period_start": period.start,
        "period_end": period.end,
        "period_grain": period.grain,
        "beneficiaries": beneficiaries,
        "claims_or_prescriptions": utilization,
        "amount": amount,
        "amount_label": amount_label,
        "amount_per_beneficiary": per_beneficiary,
        "amount_per_utilization": per_utilization,
        "states_with_reported_utilization": states,
        "suppressed_row_count": suppressed,
        "reported_row_count": reported,
        "yoy_change_beneficiaries": yoy_beneficiaries,
        "yoy_change_utilization": yoy_utilization,
        "yoy_change_amount": yoy_amount,
        "qoq_change_beneficiaries": qoq_beneficiaries,
        "qoq_change_utilization": qoq_utilization,
        "qoq_change_amount": qoq_amount,
        "growth_note": " ".join(notes) or None,
        "freshness_class": freshness,
        "freshness_label": FRESHNESS_LABELS.get(freshness),
        "source": source_row.get("source"),
        "source_url": source_row.get("source_url"),
        "reporting_note": reporting_note,
        "retrieved_at": source_row.get("retrieved_at"),
    }


def _overall_medicare(rows: list[dict]) -> list[dict]:
    overall = [row for row in rows if str(row.get("manufacturer_name") or "").casefold() == "overall"]
    if overall:
        return overall
    names = {row.get("manufacturer_name") for row in rows}
    if len(names) == 1:
        return rows
    return []


def _lookup_ratio(points, period: Period, field: str, comparable, bucket_key: bool = False):
    current_bucket = None
    for candidate, bucket in points:
        if candidate == period:
            current_bucket = bucket
            break
    if current_bucket is None:
        return None
    current_value = current_bucket.get(field) if bucket_key else current_bucket.get(field)
    for candidate, bucket in points:
        if comparable(period, candidate):
            previous_value = bucket.get(field)
            return _ratio(current_value, previous_value)
    return None


def _ratio(current, previous):
    current_value = to_decimal(current)
    previous_value = to_decimal(previous)
    if current_value is None or previous_value is None or previous_value == 0:
        return None
    return ((current_value - previous_value) / previous_value).quantize(to_decimal("0.000001"))


def _divide(numerator, denominator):
    numerator_value = to_decimal(numerator)
    denominator_value = to_decimal(denominator)
    if numerator_value is None or denominator_value is None or denominator_value == 0:
        return None
    return (numerator_value / denominator_value).quantize(to_decimal("0.01"))


def _latest_by_end(rows: list[dict]):
    dated = [row for row in rows if row.get("period_end")]
    if not dated:
        return None
    return max(dated, key=lambda row: (row["period_end"], row.get("period_start") or date.min))


def _latest_price_by_strength(rows: list[dict]) -> list[dict]:
    latest = {}
    for row in rows:
        current = latest.get(row["strength_mg"])
        if current is None or (row.get("effective_date") or date.min) >= (current.get("effective_date") or date.min):
            latest[row["strength_mg"]] = row
    return [latest[key] for key in sorted(latest)]


def _metric(key, label, value, unit, period, source_row, note) -> dict:
    source_row = source_row or {}
    freshness = source_row.get("freshness_class")
    numeric = to_decimal(value) if not isinstance(value, int) else to_decimal(value)
    if isinstance(value, int):
        numeric = to_decimal(value)
    return {
        "metric_key": key,
        "metric_label": label,
        "value_numeric": numeric,
        "value_text": None,
        "unit": unit,
        "data_period": period,
        "freshness_class": freshness,
        "freshness_label": FRESHNESS_LABELS.get(freshness),
        "source": source_row.get("source"),
        "source_url": source_row.get("source_url"),
        "reporting_note": note,
        "retrieved_at": source_row.get("retrieved_at"),
    }


def _growth_metric(key, label, row, field) -> dict:
    value = row.get(field) if row else None
    note = row.get("growth_note") if row else "No comparable prior period."
    if value is None:
        text = "Not comparable"
    else:
        text = None
    metric = _metric(key, label, value, "ratio", row.get("period_label") if row else None, row, note or "")
    metric["value_text"] = text
    return metric


def _top_terms(scope: str, counts: Counter) -> list[dict]:
    rows = []
    for rank, (term, count) in enumerate(counts.most_common(25), start=1):
        rows.append(
            {
                "drug_role_scope": scope,
                "preferred_term": term,
                "report_count": count,
                "rank": rank,
                "disclaimer": FAERS_DISCLAIMER,
            }
        )
    return rows


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _source_periods(data: CleanData) -> dict[str, str | None]:
    quarterly = [row for row in data.medicare_usage if row.get("dataset_kind") == "quarterly"]
    annual = [row for row in data.medicare_usage if row.get("dataset_kind") == "annual"]
    return {
        "cms_part_d_quarterly": _label_of(_latest_period_row(quarterly)),
        "cms_part_d_annual": _label_of(_latest_period_row(annual)),
        "cms_part_d_geography": _max_text(row.get("data_period") for row in data.medicare_geography),
        "medicaid_state_drug_utilization": _label_of(_latest_by_end(_medicaid_period_rows(data.medicaid_usage))),
        "openfda_faers": _max_text(row.get("receive_month") for row in data.adverse_events),
        "openfda_label": _max_text(_iso(row.get("effective_date")) for row in data.drug_labels),
        "openfda_drugsfda": _max_text(_iso(row.get("event_date")) for row in data.regulatory_events if row.get("event_type") == "drugsfda"),
        "openfda_enforcement": _max_text(_iso(row.get("event_date")) for row in data.regulatory_events if row.get("event_type") == "recall")
        or "none",
        "product": _max_text(row.get("data_period") for row in data.products),
        "clinicaltrials": _max_text(_iso(row.get("last_update_date")) for row in data.trials),
        "pricing_file": _max_text(_iso(row.get("effective_date")) for row in data.pricing) or "none",
    }


def _source_published(data: CleanData) -> dict:
    def latest(rows, field="source_published_at"):
        values = [row.get(field) for row in rows if row.get(field)]
        return max(values) if values else None

    return {
        "cms_part_d_quarterly": latest([row for row in data.medicare_usage if row.get("dataset_kind") == "quarterly"]),
        "cms_part_d_annual": latest([row for row in data.medicare_usage if row.get("dataset_kind") == "annual"]),
        "cms_part_d_geography": latest(data.medicare_geography),
        "medicaid_state_drug_utilization": latest(data.medicaid_usage),
        "openfda_faers": latest(data.adverse_events),
        "openfda_label": latest(data.drug_labels),
        "openfda_drugsfda": latest([row for row in data.regulatory_events if row.get("event_type") == "drugsfda"]),
        "openfda_enforcement": latest([row for row in data.regulatory_events if row.get("event_type") == "recall"]),
        "product": latest(data.products),
        "clinicaltrials": latest(data.trials),
        "pricing_file": latest(data.pricing),
    }


def _medicaid_period_rows(rows):
    periods = {}
    for row in rows:
        period = period_from_year_quarter(int(row["data_year"]), int(row["data_quarter"]))
        periods[period.label] = {
            "period_label": period.label,
            "period_start": period.start,
            "period_end": period.end,
        }
    return list(periods.values())


def _latest_period_row(rows):
    return _latest_by_end(rows)


def _label_of(row):
    if not row:
        return None
    return row.get("period_label")


def _max_text(values) -> str | None:
    present = [value for value in values if value]
    if not present:
        return None
    return max(present)


def _max_retrieved(data: CleanData):
    values = []
    for collection in (
        data.products,
        data.medicare_usage,
        data.medicare_geography,
        data.medicaid_usage,
        data.adverse_events,
        data.drug_labels,
        data.regulatory_events,
        data.trials,
        data.pricing,
    ):
        for row in collection:
            if row.get("retrieved_at"):
                values.append(row["retrieved_at"])
    return max(values) if values else None


def _iso(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)
