"""PostgreSQL reads and writes. Raw rows are appended only when the payload changes."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import MetaData, Table

from rezdiffra.config import SCHEMA_PATH, Settings
from rezdiffra.constants import CAVEATS

_TABLES: dict[tuple[int, str], Table] = {}

ANALYTICS_TABLES = (
    "analytics.kpi_market_snapshot",
    "analytics.kpi_usage_trend",
    "analytics.kpi_geography",
    "analytics.kpi_safety_trend",
    "analytics.kpi_safety_terms",
    "analytics.kpi_trials",
    "analytics.kpi_price_trend",
    "analytics.kpi_regulatory",
    "analytics.kpi_freshness",
)


def get_engine(settings: Settings) -> Engine:
    engine = create_engine(
        settings.database_url,
        future=True,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )

    @event.listens_for(engine, "connect")
    def _set_utc(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("SET TIME ZONE 'UTC'")
        cursor.close()

    return engine


def connect_or_exit(engine: Engine):
    try:
        return engine.connect()
    except OperationalError as exc:
        raise SystemExit(
            "Could not connect to PostgreSQL. Start it with `docker compose up -d --wait` "
            f"and check DATABASE_URL. ({exc.__class__.__name__})"
        ) from exc


def assert_ready(engine: Engine) -> None:
    try:
        with engine.connect() as conn:
            ready = conn.execute(text("SELECT to_regclass('meta.etl_runs')")).scalar()
    except OperationalError as exc:
        raise SystemExit(
            "Could not connect to PostgreSQL. Start it with `docker compose up -d --wait` "
            "and check DATABASE_URL."
        ) from exc
    if ready is None:
        raise SystemExit("Database schema is missing. Run `python -m rezdiffra init-db`.")


def init_db(engine: Engine) -> None:
    sql = SCHEMA_PATH.read_text()
    raw = engine.raw_connection()
    try:
        cursor = raw.cursor()
        cursor.execute(sql)
        raw.commit()
        cursor.close()
    finally:
        raw.close()


def get_table(conn, qualified: str) -> Table:
    key = (id(conn.engine), qualified)
    cached = _TABLES.get(key)
    if cached is not None:
        return cached
    schema, name = qualified.split(".", 1)
    table = Table(name, MetaData(), schema=schema, autoload_with=conn)
    _TABLES[key] = table
    return table


def payload_hash(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def chunks(items: list, size: int):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def fetch_all(conn, qualified: str) -> list[dict]:
    table = get_table(conn, qualified)
    rows = conn.execute(select(table)).mappings().all()
    return [dict(row) for row in rows]


def latest_hashes(conn, source_name: str) -> dict[str, str]:
    rows = conn.execute(
        text(
            """
            SELECT DISTINCT ON (record_key) record_key, payload_hash
            FROM raw.records
            WHERE source_name = :source_name
            ORDER BY record_key, retrieved_at DESC
            """
        ),
        {"source_name": source_name},
    )
    return {row.record_key: row.payload_hash for row in rows}


def insert_raw_changes(conn, source_name: str, records: list[dict], retrieved_at: datetime) -> int:
    if not records:
        return 0
    known = latest_hashes(conn, source_name)
    fresh = []
    for record in records:
        digest = payload_hash(record["payload"])
        if known.get(record["record_key"]) == digest:
            continue
        fresh.append(
            {
                "source_name": source_name,
                "record_key": record["record_key"],
                "source_url": record.get("source_url"),
                "data_period": record.get("data_period"),
                "source_published_at": record.get("source_published_at"),
                "retrieved_at": retrieved_at,
                "payload_hash": digest,
                "payload": record["payload"],
            }
        )
    if not fresh:
        return 0
    table = get_table(conn, "raw.records")
    for chunk in chunks(fresh, 200):
        conn.execute(table.insert(), chunk)
    return len(fresh)


def _count_existing(conn, qualified: str, rows: list[dict], conflict_columns: list[str]) -> tuple[int, int]:
    table = get_table(conn, qualified)
    existing = set()
    selected = conn.execute(select(*[table.c[column] for column in conflict_columns]))
    for row in selected:
        existing.add(tuple(row))
    inserted = 0
    updated = 0
    for row in rows:
        key = tuple(row[column] for column in conflict_columns)
        if key in existing:
            updated += 1
        else:
            inserted += 1
    return inserted, updated


def upsert_rows(conn, qualified: str, rows: list[dict], conflict_columns: list[str]) -> tuple[int, int]:
    if not rows:
        return 0, 0
    inserted, updated = _count_existing(conn, qualified, rows, conflict_columns)
    table = get_table(conn, qualified)
    update_columns = [column for column in rows[0] if column not in conflict_columns]
    for chunk in chunks(rows, 150):
        statement = pg_insert(table).values(chunk)
        statement = statement.on_conflict_do_update(
            index_elements=conflict_columns,
            set_={column: statement.excluded[column] for column in update_columns},
        )
        conn.execute(statement)
    return inserted, updated


def start_run(conn, source: str, started_at: datetime) -> int:
    result = conn.execute(
        text(
            """
            INSERT INTO meta.etl_runs (source, started_at, status)
            VALUES (:source, :started_at, 'running')
            RETURNING etl_run_id
            """
        ),
        {"source": source, "started_at": started_at},
    )
    return int(result.scalar_one())


def finish_run(conn, run_id: int, result, completed_at: datetime) -> None:
    conn.execute(
        text(
            """
            UPDATE meta.etl_runs
            SET completed_at = :completed_at,
                records_extracted = :records_extracted,
                records_inserted = :records_inserted,
                records_updated = :records_updated,
                records_rejected = :records_rejected,
                status = :status,
                error_message = :error_message,
                validation_notes = :validation_notes
            WHERE etl_run_id = :etl_run_id
            """
        ),
        {
            "etl_run_id": run_id,
            "completed_at": completed_at,
            "records_extracted": result.records_extracted,
            "records_inserted": result.records_inserted,
            "records_updated": result.records_updated,
            "records_rejected": result.records_rejected,
            "status": result.status,
            "error_message": (result.error_message or None),
            "validation_notes": result.notes(),
        },
    )
    if result.status == "success":
        conn.execute(
            text(
                """
                UPDATE meta.data_sources
                SET last_successful_run = :completed_at,
                    last_schema_check = :completed_at
                WHERE job_name = :source
                """
            ),
            {"completed_at": completed_at, "source": result.source_name},
        )


def replace_rows(conn, qualified: str, rows: list[dict]) -> None:
    if qualified not in ANALYTICS_TABLES and qualified != "meta.metric_caveats":
        raise ValueError(f"Refusing to replace {qualified}")
    conn.execute(text(f"DELETE FROM {qualified}"))
    if not rows:
        return
    table = get_table(conn, qualified)
    for chunk in chunks(rows, 200):
        conn.execute(table.insert(), chunk)


def upsert_caveats(conn) -> None:
    table = get_table(conn, "meta.metric_caveats")
    rows = [
        {"caveat_id": caveat_id, "applies_to": applies_to, "statement": statement}
        for caveat_id, applies_to, statement in CAVEATS
    ]
    statement = pg_insert(table).values(rows)
    statement = statement.on_conflict_do_update(
        index_elements=["caveat_id"],
        set_={
            "applies_to": statement.excluded.applies_to,
            "statement": statement.excluded.statement,
        },
    )
    conn.execute(statement)


def insert_alerts(conn, alerts: list[dict]) -> int:
    if not alerts:
        return 0
    table = get_table(conn, "analytics.alerts")
    statement = pg_insert(table).values(alerts)
    statement = statement.on_conflict_do_nothing(
        index_elements=["alert_type", "subject_key", "previous_value", "current_value"]
    )
    result = conn.execute(statement)
    return result.rowcount or 0


def load_clean_data(conn):
    from rezdiffra.models import CleanData

    runs = conn.execute(
        text(
            """
            SELECT DISTINCT ON (source)
                source, started_at, completed_at, records_extracted, records_inserted,
                records_updated, records_rejected, status, error_message, validation_notes
            FROM meta.etl_runs
            ORDER BY source, started_at DESC
            """
        )
    ).mappings().all()
    return CleanData(
        products=fetch_all(conn, "clean.product"),
        medicare_usage=fetch_all(conn, "clean.medicare_usage"),
        medicare_geography=fetch_all(conn, "clean.medicare_geography"),
        medicaid_usage=fetch_all(conn, "clean.medicaid_usage"),
        adverse_events=fetch_all(conn, "clean.adverse_events"),
        drug_labels=fetch_all(conn, "clean.drug_labels"),
        regulatory_events=fetch_all(conn, "clean.regulatory_events"),
        trials=fetch_all(conn, "clean.clinical_trials"),
        pricing=fetch_all(conn, "clean.pricing"),
        sources=fetch_all(conn, "meta.data_sources"),
        runs=[dict(row) for row in runs],
    )


def labeler_codes_from_products(conn) -> list[str]:
    rows = conn.execute(text("SELECT DISTINCT left(ndc11, 5) AS labeler FROM clean.product ORDER BY 1"))
    return [row.labeler for row in rows if row.labeler]
