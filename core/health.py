"""Health check endpoint and service health monitoring."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse

from .logging import get_logger

logger = get_logger(__name__)


class HealthStatus(str, Enum):
    """Health check status values."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


@dataclass
class ComponentHealth:
    """Health status for a single component."""

    name: str
    status: HealthStatus
    message: str | None = None
    latency_ms: float | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class HealthCheckResult:
    """Overall health check result."""

    status: HealthStatus
    timestamp: str
    version: str
    components: list[ComponentHealth]

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON response."""
        return {
            "status": self.status.value,
            "timestamp": self.timestamp,
            "version": self.version,
            "components": [
                {
                    "name": c.name,
                    "status": c.status.value,
                    "message": c.message,
                    "latency_ms": c.latency_ms,
                    "details": c.details,
                }
                for c in self.components
            ],
        }


class HealthChecker:
    """Service for checking health of application components."""

    def __init__(self, version: str = "1.0.0"):
        self.version = version
        self._checks: dict[str, Any] = {}

    def register_check(
        self,
        name: str,
        check_fn: Any,
    ) -> None:
        """
        Register a health check function.

        Args:
            name: Component name
            check_fn: Async function that returns ComponentHealth
        """
        self._checks[name] = check_fn

    async def check_all(self) -> HealthCheckResult:
        """Run all registered health checks."""
        components: list[ComponentHealth] = []
        overall_status = HealthStatus.HEALTHY

        for name, check_fn in self._checks.items():
            try:
                start = asyncio.get_event_loop().time()
                result = await check_fn()
                latency = (asyncio.get_event_loop().time() - start) * 1000

                if isinstance(result, ComponentHealth):
                    result.latency_ms = latency
                    components.append(result)
                else:
                    components.append(
                        ComponentHealth(
                            name=name,
                            status=HealthStatus.HEALTHY,
                            latency_ms=latency,
                        )
                    )

                if result.status == HealthStatus.UNHEALTHY:
                    overall_status = HealthStatus.UNHEALTHY
                elif (
                    result.status == HealthStatus.DEGRADED
                    and overall_status == HealthStatus.HEALTHY
                ):
                    overall_status = HealthStatus.DEGRADED

            except Exception as e:
                logger.error(
                    "Health check failed",
                    component=name,
                    error=str(e),
                )
                components.append(
                    ComponentHealth(
                        name=name,
                        status=HealthStatus.UNHEALTHY,
                        message=str(e),
                    )
                )
                overall_status = HealthStatus.UNHEALTHY

        return HealthCheckResult(
            status=overall_status,
            timestamp=datetime.now(timezone.utc).isoformat(),
            version=self.version,
            components=components,
        )

    async def check_liveness(self) -> bool:
        """Simple liveness check - is the application running?"""
        return True

    async def check_readiness(self) -> HealthCheckResult:
        """Readiness check - is the application ready to serve traffic?"""
        return await self.check_all()


def create_health_app(health_checker: HealthChecker) -> FastAPI:
    """
    Create a FastAPI application with health check endpoints.

    Args:
        health_checker: HealthChecker instance with registered checks

    Returns:
        FastAPI application
    """
    app = FastAPI(
        title="Polymarket Bot Health",
        description="Health check endpoints",
        version="1.0.0",
    )

    @app.get("/health")
    async def health() -> JSONResponse:
        """Full health check with all components."""
        result = await health_checker.check_all()
        status_code = 200 if result.status == HealthStatus.HEALTHY else 503
        return JSONResponse(content=result.to_dict(), status_code=status_code)

    @app.get("/health/live")
    async def liveness() -> Response:
        """Kubernetes liveness probe - is the process running?"""
        if await health_checker.check_liveness():
            return Response(status_code=200, content="OK")
        return Response(status_code=503, content="NOT OK")

    @app.get("/health/ready")
    async def readiness() -> JSONResponse:
        """Kubernetes readiness probe - is the app ready to serve?"""
        result = await health_checker.check_readiness()
        status_code = 200 if result.status != HealthStatus.UNHEALTHY else 503
        return JSONResponse(content=result.to_dict(), status_code=status_code)

    return app


async def check_database_health(db: Any) -> ComponentHealth:
    """
    Health check for database connection.

    Args:
        db: Database instance with a health_check method

    Returns:
        ComponentHealth result
    """
    try:
        if hasattr(db, "health_check"):
            is_healthy = await db.health_check()
        else:
            # Fallback: try a simple query
            is_healthy = db._connection is not None

        if is_healthy:
            return ComponentHealth(
                name="database",
                status=HealthStatus.HEALTHY,
                message="Database connection is healthy",
            )
        else:
            return ComponentHealth(
                name="database",
                status=HealthStatus.UNHEALTHY,
                message="Database connection is not available",
            )
    except Exception as e:
        return ComponentHealth(
            name="database",
            status=HealthStatus.UNHEALTHY,
            message=f"Database health check failed: {e}",
        )


async def check_telegram_health(alert_service: Any) -> ComponentHealth:
    """
    Health check for Telegram bot connection.

    Args:
        alert_service: AlertService instance

    Returns:
        ComponentHealth result
    """
    try:
        if hasattr(alert_service, "check_connection"):
            is_healthy = await alert_service.check_connection()
        else:
            # Check if credentials are configured
            is_healthy = bool(alert_service.bot_token and alert_service.chat_id)

        if is_healthy:
            return ComponentHealth(
                name="telegram",
                status=HealthStatus.HEALTHY,
                message="Telegram bot is configured",
            )
        else:
            return ComponentHealth(
                name="telegram",
                status=HealthStatus.DEGRADED,
                message="Telegram bot is not configured",
            )
    except Exception as e:
        return ComponentHealth(
            name="telegram",
            status=HealthStatus.UNHEALTHY,
            message=f"Telegram health check failed: {e}",
        )


async def check_api_health(client: Any, api_name: str) -> ComponentHealth:
    """
    Health check for external API client.

    Args:
        client: API client instance
        api_name: Name of the API

    Returns:
        ComponentHealth result
    """
    try:
        if hasattr(client, "_client") and client._client is not None:
            return ComponentHealth(
                name=api_name,
                status=HealthStatus.HEALTHY,
                message=f"{api_name} client is connected",
            )
        else:
            return ComponentHealth(
                name=api_name,
                status=HealthStatus.DEGRADED,
                message=f"{api_name} client is not initialized",
            )
    except Exception as e:
        return ComponentHealth(
            name=api_name,
            status=HealthStatus.UNHEALTHY,
            message=f"{api_name} health check failed: {e}",
        )
