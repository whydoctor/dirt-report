"""Network access for collectors, bundled so tests can swap in saved records."""
from __future__ import annotations

import time

import requests

from . import socrata

HEADERS = {"User-Agent": "DirtReport/1.0 (public-records research project)"}


class Net:
    def __init__(self):
        self.session = requests.Session()

    def socrata(self, dataset: str, params: dict) -> list[dict]:
        return socrata.fetch_all(dataset, params, session=self.session)

    def post_json(self, url: str, body: dict) -> dict:
        return self._retry(lambda: self.session.post(url, json=body, headers=HEADERS, timeout=90)).json()

    def get_bytes(self, url: str) -> bytes:
        return self._retry(lambda: self.session.get(url, headers=HEADERS, timeout=120)).content

    def get_text(self, url: str) -> str:
        return self._retry(lambda: self.session.get(url, headers=HEADERS, timeout=90)).text

    @staticmethod
    def _retry(call, attempts: int = 4):
        last = None
        for i in range(attempts):
            try:
                resp = call()
                if resp.status_code == 200:
                    return resp
                last = f"HTTP {resp.status_code}: {resp.text[:200]}"
                if resp.status_code not in (429, 500, 502, 503, 504):
                    break
            except requests.RequestException as exc:
                last = str(exc)
            time.sleep(5 * (i + 1))
        raise socrata.SourceError(last)
