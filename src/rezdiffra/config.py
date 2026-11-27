"""Runtime settings loaded from the environment and an optional .env file."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = PROJECT_ROOT / "sql" / "001_schema.sql"


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    database_url: str = "postgresql+psycopg2://rezdiffra:rezdiffra@localhost:54329/rezdiffra"
    openfda_api_key: str | None = None
    brand_name: str = "REZDIFFRA"
    generic_name: str = "resmetirom"
    application_number: str = "NDA217785"
    bootstrap_set_id: str = "e67ea09f-a840-439c-86c8-f98585f978b2"
    bootstrap_labeler_codes: tuple[str, ...] = ("82576",)
    expected_strengths_mg: tuple[int, ...] = (60, 80, 100)
    approval_year: int = 2024
    request_timeout_seconds: int = 90
    pricing_csv: Path = PROJECT_ROOT / "data" / "pricing" / "wac_observations.csv"
    export_dir: Path = PROJECT_ROOT / "exports"

    @classmethod
    def load(cls) -> Settings:
        load_dotenv(PROJECT_ROOT / ".env")
        values: dict = {}
        if os.getenv("DATABASE_URL"):
            values["database_url"] = os.environ["DATABASE_URL"]
        if os.getenv("OPENFDA_API_KEY"):
            values["openfda_api_key"] = os.environ["OPENFDA_API_KEY"]
        if os.getenv("PRICING_CSV"):
            values["pricing_csv"] = Path(os.environ["PRICING_CSV"])
        if os.getenv("EXPORT_DIR"):
            values["export_dir"] = Path(os.environ["EXPORT_DIR"])
        return cls(**values)

    def matches_product(self, brand: str | None, generic: str | None) -> bool:
        brand_text = (brand or "").casefold()
        generic_text = (generic or "").casefold()
        return brand_text == self.brand_name.casefold() or generic_text == self.generic_name.casefold()
