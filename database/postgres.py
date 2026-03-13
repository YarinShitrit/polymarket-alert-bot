"""PostgreSQL database adapter with connection pooling."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

import asyncpg

from core.logging import get_logger
from core.exceptions import DatabaseError
from core.retry import retry_with_backoff, RetryConfig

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
)

logger = get_logger(__name__)


# Retry configuration for database operations
DB_RETRY_CONFIG = RetryConfig(
    max_retries=3,
    base_delay=0.5,
    max_delay=10.0,
    retryable_exceptions=(
        asyncpg.PostgresConnectionError,
        asyncpg.InterfaceError,
        ConnectionError,
    ),
)


class PostgresDatabase:
    """PostgreSQL database adapter with connection pooling."""

    def __init__(
        self,
        database_url: str,
        min_pool_size: int = 5,
        max_pool_size: int = 20,
    ):
        self.database_url = database_url
        self.min_pool_size = min_pool_size
        self.max_pool_size = max_pool_size
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        """Initialize the connection pool."""
        try:
            self._pool = await asyncpg.create_pool(
                self.database_url,
                min_size=self.min_pool_size,
                max_size=self.max_pool_size,
                command_timeout=30,
            )
            logger.info(
                "PostgreSQL connection pool created",
                min_size=self.min_pool_size,
                max_size=self.max_pool_size,
            )
            await self._create_tables()
        except Exception as e:
            logger.error("Failed to connect to PostgreSQL", error=str(e))
            raise DatabaseError(f"Failed to connect to PostgreSQL: {e}")

    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            logger.info("PostgreSQL connection pool closed")

    async def health_check(self) -> bool:
        """Check if database connection is healthy."""
        if not self._pool:
            return False
        try:
            async with self._pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            return True
        except Exception:
            return False

    @asynccontextmanager
    async def acquire(self) -> AsyncGenerator[asyncpg.Connection, None]:
        """Acquire a connection from the pool."""
        if not self._pool:
            raise DatabaseError("Database pool not initialized")
        async with self._pool.acquire() as conn:
            yield conn

    async def _create_tables(self) -> None:
        """Create all required tables."""
        async with self.acquire() as conn:
            await conn.execute("""
                -- Users and Authentication
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    telegram_chat_id TEXT UNIQUE NOT NULL,
                    username TEXT,
                    linked_wallet TEXT,
                    subscription_tier TEXT DEFAULT 'free',
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    is_active BOOLEAN DEFAULT TRUE
                );

                CREATE TABLE IF NOT EXISTS user_preferences (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    bet_threshold REAL DEFAULT 5000,
                    market_age_days INTEGER DEFAULT 7,
                    new_user_max_trades INTEGER DEFAULT 3,
                    alert_frequency TEXT DEFAULT 'instant',
                    categories JSONB DEFAULT '[]',
                    smart_money_alerts BOOLEAN DEFAULT TRUE,
                    whale_alerts BOOLEAN DEFAULT TRUE,
                    momentum_alerts BOOLEAN DEFAULT TRUE,
                    muted_until TIMESTAMPTZ
                );

                CREATE TABLE IF NOT EXISTS user_watchlists (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                    watch_type TEXT NOT NULL,
                    watch_value TEXT NOT NULL,
                    label TEXT,
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    UNIQUE(user_id, watch_type, watch_value)
                );

                -- Legacy tables (for backward compatibility)
                CREATE TABLE IF NOT EXISTS known_users (
                    wallet_address TEXT PRIMARY KEY,
                    first_seen_at TIMESTAMPTZ NOT NULL,
                    trade_count INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS tracked_markets (
                    condition_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL,
                    event_slug TEXT
                );

                CREATE TABLE IF NOT EXISTS sent_alerts (
                    id SERIAL PRIMARY KEY,
                    user_address TEXT NOT NULL,
                    condition_id TEXT NOT NULL,
                    trade_id TEXT NOT NULL UNIQUE,
                    amount REAL NOT NULL,
                    sent_at TIMESTAMPTZ NOT NULL,
                    user_id INTEGER REFERENCES users(id),
                    alert_type TEXT DEFAULT 'large_bet'
                );

                -- Market Data
                CREATE TABLE IF NOT EXISTS markets (
                    condition_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    event_slug TEXT,
                    category TEXT,
                    created_at TIMESTAMPTZ,
                    resolved_at TIMESTAMPTZ,
                    winning_outcome TEXT,
                    total_volume REAL DEFAULT 0,
                    last_updated_at TIMESTAMPTZ DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS market_hourly_stats (
                    condition_id TEXT REFERENCES markets(condition_id) ON DELETE CASCADE,
                    hour_bucket TIMESTAMPTZ,
                    trade_count INTEGER DEFAULT 0,
                    volume REAL DEFAULT 0,
                    yes_volume REAL DEFAULT 0,
                    no_volume REAL DEFAULT 0,
                    PRIMARY KEY (condition_id, hour_bucket)
                );

                -- Wallet Performance
                CREATE TABLE IF NOT EXISTS wallets (
                    address TEXT PRIMARY KEY,
                    first_seen_at TIMESTAMPTZ DEFAULT NOW(),
                    total_trades INTEGER DEFAULT 0,
                    total_volume REAL DEFAULT 0,
                    winning_trades INTEGER DEFAULT 0,
                    resolved_trades INTEGER DEFAULT 0,
                    realized_pnl REAL DEFAULT 0,
                    is_whale BOOLEAN DEFAULT FALSE,
                    last_trade_at TIMESTAMPTZ
                );

                -- Trade History
                CREATE TABLE IF NOT EXISTS trades (
                    id TEXT PRIMARY KEY,
                    wallet_address TEXT REFERENCES wallets(address),
                    condition_id TEXT,
                    amount REAL NOT NULL,
                    side TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    timestamp TIMESTAMPTZ NOT NULL,
                    transaction_hash TEXT
                );

                -- Indexes
                CREATE INDEX IF NOT EXISTS idx_sent_alerts_trade_id ON sent_alerts(trade_id);
                CREATE INDEX IF NOT EXISTS idx_tracked_markets_created ON tracked_markets(created_at);
                CREATE INDEX IF NOT EXISTS idx_users_telegram ON users(telegram_chat_id);
                CREATE INDEX IF NOT EXISTS idx_trades_wallet ON trades(wallet_address);
                CREATE INDEX IF NOT EXISTS idx_trades_market ON trades(condition_id);
                CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trades(timestamp);
                CREATE INDEX IF NOT EXISTS idx_wallets_volume ON wallets(total_volume DESC);
                CREATE INDEX IF NOT EXISTS idx_markets_created ON markets(created_at);
            """)
            logger.info("Database tables created/verified")

    # ==================== User Operations ====================

    async def get_user_by_telegram_id(self, telegram_chat_id: str) -> User | None:
        """Get a user by their Telegram chat ID."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, telegram_chat_id, username, linked_wallet,
                       subscription_tier, created_at, is_active
                FROM users WHERE telegram_chat_id = $1
                """,
                telegram_chat_id,
            )
            if row:
                return User(
                    id=row["id"],
                    telegram_chat_id=row["telegram_chat_id"],
                    username=row["username"],
                    linked_wallet=row["linked_wallet"],
                    subscription_tier=row["subscription_tier"],
                    created_at=row["created_at"],
                    is_active=row["is_active"],
                )
            return None

    async def create_user(self, telegram_chat_id: str, username: str | None = None) -> User:
        """Create a new user."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO users (telegram_chat_id, username)
                VALUES ($1, $2)
                ON CONFLICT (telegram_chat_id) DO UPDATE SET username = $2
                RETURNING id, telegram_chat_id, username, linked_wallet,
                          subscription_tier, created_at, is_active
                """,
                telegram_chat_id,
                username,
            )
            user = User(
                id=row["id"],
                telegram_chat_id=row["telegram_chat_id"],
                username=row["username"],
                linked_wallet=row["linked_wallet"],
                subscription_tier=row["subscription_tier"],
                created_at=row["created_at"],
                is_active=row["is_active"],
            )
            # Create default preferences
            await conn.execute(
                """
                INSERT INTO user_preferences (user_id)
                VALUES ($1)
                ON CONFLICT (user_id) DO NOTHING
                """,
                user.id,
            )
            return user

    async def get_user_preferences(self, user_id: int) -> UserPreferences | None:
        """Get user preferences."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT user_id, bet_threshold, market_age_days, new_user_max_trades,
                       alert_frequency, categories, smart_money_alerts, whale_alerts,
                       momentum_alerts, muted_until
                FROM user_preferences WHERE user_id = $1
                """,
                user_id,
            )
            if row:
                return UserPreferences(
                    user_id=row["user_id"],
                    bet_threshold=row["bet_threshold"],
                    market_age_days=row["market_age_days"],
                    new_user_max_trades=row["new_user_max_trades"],
                    alert_frequency=row["alert_frequency"],
                    categories=row["categories"] or [],
                    smart_money_alerts=row["smart_money_alerts"],
                    whale_alerts=row["whale_alerts"],
                    momentum_alerts=row["momentum_alerts"],
                    muted_until=row["muted_until"],
                )
            return None

    async def update_user_preferences(
        self,
        user_id: int,
        **kwargs: Any,
    ) -> None:
        """Update user preferences."""
        if not kwargs:
            return

        # Build dynamic update query
        set_clauses = []
        values = []
        for i, (key, value) in enumerate(kwargs.items(), start=1):
            set_clauses.append(f"{key} = ${i}")
            values.append(value)

        values.append(user_id)
        query = f"""
            UPDATE user_preferences
            SET {', '.join(set_clauses)}
            WHERE user_id = ${len(values)}
        """

        async with self.acquire() as conn:
            await conn.execute(query, *values)

    async def get_all_active_users(self) -> list[User]:
        """Get all active users."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, telegram_chat_id, username, linked_wallet,
                       subscription_tier, created_at, is_active
                FROM users WHERE is_active = TRUE
                """
            )
            return [
                User(
                    id=row["id"],
                    telegram_chat_id=row["telegram_chat_id"],
                    username=row["username"],
                    linked_wallet=row["linked_wallet"],
                    subscription_tier=row["subscription_tier"],
                    created_at=row["created_at"],
                    is_active=row["is_active"],
                )
                for row in rows
            ]

    # ==================== Watchlist Operations ====================

    async def add_watchlist_item(
        self,
        user_id: int,
        watch_type: str,
        watch_value: str,
        label: str | None = None,
    ) -> UserWatchlist:
        """Add an item to user's watchlist."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO user_watchlists (user_id, watch_type, watch_value, label)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (user_id, watch_type, watch_value) DO UPDATE SET label = $4
                RETURNING id, user_id, watch_type, watch_value, label, created_at
                """,
                user_id,
                watch_type,
                watch_value,
                label,
            )
            return UserWatchlist(
                id=row["id"],
                user_id=row["user_id"],
                watch_type=row["watch_type"],
                watch_value=row["watch_value"],
                label=row["label"],
                created_at=row["created_at"],
            )

    async def get_user_watchlist(self, user_id: int) -> list[UserWatchlist]:
        """Get all watchlist items for a user."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id, watch_type, watch_value, label, created_at
                FROM user_watchlists WHERE user_id = $1
                ORDER BY created_at DESC
                """,
                user_id,
            )
            return [
                UserWatchlist(
                    id=row["id"],
                    user_id=row["user_id"],
                    watch_type=row["watch_type"],
                    watch_value=row["watch_value"],
                    label=row["label"],
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    async def remove_watchlist_item(
        self,
        user_id: int,
        watch_type: str,
        watch_value: str,
    ) -> bool:
        """Remove an item from user's watchlist."""
        async with self.acquire() as conn:
            result = await conn.execute(
                """
                DELETE FROM user_watchlists
                WHERE user_id = $1 AND watch_type = $2 AND watch_value = $3
                """,
                user_id,
                watch_type,
                watch_value,
            )
            return result == "DELETE 1"

    # ==================== Legacy Operations (backward compatibility) ====================

    async def get_known_user(self, wallet_address: str) -> KnownUser | None:
        """Get a known user by wallet address (legacy)."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT wallet_address, first_seen_at, trade_count
                FROM known_users WHERE wallet_address = $1
                """,
                wallet_address.lower(),
            )
            if row:
                return KnownUser(
                    wallet_address=row["wallet_address"],
                    first_seen_at=row["first_seen_at"],
                    trade_count=row["trade_count"],
                )
            return None

    async def add_known_user(self, user: KnownUser) -> None:
        """Add or update a known user (legacy)."""
        async with self.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO known_users (wallet_address, first_seen_at, trade_count)
                VALUES ($1, $2, $3)
                ON CONFLICT (wallet_address) DO UPDATE SET
                    first_seen_at = $2, trade_count = $3
                """,
                user.wallet_address.lower(),
                user.first_seen_at,
                user.trade_count,
            )

    async def update_user_trade_count(self, wallet_address: str, trade_count: int) -> None:
        """Update trade count for a known user (legacy)."""
        async with self.acquire() as conn:
            await conn.execute(
                """
                UPDATE known_users SET trade_count = $1
                WHERE wallet_address = $2
                """,
                trade_count,
                wallet_address.lower(),
            )

    async def get_tracked_market(self, condition_id: str) -> TrackedMarket | None:
        """Get a tracked market (legacy)."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT condition_id, title, created_at, event_slug
                FROM tracked_markets WHERE condition_id = $1
                """,
                condition_id,
            )
            if row:
                return TrackedMarket(
                    condition_id=row["condition_id"],
                    title=row["title"],
                    created_at=row["created_at"],
                    event_slug=row["event_slug"],
                )
            return None

    async def add_tracked_market(self, market: TrackedMarket) -> None:
        """Add or update a tracked market (legacy)."""
        async with self.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO tracked_markets (condition_id, title, created_at, event_slug)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (condition_id) DO UPDATE SET
                    title = $2, created_at = $3, event_slug = $4
                """,
                market.condition_id,
                market.title,
                market.created_at,
                market.event_slug,
            )

    async def get_recent_market_ids(self, since: datetime) -> set[str]:
        """Get condition IDs for markets created since a date (legacy)."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT condition_id FROM tracked_markets
                WHERE created_at >= $1
                """,
                since,
            )
            return {row["condition_id"] for row in rows}

    async def alert_exists(self, trade_id: str) -> bool:
        """Check if an alert was already sent for a trade (legacy)."""
        async with self.acquire() as conn:
            row = await conn.fetchval(
                """
                SELECT 1 FROM sent_alerts WHERE trade_id = $1
                """,
                trade_id,
            )
            return row is not None

    async def add_sent_alert(self, alert: SentAlert) -> None:
        """Record a sent alert (legacy)."""
        async with self.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO sent_alerts (user_address, condition_id, trade_id, amount, sent_at)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (trade_id) DO NOTHING
                """,
                alert.user_address.lower(),
                alert.condition_id,
                alert.trade_id,
                alert.amount,
                alert.sent_at,
            )

    # ==================== Wallet Operations ====================

    async def get_wallet(self, address: str) -> Wallet | None:
        """Get wallet by address."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT address, first_seen_at, total_trades, total_volume,
                       winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at
                FROM wallets WHERE address = $1
                """,
                address.lower(),
            )
            if row:
                return Wallet(
                    address=row["address"],
                    first_seen_at=row["first_seen_at"],
                    total_trades=row["total_trades"],
                    total_volume=row["total_volume"],
                    winning_trades=row["winning_trades"],
                    resolved_trades=row["resolved_trades"],
                    realized_pnl=row["realized_pnl"],
                    is_whale=row["is_whale"],
                    last_trade_at=row["last_trade_at"],
                )
            return None

    async def upsert_wallet(self, wallet: Wallet) -> None:
        """Insert or update a wallet."""
        async with self.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO wallets (
                    address, first_seen_at, total_trades, total_volume,
                    winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT (address) DO UPDATE SET
                    total_trades = $3, total_volume = $4,
                    winning_trades = $5, resolved_trades = $6,
                    realized_pnl = $7, is_whale = $8, last_trade_at = $9
                """,
                wallet.address.lower(),
                wallet.first_seen_at,
                wallet.total_trades,
                wallet.total_volume,
                wallet.winning_trades,
                wallet.resolved_trades,
                wallet.realized_pnl,
                wallet.is_whale,
                wallet.last_trade_at,
            )

    async def get_top_wallets_by_volume(self, limit: int = 100) -> list[Wallet]:
        """Get top wallets by total volume."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT address, first_seen_at, total_trades, total_volume,
                       winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at
                FROM wallets
                ORDER BY total_volume DESC
                LIMIT $1
                """,
                limit,
            )
            return [
                Wallet(
                    address=row["address"],
                    first_seen_at=row["first_seen_at"],
                    total_trades=row["total_trades"],
                    total_volume=row["total_volume"],
                    winning_trades=row["winning_trades"],
                    resolved_trades=row["resolved_trades"],
                    realized_pnl=row["realized_pnl"],
                    is_whale=row["is_whale"],
                    last_trade_at=row["last_trade_at"],
                )
                for row in rows
            ]

    async def get_smart_money_wallets(
        self,
        min_win_rate: float = 60.0,
        min_resolved_bets: int = 10,
    ) -> list[Wallet]:
        """Get wallets meeting smart money criteria. min_win_rate is a percentage (0-100)."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT address, first_seen_at, total_trades, total_volume,
                       winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at
                FROM wallets
                WHERE resolved_trades >= $1
                  AND (winning_trades::float / NULLIF(resolved_trades, 0) * 100) >= $2
                ORDER BY (winning_trades::float / NULLIF(resolved_trades, 0)) DESC
                """,
                min_resolved_bets,
                min_win_rate,
            )
            return [
                Wallet(
                    address=row["address"],
                    first_seen_at=row["first_seen_at"],
                    total_trades=row["total_trades"],
                    total_volume=row["total_volume"],
                    winning_trades=row["winning_trades"],
                    resolved_trades=row["resolved_trades"],
                    realized_pnl=row["realized_pnl"],
                    is_whale=row["is_whale"],
                    last_trade_at=row["last_trade_at"],
                )
                for row in rows
            ]

    async def get_top_wallets(self, limit: int = 100) -> list[Wallet]:
        """Alias for get_top_wallets_by_volume."""
        return await self.get_top_wallets_by_volume(limit)

    async def get_user_by_chat_id(self, chat_id: str) -> User | None:
        """Alias for get_user_by_telegram_id."""
        return await self.get_user_by_telegram_id(chat_id)

    async def get_user_by_id(self, user_id: int) -> User | None:
        """Get a user by their integer ID."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, telegram_chat_id, username, linked_wallet,
                       subscription_tier, created_at, is_active
                FROM users WHERE id = $1
                """,
                user_id,
            )
            if row:
                return User(
                    id=row["id"],
                    telegram_chat_id=row["telegram_chat_id"],
                    username=row["username"],
                    linked_wallet=row["linked_wallet"],
                    subscription_tier=row["subscription_tier"],
                    created_at=row["created_at"],
                    is_active=row["is_active"],
                )
            return None

    async def update_user(self, user: User) -> None:
        """Update an existing user."""
        async with self.acquire() as conn:
            await conn.execute(
                """
                UPDATE users SET username = $1, linked_wallet = $2,
                    subscription_tier = $3, is_active = $4
                WHERE id = $5
                """,
                user.username,
                user.linked_wallet,
                user.subscription_tier,
                user.is_active,
                user.id,
            )

    # ==================== Trade Operations ====================

    async def add_trade(self, trade: Trade) -> None:
        """Add a trade record."""
        async with self.acquire() as conn:
            # Ensure wallet exists
            await conn.execute(
                """
                INSERT INTO wallets (address) VALUES ($1)
                ON CONFLICT (address) DO NOTHING
                """,
                trade.wallet_address.lower(),
            )
            # Add trade
            await conn.execute(
                """
                INSERT INTO trades (id, wallet_address, condition_id, amount, side, outcome, timestamp, transaction_hash)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ON CONFLICT (id) DO NOTHING
                """,
                trade.id,
                trade.wallet_address.lower(),
                trade.condition_id,
                trade.amount,
                trade.side,
                trade.outcome,
                trade.timestamp,
                trade.transaction_hash,
            )
            # Update wallet stats
            await conn.execute(
                """
                UPDATE wallets SET
                    total_trades = total_trades + 1,
                    total_volume = total_volume + $2,
                    last_trade_at = $3,
                    is_whale = (total_volume + $2) >= 100000
                WHERE address = $1
                """,
                trade.wallet_address.lower(),
                trade.amount,
                trade.timestamp,
            )

    async def get_wallet_trades(
        self,
        wallet_address: str,
        limit: int = 100,
    ) -> list[Trade]:
        """Get trades for a wallet."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, wallet_address, condition_id, amount, side, outcome, timestamp, transaction_hash
                FROM trades
                WHERE wallet_address = $1
                ORDER BY timestamp DESC
                LIMIT $2
                """,
                wallet_address.lower(),
                limit,
            )
            return [
                Trade(
                    id=row["id"],
                    wallet_address=row["wallet_address"],
                    condition_id=row["condition_id"],
                    amount=row["amount"],
                    side=row["side"],
                    outcome=row["outcome"],
                    timestamp=row["timestamp"],
                    transaction_hash=row["transaction_hash"],
                )
                for row in rows
            ]

    async def get_trades_for_market(
        self,
        condition_id: str,
        limit: int = 500,
    ) -> list[Trade]:
        """Get all trades for a specific market."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, wallet_address, condition_id, amount, side, outcome,
                       timestamp, transaction_hash
                FROM trades
                WHERE condition_id = $1
                ORDER BY timestamp DESC
                LIMIT $2
                """,
                condition_id,
                limit,
            )
            return [
                Trade(
                    id=row["id"],
                    wallet_address=row["wallet_address"],
                    condition_id=row["condition_id"],
                    amount=row["amount"],
                    side=row["side"],
                    outcome=row["outcome"],
                    timestamp=row["timestamp"],
                    transaction_hash=row["transaction_hash"],
                )
                for row in rows
            ]

    # ==================== Market Operations ====================

    async def upsert_market(self, market: Market) -> None:
        """Insert or update a market."""
        async with self.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO markets (
                    condition_id, title, event_slug, category, created_at,
                    resolved_at, winning_outcome, total_volume, last_updated_at
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW())
                ON CONFLICT (condition_id) DO UPDATE SET
                    title = $2, event_slug = $3, category = $4,
                    resolved_at = $6, winning_outcome = $7,
                    total_volume = $8, last_updated_at = NOW()
                """,
                market.condition_id,
                market.title,
                market.event_slug,
                market.category,
                market.created_at,
                market.resolved_at,
                market.winning_outcome,
                market.total_volume,
            )

    async def get_market(self, condition_id: str) -> Market | None:
        """Get a market by condition ID."""
        async with self.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT condition_id, title, event_slug, category, created_at,
                       resolved_at, winning_outcome, total_volume, last_updated_at
                FROM markets WHERE condition_id = $1
                """,
                condition_id,
            )
            if row:
                return Market(
                    condition_id=row["condition_id"],
                    title=row["title"],
                    event_slug=row["event_slug"],
                    category=row["category"],
                    created_at=row["created_at"],
                    resolved_at=row["resolved_at"],
                    winning_outcome=row["winning_outcome"],
                    total_volume=row["total_volume"],
                    last_updated_at=row["last_updated_at"],
                )
            return None

    async def get_unresolved_markets(self) -> list[Market]:
        """Get all markets that haven't been resolved yet."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT condition_id, title, event_slug, category, created_at,
                       resolved_at, winning_outcome, total_volume, last_updated_at
                FROM markets
                WHERE resolved_at IS NULL
                ORDER BY created_at DESC
                """
            )
            return [
                Market(
                    condition_id=row["condition_id"],
                    title=row["title"],
                    event_slug=row["event_slug"],
                    category=row["category"],
                    created_at=row["created_at"],
                    resolved_at=row["resolved_at"],
                    winning_outcome=row["winning_outcome"],
                    total_volume=row["total_volume"],
                    last_updated_at=row["last_updated_at"],
                )
                for row in rows
            ]

    # ==================== Market Hourly Stats ====================

    async def update_market_hourly_stats(
        self,
        condition_id: str,
        hour_bucket: datetime,
        trade_count: int,
        volume: float,
        yes_volume: float,
        no_volume: float,
        market_title: str | None = None,
    ) -> None:
        """Update hourly stats for a market. Creates market entry if missing."""
        async with self.acquire() as conn:
            # Ensure market exists (required by FK constraint)
            await conn.execute(
                """
                INSERT INTO markets (condition_id, title)
                VALUES ($1, $2)
                ON CONFLICT (condition_id) DO NOTHING
                """,
                condition_id,
                market_title or condition_id,
            )
            await conn.execute(
                """
                INSERT INTO market_hourly_stats (
                    condition_id, hour_bucket, trade_count, volume, yes_volume, no_volume
                ) VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (condition_id, hour_bucket) DO UPDATE SET
                    trade_count = market_hourly_stats.trade_count + $3,
                    volume = market_hourly_stats.volume + $4,
                    yes_volume = market_hourly_stats.yes_volume + $5,
                    no_volume = market_hourly_stats.no_volume + $6
                """,
                condition_id,
                hour_bucket,
                trade_count,
                volume,
                yes_volume,
                no_volume,
            )

    async def get_market_hourly_stats(
        self,
        condition_id: str,
        hours: int = 24,
    ) -> list[MarketHourlyStats]:
        """Get hourly stats for a market."""
        async with self.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT condition_id, hour_bucket, trade_count, volume, yes_volume, no_volume
                FROM market_hourly_stats
                WHERE condition_id = $1
                  AND hour_bucket >= NOW() - make_interval(hours => $2)
                ORDER BY hour_bucket DESC
                """,
                condition_id,
                hours,
            )
            return [
                MarketHourlyStats(
                    condition_id=row["condition_id"],
                    hour_bucket=row["hour_bucket"],
                    trade_count=row["trade_count"],
                    volume=row["volume"],
                    yes_volume=row["yes_volume"],
                    no_volume=row["no_volume"],
                )
                for row in rows
            ]
