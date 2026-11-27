"""Reporting-period parsing and growth comparability.

CMS quarterly extracts currently label a row with a span such as
"2026 (Q1-Q2)". That span is not a full year and is not compared with
"2025 (Q1-Q4)".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class Period:
    label: str
    start: date | None
    end: date | None
    grain: str  # year, quarter, partial, unknown

    @property
    def months(self) -> int | None:
        if self.start is None or self.end is None:
            return None
        return (self.end.year - self.start.year) * 12 + (self.end.month - self.start.month) + 1


_QUARTER_START = {1: (1, 1), 2: (4, 1), 3: (7, 1), 4: (10, 1)}
_QUARTER_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
_SPAN = re.compile(r"^\s*(\d{4})\s*\(Q([1-4])\s*-\s*Q([1-4])\)\s*$", re.IGNORECASE)
_SINGLE = re.compile(r"^\s*(\d{4})\s*\(Q([1-4])\)\s*$", re.IGNORECASE)
_YEAR = re.compile(r"^\s*(\d{4})\s*$")


def parse_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt, width in (("%Y-%m-%d", 10), ("%Y%m%d", 8), ("%b %d, %Y", None), ("%B %d, %Y", None)):
        sample = text if width is None else text[:width]
        try:
            return datetime.strptime(sample, fmt).date()
        except ValueError:
            continue
    match = re.match(r"([A-Za-z]+ \d{1,2}, \d{4})", text)
    if match:
        for fmt in ("%b %d, %Y", "%B %d, %Y"):
            try:
                return datetime.strptime(match.group(1), fmt).date()
            except ValueError:
                continue
    match = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if match:
        return date.fromisoformat(match.group(1))
    return None


def parse_cms_period(label: str) -> Period:
    text = (label or "").strip()
    span = _SPAN.match(text)
    if span:
        year = int(span.group(1))
        first = int(span.group(2))
        last = int(span.group(3))
        if last < first:
            return Period(text, None, None, "unknown")
        start = date(year, *_QUARTER_START[first])
        end = date(year, *_QUARTER_END[last])
        grain = "year" if first == 1 and last == 4 else "partial"
        return Period(text, start, end, grain)
    single = _SINGLE.match(text)
    if single:
        year = int(single.group(1))
        quarter = int(single.group(2))
        return Period(
            text,
            date(year, *_QUARTER_START[quarter]),
            date(year, *_QUARTER_END[quarter]),
            "quarter",
        )
    year_only = _YEAR.match(text)
    if year_only:
        year = int(year_only.group(1))
        return Period(text, date(year, 1, 1), date(year, 12, 31), "year")
    return Period(text, None, None, "unknown")


def period_from_year_quarter(year: int, quarter: int) -> Period:
    if quarter not in _QUARTER_START:
        raise ValueError(f"Quarter must be 1-4, got {quarter}")
    label = f"{year} Q{quarter}"
    return Period(
        label,
        date(year, *_QUARTER_START[quarter]),
        date(year, *_QUARTER_END[quarter]),
        "quarter",
    )


def add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, 1)


def yoy_comparable(current: Period, previous: Period) -> bool:
    if None in (current.start, current.end, previous.start, previous.end):
        return False
    if current.grain != previous.grain or current.grain == "unknown":
        return False
    return current.start == add_years(previous.start, 1) and current.end == add_years(previous.end, 1)


def qoq_comparable(current: Period, previous: Period) -> bool:
    if current.grain != "quarter" or previous.grain != "quarter":
        return False
    if current.start is None or previous.start is None:
        return False
    return add_months(previous.start, 3) == current.start
