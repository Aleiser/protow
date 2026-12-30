"""Streamlit dashboard for fixtures, stored match data, and baseline probabilities."""
from __future__ import annotations

import datetime as dt
import os
from urllib.parse import unquote

import requests
import streamlit as st

from app.analytics import (
    predict,
    predict_from_last_five,
    rank_betting_lines,
    team_last_n,
)
from app.espn import ESPNClient, ESPNError
from app.fotmob import FotMobClient, FotMobError
from app.normalization import extract_fixtures, extract_last_five, extract_match_statistics, extract_xg
from app.storage import count_matches, get_match, list_matches, save_match

API = os.getenv("FOOTBALL_API_URL", "").rstrip("/")
st.set_page_config(
    page_title="Protow Football Intelligence",
    page_icon=":material/sports_soccer:",
    layout="wide",
)
st.title("Protow Football Intelligence")
st.caption("Evidence-led fixture research · recent form · Poisson probability baselines")

@st.cache_resource
def get_provider():
    provider_name = os.getenv("MATCH_PROVIDER", "espn").strip().lower()
    return FotMobClient() if provider_name == "fotmob" else ESPNClient()

def api(method: str, path: str, **kwargs):
    if not API:
        try:
            if method == "GET" and path == "/health":
                return {"status": "ok", "stored_matches": count_matches()}
            if method == "GET" and path == "/fixtures":
                date = kwargs["params"]["date"]
                raw = get_provider().fixtures(date, timezone="America/Denver")
                source = "fotmob" if os.getenv("MATCH_PROVIDER", "espn").strip().lower() == "fotmob" else "espn"
                return {"date": date, "matches": extract_fixtures(raw), "source": source}
            if method == "GET" and path.startswith("/match/"):
                match_id = int(path.rsplit("/", 1)[1])
                raw = get_provider().match_details(match_id)
                return {
                    "match_id": match_id,
                    "xg": extract_xg(raw),
                    "statistics": extract_match_statistics(raw),
                    "last_five": extract_last_five(raw),
                    "stored": get_match(str(match_id)),
                }
            if method == "GET" and path == "/predict":
                params = kwargs["params"]
                return predict(float(params["home_xg"]), float(params["away_xg"]))
            if method == "GET" and path == "/matches":
                limit = kwargs["params"].get("limit", 500)
                rows = list_matches(limit)
                return {"matches": rows, "count": len(rows)}
            if method == "POST" and path == "/matches":
                match = kwargs["json"]
                if match["home_team"].casefold() == match["away_team"].casefold():
                    raise requests.RequestException("Home and away teams must be different.")
                return save_match(match)
            if method == "GET" and path.startswith("/teams/") and path.endswith("/form"):
                team = unquote(path.split("/")[2])
                n = kwargs["params"].get("n", 5)
                return team_last_n(list_matches(1000), team, n)
        except (FotMobError, ESPNError) as exc:
            raise requests.RequestException(str(exc)) from exc
        raise requests.RequestException(f"Unsupported local API request: {method} {path}")

    response = requests.request(method, f"{API}{path}", timeout=30, **kwargs)
    response.raise_for_status()
    return response.json()

try:
    health = api("GET", "/health")
    st.caption(f"API connected · {health['stored_matches']} matches in local research database")
except requests.RequestException as exc:
    st.error(f"API unavailable at {API}. Start the FastAPI server. Details: {exc}")

st.header("Fixtures")
with st.container(border=True):
    with st.form("fixture_search"):
        selected = st.date_input("Fixture date", value=dt.date.today())
        load = st.form_submit_button(
            "Load fixtures",
            type="primary",
            icon=":material/search:",
        )
if load:
    try:
        payload = api("GET", "/fixtures", params={"date": selected.strftime("%Y%m%d")})
        st.session_state.fixtures = payload.get("matches", [])
        st.session_state.fixture_date = payload.get("date")
    except requests.RequestException as exc:
        st.error(f"Could not load fixtures: {exc}")

fixtures = st.session_state.get("fixtures", [])
if fixtures:
    leagues = sorted({m.get("league") or "Unknown league" for m in fixtures})
    chosen_leagues = st.multiselect("League filter", leagues, default=leagues)
    filtered = [m for m in fixtures if (m.get("league") or "Unknown league") in chosen_leagues]
    labels = [f"{m.get('league') or 'Unknown league'} · {m.get('home_team') or '?'} vs {m.get('away_team') or '?'} · {m.get('status') or 'Status unavailable'} · {m.get('match_id')}" for m in filtered]
    if not labels:
        st.info("No fixtures match this league filter.")
    else:
        selected_index = st.selectbox("Match", range(len(labels)), format_func=lambda i: labels[i])
        fixture = filtered[selected_index]
        with st.container(border=True):
            st.subheader(f"{fixture.get('home_team') or '?'} vs {fixture.get('away_team') or '?'}")
            score = f"{fixture.get('home_score') if fixture.get('home_score') is not None else '—'} – {fixture.get('away_score') if fixture.get('away_score') is not None else '—'}"
            status = "Full time" if fixture.get("finished") else "Upcoming"
            st.caption(f"{fixture.get('league') or 'Unknown league'} · {fixture.get('status') or 'Status unavailable'}")
            st.metric("Score", score, status)
        if st.button("Fetch match details", icon=":material/query_stats:"):
            try:
                st.session_state.match_detail = api("GET", f"/match/{fixture['match_id']}")
                st.session_state.match_detail_id = fixture["match_id"]
            except requests.RequestException as exc:
                st.error(f"Match details unavailable: {exc}")
        detail = st.session_state.get("match_detail") if st.session_state.get("match_detail_id") == fixture.get("match_id") else None
        if detail:
            xg = detail.get("xg") or {}
            left, right = st.columns(2)
            left.metric("Home xG", xg.get("home_xg") if xg.get("home_xg") is not None else "Unavailable")
            right.metric("Away xG", xg.get("away_xg") if xg.get("away_xg") is not None else "Unavailable")
            st.caption("Only source-provided xG is shown; missing values stay unavailable.")
            statistics = detail.get("statistics") or {}
            if statistics:
                with st.expander("Available match statistics"):
                    st.dataframe(
                        [{"Statistic": name, **values} for name, values in statistics.items()],
                        hide_index=True,
                        alt="Available source match statistics",
                    )
        if not fixture.get("finished"):
            st.subheader("Last 5 prediction")
            st.caption("Uses source xG from saved matches when available. Otherwise, uses the teams' last-five goals as an explicit goals-based proxy.")
            if st.button("Calculate from last 5", type="primary"):
                try:
                    future_detail = api("GET", f"/match/{fixture['match_id']}")
                    last_five = future_detail.get("last_five") or {}
                    home_team = fixture.get("home_team")
                    away_team = fixture.get("away_team")
                    home_games = last_five.get(home_team, [])
                    away_games = last_five.get(away_team, [])

                    saved = api("GET", "/matches", params={"limit": 1000}).get("matches", [])
                    home_form = team_last_n(saved, home_team, 5)
                    away_form = team_last_n(saved, away_team, 5)
                    source_xg_available = (
                        home_form["avg_xg"] is not None
                        and home_form["avg_xga"] is not None
                        and away_form["avg_xg"] is not None
                        and away_form["avg_xga"] is not None
                    )

                    if source_xg_available:
                        home_xg = (float(home_form["avg_xg"]) + float(away_form["avg_xga"])) / 2
                        away_xg = (float(away_form["avg_xg"]) + float(home_form["avg_xga"])) / 2
                        home_xga = float(home_form["avg_xga"])
                        away_xga = float(away_form["avg_xga"])
                        result = predict(home_xg, away_xg)
                        model_label = "Saved source xG blend"
                        xg_label = "Saved source xG"
                    else:
                        if not home_games or not away_games:
                            raise requests.RequestException(
                                "ESPN did not return last-five match history for both teams."
                            )
                        result = predict_from_last_five(home_games, away_games)
                        model_label = "Last-five goals proxy (ESPN)"
                        xg_label = "Projected goals (goals-based proxy)"
                        home_xg = float(result["expected_home_goals"])
                        away_xg = float(result["expected_away_goals"])
                        home_xga = float(result["home_goals_against"])
                        away_xga = float(result["away_goals_against"])

                    a, b, c = st.columns(3)
                    a.metric("Most likely score", result["most_likely_score"])
                    b.metric("Over 2.5 goals", f'{result["over_2_5"]:.1%}')
                    c.metric("Both teams score", f'{result["btts"]:.1%}')
                    d, e, f = st.columns(3)
                    d.metric("Home win", f'{result["home_win"]:.1%}')
                    e.metric("Draw", f'{result["draw"]:.1%}')
                    f.metric("Away win", f'{result["away_win"]:.1%}')
                    g, h, i, j = st.columns(4)
                    g.metric("Home xG", f"{home_xg:.2f}")
                    h.metric("Home xGA", f"{home_xga:.2f}")
                    i.metric("Away xG", f"{away_xg:.2f}")
                    j.metric("Away xGA", f"{away_xga:.2f}")
                    st.caption(f"Model: {model_label}. Expected goals are recalculated from last-five team form.")
                    st.caption(f"{xg_label}. xGA shows each team's own average conceded xG; in goals-only mode it shows average goals conceded.")

                    st.subheader("Model-supported lines")
                    st.caption("Compare model probabilities with fair odds. This is a research tool, not a guarantee or personalized betting advice.")
                    lines = rank_betting_lines(result, home_team, away_team)

                    with st.expander("Enter bookmaker decimal odds"):
                        odds_col1, odds_col2, odds_col3 = st.columns(3)
                        home_odds = odds_col1.number_input(
                            f"{home_team} win odds",
                            min_value=1.01,
                            max_value=1000.0,
                            value=1.01,
                            step=0.01,
                        )
                        draw_odds = odds_col2.number_input(
                            "Draw odds",
                            min_value=1.01,
                            max_value=1000.0,
                            value=1.01,
                            step=0.01,
                        )
                        away_odds = odds_col3.number_input(
                            f"{away_team} win odds",
                            min_value=1.01,
                            max_value=1000.0,
                            value=1.01,
                            step=0.01,
                        )
                        odds_col4, odds_col5, odds_col6 = st.columns(3)
                        over25_odds = odds_col4.number_input(
                            "Over 2.5 odds",
                            min_value=1.01,
                            max_value=1000.0,
                            value=1.01,
                            step=0.01,
                        )
                        under25_odds = odds_col5.number_input(
                            "Under 2.5 odds",
                            min_value=1.01,
                            max_value=1000.0,
                            value=1.01,
                            step=0.01,
                        )
                        btts_yes_odds = odds_col6.number_input(
                            "BTTS - Yes odds",
                            min_value=1.01,
                            max_value=1000.0,
                            value=1.01,
                            step=0.01,
                        )

                    bookmaker_odds = {
                        f"{home_team} win": home_odds,
                        "Draw": draw_odds,
                        f"{away_team} win": away_odds,
                        "Over 2.5 goals": over25_odds,
                        "Under 2.5 goals": under25_odds,
                        "BTTS - Yes": btts_yes_odds,
                    }

                    priced_lines = []
                    for line in lines:
                        priced = dict(line)
                        offered_odds = bookmaker_odds.get(line["Market"])
                        if offered_odds and offered_odds > 1.01:
                            priced["Bookmaker decimal odds"] = offered_odds
                            priced["Model edge"] = (
                                line["Model probability"] * offered_odds - 1
                            )
                        else:
                            priced["Bookmaker decimal odds"] = None
                            priced["Model edge"] = None
                        priced_lines.append(priced)

                    use_model_edge = any(
                        line["Model edge"] is not None for line in priced_lines
                    )
                    if use_model_edge:
                        priced_lines.sort(
                            key=lambda line: (
                                line["Model edge"] if line["Model edge"] is not None
                                else float("-inf")
                            ),
                            reverse=True,
                        )

                    st.dataframe(
                        priced_lines[:8],
                        hide_index=True,
                        alt=f"Model-supported market lines for {home_team} versus {away_team}",
                        column_config={
                            "Model probability": st.column_config.NumberColumn(
                                "Model probability",
                                format="0.0%",
                            ),
                            "Fair decimal odds": st.column_config.NumberColumn(
                                "Fair decimal odds",
                                format="0.00",
                            ),
                            "Bookmaker decimal odds": st.column_config.NumberColumn(
                                "Bookmaker decimal odds",
                                format="0.00",
                            ),
                            "Model edge": st.column_config.NumberColumn(
                                "Model edge",
                                format="0.0%",
                            ),
                        },
                    )

                    if home_games:
                        st.markdown(f"**{home_team} — last {len(home_games)}**")
                        st.dataframe(
                            home_games,
                            hide_index=True,
                            alt=f"Last five results for {home_team}",
                        )
                    if away_games:
                        st.markdown(f"**{away_team} — last {len(away_games)}**")
                        st.dataframe(
                            away_games,
                            hide_index=True,
                            alt=f"Last five results for {away_team}",
                        )
                except (requests.RequestException, ValueError) as exc:
                    st.error(f"Prediction unavailable: {exc}")
        if fixture.get("finished") and fixture.get("home_score") is not None and fixture.get("away_score") is not None:
            if st.button("Save completed match to research database"):
                try:
                    detail = st.session_state.get("match_detail") if st.session_state.get("match_detail_id") == fixture.get("match_id") else {}
                    xg = (detail or {}).get("xg") or {}
                    saved = api("POST", "/matches", json={
                        "match_id": str(fixture["match_id"]), "date": st.session_state.fixture_date,
                        "league": fixture.get("league"), "home_team": fixture.get("home_team"),
                        "away_team": fixture.get("away_team"), "home_goals": fixture["home_score"],
                        "away_goals": fixture["away_score"], "home_xg": xg.get("home_xg"),
                        "away_xg": xg.get("away_xg"), "statistics": (detail or {}).get("statistics", {})})
                    st.success(f"Saved {saved['home_team']} vs {saved['away_team']}.")
                except requests.RequestException as exc:
                    st.error(f"Could not save match: {exc}")
else:
    st.info("Choose a date and load fixtures. Start the FastAPI server first.")

st.divider()
st.header("Goal probability sandbox")
st.caption("Independent Poisson baseline from user-entered expected goals. It is not calibrated to a league without historical fitting.")
col1, col2 = st.columns(2)
with col1:
    home_xg = st.number_input("Home expected goals", min_value=0.05, max_value=5.0, value=1.65, step=0.05)
with col2:
    away_xg = st.number_input("Away expected goals", min_value=0.05, max_value=5.0, value=1.20, step=0.05)
if st.button("Calculate probabilities"):
    try:
        result = api("GET", "/predict", params={"home_xg": home_xg, "away_xg": away_xg})
        a, b, c = st.columns(3)
        a.metric("Most likely score", result["most_likely_score"])
        b.metric("Over 2.5 goals", f'{result["over_2_5"]:.1%}')
        c.metric("Both teams score", f'{result["btts"]:.1%}')
        st.write({"Home win": f'{result["home_win"]:.1%}', "Draw": f'{result["draw"]:.1%}', "Away win": f'{result["away_win"]:.1%}'})
    except requests.RequestException as exc:
        st.error(f"Prediction unavailable: {exc}")

st.divider()
st.header("Saved match data")
try:
    saved = api("GET", "/matches", params={"limit": 500}).get("matches", [])
    if saved:
        team_names = sorted({m["home_team"] for m in saved} | {m["away_team"] for m in saved})
        team = st.selectbox("Team form", team_names)
        n = st.radio("Recent matches", [5, 10], horizontal=True)
        form = api("GET", f"/teams/{requests.utils.quote(team, safe='')}/form", params={"n": n})
        x, y, z, q = st.columns(4)
        x.metric("Matches", form["matches"])
        y.metric("Goals scored / conceded", f'{form["avg_goals"]:.2f} / {form["avg_conceded"]:.2f}' if form["avg_goals"] is not None else "Unavailable")
        z.metric("xG / xGA", f'{form["avg_xg"]:.2f} / {form["avg_xga"]:.2f}' if form["avg_xg"] is not None and form["avg_xga"] is not None else "Unavailable")
        q.metric("BTTS / over 2.5", f'{form["btts_rate"]:.0%} / {form["over_2_5_rate"]:.0%}' if form["btts_rate"] is not None else "Unavailable")
        st.dataframe(saved, hide_index=True, alt="Saved completed match data")
    else:
        st.info("No completed matches saved yet. Select a finished fixture and save it above; details and xG are optional.")
except requests.RequestException as exc:
    st.error(f"Could not load saved match data: {exc}")
