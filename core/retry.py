"""Retry logic with exponential backoff and circuit breaker."""

import asyncio
import functools
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, TypeVar

from .logging import get_logger

logger = get_logger(__name__)

T = TypeVar("T")


@dataclass
class RetryConfig:
    """Configuration for retry behavior."""

    max_retries: int = 3
    base_delay: float = 1.0
    max_delay: float = 60.0
    exponential_base: float = 2.0
    jitter: bool = True
    retryable_exceptions: tuple[type[Exception], ...] = (Exception,)


@dataclass
class CircuitBreakerConfig:
    """Configuration for circuit breaker."""

    failure_threshold: int = 5
    recovery_timeout: float = 60.0
    half_open_max_calls: int = 3


class CircuitBreakerOpen(Exception):
    """Raised when circuit breaker is open."""

    pass


@dataclass
class CircuitBreaker:
    """
    Circuit breaker implementation to prevent cascading failures.

    States:
    - CLOSED: Normal operation, requests pass through
    - OPEN: Requests fail immediately
    - HALF_OPEN: Limited requests allowed to test recovery
    """

    config: CircuitBreakerConfig = field(default_factory=CircuitBreakerConfig)
    _state: str = field(default="CLOSED", init=False)
    _failure_count: int = field(default=0, init=False)
    _last_failure_time: float = field(default=0.0, init=False)
    _half_open_calls: int = field(default=0, init=False)

    @property
    def state(self) -> str:
        """Get current circuit breaker state, checking for recovery."""
        if self._state == "OPEN":
            if time.time() - self._last_failure_time >= self.config.recovery_timeout:
                self._state = "HALF_OPEN"
                self._half_open_calls = 0
                logger.info("Circuit breaker transitioning to HALF_OPEN")
        return self._state

    def record_success(self) -> None:
        """Record a successful call."""
        if self._state == "HALF_OPEN":
            self._half_open_calls += 1
            if self._half_open_calls >= self.config.half_open_max_calls:
                self._state = "CLOSED"
                self._failure_count = 0
                logger.info("Circuit breaker CLOSED after successful recovery")
        else:
            self._failure_count = 0

    def record_failure(self) -> None:
        """Record a failed call."""
        self._failure_count += 1
        self._last_failure_time = time.time()

        if self._state == "HALF_OPEN":
            self._state = "OPEN"
            logger.warning("Circuit breaker OPEN after failure in HALF_OPEN state")
        elif self._failure_count >= self.config.failure_threshold:
            self._state = "OPEN"
            logger.warning(
                "Circuit breaker OPEN after reaching failure threshold",
                failure_count=self._failure_count,
            )

    def can_execute(self) -> bool:
        """Check if a request can be executed."""
        state = self.state  # This checks for recovery timeout
        if state == "CLOSED":
            return True
        if state == "HALF_OPEN":
            return True
        return False

    def raise_if_open(self) -> None:
        """Raise CircuitBreakerOpen if circuit is open."""
        if not self.can_execute():
            raise CircuitBreakerOpen(
                f"Circuit breaker is OPEN. Recovery in "
                f"{self.config.recovery_timeout - (time.time() - self._last_failure_time):.1f}s"
            )


def calculate_delay(
    attempt: int,
    config: RetryConfig,
) -> float:
    """Calculate delay for a retry attempt with exponential backoff."""
    delay = config.base_delay * (config.exponential_base ** (attempt - 1))
    delay = min(delay, config.max_delay)

    if config.jitter:
        # Add random jitter (0.5x to 1.5x)
        delay = delay * (0.5 + random.random())

    return delay


def retry_with_backoff(
    config: RetryConfig | None = None,
    circuit_breaker: CircuitBreaker | None = None,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """
    Decorator for retrying async functions with exponential backoff.

    Usage:
        @retry_with_backoff(RetryConfig(max_retries=3))
        async def fetch_data():
            ...

    Args:
        config: Retry configuration
        circuit_breaker: Optional circuit breaker instance

    Returns:
        Decorated function with retry logic
    """
    if config is None:
        config = RetryConfig()

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> T:
            if circuit_breaker:
                circuit_breaker.raise_if_open()

            last_exception: Exception | None = None

            for attempt in range(1, config.max_retries + 1):
                try:
                    result = await func(*args, **kwargs)
                    if circuit_breaker:
                        circuit_breaker.record_success()
                    return result

                except config.retryable_exceptions as e:
                    last_exception = e

                    if circuit_breaker:
                        circuit_breaker.record_failure()

                    if attempt == config.max_retries:
                        logger.error(
                            "Max retries exceeded",
                            function=func.__name__,
                            attempt=attempt,
                            error=str(e),
                        )
                        raise

                    delay = calculate_delay(attempt, config)
                    logger.warning(
                        "Retrying after failure",
                        function=func.__name__,
                        attempt=attempt,
                        delay=delay,
                        error=str(e),
                    )
                    await asyncio.sleep(delay)

            # Should not reach here, but just in case
            if last_exception:
                raise last_exception
            raise RuntimeError("Unexpected retry loop exit")

        return wrapper

    return decorator


def retry_sync_with_backoff(
    config: RetryConfig | None = None,
    circuit_breaker: CircuitBreaker | None = None,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """
    Decorator for retrying synchronous functions with exponential backoff.

    Usage:
        @retry_sync_with_backoff(RetryConfig(max_retries=3))
        def fetch_data():
            ...
    """
    if config is None:
        config = RetryConfig()

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            if circuit_breaker:
                circuit_breaker.raise_if_open()

            last_exception: Exception | None = None

            for attempt in range(1, config.max_retries + 1):
                try:
                    result = func(*args, **kwargs)
                    if circuit_breaker:
                        circuit_breaker.record_success()
                    return result

                except config.retryable_exceptions as e:
                    last_exception = e

                    if circuit_breaker:
                        circuit_breaker.record_failure()

                    if attempt == config.max_retries:
                        raise

                    delay = calculate_delay(attempt, config)
                    time.sleep(delay)

            if last_exception:
                raise last_exception
            raise RuntimeError("Unexpected retry loop exit")

        return wrapper

    return decorator
