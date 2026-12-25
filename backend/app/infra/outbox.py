"""Transactional Outbox helpers, relay worker, idempotent consumer & DLQ routing."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import correlation_id_var
from app.core.metrics import metrics
from app.core.reliability import RetryPolicy, retry_async
from app.db import session as db_session
from app.db.models import DeadLetterEvent, EventAuditLog, OutboxEvent, ProcessedEvent
from app.infra.event_bus import EventBusPort, EventEnvelope, EventHandler

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue_outbox_event(
    db: Session,
    topic: str,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict[str, Any],
    partition_key: str | None = None,
) -> OutboxEvent:
    """Persist an event inside the caller's ACID transaction (zero dual-write gap)."""
    event_id = f"EVT-{uuid.uuid4().hex[:12].upper()}"
    headers = {"correlation_id": correlation_id_var.get()}
    outbox = OutboxEvent(
        event_id=event_id,
        topic=topic,
        partition_key=partition_key or aggregate_id,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload_json=json.dumps(payload, default=str),
        headers_json=json.dumps(headers),
        status="PENDING",
    )
    db.add(outbox)
    db.add(
        EventAuditLog(
            event_id=event_id,
            topic=topic,
            event_type=event_type,
            aggregate_id=aggregate_id,
            status="QUEUED",
            summary=f"{event_type} queued in transactional outbox for {aggregate_id}",
            payload_json=json.dumps(payload, default=str),
        )
    )
    return outbox


def record_audit_event(
    db: Session,
    event_id: str,
    topic: str,
    event_type: str,
    aggregate_id: str,
    status: str,
    summary: str,
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        EventAuditLog(
            event_id=event_id,
            topic=topic,
            event_type=event_type,
            aggregate_id=aggregate_id,
            status=status,
            summary=summary[:235],
            payload_json=json.dumps(payload or {}, default=str),
        )
    )


def wrap_reliable_consumer(
    consumer_group: str,
    handler: EventHandler,
    retry_policy: RetryPolicy,
    on_dlq: Callable[[DeadLetterEvent], None] | None = None,
) -> EventHandler:
    """Wraps a domain event handler with:
    1. Idempotent Consumer deduplication (`processed_events` unique constraint)
    2. Exponential backoff + jitter retries
    3. Dead Letter Queue persistence when retries are exhausted
    """

    async def _wrapped(envelope: EventEnvelope) -> None:
        # 1. Deduplication check
        with db_session.SessionLocal() as db:
            existing = db.execute(
                select(ProcessedEvent).where(
                    ProcessedEvent.consumer_group == consumer_group,
                    ProcessedEvent.event_id == envelope.event_id,
                )
            ).scalar_one_or_none()
            if existing is not None:
                logger.info(
                    "Skipping duplicate event %s in group %s",
                    envelope.event_id,
                    consumer_group,
                )
                return

        def _on_retry(attempt: int, exc: Exception, delay: float) -> None:
            with db_session.SessionLocal() as rdb:
                record_audit_event(
                    rdb,
                    event_id=envelope.event_id,
                    topic=envelope.topic,
                    event_type=envelope.event_type,
                    aggregate_id=envelope.aggregate_id,
                    status="RETRYING",
                    summary=f"Retry {attempt}/{retry_policy.max_retries} in {delay:.2f}s: {exc}",
                    payload=envelope.payload,
                )
                rdb.commit()

        # 2. Execute with retry + jitter
        try:
            _, attempts = await retry_async(
                lambda: handler(envelope),
                policy=retry_policy,
                operation_name=f"{envelope.topic}:{envelope.event_type}",
                on_retry=_on_retry,
            )
        except Exception as exc:
            # 3. Route to Dead Letter Queue (DLQ)
            with db_session.SessionLocal() as ddb:
                dlq_row = DeadLetterEvent(
                    dlq_id=f"DLQ-{uuid.uuid4().hex[:10].upper()}",
                    event_id=envelope.event_id,
                    topic=envelope.topic,
                    consumer_group=consumer_group,
                    event_type=envelope.event_type,
                    partition_key=envelope.partition_key,
                    payload_json=json.dumps(envelope.payload, default=str),
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    retry_count=retry_policy.max_retries,
                    status="OPEN",
                )
                ddb.add(dlq_row)
                record_audit_event(
                    ddb,
                    event_id=envelope.event_id,
                    topic=envelope.topic,
                    event_type=envelope.event_type,
                    aggregate_id=envelope.aggregate_id,
                    status="DLQ",
                    summary=f"Routed to {dlq_row.dlq_id} after {retry_policy.max_retries} retries: {exc}",
                    payload=envelope.payload,
                )
                ddb.commit()
                open_count = ddb.execute(
                    select(func.count(DeadLetterEvent.dlq_id)).where(
                        DeadLetterEvent.status == "OPEN"
                    )
                ).scalar_one()
                metrics.inc_counter(
                    "dlq_messages_total",
                    labels={"topic": envelope.topic, "event_type": envelope.event_type},
                )
                metrics.set_gauge("dlq_depth", float(open_count))
                if on_dlq is not None:
                    on_dlq(dlq_row)
            return

        # Mark processed atomically (guarding against concurrent duplicate delivery)
        with db_session.SessionLocal() as pdb:
            try:
                pdb.add(
                    ProcessedEvent(
                        consumer_group=consumer_group,
                        event_id=envelope.event_id,
                        topic=envelope.topic,
                    )
                )
                record_audit_event(
                    pdb,
                    event_id=envelope.event_id,
                    topic=envelope.topic,
                    event_type=envelope.event_type,
                    aggregate_id=envelope.aggregate_id,
                    status="CONSUMED",
                    summary=f"Processed {envelope.event_type} (retries={attempts})",
                    payload=envelope.payload,
                )
                pdb.commit()
                metrics.inc_counter(
                    "events_consumed_total",
                    labels={"topic": envelope.topic, "event_type": envelope.event_type},
                )
            except IntegrityError:
                pdb.rollback()

    return _wrapped


class OutboxRelayWorker:
    """Polls PENDING outbox events and publishes them reliably to the EventBus."""

    def __init__(
        self,
        event_bus: EventBusPort,
        poll_interval_seconds: float = 0.5,
        batch_size: int = 25,
    ) -> None:
        self.event_bus = event_bus
        self.poll_interval_seconds = poll_interval_seconds
        self.batch_size = batch_size
        self._running = False
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def flush_once(self) -> int:
        """Publish one batch of pending outbox records. Returns count published."""
        now = utcnow()
        to_publish: list[EventEnvelope] = []
        with db_session.SessionLocal() as db:
            stmt = (
                select(OutboxEvent)
                .where(OutboxEvent.status == "PENDING", OutboxEvent.available_at <= now)
                .order_by(OutboxEvent.created_at.asc())
                .limit(self.batch_size)
            )
            # In PostgreSQL, SKIP LOCKED enables horizontal multi-relay scaling safely
            if db.bind is not None and db.bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)

            rows = db.execute(stmt).scalars().all()
            pending_total = db.execute(
                select(func.count(OutboxEvent.event_id)).where(
                    OutboxEvent.status == "PENDING"
                )
            ).scalar_one()
            metrics.set_gauge("outbox_pending_count", float(pending_total))
            if not rows:
                return 0

            for row in rows:
                to_publish.append(
                    EventEnvelope(
                        event_id=row.event_id,
                        topic=row.topic,
                        partition_key=row.partition_key,
                        event_type=row.event_type,
                        aggregate_type=row.aggregate_type,
                        aggregate_id=row.aggregate_id,
                        payload=json.loads(row.payload_json),
                        headers=json.loads(row.headers_json or "{}"),
                    )
                )

        published = 0
        for env in to_publish:
            try:
                await self.event_bus.publish(env)
            except Exception as exc:
                with db_session.SessionLocal() as db:
                    row = db.get(OutboxEvent, env.event_id)
                    if row is not None:
                        row.retry_count += 1
                        row.last_error = str(exc)
                        if row.retry_count >= 5:
                            row.status = "FAILED"
                        else:
                            delay = min(30, 2**row.retry_count)
                            row.available_at = utcnow() + timedelta(seconds=delay)
                        db.commit()
                metrics.inc_counter(
                    "event_retries_total", labels={"operation": "outbox_relay"}
                )
            else:
                with db_session.SessionLocal() as db:
                    row = db.get(OutboxEvent, env.event_id)
                    if row is not None:
                        row.status = "PUBLISHED"
                        row.published_at = utcnow()
                        row.last_error = None
                        record_audit_event(
                            db,
                            event_id=env.event_id,
                            topic=env.topic,
                            event_type=env.event_type,
                            aggregate_id=env.aggregate_id,
                            status="PUBLISHED",
                            summary=f"Published {env.event_type} to {env.topic}[p={env.partition}]",
                            payload=env.payload,
                        )
                        db.commit()
                published += 1
                metrics.inc_counter(
                    "events_published_total",
                    labels={"topic": env.topic, "event_type": env.event_type},
                )
        return published

    async def _loop(self) -> None:
        while self._running:
            try:
                count = await self.flush_once()
                if count == 0:
                    await asyncio.sleep(self.poll_interval_seconds)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Outbox relay iteration failed")
                await asyncio.sleep(1.0)
