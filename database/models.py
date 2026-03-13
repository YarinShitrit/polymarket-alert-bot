"""Pydantic models for database entities."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, computed_field


# ==================== Legacy Models (backward compatibility) ====================


class KnownUser(BaseModel):
    """Legacy model for tracking known wallet addresses."""

    wallet_address: str
    first_seen_at: datetime
    trade_count: int = 0


class TrackedMarket(BaseModel):
    """Legacy model for tracked markets."""

    condition_id: str
    title: str
    created_at: datetime
    event_slug: Optional[str] = None


class SentAlert(BaseModel):
    """Legacy model for sent alerts."""

    id: Optional[int] = None
    user_address: str
    condition_id: str
    trade_id: str
    amount: float
    sent_at: datetime


# ==================== User Models ====================


class User(BaseModel):
    """User model for multi-user support."""

    id: Optional[int] = None
    telegram_chat_id: str
    username: Optional[str] = None
    linked_wallet: Optional[str] = None
    subscription_tier: str = "free"
    created_at: Optional[datetime] = None
    is_active: bool = True


class UserPreferences(BaseModel):
    """User preferences for alert customization."""

    user_id: int
    bet_threshold: float = 5000.0
    market_age_days: int = 7
    new_user_max_trades: int = 3
    alert_frequency: str = "instant"  # instant, hourly, daily
    categories: list[str] = Field(default_factory=list)
    smart_money_alerts: bool = True
    whale_alerts: bool = True
    momentum_alerts: bool = True
    muted_until: Optional[datetime] = None

    def is_muted(self) -> bool:
        """Check if user has alerts muted."""
        if self.muted_until is None:
            return False
        from datetime import timezone
        now = datetime.now(timezone.utc)
        muted_until = self.muted_until
        if muted_until.tzinfo is None:
            muted_until = muted_until.replace(tzinfo=timezone.utc)
        return now < muted_until


class UserWatchlist(BaseModel):
    """User watchlist item."""

    id: Optional[int] = None
    user_id: int
    watch_type: str  # 'wallet', 'market', 'keyword'
    watch_value: str
    label: Optional[str] = None
    created_at: Optional[datetime] = None


# ==================== Wallet Models ====================


class Wallet(BaseModel):
    """Wallet performance tracking model."""

    address: str
    first_seen_at: Optional[datetime] = None
    total_trades: int = 0
    total_volume: float = 0.0
    winning_trades: int = 0
    resolved_trades: int = 0
    realized_pnl: float = 0.0
    is_whale: bool = False
    last_trade_at: Optional[datetime] = None

    @computed_field
    @property
    def win_rate(self) -> float:
        """Calculate win rate as percentage."""
        if self.resolved_trades == 0:
            return 0.0
        return (self.winning_trades / self.resolved_trades) * 100

    def is_smart_money(
        self,
        min_win_rate: float = 60.0,
        min_resolved_bets: int = 10,
    ) -> bool:
        """Check if wallet qualifies as smart money."""
        return (
            self.resolved_trades >= min_resolved_bets
            and self.win_rate >= min_win_rate
        )


# ==================== Trade Models ====================


class Trade(BaseModel):
    """Trade record model."""

    id: str
    wallet_address: str
    condition_id: str
    amount: float
    side: str  # BUY or SELL
    outcome: str  # YES or NO
    timestamp: datetime
    transaction_hash: Optional[str] = None


# ==================== Market Models ====================


class Market(BaseModel):
    """Market model with resolution tracking."""

    condition_id: str
    title: str
    event_slug: Optional[str] = None
    category: Optional[str] = None
    created_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    winning_outcome: Optional[str] = None  # YES or NO
    total_volume: float = 0.0
    last_updated_at: Optional[datetime] = None

    @property
    def is_resolved(self) -> bool:
        """Check if market has been resolved."""
        return self.resolved_at is not None


class MarketHourlyStats(BaseModel):
    """Hourly statistics for a market."""

    condition_id: str
    hour_bucket: datetime
    trade_count: int = 0
    volume: float = 0.0
    yes_volume: float = 0.0
    no_volume: float = 0.0

    @computed_field
    @property
    def yes_percentage(self) -> float:
        """Percentage of volume betting YES."""
        if self.volume == 0:
            return 50.0
        return (self.yes_volume / self.volume) * 100


# ==================== Alert Models ====================


class AlertType:
    """Alert type constants."""

    LARGE_BET = "large_bet"
    SMART_MONEY = "smart_money"
    WHALE = "whale"
    MOMENTUM = "momentum"
    WATCHLIST = "watchlist"
    POSITION_ALERT = "position_alert"


class Alert(BaseModel):
    """Alert model for multi-user routing."""

    id: Optional[int] = None
    user_id: int
    trade_id: Optional[str] = None
    alert_type: str
    message: str
    sent_at: Optional[datetime] = None


# ==================== API Response Models ====================


class TradeAPIResponse(BaseModel):
    """Model for trade data from Polymarket Data API."""

    id: str
    user_address: str
    condition_id: str
    amount: float
    side: str
    outcome: str
    timestamp: datetime
    transaction_hash: Optional[str] = None
    title: Optional[str] = None
    event_slug: Optional[str] = None


class MarketAPIResponse(BaseModel):
    """Model for market data from Polymarket Gamma API."""

    condition_id: str
    question: str
    event_slug: Optional[str] = None
    created_at: datetime
    closed: bool = False
