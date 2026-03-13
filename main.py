"""
Polymarket Alert Bot - Multi-User Production System

A production-grade monitoring platform that provides:
- Real-time large bet alerts
- Smart money wallet tracking
- Whale activity monitoring
- Per-user customization via Telegram
"""

import asyncio
import signal
import sys
from datetime import datetime, timezone

import config
from core.logging import setup_logging, get_logger, new_correlation_id
from core.health import (
    HealthChecker,
    create_health_app,
    check_database_health,
    check_api_health,
    HealthStatus,
    ComponentHealth,
)
from database import Database, PostgresDatabase
from api import GammaAPIClient, DataAPIClient
from services import (
    MarketTracker,
    UserTracker,
    AlertService,
    UserService,
    AlertRouter,
    WalletTracker,
    SmartMoneyService,
    MomentumDetector,
)
from services.telegram_bot import TelegramBot

# Initialize logging
setup_logging(
    level=config.LOG_LEVEL,
    json_output=config.LOG_JSON,
    service_name=config.APP_NAME,
)

logger = get_logger(__name__)


class GracefulShutdown:
    """Handle graceful shutdown on signals."""

    def __init__(self):
        self.shutdown_event = asyncio.Event()

    def trigger(self):
        """Trigger shutdown."""
        logger.info("Shutdown triggered")
        self.shutdown_event.set()

    async def wait(self):
        """Wait for shutdown signal."""
        await self.shutdown_event.wait()

    def setup_handlers(self):
        """Set up signal handlers."""
        loop = asyncio.get_running_loop()

        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self.trigger)
            except NotImplementedError:
                signal.signal(sig, lambda s, f: self.trigger())


async def create_database() -> Database | PostgresDatabase:
    """Create and connect to the appropriate database."""
    if config.DATABASE_TYPE == "postgres":
        db = PostgresDatabase(
            database_url=config.DATABASE_URL,
            min_pool_size=config.DB_POOL_MIN_SIZE,
            max_pool_size=config.DB_POOL_MAX_SIZE,
        )
    else:
        db = Database(config.DATABASE_PATH)

    await db.connect()
    return db


async def run_monitoring_loop(
    db: Database | PostgresDatabase,
    data_client: DataAPIClient,
    market_tracker: MarketTracker,
    telegram_bot: TelegramBot,
    user_service: UserService,
    wallet_tracker: WalletTracker,
    smart_money_service: SmartMoneyService,
    momentum_detector: MomentumDetector,
    shutdown: GracefulShutdown,
):
    """
    Main monitoring loop - polls for trades and routes alerts to users.
    """
    logger.info(
        "Starting monitoring loop",
        bet_threshold=config.BET_THRESHOLD,
        poll_interval=config.POLL_INTERVAL,
    )

    while not shutdown.shutdown_event.is_set():
        new_correlation_id()

        try:
            await process_trades(
                db,
                data_client,
                market_tracker,
                telegram_bot,
                user_service,
                wallet_tracker,
                smart_money_service,
                momentum_detector,
            )
        except Exception as e:
            logger.exception("Error in monitoring cycle", error=str(e))

        # Wait for next poll or shutdown
        try:
            await asyncio.wait_for(
                shutdown.wait(),
                timeout=config.POLL_INTERVAL,
            )
            break
        except asyncio.TimeoutError:
            pass


async def process_trades(
    db: Database | PostgresDatabase,
    data_client: DataAPIClient,
    market_tracker: MarketTracker,
    telegram_bot: TelegramBot,
    user_service: UserService,
    wallet_tracker: WalletTracker,
    smart_money_service: SmartMoneyService,
    momentum_detector: MomentumDetector,
):
    """Process new trades and send alerts to matching users."""
    logger.info("Processing trades")

    # Fetch trades above minimum threshold; per-user thresholds applied below
    min_threshold = 1000
    all_trades = await data_client.get_large_trades(
        min_amount=min_threshold,
        limit=500,
    )

    logger.info("Fetched trades", count=len(all_trades))

    if not all_trades:
        return

    # Get all active users
    active_users = await user_service.get_all_active_users()

    if not active_users:
        logger.debug("No active users to alert")
        return

    # Process each trade
    for trade in all_trades:
        # Skip if already alerted globally
        if await db.alert_exists(trade.id):
            continue

        # Get market info
        market_info = await market_tracker.get_market_info(
            trade.condition_id,
            event_slug=trade.event_slug,
            title=trade.title,
        )

        if not market_info:
            continue

        # Track wallet and check for smart money/whale
        wallet = await wallet_tracker.get_wallet(trade.user_address)
        is_smart_money = wallet and wallet.is_smart_money() if wallet else False
        is_whale = wallet and wallet.is_whale if wallet else False

        # Send to matching users
        for user in active_users:
            prefs = await user_service.get_user_preferences(user.id)
            if not prefs:
                continue

            # Skip muted users
            if prefs.is_muted():
                continue

            # Check threshold
            if trade.amount < prefs.bet_threshold:
                continue

            # Check watchlist
            watchlist_match = await user_service.check_watchlist_match(
                user.id,
                wallet_address=trade.user_address,
                condition_id=trade.condition_id,
                market_title=market_info.title,
            )

            # Determine if we should alert this user
            should_alert = False
            alert_reason = []

            # Large bet alert (always if above threshold)
            if trade.amount >= prefs.bet_threshold:
                should_alert = True
                alert_reason.append("large_bet")

            # Smart money alert
            if is_smart_money and prefs.smart_money_alerts:
                should_alert = True
                alert_reason.append("smart_money")

            # Whale alert
            if is_whale and prefs.whale_alerts:
                should_alert = True
                alert_reason.append("whale")

            # Watchlist alert
            if watchlist_match:
                should_alert = True
                alert_reason.append("watchlist")

            if not should_alert:
                continue

            # Format and send alert
            message = format_user_alert(
                trade,
                market_info,
                wallet,
                alert_reason,
                watchlist_match,
            )

            await telegram_bot.send_alert_to_user(
                user.telegram_chat_id,
                message,
                parse_mode="HTML",
            )

            logger.debug(
                "Alert sent",
                user_id=user.id,
                trade_id=trade.id,
                reasons=alert_reason,
            )

        # Record volume for momentum tracking
        await momentum_detector.record_trade_volume(
            trade.condition_id,
            trade.amount,
            trade.outcome,
        )

        # Mark trade as alerted globally
        from database.models import SentAlert
        alert = SentAlert(
            user_address=trade.user_address,
            condition_id=trade.condition_id,
            trade_id=trade.id,
            amount=trade.amount,
            sent_at=datetime.now(timezone.utc),
        )
        await db.add_sent_alert(alert)

    # Check all markets for momentum spikes and alert users
    await _send_momentum_alerts(db, momentum_detector, user_service, telegram_bot)

    logger.info("Trade processing complete")


async def _send_momentum_alerts(
    db: Database | PostgresDatabase,
    momentum_detector: MomentumDetector,
    user_service: UserService,
    telegram_bot: TelegramBot,
) -> None:
    """Check for momentum spikes and alert users who have momentum alerts enabled."""
    try:
        spikes = await momentum_detector.check_all_markets()
    except Exception as e:
        logger.warning("Momentum check failed", error=str(e))
        return

    if not spikes:
        return

    active_users = await user_service.get_all_active_users()

    for spike in spikes:
        for user in active_users:
            prefs = await user_service.get_user_preferences(user.id)
            if not prefs or prefs.is_muted() or not prefs.momentum_alerts:
                continue

            market_title = spike.get("market_title", spike["condition_id"])
            multiplier = spike["volume_multiplier"]
            current_vol = spike["current_volume"]
            yes_pct = spike.get("yes_percentage", 50.0)

            message = (
                f"<b>MOMENTUM ALERT</b>\n\n"
                f"<b>Market:</b> {market_title}\n"
                f"<b>Volume Spike:</b> {multiplier:.1f}x normal\n"
                f"<b>Current Hour Volume:</b> ${current_vol:,.0f}\n"
                f"<b>Direction:</b> YES {yes_pct:.0f}% / NO {100 - yes_pct:.0f}%\n\n"
                f"<i>Unusual activity detected — high volume surge</i>"
            )

            await telegram_bot.send_alert_to_user(
                user.telegram_chat_id,
                message,
                parse_mode="HTML",
            )

        logger.info(
            "Momentum alert sent",
            condition_id=spike["condition_id"],
            multiplier=spike["volume_multiplier"],
        )


def format_user_alert(
    trade,
    market,
    wallet,
    alert_reasons: list[str],
    watchlist_match: list,
) -> str:
    """Format an alert message for a user."""

    # Header based on alert type
    if "smart_money" in alert_reasons:
        header = f"SMART MONEY ALERT"
        win_rate = wallet.win_rate if wallet else 0
        subheader = f"Win Rate: {win_rate:.0f}%"
    elif "whale" in alert_reasons:
        header = f"WHALE ALERT"
        volume = wallet.total_volume if wallet else 0
        subheader = f"Lifetime Volume: ${volume:,.0f}"
    elif "watchlist" in alert_reasons:
        header = f"WATCHLIST ALERT"
        labels = [w.label or "Watched" for w in watchlist_match]
        subheader = f"Match: {', '.join(labels)}"
    else:
        header = f"LARGE BET ALERT"
        subheader = f"${trade.amount:,.0f}"

    # Format wallet address
    addr = trade.user_address
    short_addr = f"{addr[:6]}...{addr[-4:]}"

    # Format outcome
    outcome_text = f"betting {trade.outcome}" if trade.side == "BUY" else f"selling {trade.outcome}"

    # Market URL
    market_url = f"https://polymarket.com/event/{market.event_slug}" if market.event_slug else "https://polymarket.com"

    return f"""<b>{header}</b>
{subheader}

<b>Wallet:</b> <code>{short_addr}</code>
<b>Amount:</b> <b>${trade.amount:,.2f}</b>
<b>Side:</b> {trade.side} ({outcome_text})

<b>Market:</b> {market.title}

<b>Time:</b> {trade.timestamp.strftime("%H:%M UTC")}

<a href="{market_url}">View on Polymarket</a>"""


async def run_health_server(
    health_checker: HealthChecker,
    shutdown: GracefulShutdown,
):
    """Run the health check HTTP server."""
    if not config.HEALTH_CHECK_ENABLED:
        return

    import uvicorn

    app = create_health_app(health_checker)

    server_config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=config.HEALTH_CHECK_PORT,
        log_level="warning",
    )
    server = uvicorn.Server(server_config)

    task = asyncio.create_task(server.serve())

    await shutdown.wait()

    server.should_exit = True
    await task


async def main():
    """Application entry point."""
    logger.info(
        "Starting Polymarket Alert Bot",
        version=config.APP_VERSION,
        database_type=config.DATABASE_TYPE,
    )

    # Validate configuration
    config_errors = config.validate_config()
    for error in config_errors:
        logger.warning("Configuration issue", message=error)

    if not config.TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN is required")
        sys.exit(1)

    # Set up graceful shutdown
    shutdown = GracefulShutdown()
    shutdown.setup_handlers()

    # Initialize database
    db = await create_database()
    logger.info("Database connected", type=config.DATABASE_TYPE)

    # Initialize health checker
    health_checker = HealthChecker(version=config.APP_VERSION)

    # Initialize services
    async with GammaAPIClient() as gamma_client, DataAPIClient() as data_client:

        # Core services
        market_tracker = MarketTracker(db, gamma_client)
        user_tracker = UserTracker(db, data_client)
        user_service = UserService(db)
        wallet_tracker = WalletTracker(db)
        smart_money_service = SmartMoneyService(db, wallet_tracker)
        momentum_detector = MomentumDetector(db)

        # Telegram bot
        telegram_bot = TelegramBot(db, wallet_tracker=wallet_tracker)
        await telegram_bot.setup()

        # Register health checks
        health_checker.register_check(
            "database",
            lambda: check_database_health(db),
        )
        health_checker.register_check(
            "gamma_api",
            lambda: check_api_health(gamma_client, "gamma_api"),
        )
        health_checker.register_check(
            "data_api",
            lambda: check_api_health(data_client, "data_api"),
        )

        async def check_telegram_bot_health():
            if telegram_bot.app and telegram_bot.app.bot:
                return ComponentHealth(
                    name="telegram_bot",
                    status=HealthStatus.HEALTHY,
                    message="Bot is running",
                )
            return ComponentHealth(
                name="telegram_bot",
                status=HealthStatus.UNHEALTHY,
                message="Bot not initialized",
            )

        health_checker.register_check("telegram_bot", check_telegram_bot_health)

        logger.info("All services initialized")

        try:
            # Start Telegram bot
            await telegram_bot.start()
            logger.info("Telegram bot started - users can now interact")

            # Run all services concurrently
            await asyncio.gather(
                run_health_server(health_checker, shutdown),
                run_monitoring_loop(
                    db,
                    data_client,
                    market_tracker,
                    telegram_bot,
                    user_service,
                    wallet_tracker,
                    smart_money_service,
                    momentum_detector,
                    shutdown,
                ),
            )

        except Exception as e:
            logger.exception("Unexpected error", error=str(e))
        finally:
            logger.info("Shutting down...")
            await telegram_bot.stop()
            await db.close()
            logger.info("Shutdown complete")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Received keyboard interrupt")
    except Exception as e:
        logger.exception("Fatal error", error=str(e))
        sys.exit(1)
