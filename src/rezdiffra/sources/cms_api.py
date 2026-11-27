"""CMS catalog paging."""

from __future__ import annotations

from rezdiffra.http_client import ApiError, HttpClient

CMS_CATALOG_URL = "https://data.cms.gov/data.json"


def fetch_cms_catalog(client: HttpClient) -> dict:
    catalog = client.get_json(CMS_CATALOG_URL)
    if not isinstance(catalog, dict) or "dataset" not in catalog:
        raise ApiError("CMS data.json did not contain a dataset list")
    return catalog


def page_cms(client: HttpClient, api_url: str, filters: dict) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    size = 500
    while True:
        params = {"size": size, "offset": offset, **filters}
        batch = client.get_json(api_url, params=params)
        if not isinstance(batch, list):
            raise ApiError(f"Unexpected CMS response from {api_url}")
        rows.extend(batch)
        if len(batch) < size:
            return rows
        offset += size
        if offset > 50000:
            raise ApiError(f"Stopped paging {api_url} past 50000 rows")
