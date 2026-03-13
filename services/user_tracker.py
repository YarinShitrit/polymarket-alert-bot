from datetime import datetime, timezone
from database import Database, KnownUser
from api import DataAPIClient
import config


class UserTracker:
    def __init__(self, db: Database, data_client: DataAPIClient):
        self.db = db
        self.data_client = data_client

    async def is_new_user(self, user_address: str) -> bool:
        """
        Check if a user is considered "new" based on their trade history.

        A user is considered new if:
        1. They have fewer than NEW_USER_MAX_TRADES trades in their history
        2. They haven't been seen before (not in our database)
        """
        user_address = user_address.lower()

        # Check local database first
        known_user = await self.db.get_known_user(user_address)

        if known_user:
            # User is in our database, check their trade count
            return known_user.trade_count <= config.NEW_USER_MAX_TRADES

        # User not in database, fetch their trade history from API
        trades = await self.data_client.get_user_trade_history(user_address, limit=20)
        trade_count = len(trades)

        # Store user in database
        new_user = KnownUser(
            wallet_address=user_address,
            first_seen_at=datetime.now(timezone.utc),
            trade_count=trade_count
        )
        await self.db.add_known_user(new_user)

        # User is "new" if they have very few prior trades
        return trade_count <= config.NEW_USER_MAX_TRADES

    async def record_user(self, user_address: str, trade_count: int = None):
        """Record a user in the database."""
        user_address = user_address.lower()

        existing = await self.db.get_known_user(user_address)

        if existing:
            if trade_count is not None:
                await self.db.update_user_trade_count(user_address, trade_count)
        else:
            if trade_count is None:
                # Fetch trade count if not provided
                trades = await self.data_client.get_user_trade_history(user_address, limit=20)
                trade_count = len(trades)

            new_user = KnownUser(
                wallet_address=user_address,
                first_seen_at=datetime.now(timezone.utc),
                trade_count=trade_count
            )
            await self.db.add_known_user(new_user)

    async def get_user_info(self, user_address: str) -> KnownUser | None:
        """Get information about a known user."""
        return await self.db.get_known_user(user_address.lower())
