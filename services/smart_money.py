"""Smart money and whale detection service."""

from datetime import datetime, timezone
from typing import Any

from core.logging import get_logger
from database.models import Wallet, TrackedMarket, AlertType
from api.data import Trade
from .wallet_tracker import WalletTracker
from .alert_router import AlertRouter
import config

logger = get_logger(__name__)


class SmartMoneyService:
    """Service for detecting and alerting on smart money and whale activity."""

    def __init__(
        self,
        db: Any,
        wallet_tracker: WalletTracker,
        alert_router: AlertRouter | None = None,
    ):
        """
        Initialize smart money service.

        Args:
            db: Database instance
            wallet_tracker: WalletTracker instance
            alert_router: AlertRouter instance (optional)
        """
        self.db = db
        self.wallet_tracker = wallet_tracker
        self.alert_router = alert_router

    async def analyze_trade(
        self,
        trade: Trade,
        market: TrackedMarket,
    ) -> dict:
        """
        Analyze a trade for smart money or whale characteristics.

        Args:
            trade: Trade to analyze
            market: Market information

        Returns:
            Dict with analysis results
        """
        wallet = await self.wallet_tracker.get_wallet(trade.user_address)

        result = {
            "is_smart_money": False,
            "is_whale": False,
            "wallet": wallet,
            "alerts_triggered": [],
        }

        if not wallet:
            # New wallet, record it
            wallet = await self.wallet_tracker.record_trade(trade)
            result["wallet"] = wallet

        # Check if smart money
        if wallet.is_smart_money(
            config.SMART_MONEY_MIN_WIN_RATE,
            config.SMART_MONEY_MIN_BETS,
        ):
            result["is_smart_money"] = True
            result["alerts_triggered"].append(AlertType.SMART_MONEY)

            logger.info(
                "Smart money trade detected",
                wallet=trade.user_address[:12],
                win_rate=wallet.win_rate,
                resolved_trades=wallet.resolved_trades,
                amount=trade.amount,
            )

            if self.alert_router:
                await self.alert_router.send_smart_money_alert(
                    trade, market, wallet
                )

        # Check if whale
        if wallet.is_whale:
            result["is_whale"] = True
            result["alerts_triggered"].append(AlertType.WHALE)

            logger.info(
                "Whale trade detected",
                wallet=trade.user_address[:12],
                total_volume=wallet.total_volume,
                amount=trade.amount,
            )

            if self.alert_router:
                await self.alert_router.send_whale_alert(
                    trade, market, wallet
                )

        return result

    async def get_smart_money_consensus(
        self,
        condition_id: str,
    ) -> dict | None:
        """
        Get smart money consensus on a market.

        Returns:
            Dict with consensus information or None
        """
        smart_wallets = await self.wallet_tracker.get_smart_money_wallets()
        if not smart_wallets:
            return None

        smart_addresses = {w.address: w for w in smart_wallets}
        market_trades = await self.db.get_trades_for_market(condition_id)

        # Aggregate net position per wallet (last BUY/SELL determines direction)
        wallet_positions: dict[str, dict] = {}
        for trade in market_trades:
            addr = trade.wallet_address.lower()
            if addr not in smart_addresses:
                continue
            wallet = smart_addresses[addr]
            if addr not in wallet_positions:
                wallet_positions[addr] = {
                    "yes_volume": 0.0,
                    "no_volume": 0.0,
                    "win_rate": wallet.win_rate,
                }
            volume = trade.amount if trade.side == "BUY" else -trade.amount
            if trade.outcome == "YES":
                wallet_positions[addr]["yes_volume"] += volume
            else:
                wallet_positions[addr]["no_volume"] += volume

        yes_count = sum(1 for p in wallet_positions.values() if p["yes_volume"] > p["no_volume"])
        no_count = sum(1 for p in wallet_positions.values() if p["no_volume"] > p["yes_volume"])
        yes_volume = sum(max(p["yes_volume"], 0) for p in wallet_positions.values())
        no_volume = sum(max(p["no_volume"], 0) for p in wallet_positions.values())
        total = yes_volume + no_volume

        if total == 0:
            consensus = "UNKNOWN"
            confidence = 0.0
        elif yes_volume > no_volume:
            consensus = "YES"
            confidence = (yes_volume / total) * 100
        else:
            consensus = "NO"
            confidence = (no_volume / total) * 100

        return {
            "condition_id": condition_id,
            "smart_money_count": len(smart_addresses),
            "yes_count": yes_count,
            "no_count": no_count,
            "yes_volume": yes_volume,
            "no_volume": no_volume,
            "consensus": consensus,
            "confidence": confidence,
        }

    async def get_whale_consensus(
        self,
        condition_id: str,
    ) -> dict | None:
        """
        Get whale consensus on a market.

        Returns:
            Dict with consensus information or None
        """
        whale_wallets = await self.wallet_tracker.get_whale_wallets()
        if not whale_wallets:
            return None

        whale_addresses = {w.address: w for w in whale_wallets}
        market_trades = await self.db.get_trades_for_market(condition_id)

        wallet_positions: dict[str, dict] = {}
        for trade in market_trades:
            addr = trade.wallet_address.lower()
            if addr not in whale_addresses:
                continue
            if addr not in wallet_positions:
                wallet_positions[addr] = {"yes_volume": 0.0, "no_volume": 0.0}
            volume = trade.amount if trade.side == "BUY" else -trade.amount
            if trade.outcome == "YES":
                wallet_positions[addr]["yes_volume"] += volume
            else:
                wallet_positions[addr]["no_volume"] += volume

        yes_count = sum(1 for p in wallet_positions.values() if p["yes_volume"] > p["no_volume"])
        no_count = sum(1 for p in wallet_positions.values() if p["no_volume"] > p["yes_volume"])
        yes_volume = sum(max(p["yes_volume"], 0) for p in wallet_positions.values())
        no_volume = sum(max(p["no_volume"], 0) for p in wallet_positions.values())
        total = yes_volume + no_volume

        if total == 0:
            consensus, confidence = "UNKNOWN", 0.0
        elif yes_volume > no_volume:
            consensus, confidence = "YES", (yes_volume / total) * 100
        else:
            consensus, confidence = "NO", (no_volume / total) * 100

        return {
            "condition_id": condition_id,
            "whale_count": len(whale_addresses),
            "yes_count": yes_count,
            "no_count": no_count,
            "yes_volume": yes_volume,
            "no_volume": no_volume,
            "consensus": consensus,
            "confidence": confidence,
        }

    async def get_smart_money_leaderboard(
        self,
        limit: int = 20,
    ) -> list[dict]:
        """
        Get leaderboard of top smart money wallets.

        Args:
            limit: Number of wallets to return

        Returns:
            List of wallet dicts sorted by win rate
        """
        return await self.wallet_tracker.get_wallet_leaderboard(
            metric="win_rate",
            min_trades=config.SMART_MONEY_MIN_BETS,
            limit=limit,
        )

    async def get_whale_leaderboard(
        self,
        limit: int = 20,
    ) -> list[dict]:
        """
        Get leaderboard of top whale wallets.

        Args:
            limit: Number of wallets to return

        Returns:
            List of wallet dicts sorted by volume
        """
        return await self.wallet_tracker.get_wallet_leaderboard(
            metric="volume",
            min_trades=1,
            limit=limit,
        )

    async def format_smart_money_report(
        self,
        condition_id: str,
    ) -> str:
        """
        Format a smart money report for a market.

        Args:
            condition_id: Market condition ID

        Returns:
            Formatted report string
        """
        consensus = await self.get_smart_money_consensus(condition_id)
        if not consensus:
            return "No smart money data available for this market."

        total_sm = consensus["yes_count"] + consensus["no_count"]
        if total_sm == 0:
            return "No smart money positions in this market."

        yes_pct = (consensus["yes_count"] / total_sm * 100) if total_sm > 0 else 0

        return f"""
Smart Money Report

Wallets with positions: {total_sm}
YES: {consensus['yes_count']} ({yes_pct:.0f}%)
NO: {consensus['no_count']} ({100-yes_pct:.0f}%)

Volume:
YES: ${consensus['yes_volume']:,.0f}
NO: ${consensus['no_volume']:,.0f}

Consensus: {consensus['consensus']}
Confidence: {consensus['confidence']:.0f}%
""".strip()

    async def format_whale_report(
        self,
        condition_id: str,
    ) -> str:
        """
        Format a whale activity report for a market.

        Args:
            condition_id: Market condition ID

        Returns:
            Formatted report string
        """
        consensus = await self.get_whale_consensus(condition_id)
        if not consensus:
            return "No whale data available for this market."

        total_whales = consensus["yes_count"] + consensus["no_count"]
        if total_whales == 0:
            return "No whale positions in this market."

        yes_pct = (consensus["yes_count"] / total_whales * 100) if total_whales > 0 else 0

        return f"""
Whale Activity Report

Whales with positions: {total_whales}
YES: {consensus['yes_count']} ({yes_pct:.0f}%)
NO: {consensus['no_count']} ({100-yes_pct:.0f}%)

Volume:
YES: ${consensus['yes_volume']:,.0f}
NO: ${consensus['no_volume']:,.0f}

Consensus: {consensus['consensus']}
""".strip()

    async def get_recent_smart_money_trades(
        self,
        hours: int = 24,
        limit: int = 50,
    ) -> list[dict]:
        """
        Get recent trades from smart money wallets.

        Args:
            hours: Lookback period in hours
            limit: Maximum trades to return

        Returns:
            List of trade dicts
        """
        # Get smart money wallets
        smart_wallets = await self.wallet_tracker.get_smart_money_wallets()

        trades = []
        for wallet in smart_wallets[:20]:  # Limit wallets to check
            wallet_trades = await self.wallet_tracker.get_wallet_trades(
                wallet.address, limit=10
            )
            for trade in wallet_trades:
                trades.append({
                    "trade_id": trade.id,
                    "wallet": wallet.address,
                    "wallet_short": f"{wallet.address[:6]}...{wallet.address[-4:]}",
                    "win_rate": wallet.win_rate,
                    "amount": trade.amount,
                    "side": trade.side,
                    "outcome": trade.outcome,
                    "condition_id": trade.condition_id,
                    "timestamp": trade.timestamp,
                })

        # Sort by timestamp and limit
        trades.sort(key=lambda t: t["timestamp"], reverse=True)
        return trades[:limit]
