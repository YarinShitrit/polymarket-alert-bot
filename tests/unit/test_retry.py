"""Unit tests for retry logic and circuit breaker."""

import asyncio

import pytest

from core.retry import (
    RetryConfig,
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerOpen,
    calculate_delay,
    retry_with_backoff,
)


class TestRetryConfig:
    """Tests for RetryConfig dataclass."""

    def test_default_config(self):
        """Test default retry configuration."""
        config = RetryConfig()
        assert config.max_retries == 3
        assert config.base_delay == 1.0
        assert config.max_delay == 60.0
        assert config.exponential_base == 2.0
        assert config.jitter is True

    def test_custom_config(self):
        """Test custom retry configuration."""
        config = RetryConfig(
            max_retries=5,
            base_delay=0.5,
            max_delay=30.0,
            exponential_base=3.0,
            jitter=False,
        )
        assert config.max_retries == 5
        assert config.base_delay == 0.5
        assert config.max_delay == 30.0
        assert config.exponential_base == 3.0
        assert config.jitter is False


class TestCalculateDelay:
    """Tests for delay calculation."""

    def test_first_attempt_delay(self):
        """Test delay for first retry attempt."""
        config = RetryConfig(base_delay=1.0, jitter=False)
        delay = calculate_delay(1, config)
        assert delay == 1.0

    def test_exponential_backoff(self):
        """Test exponential backoff without jitter."""
        config = RetryConfig(
            base_delay=1.0,
            exponential_base=2.0,
            jitter=False,
        )
        assert calculate_delay(1, config) == 1.0
        assert calculate_delay(2, config) == 2.0
        assert calculate_delay(3, config) == 4.0
        assert calculate_delay(4, config) == 8.0

    def test_max_delay_cap(self):
        """Test that delay is capped at max_delay."""
        config = RetryConfig(
            base_delay=1.0,
            max_delay=5.0,
            exponential_base=2.0,
            jitter=False,
        )
        # 2^10 = 1024, but should be capped at 5
        delay = calculate_delay(10, config)
        assert delay == 5.0

    def test_jitter_range(self):
        """Test that jitter produces values in expected range."""
        config = RetryConfig(base_delay=10.0, jitter=True)

        # Run multiple times to check jitter range
        delays = [calculate_delay(1, config) for _ in range(100)]

        # With jitter, delays should be between 5 (0.5x) and 15 (1.5x)
        assert all(5.0 <= d <= 15.0 for d in delays)
        # Should have some variation
        assert len(set(delays)) > 1


class TestCircuitBreaker:
    """Tests for circuit breaker functionality."""

    def test_initial_state_closed(self):
        """Test circuit breaker starts closed."""
        cb = CircuitBreaker()
        assert cb.state == "CLOSED"

    def test_opens_after_threshold(self):
        """Test circuit breaker opens after failure threshold."""
        config = CircuitBreakerConfig(failure_threshold=3)
        cb = CircuitBreaker(config=config)

        # Record failures
        cb.record_failure()
        assert cb.state == "CLOSED"
        cb.record_failure()
        assert cb.state == "CLOSED"
        cb.record_failure()
        assert cb.state == "OPEN"

    def test_success_resets_failure_count(self):
        """Test that success resets failure count."""
        config = CircuitBreakerConfig(failure_threshold=3)
        cb = CircuitBreaker(config=config)

        cb.record_failure()
        cb.record_failure()
        assert cb._failure_count == 2

        cb.record_success()
        assert cb._failure_count == 0

    def test_cannot_execute_when_open(self):
        """Test that execution is blocked when circuit is open."""
        config = CircuitBreakerConfig(failure_threshold=1)
        cb = CircuitBreaker(config=config)

        cb.record_failure()
        assert cb.state == "OPEN"
        assert not cb.can_execute()

    def test_raise_if_open(self):
        """Test that raise_if_open raises exception."""
        config = CircuitBreakerConfig(failure_threshold=1)
        cb = CircuitBreaker(config=config)

        cb.record_failure()

        with pytest.raises(CircuitBreakerOpen):
            cb.raise_if_open()


@pytest.mark.asyncio
class TestRetryDecorator:
    """Tests for retry decorator."""

    async def test_successful_call_no_retry(self):
        """Test that successful calls don't retry."""
        call_count = 0

        @retry_with_backoff(RetryConfig(max_retries=3))
        async def successful_func():
            nonlocal call_count
            call_count += 1
            return "success"

        result = await successful_func()
        assert result == "success"
        assert call_count == 1

    async def test_retry_on_failure(self):
        """Test that function retries on failure."""
        call_count = 0

        @retry_with_backoff(RetryConfig(max_retries=3, base_delay=0.01))
        async def failing_then_success():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ValueError("Not yet")
            return "success"

        result = await failing_then_success()
        assert result == "success"
        assert call_count == 3

    async def test_max_retries_exceeded(self):
        """Test that max retries raises exception."""
        call_count = 0

        @retry_with_backoff(RetryConfig(max_retries=3, base_delay=0.01))
        async def always_fails():
            nonlocal call_count
            call_count += 1
            raise ValueError("Always fails")

        with pytest.raises(ValueError):
            await always_fails()

        assert call_count == 3

    async def test_only_retries_specified_exceptions(self):
        """Test that only specified exceptions are retried."""
        call_count = 0

        @retry_with_backoff(
            RetryConfig(
                max_retries=3,
                base_delay=0.01,
                retryable_exceptions=(ValueError,),
            )
        )
        async def raises_type_error():
            nonlocal call_count
            call_count += 1
            raise TypeError("Not retryable")

        with pytest.raises(TypeError):
            await raises_type_error()

        # Should not retry TypeError
        assert call_count == 1

    async def test_with_circuit_breaker(self):
        """Test retry with circuit breaker integration."""
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=2)
        )
        call_count = 0

        @retry_with_backoff(
            RetryConfig(max_retries=5, base_delay=0.01),
            circuit_breaker=cb,
        )
        async def flaky_func():
            nonlocal call_count
            call_count += 1
            raise ValueError("Always fails")

        # First call should fail and trigger retries until max
        with pytest.raises(ValueError):
            await flaky_func()

        # Circuit should be open now
        assert cb.state == "OPEN"

        # Next call should fail immediately with CircuitBreakerOpen
        call_count = 0
        with pytest.raises(CircuitBreakerOpen):
            await flaky_func()

        # Should not have called the function
        assert call_count == 0
