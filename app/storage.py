"""Small SQLite store for normalized, completed matches."""
from __future__ import annotations

import os
import json
import sqlite3
from pathlib import Path
from typing import Any


def database_path() -> Path:
    project_root = Path(__file__).resolve().parent.parent
    configured_path = os.getenv("FOOTBALL_DB_PATH")
    path = Path(configured_path) if configured_path else project_root / "data" / "football.sqlite3"
    if not path.is_absolute():
        path = project_root / path
    return path


def _connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS matches (
        match_id TEXT PRIMARY KEY, date TEXT NOT NULL, league TEXT,
        home_team TEXT NOT NULL, away_team TEXT NOT NULL,
        home_goals REAL NOT NULL, away_goals REAL NOT NULL,
        home_xg REAL, away_xg REAL, statistics TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(matches)")}
    if "statistics" not in columns:
        db.execute("ALTER TABLE matches ADD COLUMN statistics TEXT NOT NULL DEFAULT '{}'")
    return db


def save_match(match: dict[str, Any]) -> dict[str, Any]:
    with _connect() as db:
        db.execute("""INSERT INTO matches
            (match_id,date,league,home_team,away_team,home_goals,away_goals,home_xg,away_xg,statistics)
            VALUES (:match_id,:date,:league,:home_team,:away_team,:home_goals,:away_goals,:home_xg,:away_xg,:statistics)
            ON CONFLICT(match_id) DO UPDATE SET date=excluded.date, league=excluded.league,
            home_team=excluded.home_team, away_team=excluded.away_team,
            home_goals=excluded.home_goals, away_goals=excluded.away_goals,
            home_xg=excluded.home_xg, away_xg=excluded.away_xg,
            statistics=excluded.statistics, updated_at=CURRENT_TIMESTAMP""",
            {**match, "statistics": json.dumps(match.get("statistics") or {}, ensure_ascii=False)})
        result = dict(db.execute("SELECT * FROM matches WHERE match_id=?", (str(match["match_id"]),)).fetchone())
        result["statistics"] = json.loads(result["statistics"])
        return result


def list_matches(limit: int = 500) -> list[dict[str, Any]]:
    with _connect() as db:
        rows = db.execute("SELECT * FROM matches ORDER BY date DESC, updated_at DESC LIMIT ?", (limit,)).fetchall()
    result = [dict(row) for row in rows]
    for row in result:
        row["statistics"] = json.loads(row["statistics"] or "{}")
    return result


def count_matches() -> int:
    with _connect() as db:
        return int(db.execute("SELECT COUNT(*) FROM matches").fetchone()[0])


def get_match(match_id: str) -> dict[str, Any] | None:
    with _connect() as db:
        row = db.execute("SELECT * FROM matches WHERE match_id=?", (str(match_id),)).fetchone()
    if not row:
        return None
    result = dict(row)
    result["statistics"] = json.loads(result["statistics"] or "{}")
    return result
