"""Small, polite client for data.texas.gov (a Socrata open-data portal)."""
from __future__ import annotations

import os
import time

import requests

from . import settings

PAGE_SIZE = 50000
TIMEOUT = 90
RETRIES = 4


class SourceError(RuntimeError):
    """Raised when a data source cannot be read."""


def fetch_all(dataset: str, params: dict, page_size: int = PAGE_SIZE, session=None) -> list[dict]:
    """Fetch every row of a SoQL query, page by page.

    `params` are SoQL parameters such as {"$select": ..., "$where": ..., "$order": ...}.
    A stable $order is required for paging; callers always pass one.
    An optional free app token (env SOCRATA_APP_TOKEN) raises rate limits.
    """
    url = f"{settings.SOCRATA_DOMAIN}/resource/{dataset}.json"
    headers = {"User-Agent": "DirtReport/1.0 (public-records research project)"}
    token = os.environ.get("SOCRATA_APP_TOKEN")
    if token:
        headers["X-App-Token"] = token
    http = session or requests.Session()

    rows: list[dict] = []
    offset = 0
    while True:
        page_params = dict(params, **{"$limit": page_size, "$offset": offset})
        page = _get_with_retry(http, url, page_params, headers)
        rows.extend(page)
        if len(page) < page_size:
            return rows
        offset += page_size
        time.sleep(1)  # be gentle with the public server


def _get_with_retry(http, url, params, headers) -> list[dict]:
    last_error = None
    for attempt in range(RETRIES):
        try:
            resp = http.get(url, params=params, headers=headers, timeout=TIMEOUT)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    return data
                raise SourceError(f"Unexpected response shape: {str(data)[:300]}")
            if resp.status_code in (429, 500, 502, 503, 504):
                last_error = f"HTTP {resp.status_code}"
            else:
                raise SourceError(f"HTTP {resp.status_code}: {resp.text[:300]}")
        except requests.RequestException as exc:
            last_error = str(exc)
        time.sleep(5 * (attempt + 1))
    raise SourceError(f"Gave up after {RETRIES} attempts: {last_error}")


def quote_list(values) -> str:
    """Build a SoQL IN-list: ('A','B')."""
    return "(" + ",".join("'" + str(v).replace("'", "''") + "'" for v in values) + ")"
