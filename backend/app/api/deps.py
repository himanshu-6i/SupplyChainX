"""FastAPI dependency accessors."""

from __future__ import annotations

from fastapi import Request

from app.core.config import Settings
from app.infra.cache import CachePort
from app.infra.event_bus import EventBusPort
from app.infra.outbox import OutboxRelayWorker


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_cache(request: Request) -> CachePort:
    return request.app.state.cache


def get_event_bus(request: Request) -> EventBusPort:
    return request.app.state.event_bus


def get_outbox_relay(request: Request) -> OutboxRelayWorker:
    return request.app.state.outbox_relay
