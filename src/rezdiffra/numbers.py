"""Numeric parsing that keeps suppressed CMS and Medicaid cells empty."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

SUPPRESSED_TOKENS = {"", "*", "#", "na", "n/a", "null", "none", "suppressed"}


def to_decimal(value) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    text = str(value).strip().replace(",", "")
    if text.casefold() in SUPPRESSED_TOKENS:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() in {"true", "t", "1", "yes", "y"}


def apply_suppression(suppressed: bool, measures: dict) -> dict:
    """Return a copy with measure values cleared when the source suppressed the row."""
    if not suppressed:
        return dict(measures)
    return {key: None for key in measures}


def parse_strength_mg(value) -> int | None:
    if value is None:
        return None
    text = str(value)
    match = re.search(r"(\d+(?:\.\d+)?)\s*mg", text, flags=re.IGNORECASE)
    if not match:
        return None
    number = Decimal(match.group(1))
    if number != number.to_integral_value():
        return None
    return int(number)
