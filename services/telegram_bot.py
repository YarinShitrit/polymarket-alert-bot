"""Multi-user Telegram bot with subscription and personalized alerts."""

import re
from datetime import datetime, timezone
from typing import Any
from functools import wraps

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from core.logging import get_logger
from database.models import User, UserPreferences
from .user_service import UserService
from .wallet_tracker import WalletTracker
import config

logger = get_logger(__name__)


def require_subscription(func):
    """Decorator to require active subscription for a command."""
    @wraps(func)
    async def wrapper(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not user:
            await update.message.reply_text(
                "Please use /start to register first."
            )
            return

        if not user.is_active:
            await update.message.reply_text(
                "Your account is not active.\n"
                "Please contact support to activate your subscription."
            )
            return

        # Check subscription tier for premium features
        return await func(self, update, context)

    return wrapper


class TelegramBot:
    """Multi-user Telegram bot with subscription support."""

    def __init__(self, db: Any, wallet_tracker: WalletTracker | None = None):
        """
        Initialize Telegram bot.

        Args:
            db: Database instance
            wallet_tracker: WalletTracker for leaderboard data (optional)
        """
        self.db = db
        self.user_service = UserService(db)
        self.wallet_tracker = wallet_tracker
        self.app: Application | None = None
        self._authorized_users: set[str] = set()  # Cache of authorized user IDs

    async def setup(self) -> Application:
        """Set up the Telegram bot application."""
        if not config.TELEGRAM_BOT_TOKEN:
            raise ValueError("TELEGRAM_BOT_TOKEN not configured")

        self.app = (
            Application.builder()
            .token(config.TELEGRAM_BOT_TOKEN)
            .build()
        )

        # Register command handlers
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CommandHandler("help", self.cmd_help))
        self.app.add_handler(CommandHandler("settings", self.cmd_settings))
        self.app.add_handler(CommandHandler("threshold", self.cmd_threshold))
        self.app.add_handler(CommandHandler("watch", self.cmd_watch))
        self.app.add_handler(CommandHandler("watchmarket", self.cmd_watch_market))
        self.app.add_handler(CommandHandler("unwatch", self.cmd_unwatch))
        self.app.add_handler(CommandHandler("watchlist", self.cmd_watchlist))
        self.app.add_handler(CommandHandler("mute", self.cmd_mute))
        self.app.add_handler(CommandHandler("unmute", self.cmd_unmute))
        self.app.add_handler(CommandHandler("stats", self.cmd_stats))
        self.app.add_handler(CommandHandler("status", self.cmd_status))
        self.app.add_handler(CommandHandler("subscribe", self.cmd_subscribe))
        self.app.add_handler(CommandHandler("alerts", self.cmd_alerts))
        self.app.add_handler(CommandHandler("leaderboard", self.cmd_leaderboard))

        # Callback query handler for inline keyboards
        self.app.add_handler(CallbackQueryHandler(self.handle_callback))

        # Handle unknown commands
        self.app.add_handler(MessageHandler(
            filters.COMMAND, self.cmd_unknown
        ))

        # Set bot commands for menu
        await self._set_bot_commands()

        logger.info("Telegram bot handlers registered")
        return self.app

    async def _set_bot_commands(self) -> None:
        """Set bot commands for the Telegram menu."""
        commands = [
            BotCommand("start", "Register and get started"),
            BotCommand("help", "Show all commands"),
            BotCommand("settings", "Configure your alerts"),
            BotCommand("threshold", "Set minimum bet amount"),
            BotCommand("alerts", "Toggle alert types"),
            BotCommand("watch", "Watch a wallet address"),
            BotCommand("watchlist", "View your watchlist"),
            BotCommand("mute", "Pause alerts temporarily"),
            BotCommand("stats", "View your statistics"),
            BotCommand("leaderboard", "Top smart money wallets"),
        ]

        if self.app:
            await self.app.bot.set_my_commands(commands)

    async def start(self) -> None:
        """Start the bot (polling mode)."""
        if not self.app:
            await self.setup()

        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling(drop_pending_updates=True)
        logger.info("Telegram bot started in polling mode")

    async def stop(self) -> None:
        """Stop the bot."""
        if self.app and self.app.updater.running:
            await self.app.updater.stop()
            await self.app.stop()
            await self.app.shutdown()
            logger.info("Telegram bot stopped")

    # ==================== Command Handlers ====================

    async def cmd_start(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /start command - register new user."""
        chat_id = str(update.effective_chat.id)
        username = update.effective_user.username
        first_name = update.effective_user.first_name

        user, created = await self.user_service.get_or_create_user(
            chat_id, username
        )

        if created:
            welcome_msg = f"""
Welcome to Polymarket Alert Bot, {first_name or 'trader'}!

I'll send you real-time alerts for:
- Large bets (${config.BET_THRESHOLD:,.0f}+)
- Smart money wallet trades (>60% win rate)
- Whale activity ($100k+ wallets)
- Market momentum spikes

*Quick Setup:*
1. Use /threshold to set your minimum bet amount
2. Use /alerts to choose which alerts you want
3. Use /watch to track specific wallets

Type /help to see all commands.

Your subscription is currently *{user.subscription_tier.upper()}*.
"""
            keyboard = [
                [
                    InlineKeyboardButton("Configure Alerts", callback_data="show_settings"),
                    InlineKeyboardButton("View Help", callback_data="show_help"),
                ],
            ]
        else:
            welcome_msg = f"""
Welcome back, {first_name or username or 'trader'}!

Your alerts are *{'active' if user.is_active else 'paused'}*.
Subscription: *{user.subscription_tier.upper()}*

Use /settings to customize your alerts.
"""
            keyboard = [
                [
                    InlineKeyboardButton("Settings", callback_data="show_settings"),
                    InlineKeyboardButton("My Stats", callback_data="show_stats"),
                ],
            ]

        await update.message.reply_text(
            welcome_msg.strip(),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    async def cmd_help(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /help command."""
        help_text = """
*Polymarket Alert Bot - Commands*

*Alert Configuration*
/settings - View and change your preferences
/threshold <amount> - Set minimum bet threshold
/alerts - Toggle different alert types

*Watchlists*
/watch <wallet> - Watch a wallet address
/watchmarket <slug> - Watch a specific market
/unwatch <value> - Remove from watchlist
/watchlist - View your watchlist

*Alert Control*
/mute <duration> - Pause alerts (e.g., 2h, 1d)
/unmute - Resume alerts

*Information*
/stats - Your alert statistics
/leaderboard - Top performing wallets
/status - Bot status

*Examples:*
`/threshold 10000` - Alert on bets $10k+
`/watch 0x1234...5678` - Track a wallet
`/mute 2h` - Pause for 2 hours
"""
        await update.message.reply_text(
            help_text.strip(),
            parse_mode="Markdown",
        )

    @require_subscription
    async def cmd_settings(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /settings command - show settings menu."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)
        prefs = await self.user_service.get_user_preferences(user.id)

        if not prefs:
            await update.message.reply_text("Error loading preferences.")
            return

        await self._send_settings_message(update.message, user, prefs)

    async def _send_settings_message(self, message, user: User, prefs: UserPreferences):
        """Send the settings message with inline keyboard."""
        mute_status = "Muted" if prefs.is_muted() else "Active"

        settings_text = f"""
*Your Alert Settings*

*Threshold:* ${prefs.bet_threshold:,.0f}
*Frequency:* {prefs.alert_frequency.title()}
*Status:* {mute_status}
*Tier:* {user.subscription_tier.title()}

*Alert Types:*
{'✅' if prefs.smart_money_alerts else '❌'} Smart Money Alerts
{'✅' if prefs.whale_alerts else '❌'} Whale Alerts
{'✅' if prefs.momentum_alerts else '❌'} Momentum Alerts

Tap buttons below to change:
"""

        keyboard = [
            [
                InlineKeyboardButton(
                    f"{'✅' if prefs.smart_money_alerts else '❌'} Smart Money",
                    callback_data="toggle_smart_money",
                ),
                InlineKeyboardButton(
                    f"{'✅' if prefs.whale_alerts else '❌'} Whales",
                    callback_data="toggle_whale",
                ),
            ],
            [
                InlineKeyboardButton(
                    f"{'✅' if prefs.momentum_alerts else '❌'} Momentum",
                    callback_data="toggle_momentum",
                ),
            ],
            [
                InlineKeyboardButton("Set Threshold", callback_data="set_threshold"),
                InlineKeyboardButton("Set Frequency", callback_data="set_frequency"),
            ],
            [
                InlineKeyboardButton("🔕 Mute 1h", callback_data="mute_1h"),
                InlineKeyboardButton("🔕 Mute 4h", callback_data="mute_4h"),
                InlineKeyboardButton("🔔 Unmute", callback_data="unmute"),
            ],
        ]

        await message.reply_text(
            settings_text.strip(),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    @require_subscription
    async def cmd_alerts(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /alerts command - toggle alert types."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)
        prefs = await self.user_service.get_user_preferences(user.id)

        keyboard = [
            [
                InlineKeyboardButton(
                    f"{'✅' if prefs.smart_money_alerts else '❌'} Smart Money (>60% win rate)",
                    callback_data="toggle_smart_money",
                ),
            ],
            [
                InlineKeyboardButton(
                    f"{'✅' if prefs.whale_alerts else '❌'} Whale Alerts ($100k+ wallets)",
                    callback_data="toggle_whale",
                ),
            ],
            [
                InlineKeyboardButton(
                    f"{'✅' if prefs.momentum_alerts else '❌'} Momentum (volume spikes)",
                    callback_data="toggle_momentum",
                ),
            ],
        ]

        await update.message.reply_text(
            "*Toggle Alert Types*\n\nTap to enable/disable:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    @require_subscription
    async def cmd_threshold(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /threshold command - set bet threshold."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not context.args:
            prefs = await self.user_service.get_user_preferences(user.id)

            keyboard = [
                [
                    InlineKeyboardButton("$1,000", callback_data="threshold_1000"),
                    InlineKeyboardButton("$5,000", callback_data="threshold_5000"),
                    InlineKeyboardButton("$10,000", callback_data="threshold_10000"),
                ],
                [
                    InlineKeyboardButton("$25,000", callback_data="threshold_25000"),
                    InlineKeyboardButton("$50,000", callback_data="threshold_50000"),
                    InlineKeyboardButton("$100,000", callback_data="threshold_100000"),
                ],
            ]

            await update.message.reply_text(
                f"*Current threshold:* ${prefs.bet_threshold:,.0f}\n\n"
                "Select a new threshold or type `/threshold <amount>`:",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
            return

        try:
            amount = float(context.args[0].replace(",", "").replace("$", ""))
            if amount < 0:
                raise ValueError("Amount must be positive")
            if amount > 10_000_000:
                raise ValueError("Amount too large")

            await self.user_service.set_bet_threshold(user.id, amount)
            await update.message.reply_text(
                f"✅ Threshold set to *${amount:,.0f}*\n\n"
                f"You'll receive alerts for bets above this amount.",
                parse_mode="Markdown",
            )

        except ValueError:
            await update.message.reply_text(
                "Invalid amount. Examples:\n"
                "`/threshold 10000`\n"
                "`/threshold 5,000`",
                parse_mode="Markdown",
            )

    @require_subscription
    async def cmd_watch(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /watch command - add wallet to watchlist."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not context.args:
            await update.message.reply_text(
                "*Watch a Wallet*\n\n"
                "Get alerts when a specific wallet makes trades.\n\n"
                "Usage: `/watch <wallet_address> [label]`\n\n"
                "Examples:\n"
                "`/watch 0x1234...5678`\n"
                "`/watch 0x1234...5678 Smart Trader`",
                parse_mode="Markdown",
            )
            return

        wallet = context.args[0]
        label = " ".join(context.args[1:]) if len(context.args) > 1 else None

        # Validate wallet address format
        if not re.match(r"^0x[a-fA-F0-9]{40}$", wallet):
            await update.message.reply_text(
                "❌ Invalid wallet address format.\n\n"
                "Should be: `0x` followed by 40 hex characters",
                parse_mode="Markdown",
            )
            return

        try:
            await self.user_service.add_to_watchlist(
                user.id, "wallet", wallet.lower(), label
            )
            display_addr = f"{wallet[:8]}...{wallet[-6:]}"
            label_text = f" ({label})" if label else ""
            await update.message.reply_text(
                f"✅ Now watching wallet `{display_addr}`{label_text}\n\n"
                f"You'll be alerted when this wallet trades.",
                parse_mode="Markdown",
            )
        except ValueError as e:
            await update.message.reply_text(f"❌ {str(e)}")

    @require_subscription
    async def cmd_watch_market(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /watchmarket command - add market to watchlist."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not context.args:
            await update.message.reply_text(
                "*Watch a Market*\n\n"
                "Get alerts for activity on a specific market.\n\n"
                "Usage: `/watchmarket <market_slug>`\n\n"
                "Example:\n"
                "`/watchmarket will-trump-win-2024`",
                parse_mode="Markdown",
            )
            return

        market_id = context.args[0]
        label = " ".join(context.args[1:]) if len(context.args) > 1 else None

        try:
            await self.user_service.add_to_watchlist(
                user.id, "market", market_id, label
            )
            await update.message.reply_text(
                f"✅ Now watching market `{market_id}`\n\n"
                f"You'll be alerted for large trades on this market.",
                parse_mode="Markdown",
            )
        except ValueError as e:
            await update.message.reply_text(f"❌ {str(e)}")

    @require_subscription
    async def cmd_unwatch(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /unwatch command - remove from watchlist."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not context.args:
            await update.message.reply_text(
                "Usage: `/unwatch <wallet_or_market>`",
                parse_mode="Markdown",
            )
            return

        value = context.args[0].lower()

        removed = await self.user_service.remove_from_watchlist(
            user.id, "wallet", value
        )
        if not removed:
            removed = await self.user_service.remove_from_watchlist(
                user.id, "market", value
            )

        if removed:
            await update.message.reply_text("✅ Removed from watchlist")
        else:
            await update.message.reply_text("❌ Item not found in watchlist")

    @require_subscription
    async def cmd_watchlist(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /watchlist command - show watchlist."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        watchlist = await self.user_service.get_watchlist(user.id)

        if not watchlist:
            await update.message.reply_text(
                "*Your Watchlist*\n\n"
                "Your watchlist is empty.\n\n"
                "Add items with:\n"
                "• `/watch <wallet>` - Watch a wallet\n"
                "• `/watchmarket <slug>` - Watch a market",
                parse_mode="Markdown",
            )
            return

        lines = ["*Your Watchlist*\n"]

        wallets = [w for w in watchlist if w.watch_type == "wallet"]
        markets = [w for w in watchlist if w.watch_type == "market"]

        if wallets:
            lines.append("\n*Wallets:*")
            for item in wallets:
                value = f"`{item.watch_value[:8]}...{item.watch_value[-6:]}`"
                label = f" - {item.label}" if item.label else ""
                lines.append(f"• {value}{label}")

        if markets:
            lines.append("\n*Markets:*")
            for item in markets:
                label = f" - {item.label}" if item.label else ""
                lines.append(f"• `{item.watch_value}`{label}")

        lines.append(f"\n_Total: {len(watchlist)} items_")

        await update.message.reply_text(
            "\n".join(lines),
            parse_mode="Markdown",
        )

    @require_subscription
    async def cmd_mute(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /mute command - pause alerts."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not context.args:
            keyboard = [
                [
                    InlineKeyboardButton("30 min", callback_data="mute_30m"),
                    InlineKeyboardButton("1 hour", callback_data="mute_1h"),
                    InlineKeyboardButton("4 hours", callback_data="mute_4h"),
                ],
                [
                    InlineKeyboardButton("8 hours", callback_data="mute_8h"),
                    InlineKeyboardButton("24 hours", callback_data="mute_24h"),
                ],
            ]
            await update.message.reply_text(
                "*Mute Alerts*\n\nSelect duration or use `/mute <duration>`\n\nExamples: `30m`, `2h`, `1d`",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
            return

        duration_str = context.args[0].lower()

        match = re.match(r"^(\d+)(m|h|d)$", duration_str)
        if not match:
            await update.message.reply_text(
                "Invalid format. Use: `30m`, `2h`, or `1d`",
                parse_mode="Markdown",
            )
            return

        amount = int(match.group(1))
        unit = match.group(2)

        if unit == "m":
            minutes = amount
        elif unit == "h":
            minutes = amount * 60
        else:
            minutes = amount * 60 * 24

        if minutes > 7 * 24 * 60:
            await update.message.reply_text("Maximum mute duration is 7 days")
            return

        muted_until = await self.user_service.mute_user(user.id, minutes)
        await update.message.reply_text(
            f"🔕 Alerts muted until *{muted_until.strftime('%Y-%m-%d %H:%M UTC')}*\n\n"
            "Use /unmute to resume.",
            parse_mode="Markdown",
        )

    @require_subscription
    async def cmd_unmute(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /unmute command - resume alerts."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        await self.user_service.unmute_user(user.id)
        await update.message.reply_text("🔔 Alerts resumed!")

    @require_subscription
    async def cmd_stats(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /stats command - show user statistics."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)
        prefs = await self.user_service.get_user_preferences(user.id)
        watchlist = await self.user_service.get_watchlist(user.id)

        member_since = user.created_at.strftime("%b %d, %Y") if user.created_at else "Unknown"

        stats_text = f"""
*Your Statistics*

*Account*
Member since: {member_since}
Subscription: {user.subscription_tier.title()}
Status: {'Active' if user.is_active else 'Inactive'}

*Settings*
Bet Threshold: ${prefs.bet_threshold:,.0f}
Alert Frequency: {prefs.alert_frequency.title()}
Alerts: {'Muted' if prefs.is_muted() else 'Active'}

*Watchlist*
Wallets watched: {len([w for w in watchlist if w.watch_type == 'wallet'])}
Markets watched: {len([w for w in watchlist if w.watch_type == 'market'])}

*Alerts Enabled*
{'✅' if prefs.smart_money_alerts else '❌'} Smart Money
{'✅' if prefs.whale_alerts else '❌'} Whale
{'✅' if prefs.momentum_alerts else '❌'} Momentum
"""

        await update.message.reply_text(
            stats_text.strip(),
            parse_mode="Markdown",
        )

    async def cmd_status(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /status command - show bot status."""
        status_text = f"""
*Bot Status*

Version: {config.APP_VERSION}
Status: 🟢 Online

*Default Settings*
Bet Threshold: ${config.BET_THRESHOLD:,.0f}
Smart Money Min Win Rate: {config.SMART_MONEY_MIN_WIN_RATE}%
Whale Threshold: ${config.WHALE_VOLUME_THRESHOLD:,.0f}

*Monitoring*
Poll Interval: {config.POLL_INTERVAL}s
"""

        await update.message.reply_text(
            status_text.strip(),
            parse_mode="Markdown",
        )

    async def cmd_subscribe(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /subscribe command - subscription info."""
        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not user:
            await update.message.reply_text("Please use /start first.")
            return

        sub_text = f"""
*Subscription Plans*

*FREE* (Current: {'✅' if user.subscription_tier == 'free' else '❌'})
• Large bet alerts
• Smart money alerts
• 5 watchlist items

*PRO* - $29/month (Current: {'✅' if user.subscription_tier == 'pro' else '❌'})
• All Free features
• Momentum alerts
• 50 watchlist items
• Priority support

*ENTERPRISE* - Contact us (Current: {'✅' if user.subscription_tier == 'enterprise' else '❌'})
• All Pro features
• Unlimited watchlist
• API access
• Webhooks
• Custom integrations

To upgrade, contact @YourSupportHandle
"""

        await update.message.reply_text(
            sub_text.strip(),
            parse_mode="Markdown",
        )

    @require_subscription
    async def cmd_leaderboard(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle /leaderboard command - show top wallets by win rate."""
        if not self.wallet_tracker:
            await update.message.reply_text(
                "*Smart Money Leaderboard*\n\nLeaderboard data not available.",
                parse_mode="Markdown",
            )
            return

        leaderboard = await self.wallet_tracker.get_wallet_leaderboard(
            metric="win_rate",
            min_trades=config.SMART_MONEY_MIN_BETS,
            limit=10,
        )

        if not leaderboard:
            await update.message.reply_text(
                "*Smart Money Leaderboard*\n\n"
                f"No wallets with {config.SMART_MONEY_MIN_BETS}+ resolved bets yet.\n\n"
                "_Check back once more trades are tracked._",
                parse_mode="Markdown",
            )
            return

        medals = ["🥇", "🥈", "🥉"]
        lines = ["*Smart Money Leaderboard*", f"_Top wallets by win rate (min {config.SMART_MONEY_MIN_BETS} bets):_\n"]

        for entry in leaderboard:
            rank = entry["rank"]
            prefix = medals[rank - 1] if rank <= 3 else f"{rank}."
            lines.append(
                f"{prefix} `{entry['address_short']}` — "
                f"{entry['win_rate']:.0f}% ({entry['resolved_trades']} bets)"
            )

        lines.append("\n_Use /watch <address> to track any wallet._")

        await update.message.reply_text(
            "\n".join(lines),
            parse_mode="Markdown",
        )

    async def cmd_unknown(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle unknown commands."""
        await update.message.reply_text(
            "Unknown command. Use /help to see available commands."
        )

    # ==================== Callback Handler ====================

    async def handle_callback(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> None:
        """Handle inline keyboard button presses."""
        query = update.callback_query
        await query.answer()

        chat_id = str(update.effective_chat.id)
        user = await self.user_service.get_user(chat_id)

        if not user:
            await query.edit_message_text("Please use /start first to register.")
            return

        prefs = await self.user_service.get_user_preferences(user.id)
        if not prefs:
            await query.edit_message_text("Error loading preferences.")
            return

        data = query.data

        # Toggle alerts
        if data == "toggle_smart_money":
            new_value = not prefs.smart_money_alerts
            await self.user_service.toggle_smart_money_alerts(user.id, new_value)
            await query.edit_message_text(
                f"{'✅' if new_value else '❌'} Smart Money alerts {'enabled' if new_value else 'disabled'}",
            )

        elif data == "toggle_whale":
            new_value = not prefs.whale_alerts
            await self.user_service.toggle_whale_alerts(user.id, new_value)
            await query.edit_message_text(
                f"{'✅' if new_value else '❌'} Whale alerts {'enabled' if new_value else 'disabled'}",
            )

        elif data == "toggle_momentum":
            new_value = not prefs.momentum_alerts
            await self.user_service.toggle_momentum_alerts(user.id, new_value)
            await query.edit_message_text(
                f"{'✅' if new_value else '❌'} Momentum alerts {'enabled' if new_value else 'disabled'}",
            )

        # Threshold shortcuts
        elif data.startswith("threshold_"):
            amount = int(data.replace("threshold_", ""))
            await self.user_service.set_bet_threshold(user.id, amount)
            await query.edit_message_text(
                f"✅ Threshold set to ${amount:,}"
            )

        # Mute shortcuts
        elif data.startswith("mute_"):
            duration = data.replace("mute_", "")
            minutes = {
                "30m": 30,
                "1h": 60,
                "4h": 240,
                "8h": 480,
                "24h": 1440,
            }.get(duration, 60)

            muted_until = await self.user_service.mute_user(user.id, minutes)
            await query.edit_message_text(
                f"🔕 Alerts muted until {muted_until.strftime('%H:%M UTC')}"
            )

        elif data == "unmute":
            await self.user_service.unmute_user(user.id)
            await query.edit_message_text("🔔 Alerts resumed!")

        # Frequency
        elif data == "set_frequency":
            keyboard = [
                [
                    InlineKeyboardButton("Instant", callback_data="freq_instant"),
                    InlineKeyboardButton("Hourly", callback_data="freq_hourly"),
                    InlineKeyboardButton("Daily", callback_data="freq_daily"),
                ],
            ]
            await query.edit_message_text(
                "Choose alert frequency:",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )

        elif data.startswith("freq_"):
            frequency = data.replace("freq_", "")
            await self.user_service.set_alert_frequency(user.id, frequency)
            await query.edit_message_text(
                f"✅ Alert frequency set to {frequency.title()}"
            )

        # Navigation
        elif data == "show_settings":
            prefs = await self.user_service.get_user_preferences(user.id)
            await self._send_settings_message(query.message, user, prefs)

        elif data == "show_help":
            await query.edit_message_text(
                "Use /help to see all commands."
            )

        elif data == "show_stats":
            await query.edit_message_text(
                "Use /stats to see your statistics."
            )

        elif data == "set_threshold":
            keyboard = [
                [
                    InlineKeyboardButton("$1,000", callback_data="threshold_1000"),
                    InlineKeyboardButton("$5,000", callback_data="threshold_5000"),
                    InlineKeyboardButton("$10,000", callback_data="threshold_10000"),
                ],
                [
                    InlineKeyboardButton("$25,000", callback_data="threshold_25000"),
                    InlineKeyboardButton("$50,000", callback_data="threshold_50000"),
                ],
            ]
            await query.edit_message_text(
                f"Current: ${prefs.bet_threshold:,.0f}\n\nSelect new threshold:",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )

    # ==================== Alert Sending ====================

    async def send_alert_to_user(
        self,
        chat_id: str,
        message: str,
        parse_mode: str = "HTML",
    ) -> bool:
        """
        Send an alert message to a specific user.

        Args:
            chat_id: Telegram chat ID
            message: Alert message
            parse_mode: Message parse mode

        Returns:
            True if sent successfully
        """
        if not self.app:
            logger.error("Bot not initialized")
            return False

        try:
            await self.app.bot.send_message(
                chat_id=chat_id,
                text=message,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
            return True
        except Exception as e:
            logger.error(
                "Failed to send alert",
                chat_id=chat_id,
                error=str(e),
            )
            return False

    async def broadcast_alert(
        self,
        user_ids: list[str],
        message: str,
        parse_mode: str = "HTML",
    ) -> int:
        """
        Broadcast an alert to multiple users.

        Args:
            user_ids: List of Telegram chat IDs
            message: Alert message
            parse_mode: Message parse mode

        Returns:
            Number of successful sends
        """
        success_count = 0
        for chat_id in user_ids:
            if await self.send_alert_to_user(chat_id, message, parse_mode):
                success_count += 1
        return success_count
