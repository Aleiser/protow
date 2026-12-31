# Protow

A local football research dashboard built with FastAPI, Streamlit, Polars, and SQLite. It discovers fixtures from ESPN or FotMob, stores completed match results and any returned statistics, summarizes recent team form, and exposes an independent Poisson goal model.

## Features

- Date-based fixture discovery across leagues included in FotMob's daily feed, with league filtering in the dashboard.
- Match-detail retrieval with best-effort xG and source-labeled statistics. Unavailable values stay missing.
- SQLite persistence for completed scores, xG, and source statistics. Existing database files are upgraded when the app starts.
- Last 5 or last 10 non-friendly match form: goals for/against, xG/xGA, BTTS, and over 2.5 rates where source data exists.
- Poisson scoreline, 1X2, over 2.5, and BTTS probabilities.
- Future-fixture predictions from each team's ESPN last-five match history, with source-xG blending when saved match data provides it.
- Future-fixture prediction cards show projected home/away xG and each team's own xGA (average conceded xG). ESPN goals-only mode labels projected values as goals and uses average goals conceded for each team's xGA proxy.
- Upcoming fixtures show a compact last-five history for both teams, team-named xG/xGA projections, a predicted score, and a model-supported betting shortlist with only market and model probability. This is informational only and is not betting advice or a guarantee.
- A provider protocol seam in `app/providers.py` for adding a permitted data source.
- Bounded retries for transient FotMob responses and short in-memory response caching. Access denials are surfaced without retries or circumvention.

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` for the API. In another terminal, from this folder:

```powershell
streamlit run dashboard.py
```

Without `FOOTBALL_API_URL`, the dashboard calls the local provider and SQLite modules directly, so it can run as a single Streamlit app. Configure `FOOTBALL_API_URL=http://127.0.0.1:8000` to use the separate FastAPI process instead. Set `FOOTBALL_DB_PATH` to change the SQLite file location. Copy `.env.example` to `.env` as a reference; environment variables must be loaded by your shell or process manager.

## Streamlit Community Cloud

1. Create a GitHub repository and publish this `pro` folder as the repository root.
2. In Streamlit Community Cloud, select the repository and set the main file to `dashboard.py`.
3. No FastAPI URL is required: when `FOOTBALL_API_URL` is unset, the dashboard uses the provider modules and an ephemeral SQLite database directly.

The Cloud service cannot reach a FastAPI server running only on your local computer. An external FastAPI deployment can be selected with the `FOOTBALL_API_URL` application secret.

## API overview

- `GET /fixtures?date=YYYYMMDD` — daily fixture listing. Invalid calendar dates are rejected and an upstream date mismatch is treated as an error.
- `GET /match/{match_id}` — xG and labeled statistics when match details are available.
- `POST /matches` — save/update a completed match (score required; xG and statistics optional).
- `GET /matches?limit=100` — inspect saved records.
- `GET /teams/{team}/form?n=5` — recent non-friendly form.
- `GET /predict?home_xg=1.5&away_xg=1.0` — independent Poisson baseline.
- `GET /health` — API and local record count.

## Data and model limits

ESPN's public scoreboard API is the default provider and does not require an API key. Coverage includes the configured leagues: English Premier League and Championship, La Liga, Serie A, Bundesliga, Ligue 1, UEFA Champions League and Europa League, Major League Soccer, and Saudi Pro League. Set `MATCH_PROVIDER=fotmob` to use the FotMob feed, which may provide additional leagues including the Egyptian Premier League, though FotMob may deny access depending on network and deployment restrictions. A 401/403 is reported as unavailable; neither client bypasses access controls. FotMob's endpoint is unofficial and may change.

Statistics such as corners, cards, and first-half values are retained by source label in saved match details when FotMob provides them; the app does not infer missing values. The form summary currently computes goals, xG/xGA, BTTS, and over 2.5 rates. Friendlies are excluded based on the stored competition name. More precise competition-type filtering requires reliable source metadata.

The Poisson model assumes independent goal counts and is a baseline only. It is not trained or calibrated on this database, does not produce market odds, and is not a betting guarantee. Backtesting and calibration require a sufficiently complete, time-stamped dataset.
