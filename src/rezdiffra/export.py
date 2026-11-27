"""Write dashboard tables to CSV for the Google Sheets bridge."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from sqlalchemy import text

EXPORTS = (
    ("analytics.kpi_market_snapshot", "kpi_market_snapshot.csv"),
    ("analytics.kpi_usage_trend", "kpi_usage_trend.csv"),
    ("analytics.kpi_geography", "kpi_geography.csv"),
    ("analytics.kpi_safety_trend", "kpi_safety_trend.csv"),
    ("analytics.kpi_safety_terms", "kpi_safety_terms.csv"),
    ("analytics.kpi_trials", "kpi_trials.csv"),
    ("analytics.kpi_price_trend", "kpi_price_trend.csv"),
    ("analytics.kpi_regulatory", "kpi_regulatory.csv"),
    ("analytics.kpi_freshness", "kpi_freshness.csv"),
    ("analytics.alerts", "alerts.csv"),
    ("meta.metric_caveats", "metric_caveats.csv"),
)

LOOKER_CARDS_FILE = "looker_cards.csv"

# State FIPS code -> USPS abbreviation, for Looker Studio's "Country subdivision (1st level)" geo type.
FIPS_TO_USPS = {
    "01": "AL", "02": "AK", "04": "AZ", "05": "AR", "06": "CA", "08": "CO", "09": "CT", "10": "DE",
    "11": "DC", "12": "FL", "13": "GA", "15": "HI", "16": "ID", "17": "IL", "18": "IN", "19": "IA",
    "20": "KS", "21": "KY", "22": "LA", "23": "ME", "24": "MD", "25": "MA", "26": "MI", "27": "MN",
    "28": "MS", "29": "MO", "30": "MT", "31": "NE", "32": "NV", "33": "NH", "34": "NJ", "35": "NM",
    "36": "NY", "37": "NC", "38": "ND", "39": "OH", "40": "OK", "41": "OR", "42": "PA", "44": "RI",
    "45": "SC", "46": "SD", "47": "TN", "48": "TX", "49": "UT", "50": "VT", "51": "VA", "53": "WA",
    "54": "WV", "55": "WI", "56": "WY", "60": "AS", "66": "GU", "69": "MP", "72": "PR", "78": "VI",
}


def add_geo_iso(geography: pd.DataFrame) -> pd.DataFrame:
    """Add an ISO 3166-2 code (US-AL) so Looker can map states without relying on zero-padded FIPS."""
    frame = geography.copy()
    if "geo_code" not in frame.columns:
        return frame
    codes = frame["geo_code"].fillna("").astype(str).str.strip()
    codes = codes.where(codes == "", codes.str.zfill(2))
    usps = codes.map(FIPS_TO_USPS)
    frame["geo_iso"] = ("US-" + usps).where(usps.notna(), "")
    return frame


def build_looker_cards(snapshot: pd.DataFrame) -> pd.DataFrame:
    """Turn the long snapshot into one wide row so each Looker scorecard is a single field.

    `<metric_key>` holds the numeric value (blank when not reported, never zero).
    `<metric_key>_period` holds the reporting period, so cards can be captioned with it.
    `<metric_key>_text` is included only when the snapshot has a text value for that metric.
    """
    row: dict[str, object] = {}
    for record in snapshot.to_dict("records"):
        key = record["metric_key"]
        row[key] = record.get("value_numeric")
        row[f"{key}_period"] = record.get("data_period")
        value_text = record.get("value_text")
        if isinstance(value_text, str) and value_text:
            row[f"{key}_text"] = value_text
    return pd.DataFrame([row])


def write_exports(engine, export_dir: Path) -> list[Path]:
    export_dir.mkdir(parents=True, exist_ok=True)
    written = []
    with engine.connect() as conn:
        for qualified, filename in EXPORTS:
            frame = pd.read_sql_query(text(f"SELECT * FROM {qualified}"), conn)
            if filename == "kpi_geography.csv":
                frame = add_geo_iso(frame)
            path = export_dir / filename
            frame.to_csv(path, index=False)
            written.append(path)
            if filename == "kpi_market_snapshot.csv":
                cards_path = export_dir / LOOKER_CARDS_FILE
                build_looker_cards(frame).to_csv(cards_path, index=False)
                written.append(cards_path)
    return written
