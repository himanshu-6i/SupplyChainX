"""Shared pytest fixtures providing isolated SQLite databases per test."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.reliability import breakers, chaos
from app.db import session as db_session
from app.main import create_app
from app.seed import seed_if_empty


@pytest.fixture()
def isolated_db(tmp_path: Path):
    db_file = tmp_path / "test_scx.db"
    url = f"sqlite:///{db_file.as_posix()}"
    db_session.reconfigure_database(url)
    db_session.init_db()
    with db_session.SessionLocal() as db:
        seed_if_empty(db)
    chaos.update(
        carrier_api_fail_rate=0.0,
        consumer_fail_next_count=0,
        force_inventory_shortage=False,
    )
    for name in ("carrier_gateway", "notification_service", "geocoding_provider"):
        breakers.get(name).reset()
    yield url
    db_session.engine.dispose()


@pytest.fixture()
def client(isolated_db: str):
    settings = Settings(
        environment="test",
        database_url=isolated_db,
        enable_background_workers=False,
        enable_telemetry_simulator=False,
        auto_seed=False,
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=500,
    )
    app = create_app(settings_override=settings)
    with TestClient(app) as tc:
        yield tc
