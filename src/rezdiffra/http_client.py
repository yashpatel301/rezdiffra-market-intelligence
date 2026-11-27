"""HTTP client for official APIs. HTML scraping is intentionally not used."""

from __future__ import annotations

import requests
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from rezdiffra.config import Settings


class ApiError(RuntimeError):
    pass


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, (requests.Timeout, requests.ConnectionError)):
        return True
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        status = exc.response.status_code
        return status == 429 or status >= 500
    return False


class HttpClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "rezdiffra-market-intelligence/0.1 (local public-data monitor)",
                "Accept": "application/json",
            }
        )

    @retry(
        retry=retry_if_exception(_retryable),
        wait=wait_exponential(multiplier=1, min=1, max=20),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    def get_json(self, url: str, params: dict | None = None, *, allow_not_found: bool = False, openfda: bool = False):
        query = dict(params or {})
        if openfda and self.settings.openfda_api_key:
            query["api_key"] = self.settings.openfda_api_key
        try:
            response = self.session.get(url, params=query, timeout=self.settings.request_timeout_seconds)
        except requests.RequestException:
            raise
        if response.status_code == 404 and allow_not_found:
            return None
        if response.status_code == 429 or response.status_code >= 500:
            response.raise_for_status()
        if response.status_code >= 400:
            raise ApiError(f"{response.status_code} from {url}: {response.text[:300]}")
        try:
            return response.json()
        except ValueError as exc:
            raise ApiError(f"Non-JSON response from {url}") from exc
