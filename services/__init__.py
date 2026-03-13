from .market_tracker import MarketTracker
from .user_tracker import UserTracker
from .alert_service import AlertService
from .user_service import UserService
from .alert_router import AlertRouter
from .wallet_tracker import WalletTracker
from .smart_money import SmartMoneyService
from .momentum_detector import MomentumDetector
from .resolution_checker import ResolutionChecker

# Optional imports (require additional dependencies)
try:
    from .telegram_bot import TelegramBot
except ImportError:
    TelegramBot = None

__all__ = [
    # Core services
    "MarketTracker",
    "UserTracker",
    "AlertService",
    # Multi-user services
    "UserService",
    "AlertRouter",
    "TelegramBot",
    # Wallet tracking
    "WalletTracker",
    "SmartMoneyService",
    # Market intelligence
    "MomentumDetector",
    "ResolutionChecker",
]
