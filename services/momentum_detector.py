"""Market momentum detection service."""

from datetime import datetime, timedelta, timezone
from typing import Any

from core.logging import get_logger
from database.models import MarketHourlyStats, TrackedMarket
from .alert_router import AlertRouter
import config

logger = get_logger(__name__)


class MomentumDetector:
    """Service for detecting unusual market activity and momentum."""

    def __init__(
        self,
        db: Any,
        alert_router: AlertRouter | None = None,
    ):
        """
        Initialize momentum detector.

        Args:
            db: Database instance
            alert_router: AlertRouter instance (optional)
        """
        self.db = db
        self.alert_router = alert_router

    async def record_trade_volume(
        self,
        condition_id: str,
        amount: float,
        outcome: str,
    ) -> None:
        """
        Record trade volume for momentum tracking.

        Args:
            condition_id: Market condition ID
            amount: Trade amount
            outcome: YES or NO
        """
        # Get current hour bucket
        now = datetime.now(timezone.utc)
        hour_bucket = now.replace(minute=0, second=0, microsecond=0)

        yes_volume = amount if outcome == "YES" else 0
        no_volume = amount if outcome == "NO" else 0

        await self.db.update_market_hourly_stats(
            condition_id=condition_id,
            hour_bucket=hour_bucket,
            trade_count=1,
            volume=amount,
            yes_volume=yes_volume,
            no_volume=no_volume,
        )

    async def check_momentum(
        self,
        condition_id: str,
        market: TrackedMarket | None = None,
    ) -> dict | None:
        """
        Check if a market has unusual momentum.

        Args:
            condition_id: Market condition ID
            market: Market info (optional, for alerts)

        Returns:
            Dict with momentum info if spike detected, None otherwise
        """
        # Get hourly stats
        stats = await self.db.get_market_hourly_stats(
            condition_id,
            hours=config.MOMENTUM_LOOKBACK_HOURS,
        )

        if len(stats) < 2:
            # Not enough data
            return None

        # Calculate average volume (excluding current hour)
        historical_stats = stats[1:]  # Exclude current hour
        if not historical_stats:
            return None

        avg_volume = sum(s.volume for s in historical_stats) / len(historical_stats)

        if avg_volume == 0:
            return None

        # Current hour stats
        current_stats = stats[0] if stats else None
        if not current_stats:
            return None

        # Calculate multiplier
        volume_multiplier = current_stats.volume / avg_volume

        # Check if spike
        if volume_multiplier < config.MOMENTUM_SPIKE_MULTIPLIER:
            return None

        # Spike detected!
        result = {
            "condition_id": condition_id,
            "current_volume": current_stats.volume,
            "avg_volume": avg_volume,
            "volume_multiplier": volume_multiplier,
            "trade_count": current_stats.trade_count,
            "yes_volume": current_stats.yes_volume,
            "no_volume": current_stats.no_volume,
            "yes_percentage": current_stats.yes_percentage,
            "detected_at": datetime.now(timezone.utc),
        }

        logger.info(
            "Momentum spike detected",
            condition_id=condition_id,
            volume_multiplier=volume_multiplier,
            current_volume=current_stats.volume,
        )

        # Send alert if router configured and market info available
        if self.alert_router and market:
            await self.alert_router.send_momentum_alert(
                market,
                volume_multiplier,
                current_stats.volume,
                current_stats.yes_percentage,
            )

        return result

    async def check_all_markets(self) -> list[dict]:
        """
        Check all active markets for momentum spikes.

        Returns:
            List of momentum spike detections
        """
        # Get all markets with recent activity
        unresolved_markets = await self.db.get_unresolved_markets()

        spikes = []

        for market in unresolved_markets:
            # Convert Market to TrackedMarket for compatibility
            tracked_market = TrackedMarket(
                condition_id=market.condition_id,
                title=market.title,
                created_at=market.created_at or datetime.now(timezone.utc),
                event_slug=market.event_slug,
            )

            result = await self.check_momentum(
                market.condition_id,
                tracked_market,
            )

            if result:
                result["market_title"] = market.title
                spikes.append(result)

        logger.info(
            "Momentum check complete",
            markets_checked=len(unresolved_markets),
            spikes_detected=len(spikes),
        )

        return spikes

    async def get_hottest_markets(
        self,
        limit: int = 10,
        hours: int = 1,
    ) -> list[dict]:
        """
        Get the markets with highest volume in the last N hours.

        Args:
            limit: Number of markets to return
            hours: Lookback period

        Returns:
            List of market dicts sorted by volume
        """
        # This would need a custom DB query to aggregate across markets
        # For now, return placeholder

        unresolved_markets = await self.db.get_unresolved_markets()

        market_volumes = []

        for market in unresolved_markets[:50]:  # Limit for performance
            stats = await self.db.get_market_hourly_stats(
                market.condition_id,
                hours=hours,
            )

            total_volume = sum(s.volume for s in stats)
            total_trades = sum(s.trade_count for s in stats)

            if total_volume > 0:
                market_volumes.append({
                    "condition_id": market.condition_id,
                    "title": market.title,
                    "event_slug": market.event_slug,
                    "volume": total_volume,
                    "trade_count": total_trades,
                })

        # Sort by volume
        market_volumes.sort(key=lambda m: m["volume"], reverse=True)

        return market_volumes[:limit]

    async def get_trending_markets(
        self,
        limit: int = 10,
    ) -> list[dict]:
        """
        Get markets with the biggest volume increase.

        Args:
            limit: Number of markets to return

        Returns:
            List of market dicts sorted by volume change
        """
        unresolved_markets = await self.db.get_unresolved_markets()

        trending = []

        for market in unresolved_markets[:50]:
            result = await self.check_momentum(market.condition_id)

            if result and result["volume_multiplier"] > 1.5:
                trending.append({
                    "condition_id": market.condition_id,
                    "title": market.title,
                    "event_slug": market.event_slug,
                    "volume_multiplier": result["volume_multiplier"],
                    "current_volume": result["current_volume"],
                    "yes_percentage": result["yes_percentage"],
                })

        # Sort by multiplier
        trending.sort(key=lambda m: m["volume_multiplier"], reverse=True)

        return trending[:limit]

    async def format_momentum_report(
        self,
        condition_id: str,
    ) -> str:
        """
        Format a momentum report for a market.

        Args:
            condition_id: Market condition ID

        Returns:
            Formatted report string
        """
        stats = await self.db.get_market_hourly_stats(
            condition_id,
            hours=24,
        )

        if not stats:
            return "No activity data available for this market."

        current = stats[0] if stats else None
        historical = stats[1:] if len(stats) > 1 else []

        total_24h_volume = sum(s.volume for s in stats)
        total_24h_trades = sum(s.trade_count for s in stats)

        avg_hourly = total_24h_volume / 24 if stats else 0

        current_hour_vol = current.volume if current else 0
        multiplier = current_hour_vol / avg_hourly if avg_hourly > 0 else 0

        yes_total = sum(s.yes_volume for s in stats)
        no_total = sum(s.no_volume for s in stats)
        total = yes_total + no_total
        yes_pct = (yes_total / total * 100) if total > 0 else 50

        return f"""
Market Momentum Report

24h Volume: ${total_24h_volume:,.0f}
24h Trades: {total_24h_trades}

Current Hour:
Volume: ${current_hour_vol:,.0f} ({multiplier:.1f}x avg)
Trades: {current.trade_count if current else 0}

Direction (24h):
YES: {yes_pct:.0f}%
NO: {100-yes_pct:.0f}%

Status: {'HOT' if multiplier >= 3 else 'WARMING UP' if multiplier >= 1.5 else 'NORMAL'}
""".strip()
