# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Polymarket Alert Bot v2.0 - A production-grade multi-user monitoring platform for Polymarket that provides:
- Large bet alerts ($5000+ configurable threshold)
- Smart money wallet tracking (wallets with >60% win rate)
- Whale activity monitoring (top wallets by volume)
- Market momentum detection (volume spikes)
- Per-user customization via Telegram bot

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run the monitor (SQLite, development)
python main.py

# Run with PostgreSQL (production)
DATABASE_TYPE=postgres DATABASE_URL=postgresql://... python main.py

# Run with Docker
docker-compose up -d

# Run tests
pytest tests/ -v

# Run tests with coverage
pytest tests/ -v --cov=. --cov-report=html
```

## Configuration

Copy `.env.example` to `.env` and configure. Key settings:

### Required
- `TELEGRAM_BOT_TOKEN` - Bot token from @BotFather
- `TELEGRAM_CHAT_ID` - Your chat ID (legacy single-user mode)

### Database
- `DATABASE_TYPE` - 'sqlite' (default) or 'postgres'
- `DATABASE_URL` - PostgreSQL connection string

### Thresholds
- `BET_THRESHOLD` - Minimum bet amount (default: 5000)
- `SMART_MONEY_MIN_WIN_RATE` - Min win rate % (default: 60)
- `WHALE_VOLUME_THRESHOLD` - Min volume for whale (default: 100000)

## Architecture

```
main.py                    # Entry point, async monitoring loop
config.py                  # All configuration from environment
├── core/
│   ├── logging.py         # Structured JSON logging (structlog)
│   ├── retry.py           # Exponential backoff & circuit breaker
│   ├── exceptions.py      # Custom exception classes
│   └── health.py          # Health check endpoints (FastAPI)
├── api/
│   ├── gamma.py           # Gamma API - markets/events metadata
│   └── data.py            # Data API - trades, user history
├── services/
│   ├── market_tracker.py  # Tracks market age and metadata
│   ├── user_tracker.py    # Tracks user trade history
│   └── alert_service.py   # Sends Telegram alerts
├── database/
│   ├── models.py          # Pydantic models (User, Wallet, Trade, etc.)
│   ├── db.py              # SQLite adapter (legacy, development)
│   └── postgres.py        # PostgreSQL adapter (production)
└── tests/
    ├── conftest.py        # Pytest fixtures and factories
    └── unit/              # Unit tests
```

## Data Models

### Core Models (database/models.py)
- `User` - Multi-user support with Telegram chat ID
- `UserPreferences` - Per-user alert configuration
- `Wallet` - Wallet performance tracking (win rate, volume)
- `Trade` - Individual trade records
- `Market` - Market metadata with resolution tracking

### Key Computed Properties
- `Wallet.win_rate` - Winning trades / resolved trades * 100
- `Wallet.is_smart_money()` - Check if wallet meets smart money criteria

## Key Data Flow

1. **Trade Ingestion**: `DataAPIClient.get_large_trades()` polls for new trades
2. **Alert Matching**: Compare trades against user preferences
3. **Smart Money Detection**: Check if trader's wallet has >60% win rate
4. **Alert Dispatch**: Send to matching users via Telegram

## External APIs

- **Gamma API** (`gamma-api.polymarket.com`): Markets and events metadata
- **Data API** (`data-api.polymarket.com`): Trade data and user history
- **Telegram Bot API**: Sending alerts, receiving commands

## Testing

```bash
# Run all tests
pytest tests/ -v

# Run unit tests only
pytest tests/unit/ -v

# Run with coverage
pytest tests/ -v --cov=. --cov-report=html

# Run specific test file
pytest tests/unit/test_smart_money.py -v
```

## Docker Deployment

```bash
# Start all services
docker-compose up -d

# View logs
docker-compose logs -f bot

# Scale workers
docker-compose --profile workers up -d

# Stop all
docker-compose down
```

## Health Endpoints

When `HEALTH_CHECK_ENABLED=true`:
- `GET /health` - Full health check (database, Telegram, APIs)
- `GET /health/live` - Kubernetes liveness probe
- `GET /health/ready` - Kubernetes readiness probe

## Development Notes

- Use SQLite for development (`DATABASE_TYPE=sqlite`)
- Use PostgreSQL for production (`DATABASE_TYPE=postgres`)
- Structured logging outputs JSON in production (`LOG_JSON=true`)
- Health checks run on port 8080 by default
- Graceful shutdown on SIGTERM/SIGINT
