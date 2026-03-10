"""
Rich terminal display for NCAAB betting analysis.
"""

from datetime import datetime
from typing import Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich.text import Text
from rich import box

console = Console()

TIER_COLORS = {
    "A+": "bold green",
    "A":  "green",
    "B+": "bold yellow",
    "B":  "yellow",
    "C":  "dim white",
}

BET_COLORS = {
    "HOME_SPREAD": "cyan",
    "AWAY_SPREAD": "magenta",
    "OVER":        "bright_green",
    "UNDER":       "bright_blue",
    "HOME_ML":     "cyan",
    "AWAY_ML":     "magenta",
}


def _tier_badge(tier: str) -> Text:
    color = TIER_COLORS.get(tier, "white")
    return Text(f" {tier} ", style=f"{color} on grey23")


def _ev_color(ev: float) -> str:
    if ev >= 8:
        return "bold green"
    elif ev >= 5:
        return "green"
    elif ev >= 3:
        return "yellow"
    elif ev > 0:
        return "dim yellow"
    else:
        return "dim red"


def _prob_str(p: float) -> str:
    return f"{p*100:.1f}%"


def _edge_str(e: float) -> str:
    sign = "+" if e >= 0 else ""
    return f"{sign}{e*100:.1f}%"


def _american_str(a: int) -> str:
    return f"+{a}" if a > 0 else str(a)


def print_header(target_date: datetime.date):
    console.print()
    console.print(Panel(
        Text.assemble(
            ("⛹  NCAAB BETTING EDGE FINDER", "bold white"),
            ("  •  ", "dim"),
            (target_date.strftime("%A, %B %-d %Y"), "bold cyan"),
        ),
        border_style="bright_blue",
        padding=(0, 2),
    ))
    console.print()


def print_no_games():
    console.print(Panel(
        "[yellow]No college basketball games found for today.[/yellow]\n"
        "[dim]Try running again closer to game time, or check back tomorrow.[/dim]",
        border_style="yellow",
        title="[bold yellow]No Games Found[/bold yellow]",
    ))


def print_games_summary(analyzed: list[dict], rankings: dict[str, int]):
    """Print the main games table with edge highlights."""
    table = Table(
        title="[bold]Today's Games & Edges[/bold]",
        box=box.ROUNDED,
        border_style="bright_blue",
        header_style="bold bright_white",
        show_lines=True,
        expand=True,
    )

    table.add_column("Tier", justify="center", width=5)
    table.add_column("Away", no_wrap=True, min_width=22)
    table.add_column("Home", no_wrap=True, min_width=22)
    table.add_column("Time", justify="center", width=9)
    table.add_column("Spread", justify="center", width=12)
    table.add_column("Total", justify="center", width=8)
    table.add_column("Win Prob", justify="center", width=14)
    table.add_column("Best Bet", min_width=20)
    table.add_column("EV%", justify="right", width=8)

    for a in analyzed:
        game = a["game"]
        tier = a["tier"]
        tier_cell = _tier_badge(tier)

        # Team names with rank if available
        home_rank = rankings.get(game["home_team"])
        away_rank = rankings.get(game["away_team"])
        home_name = f"#{home_rank} {game['home_team']}" if home_rank else game["home_team"]
        away_name = f"#{away_rank} {game['away_team']}" if away_rank else game["away_team"]
        home_rec  = f" ({game['home_record']})" if game.get("home_record") else ""
        away_rec  = f" ({game['away_record']})" if game.get("away_record") else ""

        # Game time
        try:
            dt = datetime.fromisoformat(game["start_time"].replace("Z", "+00:00"))
            time_str = dt.strftime("%-I:%M %p")
        except Exception:
            time_str = "TBD"

        # Spread cell
        spread_str = game.get("spread") or "N/A"
        spread_color = "white"
        if a["spread"].get("best_bet") == "HOME_SPREAD":
            spread_color = "cyan bold"
        elif a["spread"].get("best_bet") == "AWAY_SPREAD":
            spread_color = "magenta bold"

        # Total cell
        total_val = game.get("total")
        total_str = str(total_val) if total_val else "N/A"
        total_color = "white"
        if a["total"].get("best_bet") == "OVER":
            total_color = "bright_green bold"
        elif a["total"].get("best_bet") == "UNDER":
            total_color = "bright_blue bold"

        # Win probability display
        win_str = (
            f"{_prob_str(a['away_win_prob'])} / {_prob_str(a['home_win_prob'])}"
        )

        # Best bet
        bets = []
        if a["spread"].get("best_bet"):
            bet = a["spread"]["best_bet"]
            label = _bet_label(bet, game["home_team"], game["away_team"], a.get("spread_line"))
            bets.append((label, BET_COLORS.get(bet, "white")))
        if a["total"].get("best_bet"):
            bet = a["total"]["best_bet"]
            label = f"{bet} {total_val}"
            bets.append((label, BET_COLORS.get(bet, "white")))

        if bets:
            bet_text = Text()
            for i, (label, color) in enumerate(bets):
                if i:
                    bet_text.append(" | ", style="dim")
                bet_text.append(label, style=color)
        else:
            bet_text = Text("No edge", style="dim")

        # EV
        evs = [a["spread"].get("ev_pct", 0), a["total"].get("ev_pct", 0)]
        best_ev = max(evs) if evs else 0
        ev_str = f"{best_ev:+.1f}%" if best_ev else "—"
        ev_color = _ev_color(best_ev)

        table.add_row(
            tier_cell,
            Text(f"{away_name}{away_rec}", style="white"),
            Text(f"{home_name}{home_rec}", style="white"),
            time_str,
            Text(spread_str, style=spread_color),
            Text(total_str, style=total_color),
            Text(win_str, style="dim white"),
            bet_text,
            Text(ev_str, style=ev_color),
        )

    console.print(table)
    console.print()


def print_top_edges(analyzed: list[dict], rankings: dict[str, int], top_n: int = 8):
    """Print a focused panel of the best bets ranked by EV."""
    table = Table(
        title=f"[bold]Top {top_n} Edges Today[/bold]",
        box=box.SIMPLE_HEAVY,
        header_style="bold bright_white",
        border_style="green",
        show_lines=False,
        expand=True,
    )

    table.add_column("#",  justify="right", width=3)
    table.add_column("Bet", min_width=35)
    table.add_column("Line", justify="center", width=8)
    table.add_column("Model", justify="center", width=9)
    table.add_column("Book", justify="center", width=9)
    table.add_column("Edge", justify="center", width=8)
    table.add_column("EV%", justify="right", width=7)
    table.add_column("Tier", justify="center", width=5)

    bets = _collect_all_bets(analyzed)
    bets.sort(key=lambda x: x["ev_pct"], reverse=True)

    count = 0
    for b in bets[:top_n]:
        count += 1
        tier_cell = _tier_badge(b["tier"])
        ev_color = _ev_color(b["ev_pct"])
        edge_color = "green" if b["edge"] > 0 else "red"

        table.add_row(
            str(count),
            Text(b["description"], style=BET_COLORS.get(b["type"], "white")),
            str(b.get("line", "—")),
            _prob_str(b["model_prob"]),
            _prob_str(b["book_prob"]),
            Text(_edge_str(b["edge"]), style=edge_color),
            Text(f"{b['ev_pct']:+.1f}%", style=ev_color),
            tier_cell,
        )

    if count == 0:
        console.print("[dim]No significant edges found today. Consider waiting for better lines.[/dim]")
        return

    console.print(table)
    console.print()


def print_props(prop_results: list[dict], top_n: int = 10):
    """Print best player prop bets."""
    if not prop_results:
        return

    table = Table(
        title="[bold]Best Player Props[/bold]",
        box=box.SIMPLE_HEAVY,
        header_style="bold bright_white",
        border_style="bright_blue",
        expand=True,
    )

    table.add_column("Player", min_width=20)
    table.add_column("Team", min_width=16)
    table.add_column("Stat", justify="center", width=5)
    table.add_column("Line", justify="center", width=6)
    table.add_column("Avg", justify="center", width=6)
    table.add_column("Model", justify="center", width=7)
    table.add_column("Bet", justify="center", width=8)
    table.add_column("Prob", justify="center", width=8)
    table.add_column("Edge", justify="center", width=7)
    table.add_column("EV%", justify="right", width=7)

    sorted_props = sorted(
        [p for p in prop_results if p.get("best_bet")],
        key=lambda x: x.get("ev_pct", 0),
        reverse=True,
    )

    for p in sorted_props[:top_n]:
        bet = p["best_bet"]
        prob = p["over_prob"] if bet == "OVER" else p["under_prob"]
        edge = p["over_edge"] if bet == "OVER" else p["under_edge"]
        ev   = p["ev_pct"]
        color = "bright_green" if bet == "OVER" else "bright_blue"
        ev_color = _ev_color(ev)

        table.add_row(
            p.get("player", "—"),
            p.get("team", "—"),
            p.get("stat", "—").upper()[:3],
            str(p.get("line", "—")),
            str(p.get("season_avg", "—")),
            str(p.get("model_avg", "—")),
            Text(bet, style=color),
            _prob_str(prob),
            Text(_edge_str(edge), style="green" if edge > 0 else "red"),
            Text(f"{ev:+.1f}%", style=ev_color),
        )

    console.print(table)
    console.print()


def print_model_explanation():
    """Print a brief legend / methodology note."""
    console.print(Panel(
        "[bold]How edges are calculated:[/bold]\n\n"
        "• [cyan]Win Probability[/cyan]: Elo-based model using team ratings & home court advantage\n"
        "• [cyan]Spread Edge[/cyan]: Normal distribution model comparing Elo margin vs posted line\n"
        "• [cyan]Totals Edge[/cyan]: Projected scoring from team pace & efficiency vs posted total\n"
        "• [cyan]EV%[/cyan]: Expected value as % of stake — positive = profitable long-term\n"
        "• [cyan]Edge[/cyan]: Difference between model probability and book's vig-free probability\n\n"
        "[dim]Tiers: A+ (≥8% edge) → A (≥6%) → B+ (≥4%) → B (≥2%) → C (<2%)\n"
        "Bet responsibly. Models have uncertainty — never risk more than you can afford to lose.[/dim]",
        title="[bold]Methodology[/bold]",
        border_style="dim",
        padding=(1, 2),
    ))
    console.print()


def print_api_key_hint():
    console.print(Panel(
        "[yellow]No Odds API key provided.[/yellow]\n\n"
        "For live sportsbook odds (spreads, totals, moneylines, props):\n"
        "1. Get a free API key at [link]https://the-odds-api.com[/link] (500 requests/month free)\n"
        "2. Set it: [bold]export ODDS_API_KEY=your_key_here[/bold]\n"
        "   or add it to [bold].env[/bold] in this directory\n\n"
        "[dim]Without an API key, win probability models still run using ESPN data.[/dim]",
        title="[bold yellow]Optional: Live Odds[/bold yellow]",
        border_style="yellow",
        padding=(1, 2),
    ))
    console.print()


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------

def _bet_label(bet_type: str, home: str, away: str,
               spread_line: Optional[float]) -> str:
    line_str = ""
    if spread_line is not None:
        if bet_type == "HOME_SPREAD":
            sign = "+" if spread_line > 0 else ""
            line_str = f" ({sign}{spread_line:+.1f})"
        elif bet_type == "AWAY_SPREAD":
            line_str = f" ({-spread_line:+.1f})"

    labels = {
        "HOME_SPREAD": f"{home[:20]} {line_str}",
        "AWAY_SPREAD": f"{away[:20]} {line_str}",
        "HOME_ML":     f"{home[:20]} ML",
        "AWAY_ML":     f"{away[:20]} ML",
    }
    return labels.get(bet_type, bet_type)


def _collect_all_bets(analyzed: list[dict]) -> list[dict]:
    """Flatten all bets with metadata for ranking."""
    bets = []
    for a in analyzed:
        game = a["game"]
        tier = a["tier"]

        # Spread bets
        s = a.get("spread", {})
        if s.get("best_bet") == "HOME_SPREAD":
            bets.append({
                "description": f"{game['home_team'][:30]} {a['spread_line']:+.1f}",
                "type": "HOME_SPREAD",
                "line": f"{a['spread_line']:+.1f}" if a.get("spread_line") else "—",
                "model_prob": s["home_cover_prob"],
                "book_prob": 0.5238,
                "edge": s["home_edge"],
                "ev_pct": s.get("ev_pct", 0),
                "tier": tier,
            })
        elif s.get("best_bet") == "AWAY_SPREAD":
            line = -a["spread_line"] if a.get("spread_line") else None
            bets.append({
                "description": f"{game['away_team'][:30]} {line:+.1f}" if line else game["away_team"],
                "type": "AWAY_SPREAD",
                "line": f"{line:+.1f}" if line else "—",
                "model_prob": s["away_cover_prob"],
                "book_prob": 0.5238,
                "edge": s["away_edge"],
                "ev_pct": s.get("ev_pct", 0),
                "tier": tier,
            })

        # Totals bets
        t = a.get("total", {})
        if t.get("best_bet") == "OVER":
            bets.append({
                "description": f"{game['away_team'][:18]} @ {game['home_team'][:18]} OVER {t['total_line']}",
                "type": "OVER",
                "line": t["total_line"],
                "model_prob": t["over_prob"],
                "book_prob": 0.5238,
                "edge": t["over_edge"],
                "ev_pct": t.get("ev_pct", 0),
                "tier": tier,
            })
        elif t.get("best_bet") == "UNDER":
            bets.append({
                "description": f"{game['away_team'][:18]} @ {game['home_team'][:18]} UNDER {t['total_line']}",
                "type": "UNDER",
                "line": t["total_line"],
                "model_prob": t["under_prob"],
                "book_prob": 0.5238,
                "edge": t["under_edge"],
                "ev_pct": t.get("ev_pct", 0),
                "tier": tier,
            })
    return bets
