"""Unit tests for trade parsing logic."""

from datetime import datetime, timezone

import pytest

from api.data import DataAPIClient


class TestTradeAmountParsing:
    """Tests for trade amount parsing from API responses."""

    def setup_method(self):
        """Set up test fixtures."""
        self.client = DataAPIClient()

    def test_parse_amount_from_usdc_size(self):
        """Test parsing amount from usdcSize field."""
        trade_data = {"usdcSize": 5000.0}
        amount = self.client._parse_amount(trade_data)
        assert amount == 5000.0

    def test_parse_amount_from_size(self):
        """Test parsing amount from size field."""
        trade_data = {"size": 3000.0}
        amount = self.client._parse_amount(trade_data)
        assert amount == 3000.0

    def test_parse_amount_from_amount(self):
        """Test parsing amount from amount field."""
        trade_data = {"amount": 2500.0}
        amount = self.client._parse_amount(trade_data)
        assert amount == 2500.0

    def test_parse_amount_from_value(self):
        """Test parsing amount from value field."""
        trade_data = {"value": 1500.0}
        amount = self.client._parse_amount(trade_data)
        assert amount == 1500.0

    def test_parse_amount_priority(self):
        """Test that usdcSize takes priority over other fields."""
        trade_data = {
            "usdcSize": 5000.0,
            "size": 3000.0,
            "amount": 2500.0,
        }
        amount = self.client._parse_amount(trade_data)
        assert amount == 5000.0

    def test_parse_amount_missing(self):
        """Test parsing returns 0 when no amount field exists."""
        trade_data = {"other_field": "value"}
        amount = self.client._parse_amount(trade_data)
        assert amount == 0.0

    def test_parse_amount_string_conversion(self):
        """Test parsing amount from string value."""
        trade_data = {"usdcSize": "5000.50"}
        amount = self.client._parse_amount(trade_data)
        assert amount == 5000.50

    def test_parse_amount_invalid_string(self):
        """Test parsing returns 0 for invalid string."""
        trade_data = {"usdcSize": "not_a_number"}
        amount = self.client._parse_amount(trade_data)
        assert amount == 0.0


class TestTradeDataParsing:
    """Tests for full trade parsing from API responses."""

    def setup_method(self):
        """Set up test fixtures."""
        self.client = DataAPIClient()

    def test_parse_trade_complete(self, mock_trade_api_response):
        """Test parsing a complete trade response."""
        trade = self.client._parse_trade(mock_trade_api_response, 5000.0)

        assert trade is not None
        assert trade.id == "0xabc123"
        assert trade.user_address == "0x1234567890abcdef1234567890abcdef12345678"
        assert trade.condition_id == "0xcondition123"
        assert trade.amount == 5000.0
        assert trade.side == "BUY"
        assert trade.outcome == "YES"  # outcomeIndex 0 = YES
        assert trade.title == "Test Market"
        assert trade.event_slug == "test-event"

    def test_parse_trade_missing_id(self):
        """Test that trade without ID returns None."""
        trade_data = {
            "proxyWallet": "0x1234",
            "conditionId": "0xcond",
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade is None

    def test_parse_trade_missing_wallet(self):
        """Test that trade without wallet returns None."""
        trade_data = {
            "transactionHash": "0xabc",
            "conditionId": "0xcond",
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade is None

    def test_parse_trade_missing_condition(self):
        """Test that trade without condition ID returns None."""
        trade_data = {
            "transactionHash": "0xabc",
            "proxyWallet": "0x1234",
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade is None

    def test_parse_trade_outcome_index_yes(self):
        """Test outcome parsing for YES (index 0)."""
        trade_data = {
            "transactionHash": "0xabc",
            "proxyWallet": "0x1234",
            "conditionId": "0xcond",
            "outcomeIndex": 0,
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade.outcome == "YES"

    def test_parse_trade_outcome_index_no(self):
        """Test outcome parsing for NO (index 1)."""
        trade_data = {
            "transactionHash": "0xabc",
            "proxyWallet": "0x1234",
            "conditionId": "0xcond",
            "outcomeIndex": 1,
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade.outcome == "NO"

    def test_parse_trade_explicit_outcome(self):
        """Test explicit outcome field overrides index."""
        trade_data = {
            "transactionHash": "0xabc",
            "proxyWallet": "0x1234",
            "conditionId": "0xcond",
            "outcome": "yes",
            "outcomeIndex": 1,
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade.outcome == "YES"

    def test_parse_trade_timestamp_unix(self):
        """Test parsing Unix timestamp."""
        trade_data = {
            "transactionHash": "0xabc",
            "proxyWallet": "0x1234",
            "conditionId": "0xcond",
            "timestamp": 1704067200,  # 2024-01-01 00:00:00 UTC
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade.timestamp.year == 2024
        assert trade.timestamp.month == 1
        assert trade.timestamp.day == 1

    def test_parse_trade_timestamp_iso(self):
        """Test parsing ISO timestamp."""
        trade_data = {
            "transactionHash": "0xabc",
            "proxyWallet": "0x1234",
            "conditionId": "0xcond",
            "timestamp": "2024-06-15T12:30:00Z",
        }
        trade = self.client._parse_trade(trade_data, 5000.0)
        assert trade.timestamp.year == 2024
        assert trade.timestamp.month == 6
        assert trade.timestamp.day == 15


class TestTradeFiltering:
    """Tests for trade filtering logic."""

    def test_large_trade_filter(self, sample_trade):
        """Test that large trades pass the threshold."""
        assert sample_trade.amount >= 5000.0

    def test_small_trade_filtered(self):
        """Test that small trades are filtered out."""
        from tests.conftest import TradeFactory

        small_trade = TradeFactory.create(amount=100.0)
        assert small_trade.amount < 5000.0
