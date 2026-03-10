"""
Data fetcher for NCAAB betting analysis.
Sources:
  - ESPN public API: today's games, scores, team stats
  - The Odds API (optional): live sportsbook odds
  - ESPN player stats: for prop analysis
"""

import os
import time
import requests
from datetime import datetime, date
from typing import Optional


ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
ESPN_CDN  = "https://cdn.espn.com/core/mens-college-basketball"
ODDS_API_BASE = "https://api.the-odds-api.com/v4"
ODDS_SPORT = "basketball_ncaab"


def _get(url: str, params: dict = None, timeout: int = 10) -> Optional[dict]:
    """HTTP GET with basic retry."""
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            if attempt == 2:
                return None
            time.sleep(1)
    return None


# ---------------------------------------------------------------------------
# ESPN – Today's Scoreboard
# ---------------------------------------------------------------------------

def fetch_todays_games(target_date: Optional[date] = None) -> list[dict]:
    """
    Return a list of today's NCAAB games with basic metadata.
    Each game dict contains:
      id, name, home_team, away_team, start_time, status,
      home_score, away_score, spread_line, total_line
    """
    if target_date is None:
        target_date = date.today()

    date_str = target_date.strftime("%Y%m%d")
    data = _get(f"{ESPN_BASE}/scoreboard", params={"dates": date_str, "limit": 100})
    if not data:
        return []

    games = []
    for event in data.get("events", []):
        comp = event.get("competitions", [{}])[0]
        competitors = comp.get("competitors", [])

        home = next((c for c in competitors if c.get("homeAway") == "home"), {})
        away = next((c for c in competitors if c.get("homeAway") == "away"), {})

        # Odds embedded in ESPN scoreboard
        odds_data = comp.get("odds", [{}])
        spread = None
        total = None
        if odds_data:
            o = odds_data[0]
            spread = o.get("details")          # e.g. "Alabama -6.5"
            total = o.get("overUnder")         # e.g. 145.5

        status_type = event.get("status", {}).get("type", {})

        games.append({
            "id": event.get("id"),
            "name": event.get("name", ""),
            "home_team": home.get("team", {}).get("displayName", ""),
            "home_abbr": home.get("team", {}).get("abbreviation", ""),
            "home_id": home.get("team", {}).get("id"),
            "home_score": home.get("score", "0"),
            "home_record": _parse_record(home),
            "away_team": away.get("team", {}).get("displayName", ""),
            "away_abbr": away.get("team", {}).get("abbreviation", ""),
            "away_id": away.get("team", {}).get("id"),
            "away_score": away.get("score", "0"),
            "away_record": _parse_record(away),
            "start_time": event.get("date", ""),
            "status": status_type.get("description", "Scheduled"),
            "completed": status_type.get("completed", False),
            "spread": spread,
            "total": total,
            "venue": comp.get("venue", {}).get("fullName", ""),
            "neutral_site": comp.get("neutralSite", False),
        })
    return games


def _parse_record(competitor: dict) -> str:
    records = competitor.get("records", [])
    overall = next((r for r in records if r.get("type") == "total"), {})
    return overall.get("summary", "")


# ---------------------------------------------------------------------------
# ESPN – Team Statistics (season averages)
# ---------------------------------------------------------------------------

def fetch_team_stats(team_id: str) -> dict:
    """Fetch season statistics for a team."""
    data = _get(f"{ESPN_BASE}/teams/{team_id}/statistics")
    if not data:
        return {}

    stats = {}
    for cat in data.get("results", {}).get("stats", {}).get("categories", []):
        for s in cat.get("stats", []):
            stats[s.get("name", "")] = s.get("value")
    return stats


# ---------------------------------------------------------------------------
# ESPN – Team Rankings / BPI
# ---------------------------------------------------------------------------

def fetch_rankings() -> dict[str, int]:
    """Return team_name -> AP rank mapping."""
    data = _get(f"{ESPN_BASE}/rankings")
    if not data:
        return {}

    rankings = {}
    for poll in data.get("rankings", []):
        if "AP" in poll.get("shortName", ""):
            for entry in poll.get("ranks", []):
                name = entry.get("team", {}).get("displayName", "")
                rank = entry.get("current", 0)
                if name:
                    rankings[name] = rank
    return rankings


# ---------------------------------------------------------------------------
# The Odds API – Live Sportsbook Odds
# ---------------------------------------------------------------------------

def fetch_odds(api_key: str, markets: str = "h2h,spreads,totals") -> list[dict]:
    """
    Fetch live odds from The Odds API.
    Returns list of game odds dicts.
    Requires a free API key from https://the-odds-api.com
    """
    if not api_key:
        return []

    params = {
        "apiKey": api_key,
        "regions": "us",
        "markets": markets,
        "oddsFormat": "american",
        "dateFormat": "iso",
    }
    data = _get(f"{ODDS_API_BASE}/sports/{ODDS_SPORT}/odds", params=params)
    if not data:
        return []
    return data


def fetch_player_props(api_key: str, event_id: str,
                       markets: str = "player_points,player_rebounds,player_assists,player_threes") -> list[dict]:
    """Fetch player props for a specific game from The Odds API."""
    if not api_key:
        return []

    params = {
        "apiKey": api_key,
        "regions": "us",
        "markets": markets,
        "oddsFormat": "american",
    }
    data = _get(f"{ODDS_API_BASE}/sports/{ODDS_SPORT}/events/{event_id}/odds", params=params)
    if not data:
        return []
    return data


# ---------------------------------------------------------------------------
# ESPN – Box Score / Player Stats (live or final)
# ---------------------------------------------------------------------------

def fetch_player_stats(game_id: str) -> list[dict]:
    """
    Fetch player stats from an ESPN game (live or completed).
    Returns list of player stat dicts.
    """
    data = _get(f"{ESPN_BASE}/summary", params={"event": game_id})
    if not data:
        return []

    players = []
    for team_entry in data.get("boxscore", {}).get("players", []):
        team_name = team_entry.get("team", {}).get("displayName", "")
        statistics = team_entry.get("statistics", [])
        if not statistics:
            continue
        stat_names = statistics[0].get("names", [])
        for athlete in statistics[0].get("athletes", []):
            info = athlete.get("athlete", {})
            stats_list = athlete.get("stats", [])
            stat_dict = dict(zip(stat_names, stats_list))
            players.append({
                "name": info.get("displayName", ""),
                "team": team_name,
                "jersey": info.get("jersey", ""),
                "position": info.get("position", {}).get("abbreviation", ""),
                **stat_dict,
            })
    return players


# ---------------------------------------------------------------------------
# ESPN – Season Leader Stats (for prop benchmarking)
# ---------------------------------------------------------------------------

def fetch_season_leaders(stat: str = "pts", limit: int = 100) -> list[dict]:
    """
    Fetch season statistical leaders for benchmarking props.
    stat options: pts, reb, ast, fg3m
    """
    data = _get(f"{ESPN_BASE}/leaders", params={"stat": stat, "limit": limit})
    if not data:
        return []

    leaders = []
    for category in data.get("leaders", []):
        for leader in category.get("leaders", []):
            athlete = leader.get("athlete", {})
            leaders.append({
                "name": athlete.get("displayName", ""),
                "team": athlete.get("team", {}).get("displayName", ""),
                "value": leader.get("value", 0),
                "stat": stat,
            })
    return leaders
