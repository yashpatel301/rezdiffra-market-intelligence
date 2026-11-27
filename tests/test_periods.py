from datetime import date

from rezdiffra.periods import parse_cms_period, parse_date, period_from_year_quarter, qoq_comparable, yoy_comparable


def test_full_calendar_span_is_a_year():
    period = parse_cms_period("2025 (Q1-Q4)")
    assert period.grain == "year"
    assert period.start == date(2025, 1, 1)
    assert period.end == date(2025, 12, 31)


def test_partial_year_to_date_is_not_a_full_year():
    period = parse_cms_period("2026 (Q1-Q2)")
    assert period.grain == "partial"
    assert period.start == date(2026, 1, 1)
    assert period.end == date(2026, 6, 30)


def test_partial_cms_period_is_not_compared_with_a_full_year():
    partial = parse_cms_period("2026 (Q1-Q2)")
    full = parse_cms_period("2025 (Q1-Q4)")
    assert yoy_comparable(partial, full) is False


def test_matching_partial_spans_one_year_apart_are_comparable():
    current = parse_cms_period("2026 (Q1-Q2)")
    previous = parse_cms_period("2025 (Q1-Q2)")
    assert yoy_comparable(current, previous) is True


def test_quarter_gap_is_not_quarter_over_quarter():
    first = period_from_year_quarter(2024, 1)
    third = period_from_year_quarter(2024, 3)
    assert qoq_comparable(third, first) is False
    assert qoq_comparable(period_from_year_quarter(2025, 1), period_from_year_quarter(2024, 4)) is True


def test_source_dates():
    assert parse_date("20240314") == date(2024, 3, 14)
    assert parse_date("2026-07-29") == date(2026, 7, 29)
    assert parse_date("Aug 05, 2026") == date(2026, 8, 5)
    assert parse_date("Nov 26, 2026 09:07:27PM EST") == date(2026, 11, 26)
    assert parse_date("") is None
    assert parse_date("*") is None
