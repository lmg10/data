# NCAAB Betting Edge Finder

A Python CLI tool that finds the best spreads, totals, and player prop edges for today's college basketball slate.

## Features

- **Today's full NCAAB slate** — fetched live from ESPN's public API
- **Elo-based win probability model** — seeded with historical team strength, adjusted by current record
- **Spread edge detection** — normal distribution model to find covers with positive EV
- **Totals edge detection** — projected scoring vs posted line using team pace/efficiency
- **Moneyline fair value** — vig-free fair odds vs book prices
- **Player props analysis** — compares season averages to prop lines (requires Odds API key)
- **AP Rankings** — automatically labels ranked teams
- **Rich terminal UI** — color-coded edge tiers, EV%, and best bet labels

## Setup

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. (Optional) Add your Odds API key for live odds + props
cp .env.example .env
# Edit .env and add your key from https://the-odds-api.com
```

## Usage

```bash
# Analyze today's slate
python main.py

# Analyze a specific date
python main.py --date 2026-03-15

# Include player props (requires Odds API key)
python main.py --props

# Show top 10 edges (default: 8)
python main.py --top 10

# Only show bets with EV% >= 3
python main.py --min-ev 3.0

# Provide API key directly
python main.py --api-key YOUR_KEY_HERE --props
```

## How It Works

### Win Probability
Uses an Elo rating system seeded with historical team strength. Each team's Elo is adjusted by their current win percentage. Home court advantage = +70 Elo points.

### Spread Edge
Converts Elo win probability into an expected scoring margin using a normal distribution (σ ≈ 11.5 pts). Compares P(home covers) to the book's vig-free probability (52.38% at -110).

### Totals Edge
Projects combined scoring using each team's offensive output vs opponent's defensive average. Compared to the posted total via normal distribution (σ ≈ 14 pts).

### EV% Formula
```
EV% = (model_prob × decimal_odds - 1) × 100
```
Positive EV% means the bet is profitable in the long run (before variance).

### Edge Tiers
| Tier | Edge |
|------|------|
| A+   | ≥8%  |
| A    | ≥6%  |
| B+   | ≥4%  |
| B    | ≥2%  |
| C    | <2%  |

## Data Sources

| Source | What it provides | API Key Required? |
|--------|-----------------|-------------------|
| ESPN public API | Games, scores, team stats, rankings | No |
| The Odds API | Live sportsbook odds, player props | Yes (free tier) |

## Disclaimer

This tool is for educational and entertainment purposes only. Gambling involves risk. Never bet more than you can afford to lose. Edge calculations are model estimates and are not guaranteed.
