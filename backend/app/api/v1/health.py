"""Health, readiness, and Prometheus metrics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_cache, get_event_bus
from app.core.config import Settings
from app.core.metrics import metrics
from app.core.reliability import breakers
from app.db.session import get_db
from app.infra.cache import CachePort
from app.infra.event_bus import EventBusPort

router = APIRouter(tags=["observability"])


@router.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/health/ready")
def readiness(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    cache: CachePort = Depends(get_cache),
    bus: EventBusPort = Depends(get_event_bus),
) -> dict[str, object]:
    db_ok = True
    db_error: str | None = None
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        db_ok = False
        db_error = str(exc)

    cache_health = cache.health()
    bus_health = bus.health()
    overall = "ready" if db_ok else "degraded"
    return {
        "status": overall,
        "environment": settings.environment,
        "version": settings.app_version,
        "database": {
            "dialect": "sqlite" if settings.is_sqlite else "postgresql",
            "status": "UP" if db_ok else "DOWN",
            "error": db_error,
        },
        "cache": cache_health,
        "event_bus": bus_health,
        "circuit_breakers": breakers.all_statuses(),
    }


@router.get("/metrics")
def prometheus_metrics() -> Response:
    return Response(
        content=metrics.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
