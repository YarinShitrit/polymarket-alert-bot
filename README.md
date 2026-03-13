# Polymarket Alert Bot 🤖

A production-grade, multi-user Telegram bot that monitors [Polymarket](https://polymarket.com) in real-time and sends personalized alerts for large bets, smart money activity, whale movements, and market momentum spikes.

## Features

| Feature | Description |
|---|---|
| 🚨 **Large Bet Alerts** | Instant notifications for bets above your custom threshold (default $5,000) |
| 🧠 **Smart Money Tracking** | Alerts when wallets with >60% win rate make moves |
| 🐋 **Whale Monitoring** | Track top wallets by volume ($100k+) |
| 📈 **Momentum Detection** | Volume spike alerts when markets heat up |
| 👛 **Wallet Watchlist** | Follow specific wallets and get alerted on every trade |
| 🏪 **Market Watchlist** | Watch specific markets for unusual activity |
| 🏆 **Live Leaderboard** | Real-time smart money leaderboard by win rate |
| 🔕 **Mute / Snooze** | Pause alerts for 30m, 1h, 4h, 8h, or 24h |
| 👥 **Multi-user** | Each user gets independent preferences and watchlists |

## Bot Commands

```
/start          – Register and get started
/help           – Show all commands
/settings       – View and configure your alert settings
/threshold      – Set your minimum bet threshold (e.g. /threshold 10000)
/alerts         – Toggle smart money / whale / momentum alerts on or off
/watch          – Watch a wallet address (e.g. /watch 0x1234...)
/watchmarket    – Watch a market slug (e.g. /watchmarket will-trump-win)
/unwatch        – Remove a wallet or market from your watchlist
/watchlist      – View all items in your watchlist
/mute           – Pause all alerts (e.g. /mute 2h)
/unmute         – Resume alerts immediately
/stats          – View your account and alert statistics
/leaderboard    – Top smart money wallets by win rate
/status         – Bot and monitoring status
```

## Architecture

```
main.py                    # Entry point, async monitoring loop
config.py                  # All configuration from environment
├── core/
│   ├── logging.py         # Structured JSON logging (structlog)
│   ├── retry.py           # Exponential backoff & circuit breaker
│   ├── exceptions.py      # Custom exception hierarchy
│   └── health.py          # Health check endpoints (FastAPI)
├── api/
│   ├── gamma.py           # Gamma API – markets & events metadata
│   └── data.py            # Data API – trades & user history
├── services/
│   ├── market_tracker.py  # Market metadata & age tracking
│   ├── user_tracker.py    # Wallet activity tracking
│   ├── user_service.py    # Multi-user management
│   ├── wallet_tracker.py  # Win rate, volume & smart money detection
│   ├── smart_money.py     # Consensus analysis from smart money wallets
│   ├── momentum_detector.py # Volume spike detection
│   ├── alert_router.py    # Multi-user alert routing
│   ├── alert_service.py   # Telegram message delivery
│   └── telegram_bot.py    # Bot commands & inline keyboards
└── database/
    ├── models.py          # Pydantic data models
    ├── db.py              # SQLite adapter (development)
    └── postgres.py        # PostgreSQL adapter (production)
```

## Quick Start

### 1. Prerequisites

- Python 3.12+
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- PostgreSQL (production) or SQLite (development)

### 2. Install

```bash
git clone https://github.com/YarinShitrit/polymarket-alert-bot.git
cd polymarket-alert-bot
pip install -r requirements.txt
```

### 3. Configure

```bash
cp .env.example .env
```

Edit `.env` and set at minimum:

```env
TELEGRAM_BOT_TOKEN=your_bot_token_here
DATABASE_TYPE=sqlite        # or postgres
```

### 4. Run

```bash
# Development (SQLite)
python main.py

# Production (PostgreSQL)
DATABASE_TYPE=postgres DATABASE_URL=postgresql://user:pass@host/db python main.py
```

## Docker (Recommended for Production)

```bash
# Copy and configure environment
cp .env.example .env
# Edit .env with your values

# Start all services (bot + PostgreSQL + Redis)
docker-compose up -d

# View logs
docker-compose logs -f bot

# Stop
docker-compose down
```

## Configuration Reference

| Variable | Default | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | *(required)* | Bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | *(optional)* | Legacy single-user chat ID |
| `DATABASE_TYPE` | `sqlite` | `sqlite` or `postgres` |
| `DATABASE_URL` | `postgresql://...` | PostgreSQL connection string |
| `BET_THRESHOLD` | `5000` | Default minimum bet amount for alerts |
| `SMART_MONEY_MIN_WIN_RATE` | `60` | Min win rate % to qualify as smart money |
| `SMART_MONEY_MIN_BETS` | `10` | Min resolved bets for smart money ranking |
| `WHALE_VOLUME_THRESHOLD` | `100000` | Min total volume ($) to qualify as whale |
| `MOMENTUM_SPIKE_MULTIPLIER` | `3.0` | Volume multiplier to trigger momentum alert |
| `MOMENTUM_LOOKBACK_HOURS` | `24` | Hours to look back for baseline volume |
| `POLL_INTERVAL` | `60` | Seconds between trade fetches |
| `HEALTH_CHECK_PORT` | `8080` | Port for health check endpoints |

## Health Checks

When running, the bot exposes health endpoints on port 8080:

```
GET /health        # Full health check (DB, Telegram, APIs)
GET /health/live   # Kubernetes liveness probe
GET /health/ready  # Kubernetes readiness probe
```

## How Smart Money Works

1. **Track** every wallet that makes a trade on Polymarket
2. **Resolve** trade outcomes to build win/loss records per wallet
3. **Qualify** wallets with ≥10 resolved bets and ≥60% win rate as "smart money"
4. **Alert** users when a qualified wallet makes a new trade
5. **Consensus** — aggregate smart money positions per market to show directional bias

## How Momentum Detection Works

1. Every trade's volume is recorded into hourly buckets per market
2. The current hour's volume is compared against the 24h rolling average
3. If the spike exceeds the configured multiplier (default 3×), a momentum alert fires
4. Users with momentum alerts enabled receive an immediate notification

## Running Tests

```bash
# All tests
pytest tests/ -v

# Unit tests only
pytest tests/unit/ -v

# With coverage report
pytest tests/ -v --cov=. --cov-report=html
```

## External APIs Used

| API | Base URL | Purpose |
|---|---|---|
| Gamma API | `gamma-api.polymarket.com` | Markets and events metadata |
| Data API | `data-api.polymarket.com` | Trade data and user history |
| Telegram Bot API | `api.telegram.org` | Sending alerts and receiving commands |

## License

MIT
