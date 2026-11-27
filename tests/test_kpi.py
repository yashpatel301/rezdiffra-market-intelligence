from datetime import date, datetime, timezone
from decimal import Decimal

from rezdiffra.alerts import label_alerts, pricing_alerts, price_changed
from rezdiffra.kpi import build_analytics, build_market_snapshot, build_safety, build_usage_trend
from rezdiffra.models import CleanData
from rezdiffra.numbers import apply_suppression
from rezdiffra.periods import parse_cms_period

WHEN = datetime(2026, 11, 27, tzinfo=timezone.utc)


def test_suppressed_measures_are_not_turned_into_zeros():
    assert apply_suppression(True, {"prescriptions": 12, "reimbursement": 30}) == {
        "prescriptions": None,
        "reimbursement": None,
    }


def test_partial_cms_period_does_not_get_a_year_over_year_rate():
    usage = build_usage_trend(
        CleanData(
            medicare_usage=[
                _medicare("2025 (Q1-Q4)", 100),
                _medicare("2026 (Q1-Q2)", 80),
                _medicare("2025 (Q1-Q4)", 100, manufacturer="Madrigal Pharma"),
            ]
        )
    )
    quarterly = [row for row in usage if row["dataset_kind"] == "quarterly"]
    assert len(quarterly) == 2
    latest = next(row for row in quarterly if row["period_label"] == "2026 (Q1-Q2)")
    assert latest["beneficiaries"] == Decimal("80")
    assert latest["yoy_change_beneficiaries"] is None
    assert "no comparable prior period" in latest["growth_note"]


def test_snapshot_names_the_source_period_instead_of_a_live_patient_count():
    data = CleanData(medicare_usage=[_medicare("2026 (Q1-Q2)", 80, claims=90, spending=1000)])
    usage = build_usage_trend(data)
    snapshot = build_market_snapshot(data, usage, [], [], [], [])
    beneficiaries = next(row for row in snapshot if row["metric_key"] == "latest_reported_medicare_beneficiaries")
    assert beneficiaries["value_numeric"] == Decimal("80")
    assert beneficiaries["reporting_note"].startswith("Reported beneficiaries in ")
    assert "2026 (Q1-Q2)" in beneficiaries["reporting_note"]
    assert "Not a current national patient count" in beneficiaries["reporting_note"]
    assert "Current Rezdiffra patients" not in beneficiaries["reporting_note"]


def test_medicaid_totals_skip_suppressed_cells_and_compute_real_quarter_growth():
    usage = build_usage_trend(
        CleanData(
            medicaid_usage=[
                _medicaid(2024, 4, "CA", 10),
                _medicaid(2024, 4, "NY", None, suppressed=True),
                _medicaid(2025, 1, "CA", 20),
                _medicaid(2024, 1, "CA", 10),
                _medicaid(2025, 1, "TX", 5),
            ]
        )
    )
    by_period = {row["period_label"]: row for row in usage}
    assert by_period["2024 Q4"]["claims_or_prescriptions"] == Decimal("10")
    assert by_period["2024 Q4"]["suppressed_row_count"] == 1
    assert by_period["2024 Q4"]["states_with_reported_utilization"] == 1
    assert by_period["2025 Q1"]["claims_or_prescriptions"] == Decimal("25")
    assert by_period["2025 Q1"]["qoq_change_utilization"] == Decimal("1.500000")
    assert by_period["2025 Q1"]["yoy_change_utilization"] == Decimal("1.500000")


def test_medicaid_national_row_is_the_total_and_is_not_added_to_states():
    usage = build_usage_trend(
        CleanData(
            medicaid_usage=[
                _medicaid(2026, 2, "CA", 40),
                _medicaid(2026, 2, "NY", None, suppressed=True),
                _medicaid(2026, 2, "XX", 55),
                _medicaid(2026, 1, "CA", 30),
            ]
        )
    )
    by_period = {row["period_label"]: row for row in usage}
    # National row includes NY's suppressed count; it replaces, not adds to, the state sum.
    assert by_period["2026 Q2"]["claims_or_prescriptions"] == 55
    assert by_period["2026 Q2"]["states_with_reported_utilization"] == 1
    # No national row: fall back to reported states.
    assert by_period["2026 Q1"]["claims_or_prescriptions"] == 30


def test_quarter_gap_does_not_invent_a_quarter_over_quarter_rate():
    usage = build_usage_trend(
        CleanData(medicaid_usage=[_medicaid(2024, 1, "CA", 10), _medicaid(2024, 3, "CA", 30)])
    )
    third = next(row for row in usage if row["period_label"] == "2024 Q3")
    assert third["qoq_change_utilization"] is None


def test_wac_and_observed_retail_stay_on_separate_rows():
    tables = build_analytics(
        CleanData(
            pricing=[
                _price("wac", 60, "30 tablets", "100.00", date(2024, 4, 1)),
                _price("wac", 60, "30 tablets", "110.00", date(2025, 1, 1)),
                _price("observed_retail", 60, "30 tablets", "90.00", date(2025, 1, 1)),
            ]
        )
    )
    prices = tables["analytics.kpi_price_trend"]
    assert {row["price_type"] for row in prices} == {"wac", "observed_retail"}
    changed = next(row for row in prices if row["price_type"] == "wac" and row["effective_date"] == date(2025, 1, 1))
    assert changed["previous_amount"] == Decimal("100.00")
    assert changed["amount_change"] == Decimal("10.00")
    retail = next(row for row in prices if row["price_type"] == "observed_retail")
    assert retail["previous_amount"] is None
    assert "list-price" in changed["reporting_note"]
    assert "separately from WAC" in retail["reporting_note"]


def test_faers_headline_counts_suspect_reports_only():
    trend, terms = build_safety(
        CleanData(
            adverse_events=[
                _report("1", "suspect", True, ["Fatigue", "Nausea"], "2026-03"),
                _report("2", "concomitant", False, ["Fatigue"], "2026-03"),
            ]
        )
    )
    assert trend[0]["suspect_reports"] == 1
    assert trend[0]["reports_mentioning_drug"] == 2
    assert trend[0]["serious_suspect_reports"] == 1
    assert "do not establish" in trend[0]["disclaimer"]
    suspect = next(row for row in terms if row["drug_role_scope"] == "suspect" and row["preferred_term"] == "Fatigue")
    mention = next(row for row in terms if row["drug_role_scope"] == "any_mention" and row["preferred_term"] == "Fatigue")
    assert suspect["report_count"] == 1
    assert mention["report_count"] == 2


def test_first_price_load_is_a_baseline_and_a_later_change_alerts():
    current = [_price("wac", 80, "30 tablets", "200", date(2025, 1, 1))]
    assert pricing_alerts([], current, WHEN) == []
    updated = [_price("wac", 80, "30 tablets", "220", date(2025, 6, 1))]
    alerts = pricing_alerts(current, updated, WHEN)
    assert alerts[0]["alert_type"] == "wac_price_change"
    assert price_changed(alerts[0]["previous_value"] and __import__("decimal").Decimal("200"), __import__("decimal").Decimal("220"))


def test_label_version_change_alerts_after_the_baseline():
    old = [{"set_id": "abc", "version": "3"}]
    new = [{"set_id": "abc", "version": "4"}]
    assert label_alerts([], new, WHEN) == []
    alerts = label_alerts(old, new, WHEN)
    assert alerts[0]["alert_type"] == "fda_label_change"
    assert alerts[0]["current_value"] == "4"


def _medicare(label, beneficiaries, claims=None, spending=None, manufacturer="Overall"):
    period = parse_cms_period(label)
    return {
        "dataset_kind": "quarterly",
        "manufacturer_name": manufacturer,
        "generic_name": "Resmetirom",
        "period_label": period.label,
        "period_start": period.start,
        "period_end": period.end,
        "period_grain": period.grain,
        "beneficiaries": beneficiaries,
        "claims": beneficiaries if claims is None else claims,
        "spending": beneficiaries if spending is None else spending,
        "source": "CMS Medicare Quarterly Part D Spending by Drug",
        "source_url": "https://example.test/cms",
        "freshness_class": "recent_periodic",
        "retrieved_at": WHEN,
    }


def _medicaid(year, quarter, state, prescriptions, suppressed=False):
    return {
        "data_year": year,
        "data_quarter": quarter,
        "state": state,
        "suppression_used": suppressed,
        "prescriptions": None if suppressed else prescriptions,
        "medicaid_reimbursed": None if suppressed else (prescriptions or 0) * 10,
        "total_reimbursed": None if suppressed else (prescriptions or 0) * 10,
        "source": "CMS Medicaid State Drug Utilization",
        "source_url": "https://example.test/medicaid",
        "freshness_class": "recent_periodic",
        "retrieved_at": WHEN,
    }


def _price(price_type, strength, package, amount, effective):
    return {
        "price_type": price_type,
        "strength_mg": strength,
        "package_description": package,
        "state": "",
        "amount": amount,
        "currency": "USD",
        "effective_date": effective,
        "publication_date": effective,
        "source": "Example price file",
        "source_url": "https://example.test/price",
        "freshness_class": "recent_periodic",
        "retrieved_at": WHEN,
    }


def _report(report_id, role, serious, reactions, month):
    return {
        "safetyreportid": report_id,
        "drug_role": role,
        "serious": serious,
        "reactions": reactions,
        "receive_month": month,
        "source_url": "https://api.fda.gov/drug/event.json",
        "source_published_at": date_published(),
        "retrieved_at": WHEN,
    }


def date_published():
    return date(2026, 10, 28)
