import pandas as pd

from rezdiffra.export import add_geo_iso, build_looker_cards


def test_geo_iso_handles_unpadded_fips_and_national_row():
    frame = pd.DataFrame({"geo_level": ["National", "State", "State"], "geo_code": [None, "1", "06"]})
    assert add_geo_iso(frame)["geo_iso"].tolist() == ["", "US-AL", "US-CA"]


def test_looker_cards_keep_missing_values_blank_and_carry_periods():
    snapshot = pd.DataFrame(
        [
            {"metric_key": "latest_medicare_claims", "value_numeric": 93714.0, "value_text": None, "data_period": "2026 (Q1-Q2)"},
            {"metric_key": "yoy_medicare_beneficiaries", "value_numeric": None, "value_text": "Not comparable", "data_period": "2026 (Q1-Q2)"},
        ]
    )
    cards = build_looker_cards(snapshot)
    assert len(cards) == 1
    row = cards.iloc[0]
    assert row["latest_medicare_claims"] == 93714.0
    assert row["latest_medicare_claims_period"] == "2026 (Q1-Q2)"
    assert pd.isna(row["yoy_medicare_beneficiaries"])
    assert row["yoy_medicare_beneficiaries_text"] == "Not comparable"


def test_tableau_workbook_packages_hyper_extracts_for_every_sheet(tmp_path):
    import zipfile
    import xml.etree.ElementTree as ET
    from pathlib import Path

    import pytest

    hyperapi = pytest.importorskip("tableauhyperapi")
    from rezdiffra.tableau import build_workbook

    exports = Path(__file__).resolve().parents[1] / "exports"
    if not (exports / "kpi_market_snapshot.csv").exists():
        pytest.skip("no exports yet")
    path = build_workbook(exports, tmp_path / "overview.twbx")
    with zipfile.ZipFile(path) as package:
        root = ET.fromstring(package.read("rezdiffra_overview.twb"))
        names = package.namelist()
        package.extract("Data/Rezdiffra/state_claims.hyper", tmp_path)
    sheets = {ws.get("name") for ws in root.iter("worksheet")}
    zones = {z.get("name") for z in root.iter("zone") if z.get("name")}
    assert zones == sheets
    for ds in root.find("datasources"):
        connection = ds.find(".//named-connection/connection")
        assert connection.get("class") == "hyper"
        assert connection.get("dbname") in names

    with hyperapi.HyperProcess(hyperapi.Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hyper:
        with hyperapi.Connection(hyper.endpoint, str(tmp_path / "Data/Rezdiffra/state_claims.hyper")) as conn:
            table = hyperapi.TableName("Extract", "Extract")
            columns = {str(c.name).strip('"'): str(c.type) for c in conn.catalog.get_table_definition(table).columns}
            assert columns["claims"] == "BIG_INT"
            assert columns["state"] == "TEXT"
            assert conn.execute_scalar_query(f"SELECT COUNT(*) FROM {table}") > 0
