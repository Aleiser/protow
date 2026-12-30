"""Baseline team form and Poisson predictions."""
from __future__ import annotations
import math
import polars as pl

MATCH_SCHEMA = {
    "date": pl.Utf8, "home_team": pl.Utf8, "away_team": pl.Utf8,
    "home_goals": pl.Float64, "away_goals": pl.Float64,
    "home_xg": pl.Float64, "away_xg": pl.Float64,
}

def team_last_n(matches: list[dict], team: str, n: int = 5) -> dict:
    matches = [m for m in matches if "friendly" not in str(m.get("league") or "").casefold()]
    if not matches:
        return {"team": team, "matches": 0, "avg_xg": None, "avg_xga": None,
                "avg_goals": None, "avg_conceded": None, "btts_rate": None,
                "over_2_5_rate": None}
    # Database rows include identifiers and metadata; analytics needs only these columns.
    df = pl.DataFrame([{key: row.get(key) for key in MATCH_SCHEMA} for row in matches], schema=MATCH_SCHEMA)
    home = df.filter(pl.col("home_team") == team).select(
        pl.col("date"), pl.col("home_xg").alias("xg"),
        pl.col("away_xg").alias("xga"), pl.col("home_goals").alias("goals"),
        pl.col("away_goals").alias("conceded"))
    away = df.filter(pl.col("away_team") == team).select(
        pl.col("date"), pl.col("away_xg").alias("xg"),
        pl.col("home_xg").alias("xga"), pl.col("away_goals").alias("goals"),
        pl.col("home_goals").alias("conceded"))
    combined = pl.concat([home, away]).sort("date", descending=True).head(n)
    if combined.height == 0:
        return {"team": team, "matches": 0, "avg_xg": None, "avg_xga": None,
                "avg_goals": None, "avg_conceded": None, "btts_rate": None,
                "over_2_5_rate": None}
    btts = ((pl.col("goals") > 0) & (pl.col("conceded") > 0)).mean()
    over = ((pl.col("goals") + pl.col("conceded")) > 2).mean()
    return {
        "team": team, "matches": combined.height,
        "avg_xg": combined["xg"].mean(), "avg_xga": combined["xga"].mean(),
        "avg_goals": combined["goals"].mean(), "avg_conceded": combined["conceded"].mean(),
        "btts_rate": combined.select(btts).item(), "over_2_5_rate": combined.select(over).item()
    }


def predict_from_last_five(home_games: list[dict], away_games: list[dict]) -> dict:
    """Build a transparent goals-based baseline from live last-five records."""
    home_games = home_games[:5]
    away_games = away_games[:5]
    if not home_games or not away_games:
        raise ValueError("Both teams need at least one completed match in their last five.")
    home_goals_for = sum(int(game["goals_for"]) for game in home_games) / len(home_games)
    home_goals_against = sum(int(game["goals_against"]) for game in home_games) / len(home_games)
    away_goals_for = sum(int(game["goals_for"]) for game in away_games) / len(away_games)
    away_goals_against = sum(int(game["goals_against"]) for game in away_games) / len(away_games)

    home_lambda = (home_goals_for + away_goals_against) / 2
    away_lambda = (away_goals_for + home_goals_against) / 2
    result = predict(home_lambda, away_lambda)
    return {
        **result,
        "home_goals_for": round(home_goals_for, 2),
        "home_goals_against": round(home_goals_against, 2),
        "away_goals_for": round(away_goals_for, 2),
        "away_goals_against": round(away_goals_against, 2),
        "home_games": len(home_games),
        "away_games": len(away_games),
        "mode": "goals_proxy",
    }

def _poisson(lam: float, k: int) -> float:
    return math.exp(-lam) * (lam ** k) / math.factorial(k)

def predict(home_xg: float, away_xg: float, max_goals: int = 8) -> dict:
    # Clamp only to keep the numerical baseline stable.
    lh, la = max(0.05, min(float(home_xg), 5.0)), max(0.05, min(float(away_xg), 5.0))
    scores = [(h, a, _poisson(lh, h) * _poisson(la, a))
              for h in range(max_goals + 1) for a in range(max_goals + 1)]
    home = sum(p for h, a, p in scores if h > a)
    draw = sum(p for h, a, p in scores if h == a)
    away = sum(p for h, a, p in scores if h < a)
    over25 = sum(p for h, a, p in scores if h + a >= 3)
    btts = sum(p for h, a, p in scores if h > 0 and a > 0)
    over15 = sum(p for h, a, p in scores if h + a >= 2)
    over35 = sum(p for h, a, p in scores if h + a >= 4)
    best = max(scores, key=lambda x: x[2])
    return {
        "expected_home_goals": round(lh, 2), "expected_away_goals": round(la, 2),
        "most_likely_score": f"{best[0]}-{best[1]}",
        "home_win": round(home, 4), "draw": round(draw, 4), "away_win": round(away, 4),
        "over_1_5": round(over15, 4), "under_1_5": round(1 - over15, 4),
        "over_2_5": round(over25, 4), "under_2_5": round(1 - over25, 4),
        "over_3_5": round(over35, 4), "under_3_5": round(1 - over35, 4),
        "btts": round(btts, 4), "btts_no": round(1 - btts, 4),
    }


def fair_decimal_odds(probability: float) -> float:
    probability = max(min(float(probability), 0.9999), 0.0001)
    return round(1 / probability, 2)


def rank_betting_lines(result: dict, home_team: str, away_team: str) -> list[dict]:
    """Rank model markets by probability for a compact betting shortlist."""
    markets = [
        (f"{home_team} win or draw", result["home_win"] + result["draw"]),
        (f"{away_team} win or draw", result["away_win"] + result["draw"]),
        ("Under 3.5 goals", result["under_3_5"]),
        ("Under 2.5 goals", result["under_2_5"]),
        ("Over 1.5 goals", result["over_1_5"]),
        ("BTTS - Yes", result["btts"]),
        (f"{home_team} win", result["home_win"]),
        (f"{away_team} win", result["away_win"]),
        ("Draw", result["draw"]),
        ("Over 2.5 goals", result["over_2_5"]),
        ("BTTS - No", result["btts_no"]),
        ("Over 3.5 goals", result["over_3_5"]),
    ]
    ranked = [
        {
            "Market": name,
            "Model probability": probability,
        }
        for name, probability in markets
    ]
    return sorted(ranked, key=lambda row: row["Model probability"], reverse=True)
