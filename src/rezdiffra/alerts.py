"""Change detection against the previous clean snapshot.

The first load of a table is the baseline and does not raise alerts.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from rezdiffra.constants import RETAIL_NOTE, WAC_NOTE
from rezdiffra.numbers import to_decimal


def _alert(alert_type, detected_at, subject_key, previous, current, detail) -> dict:
    return {
        "alert_type": alert_type,
        "detected_at": detected_at,
        "subject_key": subject_key,
        "previous_value": "" if previous is None else str(previous),
        "current_value": "" if current is None else str(current),
        "detail": detail,
    }


def _latest_prices(rows: list[dict]) -> dict[tuple, dict]:
    latest = {}
    for row in rows:
        key = (
            row.get("price_type"),
            row.get("strength_mg"),
            row.get("package_description") or "",
            row.get("state") or "",
            row.get("source"),
        )
        current = latest.get(key)
        if current is None or (row.get("effective_date") or "") >= (current.get("effective_date") or ""):
            latest[key] = row
    return latest


def pricing_alerts(previous: list[dict], current: list[dict], detected_at: datetime) -> list[dict]:
    if not previous:
        return []
    old = _latest_prices(previous)
    new = _latest_prices(current)
    alerts = []
    for key, row in new.items():
        prior = old.get(key)
        amount = to_decimal(row.get("amount"))
        note = WAC_NOTE if row.get("price_type") == "wac" else RETAIL_NOTE
        subject = "|".join(str(part) for part in key)
        if prior is None:
            alerts.append(_alert("new_price_observation", detected_at, subject, None, amount, note))
            continue
        prior_amount = to_decimal(prior.get("amount"))
        if prior_amount is not None and amount is not None and prior_amount != amount:
            kind = "wac_price_change" if row.get("price_type") == "wac" else "observed_price_change"
            alerts.append(_alert(kind, detected_at, subject, prior_amount, amount, note))
    return alerts


def label_alerts(previous: list[dict], current: list[dict], detected_at: datetime) -> list[dict]:
    if not previous:
        return []
    old = {row["set_id"]: row for row in previous}
    alerts = []
    for row in current:
        prior = old.get(row["set_id"])
        if prior is None:
            alerts.append(
                _alert("new_fda_label", detected_at, row["set_id"], None, row.get("version"), "A label set id was added.")
            )
            continue
        old_version = str(prior.get("version") or "")
        new_version = str(row.get("version") or "")
        if old_version != new_version:
            alerts.append(
                _alert(
                    "fda_label_change",
                    detected_at,
                    row["set_id"],
                    old_version,
                    new_version,
                    "openFDA label version changed. Read the stored label text before describing the change.",
                )
            )
    return alerts


def trial_alerts(previous: list[dict], current: list[dict], detected_at: datetime) -> list[dict]:
    if not previous:
        return []
    old = {row["nct_id"]: row for row in previous}
    alerts = []
    for row in current:
        prior = old.get(row["nct_id"])
        if prior is None:
            alerts.append(
                _alert(
                    "new_clinical_trial",
                    detected_at,
                    row["nct_id"],
                    None,
                    row.get("overall_status"),
                    "New ClinicalTrials.gov registration. Registration is not evidence of efficacy or adoption.",
                )
            )
            continue
        if (prior.get("overall_status") or "") != (row.get("overall_status") or ""):
            alerts.append(
                _alert(
                    "clinical_trial_status_change",
                    detected_at,
                    row["nct_id"],
                    prior.get("overall_status"),
                    row.get("overall_status"),
                    "Registry status changed. This is not a market-adoption measure.",
                )
            )
    return alerts


def enforcement_alerts(previous: list[dict], current: list[dict], detected_at: datetime) -> list[dict]:
    if not previous:
        return []
    old_keys = {(row["event_type"], row["event_key"]) for row in previous}
    alerts = []
    for row in current:
        if row.get("event_type") != "recall":
            continue
        key = (row["event_type"], row["event_key"])
        if key not in old_keys:
            alerts.append(
                _alert(
                    "new_recall",
                    detected_at,
                    row["event_key"],
                    None,
                    row.get("title"),
                    row.get("summary") or "New openFDA enforcement report.",
                )
            )
    return alerts


def price_changed(previous: Decimal | None, current: Decimal | None) -> bool:
    if previous is None or current is None:
        return False
    return previous != current
