"""Best-effort FotMob client. Uses unofficial web endpoints; no auth bypass."""
from __future__ import annotations
import logging
import os
import time
from typing import Any
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE = os.getenv("FOTMOB_BASE_URL", "https://www.fotmob.com").rstrip("/")
log = logging.getLogger(__name__)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Protow/0.1)",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.fotmob.com/",
}

class FotMobError(RuntimeError):
    pass

class FotMobClient:
    def __init__(self, timeout: int = 20):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        # Retry only transient overload/server responses. 401/403 are never retried.
        retry = Retry(total=2, connect=2, read=0, status=2, backoff_factor=0.4,
                      status_forcelist=(429, 500, 502, 503, 504),
                      allowed_methods=frozenset({"GET"}), respect_retry_after_header=True)
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.timeout = timeout
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{BASE}{path}"
        key = f"{url}?{requests.compat.urlencode(sorted(params.items()))}"
        cached = self._cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
            if response.status_code in (401, 403):
                raise FotMobError(
                    f"FotMob denied this request (HTTP {response.status_code}). "
                    "Do not try to bypass access controls; switch to a supported provider."
                )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, (dict, list)):
                raise FotMobError("FotMob returned an unexpected JSON shape.")
            self._cache[key] = (time.monotonic() + (60 if path.endswith("/matches") else 300), payload)
            if len(self._cache) > 500:
                now = time.monotonic()
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            return payload
        except requests.RequestException as exc:
            log.warning("FotMob request failed for %s (%s)", path, type(exc).__name__)
            raise FotMobError(f"FotMob request failed: {exc}") from exc
        except ValueError as exc:
            raise FotMobError("FotMob returned non-JSON content.") from exc

    def fixtures(self, date_yyyymmdd: str, timezone: str = "America/Denver") -> dict[str, Any]:
        return self._get("/api/data/matches", {"date": date_yyyymmdd, "timezone": timezone})

    def match_details(self, match_id: int | str) -> dict[str, Any]:
        return self._get("/api/data/matchDetails", {"matchId": match_id})
