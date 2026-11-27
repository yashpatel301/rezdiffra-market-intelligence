"""Shared extract helpers."""

from __future__ import annotations

import re
from datetime import date


def join_sections(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, list):
        parts = [join_sections(item) for item in value]
        text = "\n\n".join(part for part in parts if part)
        return text or None
    text = str(value).strip()
    return text or None


def require_columns(rows: list[dict], columns: list[str], source: str) -> None:
    if not rows:
        return
    missing = [column for column in columns if column not in rows[0]]
    if missing:
        from rezdiffra.http_client import ApiError

        raise ApiError(f"{source} schema changed. Missing columns: {', '.join(missing)}")


def title_date(title: str) -> date:
    match = re.search(r"(\d{4}-\d{2}-\d{2})\s*$", (title or "").strip())
    if not match:
        return date.min
    return date.fromisoformat(match.group(1))


def dataset_api_url(dataset: dict) -> str:
    from rezdiffra.http_client import ApiError

    identifier = dataset.get("identifier") or ""
    suffix = "/data-viewer"
    if identifier.endswith(suffix):
        return identifier[: -len(suffix)] + "/data"
    for distribution in dataset.get("distribution") or []:
        if not isinstance(distribution, dict):
            continue
        for key in ("accessURL", "downloadURL"):
            url = distribution.get(key) or ""
            if "/data-api/v1/dataset/" in url and url.rstrip("/").endswith("/data"):
                return url
    raise ApiError(f"No CMS data API URL for {dataset.get('title')}")


def select_datasets(catalog: dict, prefix: str, *, exclude: str | None = None, min_year: int | None = None) -> list[dict]:
    found = []
    for dataset in catalog.get("dataset") or []:
        title = dataset.get("title") or ""
        if not title.startswith(prefix):
            continue
        if exclude and exclude in title:
            continue
        stamped = title_date(title)
        if min_year is not None and stamped != date.min and stamped.year < min_year:
            continue
        found.append(dataset)
    found.sort(key=lambda item: title_date(item.get("title") or ""))
    return found


def dedupe(rows: list[dict], keys: list[str]) -> tuple[list[dict], int]:
    kept: dict[tuple, dict] = {}
    duplicates = 0
    for row in rows:
        key = tuple(row.get(column) for column in keys)
        if key in kept:
            duplicates += 1
        kept[key] = row
    return list(kept.values()), duplicates
