"""Pytest configuration and fixtures."""

import asyncio
from datetime import datetime, timezone
from typing import AsyncGenerator, Generator

import pytest
import pytest_asyncio

from database.models import (
    KnownUser,
    TrackedMarket,
    SentAlert,
    User,
    UserPreferences,
    Wallet,
    Trade,
    Market,
)


# ==================== Event Loop Fixture ====================


@pytest.fixture(scope="session")
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# ==================== Mock Data Factories ====================


class UserFactory:
    """Factory for creating test User instances."""

    _counter = 0

    @classmethod
    def create(
        cls,
        telegram_chat_id: str | None = None,
        username: str | None = None,
        **kwargs,
    ) -> User:
        cls._counter += 1
        return User(
            id=kwargs.get("id", cls._counter),
            telegram_chat_id=telegram_chat_id or f"chat_{cls._counter}",
            username=username or f"user_{cls._counter}",
            **{k: v for k, v in kwargs.items() if k not in ["id"]},
        )


class WalletFactory:
    """Factory for creating test Wallet instances."""

    _counter = 0

    @classmethod
    def create(
        cls,
        address: str | None = None,
        total_trades: int = 0,
        total_volume: float = 0.0,
        winning_trades: int = 0,
        resolved_trades: int = 0,
        **kwargs,
    ) -> Wallet:
        cls._counter += 1
        return Wallet(
            address=address or f"0x{'0' * 36}{cls._counter:04d}",
            first_seen_at=kwargs.get("first_seen_at", datetime.now(timezone.utc)),
            total_trades=total_trades,
            total_volume=total_volume,
            winning_trades=winning_trades,
            resolved_trades=resolved_trades,
            **{
                k: v
                for k, v in kwargs.items()
                if k not in ["first_seen_at"]
            },
        )

    @classmethod
    def create_smart_money(cls, win_rate: float = 0.7, resolved_trades: int = 20) -> Wallet:
        """Create a wallet that qualifies as smart money."""
        winning = int(resolved_trades * win_rate)
        return cls.create(
            total_trades=resolved_trades + 5,
            total_volume=50000.0,
            winning_trades=winning,
            resolved_trades=resolved_trades,
        )

    @classmethod
    def create_whale(cls) -> Wallet:
        """Create a wallet that qualifies as a whale."""
        return cls.create(
            total_trades=100,
            total_volume=150000.0,
            is_whale=True,
        )


class TradeFactory:
    """Factory for creating test Trade instances."""

    _counter = 0

    @classmethod
    def create(
        cls,
        wallet_address: str | None = None,
        condition_id: str | None = None,
        amount: float = 5000.0,
        side: str = "BUY",
        outcome: str = "YES",
        **kwargs,
    ) -> Trade:
        cls._counter += 1
        return Trade(
            id=kwargs.get("id", f"trade_{cls._counter}"),
            wallet_address=wallet_address or f"0x{'0' * 36}{cls._counter:04d}",
            condition_id=condition_id or f"condition_{cls._counter}",
            amount=amount,
            side=side,
            outcome=outcome,
            timestamp=kwargs.get("timestamp", datetime.now(timezone.utc)),
            transaction_hash=kwargs.get("transaction_hash"),
        )


class MarketFactory:
    """Factory for creating test Market instances."""

    _counter = 0

    @classmethod
    def create(
        cls,
        condition_id: str | None = None,
        title: str | None = None,
        **kwargs,
    ) -> Market:
        cls._counter += 1
        return Market(
            condition_id=condition_id or f"condition_{cls._counter}",
            title=title or f"Test Market {cls._counter}",
            event_slug=kwargs.get("event_slug", f"test-event-{cls._counter}"),
            category=kwargs.get("category", "crypto"),
            created_at=kwargs.get("created_at", datetime.now(timezone.utc)),
            **{
                k: v
                for k, v in kwargs.items()
                if k not in ["event_slug", "category", "created_at"]
            },
        )


# ==================== Fixtures ====================


@pytest.fixture
def sample_user() -> User:
    """Create a sample user for tests."""
    return UserFactory.create()


@pytest.fixture
def sample_wallet() -> Wallet:
    """Create a sample wallet for tests."""
    return WalletFactory.create()


@pytest.fixture
def smart_money_wallet() -> Wallet:
    """Create a smart money wallet for tests."""
    return WalletFactory.create_smart_money()


@pytest.fixture
def whale_wallet() -> Wallet:
    """Create a whale wallet for tests."""
    return WalletFactory.create_whale()


@pytest.fixture
def sample_trade() -> Trade:
    """Create a sample trade for tests."""
    return TradeFactory.create()


@pytest.fixture
def sample_market() -> Market:
    """Create a sample market for tests."""
    return MarketFactory.create()


@pytest.fixture
def large_trade() -> Trade:
    """Create a large trade ($10k+) for tests."""
    return TradeFactory.create(amount=10000.0)


# ==================== Mock API Response Data ====================


@pytest.fixture
def mock_trade_api_response() -> dict:
    """Mock response from Data API for trades."""
    return {
        "transactionHash": "0xabc123",
        "proxyWallet": "0x1234567890abcdef1234567890abcdef12345678",
        "conditionId": "0xcondition123",
        "usdcSize": 5000.0,
        "side": "BUY",
        "outcomeIndex": 0,
        "timestamp": 1704067200,
        "title": "Test Market",
        "eventSlug": "test-event",
    }


@pytest.fixture
def mock_market_api_response() -> dict:
    """Mock response from Gamma API for markets."""
    return {
        "conditionId": "0xcondition123",
        "question": "Will this test pass?",
        "eventSlug": "test-event",
        "createdAt": "2024-01-01T00:00:00Z",
        "closed": False,
    }
