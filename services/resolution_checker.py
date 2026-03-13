"""Market resolution checker service."""

from datetime import datetime, timezone
from typing import Any

from core.logging import get_logger
from database.models import Market
from api.gamma import GammaAPIClient
from .wallet_tracker import WalletTracker
import config

logger = get_logger(__name__)


class ResolutionChecker:
    """Service for checking market resolutions and updating wallet stats."""

    def __init__(
        self,
        db: Any,
        gamma_client: GammaAPIClient,
        wallet_tracker: WalletTracker,
    ):
        """
        Initialize resolution checker.

        Args:
            db: Database instance
            gamma_client: Gamma API client
            wallet_tracker: WalletTracker instance
        """
        self.db = db
        self.gamma_client = gamma_client
        self.wallet_tracker = wallet_tracker

    async def check_all_pending_markets(self) -> dict:
        """
        Check all unresolved markets for resolution.

        Returns:
            Dict with statistics about checked markets
        """
        logger.info("Starting market resolution check")

        unresolved_markets = await self.db.get_unresolved_markets()
        logger.info(f"Checking {len(unresolved_markets)} unresolved markets")

        stats = {
            "checked": 0,
            "resolved": 0,
            "errors": 0,
            "wallets_updated": 0,
        }

        for market in unresolved_markets:
            try:
                resolved = await self.check_market_resolution(market)
                stats["checked"] += 1

                if resolved:
                    stats["resolved"] += 1
                    # Update wallets who had positions
                    wallets_updated = await self.update_wallets_for_market(market)
                    stats["wallets_updated"] += wallets_updated

            except Exception as e:
                logger.error(
                    "Error checking market resolution",
                    condition_id=market.condition_id,
                    error=str(e),
                )
                stats["errors"] += 1

        logger.info(
            "Market resolution check complete",
            **stats,
        )

        return stats

    async def check_market_resolution(self, market: Market) -> bool:
        """
        Check if a market has been resolved.

        Args:
            market: Market to check

        Returns:
            True if market was resolved, False otherwise
        """
        # Fetch current market state from API
        api_market = await self.gamma_client.get_market_by_condition(
            market.condition_id
        )

        if not api_market:
            logger.debug(
                "Could not fetch market from API",
                condition_id=market.condition_id,
            )
            return False

        # Check if market is closed/resolved
        if not api_market.closed:
            return False

        # Try to get resolution info from API response
        # Note: This depends on the actual API response structure
        # You may need to adjust based on the real API

        # For now, we'll mark as resolved and assume we need to
        # get the winning outcome from another source
        winning_outcome = await self._get_winning_outcome(market.condition_id)

        if winning_outcome:
            market.resolved_at = datetime.now(timezone.utc)
            market.winning_outcome = winning_outcome
            await self.db.upsert_market(market)

            logger.info(
                "Market resolved",
                condition_id=market.condition_id,
                title=market.title[:50],
                winning_outcome=winning_outcome,
            )

            return True

        return False

    async def _get_winning_outcome(self, condition_id: str) -> str | None:
        """
        Get the winning outcome for a resolved market.

        This is a placeholder - you'll need to implement based on
        how Polymarket reports resolution outcomes.

        Args:
            condition_id: Market condition ID

        Returns:
            'YES' or 'NO' if resolved, None otherwise
        """
        # TODO: Implement actual resolution lookup
        # This might involve:
        # 1. Checking the Gamma API for resolution status
        # 2. Checking on-chain data via Polygon
        # 3. Using a third-party resolution oracle

        # For now, return None (market not resolved)
        return None

    async def update_wallets_for_market(self, market: Market) -> int:
        """
        Update wallet statistics for all wallets with positions in a resolved market.

        Args:
            market: Resolved market

        Returns:
            Number of wallets updated
        """
        if not market.winning_outcome:
            return 0

        # Get all trades for this market
        # This would need a new DB method to get trades by condition_id

        # For each trade, determine if it was a win or loss
        # and update the wallet's stats

        wallets_updated = 0

        # Get trades for this market (we'd need to add this method to DB)
        # trades = await self.db.get_trades_for_market(market.condition_id)

        # For now, this is a placeholder
        logger.debug(
            "Would update wallets for resolved market",
            condition_id=market.condition_id,
            winning_outcome=market.winning_outcome,
        )

        return wallets_updated

    async def manually_resolve_market(
        self,
        condition_id: str,
        winning_outcome: str,
    ) -> bool:
        """
        Manually resolve a market (admin function).

        Args:
            condition_id: Market condition ID
            winning_outcome: 'YES' or 'NO'

        Returns:
            True if successfully resolved
        """
        if winning_outcome not in ("YES", "NO"):
            raise ValueError("winning_outcome must be 'YES' or 'NO'")

        market = await self.db.get_market(condition_id)
        if not market:
            logger.warning(
                "Market not found for manual resolution",
                condition_id=condition_id,
            )
            return False

        if market.resolved_at:
            logger.warning(
                "Market already resolved",
                condition_id=condition_id,
            )
            return False

        market.resolved_at = datetime.now(timezone.utc)
        market.winning_outcome = winning_outcome
        await self.db.upsert_market(market)

        # Update wallets
        await self.update_wallets_for_market(market)

        logger.info(
            "Manually resolved market",
            condition_id=condition_id,
            winning_outcome=winning_outcome,
        )

        return True
