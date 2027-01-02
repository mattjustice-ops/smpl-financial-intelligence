"""Read-only Tabs API client.

Auth is the API key in the Authorization header. Tabs uses one address for
sandbox and production; the key decides which company is read. This client
never sends POST, PUT, PATCH, or DELETE.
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

DEFAULT_BASE = "https://integrators.prod.api.tabsplatform.com"


class TabsError(Exception):
    def __init__(self, status: int, path: str, body: str):
        self.status = status
        self.path = path
        self.body = body
        super().__init__(f"Tabs GET {path} failed ({status})")


def load_tabs_api_key() -> str:
    key = os.environ.get("TABS_API_KEY", "").strip().strip('"').strip("'")
    if not key:
        path = Path(__file__).resolve().parents[3] / "secrets.env"
        if path.is_file():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                name, found, value = line.partition("=")
                if found and name.strip().upper() == "TABS_API_KEY":
                    key = value.strip().strip('"').strip("'")
                    break
    if not key:
        raise ValueError("Tabs is not connected on this server.")
    return key


class TabsClient:
    def __init__(self, api_key: str, base_url: str = DEFAULT_BASE, timeout: float = 60):
        key = (api_key or "").strip()
        if not key:
            raise ValueError("Tabs API key is empty")
        self._key = key
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """One request. Returns the payload inside Tabs' envelope."""
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f"{self._base}{path}" + (f"?{query}" if query else "")
        req = urllib.request.Request(
            url,
            method="GET",
            headers={"Authorization": self._key, "Accept": "application/json", "User-Agent": "smpl-tabs/1"},
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8") or "{}")
                if not isinstance(body, dict) or body.get("success") is False:
                    raise TabsError(502, path, "Tabs did not return the data")
                payload = body.get("payload")
                return payload if isinstance(payload, dict) else {}
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                if exc.code in {429, 503} and attempt < 3:
                    time.sleep(min(float(exc.headers.get("Retry-After") or attempt + 1), 5))
                    continue
                raise TabsError(exc.code, path, detail[:2000]) from exc
        raise TabsError(429, path, "rate limited")

    def list_all(self, path: str, params: dict[str, Any] | None = None, page_size: int = 100) -> list[dict[str, Any]]:
        """Every page of a list. Stops with an error when Tabs returns fewer rows than it says it has."""
        rows: list[dict[str, Any]] = []
        page = 1
        while True:
            payload = self.get(path, {**(params or {}), "page": page, "limit": page_size})
            batch = [row for row in (payload.get("data") or []) if isinstance(row, dict)]
            rows.extend(batch)
            total = int(payload.get("totalItems") or 0)
            if len(rows) >= total:
                return rows
            if not batch:
                raise TabsError(502, path, f"Tabs returned {len(rows)} of {total} rows")
            page += 1

    def list_cursor(self, path: str, params: dict[str, Any] | None = None, page_size: int = 250) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            payload = self.get(path, {**(params or {}), "limit": page_size, "cursor": cursor})
            batch = [row for row in (payload.get("data") or []) if isinstance(row, dict)]
            rows.extend(batch)
            cursor = str(payload.get("nextCursor") or "").strip() or None
            if not cursor or not batch:
                return rows
