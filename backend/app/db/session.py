"""SQLAlchemy 2.0 session & engine factory supporting PostgreSQL and SQLite."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str, echo: bool = False):
    if database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False, "timeout": 30}
        kwargs: dict[str, object] = {
            "connect_args": connect_args,
            "echo": echo,
            "future": True,
        }
        if database_url in {"sqlite://", "sqlite:///:memory:"}:
            kwargs["poolclass"] = StaticPool
        eng = create_engine(database_url, **kwargs)

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if database_url not in {"sqlite://", "sqlite:///:memory:"}:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

        return eng

    # PostgreSQL production pool configuration
    return create_engine(
        database_url,
        echo=echo,
        future=True,
        pool_size=15,
        max_overflow=25,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


_settings = get_settings()
engine = _build_engine(_settings.database_url, echo=_settings.db_echo)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def reconfigure_database(database_url: str, echo: bool = False) -> None:
    """Rebind global engine/sessionmaker (used primarily by test suites)."""
    global engine, SessionLocal
    engine.dispose()
    engine = _build_engine(database_url, echo=echo)
    SessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )


def init_db() -> None:
    """Create all tables (in production, Alembic migrations manage schema evolution)."""
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
