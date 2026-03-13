"""Alert routing service for multi-user support."""

from datetime import datetime, timezone
from typing import Any

import httpx

from core.logging import get_logger
from database.models import (
    User,
    UserPreferences,
    SentAlert,
    TrackedMarket,
    AlertType,
    Wallet,
)
from api.data import Trade
from .user_service import UserService
import config

logger = get_logger(__name__)


class AlertRouter:
    """Routes alerts to appropriate users based on their preferences."""

    def __init__(
        self,
        db: Any,
        user_service: UserService,
    ):
        """
        Initialize alert router.

        Args:
            db: Database instance
            user_service: UserService instance
        """
        self.db = db
        self.user_service = user_service
        self.bot_token = config.TELEGRAM_BOT_TOKEN
        self.api_url = f"https://api.telegram.org/bot{self.bot_token}"

    async def route_trade_alert(
        self,
        trade: Trade,
        market: TrackedMarket,
        wallet: Wallet | None = None,
        alert_type: str = AlertType.LARGE_BET,
    ) -> int:
        """
        Route a trade alert to all matching users.

        Args:
            trade: Trade that triggered the alert
            market: Market information
            wallet: Optional wallet information for smart money/whale alerts
            alert_type: Type of alert

        Returns:
            Number of alerts sent
        """
        # Get users who should receive this alert
        users_to_alert = await self.user_service.get_users_for_alert(
            trade.amount,
            alert_type,
        )

        if not users_to_alert:
            logger.debug("No users to alert for trade", trade_id=trade.id)
            return 0

        alerts_sent = 0

        for user, prefs in users_to_alert:
            # Check for watchlist matches
            watchlist_matches = await self.user_service.check_watchlist_match(
                user.id,
                wallet_address=trade.user_address,
                condition_id=trade.condition_id,
                market_title=market.title,
            )

            # Skip if this is a non-watchlist alert and user only wants watchlist alerts
            # (Future feature - for now, send all matching alerts)

            # Check if already alerted this user for this trade
            if await self._already_alerted_user(user.id, trade.id):
                continue

            # Format and send alert
            message = self._format_alert_message(
                trade,
                market,
                wallet,
                alert_type,
                watchlist_matches,
            )

            success = await self._send_telegram_message(
                user.telegram_chat_id,
                message,
            )

            if success:
                await self._record_alert(user.id, trade.id, alert_type, message)
                alerts_sent += 1
                logger.debug(
                    "Alert sent to user",
                    user_id=user.id,
                    trade_id=trade.id,
                    alert_type=alert_type,
                )

        logger.info(
            "Trade alert routed",
            trade_id=trade.id,
            alert_type=alert_type,
            users_alerted=alerts_sent,
            total_matching_users=len(users_to_alert),
        )

        return alerts_sent

    async def route_batch_alerts(
        self,
        trades: list[tuple[Trade, TrackedMarket]],
        alert_type: str = AlertType.LARGE_BET,
    ) -> dict[int, int]:
        """
        Route a batch of trade alerts, grouping by user.

        Args:
            trades: List of (trade, market) tuples
            alert_type: Type of alert

        Returns:
            Dict mapping user_id to number of alerts sent
        """
        if not trades:
            return {}

        # Group trades by user based on preferences
        user_trades: dict[int, list[tuple[Trade, TrackedMarket]]] = {}

        for trade, market in trades:
            users_to_alert = await self.user_service.get_users_for_alert(
                trade.amount,
                alert_type,
            )

            for user, prefs in users_to_alert:
                if await self._already_alerted_user(user.id, trade.id):
                    continue

                if user.id not in user_trades:
                    user_trades[user.id] = []
                user_trades[user.id].append((trade, market))

        # Send grouped alerts to each user
        results = {}

        for user_id, user_trade_list in user_trades.items():
            user = await self.db.get_user_by_telegram_id(str(user_id))
            if not user:
                continue

            message = self._format_batch_alert_message(user_trade_list, alert_type)

            success = await self._send_telegram_message(
                user.telegram_chat_id,
                message,
            )

            if success:
                for trade, market in user_trade_list:
                    await self._record_alert(user_id, trade.id, alert_type, "")
                results[user_id] = len(user_trade_list)

        return results

    async def send_smart_money_alert(
        self,
        trade: Trade,
        market: TrackedMarket,
        wallet: Wallet,
    ) -> int:
        """Send smart money alert for a trade from a high win-rate wallet."""
        return await self.route_trade_alert(
            trade,
            market,
            wallet,
            AlertType.SMART_MONEY,
        )

    async def send_whale_alert(
        self,
        trade: Trade,
        market: TrackedMarket,
        wallet: Wallet,
    ) -> int:
        """Send whale alert for a trade from a high-volume wallet."""
        return await self.route_trade_alert(
            trade,
            market,
            wallet,
            AlertType.WHALE,
        )

    async def send_momentum_alert(
        self,
        market: TrackedMarket,
        volume_multiplier: float,
        total_volume: float,
        yes_percentage: float,
    ) -> int:
        """Send momentum alert for unusual market activity."""
        users = await self.user_service.get_all_active_users()
        alerts_sent = 0

        message = self._format_momentum_alert(
            market,
            volume_multiplier,
            total_volume,
            yes_percentage,
        )

        for user in users:
            prefs = await self.user_service.get_user_preferences(user.id)
            if not prefs or not prefs.momentum_alerts or prefs.is_muted():
                continue

            success = await self._send_telegram_message(
                user.telegram_chat_id,
                message,
            )

            if success:
                alerts_sent += 1

        logger.info(
            "Momentum alert sent",
            market=market.condition_id,
            volume_multiplier=volume_multiplier,
            users_alerted=alerts_sent,
        )

        return alerts_sent

    # ==================== Message Formatting ====================

    def _format_address(self, address: str) -> str:
        """Format wallet address for display."""
        if len(address) > 12:
            return f"{address[:6]}...{address[-4:]}"
        return address

    def _format_alert_message(
        self,
        trade: Trade,
        market: TrackedMarket,
        wallet: Wallet | None,
        alert_type: str,
        watchlist_matches: list = None,
    ) -> str:
        """Format an alert message."""
        outcome_text = (
            f"betting {trade.outcome}"
            if trade.side == "BUY"
            else f"selling {trade.outcome}"
        )
        market_url = (
            f"https://polymarket.com/event/{market.event_slug}"
            if market.event_slug
            else "https://polymarket.com"
        )

        # Build header based on alert type
        if alert_type == AlertType.SMART_MONEY:
            win_rate = wallet.win_rate if wallet else 0
            header = f"SMART MONEY ALERT\nWallet Win Rate: {win_rate:.0f}%"
            emoji = "brain"
        elif alert_type == AlertType.WHALE:
            volume = wallet.total_volume if wallet else 0
            header = f"WHALE ALERT\nLifetime Volume: ${volume:,.0f}"
            emoji = "whale"
        else:
            header = "Large Bet Alert"
            emoji = "rotating_light"

        # Add watchlist indicator
        watchlist_text = ""
        if watchlist_matches:
            labels = [m.label or m.watch_value for m in watchlist_matches]
            watchlist_text = f"\nWatchlist Match: {', '.join(labels)}"

        return f"""
<b>{header}</b>{watchlist_text}

<b>User:</b> <code>{self._format_address(trade.user_address)}</code>

<b>Market:</b> {market.title}

<b>Amount:</b> <b>${trade.amount:,.2f}</b>

<b>Side:</b> {trade.side} ({outcome_text})

<b>Time:</b> {trade.timestamp.strftime("%Y-%m-%d %H:%M UTC")}

<a href="{market_url}">View on Polymarket</a>
""".strip()

    def _format_batch_alert_message(
        self,
        trades: list[tuple[Trade, TrackedMarket]],
        alert_type: str,
    ) -> str:
        """Format a batch alert message."""
        total_amount = sum(t[0].amount for t in trades)

        lines = [
            f"<b>Polymarket Alert</b>",
            f"{len(trades)} trades totaling <b>${total_amount:,.2f}</b>",
            "",
            "━" * 20,
        ]

        for i, (trade, market) in enumerate(trades[:10], 1):  # Limit to 10
            outcome_text = (
                f"betting {trade.outcome}"
                if trade.side == "BUY"
                else f"selling {trade.outcome}"
            )
            market_url = (
                f"https://polymarket.com/event/{market.event_slug}"
                if market.event_slug
                else "https://polymarket.com"
            )

            lines.extend([
                "",
                f"<b>#{i}</b> - <b>${trade.amount:,.2f}</b>",
                f'<a href="{market_url}">{market.title[:60]}</a>',
                f"{trade.side} ({outcome_text})",
                f"<code>{self._format_address(trade.user_address)}</code>",
            ])

        if len(trades) > 10:
            lines.append(f"\n... and {len(trades) - 10} more trades")

        return "\n".join(lines)

    def _format_momentum_alert(
        self,
        market: TrackedMarket,
        volume_multiplier: float,
        total_volume: float,
        yes_percentage: float,
    ) -> str:
        """Format a momentum alert message."""
        market_url = (
            f"https://polymarket.com/event/{market.event_slug}"
            if market.event_slug
            else "https://polymarket.com"
        )

        direction = "YES" if yes_percentage > 50 else "NO"
        direction_pct = yes_percentage if yes_percentage > 50 else (100 - yes_percentage)

        return f"""
<b>UNUSUAL ACTIVITY DETECTED</b>

<b>Market:</b> {market.title}

<b>Volume (last hour):</b> ${total_volume:,.0f} ({volume_multiplier:.1f}x normal)

<b>Direction:</b> {direction_pct:.0f}% betting {direction}

This market is heating up!

<a href="{market_url}">View on Polymarket</a>
""".strip()

    # ==================== Helper Methods ====================

    async def _send_telegram_message(
        self,
        chat_id: str,
        message: str,
    ) -> bool:
        """Send a message via Telegram."""
        if not self.bot_token:
            logger.warning("Telegram not configured, skipping message")
            return False

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.api_url}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": message,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                    timeout=10.0,
                )
                response.raise_for_status()
                return True

        except Exception as e:
            logger.error(
                "Failed to send Telegram message",
                chat_id=chat_id,
                error=str(e),
            )
            return False

    async def _already_alerted_user(
        self,
        user_id: int,
        trade_id: str,
    ) -> bool:
        """Check if user was already alerted for this trade."""
        # This would need a per-user alert tracking table
        # For now, use the global alert_exists check
        return await self.db.alert_exists(trade_id)

    async def _record_alert(
        self,
        user_id: int,
        trade_id: str,
        alert_type: str,
        message: str,
    ) -> None:
        """Record that an alert was sent."""
        alert = SentAlert(
            user_address="",  # Legacy field
            condition_id="",  # Legacy field
            trade_id=trade_id,
            amount=0,  # Legacy field
            sent_at=datetime.now(timezone.utc),
        )
        await self.db.add_sent_alert(alert)
