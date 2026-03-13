import httpx
from datetime import datetime, timedelta, timezone
from typing import Optional
from pydantic import BaseModel
import config


class Market(BaseModel):
    condition_id: str
    question: str
    event_slug: Optional[str] = None
    created_at: datetime
    closed: bool = False


class GammaAPIClient:
    def __init__(self):
        self.base_url = config.GAMMA_API_URL
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=30.0)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()

    async def get_recent_markets(self, days: int = 7) -> list[Market]:
        """Fetch markets created within the last N days."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        markets = []
        offset = 0
        limit = 100

        while True:
            params = {
                "order": "startDate",
                "ascending": "false",
                "closed": "false",
                "limit": limit,
                "offset": offset
            }

            response = await self._client.get(
                f"{self.base_url}/events",
                params=params
            )
            response.raise_for_status()
            events = response.json()

            if not events:
                break

            for event in events:
                # Parse the event start date
                start_date_str = event.get("startDate") or event.get("createdAt")
                if not start_date_str:
                    continue

                try:
                    # Handle various date formats
                    if "T" in start_date_str:
                        created_at = datetime.fromisoformat(start_date_str.replace("Z", "+00:00"))
                    else:
                        created_at = datetime.strptime(start_date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                except ValueError:
                    continue

                # Stop if we've gone past our cutoff
                if created_at < cutoff:
                    return markets

                # Extract markets from the event
                event_markets = event.get("markets", [])
                for market_data in event_markets:
                    condition_id = market_data.get("conditionId")
                    if not condition_id:
                        continue

                    markets.append(Market(
                        condition_id=condition_id,
                        question=market_data.get("question", event.get("title", "Unknown")),
                        event_slug=event.get("slug"),
                        created_at=created_at,
                        closed=market_data.get("closed", False)
                    ))

            offset += limit

            # Safety limit
            if offset > 1000:
                break

        return markets

    async def get_market_by_condition(self, condition_id: str) -> Optional[Market]:
        """Fetch a specific market by its condition ID."""
        params = {"conditionId": condition_id}

        response = await self._client.get(
            f"{self.base_url}/markets",
            params=params
        )
        response.raise_for_status()
        markets = response.json()

        if not markets:
            return None

        market_data = markets[0]
        created_at_str = market_data.get("createdAt") or market_data.get("startDate")

        try:
            if created_at_str and "T" in created_at_str:
                created_at = datetime.fromisoformat(created_at_str.replace("Z", "+00:00"))
            else:
                created_at = datetime.now(timezone.utc)
        except ValueError:
            created_at = datetime.now(timezone.utc)

        return Market(
            condition_id=condition_id,
            question=market_data.get("question", "Unknown"),
            event_slug=market_data.get("eventSlug"),
            created_at=created_at,
            closed=market_data.get("closed", False)
        )

    async def get_event_by_slug(self, slug: str) -> Optional[dict]:
        """Fetch an event by its slug and return event data with start date."""
        params = {"slug": slug}

        response = await self._client.get(
            f"{self.base_url}/events",
            params=params
        )
        response.raise_for_status()
        events = response.json()

        if not events:
            return None

        event = events[0]
        start_date_str = event.get("startDate") or event.get("createdAt")

        try:
            if start_date_str and "T" in start_date_str:
                created_at = datetime.fromisoformat(start_date_str.replace("Z", "+00:00"))
            else:
                created_at = datetime.now(timezone.utc)
        except ValueError:
            created_at = datetime.now(timezone.utc)

        return {
            "slug": slug,
            "title": event.get("title", "Unknown"),
            "created_at": created_at,
            "markets": event.get("markets", [])
        }
