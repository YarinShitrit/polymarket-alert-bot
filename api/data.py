import httpx
from datetime import datetime, timezone
from typing import Optional
from pydantic import BaseModel
import config


class Trade(BaseModel):
    id: str
    user_address: str
    condition_id: str
    amount: float  # USD value
    side: str  # BUY or SELL
    outcome: str  # YES or NO
    timestamp: datetime
    transaction_hash: Optional[str] = None
    title: Optional[str] = None
    event_slug: Optional[str] = None


class DataAPIClient:
    def __init__(self):
        self.base_url = config.DATA_API_URL
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=30.0)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()

    async def get_large_trades(self, min_amount: float = 5000, limit: int = 100) -> list[Trade]:
        """Fetch recent trades above the minimum amount threshold."""
        params = {
            "limit": limit
        }

        response = await self._client.get(
            f"{self.base_url}/trades",
            params=params
        )
        response.raise_for_status()
        trades_data = response.json()

        trades = []
        for trade_data in trades_data:
            amount = self._parse_amount(trade_data)
            if amount < min_amount:
                continue

            trade = self._parse_trade(trade_data, amount)
            if trade:
                trades.append(trade)

        return trades

    async def get_trades_for_market(
        self,
        condition_id: str,
        min_amount: float = 5000,
        limit: int = 100
    ) -> list[Trade]:
        """Fetch trades for a specific market."""
        params = {
            "market": condition_id,
            "limit": limit
        }

        response = await self._client.get(
            f"{self.base_url}/trades",
            params=params
        )
        response.raise_for_status()
        trades_data = response.json()

        trades = []
        for trade_data in trades_data:
            amount = self._parse_amount(trade_data)
            if amount < min_amount:
                continue

            trade = self._parse_trade(trade_data, amount)
            if trade:
                trades.append(trade)

        return trades

    async def get_user_trade_history(self, user_address: str, limit: int = 10) -> list[Trade]:
        """Fetch a user's trade history to determine if they're new."""
        params = {
            "user": user_address,
            "limit": limit
        }

        response = await self._client.get(
            f"{self.base_url}/trades",
            params=params
        )
        response.raise_for_status()
        trades_data = response.json()

        trades = []
        for trade_data in trades_data:
            amount = self._parse_amount(trade_data)
            trade = self._parse_trade(trade_data, amount)
            if trade:
                trades.append(trade)

        return trades

    async def get_user_trade_count(self, user_address: str) -> int:
        """Get approximate trade count for a user."""
        # The API may not support counting, so we fetch trades and count
        trades = await self.get_user_trade_history(user_address, limit=100)
        return len(trades)

    def _parse_amount(self, trade_data: dict) -> float:
        """Parse trade amount from various possible fields."""
        # Try different field names the API might use
        for field in ["usdcSize", "size", "amount", "value"]:
            if field in trade_data:
                try:
                    return float(trade_data[field])
                except (ValueError, TypeError):
                    continue
        return 0.0

    def _parse_trade(self, trade_data: dict, amount: float) -> Optional[Trade]:
        """Parse a trade from API response."""
        try:
            # Get trade ID - use transactionHash as primary identifier
            trade_id = trade_data.get("transactionHash") or trade_data.get("id") or trade_data.get("hash")
            if not trade_id:
                return None

            # Get user address - proxyWallet is the main field in Polymarket API
            user_address = trade_data.get("proxyWallet") or trade_data.get("maker") or trade_data.get("user")
            if not user_address:
                return None

            # Get condition ID / market
            condition_id = trade_data.get("conditionId") or trade_data.get("market")
            if not condition_id:
                return None

            # Parse timestamp (Unix timestamp in seconds)
            timestamp_val = trade_data.get("timestamp") or trade_data.get("createdAt")
            if timestamp_val:
                if isinstance(timestamp_val, (int, float)):
                    timestamp = datetime.fromtimestamp(timestamp_val, tz=timezone.utc)
                else:
                    timestamp = datetime.fromisoformat(str(timestamp_val).replace("Z", "+00:00"))
            else:
                timestamp = datetime.now(timezone.utc)

            # Get side and outcome
            side = trade_data.get("side", "BUY").upper()
            outcome = trade_data.get("outcome", "")
            if not outcome:
                outcome_index = trade_data.get("outcomeIndex")
                outcome = "YES" if outcome_index == 0 else "NO" if outcome_index == 1 else "UNKNOWN"

            return Trade(
                id=str(trade_id),
                user_address=user_address,
                condition_id=str(condition_id),
                amount=amount,
                side=side,
                outcome=str(outcome).upper(),
                timestamp=timestamp,
                transaction_hash=trade_data.get("transactionHash"),
                title=trade_data.get("title"),
                event_slug=trade_data.get("eventSlug")
            )
        except Exception:
            return None
