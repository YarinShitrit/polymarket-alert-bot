import httpx
from datetime import datetime, timezone
from database import Database, SentAlert
from database.models import TrackedMarket
from api.data import Trade
import config


class AlertService:
    def __init__(self, db: Database):
        self.db = db
        self.bot_token = config.TELEGRAM_BOT_TOKEN
        self.chat_id = config.TELEGRAM_CHAT_ID
        self.api_url = f"https://api.telegram.org/bot{self.bot_token}"

    def _format_address(self, address: str) -> str:
        """Format wallet address for display."""
        if len(address) > 12:
            return f"{address[:6]}...{address[-4:]}"
        return address

    def _format_message(self, trade: Trade, market: TrackedMarket, is_new_user: bool) -> str:
        """Format the alert as Telegram message with HTML."""
        user_label = " (NEW USER)" if is_new_user else ""
        outcome_text = f"betting {trade.outcome}" if trade.side == "BUY" else f"selling {trade.outcome}"
        market_url = f"https://polymarket.com/event/{market.event_slug}" if market.event_slug else "https://polymarket.com"

        return f"""🚨 <b>New Large Bet Alert!</b>

👤 <b>User:</b> <code>{self._format_address(trade.user_address)}</code>{user_label}

📊 <b>Market:</b> {market.title}

💰 <b>Amount:</b> <b>${trade.amount:,.2f}</b>

📈 <b>Side:</b> {trade.side} ({outcome_text})

🕐 <b>Time:</b> {trade.timestamp.strftime("%Y-%m-%d %H:%M UTC")}

🔗 <a href="{market_url}">View on Polymarket</a>"""

    async def send_alert(self, trade: Trade, market: TrackedMarket, is_new_user: bool = True) -> bool:
        """Send a Telegram alert for a trade."""
        if await self.db.alert_exists(trade.id):
            return False

        if not self.bot_token or not self.chat_id:
            print(f"[ALERT] Would send Telegram message for trade {trade.id} but Telegram not configured")
            print(self._format_message(trade, market, is_new_user))
            return False

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.api_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": self._format_message(trade, market, is_new_user),
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False
                    }
                )
                response.raise_for_status()

            alert = SentAlert(
                user_address=trade.user_address,
                condition_id=trade.condition_id,
                trade_id=trade.id,
                amount=trade.amount,
                sent_at=datetime.now(timezone.utc)
            )
            await self.db.add_sent_alert(alert)

            return True

        except Exception as e:
            print(f"[ERROR] Failed to send Telegram message: {e}")
            return False

    async def already_alerted(self, trade_id: str) -> bool:
        """Check if we already sent an alert for this trade."""
        return await self.db.alert_exists(trade_id)

    def _format_batch_message(self, trades: list) -> str:
        """Format batch alert as Telegram message with HTML."""
        total_amount = sum(t[0].amount for t in trades)

        lines = [
            f"🚨 <b>Polymarket Large Bet Alert</b>",
            f"📊 {len(trades)} trades totaling <b>${total_amount:,.2f}</b>",
            "",
            "━" * 20,
        ]

        for i, (trade, market) in enumerate(trades, 1):
            outcome_text = f"betting {trade.outcome}" if trade.side == "BUY" else f"selling {trade.outcome}"
            market_url = f"https://polymarket.com/event/{market.event_slug}" if market.event_slug else "https://polymarket.com"

            lines.extend([
                "",
                f"<b>#{i}</b> - <b>${trade.amount:,.2f}</b>",
                f"📊 <a href=\"{market_url}\">{market.title[:60]}</a>",
                f"📈 {trade.side} ({outcome_text})",
                f"👤 <code>{self._format_address(trade.user_address)}</code>",
                f"🕐 {trade.timestamp.strftime('%H:%M UTC')}",
            ])

        return "\n".join(lines)

    async def send_batch_alert(self, trades: list) -> bool:
        """Send a single Telegram message for multiple trades."""
        if not trades:
            return False

        if not self.bot_token or not self.chat_id:
            print(f"[ALERT] Would send Telegram message for {len(trades)} trades but Telegram not configured")
            print(self._format_batch_message(trades))
            return False

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.api_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": self._format_batch_message(trades),
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True
                    }
                )
                response.raise_for_status()

            # Record all trades as alerted
            for trade, market in trades:
                alert = SentAlert(
                    user_address=trade.user_address,
                    condition_id=trade.condition_id,
                    trade_id=trade.id,
                    amount=trade.amount,
                    sent_at=datetime.now(timezone.utc)
                )
                await self.db.add_sent_alert(alert)

            return True

        except Exception as e:
            print(f"[ERROR] Failed to send Telegram batch message: {e}")
            return False

    async def test_connection(self) -> bool:
        """Test the Telegram bot connection."""
        if not self.bot_token or not self.chat_id:
            print("[WARNING] Telegram not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env")
            return False

        try:
            async with httpx.AsyncClient() as client:
                # Test bot token by getting bot info
                response = await client.get(f"{self.api_url}/getMe")
                response.raise_for_status()
                bot_info = response.json()

                if not bot_info.get("ok"):
                    print(f"[ERROR] Invalid bot token")
                    return False

                # Send a test message
                response = await client.post(
                    f"{self.api_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": "✅ Polymarket Alert Bot connected successfully!",
                        "parse_mode": "HTML"
                    }
                )
                response.raise_for_status()

            return True
        except Exception as e:
            print(f"[ERROR] Telegram connection test failed: {e}")
            return False
