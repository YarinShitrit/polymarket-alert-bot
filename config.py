"""Application configuration loaded from environment variables."""

import os
from typing import Optional

from dotenv import load_dotenv

load_dotenv()


def _get_bool(key: str, default: bool = False) -> bool:
    """Get boolean value from environment variable."""
    value = os.getenv(key, str(default)).lower()
    return value in ("true", "1", "yes", "on")


def _get_list(key: str, default: str = "") -> list[str]:
    """Get list from comma-separated environment variable."""
    value = os.getenv(key, default)
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


# ==================== Application Settings ====================

APP_NAME = os.getenv("APP_NAME", "polymarket-bot")
APP_VERSION = os.getenv("APP_VERSION", "2.0.0")
DEBUG = _get_bool("DEBUG", False)
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_JSON = _get_bool("LOG_JSON", True)

# ==================== API URLs ====================

GAMMA_API_URL = os.getenv("GAMMA_API_URL", "https://gamma-api.polymarket.com")
DATA_API_URL = os.getenv("DATA_API_URL", "https://data-api.polymarket.com")

# ==================== Polling Settings ====================

POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "60"))

# ==================== Alert Thresholds ====================

BET_THRESHOLD = float(os.getenv("BET_THRESHOLD", "5000"))
NEW_MARKET_DAYS = int(os.getenv("NEW_MARKET_DAYS", "7"))
NEW_USER_MAX_TRADES = int(os.getenv("NEW_USER_MAX_TRADES", "3"))

# ==================== Telegram Configuration ====================

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# ==================== Database Configuration ====================

# Database type: 'sqlite' or 'postgres'
DATABASE_TYPE = os.getenv("DATABASE_TYPE", "sqlite")

# SQLite settings (legacy)
DATABASE_PATH = os.getenv("DATABASE_PATH", "polymarket_alerts.db")

# PostgreSQL settings
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/polymarket",
)
DB_POOL_MIN_SIZE = int(os.getenv("DB_POOL_MIN_SIZE", "5"))
DB_POOL_MAX_SIZE = int(os.getenv("DB_POOL_MAX_SIZE", "20"))

# ==================== Redis Configuration ====================

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# ==================== Smart Money Settings ====================

SMART_MONEY_MIN_WIN_RATE = float(os.getenv("SMART_MONEY_MIN_WIN_RATE", "60"))
SMART_MONEY_MIN_BETS = int(os.getenv("SMART_MONEY_MIN_BETS", "10"))

# ==================== Whale Settings ====================

WHALE_VOLUME_THRESHOLD = float(os.getenv("WHALE_VOLUME_THRESHOLD", "100000"))
WHALE_TOP_COUNT = int(os.getenv("WHALE_TOP_COUNT", "100"))

# ==================== Momentum Detection ====================

MOMENTUM_SPIKE_MULTIPLIER = float(os.getenv("MOMENTUM_SPIKE_MULTIPLIER", "3.0"))
MOMENTUM_LOOKBACK_HOURS = int(os.getenv("MOMENTUM_LOOKBACK_HOURS", "24"))

# ==================== Health Check Settings ====================

HEALTH_CHECK_PORT = int(os.getenv("HEALTH_CHECK_PORT", "8080"))
HEALTH_CHECK_ENABLED = _get_bool("HEALTH_CHECK_ENABLED", True)

# ==================== API Server Settings ====================

API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", "8000"))
API_ENABLED = _get_bool("API_ENABLED", False)

# ==================== Worker Settings ====================

# Market resolution checker interval (seconds)
RESOLUTION_CHECK_INTERVAL = int(os.getenv("RESOLUTION_CHECK_INTERVAL", "3600"))

# Wallet stats update interval (seconds)
WALLET_STATS_INTERVAL = int(os.getenv("WALLET_STATS_INTERVAL", "300"))

# Digest sender intervals
HOURLY_DIGEST_ENABLED = _get_bool("HOURLY_DIGEST_ENABLED", True)
DAILY_DIGEST_ENABLED = _get_bool("DAILY_DIGEST_ENABLED", True)

# ==================== Rate Limiting ====================

API_RATE_LIMIT_REQUESTS = int(os.getenv("API_RATE_LIMIT_REQUESTS", "100"))
API_RATE_LIMIT_WINDOW = int(os.getenv("API_RATE_LIMIT_WINDOW", "60"))

# ==================== Retry Settings ====================

MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
RETRY_BASE_DELAY = float(os.getenv("RETRY_BASE_DELAY", "1.0"))
RETRY_MAX_DELAY = float(os.getenv("RETRY_MAX_DELAY", "60.0"))

# ==================== Subscription Tiers ====================

# Features available per tier
TIER_FEATURES = {
    "free": {
        "max_watchlist_items": 5,
        "smart_money_alerts": True,
        "whale_alerts": True,
        "momentum_alerts": False,
        "api_access": False,
        "webhooks": False,
    },
    "pro": {
        "max_watchlist_items": 50,
        "smart_money_alerts": True,
        "whale_alerts": True,
        "momentum_alerts": True,
        "api_access": True,
        "webhooks": True,
    },
    "enterprise": {
        "max_watchlist_items": -1,  # unlimited
        "smart_money_alerts": True,
        "whale_alerts": True,
        "momentum_alerts": True,
        "api_access": True,
        "webhooks": True,
    },
}


def get_tier_features(tier: str) -> dict:
    """Get features for a subscription tier."""
    return TIER_FEATURES.get(tier, TIER_FEATURES["free"])


def validate_config() -> list[str]:
    """
    Validate configuration and return list of errors.

    Returns:
        List of error messages (empty if valid)
    """
    errors = []

    # Check required Telegram config for alerts
    if not TELEGRAM_BOT_TOKEN:
        errors.append("TELEGRAM_BOT_TOKEN not set - bot will not start")

    # Validate database config
    if DATABASE_TYPE == "postgres" and not DATABASE_URL:
        errors.append("DATABASE_URL required when DATABASE_TYPE=postgres")

    # Validate thresholds
    if BET_THRESHOLD < 0:
        errors.append("BET_THRESHOLD must be non-negative")

    if NEW_MARKET_DAYS < 1:
        errors.append("NEW_MARKET_DAYS must be at least 1")

    if POLL_INTERVAL < 10:
        errors.append("POLL_INTERVAL should be at least 10 seconds")

    return errors
