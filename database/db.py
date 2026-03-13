import aiosqlite
import json
from datetime import datetime, timezone
from typing import Optional
from .models import (
    KnownUser, TrackedMarket, SentAlert,
    User, UserPreferences, UserWatchlist, Wallet, Trade
)
import config


class Database:
    def __init__(self, db_path: str = None):
        self.db_path = db_path or config.DATABASE_PATH
        self._connection: Optional[aiosqlite.Connection] = None

    async def connect(self):
        self._connection = await aiosqlite.connect(self.db_path)
        await self._create_tables()

    async def close(self):
        if self._connection:
            await self._connection.close()
            self._connection = None

    async def _create_tables(self):
        await self._connection.executescript("""
            CREATE TABLE IF NOT EXISTS known_users (
                wallet_address TEXT PRIMARY KEY,
                first_seen_at TEXT NOT NULL,
                trade_count INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS tracked_markets (
                condition_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                event_slug TEXT
            );

            CREATE TABLE IF NOT EXISTS sent_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_address TEXT NOT NULL,
                condition_id TEXT NOT NULL,
                trade_id TEXT NOT NULL UNIQUE,
                amount REAL NOT NULL,
                sent_at TEXT NOT NULL
            );

            -- Multi-user tables
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_chat_id TEXT UNIQUE NOT NULL,
                username TEXT,
                linked_wallet TEXT,
                subscription_tier TEXT DEFAULT 'free',
                created_at TEXT,
                is_active INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS user_preferences (
                user_id INTEGER PRIMARY KEY REFERENCES users(id),
                bet_threshold REAL DEFAULT 5000,
                market_age_days INTEGER DEFAULT 7,
                new_user_max_trades INTEGER DEFAULT 3,
                alert_frequency TEXT DEFAULT 'instant',
                categories TEXT DEFAULT '[]',
                smart_money_alerts INTEGER DEFAULT 1,
                whale_alerts INTEGER DEFAULT 1,
                momentum_alerts INTEGER DEFAULT 1,
                muted_until TEXT
            );

            CREATE TABLE IF NOT EXISTS user_watchlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES users(id),
                watch_type TEXT NOT NULL,
                watch_value TEXT NOT NULL,
                label TEXT,
                created_at TEXT,
                UNIQUE(user_id, watch_type, watch_value)
            );

            CREATE TABLE IF NOT EXISTS wallets (
                address TEXT PRIMARY KEY,
                first_seen_at TEXT,
                total_trades INTEGER DEFAULT 0,
                total_volume REAL DEFAULT 0,
                winning_trades INTEGER DEFAULT 0,
                resolved_trades INTEGER DEFAULT 0,
                realized_pnl REAL DEFAULT 0,
                is_whale INTEGER DEFAULT 0,
                last_trade_at TEXT
            );

            CREATE TABLE IF NOT EXISTS trades (
                id TEXT PRIMARY KEY,
                wallet_address TEXT,
                condition_id TEXT,
                amount REAL NOT NULL,
                side TEXT NOT NULL,
                outcome TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                transaction_hash TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_sent_alerts_trade_id ON sent_alerts(trade_id);
            CREATE INDEX IF NOT EXISTS idx_tracked_markets_created ON tracked_markets(created_at);
            CREATE INDEX IF NOT EXISTS idx_users_chat_id ON users(telegram_chat_id);
            CREATE INDEX IF NOT EXISTS idx_wallets_volume ON wallets(total_volume);
            CREATE INDEX IF NOT EXISTS idx_trades_wallet ON trades(wallet_address);
            CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trades(timestamp);
        """)
        await self._connection.commit()

    # Known Users
    async def get_known_user(self, wallet_address: str) -> Optional[KnownUser]:
        async with self._connection.execute(
            "SELECT wallet_address, first_seen_at, trade_count FROM known_users WHERE wallet_address = ?",
            (wallet_address.lower(),)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return KnownUser(
                    wallet_address=row[0],
                    first_seen_at=datetime.fromisoformat(row[1]),
                    trade_count=row[2]
                )
        return None

    async def add_known_user(self, user: KnownUser):
        await self._connection.execute(
            "INSERT OR REPLACE INTO known_users (wallet_address, first_seen_at, trade_count) VALUES (?, ?, ?)",
            (user.wallet_address.lower(), user.first_seen_at.isoformat(), user.trade_count)
        )
        await self._connection.commit()

    async def update_user_trade_count(self, wallet_address: str, trade_count: int):
        await self._connection.execute(
            "UPDATE known_users SET trade_count = ? WHERE wallet_address = ?",
            (trade_count, wallet_address.lower())
        )
        await self._connection.commit()

    # Tracked Markets
    async def get_tracked_market(self, condition_id: str) -> Optional[TrackedMarket]:
        async with self._connection.execute(
            "SELECT condition_id, title, created_at, event_slug FROM tracked_markets WHERE condition_id = ?",
            (condition_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return TrackedMarket(
                    condition_id=row[0],
                    title=row[1],
                    created_at=datetime.fromisoformat(row[2]),
                    event_slug=row[3]
                )
        return None

    async def add_tracked_market(self, market: TrackedMarket):
        await self._connection.execute(
            "INSERT OR REPLACE INTO tracked_markets (condition_id, title, created_at, event_slug) VALUES (?, ?, ?, ?)",
            (market.condition_id, market.title, market.created_at.isoformat(), market.event_slug)
        )
        await self._connection.commit()

    async def get_recent_market_ids(self, since: datetime) -> set[str]:
        async with self._connection.execute(
            "SELECT condition_id FROM tracked_markets WHERE created_at >= ?",
            (since.isoformat(),)
        ) as cursor:
            rows = await cursor.fetchall()
            return {row[0] for row in rows}

    # Sent Alerts
    async def alert_exists(self, trade_id: str) -> bool:
        async with self._connection.execute(
            "SELECT 1 FROM sent_alerts WHERE trade_id = ?",
            (trade_id,)
        ) as cursor:
            return await cursor.fetchone() is not None

    async def add_sent_alert(self, alert: SentAlert):
        await self._connection.execute(
            "INSERT INTO sent_alerts (user_address, condition_id, trade_id, amount, sent_at) VALUES (?, ?, ?, ?, ?)",
            (alert.user_address.lower(), alert.condition_id, alert.trade_id, alert.amount, alert.sent_at.isoformat())
        )
        await self._connection.commit()

    # ==================== User Operations ====================

    async def get_user_by_chat_id(self, chat_id: str) -> Optional[User]:
        """Get user by Telegram chat ID."""
        async with self._connection.execute(
            "SELECT id, telegram_chat_id, username, linked_wallet, subscription_tier, created_at, is_active FROM users WHERE telegram_chat_id = ?",
            (chat_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return User(
                    id=row[0],
                    telegram_chat_id=row[1],
                    username=row[2],
                    linked_wallet=row[3],
                    subscription_tier=row[4],
                    created_at=datetime.fromisoformat(row[5]) if row[5] else None,
                    is_active=bool(row[6])
                )
        return None

    # Alias for compatibility
    async def get_user_by_telegram_id(self, chat_id: str) -> Optional[User]:
        """Get user by Telegram chat ID (alias)."""
        return await self.get_user_by_chat_id(chat_id)

    async def create_user(self, telegram_chat_id: str, username: str = None) -> User:
        """Create a new user and return the User object."""
        now = datetime.now(timezone.utc)
        cursor = await self._connection.execute(
            "INSERT INTO users (telegram_chat_id, username, subscription_tier, created_at, is_active) VALUES (?, ?, ?, ?, ?)",
            (telegram_chat_id, username, "free", now.isoformat(), 1)
        )
        await self._connection.commit()
        user_id = cursor.lastrowid

        # Create default preferences
        await self._connection.execute(
            "INSERT INTO user_preferences (user_id) VALUES (?)",
            (user_id,)
        )
        await self._connection.commit()

        return User(
            id=user_id,
            telegram_chat_id=telegram_chat_id,
            username=username,
            subscription_tier="free",
            created_at=now,
            is_active=True
        )

    async def update_user(self, user: User):
        """Update an existing user."""
        await self._connection.execute(
            "UPDATE users SET username = ?, linked_wallet = ?, subscription_tier = ?, is_active = ? WHERE id = ?",
            (user.username, user.linked_wallet, user.subscription_tier, 1 if user.is_active else 0, user.id)
        )
        await self._connection.commit()

    async def get_all_active_users(self) -> list[User]:
        """Get all active users."""
        async with self._connection.execute(
            "SELECT id, telegram_chat_id, username, linked_wallet, subscription_tier, created_at, is_active FROM users WHERE is_active = 1"
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                User(
                    id=row[0],
                    telegram_chat_id=row[1],
                    username=row[2],
                    linked_wallet=row[3],
                    subscription_tier=row[4],
                    created_at=datetime.fromisoformat(row[5]) if row[5] else None,
                    is_active=bool(row[6])
                )
                for row in rows
            ]

    # ==================== User Preferences ====================

    async def get_user_preferences(self, user_id: int) -> Optional[UserPreferences]:
        """Get user preferences."""
        async with self._connection.execute(
            "SELECT user_id, bet_threshold, market_age_days, new_user_max_trades, alert_frequency, categories, smart_money_alerts, whale_alerts, momentum_alerts, muted_until FROM user_preferences WHERE user_id = ?",
            (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return UserPreferences(
                    user_id=row[0],
                    bet_threshold=row[1],
                    market_age_days=row[2],
                    new_user_max_trades=row[3],
                    alert_frequency=row[4],
                    categories=json.loads(row[5]) if row[5] else [],
                    smart_money_alerts=bool(row[6]),
                    whale_alerts=bool(row[7]),
                    momentum_alerts=bool(row[8]),
                    muted_until=datetime.fromisoformat(row[9]) if row[9] else None
                )
        return None

    async def create_user_preferences(self, prefs: UserPreferences):
        """Create user preferences."""
        await self._connection.execute(
            "INSERT INTO user_preferences (user_id, bet_threshold, market_age_days, new_user_max_trades, alert_frequency, categories, smart_money_alerts, whale_alerts, momentum_alerts, muted_until) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                prefs.user_id,
                prefs.bet_threshold,
                prefs.market_age_days,
                prefs.new_user_max_trades,
                prefs.alert_frequency,
                json.dumps(prefs.categories),
                1 if prefs.smart_money_alerts else 0,
                1 if prefs.whale_alerts else 0,
                1 if prefs.momentum_alerts else 0,
                prefs.muted_until.isoformat() if prefs.muted_until else None
            )
        )
        await self._connection.commit()

    async def update_user_preferences(self, user_id: int, **kwargs):
        """Update user preferences with keyword arguments."""
        if not kwargs:
            return

        # Build dynamic update query
        updates = []
        values = []

        field_mapping = {
            "bet_threshold": ("bet_threshold", lambda v: v),
            "market_age_days": ("market_age_days", lambda v: v),
            "new_user_max_trades": ("new_user_max_trades", lambda v: v),
            "alert_frequency": ("alert_frequency", lambda v: v),
            "categories": ("categories", lambda v: json.dumps(v) if isinstance(v, list) else v),
            "smart_money_alerts": ("smart_money_alerts", lambda v: 1 if v else 0),
            "whale_alerts": ("whale_alerts", lambda v: 1 if v else 0),
            "momentum_alerts": ("momentum_alerts", lambda v: 1 if v else 0),
            "muted_until": ("muted_until", lambda v: v.isoformat() if v else None),
        }

        for key, value in kwargs.items():
            if key in field_mapping:
                col_name, transform = field_mapping[key]
                updates.append(f"{col_name} = ?")
                values.append(transform(value))

        if updates:
            values.append(user_id)
            query = f"UPDATE user_preferences SET {', '.join(updates)} WHERE user_id = ?"
            await self._connection.execute(query, values)
            await self._connection.commit()

    # ==================== Watchlist Operations ====================

    async def get_user_watchlist(self, user_id: int) -> list[UserWatchlist]:
        """Get user's watchlist items."""
        async with self._connection.execute(
            "SELECT id, user_id, watch_type, watch_value, label, created_at FROM user_watchlists WHERE user_id = ?",
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                UserWatchlist(
                    id=row[0],
                    user_id=row[1],
                    watch_type=row[2],
                    watch_value=row[3],
                    label=row[4],
                    created_at=datetime.fromisoformat(row[5]) if row[5] else None
                )
                for row in rows
            ]

    async def add_watchlist_item(
        self,
        user_id: int,
        watch_type: str,
        watch_value: str,
        label: str = None
    ) -> UserWatchlist:
        """Add item to user's watchlist."""
        now = datetime.now(timezone.utc)
        cursor = await self._connection.execute(
            "INSERT OR REPLACE INTO user_watchlists (user_id, watch_type, watch_value, label, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, watch_type, watch_value, label, now.isoformat())
        )
        await self._connection.commit()
        return UserWatchlist(
            id=cursor.lastrowid,
            user_id=user_id,
            watch_type=watch_type,
            watch_value=watch_value,
            label=label,
            created_at=now
        )

    async def remove_watchlist_item(self, user_id: int, watch_type: str, watch_value: str) -> bool:
        """Remove item from user's watchlist."""
        cursor = await self._connection.execute(
            "DELETE FROM user_watchlists WHERE user_id = ? AND watch_type = ? AND watch_value = ?",
            (user_id, watch_type, watch_value)
        )
        await self._connection.commit()
        return cursor.rowcount > 0

    # ==================== Wallet Operations ====================

    async def get_wallet(self, address: str) -> Optional[Wallet]:
        """Get wallet by address."""
        async with self._connection.execute(
            "SELECT address, first_seen_at, total_trades, total_volume, winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at FROM wallets WHERE address = ?",
            (address.lower(),)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return Wallet(
                    address=row[0],
                    first_seen_at=datetime.fromisoformat(row[1]) if row[1] else None,
                    total_trades=row[2],
                    total_volume=row[3],
                    winning_trades=row[4],
                    resolved_trades=row[5],
                    realized_pnl=row[6],
                    is_whale=bool(row[7]),
                    last_trade_at=datetime.fromisoformat(row[8]) if row[8] else None
                )
        return None

    async def upsert_wallet(self, wallet: Wallet):
        """Insert or update wallet."""
        await self._connection.execute(
            """INSERT INTO wallets (address, first_seen_at, total_trades, total_volume, winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(address) DO UPDATE SET
                   total_trades = excluded.total_trades,
                   total_volume = excluded.total_volume,
                   winning_trades = excluded.winning_trades,
                   resolved_trades = excluded.resolved_trades,
                   realized_pnl = excluded.realized_pnl,
                   is_whale = excluded.is_whale,
                   last_trade_at = excluded.last_trade_at""",
            (
                wallet.address.lower(),
                wallet.first_seen_at.isoformat() if wallet.first_seen_at else None,
                wallet.total_trades,
                wallet.total_volume,
                wallet.winning_trades,
                wallet.resolved_trades,
                wallet.realized_pnl,
                1 if wallet.is_whale else 0,
                wallet.last_trade_at.isoformat() if wallet.last_trade_at else None
            )
        )
        await self._connection.commit()

    async def get_top_wallets(self, limit: int = 10) -> list[Wallet]:
        """Get top wallets by volume."""
        return await self.get_top_wallets_by_volume(limit)

    async def get_top_wallets_by_volume(self, limit: int = 10) -> list[Wallet]:
        """Get top wallets by volume."""
        async with self._connection.execute(
            "SELECT address, first_seen_at, total_trades, total_volume, winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at FROM wallets ORDER BY total_volume DESC LIMIT ?",
            (limit,)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                Wallet(
                    address=row[0],
                    first_seen_at=datetime.fromisoformat(row[1]) if row[1] else None,
                    total_trades=row[2],
                    total_volume=row[3],
                    winning_trades=row[4],
                    resolved_trades=row[5],
                    realized_pnl=row[6],
                    is_whale=bool(row[7]),
                    last_trade_at=datetime.fromisoformat(row[8]) if row[8] else None
                )
                for row in rows
            ]

    async def get_smart_money_wallets(self, min_win_rate: float = 60.0, min_resolved: int = 10) -> list[Wallet]:
        """Get wallets that qualify as smart money."""
        async with self._connection.execute(
            """SELECT address, first_seen_at, total_trades, total_volume, winning_trades, resolved_trades, realized_pnl, is_whale, last_trade_at
               FROM wallets
               WHERE resolved_trades >= ?
               AND CAST(winning_trades AS REAL) / resolved_trades * 100 >= ?
               ORDER BY CAST(winning_trades AS REAL) / resolved_trades DESC""",
            (min_resolved, min_win_rate)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                Wallet(
                    address=row[0],
                    first_seen_at=datetime.fromisoformat(row[1]) if row[1] else None,
                    total_trades=row[2],
                    total_volume=row[3],
                    winning_trades=row[4],
                    resolved_trades=row[5],
                    realized_pnl=row[6],
                    is_whale=bool(row[7]),
                    last_trade_at=datetime.fromisoformat(row[8]) if row[8] else None
                )
                for row in rows
            ]

    # ==================== Trade Operations ====================

    async def add_trade(self, trade: Trade):
        """Add a trade record."""
        await self._connection.execute(
            """INSERT OR REPLACE INTO trades (id, wallet_address, condition_id, amount, side, outcome, timestamp, transaction_hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                trade.id,
                trade.wallet_address.lower(),
                trade.condition_id,
                trade.amount,
                trade.side,
                trade.outcome,
                trade.timestamp.isoformat(),
                trade.transaction_hash
            )
        )
        await self._connection.commit()

    async def get_wallet_trades(self, wallet_address: str, limit: int = 100) -> list[Trade]:
        """Get recent trades for a wallet."""
        async with self._connection.execute(
            """SELECT id, wallet_address, condition_id, amount, side, outcome, timestamp, transaction_hash
               FROM trades
               WHERE wallet_address = ?
               ORDER BY timestamp DESC
               LIMIT ?""",
            (wallet_address.lower(), limit)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                Trade(
                    id=row[0],
                    wallet_address=row[1],
                    condition_id=row[2],
                    amount=row[3],
                    side=row[4],
                    outcome=row[5],
                    timestamp=datetime.fromisoformat(row[6]),
                    transaction_hash=row[7]
                )
                for row in rows
            ]

    async def get_trade(self, trade_id: str) -> Optional[Trade]:
        """Get a trade by ID."""
        async with self._connection.execute(
            """SELECT id, wallet_address, condition_id, amount, side, outcome, timestamp, transaction_hash
               FROM trades
               WHERE id = ?""",
            (trade_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                return Trade(
                    id=row[0],
                    wallet_address=row[1],
                    condition_id=row[2],
                    amount=row[3],
                    side=row[4],
                    outcome=row[5],
                    timestamp=datetime.fromisoformat(row[6]),
                    transaction_hash=row[7]
                )
        return None

    async def get_trades_for_market(self, condition_id: str, limit: int = 500) -> list[Trade]:
        """Get all trades for a specific market."""
        async with self._connection.execute(
            """SELECT id, wallet_address, condition_id, amount, side, outcome, timestamp, transaction_hash
               FROM trades WHERE condition_id = ? ORDER BY timestamp DESC LIMIT ?""",
            (condition_id, limit)
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                Trade(
                    id=row[0],
                    wallet_address=row[1],
                    condition_id=row[2],
                    amount=row[3],
                    side=row[4],
                    outcome=row[5],
                    timestamp=datetime.fromisoformat(row[6]),
                    transaction_hash=row[7]
                )
                for row in rows
            ]

    async def get_top_wallets(self, limit: int = 100) -> list:
        """Alias for get_top_wallets_by_volume."""
        return await self.get_top_wallets_by_volume(limit)

    async def get_user_by_chat_id(self, chat_id: str):
        """Alias for get_user_by_telegram_id."""
        return await self.get_user_by_telegram_id(chat_id)

    async def get_user_by_id(self, user_id: int):
        """Get a user by their integer ID."""
        async with self._connection.execute(
            "SELECT id, telegram_chat_id, username, linked_wallet, subscription_tier, created_at, is_active FROM users WHERE id = ?",
            (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if row:
                from .models import User
                return User(
                    id=row[0],
                    telegram_chat_id=row[1],
                    username=row[2],
                    linked_wallet=row[3],
                    subscription_tier=row[4],
                    created_at=datetime.fromisoformat(row[5]) if row[5] else None,
                    is_active=bool(row[6])
                )
        return None

    async def update_user(self, user) -> None:
        """Update an existing user."""
        await self._connection.execute(
            "UPDATE users SET username = ?, linked_wallet = ?, subscription_tier = ?, is_active = ? WHERE id = ?",
            (user.username, user.linked_wallet, user.subscription_tier, 1 if user.is_active else 0, user.id)
        )
        await self._connection.commit()
