from datetime import date as date_type
from pydantic import BaseModel, ConfigDict, Field
from fastapi import FastAPI, HTTPException, Query
import os
from app.espn import ESPNClient, ESPNError
from app.fotmob import FotMobClient, FotMobError
from app.providers import MatchDataProvider
from app.normalization import extract_fixtures, extract_last_five, extract_match_statistics, extract_xg
from app.analytics import predict
from app.storage import count_matches, get_match, list_matches, save_match

app = FastAPI(title="Protow API", version="1.0.0", description="Fixture discovery, match storage, team form, and baseline goal models.")
provider_name = os.getenv("MATCH_PROVIDER", "espn").strip().lower()
client: MatchDataProvider = FotMobClient() if provider_name == "fotmob" else ESPNClient()

class MatchInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    match_id: str = Field(min_length=1, max_length=100)
    date: date_type
    league: str | None = Field(default=None, max_length=200)
    home_team: str = Field(min_length=1, max_length=200)
    away_team: str = Field(min_length=1, max_length=200)
    home_goals: int = Field(ge=0, le=30)
    away_goals: int = Field(ge=0, le=30)
    home_xg: float | None = Field(default=None, ge=0, le=20)
    away_xg: float | None = Field(default=None, ge=0, le=20)
    statistics: dict = Field(default_factory=dict)

@app.get("/")
def root():
    return {"name": "Protow", "status": "ready", "docs": "/docs"}

@app.get("/health")
def health():
    return {"status": "ok", "stored_matches": count_matches()}

@app.get("/fixtures")
def fixtures(date: str = Query(..., pattern=r"^\d{8}$", description="YYYYMMDD")):
    try:
        date_type.fromisoformat(f"{date[:4]}-{date[4:6]}-{date[6:8]}")
    except ValueError:
        raise HTTPException(status_code=422, detail="Date must be a valid calendar date in YYYYMMDD format.")
    try:
        raw = client.fixtures(date, timezone="America/Denver")
        upstream_date = raw.get("date") if isinstance(raw, dict) else None
        if upstream_date and str(upstream_date) != date:
            mismatch = f"The fixture provider returned fixtures for {upstream_date}, requested {date}."
            raise FotMobError(mismatch) if provider_name == "fotmob" else ESPNError(mismatch)
        return {"date": date, "matches": extract_fixtures(raw), "source": provider_name}
    except (FotMobError, ESPNError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))

@app.get("/match/{match_id}")
def match(match_id: int):
    try:
        raw = client.match_details(match_id)
        stored = get_match(str(match_id))
        return {"match_id": match_id, "xg": extract_xg(raw),
                "statistics": extract_match_statistics(raw),
                "last_five": extract_last_five(raw), "stored": stored}
    except (FotMobError, ESPNError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))

@app.get("/predict")
def prediction(home_xg: float = Query(..., gt=0, le=5),
               away_xg: float = Query(..., gt=0, le=5)):
    return predict(home_xg, away_xg)

@app.get("/matches")
def matches(limit: int = Query(100, ge=1, le=1000)):
    rows = list_matches(limit)
    return {"matches": rows, "count": len(rows)}

@app.post("/matches", status_code=201)
def create_match(match: MatchInput):
    if match.home_team.casefold() == match.away_team.casefold():
        raise HTTPException(status_code=422, detail="Home and away teams must be different.")
    return save_match(match.model_dump(mode="json"))

@app.get("/teams/{team}/form")
def team_form(team: str, n: int = Query(5, ge=1, le=30)):
    from app.analytics import team_last_n
    rows = list_matches(1000)
    return team_last_n(rows, team, n)
