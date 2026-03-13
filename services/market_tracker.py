from datetime import datetime, timedelta, timezone
from database import Database, TrackedMarket
from api import GammaAPIClient
import config


class MarketTracker:
    def __init__(self, db: Database, gamma_client: GammaAPIClient):
        self.db = db
        self.gamma_client = gamma_client

    async def refresh_recent_markets(self) -> list[TrackedMarket]:
        """Fetch and store markets created in the last N days."""
        markets = await self.gamma_client.get_recent_markets(days=config.NEW_MARKET_DAYS)

        tracked = []
        for market in markets:
            tracked_market = TrackedMarket(
                condition_id=market.condition_id,
                title=market.question,
                created_at=market.created_at,
                event_slug=market.event_slug
            )
            await self.db.add_tracked_market(tracked_market)
            tracked.append(tracked_market)

        return tracked

    async def get_new_market_ids(self) -> set[str]:
        """Get condition IDs for all markets created in the last N days."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=config.NEW_MARKET_DAYS)
        return await self.db.get_recent_market_ids(cutoff)

    async def is_new_market(self, condition_id: str, event_slug: str = None) -> bool:
        """Check if a market was created within the last N days."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=config.NEW_MARKET_DAYS)

        # First check local DB
        market = await self.db.get_tracked_market(condition_id)
        if market:
            return market.created_at >= cutoff

        # Try looking up by event slug (more reliable)
        if event_slug:
            event_data = await self.gamma_client.get_event_by_slug(event_slug)
            if event_data:
                # Find the market in this event
                for m in event_data.get("markets", []):
                    if m.get("conditionId") == condition_id:
                        tracked_market = TrackedMarket(
                            condition_id=condition_id,
                            title=m.get("question", event_data.get("title", "Unknown")),
                            created_at=event_data["created_at"],
                            event_slug=event_slug
                        )
                        await self.db.add_tracked_market(tracked_market)
                        return event_data["created_at"] >= cutoff

        # Fallback: fetch from API by condition ID
        api_market = await self.gamma_client.get_market_by_condition(condition_id)
        if api_market:
            tracked_market = TrackedMarket(
                condition_id=api_market.condition_id,
                title=api_market.question,
                created_at=api_market.created_at,
                event_slug=api_market.event_slug
            )
            await self.db.add_tracked_market(tracked_market)
            return api_market.created_at >= cutoff

        return False

    async def get_market_info(self, condition_id: str, event_slug: str = None, title: str = None) -> TrackedMarket | None:
        """Get market information."""
        market = await self.db.get_tracked_market(condition_id)
        if market:
            return market

        # Try looking up by event slug (more reliable)
        if event_slug:
            event_data = await self.gamma_client.get_event_by_slug(event_slug)
            if event_data:
                # Find the market in this event
                for m in event_data.get("markets", []):
                    if m.get("conditionId") == condition_id:
                        tracked_market = TrackedMarket(
                            condition_id=condition_id,
                            title=m.get("question", event_data.get("title", title or "Unknown")),
                            created_at=event_data["created_at"],
                            event_slug=event_slug
                        )
                        await self.db.add_tracked_market(tracked_market)
                        return tracked_market

        # Fallback: fetch from API by condition ID
        api_market = await self.gamma_client.get_market_by_condition(condition_id)
        if api_market:
            tracked_market = TrackedMarket(
                condition_id=api_market.condition_id,
                title=api_market.question,
                created_at=api_market.created_at,
                event_slug=api_market.event_slug
            )
            await self.db.add_tracked_market(tracked_market)
            return tracked_market

        # If we have title from trade data, create a minimal record
        if title:
            tracked_market = TrackedMarket(
                condition_id=condition_id,
                title=title,
                created_at=datetime.now(timezone.utc),  # Unknown, assume recent
                event_slug=event_slug
            )
            await self.db.add_tracked_market(tracked_market)
            return tracked_market

        return None
