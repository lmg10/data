#!/usr/bin/env python3
"""
NCAAB Betting Edge Finder
=========================
Finds the best spread, total, and player prop edges for today's
college basketball slate using ESPN public data and (optionally)
The Odds API for live sportsbook prices.

Usage:
    python main.py                   # analyze today's games
    python main.py --date 2026-03-15 # analyze a specific date
    python main.py --props           # include player props (requires Odds API key)
    python main.py --top 10          # show top N edges (default 8)
    python main.py --min-ev 3.0      # only show bets with EV% >= 3
"""

import argparse
import os
import sys
from datetime import date, datetime
from pathlib import Path

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.progress import Progress, SpinnerColumn, TextColumn

import fetcher
import analyzer
import display

console = Console()


# ---------------------------------------------------------------------------
# Odds API integration helpers
# ---------------------------------------------------------------------------

def _match_odds_to_game(game: dict, odds_games: list[dict]) -> dict | None:
    """Find the matching Odds API game entry for an ESPN game."""
    home = game["home_abbr"].lower()
    away = game["away_abbr"].lower()
    home_full = game["home_team"].lower()
    away_full = game["away_team"].lower()

    for og in odds_games:
        oh = og.get("home_team", "").lower()
        oa = og.get("away_team", "").lower()
        if (home in oh or oh in home_full) and (away in oa or oa in away_full):
            return og
    return None


def _extract_ml_odds(odds_game: dict) -> tuple[int | None, int | None]:
    """Extract home/away moneyline odds from Odds API game entry."""
    for bm in odds_game.get("bookmakers", []):
        for market in bm.get("markets", []):
            if market.get("key") == "h2h":
                outcomes = {o["name"]: o["price"] for o in market.get("outcomes", [])}
                home_ml = outcomes.get(odds_game["home_team"])
                away_ml = outcomes.get(odds_game["away_team"])
                if home_ml and away_ml:
                    return int(home_ml), int(away_ml)
    return None, None


def _extract_spread_odds(odds_game: dict) -> tuple[float | None, int | None, int | None]:
    """Extract home spread, home odds, away odds."""
    for bm in odds_game.get("bookmakers", []):
        for market in bm.get("markets", []):
            if market.get("key") == "spreads":
                for o in market.get("outcomes", []):
                    if o["name"] == odds_game["home_team"]:
                        home_spread = o.get("point")
                        home_odds = int(o.get("price", -110))
                        # Find away
                        for o2 in market["outcomes"]:
                            if o2["name"] == odds_game["away_team"]:
                                return home_spread, home_odds, int(o2.get("price", -110))
    return None, None, None


def _extract_total_odds(odds_game: dict) -> tuple[float | None, int | None, int | None]:
    """Extract total line, over odds, under odds."""
    for bm in odds_game.get("bookmakers", []):
        for market in bm.get("markets", []):
            if market.get("key") == "totals":
                over = next((o for o in market["outcomes"] if o["name"] == "Over"), None)
                under = next((o for o in market["outcomes"] if o["name"] == "Under"), None)
                if over and under:
                    return float(over["point"]), int(over["price"]), int(under["price"])
    return None, None, None


# ---------------------------------------------------------------------------
# Main Analysis
# ---------------------------------------------------------------------------

def run_analysis(target_date: date, api_key: str,
                 include_props: bool, top_n: int, min_ev: float):

    display.print_header(target_date)

    if not api_key:
        display.print_api_key_hint()

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=True,
    ) as progress:

        # Step 1: Fetch games
        t1 = progress.add_task("Fetching today's NCAAB schedule from ESPN...", total=None)
        games = fetcher.fetch_todays_games(target_date)
        progress.remove_task(t1)

        if not games:
            display.print_no_games()
            return

        console.print(f"[green]Found {len(games)} game(s) on the slate.[/green]\n")

        # Step 2: Rankings
        t2 = progress.add_task("Fetching AP rankings...", total=None)
        rankings = fetcher.fetch_rankings()
        progress.remove_task(t2)

        # Step 3: Team stats (batch)
        t3 = progress.add_task(f"Loading team stats for {len(games)} games...", total=None)
        team_stats_cache: dict[str, dict] = {}
        for game in games:
            for team_id, team_name in [
                (game["home_id"], game["home_team"]),
                (game["away_id"], game["away_team"]),
            ]:
                if team_id and team_id not in team_stats_cache:
                    stats = fetcher.fetch_team_stats(str(team_id))
                    team_stats_cache[team_id] = stats
        progress.remove_task(t3)

        # Step 4: Live odds (optional)
        odds_games = []
        if api_key:
            t4 = progress.add_task("Fetching live odds from The Odds API...", total=None)
            odds_games = fetcher.fetch_odds(api_key)
            progress.remove_task(t4)
            console.print(f"[green]Loaded odds for {len(odds_games)} game(s) from sportsbooks.[/green]\n")

        # Step 5: Analyze each game
        t5 = progress.add_task("Running edge analysis...", total=None)
        analyzed = []
        for game in games:
            home_stats = team_stats_cache.get(game["home_id"], {})
            away_stats = team_stats_cache.get(game["away_id"], {})

            result = analyzer.analyze_game(game, home_stats, away_stats)

            # Enhance with live odds if available
            if odds_games:
                matched = _match_odds_to_game(game, odds_games)
                if matched:
                    home_ml, away_ml = _extract_ml_odds(matched)
                    if home_ml and away_ml:
                        ml_result = analyzer.analyze_moneyline_edge(
                            result["home_win_prob"], home_ml, away_ml
                        )
                        result["moneyline"] = ml_result

                    # Override spread/total with live book prices
                    spread_pt, home_s_odds, away_s_odds = _extract_spread_odds(matched)
                    if spread_pt is not None:
                        result["spread_line"] = spread_pt
                        result["spread"] = analyzer.analyze_spread_edge(
                            result["home_win_prob"], spread_pt
                        )
                        # Recompute EV with actual spread odds
                        hs = home_s_odds or -110
                        as_ = away_s_odds or -110
                        if result["spread"].get("best_bet") == "HOME_SPREAD":
                            result["spread"]["ev_pct"] = analyzer.decimal_to_ev_percent(
                                analyzer.american_to_decimal(hs),
                                result["spread"]["home_cover_prob"]
                            )
                        elif result["spread"].get("best_bet") == "AWAY_SPREAD":
                            result["spread"]["ev_pct"] = analyzer.decimal_to_ev_percent(
                                analyzer.american_to_decimal(as_),
                                result["spread"]["away_cover_prob"]
                            )

                    total_pt, over_odds, under_odds = _extract_total_odds(matched)
                    if total_pt is not None:
                        result["total"]["total_line"] = total_pt
                        result["total"]["diff"] = round(
                            result["total"].get("model_total", total_pt) - total_pt, 1
                        )
                        if result["total"].get("best_bet") == "OVER" and over_odds:
                            result["total"]["ev_pct"] = analyzer.decimal_to_ev_percent(
                                analyzer.american_to_decimal(over_odds),
                                result["total"]["over_prob"]
                            )
                        elif result["total"].get("best_bet") == "UNDER" and under_odds:
                            result["total"]["ev_pct"] = analyzer.decimal_to_ev_percent(
                                analyzer.american_to_decimal(under_odds),
                                result["total"]["under_prob"]
                            )

            analyzed.append(result)
        progress.remove_task(t5)

    # Rank
    ranked = analyzer.rank_games(analyzed)

    # Display main table
    display.print_games_summary(ranked, rankings)

    # Display top edges
    display.print_top_edges(ranked, rankings, top_n=top_n)

    # Props (requires Odds API key)
    if include_props:
        if not api_key:
            console.print("[yellow]Player props require an Odds API key. Set ODDS_API_KEY and rerun.[/yellow]\n")
        else:
            _run_props_analysis(games, odds_games, api_key, team_stats_cache)

    # Methodology note
    display.print_model_explanation()


def _run_props_analysis(games: list[dict], odds_games: list[dict],
                        api_key: str, team_stats_cache: dict):
    """Fetch and analyze player props for all games."""
    all_props = []

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=True,
    ) as progress:
        t = progress.add_task("Fetching player props...", total=None)

        for game in games:
            matched = _match_odds_to_game(game, odds_games)
            if not matched:
                continue

            event_id = matched.get("id")
            if not event_id:
                continue

            props_data = fetcher.fetch_player_props(api_key, event_id)
            if not props_data:
                continue

            # Parse props from Odds API format
            for bm in props_data.get("bookmakers", []):
                for market in bm.get("markets", []):
                    stat_key = market.get("key", "")
                    stat_name = _market_to_stat(stat_key)
                    if not stat_name:
                        continue

                    # Group outcomes by player name
                    outcomes = market.get("outcomes", [])
                    players_map: dict[str, dict] = {}
                    for o in outcomes:
                        pname = o.get("description", o.get("name", ""))
                        side = o.get("name", "")  # "Over" or "Under"
                        if pname not in players_map:
                            players_map[pname] = {"line": o.get("point"), "team": ""}
                        if side == "Over":
                            players_map[pname]["over_odds"] = int(o["price"])
                            players_map[pname]["line"] = o.get("point")
                        elif side == "Under":
                            players_map[pname]["under_odds"] = int(o["price"])

                    for pname, pdata in players_map.items():
                        if "over_odds" not in pdata or "under_odds" not in pdata:
                            continue
                        if pdata.get("line") is None:
                            continue

                        # Find season avg from ESPN leaders data (best effort)
                        season_avg = _lookup_player_avg(pname, stat_name)

                        prop_result = analyzer.analyze_player_prop(
                            player_name=pname,
                            stat=stat_name,
                            book_line=float(pdata["line"]),
                            over_odds=pdata["over_odds"],
                            under_odds=pdata["under_odds"],
                            season_avg=season_avg,
                        )
                        prop_result["team"] = _guess_team(
                            pname, game["home_team"], game["away_team"]
                        )
                        all_props.append(prop_result)
                break  # use first bookmaker only

        progress.remove_task(t)

    if all_props:
        display.print_props(all_props)
    else:
        console.print("[dim]No player props data available for today's games.[/dim]\n")


_leaders_cache: dict[str, list[dict]] = {}

def _lookup_player_avg(player_name: str, stat: str) -> float | None:
    """Look up a player's season average from ESPN leaders (cached)."""
    if stat not in _leaders_cache:
        leaders = fetcher.fetch_season_leaders(stat=_stat_to_espn_key(stat))
        _leaders_cache[stat] = leaders

    name_lower = player_name.lower()
    for leader in _leaders_cache.get(stat, []):
        if leader.get("name", "").lower() in name_lower or \
           name_lower in leader.get("name", "").lower():
            return float(leader["value"])
    return None


def _stat_to_espn_key(stat: str) -> str:
    return {"pts": "pts", "reb": "reb", "ast": "ast", "3pm": "fg3m"}.get(stat, stat)


def _market_to_stat(market_key: str) -> str | None:
    mapping = {
        "player_points": "pts",
        "player_rebounds": "reb",
        "player_assists": "ast",
        "player_threes": "3pm",
        "player_blocks": "blk",
        "player_steals": "stl",
    }
    return mapping.get(market_key)


def _guess_team(player_name: str, home_team: str, away_team: str) -> str:
    """Return a best-guess team for the player (placeholder)."""
    return ""


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(
        description="NCAAB Betting Edge Finder — find the best bets for today's slate",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--date", "-d",
        help="Date to analyze (YYYY-MM-DD). Defaults to today.",
        default=None,
    )
    parser.add_argument(
        "--props", "-p",
        action="store_true",
        help="Include player prop analysis (requires ODDS_API_KEY).",
    )
    parser.add_argument(
        "--top", "-t",
        type=int,
        default=8,
        help="Number of top edges to display (default: 8).",
    )
    parser.add_argument(
        "--min-ev",
        type=float,
        default=0.0,
        help="Minimum EV%% to display in top edges (default: 0).",
    )
    parser.add_argument(
        "--api-key", "-k",
        help="The Odds API key (overrides ODDS_API_KEY env var).",
        default=None,
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run with sample data (no network required). Great for testing.",
    )
    return parser.parse_args()


def run_demo(top_n: int, include_props: bool):
    """Run with sample/mock data so the app can be previewed without network access."""
    import demo_data

    console.print()
    console.print(Panel(
        Text.assemble(
            ("⛹  NCAAB BETTING EDGE FINDER", "bold white"),
            ("  •  ", "dim"),
            ("DEMO MODE  ", "bold yellow"),
            (date.today().strftime("%A, %B %-d %Y"), "bold cyan"),
        ),
        border_style="bright_blue",
        padding=(0, 2),
    ))
    console.print()
    console.print("[yellow dim]Running in demo mode with sample data. Use live mode for real edges.[/yellow dim]\n")

    games = demo_data.DEMO_GAMES
    rankings = demo_data.DEMO_RANKINGS
    team_stats_cache = demo_data.DEMO_TEAM_STATS

    console.print(f"[green]Found {len(games)} game(s) on the demo slate.[/green]\n")

    analyzed = []
    for game in games:
        home_stats = team_stats_cache.get(game["home_id"], {})
        away_stats = team_stats_cache.get(game["away_id"], {})
        result = analyzer.analyze_game(game, home_stats, away_stats)
        analyzed.append(result)

    ranked = analyzer.rank_games(analyzed)

    display.print_games_summary(ranked, rankings)
    display.print_top_edges(ranked, rankings, top_n=top_n)

    if include_props:
        display.print_props(demo_data.DEMO_PROPS, top_n=top_n)

    display.print_model_explanation()


def main():
    args = parse_args()

    # Demo mode
    if args.demo:
        run_demo(top_n=args.top, include_props=args.props)
        return

    # Resolve date
    if args.date:
        try:
            target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            console.print("[red]Invalid date format. Use YYYY-MM-DD.[/red]")
            sys.exit(1)
    else:
        target_date = date.today()

    # Resolve API key
    api_key = args.api_key or os.environ.get("ODDS_API_KEY", "")

    run_analysis(
        target_date=target_date,
        api_key=api_key,
        include_props=args.props,
        top_n=args.top,
        min_ev=args.min_ev,
    )


if __name__ == "__main__":
    main()
