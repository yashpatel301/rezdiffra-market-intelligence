"""Build a packaged Tableau workbook (.twbx) with a one-page overview dashboard.

The workbook is generated from the CSV files in `exports/`, so it is rebuilt after every pipeline
run. Each chart gets its own small, pre-shaped CSV. Filters, top-N cuts, reshaping, and card
number formatting all happen here in Python, which keeps the Tableau XML simple.

Each data source is a Hyper extract (`Data/Rezdiffra/<table>.hyper`), which Tableau Public
requires when saving. Building the extracts needs the optional `tableauhyperapi` package
(`pip install -e ".[tableau]"`).

The XML follows the layout Tableau Desktop itself writes for format version 18.1 (feature-flag
manifest, object-model relations, tiled layout containers), so it opens in current Tableau
Desktop and Tableau Public releases.
"""

from __future__ import annotations

import hashlib
import datetime as dt
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pandas as pd

WORKBOOK_NAME = "rezdiffra_overview.twbx"
TWB_NAME = "rezdiffra_overview.twb"
DATA_DIR = "Data/Rezdiffra"

FAERS_START_MONTH = "2024-03"  # FDA approval month; earlier rows are pre-approval trial reports.

NAVY = "#1f3a5f"
MEDICARE = "#1f5fa8"
MEDICAID = "#16877a"
MUTED = "#8a99ad"
ACCENT = "#a5543f"
BORDER = "#cfd6e0"
PAGE_BG = "#f2f4f7"

USD = 'c"$"#,##0;-"$"#,##0'
NUM = "n#,##0"

# Approximate geographic centers, used to place one circle per state on the map.
STATE_CENTROIDS = {
    "Alabama": (32.8, -86.8), "Alaska": (64.0, -150.0), "Arizona": (34.3, -111.7), "Arkansas": (34.9, -92.4),
    "California": (37.2, -119.5), "Colorado": (39.0, -105.5), "Connecticut": (41.6, -72.7), "Delaware": (39.0, -75.5),
    "District of Columbia": (38.9, -77.0), "Florida": (28.6, -82.4), "Georgia": (32.7, -83.4), "Hawaii": (20.8, -156.3),
    "Idaho": (44.4, -114.6), "Illinois": (40.0, -89.2), "Indiana": (39.9, -86.3), "Iowa": (42.1, -93.5),
    "Kansas": (38.5, -98.4), "Kentucky": (37.5, -85.3), "Louisiana": (31.1, -92.0), "Maine": (45.4, -69.2),
    "Maryland": (39.0, -76.8), "Massachusetts": (42.3, -71.8), "Michigan": (44.3, -85.4), "Minnesota": (46.3, -94.3),
    "Mississippi": (32.7, -89.7), "Missouri": (38.4, -92.5), "Montana": (47.0, -109.6), "Nebraska": (41.5, -99.8),
    "Nevada": (39.3, -116.6), "New Hampshire": (43.7, -71.6), "New Jersey": (40.2, -74.7), "New Mexico": (34.4, -106.1),
    "New York": (42.9, -75.5), "North Carolina": (35.6, -79.4), "North Dakota": (47.5, -100.5), "Ohio": (40.3, -82.8),
    "Oklahoma": (35.6, -97.5), "Oregon": (43.9, -120.6), "Pennsylvania": (40.9, -77.8), "Rhode Island": (41.7, -71.5),
    "South Carolina": (33.9, -80.9), "South Dakota": (44.4, -100.2), "Tennessee": (35.9, -86.4), "Texas": (31.5, -99.3),
    "Utah": (39.3, -111.7), "Vermont": (44.1, -72.7), "Virginia": (37.5, -78.9), "Washington": (47.4, -120.5),
    "West Virginia": (38.6, -80.6), "Wisconsin": (44.6, -89.9), "Wyoming": (43.0, -107.6), "Puerto Rico": (18.2, -66.5),
    "Guam": (13.4, 144.8), "Virgin Islands": (18.3, -64.9),
}


# --------------------------------------------------------------------------------------------
# Data prep: one tidy CSV per chart
# --------------------------------------------------------------------------------------------

def _count(value) -> str:
    return "—" if value is None or pd.isna(value) else f"{value:,.0f}"


def _usd_millions(value) -> str:
    return "—" if value is None or pd.isna(value) else f"${value / 1_000_000:,.1f}M"


def _signed_pct(value) -> str:
    return "—" if value is None or pd.isna(value) else f"{value * 100:+.1f}%"


# (card key, title, value column in the snapshot, formatter, subtitle template)
CARDS = [
    ("medicare_beneficiaries", "Medicare beneficiaries", "latest_reported_medicare_beneficiaries", _count, "Part D, {period}"),
    ("medicare_spending", "Medicare spending", "latest_medicare_spending", _usd_millions, "Part D, {period}"),
    ("medicaid_rx", "Medicaid prescriptions", "latest_medicaid_prescriptions", _count, "State utilization, {period}"),
    ("medicaid_yoy", "Medicaid Rx vs last year", "yoy_medicaid_prescriptions", _signed_pct, "{period} vs same quarter"),
    ("medicaid_qoq", "Medicaid Rx vs prior quarter", "qoq_medicaid_prescriptions", _signed_pct, "{period} vs previous quarter"),
    ("prescribers", "Medicare prescribers", "medicare_prescribers", _count, "Geography file, {period}"),
    ("recruiting", "Recruiting studies", "recruiting_trial_count", _count, "ClinicalTrials.gov"),
]


def _regulatory_row(row: dict) -> dict | None:
    """One readable line per FDA event. The openFDA label row repeats the DailyMed version, so it is dropped."""
    kind, title = row.get("event_type"), str(row.get("title") or "")
    summary = str(row.get("summary") or "")
    if kind == "label":
        return None
    if kind == "label_history":
        version = title.rsplit(" ", 1)[-1]
        return {"date": row["event_date"], "source": "DailyMed", "event": f"Label version {version} published"}
    if kind == "drugsfda":
        parts = title.split()  # e.g. NDA217785 SUPPL 6
        status = "approved" if "Status AP" in summary else summary.split(".")[0].lower()
        if len(parts) >= 3 and parts[1] == "ORIG":
            event = f"Original application {status} (new molecular entity)"
        elif len(parts) >= 3:
            category = summary.split(". ", 1)[1].lower() if ". " in summary else "supplement"
            event = f"Supplement {parts[2]} {status} ({category})"
        else:
            event = title
        return {"date": row["event_date"], "source": "Drugs@FDA", "event": event}
    return {"date": row.get("event_date"), "source": kind, "event": title}


FRESHNESS_NAMES = {
    "product": "NDC directory (openFDA, DailyMed)",
    "openfda_label": "FDA label (openFDA)",
    "openfda_drugsfda": "Drugs@FDA approvals",
    "openfda_enforcement": "FDA recalls (openFDA)",
    "cms_part_d_quarterly": "Medicare Part D, quarterly",
    "cms_part_d_annual": "Medicare Part D, annual",
    "cms_part_d_geography": "Medicare prescribers by state",
    "medicaid_state_drug_utilization": "Medicaid State Drug Utilization",
    "openfda_faers": "FAERS adverse event reports",
    "clinicaltrials": "ClinicalTrials.gov",
    "pricing_file": "List price file (manual)",
}
FRESHNESS_SHORT = {"live_near_live": "Live", "recent_periodic": "Periodic", "historical_lagged": "Lagged"}


def _freshness_row(row: dict) -> dict | None:
    name = row.get("source_name")
    period = row.get("data_period")
    period = "" if period is None or pd.isna(period) else str(period)
    if name == "pricing_file" and not row.get("records_extracted"):
        return None  # nothing loaded, nothing on the dashboard
    if name == "product":
        period = "Current packages"
    elif name == "openfda_enforcement" and period in ("", "none"):
        period = "No recalls found"
    return {
        "source": FRESHNESS_NAMES.get(name, name),
        "freshness": FRESHNESS_SHORT.get(row.get("freshness_class"), row.get("freshness_label") or ""),
        "latest_data": period or "n/a",
        "last_run": str(row.get("last_successful_run") or "")[:16] + " UTC",
        "status": "OK" if row.get("last_status") == "success" else str(row.get("last_status") or "unknown"),
    }


def _read(export_dir: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(export_dir / name, dtype={"geo_code": str})


def prepare_tables(export_dir: Path) -> dict[str, pd.DataFrame]:
    snapshot = _read(export_dir, "kpi_market_snapshot.csv").set_index("metric_key")
    usage = _read(export_dir, "kpi_usage_trend.csv")
    geography = _read(export_dir, "kpi_geography.csv")
    safety_trend = _read(export_dir, "kpi_safety_trend.csv")
    safety_terms = _read(export_dir, "kpi_safety_terms.csv")
    trials = _read(export_dir, "kpi_trials.csv")
    regulatory = _read(export_dir, "kpi_regulatory.csv")
    freshness = _read(export_dir, "kpi_freshness.csv")

    def snap(key: str, column: str):
        if key not in snapshot.index:
            return None
        value = snapshot.at[key, column]
        return None if pd.isna(value) else value

    card_row: dict[str, str] = {}
    for key, _title, metric, formatter, subtitle in CARDS:
        card_row[f"{key}_value"] = formatter(snap(metric, "value_numeric"))
        card_row[f"{key}_sub"] = subtitle.format(period=snap(metric, "data_period") or "n/a")
    refreshed = snap("latest_data_refresh", "value_text")
    card_row["last_refresh"] = f"Last refresh {str(refreshed)[:16].replace('T', ' ')} UTC" if refreshed else "Last refresh unknown"
    cards = pd.DataFrame([card_row])

    medicaid = usage[usage["program"] == "medicaid"].sort_values("period_start")
    medicaid = medicaid[["period_label", "claims_or_prescriptions", "amount", "states_with_reported_utilization"]].rename(
        columns={
            "claims_or_prescriptions": "prescriptions",
            "amount": "reimbursement",
            "states_with_reported_utilization": "states_reporting",
        }
    )

    medicare = usage[usage["program"] == "medicare_part_d"].sort_values("period_start", ascending=False)
    measures = [
        ("Beneficiaries", "beneficiaries", _count),
        ("Claims", "claims_or_prescriptions", _count),
        ("Spending", "amount", _usd_millions),
        ("Per beneficiary", "amount_per_beneficiary", lambda v: "—" if pd.isna(v) else f"${v:,.0f}"),
    ]
    medicare_rows = []
    for period_order, row in enumerate(medicare.to_dict("records"), start=1):
        source = "annual file" if row["dataset_kind"] == "annual" else "quarterly file"
        for measure_order, (label, column, formatter) in enumerate(measures, start=1):
            medicare_rows.append(
                {
                    "period": f"{row['period_label']}, {source}",
                    "period_order": period_order,
                    "measure": label,
                    "measure_order": measure_order,
                    "value": formatter(row.get(column)),
                }
            )
    medicare_periods = pd.DataFrame(
        medicare_rows, columns=["period", "period_order", "measure", "measure_order", "value"]
    )

    states = geography[geography["geo_level"] == "State"].rename(columns={"geo_desc": "state"})
    states = states[["state", "claims", "prescribers", "beneficiaries", "spending"]].copy()
    states["latitude"] = states["state"].map(lambda name: STATE_CENTROIDS.get(name, (None, None))[0])
    states["longitude"] = states["state"].map(lambda name: STATE_CENTROIDS.get(name, (None, None))[1])
    top_states = states.sort_values("claims", ascending=False).head(10).drop(columns=["latitude", "longitude"])

    faers = safety_trend[safety_trend["receive_month"] >= FAERS_START_MONTH].copy()
    faers["month"] = faers["receive_month"] + "-01"
    faers_long = pd.concat(
        [
            faers.assign(series="Suspect reports", reports=faers["suspect_reports"]),
            faers.assign(series="Serious suspect reports", reports=faers["serious_suspect_reports"]),
        ]
    )[["month", "series", "reports"]].sort_values(["month", "series"])

    top_terms = (
        safety_terms[safety_terms["drug_role_scope"] == "suspect"]
        .sort_values("report_count", ascending=False)
        .head(10)[["preferred_term", "report_count"]]
    )

    trials_out = trials[["nct_id", "overall_status", "phase"]].copy()
    trials_out["overall_status"] = trials_out["overall_status"].fillna("UNKNOWN").str.replace("_", " ").str.title()
    trials_out["phase"] = trials_out["phase"].fillna("").replace("", "Not applicable").str.replace("PHASE", "Phase ")
    trials_out["studies"] = 1

    regulatory_out = pd.DataFrame(
        [
            event
            for row in regulatory.sort_values("event_date", ascending=False).to_dict("records")
            if (event := _regulatory_row(row))
        ],
        columns=["date", "source", "event"],
    )

    freshness_rows = [_freshness_row(row) for row in freshness.to_dict("records")]
    freshness_out = pd.DataFrame(
        [row for row in freshness_rows if row],
        columns=["source", "freshness", "latest_data", "last_run", "status"],
    )

    return {
        "cards": cards,
        "medicaid_quarterly": medicaid,
        "medicare_periods": medicare_periods,
        "state_claims": states,
        "top_states": top_states,
        "faers_monthly": faers_long,
        "top_terms": top_terms,
        "trials": trials_out,
        "regulatory": regulatory_out,
        "freshness": freshness_out,
    }


# --------------------------------------------------------------------------------------------
# Data sources
# --------------------------------------------------------------------------------------------

CAPTIONS = {
    "cards": "Cards",
    "medicaid_quarterly": "Medicaid by quarter",
    "medicare_periods": "Medicare Part D periods",
    "state_claims": "Medicare claims by state",
    "top_states": "Top states",
    "faers_monthly": "FAERS by month",
    "top_terms": "Top FAERS terms",
    "trials": "Clinical trials",
    "regulatory": "Regulatory events",
    "freshness": "Data freshness",
}
REMOTE_TYPES = {"string": 129, "integer": 20, "real": 5, "date": 133}
DATE_COLUMNS = {("faers_monthly", "month")}
REAL_COLUMNS = {"latitude", "longitude", "spending", "reimbursement"}
FORMATS = {"spending": USD, "reimbursement": USD}
SEMANTIC_ROLES = {
    "state": "[State].[Name]",
    "latitude": "[Geographical].[Latitude]",
    "longitude": "[Geographical].[Longitude]",
}


def _hex(text: str, length: int) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:length]


def _uuid(text: str) -> str:
    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "rezdiffra:" + text)).upper() + "}"


def _caption(name: str) -> str:
    return name.replace("_", " ").title()


@dataclass
class Field:
    name: str
    datatype: str  # string | integer | real | date

    @property
    def is_measure(self) -> bool:
        return self.datatype in ("integer", "real")


@dataclass
class Source:
    table: str
    fields: dict[str, Field] = field(default_factory=dict)

    @property
    def caption(self) -> str:
        return CAPTIONS[self.table]

    @property
    def name(self) -> str:
        return "federated." + _hex("ds:" + self.table, 27)

    @property
    def conn(self) -> str:
        return "hyper." + _hex("conn:" + self.table, 27)

    @property
    def object_id(self) -> str:
        return f"{self.table}_{_hex('obj:' + self.table, 32).upper()}"

    def ref(self, instance: str) -> str:
        return f"[{self.name}].[{instance}]"


def _infer(table: str, column: str, series: pd.Series) -> str:
    if (table, column) in DATE_COLUMNS:
        return "date"
    if column in REAL_COLUMNS and pd.api.types.is_numeric_dtype(series):
        return "real"
    if pd.api.types.is_bool_dtype(series):
        return "string"
    if pd.api.types.is_integer_dtype(series):
        return "integer"
    if pd.api.types.is_float_dtype(series):
        non_null = series.dropna()
        return "integer" if len(non_null) and (non_null == non_null.round()).all() else "real"
    return "string"


def build_sources(tables: dict[str, pd.DataFrame]) -> dict[str, Source]:
    sources = {}
    for table, frame in tables.items():
        src = Source(table)
        for column in frame.columns:
            datatype = _infer(table, column, frame[column])
            if datatype == "integer":
                # Write 22271, not 22271.0, so Tableau's text reader accepts it as an integer.
                frame[column] = frame[column].round().astype("Int64")
            src.fields[column] = Field(column, datatype)
        sources[table] = src
    return sources


def _column_def(src: Source, f: Field) -> str:
    role, ftype = ("measure", "quantitative") if f.is_measure else ("dimension", "nominal")
    if f.datatype == "date":
        ftype = "ordinal"
    attrs = f'caption={quoteattr(_caption(f.name))} datatype="{f.datatype}"'
    if f.name in FORMATS:
        attrs += f" default-format={quoteattr(FORMATS[f.name])}"
    attrs += f' name="[{f.name}]" role="{role}"'
    if src.table in ("state_claims", "top_states") and f.name in SEMANTIC_ROLES:
        attrs += f' semantic-role="{SEMANTIC_ROLES[f.name]}"'
    return f'<column {attrs} type="{ftype}" />'


def _datasource_xml(src: Source) -> str:
    relation_attrs = f'connection="{src.conn}" name="Extract" table="[Extract].[Extract]" type="table"'
    records = []
    for i, f in enumerate(src.fields.values()):
        records.append(
            '<metadata-record class="column">'
            f"<remote-name>{escape(f.name)}</remote-name>"
            f"<remote-type>{REMOTE_TYPES[f.datatype]}</remote-type>"
            f"<local-name>[{escape(f.name)}]</local-name>"
            "<parent-name>[Extract]</parent-name>"
            f"<remote-alias>{escape(f.name)}</remote-alias>"
            f"<ordinal>{i}</ordinal>"
            f"<local-type>{f.datatype}</local-type>"
            f"<aggregation>{'Sum' if f.is_measure else 'Count'}</aggregation>"
            "<contains-null>true</contains-null>"
            + ('<collation flag="0" name="LEN_RUS" />' if f.datatype == "string" else "")
            + f"<_.fcp.ObjectModelEncapsulateLegacy.true...object-id>[{src.object_id}]</_.fcp.ObjectModelEncapsulateLegacy.true...object-id>"
            "</metadata-record>"
        )
    return (
        f'<datasource caption={quoteattr(src.caption)} inline="true" name="{src.name}" version="18.1">'
        '<connection class="federated">'
        "<named-connections>"
        f'<named-connection caption={quoteattr(src.table)} name="{src.conn}">'
        '<connection authentication="auth-none" author-locale="en_US" class="hyper" '
        f'dbname="{DATA_DIR}/{src.table}.hyper" default-settings="yes" port="" sslmode="" username="tableau_internal_user" />'
        "</named-connection>"
        "</named-connections>"
        f"<_.fcp.ObjectModelEncapsulateLegacy.false...relation {relation_attrs} />"
        f"<_.fcp.ObjectModelEncapsulateLegacy.true...relation {relation_attrs} />"
        "<metadata-records>" + "".join(records) + "</metadata-records>"
        "</connection>"
        '<aliases enabled="yes" />'
        + "".join(_column_def(src, f) for f in src.fields.values())
        + f'<_.fcp.ObjectModelTableType.true...column caption={quoteattr(src.caption)} datatype="table" '
        f'name="[__tableau_internal_object_id__].[{src.object_id}]" role="measure" type="quantitative" />'
        '<layout dim-ordering="alphabetic" measure-ordering="alphabetic" show-structure="true" '
        '_.fcp.SchemaViewerObjectModel.false...dim-percentage="0.5" _.fcp.SchemaViewerObjectModel.false...measure-percentage="0.4" />'
        '<semantic-values><semantic-value key="[Country].[Name]" value="&quot;United States&quot;" /></semantic-values>'
        "<_.fcp.ObjectModelEncapsulateLegacy.true...object-graph><objects>"
        f'<object caption={quoteattr(src.caption)} id="{src.object_id}"><properties context="">'
        f"<relation {relation_attrs} />"
        "</properties></object>"
        "</objects></_.fcp.ObjectModelEncapsulateLegacy.true...object-graph>"
        "</datasource>"
    )


# --------------------------------------------------------------------------------------------
# Worksheets
# --------------------------------------------------------------------------------------------

DERIVATIONS = {
    "none": ("None", "nk"),
    "sum": ("Sum", "qk"),
    "avg": ("Avg", "qk"),
    "min": ("Min", "qk"),
    "tmn": ("Month-Trunc", "qk"),
}


@dataclass
class Use:
    field: str
    derivation: str = "none"

    def instance(self) -> str:
        return f"{self.derivation}:{self.field}:{DERIVATIONS[self.derivation][1]}"


@dataclass
class Sheet:
    name: str
    title: str
    source: str
    mark: str
    rows: list[Use] = field(default_factory=list)
    cols: list[Use] = field(default_factory=list)
    text: list[Use] = field(default_factory=list)
    color: Use | None = None
    size: Use | None = None
    lod: list[Use] = field(default_factory=list)
    tooltip: list[Use] = field(default_factory=list)
    sort_by: list[tuple[str, Use, str]] = field(default_factory=list)
    is_map: bool = False
    mark_color: str | None = None
    mark_labels: bool = False
    card: bool = False
    header_widths: dict[str, int] = field(default_factory=dict)
    cell_width: int | None = None
    title_color: str = NAVY


def _instance_xml(src: Source, use: Use) -> str:
    deriv, _ = DERIVATIONS[use.derivation]
    f = src.fields[use.field]
    if use.derivation == "none":
        ftype = "ordinal" if (f.datatype == "date" or f.is_measure) else "nominal"
    else:
        ftype = "quantitative"
    return f'<column-instance column="[{use.field}]" derivation="{deriv}" name="[{use.instance()}]" pivot="key" type="{ftype}" />'


def _shelf(src: Source, uses: list[Use]) -> str:
    refs = [src.ref(u.instance()) for u in uses]
    if not refs:
        return ""
    return refs[0] if len(refs) == 1 else "(" + " / ".join(refs) + ")"


def _sheet_xml(sheet: Sheet, sources: dict[str, Source]) -> str:
    src = sources[sheet.source]
    uses = sheet.rows + sheet.cols + sheet.text + sheet.lod + sheet.tooltip
    uses += [u for u in (sheet.color, sheet.size) if u]
    uses += [measure for _, measure, _ in sheet.sort_by]
    fields_used, instances = [], []
    for u in uses:
        if u.field not in fields_used:
            fields_used.append(u.field)
        xml = _instance_xml(src, u)
        if xml not in instances:
            instances.append(xml)
    deps = "".join(_column_def(src, src.fields[name]) for name in fields_used) + "".join(instances)

    sort = "".join(
        f'<computed-sort column="{src.ref(Use(dim).instance())}" direction="{direction}" '
        f'using="{src.ref(measure.instance())}" />'
        for dim, measure, direction in sheet.sort_by
    )
    mapsources = '<mapsources><mapsource name="Tableau" /></mapsources>' if sheet.is_map else ""

    if sheet.card:
        value_ref, sub_ref = (src.ref(u.instance()) for u in sheet.text)
        title = (
            f'<run fontalignment="1" fontcolor="{MUTED}" fontsize="10">{escape(sheet.title)}</run>'
        )
        cell_style = (
            '<style-rule element="cell">'
            '<format attr="text-align" value="center" /><format attr="vertical-align" value="center" />'
            f'<format attr="font-size" field="{value_ref}" value="20" />'
            f'<format attr="font-weight" field="{value_ref}" value="bold" />'
            f'<format attr="color" field="{value_ref}" value="{sheet.title_color}" />'
            f'<format attr="font-size" field="{sub_ref}" value="9" />'
            f'<format attr="font-weight" field="{sub_ref}" value="normal" />'
            f'<format attr="color" field="{sub_ref}" value="{MUTED}" />'
            "</style-rule>"
        )
        label = (
            "<customized-label><formatted-text>"
            f'<run bold="true" fontcolor="{sheet.title_color}" fontsize="20">&lt;{value_ref}&gt;</run>'
            "<run>Æ&#10;</run>"
            f'<run fontcolor="{MUTED}" fontsize="9">&lt;{sub_ref}&gt;</run>'
            "</formatted-text></customized-label>"
        )
    else:
        title = f'<run bold="true" fontcolor="{NAVY}" fontsize="11">{escape(sheet.title)}</run>'
        cell_rules = '<format attr="font-size" value="9" />'
        if sheet.cell_width:
            cell_rules += f'<format attr="width" value="{sheet.cell_width}" /><format attr="text-align" value="left" />'
        cell_style = f'<style-rule element="cell">{cell_rules}</style-rule>'
        if sheet.header_widths:
            widths = "".join(
                f'<format attr="width" field="{src.ref(Use(name).instance())}" value="{width}" />'
                for name, width in sheet.header_widths.items()
            )
            cell_style += f'<style-rule element="header">{widths}<format attr="font-size" value="9" /></style-rule>'
        label = ""

    axis_rules = "".join(
        f'<format attr="title" class="0" field="{src.ref(u.instance())}" scope="{scope}" value="" />'
        for scope, shelf in (("rows", sheet.rows), ("cols", sheet.cols))
        for u in shelf
        if u.derivation != "none"
    )
    axis_style = f'<style-rule element="axis">{axis_rules}</style-rule>' if axis_rules else ""

    encodings = []
    if sheet.color:
        encodings.append(f'<color column="{src.ref(sheet.color.instance())}" />')
    if sheet.size:
        encodings.append(f'<size column="{src.ref(sheet.size.instance())}" />')
    encodings += [f'<lod column="{src.ref(u.instance())}" />' for u in sheet.lod]
    encodings += [f'<text column="{src.ref(u.instance())}" />' for u in sheet.text]
    encodings += [f'<tooltip column="{src.ref(u.instance())}" />' for u in sheet.tooltip]
    encodings_xml = f"<encodings>{''.join(encodings)}</encodings>" if encodings else ""

    mark_rules = []
    if sheet.mark_labels or sheet.card or sheet.mark == "Text":
        mark_rules.append('<format attr="mark-labels-show" value="true" />')
    if sheet.mark_color:
        mark_rules.append(f'<format attr="mark-color" value="{sheet.mark_color}" />')
    pane_style = f'<style><style-rule element="mark">{"".join(mark_rules)}</style-rule></style>' if mark_rules else ""

    rows, cols = _shelf(src, sheet.rows), _shelf(src, sheet.cols)
    return (
        f"<worksheet name={quoteattr(sheet.name)}>"
        f"<layout-options><title><formatted-text>{title}</formatted-text></title></layout-options>"
        "<table><view>"
        f'<datasources><datasource caption={quoteattr(src.caption)} name="{src.name}" /></datasources>'
        f"{mapsources}"
        f'<datasource-dependencies datasource="{src.name}">{deps}</datasource-dependencies>'
        f'{sort}<aggregation value="true" />'
        "</view>"
        f"<style>{cell_style}{axis_style}"
        '<style-rule element="worksheet">'
        '<format attr="display-field-labels" scope="rows" value="false" />'
        '<format attr="display-field-labels" scope="cols" value="false" />'
        "</style-rule></style>"
        '<panes><pane selection-relaxation-option="selection-relaxation-allow">'
        '<view><breakdown value="auto" /></view>'
        f'<mark class="{sheet.mark}" />{encodings_xml}{label}{pane_style}'
        "</pane></panes>"
        + (f"<rows>{rows}</rows>" if rows else "<rows />")
        + (f"<cols>{cols}</cols>" if cols else "<cols />")
        + "</table>"
        f'<simple-id uuid="{_uuid("sheet:" + sheet.name)}" />'
        "</worksheet>"
    )


def build_sheets() -> list[Sheet]:
    colors = {
        "medicare": MEDICARE, "medicaid": MEDICAID, "prescribers": MEDICARE, "states": MEDICARE,
    }
    sheets = []
    for key, title, *_ in CARDS:
        color = next((c for prefix, c in colors.items() if key.startswith(prefix)), NAVY)
        sheets.append(
            Sheet(
                name=f"KPI {title}", title=title, source="cards", mark="Text",
                text=[Use(f"{key}_value"), Use(f"{key}_sub")], card=True, title_color=color,
            )
        )
    sheets += [
        Sheet(
            name="Last refresh", title="Last refresh", source="cards", mark="Text", text=[Use("last_refresh")],
        ),
        Sheet(
            name="Medicaid by quarter", title="Medicaid prescriptions by quarter (reimbursement in tooltip)",
            source="medicaid_quarterly", mark="Bar",
            cols=[Use("period_label")], rows=[Use("prescriptions", "sum")],
            tooltip=[Use("reimbursement", "sum"), Use("states_reporting", "sum")],
            mark_color=MEDICAID, mark_labels=True,
        ),
        Sheet(
            name="Medicare by period", title="Medicare Part D by reporting period (periods are not comparable)",
            source="medicare_periods", mark="Text",
            rows=[Use("period")], cols=[Use("measure")], text=[Use("value")],
            sort_by=[("period", Use("period_order", "min"), "ASC"), ("measure", Use("measure_order", "min"), "ASC")],
        ),
        Sheet(
            name="Medicare claims map", title="Medicare Part D claims by state, 2024 (circle size = claims)",
            source="state_claims", mark="Circle",
            rows=[Use("latitude", "avg")], cols=[Use("longitude", "avg")],
            lod=[Use("state")], size=Use("claims", "sum"), mark_color=MEDICARE, is_map=True,
            tooltip=[Use("claims", "sum"), Use("prescribers", "sum"), Use("beneficiaries", "sum"), Use("spending", "sum")],
        ),
        Sheet(
            name="Top states", title="Top 10 states by Medicare claims, 2024",
            source="top_states", mark="Bar",
            rows=[Use("state")], cols=[Use("claims", "sum")],
            tooltip=[Use("prescribers", "sum"), Use("spending", "sum")],
            sort_by=[("state", Use("claims", "sum"), "DESC")], mark_color=MEDICARE, mark_labels=True,
        ),
        Sheet(
            name="FAERS by month", title="FAERS reports naming Rezdiffra as suspect, by receive month",
            source="faers_monthly", mark="Line",
            cols=[Use("month", "tmn")], rows=[Use("reports", "sum")], color=Use("series"),
        ),
        Sheet(
            name="Top FAERS terms", title="Top 10 reported terms in suspect reports (not causal)",
            source="top_terms", mark="Bar",
            rows=[Use("preferred_term")], cols=[Use("report_count", "sum")],
            sort_by=[("preferred_term", Use("report_count", "sum"), "DESC")], mark_color=ACCENT, mark_labels=True,
        ),
        Sheet(
            name="Trials by status", title="Registered resmetirom studies by status and phase",
            source="trials", mark="Bar",
            rows=[Use("overall_status")], cols=[Use("studies", "sum")], color=Use("phase"),
            sort_by=[("overall_status", Use("studies", "sum"), "DESC")],
        ),
        Sheet(
            name="Regulatory timeline", title="FDA approval and label events (newest first)",
            source="regulatory", mark="Text",
            rows=[Use("date"), Use("source")], text=[Use("event")],
            header_widths={"date": 95, "source": 95}, cell_width=400,
            sort_by=[],
        ),
        Sheet(
            name="Data freshness", title="Data freshness by source",
            source="freshness", mark="Text",
            rows=[Use("source"), Use("freshness"), Use("latest_data"), Use("status")],
            text=[Use("last_run")],
            header_widths={"source": 300, "freshness": 110, "latest_data": 220, "status": 80}, cell_width=200,
        ),
    ]
    return sheets


# --------------------------------------------------------------------------------------------
# Dashboard: tiled layout containers, like Tableau writes them
# --------------------------------------------------------------------------------------------

DASHBOARD_NAME = "Overview"
DASH_W, DASH_H = 1400, 2030
MARGIN = 800  # outer margin, in 1/100000 of the dashboard


class _Layout:
    def __init__(self) -> None:
        self.next_id = 0

    def id(self) -> int:
        self.next_id += 1
        return self.next_id


def _zone_style(padding: int) -> str:
    return (
        "<zone-style>"
        f'<format attr="border-color" value="{BORDER}" /><format attr="border-style" value="solid" />'
        '<format attr="border-width" value="1" /><format attr="margin" value="5" />'
        f'<format attr="padding" value="{padding}" /><format attr="background-color" value="#ffffff" />'
        "</zone-style>"
    )


def _dashboard_xml(sheet_names: set[str]) -> str:
    lay = _Layout()
    lay.id()  # id 1 is the root
    inner_w = 100000 - 2 * MARGIN
    inner_h = 100000 - 2 * MARGIN

    def px_h(px: float) -> int:
        return round(px / DASH_H * inner_h)

    # Each row: (height px, [(kind, payload, width share)])
    title_text = (
        f'<run bold="true" fontcolor="{NAVY}" fontsize="18">Rezdiffra (resmetirom) Market Intelligence</run>'
        "<run>Æ&#10;</run>"
        f'<run fontcolor="{MUTED}" fontsize="9">Public program data only. Each figure belongs to its own source and '
        "reporting period. Medicare and Medicaid are not added together. None of this is a national patient count.</run>"
    )

    def kpis(*titles: str) -> list:
        return [("sheet", f"KPI {t}", 1) for t in titles]

    rows = [
        (80, [("text", title_text, 3), ("sheet", "Last refresh", 1)]),
        (130, kpis("Medicare beneficiaries", "Medicare spending", "Medicare prescribers",
                   "Medicaid prescriptions", "Medicaid Rx vs last year", "Medicaid Rx vs prior quarter",
                   "Recruiting studies")),
        (340, [("sheet", "Medicaid by quarter", 1), ("sheet", "Medicare by period", 1)]),
        (420, [("sheet", "Medicare claims map", 1), ("sheet", "Top states", 1)]),
        (360, [("sheet", "FAERS by month", 1), ("sheet", "Top FAERS terms", 1)]),
        (340, [("sheet", "Trials by status", 1), ("sheet", "Regulatory timeline", 1)]),
        (320, [("sheet", "Data freshness", 1)]),
    ]

    assert abs(sum(h for h, _ in rows) - DASH_H * (inner_h / 100000)) < 60, "row heights must fill the dashboard"

    row_xml = []
    y = MARGIN
    for i, (height_px, items) in enumerate(rows):
        h = px_h(height_px) if i < len(rows) - 1 else (MARGIN + inner_h - y)
        shares = sum(share for *_, share in items)
        x = MARGIN
        children = []
        for j, (kind, payload, share) in enumerate(items):
            w = round(inner_w * share / shares) if j < len(items) - 1 else (MARGIN + inner_w - x)
            if kind == "text":
                children.append(
                    f'<zone h="{h}" id="{lay.id()}" type-v2="text" w="{w}" x="{x}" y="{y}">'
                    f"<formatted-text>{payload}</formatted-text></zone>"
                )
            else:
                if payload not in sheet_names:
                    raise ValueError(f"dashboard refers to unknown sheet {payload!r}")
                padding = 3 if payload.startswith("KPI") or payload == "Last refresh" else 8
                hide_title = ' show-title="false"' if payload == "Last refresh" else ""
                children.append(
                    f'<zone h="{h}" id="{lay.id()}" name={quoteattr(payload)}{hide_title} w="{w}" x="{x}" y="{y}">'
                    f"{_zone_style(padding)}</zone>"
                )
            x += w
        # Fixed pixel height, like Tableau writes for a fixed container, so rows are never squeezed.
        fixed = f' fixed-size="{height_px}" is-fixed="true"' if i < len(rows) - 1 else ""
        row_xml.append(
            f'<zone{fixed} h="{h}" id="{lay.id()}" param="horz" type-v2="layout-flow" w="{inner_w}" x="{MARGIN}" y="{y}">'
            + "".join(children)
            + "</zone>"
        )
        y += h

    return (
        f'<dashboard name="{DASHBOARD_NAME}">'
        "<style />"
        f'<size maxheight="{DASH_H}" maxwidth="{DASH_W}" minheight="{DASH_H}" minwidth="{DASH_W}" />'
        "<zones>"
        '<zone h="100000" id="1" type-v2="layout-basic" w="100000" x="0" y="0">'
        f'<zone h="{inner_h}" id="{lay.id()}" param="vert" type-v2="layout-flow" w="{inner_w}" x="{MARGIN}" y="{MARGIN}">'
        + "".join(row_xml)
        + "</zone>"
        "<zone-style>"
        '<format attr="border-color" value="#000000" /><format attr="border-style" value="none" />'
        '<format attr="border-width" value="0" /><format attr="margin" value="0" />'
        f'<format attr="padding" value="0" /><format attr="background-color" value="{PAGE_BG}" />'
        "</zone-style>"
        "</zone>"
        "</zones>"
        f'<simple-id uuid="{_uuid("dashboard:" + DASHBOARD_NAME)}" />'
        "</dashboard>"
    )


# --------------------------------------------------------------------------------------------
# Workbook
# --------------------------------------------------------------------------------------------

WORKSHEET_CARDS = (
    "<cards>"
    '<edge name="left"><strip size="160"><card type="pages" /><card type="filters" /><card type="marks" /></strip></edge>'
    '<edge name="top"><strip size="2147483647"><card type="columns" /></strip>'
    '<strip size="2147483647"><card type="rows" /></strip>'
    '<strip size="31"><card type="title" /></strip></edge>'
    "</cards>"
)

MANIFEST = (
    "<document-format-change-manifest>"
    "<_.fcp.ExplainData_AuthorControls.true...ExplainData_AuthorControls />"
    "<_.fcp.ObjectModelEncapsulateLegacy.true...ObjectModelEncapsulateLegacy />"
    "<_.fcp.ObjectModelTableType.true...ObjectModelTableType />"
    "<_.fcp.SchemaViewerObjectModel.true...SchemaViewerObjectModel />"
    "<SheetIdentifierTracking />"
    "<SortTagCleanup />"
    "<WindowsPersistSimpleIdentifiers />"
    "</document-format-change-manifest>"
)


def build_twb(sources: dict[str, Source], sheets: list[Sheet]) -> str:
    names = {s.name for s in sheets}
    windows = (
        f'<window class="dashboard" maximized="true" name="{DASHBOARD_NAME}">'
        "<viewpoints>"
        + "".join(f'<viewpoint name={quoteattr(s.name)}><zoom type="entire-view" /></viewpoint>' for s in sheets)
        + "</viewpoints>"
        '<active id="-1" />'
        f'<simple-id uuid="{_uuid("window:" + DASHBOARD_NAME)}" />'
        "</window>"
    )
    windows += "".join(
        f'<window class="worksheet" hidden="true" name={quoteattr(s.name)}>{WORKSHEET_CARDS}'
        f'<simple-id uuid="{_uuid("window:" + s.name)}" /></window>'
        for s in sheets
    )
    return (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        '<workbook source-build="0.0.0 (0000.26.1120.1648)" source-platform="mac" version="18.1" '
        'xmlns:user="http://www.tableausoftware.com/xml/user">'
        + MANIFEST
        + "<preferences />"
        "<datasources>" + "".join(_datasource_xml(s) for s in sources.values()) + "</datasources>"
        + ('<mapsources><mapsource name="Tableau" /></mapsources>' if any(s.is_map for s in sheets) else "")
        + "<worksheets>" + "".join(_sheet_xml(s, sources) for s in sheets) + "</worksheets>"
        "<dashboards>" + _dashboard_xml(names) + "</dashboards>"
        f'<windows source-height="30">{windows}</windows>'
        '<_.fcp.ExplainData_AuthorControls.true...explain-data enabled-for-viewer="false" extreme-values-enabled-for-all="false">'
        '<explanation-types><explanation-type enabled="true" type="extreme-values" /></explanation-types>'
        "</_.fcp.ExplainData_AuthorControls.true...explain-data>"
        "</workbook>\n"
    )


def _hyper_value(value, datatype: str):
    if value is None or pd.isna(value):
        return None
    if datatype == "date":
        return dt.date.fromisoformat(str(value)[:10])
    if datatype == "integer":
        return int(value)
    if datatype == "real":
        return float(value)
    return str(value)


def write_hyper_files(tables: dict[str, pd.DataFrame], sources: dict[str, Source], folder: Path) -> dict[str, Path]:
    """Write one Hyper extract per table, as schema "Extract", table "Extract"."""
    try:
        from tableauhyperapi import (
            Connection, CreateMode, HyperProcess, Inserter, Nullability, SqlType, TableDefinition, TableName, Telemetry,
        )
    except ImportError as exc:
        raise RuntimeError(
            'Building the Tableau workbook needs the Hyper API. Install it with: pip install -e ".[tableau]"'
        ) from exc

    sql_types = {"string": SqlType.text, "integer": SqlType.big_int, "real": SqlType.double, "date": SqlType.date}
    paths = {}
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hyper:
        for table, frame in tables.items():
            src = sources[table]
            path = folder / f"{table}.hyper"
            definition = TableDefinition(
                TableName("Extract", "Extract"),
                [
                    TableDefinition.Column(f.name, sql_types[f.datatype](), Nullability.NULLABLE)
                    for f in src.fields.values()
                ],
            )
            with Connection(hyper.endpoint, str(path), CreateMode.CREATE_AND_REPLACE) as connection:
                connection.catalog.create_schema("Extract")
                connection.catalog.create_table(definition)
                with Inserter(connection, definition) as inserter:
                    for record in frame.itertuples(index=False):
                        inserter.add_row(
                            [_hyper_value(value, f.datatype) for value, f in zip(record, src.fields.values())]
                        )
                    inserter.execute()
            paths[table] = path
    return paths


def build_workbook(export_dir: Path, output: Path | None = None) -> Path:
    tables = prepare_tables(export_dir)
    sources = build_sources(tables)
    twb = build_twb(sources, build_sheets())
    output = output or export_dir / WORKBOOK_NAME
    with tempfile.TemporaryDirectory() as tmp:
        hyper_files = write_hyper_files(tables, sources, Path(tmp))
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as package:
            package.writestr(TWB_NAME, twb)
            for table, path in hyper_files.items():
                package.write(path, f"{DATA_DIR}/{table}.hyper")
    return output
