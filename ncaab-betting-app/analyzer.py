"""
Betting edge analyzer for NCAAB.

Key concepts:
  - Implied probability: convert American odds -> probability
  - Vig-free probability: remove the bookmaker's margin
  - Model probability: our estimate of true win chance
  - Edge: model_prob - implied_prob  (positive = value bet)
  - Expected Value (EV%): edge / (1 - model_prob)  * 100
"""

import math
from typing import Optional


# ---------------------------------------------------------------------------
# Odds Conversion Utilities
# ---------------------------------------------------------------------------

def american_to_decimal(american: int) -> float:
    """Convert American odds to decimal."""
    if american > 0:
        return (american / 100) + 1
    else:
        return (100 / abs(american)) + 1


def american_to_implied_prob(american: int) -> float:
    """Convert American odds to raw implied probability (includes vig)."""
    if american > 0:
        return 100 / (american + 100)
    else:
        return abs(american) / (abs(american) + 100)


def implied_prob_to_american(prob: float) -> int:
    """Convert probability to American odds."""
    if prob >= 0.5:
        return round(-prob / (1 - prob) * 100)
    else:
        return round((1 - prob) / prob * 100)


def remove_vig(prob_a: float, prob_b: float) -> tuple[float, float]:
    """
    Remove the bookmaker's vig to get fair (no-vig) probabilities.
    Uses the standard additive method.
    """
    total = prob_a + prob_b
    return prob_a / total, prob_b / total


def decimal_to_ev_percent(decimal_odds: float, true_prob: float) -> float:
    """Calculate EV% for a bet."""
    return (true_prob * decimal_odds - 1) * 100


# ---------------------------------------------------------------------------
# Win Probability Model (Elo-based)
# ---------------------------------------------------------------------------

# Simplified Elo model constants
ELO_BASE = 1500.0
HOME_ADVANTAGE = 70   # Elo points added for home court
NEUTRAL_SITE_ADJ = 0  # No adjustment for neutral sites

# Known Elo ratings seeded from historical performance (top 50 teams)
# These serve as starting priors; live records update them dynamically
_SEED_ELO: dict[str, float] = {
    "Duke Blue Devils": 1820, "Kansas Jayhawks": 1800, "Kentucky Wildcats": 1780,
    "North Carolina Tar Heels": 1760, "Gonzaga Bulldogs": 1750, "Houston Cougars": 1740,
    "Arizona Wildcats": 1720, "Tennessee Volunteers": 1710, "Auburn Tigers": 1700,
    "UCLA Bruins": 1695, "Villanova Wildcats": 1690, "Michigan State Spartans": 1685,
    "Alabama Crimson Tide": 1680, "Purdue Boilermakers": 1675, "Iowa State Cyclones": 1670,
    "Creighton Bluejays": 1665, "Baylor Bears": 1660, "Wisconsin Badgers": 1655,
    "St. John's Red Storm": 1650, "Florida Gators": 1645, "Texas Tech Red Raiders": 1640,
    "Ole Miss Rebels": 1635, "Mississippi State Bulldogs": 1625, "Oregon Ducks": 1620,
    "Michigan Wolverines": 1615, "Illinois Fighting Illini": 1610, "Indiana Hoosiers": 1605,
    "Louisville Cardinals": 1600, "Arkansas Razorbacks": 1595, "Memphis Tigers": 1590,
    "Cincinnati Bearcats": 1585, "Xavier Musketeers": 1580, "Marquette Golden Eagles": 1575,
    "Connecticut Huskies": 1740, "San Diego State Aztecs": 1570, "VCU Rams": 1555,
    "Colorado State Rams": 1545, "Utah State Aggies": 1540, "New Mexico Lobos": 1535,
    "BYU Cougars": 1530, "SMU Mustangs": 1525, "Wake Forest Demon Deacons": 1520,
    "Clemson Tigers": 1515, "Pittsburgh Panthers": 1510, "Notre Dame Fighting Irish": 1505,
    "Syracuse Orange": 1500, "Miami Hurricanes": 1495, "Florida State Seminoles": 1490,
    "Georgia Tech Yellow Jackets": 1485, "Virginia Cavaliers": 1480,
}


def _record_to_win_pct(record: str) -> Optional[float]:
    """Parse 'W-L' record string to win percentage."""
    try:
        if not record or "-" not in record:
            return None
        parts = record.split("-")
        w, l = int(parts[0]), int(parts[1])
        total = w + l
        return w / total if total > 0 else None
    except (ValueError, IndexError):
        return None


def estimate_elo(team_name: str, record: str = "") -> float:
    """
    Estimate team Elo from seeded values, adjusted by current record.
    Falls back to a record-based estimate if team not in seed list.
    """
    base = _SEED_ELO.get(team_name)
    if base is not None:
        win_pct = _record_to_win_pct(record)
        if win_pct is not None:
            # Small adjustment based on current season performance
            adjustment = (win_pct - 0.5) * 100
            return base + adjustment * 0.3
        return base

    # Unknown team: estimate from record
    win_pct = _record_to_win_pct(record)
    if win_pct is not None:
        return ELO_BASE + (win_pct - 0.5) * 400
    return ELO_BASE


def elo_win_probability(elo_home: float, elo_away: float,
                        home_advantage: float = HOME_ADVANTAGE,
                        neutral: bool = False) -> tuple[float, float]:
    """
    Return (home_win_prob, away_win_prob) using Elo formula.
    """
    adj = 0 if neutral else home_advantage
    diff = (elo_home + adj) - elo_away
    home_prob = 1 / (1 + 10 ** (-diff / 400))
    return home_prob, 1 - home_prob


# ---------------------------------------------------------------------------
# Spread Analysis
# ---------------------------------------------------------------------------

def spread_string_to_number(spread_str: Optional[str], home_team: str) -> Optional[float]:
    """
    Parse ESPN spread string like 'Alabama -6.5' or 'PICK' into a number
    from home team's perspective (negative = home favored).
    """
    if not spread_str:
        return None
    spread_str = spread_str.strip()
    if spread_str.upper() in ("PICK", "PK", "EVEN"):
        return 0.0
    try:
        parts = spread_str.rsplit(" ", 1)
        if len(parts) == 2:
            line = float(parts[1])
            team = parts[0]
            # If the named team is NOT the home team, the line is from away's
            # perspective — flip to make it home-centric
            if team.lower() not in home_team.lower():
                line = -line
            return line
        return None
    except (ValueError, IndexError):
        return None


def analyze_spread_edge(home_win_prob: float, spread_line: float,
                        typical_std: float = 11.5) -> dict:
    """
    Assess edge on the spread bet.

    spread_line: from home perspective (e.g. -7 means home -7)
    typical_std: typical std dev of college basketball scoring margin (~11.5 pts)

    Returns edge dict with recommendation.
    """
    import math

    # Convert spread to probability using normal distribution
    # P(home covers) = P(margin > spread) where margin ~ N(model_margin, std)
    # model_margin = (home_prob - 0.5) * 2 * std * sqrt(pi/8) * ... simplified:
    # Convert win probability to expected scoring margin using inverse normal
    # model_margin = Φ^-1(home_win_prob) * typical_std
    model_margin = _norm_ppf(home_win_prob) * typical_std

    # spread_line is from home's perspective (positive = home underdog, neg = home fav).
    # Home covers if actual_margin >= -spread_line, i.e., P(X >= -spread_line)
    # = Φ((model_margin + spread_line) / std)
    z = (model_margin + spread_line) / typical_std
    home_cover_prob = _norm_cdf(z)
    away_cover_prob = 1 - home_cover_prob

    # Vig-free line at -110/-110 (standard spread pricing)
    vig_free_cover = 0.5238  # -110 implied = 52.38%

    home_edge = home_cover_prob - vig_free_cover
    away_edge = away_cover_prob - vig_free_cover

    result = {
        "home_cover_prob": home_cover_prob,
        "away_cover_prob": away_cover_prob,
        "home_edge": home_edge,
        "away_edge": away_edge,
        "model_margin": model_margin,
    }

    if home_edge > 0.03:
        result["best_bet"] = "HOME_SPREAD"
        result["edge"] = home_edge
        result["ev_pct"] = decimal_to_ev_percent(american_to_decimal(-110), home_cover_prob)
    elif away_edge > 0.03:
        result["best_bet"] = "AWAY_SPREAD"
        result["edge"] = away_edge
        result["ev_pct"] = decimal_to_ev_percent(american_to_decimal(-110), away_cover_prob)
    else:
        result["best_bet"] = None
        result["edge"] = max(home_edge, away_edge)
        result["ev_pct"] = 0.0

    return result


# ---------------------------------------------------------------------------
# Totals Analysis
# ---------------------------------------------------------------------------

def analyze_total_edge(home_stats: dict, away_stats: dict,
                       total_line: Optional[float],
                       neutral: bool = False) -> dict:
    """
    Estimate expected combined score and compare to the posted total.
    Uses season pace and efficiency stats when available.
    """
    if total_line is None:
        return {"best_bet": None, "edge": 0, "ev_pct": 0, "model_total": None}

    # Attempt to use offensive/defensive rating if available
    home_ppg = _safe_stat(home_stats, ["pointsPerGame", "avgPoints", "pts"]) or 72.0
    away_ppg = _safe_stat(away_stats, ["pointsPerGame", "avgPoints", "pts"]) or 72.0
    home_opp_ppg = _safe_stat(home_stats, ["opponentPointsPerGame", "avgOpponentPoints"]) or 72.0
    away_opp_ppg = _safe_stat(away_stats, ["opponentPointsPerGame", "avgOpponentPoints"]) or 72.0

    # Simple model: average team offense vs average opponent defense
    home_proj = (home_ppg + away_opp_ppg) / 2
    away_proj = (away_ppg + home_opp_ppg) / 2
    model_total = home_proj + away_proj

    diff = model_total - total_line
    # ±2 pts = meaningful edge in totals
    edge_threshold = 2.0

    # Estimate probability using normal approximation (std ~14 for NCAAB totals)
    total_std = 14.0
    over_prob = 1 - _norm_cdf((total_line - model_total) / total_std)
    under_prob = 1 - over_prob

    vig_free_prob = 0.5238

    over_edge = over_prob - vig_free_prob
    under_edge = under_prob - vig_free_prob

    result = {
        "model_total": round(model_total, 1),
        "total_line": total_line,
        "diff": round(diff, 1),
        "over_prob": over_prob,
        "under_prob": under_prob,
        "over_edge": over_edge,
        "under_edge": under_edge,
    }

    if diff > edge_threshold and over_edge > 0.02:
        result["best_bet"] = "OVER"
        result["edge"] = over_edge
        result["ev_pct"] = decimal_to_ev_percent(american_to_decimal(-110), over_prob)
    elif diff < -edge_threshold and under_edge > 0.02:
        result["best_bet"] = "UNDER"
        result["edge"] = under_edge
        result["ev_pct"] = decimal_to_ev_percent(american_to_decimal(-110), under_prob)
    else:
        result["best_bet"] = None
        result["edge"] = max(over_edge, under_edge)
        result["ev_pct"] = 0.0

    return result


# ---------------------------------------------------------------------------
# Moneyline (H2H) Analysis from The Odds API
# ---------------------------------------------------------------------------

def analyze_moneyline_edge(home_model_prob: float, home_ml: int,
                            away_ml: int) -> dict:
    """Analyze moneyline edge given model probabilities and book odds."""
    home_implied = american_to_implied_prob(home_ml)
    away_implied = american_to_implied_prob(away_ml)
    home_fair, away_fair = remove_vig(home_implied, away_implied)

    home_edge = home_model_prob - home_fair
    away_edge = (1 - home_model_prob) - away_fair

    home_ev = decimal_to_ev_percent(american_to_decimal(home_ml), home_model_prob)
    away_ev = decimal_to_ev_percent(american_to_decimal(away_ml), 1 - home_model_prob)

    result = {
        "home_fair_prob": home_fair,
        "away_fair_prob": away_fair,
        "home_model_prob": home_model_prob,
        "away_model_prob": 1 - home_model_prob,
        "home_edge": home_edge,
        "away_edge": away_edge,
        "home_ev_pct": home_ev,
        "away_ev_pct": away_ev,
    }

    if home_edge > 0.03 and home_ev > 2:
        result["best_bet"] = "HOME_ML"
        result["edge"] = home_edge
        result["ev_pct"] = home_ev
    elif away_edge > 0.03 and away_ev > 2:
        result["best_bet"] = "AWAY_ML"
        result["edge"] = away_edge
        result["ev_pct"] = away_ev
    else:
        result["best_bet"] = None
        result["edge"] = max(home_edge, away_edge)
        result["ev_pct"] = max(home_ev, away_ev)

    return result


# ---------------------------------------------------------------------------
# Player Props Analysis
# ---------------------------------------------------------------------------

def analyze_player_prop(player_name: str, stat: str,
                        book_line: float, over_odds: int, under_odds: int,
                        season_avg: Optional[float],
                        recent_avg: Optional[float] = None,
                        opponent_rank_allowed: Optional[float] = None) -> dict:
    """
    Analyze a player prop bet.

    Uses season average and recent form to estimate true probability,
    then compares to implied probability from book odds.
    """
    if season_avg is None:
        return {"best_bet": None, "edge": 0, "ev_pct": 0}

    # Weight recent games more heavily
    if recent_avg is not None:
        model_avg = season_avg * 0.4 + recent_avg * 0.6
    else:
        model_avg = season_avg

    # Opponent adjustment (if we know how much they allow)
    if opponent_rank_allowed is not None:
        league_avg = season_avg  # assume player is league average for this
        opp_factor = opponent_rank_allowed / max(league_avg, 0.1)
        model_avg *= min(max(opp_factor, 0.7), 1.3)  # cap adjustment

    # Use Poisson approximation for discrete counting stats (pts, reb, ast, 3pm)
    # or Normal for points (higher values)
    if stat in ("pts", "points") and model_avg > 15:
        std = math.sqrt(model_avg) * 1.5  # empirical adjustment
        over_prob = 1 - _norm_cdf((book_line + 0.5 - model_avg) / std)
    else:
        # Poisson: P(X > line) = P(X >= line+1)
        over_prob = _poisson_over(model_avg, book_line)

    under_prob = 1 - over_prob

    over_implied = american_to_implied_prob(over_odds)
    under_implied = american_to_implied_prob(under_odds)
    over_fair, under_fair = remove_vig(over_implied, under_implied)

    over_edge = over_prob - over_fair
    under_edge = under_prob - under_fair

    over_ev = decimal_to_ev_percent(american_to_decimal(over_odds), over_prob)
    under_ev = decimal_to_ev_percent(american_to_decimal(under_odds), under_prob)

    result = {
        "player": player_name,
        "stat": stat,
        "line": book_line,
        "season_avg": season_avg,
        "model_avg": round(model_avg, 1),
        "over_prob": round(over_prob, 3),
        "under_prob": round(under_prob, 3),
        "over_fair": round(over_fair, 3),
        "under_fair": round(under_fair, 3),
        "over_edge": round(over_edge, 3),
        "under_edge": round(under_edge, 3),
        "over_ev_pct": round(over_ev, 1),
        "under_ev_pct": round(under_ev, 1),
    }

    if over_edge > 0.04 and over_ev > 3:
        result["best_bet"] = "OVER"
        result["edge"] = over_edge
        result["ev_pct"] = over_ev
    elif under_edge > 0.04 and under_ev > 3:
        result["best_bet"] = "UNDER"
        result["edge"] = under_edge
        result["ev_pct"] = under_ev
    else:
        result["best_bet"] = None
        result["edge"] = max(over_edge, under_edge)
        result["ev_pct"] = max(over_ev, under_ev)

    return result


# ---------------------------------------------------------------------------
# Full Game Analysis
# ---------------------------------------------------------------------------

def analyze_game(game: dict, home_stats: dict = None,
                 away_stats: dict = None) -> dict:
    """Run all analysis on a single game dict. Returns a comprehensive result."""
    home_stats = home_stats or {}
    away_stats = away_stats or {}

    home_elo = estimate_elo(game["home_team"], game.get("home_record", ""))
    away_elo = estimate_elo(game["away_team"], game.get("away_record", ""))

    home_win_prob, away_win_prob = elo_win_probability(
        home_elo, away_elo, neutral=game.get("neutral_site", False)
    )

    # Spread analysis
    spread_line = None
    if game.get("spread"):
        spread_line = spread_string_to_number(game["spread"], game["home_team"])

    spread_result = {}
    if spread_line is not None:
        spread_result = analyze_spread_edge(home_win_prob, spread_line)

    # Totals analysis
    total_line = game.get("total")
    total_result = analyze_total_edge(home_stats, away_stats, total_line)

    # Confidence tier
    max_edge = max(
        abs(spread_result.get("edge", 0)),
        abs(total_result.get("edge", 0)),
    )
    tier = _edge_to_tier(max_edge)

    return {
        "game": game,
        "home_elo": round(home_elo, 0),
        "away_elo": round(away_elo, 0),
        "home_win_prob": round(home_win_prob, 3),
        "away_win_prob": round(away_win_prob, 3),
        "home_ml_fair": implied_prob_to_american(home_win_prob),
        "away_ml_fair": implied_prob_to_american(away_win_prob),
        "spread_line": spread_line,
        "spread": spread_result,
        "total": total_result,
        "tier": tier,
        "has_edge": spread_result.get("best_bet") is not None or total_result.get("best_bet") is not None,
    }


def rank_games(analyzed: list[dict]) -> list[dict]:
    """Sort games by edge strength, best first."""
    def sort_key(g):
        edges = [
            abs(g["spread"].get("ev_pct", 0)),
            abs(g["total"].get("ev_pct", 0)),
        ]
        return max(edges)
    return sorted(analyzed, key=sort_key, reverse=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _norm_cdf(x: float) -> float:
    """Standard normal CDF using math.erf."""
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _norm_ppf(p: float) -> float:
    """Rational approximation of the normal quantile (inverse CDF)."""
    # Beasley-Springer-Moro algorithm
    p = max(1e-9, min(1 - 1e-9, p))
    if p < 0.5:
        sign, pp = -1, p
    else:
        sign, pp = 1, 1 - p
    t = math.sqrt(-2 * math.log(pp))
    c0, c1, c2 = 2.515517, 0.802853, 0.010328
    d1, d2, d3 = 1.432788, 0.189269, 0.001308
    num = c0 + c1 * t + c2 * t * t
    den = 1 + d1 * t + d2 * t * t + d3 * t * t * t
    return sign * (t - num / den)


def _poisson_over(lam: float, line: float) -> float:
    """P(Poisson(lam) > line) = P(X >= ceil(line+0.5))."""
    k = int(math.floor(line)) + 1
    # P(X < k) = sum P(X=i) for i in 0..k-1
    prob_under = 0.0
    log_lam = math.log(lam) if lam > 0 else -999
    log_fact = 0.0
    for i in range(k):
        if i > 0:
            log_fact += math.log(i)
        prob_under += math.exp(i * log_lam - lam - log_fact)
    return max(0.0, min(1.0, 1 - prob_under))


def _safe_stat(stats: dict, keys: list[str]) -> Optional[float]:
    """Try multiple stat key names, return first match."""
    for k in keys:
        v = stats.get(k)
        if v is not None:
            try:
                return float(v)
            except (ValueError, TypeError):
                continue
    return None


def _edge_to_tier(edge: float) -> str:
    if edge >= 0.08:
        return "A+"
    elif edge >= 0.06:
        return "A"
    elif edge >= 0.04:
        return "B+"
    elif edge >= 0.02:
        return "B"
    else:
        return "C"
