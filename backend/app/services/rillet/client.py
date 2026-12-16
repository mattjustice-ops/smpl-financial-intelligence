"""Read-only Rillet API client.

Auth is a Bearer API key. A sandbox key (prefix sandbox_) talks only to the
sandbox host. This client never sends POST, PUT, or DELETE.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SANDBOX_BASE = "https://sandbox.api.rillet.com"
PRODUCTION_BASE = "https://api.rillet.com"
API_VERSION = "4"


class RilletError(Exception):
    def __init__(self, status: int, path: str, body: str):
        self.status = status
        self.path = path
        self.body = body
        super().__init__(f"Rillet GET {path} failed ({status})")


def api_base_for_key(api_key: str) -> str:
    if (api_key or "").startswith("sandbox_"):
        return SANDBOX_BASE
    return PRODUCTION_BASE


def load_rillet_api_key() -> str:
    key = os.environ.get("RILLET_API_KEY", "").strip().strip('"').strip("'")
    if not key:
        path = Path(__file__).resolve().parents[3] / "secrets.env"
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.startswith("RILLET_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not key:
        raise ValueError("Rillet is not connected on this server.")
    return key


class RilletClient:
    def __init__(self, api_key: str, base_url: str | None = None, timeout: float = 60):
        key = (api_key or "").strip()
        if not key:
            raise ValueError("Rillet API key is empty")
        self._key = key
        self._base = (base_url or api_base_for_key(key)).rstrip("/")
        self._timeout = timeout

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query = urllib.parse.urlencode(
            {k: v for k, v in (params or {}).items() if v is not None},
            doseq=True,
        )
        url = f"{self._base}{path}"
        if query:
            url = f"{url}?{query}"
        req = urllib.request.Request(
            url,
            method="GET",
            headers={
                "Authorization": f"Bearer {self._key}",
                "Accept": "application/json",
                "X-Rillet-API-Version": API_VERSION,
            },
        )
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                if exc.code == 429 and attempt < 2:
                    wait = float(exc.headers.get("Retry-After") or "1")
                    time.sleep(min(wait, 5))
                    continue
                raise RilletError(exc.code, path, detail[:2000]) from exc
        raise RilletError(429, path, "rate limited")

    def list_all(
        self,
        path: str,
        collection: str,
        params: dict[str, Any] | None = None,
        page_size: int = 100,
    ) -> list[dict[str, Any]]:
        """Follow next_cursor until the page is empty. Page size max is 100."""
        rows: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            query = {**(params or {}), "limit": page_size}
            if cursor:
                query["cursor"] = cursor
            page = self.get(path, query)
            if not isinstance(page, dict):
                break
            batch = [row for row in (page.get(collection) or []) if isinstance(row, dict)]
            rows.extend(batch)
            cursor = str((page.get("pagination") or {}).get("next_cursor") or "").strip() or None
            if not cursor or not batch:
                break
        return rows
