"""Wallet tracking service for performance monitoring."""

from datetime import datetime, timezone
from typing import Any

from core.logging import get_logger
from database.models import Wallet, Trade as DBTrade
from api.data import Trade as APITrade
import config

logger = get_logger(__name__)


class WalletTracker:
    """Service for tracking wallet performance and identifying smart money/whales."""

    def __init__(self, db: Any):
        """
        Initialize wallet tracker.

        Args:
            db: Database instance (SQLite or PostgreSQL)
        """
        self.db = db

    async def record_trade(self, trade: APITrade) -> Wallet:
        """
        Record a trade and update wallet statistics.

        Args:
            trade: Trade from API

        Returns:
            Updated wallet record
        """
        wallet_address = trade.user_address.lower()

        # Get or create wallet
        wallet = await self.db.get_wallet(wallet_address)

        if not wallet:
            wallet = Wallet(
                address=wallet_address,
                first_seen_at=datetime.now(timezone.utc),
            )

        # Update wallet stats
        wallet.total_trades += 1
        wallet.total_volume += trade.amount
        wallet.last_trade_at = trade.timestamp
        wallet.is_whale = wallet.total_volume >= config.WHALE_VOLUME_THRESHOLD

        await self.db.upsert_wallet(wallet)

        # Record the trade
        db_trade = DBTrade(
            id=trade.id,
            wallet_address=wallet_address,
            condition_id=trade.condition_id,
            amount=trade.amount,
            side=trade.side,
            outcome=trade.outcome,
            timestamp=trade.timestamp,
            transaction_hash=trade.transaction_hash,
        )
        await self.db.add_trade(db_trade)

        logger.debug(
            "Recorded trade for wallet",
            wallet=wallet_address[:12],
            trade_id=trade.id,
            total_volume=wallet.total_volume,
            is_whale=wallet.is_whale,
        )

        return wallet

    async def get_wallet(self, address: str) -> Wallet | None:
        """Get wallet by address."""
        return await self.db.get_wallet(address.lower())

    async def get_wallet_trades(
        self,
        address: str,
        limit: int = 100,
    ) -> list[DBTrade]:
        """Get recent trades for a wallet."""
        return await self.db.get_wallet_trades(address.lower(), limit)

    async def is_smart_money(
        self,
        address: str,
        min_win_rate: float | None = None,
        min_resolved_bets: int | None = None,
    ) -> bool:
        """
        Check if a wallet qualifies as smart money.

        Args:
            address: Wallet address
            min_win_rate: Minimum win rate (default from config)
            min_resolved_bets: Minimum resolved bets (default from config)

        Returns:
            True if wallet qualifies as smart money
        """
        if min_win_rate is None:
            min_win_rate = config.SMART_MONEY_MIN_WIN_RATE
        if min_resolved_bets is None:
            min_resolved_bets = config.SMART_MONEY_MIN_BETS

        wallet = await self.get_wallet(address)
        if not wallet:
            return False

        return wallet.is_smart_money(min_win_rate, min_resolved_bets)

    async def is_whale(self, address: str) -> bool:
        """
        Check if a wallet qualifies as a whale.

        Args:
            address: Wallet address

        Returns:
            True if wallet is a whale
        """
        wallet = await self.get_wallet(address)
        if not wallet:
            return False

        return wallet.is_whale or wallet.total_volume >= config.WHALE_VOLUME_THRESHOLD

    async def get_smart_money_wallets(
        self,
        min_win_rate: float | None = None,
        min_resolved_bets: int | None = None,
    ) -> list[Wallet]:
        """Get all wallets that qualify as smart money."""
        if min_win_rate is None:
            min_win_rate = config.SMART_MONEY_MIN_WIN_RATE
        if min_resolved_bets is None:
            min_resolved_bets = config.SMART_MONEY_MIN_BETS

        return await self.db.get_smart_money_wallets(min_win_rate, min_resolved_bets)

    async def get_whale_wallets(self, limit: int = 100) -> list[Wallet]:
        """Get top whale wallets by volume."""
        wallets = await self.db.get_top_wallets_by_volume(limit)
        return [w for w in wallets if w.is_whale]

    async def get_top_wallets(self, limit: int = 100) -> list[Wallet]:
        """Get top wallets by volume."""
        return await self.db.get_top_wallets_by_volume(limit)

    async def get_wallet_stats(self, address: str) -> dict | None:
        """
        Get detailed statistics for a wallet.

        Returns:
            Dict with wallet statistics or None if not found
        """
        wallet = await self.get_wallet(address)
        if not wallet:
            return None

        recent_trades = await self.get_wallet_trades(address, limit=10)

        return {
            "address": wallet.address,
            "total_trades": wallet.total_trades,
            "total_volume": wallet.total_volume,
            "win_rate": wallet.win_rate,
            "winning_trades": wallet.winning_trades,
            "resolved_trades": wallet.resolved_trades,
            "realized_pnl": wallet.realized_pnl,
            "is_whale": wallet.is_whale,
            "is_smart_money": wallet.is_smart_money(),
            "first_seen_at": wallet.first_seen_at,
            "last_trade_at": wallet.last_trade_at,
            "recent_trades": [
                {
                    "id": t.id,
                    "amount": t.amount,
                    "side": t.side,
                    "outcome": t.outcome,
                    "timestamp": t.timestamp,
                }
                for t in recent_trades
            ],
        }

    async def update_wallet_from_resolution(
        self,
        wallet_address: str,
        won: bool,
        pnl: float,
    ) -> None:
        """
        Update wallet statistics after a market resolution.

        Args:
            wallet_address: Wallet address
            won: Whether the wallet won on this bet
            pnl: Profit/loss from the bet
        """
        wallet = await self.get_wallet(wallet_address)
        if not wallet:
            return

        wallet.resolved_trades += 1
        if won:
            wallet.winning_trades += 1
        wallet.realized_pnl += pnl

        await self.db.upsert_wallet(wallet)

        logger.debug(
            "Updated wallet from resolution",
            wallet=wallet_address[:12],
            won=won,
            pnl=pnl,
            new_win_rate=wallet.win_rate,
        )

    async def get_wallet_leaderboard(
        self,
        metric: str = "win_rate",
        min_trades: int = 10,
        limit: int = 20,
    ) -> list[dict]:
        """
        Get wallet leaderboard by specified metric.

        Args:
            metric: 'win_rate', 'volume', 'pnl'
            min_trades: Minimum trades to be included
            limit: Number of wallets to return

        Returns:
            List of wallet dicts sorted by metric
        """
        if metric == "volume":
            wallets = await self.db.get_top_wallets_by_volume(limit * 2)
        elif metric == "win_rate":
            wallets = await self.db.get_smart_money_wallets(0, min_trades)
            wallets.sort(key=lambda w: w.win_rate, reverse=True)
        else:
            wallets = await self.db.get_top_wallets_by_volume(limit * 2)
            wallets.sort(key=lambda w: w.realized_pnl, reverse=True)

        # Filter by minimum trades
        wallets = [w for w in wallets if w.resolved_trades >= min_trades]

        return [
            {
                "rank": i + 1,
                "address": w.address,
                "address_short": f"{w.address[:6]}...{w.address[-4:]}",
                "total_volume": w.total_volume,
                "win_rate": w.win_rate,
                "resolved_trades": w.resolved_trades,
                "realized_pnl": w.realized_pnl,
                "is_whale": w.is_whale,
            }
            for i, w in enumerate(wallets[:limit])
        ]
