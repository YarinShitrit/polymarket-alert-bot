"""Unit tests for user service."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from database.models import User, UserPreferences, UserWatchlist
from services.user_service import UserService


class MockDatabase:
    """Mock database for testing."""

    def __init__(self):
        self.users = {}
        self.preferences = {}
        self.watchlists = {}
        self._user_id_counter = 0

    async def get_user_by_telegram_id(self, telegram_chat_id: str) -> User | None:
        return self.users.get(telegram_chat_id)

    async def create_user(self, telegram_chat_id: str, username: str | None) -> User:
        self._user_id_counter += 1
        user = User(
            id=self._user_id_counter,
            telegram_chat_id=telegram_chat_id,
            username=username,
            created_at=datetime.now(timezone.utc),
        )
        self.users[telegram_chat_id] = user
        # Create default preferences
        self.preferences[user.id] = UserPreferences(user_id=user.id)
        return user

    async def get_user_preferences(self, user_id: int) -> UserPreferences | None:
        return self.preferences.get(user_id)

    async def update_user_preferences(self, user_id: int, **kwargs) -> None:
        prefs = self.preferences.get(user_id)
        if prefs:
            for key, value in kwargs.items():
                setattr(prefs, key, value)

    async def get_all_active_users(self) -> list[User]:
        return [u for u in self.users.values() if u.is_active]

    async def add_watchlist_item(
        self, user_id: int, watch_type: str, watch_value: str, label: str | None
    ) -> UserWatchlist:
        item = UserWatchlist(
            id=len(self.watchlists) + 1,
            user_id=user_id,
            watch_type=watch_type,
            watch_value=watch_value,
            label=label,
            created_at=datetime.now(timezone.utc),
        )
        key = (user_id, watch_type, watch_value)
        self.watchlists[key] = item
        return item

    async def get_user_watchlist(self, user_id: int) -> list[UserWatchlist]:
        return [w for w in self.watchlists.values() if w.user_id == user_id]

    async def remove_watchlist_item(
        self, user_id: int, watch_type: str, watch_value: str
    ) -> bool:
        key = (user_id, watch_type, watch_value)
        if key in self.watchlists:
            del self.watchlists[key]
            return True
        return False


@pytest.fixture
def mock_db():
    """Create mock database."""
    return MockDatabase()


@pytest.fixture
def user_service(mock_db):
    """Create user service with mock database."""
    return UserService(mock_db)


class TestUserRegistration:
    """Tests for user registration."""

    @pytest.mark.asyncio
    async def test_create_new_user(self, user_service):
        """Test creating a new user."""
        user, created = await user_service.get_or_create_user(
            "123456789", "test_user"
        )

        assert created is True
        assert user.telegram_chat_id == "123456789"
        assert user.username == "test_user"

    @pytest.mark.asyncio
    async def test_get_existing_user(self, user_service):
        """Test getting an existing user."""
        # Create user first
        user1, _ = await user_service.get_or_create_user("123456789", "test_user")

        # Get same user again
        user2, created = await user_service.get_or_create_user("123456789", "test_user")

        assert created is False
        assert user2.id == user1.id

    @pytest.mark.asyncio
    async def test_default_preferences_created(self, user_service):
        """Test that default preferences are created for new users."""
        user, _ = await user_service.get_or_create_user("123456789")

        prefs = await user_service.get_user_preferences(user.id)

        assert prefs is not None
        assert prefs.bet_threshold == 5000.0
        assert prefs.alert_frequency == "instant"
        assert prefs.smart_money_alerts is True


class TestUserPreferences:
    """Tests for user preference management."""

    @pytest.mark.asyncio
    async def test_set_bet_threshold(self, user_service):
        """Test setting bet threshold."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.set_bet_threshold(user.id, 10000)

        prefs = await user_service.get_user_preferences(user.id)
        assert prefs.bet_threshold == 10000

    @pytest.mark.asyncio
    async def test_set_alert_frequency(self, user_service):
        """Test setting alert frequency."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.set_alert_frequency(user.id, "hourly")

        prefs = await user_service.get_user_preferences(user.id)
        assert prefs.alert_frequency == "hourly"

    @pytest.mark.asyncio
    async def test_invalid_alert_frequency(self, user_service):
        """Test that invalid alert frequency raises error."""
        user, _ = await user_service.get_or_create_user("123456789")

        with pytest.raises(ValueError):
            await user_service.set_alert_frequency(user.id, "weekly")

    @pytest.mark.asyncio
    async def test_toggle_smart_money_alerts(self, user_service):
        """Test toggling smart money alerts."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.toggle_smart_money_alerts(user.id, False)

        prefs = await user_service.get_user_preferences(user.id)
        assert prefs.smart_money_alerts is False


class TestMuting:
    """Tests for mute functionality."""

    @pytest.mark.asyncio
    async def test_mute_user(self, user_service):
        """Test muting a user."""
        user, _ = await user_service.get_or_create_user("123456789")

        muted_until = await user_service.mute_user(user.id, 60)  # 60 minutes

        assert muted_until > datetime.now(timezone.utc)

        is_muted = await user_service.is_user_muted(user.id)
        assert is_muted is True

    @pytest.mark.asyncio
    async def test_unmute_user(self, user_service):
        """Test unmuting a user."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.mute_user(user.id, 60)
        await user_service.unmute_user(user.id)

        is_muted = await user_service.is_user_muted(user.id)
        assert is_muted is False


class TestWatchlist:
    """Tests for watchlist functionality."""

    @pytest.mark.asyncio
    async def test_add_wallet_to_watchlist(self, user_service):
        """Test adding a wallet to watchlist."""
        user, _ = await user_service.get_or_create_user("123456789")

        item = await user_service.add_to_watchlist(
            user.id,
            "wallet",
            "0x1234567890abcdef1234567890abcdef12345678",
            "Test Wallet",
        )

        assert item.watch_type == "wallet"
        assert item.watch_value == "0x1234567890abcdef1234567890abcdef12345678"
        assert item.label == "Test Wallet"

    @pytest.mark.asyncio
    async def test_add_market_to_watchlist(self, user_service):
        """Test adding a market to watchlist."""
        user, _ = await user_service.get_or_create_user("123456789")

        item = await user_service.add_to_watchlist(
            user.id,
            "market",
            "btc-100k-2024",
        )

        assert item.watch_type == "market"
        assert item.watch_value == "btc-100k-2024"

    @pytest.mark.asyncio
    async def test_remove_from_watchlist(self, user_service):
        """Test removing from watchlist."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.add_to_watchlist(user.id, "wallet", "0x1234")
        removed = await user_service.remove_from_watchlist(user.id, "wallet", "0x1234")

        assert removed is True

        watchlist = await user_service.get_watchlist(user.id)
        assert len(watchlist) == 0

    @pytest.mark.asyncio
    async def test_get_watchlist(self, user_service):
        """Test getting user's watchlist."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.add_to_watchlist(user.id, "wallet", "0x1111")
        await user_service.add_to_watchlist(user.id, "wallet", "0x2222")
        await user_service.add_to_watchlist(user.id, "market", "test-market")

        watchlist = await user_service.get_watchlist(user.id)

        assert len(watchlist) == 3

    @pytest.mark.asyncio
    async def test_check_watchlist_match_wallet(self, user_service):
        """Test watchlist matching for wallets."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.add_to_watchlist(user.id, "wallet", "0x1234abcd")

        matches = await user_service.check_watchlist_match(
            user.id,
            wallet_address="0x1234abcd",
        )

        assert len(matches) == 1
        assert matches[0].watch_type == "wallet"

    @pytest.mark.asyncio
    async def test_check_watchlist_match_keyword(self, user_service):
        """Test watchlist matching for keywords."""
        user, _ = await user_service.get_or_create_user("123456789")

        await user_service.add_to_watchlist(user.id, "keyword", "bitcoin")

        matches = await user_service.check_watchlist_match(
            user.id,
            market_title="Will Bitcoin reach $100k?",
        )

        assert len(matches) == 1
        assert matches[0].watch_type == "keyword"


class TestAlertFiltering:
    """Tests for alert filtering based on preferences."""

    @pytest.mark.asyncio
    async def test_get_users_for_large_bet_alert(self, user_service, mock_db):
        """Test filtering users for large bet alerts."""
        # Create users with different thresholds
        user1, _ = await user_service.get_or_create_user("user1")
        await user_service.set_bet_threshold(user1.id, 5000)

        user2, _ = await user_service.get_or_create_user("user2")
        await user_service.set_bet_threshold(user2.id, 10000)

        # Get users for a $7500 trade
        users = await user_service.get_users_for_alert(7500, "large_bet")

        # Only user1 should match (threshold 5000 < 7500)
        user_ids = [u[0].id for u in users]
        assert user1.id in user_ids
        assert user2.id not in user_ids

    @pytest.mark.asyncio
    async def test_muted_users_excluded(self, user_service):
        """Test that muted users are excluded from alerts."""
        user, _ = await user_service.get_or_create_user("user1")
        await user_service.mute_user(user.id, 60)

        users = await user_service.get_users_for_alert(10000, "large_bet")

        assert len(users) == 0

    @pytest.mark.asyncio
    async def test_smart_money_alerts_disabled(self, user_service):
        """Test filtering when smart money alerts are disabled."""
        user, _ = await user_service.get_or_create_user("user1")
        await user_service.toggle_smart_money_alerts(user.id, False)

        users = await user_service.get_users_for_alert(10000, "smart_money")

        assert len(users) == 0
