"""Environment-driven dual-mode configuration (zero-Docker local vs full prod stack)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SQLITE_PATH = BACKEND_DIR / "supplychainx.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "SupplyChainX"
    app_version: str = "1.0.0"
    environment: str = "local"  # local | docker | production
    debug: bool = False
    log_level: str = "INFO"
    json_logs: bool = False

    # API
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

    # Database: SQLite for zero-Docker local demo, PostgreSQL in Docker/AWS
    database_url: str = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    db_echo: bool = False

    # Cache: memory | redis
    cache_backend: str = "memory"
    redis_url: str = "redis://localhost:6379/0"
    cache_default_ttl_seconds: int = 45

    # Event bus: memory | kafka
    event_bus_backend: str = "memory"
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_client_id: str = "supplychainx-api"
    kafka_consumer_group: str = "supplychainx-fulfillment-workers"

    # Outbox relay & background workers
    enable_background_workers: bool = True
    outbox_poll_interval_seconds: float = 0.5
    outbox_batch_size: int = 25
    event_max_retries: int = 3
    event_retry_base_delay_seconds: float = 0.05

    # Telemetry simulator (auto-advances in-transit shipments for live demo)
    enable_telemetry_simulator: bool = True
    telemetry_interval_seconds: float = 6.0

    # Rate limiting (sliding window per client IP)
    rate_limit_enabled: bool = True
    rate_limit_requests_per_minute: int = 300

    # Auto-seed rich demo dataset if DB is empty
    auto_seed: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
