from .db import Database
from .models import (
    KnownUser,
    TrackedMarket,
    SentAlert,
    User,
    UserPreferences,
    UserWatchlist,
    Wallet,
    Trade,
    Market,
    MarketHourlyStats,
    Alert,
    AlertType,
    TradeAPIResponse,
    MarketAPIResponse,
)

# PostgreSQL adapter (optional, requires asyncpg)
try:
    from .postgres import PostgresDatabase
except ImportError:
    PostgresDatabase = None

__all__ = [
    # Database adapters
    "Database",
    "PostgresDatabase",
    # Legacy models
    "KnownUser",
    "TrackedMarket",
    "SentAlert",
    # User models
    "User",
    "UserPreferences",
    "UserWatchlist",
    # Wallet models
    "Wallet",
    # Trade models
    "Trade",
    # Market models
    "Market",
    "MarketHourlyStats",
    # Alert models
    "Alert",
    "AlertType",
    # API response models
    "TradeAPIResponse",
    "MarketAPIResponse",
]
