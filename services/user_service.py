"""User management service for multi-user support."""

from datetime import datetime, timedelta, timezone
from typing import Any

from core.logging import get_logger
from database.models import User, UserPreferences, UserWatchlist
import config

logger = get_logger(__name__)


class UserService:
    """Service for managing users and their preferences."""

    def __init__(self, db: Any):
        """
        Initialize user service.

        Args:
            db: Database instance (SQLite or PostgreSQL)
        """
        self.db = db

    async def get_or_create_user(
        self,
        telegram_chat_id: str,
        username: str | None = None,
    ) -> tuple[User, bool]:
        """
        Get existing user or create a new one.

        Args:
            telegram_chat_id: Telegram chat ID
            username: Telegram username (optional)

        Returns:
            Tuple of (User, created) where created is True if new user
        """
        existing = await self.db.get_user_by_telegram_id(telegram_chat_id)
        if existing:
            logger.debug("Found existing user", user_id=existing.id)
            return existing, False

        user = await self.db.create_user(telegram_chat_id, username)
        logger.info(
            "Created new user",
            user_id=user.id,
            telegram_chat_id=telegram_chat_id,
        )
        return user, True

    async def get_user(self, telegram_chat_id: str) -> User | None:
        """Get user by Telegram chat ID."""
        return await self.db.get_user_by_telegram_id(telegram_chat_id)

    async def get_user_preferences(self, user_id: int) -> UserPreferences | None:
        """Get user preferences."""
        return await self.db.get_user_preferences(user_id)

    async def update_preferences(
        self,
        user_id: int,
        **kwargs: Any,
    ) -> None:
        """
        Update user preferences.

        Args:
            user_id: User ID
            **kwargs: Preference fields to update
        """
        await self.db.update_user_preferences(user_id, **kwargs)
        logger.info(
            "Updated user preferences",
            user_id=user_id,
            updated_fields=list(kwargs.keys()),
        )

    async def set_bet_threshold(self, user_id: int, threshold: float) -> None:
        """Set user's bet threshold."""
        await self.update_preferences(user_id, bet_threshold=threshold)

    async def set_alert_frequency(self, user_id: int, frequency: str) -> None:
        """Set user's alert frequency (instant, hourly, daily)."""
        if frequency not in ("instant", "hourly", "daily"):
            raise ValueError(f"Invalid frequency: {frequency}")
        await self.update_preferences(user_id, alert_frequency=frequency)

    async def set_categories(self, user_id: int, categories: list[str]) -> None:
        """Set user's category filters."""
        await self.update_preferences(user_id, categories=categories)

    async def toggle_smart_money_alerts(self, user_id: int, enabled: bool) -> None:
        """Enable/disable smart money alerts."""
        await self.update_preferences(user_id, smart_money_alerts=enabled)

    async def toggle_whale_alerts(self, user_id: int, enabled: bool) -> None:
        """Enable/disable whale alerts."""
        await self.update_preferences(user_id, whale_alerts=enabled)

    async def toggle_momentum_alerts(self, user_id: int, enabled: bool) -> None:
        """Enable/disable momentum alerts."""
        await self.update_preferences(user_id, momentum_alerts=enabled)

    async def mute_user(self, user_id: int, duration_minutes: int) -> datetime:
        """
        Mute alerts for a user for specified duration.

        Args:
            user_id: User ID
            duration_minutes: Duration to mute in minutes

        Returns:
            datetime when mute expires
        """
        muted_until = datetime.now(timezone.utc) + timedelta(minutes=duration_minutes)
        await self.update_preferences(user_id, muted_until=muted_until)
        logger.info(
            "Muted user",
            user_id=user_id,
            muted_until=muted_until.isoformat(),
        )
        return muted_until

    async def unmute_user(self, user_id: int) -> None:
        """Unmute a user."""
        await self.update_preferences(user_id, muted_until=None)
        logger.info("Unmuted user", user_id=user_id)

    async def is_user_muted(self, user_id: int) -> bool:
        """Check if user is currently muted."""
        prefs = await self.get_user_preferences(user_id)
        if prefs and prefs.muted_until:
            return datetime.now(timezone.utc) < prefs.muted_until
        return False

    async def deactivate_user(self, user_id: int) -> None:
        """Deactivate a user (stop sending alerts)."""
        user = await self.db.get_user_by_id(user_id)
        if user:
            user.is_active = False
            await self.db.update_user(user)
        logger.info("Deactivated user", user_id=user_id)

    async def get_all_active_users(self) -> list[User]:
        """Get all active users."""
        return await self.db.get_all_active_users()

    async def get_users_for_alert(
        self,
        trade_amount: float,
        alert_type: str = "large_bet",
    ) -> list[tuple[User, UserPreferences]]:
        """
        Get users who should receive an alert based on their preferences.

        Args:
            trade_amount: Amount of the trade
            alert_type: Type of alert (large_bet, smart_money, whale, momentum)

        Returns:
            List of (User, UserPreferences) tuples
        """
        users = await self.get_all_active_users()
        result = []

        for user in users:
            prefs = await self.get_user_preferences(user.id)
            if not prefs:
                continue

            # Check if user is muted
            if prefs.is_muted():
                continue

            # Check alert type preferences
            if alert_type == "smart_money" and not prefs.smart_money_alerts:
                continue
            if alert_type == "whale" and not prefs.whale_alerts:
                continue
            if alert_type == "momentum" and not prefs.momentum_alerts:
                continue

            # Check bet threshold
            if trade_amount < prefs.bet_threshold:
                continue

            result.append((user, prefs))

        return result

    # ==================== Watchlist Operations ====================

    async def add_to_watchlist(
        self,
        user_id: int,
        watch_type: str,
        watch_value: str,
        label: str | None = None,
    ) -> UserWatchlist:
        """
        Add item to user's watchlist.

        Args:
            user_id: User ID
            watch_type: Type of watch ('wallet', 'market', 'keyword')
            watch_value: Value to watch (wallet address, condition_id, keyword)
            label: Optional friendly label

        Returns:
            Created watchlist item
        """
        item = await self.db.add_watchlist_item(
            user_id, watch_type, watch_value, label
        )
        logger.info(
            "Added watchlist item",
            user_id=user_id,
            watch_type=watch_type,
            watch_value=watch_value,
        )
        return item

    async def remove_from_watchlist(
        self,
        user_id: int,
        watch_type: str,
        watch_value: str,
    ) -> bool:
        """Remove item from user's watchlist."""
        success = await self.db.remove_watchlist_item(
            user_id, watch_type, watch_value
        )
        if success:
            logger.info(
                "Removed watchlist item",
                user_id=user_id,
                watch_type=watch_type,
                watch_value=watch_value,
            )
        return success

    async def get_watchlist(self, user_id: int) -> list[UserWatchlist]:
        """Get user's watchlist."""
        return await self.db.get_user_watchlist(user_id)

    async def check_watchlist_match(
        self,
        user_id: int,
        wallet_address: str | None = None,
        condition_id: str | None = None,
        market_title: str | None = None,
    ) -> list[UserWatchlist]:
        """
        Check if any watchlist items match the given criteria.

        Returns:
            List of matching watchlist items
        """
        watchlist = await self.get_watchlist(user_id)
        matches = []

        for item in watchlist:
            if item.watch_type == "wallet" and wallet_address:
                if item.watch_value.lower() == wallet_address.lower():
                    matches.append(item)

            elif item.watch_type == "market" and condition_id:
                if item.watch_value == condition_id:
                    matches.append(item)

            elif item.watch_type == "keyword" and market_title:
                if item.watch_value.lower() in market_title.lower():
                    matches.append(item)

        return matches
