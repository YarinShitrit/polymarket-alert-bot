"""Custom exceptions for the Polymarket bot."""


class PolymarketError(Exception):
    """Base exception for all Polymarket bot errors."""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        if self.details:
            return f"{self.message} - {self.details}"
        return self.message


class APIError(PolymarketError):
    """Error communicating with external APIs (Gamma, Data, Telegram)."""

    def __init__(
        self,
        message: str,
        api_name: str,
        status_code: int | None = None,
        response_body: str | None = None,
    ):
        super().__init__(
            message,
            {
                "api_name": api_name,
                "status_code": status_code,
                "response_body": response_body,
            },
        )
        self.api_name = api_name
        self.status_code = status_code
        self.response_body = response_body


class DatabaseError(PolymarketError):
    """Error with database operations."""

    def __init__(
        self,
        message: str,
        operation: str | None = None,
        table: str | None = None,
    ):
        super().__init__(
            message,
            {
                "operation": operation,
                "table": table,
            },
        )
        self.operation = operation
        self.table = table


class TelegramError(APIError):
    """Error communicating with Telegram API."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        response_body: str | None = None,
        chat_id: str | None = None,
    ):
        super().__init__(
            message,
            api_name="telegram",
            status_code=status_code,
            response_body=response_body,
        )
        self.chat_id = chat_id
        self.details["chat_id"] = chat_id


class ConfigurationError(PolymarketError):
    """Error in application configuration."""

    def __init__(self, message: str, config_key: str | None = None):
        super().__init__(
            message,
            {"config_key": config_key},
        )
        self.config_key = config_key


class RateLimitError(APIError):
    """Rate limit exceeded for an API."""

    def __init__(
        self,
        message: str,
        api_name: str,
        retry_after: float | None = None,
    ):
        super().__init__(
            message,
            api_name=api_name,
            status_code=429,
        )
        self.retry_after = retry_after
        self.details["retry_after"] = retry_after


class ValidationError(PolymarketError):
    """Data validation error."""

    def __init__(self, message: str, field: str | None = None, value: str | None = None):
        super().__init__(
            message,
            {
                "field": field,
                "value": value,
            },
        )
        self.field = field
        self.value = value
