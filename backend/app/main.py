"""FastAPI application factory for SupplyChainX — Smart Logistics Platform."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    analytics,
    forecasting,
    health,
    inventory,
    orders,
    reliability,
    routing,
    shipments,
)
from app.api.ws import router as ws_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, correlation_id_var
from app.core.metrics import metrics
from app.db import session as db_session
from app.domains.shipments.service import advance_active_shipments
from app.infra.cache import build_cache
from app.infra.event_bus import build_event_bus
from app.infra.outbox import OutboxRelayWorker
from app.infra.saga import register_saga_handlers
from app.infra.simulator import simulator_ctrl
from app.infra.ws_manager import ws_manager
from app.seed import seed_if_empty

logger = logging.getLogger(__name__)


async def _telemetry_simulator_loop(interval_seconds: float) -> None:
    simulator_ctrl.update(interval_seconds=interval_seconds)
    while True:
        snap = simulator_ctrl.snapshot()
        wait_s = float(snap["interval_seconds"])
        await asyncio.sleep(wait_s)
        snap = simulator_ctrl.snapshot()
        if not snap["enabled"]:
            continue
        try:
            with db_session.SessionLocal() as db:
                updates = advance_active_shipments(db, step_pct=float(snap["step_pct"]))
            if updates:
                simulator_ctrl.record_tick()
                await ws_manager.broadcast("telemetry_batch", {"shipments": updates})
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Telemetry simulator tick failed")


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    configure_logging(level=settings.log_level, json_logs=settings.json_logs)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db_session.init_db()
        if settings.auto_seed:
            with db_session.SessionLocal() as db:
                seeded = seed_if_empty(db)
                if seeded:
                    logger.info("Seeded SupplyChainX database with demo dataset")

        cache = build_cache(settings)
        event_bus = build_event_bus(settings)
        register_saga_handlers(event_bus, cache, settings)
        relay = OutboxRelayWorker(
            event_bus=event_bus,
            poll_interval_seconds=settings.outbox_poll_interval_seconds,
            batch_size=settings.outbox_batch_size,
        )

        app.state.settings = settings
        app.state.cache = cache
        app.state.event_bus = event_bus
        app.state.outbox_relay = relay

        sim_task: asyncio.Task[None] | None = None
        if settings.enable_background_workers:
            await event_bus.start()
            await relay.start()
        if settings.enable_telemetry_simulator:
            sim_task = asyncio.create_task(
                _telemetry_simulator_loop(settings.telemetry_interval_seconds)
            )

        logger.info(
            "SupplyChainX started [env=%s, cache=%s, bus=%s, db=%s]",
            settings.environment,
            cache.backend_name,
            event_bus.backend_name,
            "sqlite" if settings.is_sqlite else "postgresql",
        )
        try:
            yield
        finally:
            if sim_task is not None:
                sim_task.cancel()
                try:
                    await sim_task
                except asyncio.CancelledError:
                    pass
            if settings.enable_background_workers:
                await relay.stop()
                await event_bus.stop()
            logger.info("SupplyChainX shut down cleanly")

    app = FastAPI(
        title="SupplyChainX — Smart Logistics Platform API",
        version=settings.app_version,
        description=(
            "Distributed, event-driven logistics backend featuring Transactional Outbox, "
            "Optimistic Concurrency Control, Saga choreography, Circuit Breakers, DLQ replay, "
            "Dijkstra/2-opt Route Optimization, and Holt-Winters Demand Forecasting."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID", "X-Idempotency-Replay", "X-RateLimit-Remaining"],
    )

    @app.middleware("http")
    async def observability_and_rate_limit_middleware(request: Request, call_next) -> Response:
        cid = request.headers.get("X-Correlation-ID") or f"cid-{uuid.uuid4().hex[:12]}"
        token = correlation_id_var.set(cid)
        start = time.perf_counter()

        path = request.url.path
        skip_rl = path in {"/health/live", "/health/ready", "/metrics", "/"} or path.startswith("/docs")
        remaining: int | None = None
        if settings.rate_limit_enabled and not skip_rl and hasattr(request.app.state, "cache"):
            client_ip = request.client.host if request.client else "unknown"
            allowed, remaining = request.app.state.cache.allow_rate_limit(
                f"ip:{client_ip}",
                limit=settings.rate_limit_requests_per_minute,
                window_seconds=60,
            )
            if not allowed:
                metrics.inc_counter("rate_limited_requests_total", labels={"path": path})
                correlation_id_var.reset(token)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Retry shortly."},
                    headers={"X-Correlation-ID": cid, "Retry-After": "60"},
                )

        try:
            response = await call_next(request)
        finally:
            elapsed = time.perf_counter() - start
            correlation_id_var.reset(token)

        route_label = path
        if len(route_label) > 36:
            route_label = "/".join(route_label.split("/")[:4])
        metrics.inc_counter(
            "http_requests_total",
            labels={"method": request.method, "path": route_label, "status": str(response.status_code)},
        )
        metrics.observe_histogram(
            "http_request_duration_seconds",
            elapsed,
            labels={"method": request.method},
        )
        response.headers["X-Correlation-ID"] = cid
        if remaining is not None:
            response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response

    @app.get("/")
    def root() -> dict[str, object]:
        return {
            "service": "SupplyChainX",
            "version": settings.app_version,
            "docs": "/docs",
            "health": "/health/ready",
            "metrics": "/metrics",
            "api_prefix": settings.api_prefix,
        }

    app.include_router(health.router)
    app.include_router(ws_router)
    prefix = settings.api_prefix
    app.include_router(orders.router, prefix=prefix)
    app.include_router(inventory.router, prefix=prefix)
    app.include_router(shipments.router, prefix=prefix)
    app.include_router(routing.router, prefix=prefix)
    app.include_router(forecasting.router, prefix=prefix)
    app.include_router(analytics.router, prefix=prefix)
    app.include_router(reliability.router, prefix=prefix)

    return app


app = create_app()
