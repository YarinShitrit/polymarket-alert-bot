"""Integration tests for database operations."""

import asyncio
from datetime import datetime, timezone

import pytest

from database.db import Database
from database.models import KnownUser, TrackedMarket, SentAlert


@pytest.fixture
async def db():
    """Create an in-memory database for testing."""
    database = Database(":memory:")
    await database.connect()
    yield database
    await database.close()


class TestDatabaseConnection:
    """Tests for database connection."""

    @pytest.mark.asyncio
    async def test_connect_and_close(self):
        """Test database connection lifecycle."""
        db = Database(":memory:")
        await db.connect()
        assert db._connection is not None
        await db.close()
        assert db._connection is None

    @pytest.mark.asyncio
    async def test_tables_created(self, db):
        """Test that required tables are created."""
        # This implicitly tests that tables were created during connect()
        # Try to query each table
        async with db._connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ) as cursor:
            tables = await cursor.fetchall()
            table_names = [t[0] for t in tables]

        assert "known_users" in table_names
        assert "tracked_markets" in table_names
        assert "sent_alerts" in table_names


class TestKnownUserOperations:
    """Tests for known user database operations."""

    @pytest.mark.asyncio
    async def test_add_and_get_user(self, db):
        """Test adding and retrieving a user."""
        user = KnownUser(
            wallet_address="0x1234567890abcdef",
            first_seen_at=datetime.now(timezone.utc),
            trade_count=5,
        )
        await db.add_known_user(user)

        retrieved = await db.get_known_user("0x1234567890abcdef")

        assert retrieved is not None
        assert retrieved.wallet_address == "0x1234567890abcdef"
        assert retrieved.trade_count == 5

    @pytest.mark.asyncio
    async def test_user_address_normalized(self, db):
        """Test that user addresses are normalized to lowercase."""
        user = KnownUser(
            wallet_address="0xABCDEF",
            first_seen_at=datetime.now(timezone.utc),
        )
        await db.add_known_user(user)

        # Should find with any case
        retrieved = await db.get_known_user("0xABCDEF")
        assert retrieved is not None

        retrieved = await db.get_known_user("0xabcdef")
        assert retrieved is not None

    @pytest.mark.asyncio
    async def test_update_trade_count(self, db):
        """Test updating user trade count."""
        user = KnownUser(
            wallet_address="0x1234",
            first_seen_at=datetime.now(timezone.utc),
            trade_count=5,
        )
        await db.add_known_user(user)

        await db.update_user_trade_count("0x1234", 10)

        retrieved = await db.get_known_user("0x1234")
        assert retrieved.trade_count == 10

    @pytest.mark.asyncio
    async def test_get_nonexistent_user(self, db):
        """Test getting a user that doesn't exist."""
        retrieved = await db.get_known_user("0xnonexistent")
        assert retrieved is None


class TestTrackedMarketOperations:
    """Tests for tracked market database operations."""

    @pytest.mark.asyncio
    async def test_add_and_get_market(self, db):
        """Test adding and retrieving a market."""
        market = TrackedMarket(
            condition_id="cond123",
            title="Test Market",
            created_at=datetime.now(timezone.utc),
            event_slug="test-event",
        )
        await db.add_tracked_market(market)

        retrieved = await db.get_tracked_market("cond123")

        assert retrieved is not None
        assert retrieved.condition_id == "cond123"
        assert retrieved.title == "Test Market"
        assert retrieved.event_slug == "test-event"

    @pytest.mark.asyncio
    async def test_get_recent_market_ids(self, db):
        """Test getting recent market IDs."""
        now = datetime.now(timezone.utc)

        # Add recent market
        recent = TrackedMarket(
            condition_id="recent1",
            title="Recent Market",
            created_at=now,
        )
        await db.add_tracked_market(recent)

        # Get markets since yesterday
        from datetime import timedelta
        since = now - timedelta(days=1)
        market_ids = await db.get_recent_market_ids(since)

        assert "recent1" in market_ids


class TestSentAlertOperations:
    """Tests for sent alert database operations."""

    @pytest.mark.asyncio
    async def test_add_and_check_alert(self, db):
        """Test adding and checking alert existence."""
        alert = SentAlert(
            user_address="0x1234",
            condition_id="cond123",
            trade_id="trade456",
            amount=5000.0,
            sent_at=datetime.now(timezone.utc),
        )
        await db.add_sent_alert(alert)

        exists = await db.alert_exists("trade456")
        assert exists is True

    @pytest.mark.asyncio
    async def test_alert_not_exists(self, db):
        """Test checking for non-existent alert."""
        exists = await db.alert_exists("nonexistent")
        assert exists is False

    @pytest.mark.asyncio
    async def test_duplicate_alert_prevented(self, db):
        """Test that duplicate alerts are handled."""
        alert1 = SentAlert(
            user_address="0x1234",
            condition_id="cond123",
            trade_id="trade456",
            amount=5000.0,
            sent_at=datetime.now(timezone.utc),
        )
        await db.add_sent_alert(alert1)

        # Adding same alert again should not raise
        # (due to UNIQUE constraint, it will be ignored or replaced)
        alert2 = SentAlert(
            user_address="0x5678",
            condition_id="cond999",
            trade_id="trade456",  # Same trade_id
            amount=10000.0,
            sent_at=datetime.now(timezone.utc),
        )
        # This should not raise an exception
        try:
            await db.add_sent_alert(alert2)
        except Exception:
            pass  # Expected due to UNIQUE constraint

        # Original alert should still exist
        exists = await db.alert_exists("trade456")
        assert exists is True
