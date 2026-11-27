"""Records passed between extractors, the database, and the KPI builder."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class SourceResult:
    source_name: str
    status: str
    records_extracted: int = 0
    records_inserted: int = 0
    records_updated: int = 0
    records_rejected: int = 0
    raw_snapshots: int = 0
    warnings: list[str] = field(default_factory=list)
    error_message: str | None = None
    labeler_codes: list[str] = field(default_factory=list)

    def notes(self) -> str | None:
        parts = []
        if self.raw_snapshots:
            parts.append(f"raw_snapshots={self.raw_snapshots}")
        parts.extend(self.warnings)
        if not parts:
            return None
        return " ".join(parts)[:4000]


@dataclass
class CleanData:
    products: list[dict] = field(default_factory=list)
    medicare_usage: list[dict] = field(default_factory=list)
    medicare_geography: list[dict] = field(default_factory=list)
    medicaid_usage: list[dict] = field(default_factory=list)
    adverse_events: list[dict] = field(default_factory=list)
    drug_labels: list[dict] = field(default_factory=list)
    regulatory_events: list[dict] = field(default_factory=list)
    trials: list[dict] = field(default_factory=list)
    pricing: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    runs: list[dict] = field(default_factory=list)


@dataclass
class JobContext:
    settings: object
    client: object
    engine: object
    cms_catalog: dict | None = None
    labeler_codes: list[str] = field(default_factory=list)
    labeler_source: str = "missing"
    started_at: datetime | None = None
