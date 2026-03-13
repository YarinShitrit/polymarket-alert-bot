"""Unit tests for smart money detection and wallet models."""

import pytest

from database.models import Wallet
from tests.conftest import WalletFactory


class TestWalletWinRate:
    """Tests for wallet win rate calculation."""

    def test_win_rate_calculation(self):
        """Test basic win rate calculation."""
        wallet = WalletFactory.create(
            winning_trades=7,
            resolved_trades=10,
        )
        assert wallet.win_rate == 70.0

    def test_win_rate_zero_trades(self):
        """Test win rate with no resolved trades."""
        wallet = WalletFactory.create(
            winning_trades=0,
            resolved_trades=0,
        )
        assert wallet.win_rate == 0.0

    def test_win_rate_all_wins(self):
        """Test win rate with all winning trades."""
        wallet = WalletFactory.create(
            winning_trades=10,
            resolved_trades=10,
        )
        assert wallet.win_rate == 100.0

    def test_win_rate_no_wins(self):
        """Test win rate with no winning trades."""
        wallet = WalletFactory.create(
            winning_trades=0,
            resolved_trades=10,
        )
        assert wallet.win_rate == 0.0

    def test_win_rate_precision(self):
        """Test win rate precision."""
        wallet = WalletFactory.create(
            winning_trades=2,
            resolved_trades=3,
        )
        assert abs(wallet.win_rate - 66.666666) < 0.001


class TestSmartMoneyDetection:
    """Tests for smart money wallet detection."""

    def test_is_smart_money_true(self, smart_money_wallet):
        """Test that smart money wallet is detected."""
        assert smart_money_wallet.is_smart_money(
            min_win_rate=60.0,
            min_resolved_bets=10,
        )

    def test_is_smart_money_high_win_rate_required(self):
        """Test smart money requires minimum win rate."""
        wallet = WalletFactory.create(
            winning_trades=5,
            resolved_trades=10,  # 50% win rate
        )
        assert not wallet.is_smart_money(
            min_win_rate=60.0,
            min_resolved_bets=10,
        )

    def test_is_smart_money_minimum_bets_required(self):
        """Test smart money requires minimum resolved bets."""
        wallet = WalletFactory.create(
            winning_trades=7,
            resolved_trades=8,  # 87.5% win rate but only 8 bets
        )
        assert not wallet.is_smart_money(
            min_win_rate=60.0,
            min_resolved_bets=10,
        )

    def test_is_smart_money_both_criteria(self):
        """Test smart money requires both criteria."""
        wallet = WalletFactory.create(
            winning_trades=12,
            resolved_trades=15,  # 80% win rate, 15 bets
        )
        assert wallet.is_smart_money(
            min_win_rate=60.0,
            min_resolved_bets=10,
        )

    def test_is_smart_money_custom_thresholds(self):
        """Test smart money with custom thresholds."""
        wallet = WalletFactory.create(
            winning_trades=15,
            resolved_trades=20,  # 75% win rate, 20 bets
        )
        # Should fail with strict thresholds
        assert not wallet.is_smart_money(
            min_win_rate=80.0,
            min_resolved_bets=25,
        )
        # Should pass with lenient thresholds
        assert wallet.is_smart_money(
            min_win_rate=70.0,
            min_resolved_bets=15,
        )

    def test_is_smart_money_edge_case(self):
        """Test smart money at exact threshold."""
        wallet = WalletFactory.create(
            winning_trades=6,
            resolved_trades=10,  # Exactly 60% win rate
        )
        assert wallet.is_smart_money(
            min_win_rate=60.0,
            min_resolved_bets=10,
        )


class TestWhaleDetection:
    """Tests for whale wallet detection."""

    def test_is_whale_by_volume(self, whale_wallet):
        """Test whale detection by volume."""
        assert whale_wallet.is_whale
        assert whale_wallet.total_volume >= 100000

    def test_not_whale_low_volume(self, sample_wallet):
        """Test non-whale wallet."""
        assert not sample_wallet.is_whale
        assert sample_wallet.total_volume < 100000

    def test_whale_threshold(self):
        """Test whale threshold is $100k."""
        just_under = WalletFactory.create(total_volume=99999.99)
        at_threshold = WalletFactory.create(total_volume=100000.0, is_whale=True)

        assert not just_under.is_whale
        assert at_threshold.is_whale


class TestWalletModel:
    """Tests for Wallet model properties."""

    def test_wallet_address_normalization(self):
        """Test wallet address is preserved."""
        wallet = WalletFactory.create(
            address="0xABCDEF1234567890ABCDEF1234567890ABCDEF12"
        )
        assert wallet.address == "0xABCDEF1234567890ABCDEF1234567890ABCDEF12"

    def test_wallet_defaults(self):
        """Test wallet default values."""
        wallet = Wallet(address="0x1234")
        assert wallet.total_trades == 0
        assert wallet.total_volume == 0.0
        assert wallet.winning_trades == 0
        assert wallet.resolved_trades == 0
        assert wallet.realized_pnl == 0.0
        assert not wallet.is_whale

    def test_wallet_computed_fields(self):
        """Test computed fields are calculated correctly."""
        wallet = WalletFactory.create(
            total_trades=100,
            total_volume=50000.0,
            winning_trades=60,
            resolved_trades=80,
        )
        assert wallet.win_rate == 75.0
