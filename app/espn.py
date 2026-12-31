"""Public ESPN soccer scoreboard and match-summary client."""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import requests

BASE = os.getenv("ESPN_BASE_URL", "https://site.api.espn.com/apis/site/v2/sports/soccer").rstrip("/")
log = logging.getLogger(__name__)

LEAGUES = {
    "eng.1": "English Premier League",
    "eng.2": "English Championship",
    "esp.1": "La Liga",
    "ita.1": "Serie A",
    "ger.1": "Bundesliga",
    "fra.1": "Ligue 1",
    "uefa.champions": "UEFA Champions League",
    "uefa.europa": "UEFA Europa League",
    "usa.1": "Major League Soccer",
    "ksa.1": "Saudi Pro League",
}


class ESPNError(RuntimeError):
    pass


class ESPNClient:
    def __init__(self, timeout: int = 20):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Protow/1.0",
            "Accept": "application/json",
        })
        self.timeout = timeout
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._match_leagues: dict[str, str] = {}

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{BASE}{path}"
        key = f"{url}?{requests.compat.urlencode(sorted((params or {}).items()))}"
        cached = self._cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
            if response.status_code in (401, 403):
                raise ESPNError(
                    f"ESPN denied this request (HTTP {response.status_code}). "
                    "Check provider availability or configure an alternative provider."
                )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ESPNError("ESPN returned an unexpected JSON shape.")
            self._cache[key] = (time.monotonic() + 300, payload)
            if len(self._cache) > 500:
                now = time.monotonic()
                self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            return payload
        except requests.RequestException as exc:
            log.warning("ESPN request failed for %s (%s)", path, type(exc).__name__)
            raise ESPNError(f"ESPN request failed: {exc}") from exc
        except ValueError as exc:
            raise ESPNError("ESPN returned non-JSON content.") from exc

    def fixtures(self, date_yyyymmdd: str, timezone: str = "UTC") -> dict[str, Any]:
        del timezone
        leagues = []
        for league_id, league_name in LEAGUES.items():
            try:
                payload = self._get(f"/{league_id}/scoreboard", {"dates": date_yyyymmdd, "limit": 100})
            except ESPNError as exc:
                log.warning("Skipping ESPN league %s: %s", league_id, exc)
                continue
            events = payload.get("events", [])
            if not isinstance(events, list):
                continue
            matches = []
            for event in events:
                if not isinstance(event, dict):
                    continue
                competitions = event.get("competitions") or []
                competition = competitions[0] if competitions and isinstance(competitions[0], dict) else {}
                competitors = competition.get("competitors") or []
                home = next((team for team in competitors if team.get("homeAway") == "home"), {})
                away = next((team for team in competitors if team.get("homeAway") == "away"), {})
                status = competition.get("status") or event.get("status") or {}
                status_type = status.get("type") or {}
                matches.append({
                    "match_id": event.get("id"),
                    "league": league_name,
                    "home_team": (home.get("team") or {}).get("displayName"),
                    "away_team": (away.get("team") or {}).get("displayName"),
                    "status": status_type.get("detail") or status_type.get("description"),
                    "finished": bool(status_type.get("completed")),
                    "home_score": home.get("score"),
                    "away_score": away.get("score"),
                })
            if matches:
                leagues.append({"name": league_name, "matches": matches})
                for match in matches:
                    if match.get("match_id"):
                        self._match_leagues[str(match["match_id"])] = league_id
        if not leagues:
            raise ESPNError(
                f"ESPN returned no fixtures for {date_yyyymmdd}. "
                "The date may have no matches or the provider may be unavailable."
            )
        return {"date": date_yyyymmdd, "leagues": leagues}

    def match_details(self, match_id: int | str) -> dict[str, Any]:
        league_id = self._match_leagues.get(str(match_id), "eng.1")
        return self._get(f"/{league_id}/summary", {"event": match_id})
