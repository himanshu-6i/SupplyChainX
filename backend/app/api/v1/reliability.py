"""Reliability engineering console API: Outbox, DLQ replay, Circuit Breakers, Chaos."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_event_bus, get_outbox_relay
from app.core.metrics import metrics
from app.core.reliability import breakers, chaos
from app.db.models import (
    DeadLetterEvent,
    EventAuditLog,
    IdempotencyRecord,
    OutboxEvent,
    ProcessedEvent,
)
from app.db.session import get_db
from app.infra.event_bus import EventBusPort, EventEnvelope, InMemoryEventBus
from app.infra.outbox import OutboxRelayWorker, record_audit_event
from app.infra.saga import get_pending_outbox_summary
from app.schemas import ChaosUpdateRequest

router = APIRouter(prefix="/reliability", tags=["reliability"])


@router.get("/overview")
def get_reliability_overview(
    db: Session = Depends(get_db),
    bus: EventBusPort = Depends(get_event_bus),
) -> dict[str, object]:
    outbox_counts = get_pending_outbox_summary(db)
    dlq_rows = db.execute(
        select(DeadLetterEvent.status, func.count(DeadLetterEvent.dlq_id)).group_by(
            DeadLetterEvent.status
        )
    ).all()
    dlq_counts = {"OPEN": 0, "REPLAYED": 0, "DISCARDED": 0}
    for st, cnt in dlq_rows:
        dlq_counts[str(st)] = int(cnt)
    processed_count = int(
        db.execute(select(func.count(ProcessedEvent.id))).scalar_one()
    )
    snap = metrics.snapshot()
    return {
        "outbox": outbox_counts,
        "dlq": dlq_counts,
        "processed_idempotent_events": processed_count,
        "circuit_breakers": breakers.all_statuses(),
        "chaos": chaos.snapshot(),
        "event_bus": bus.health(),
        "counter_totals": snap["counter_totals"],
    }


@router.get("/outbox")
def list_outbox(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    stmt = select(OutboxEvent).order_by(desc(OutboxEvent.created_at)).limit(limit)
    if status_filter:
        stmt = stmt.where(OutboxEvent.status == status_filter)
    rows = db.execute(stmt).scalars().all()
    return [
        {
            "event_id": r.event_id,
            "topic": r.topic,
            "event_type": r.event_type,
            "aggregate_id": r.aggregate_id,
            "partition_key": r.partition_key,
            "status": r.status,
            "retry_count": r.retry_count,
            "last_error": r.last_error,
            "created_at": r.created_at.isoformat(),
            "published_at": r.published_at.isoformat() if r.published_at else None,
        }
        for r in rows
    ]


@router.post("/outbox/flush")
async def flush_outbox(
    relay: OutboxRelayWorker = Depends(get_outbox_relay),
) -> dict[str, object]:
    count = await relay.flush_once()
    return {"flushed_count": count}


@router.get("/dlq")
def list_dlq(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    stmt = select(DeadLetterEvent).order_by(desc(DeadLetterEvent.created_at)).limit(100)
    if status_filter:
        stmt = stmt.where(DeadLetterEvent.status == status_filter)
    rows = db.execute(stmt).scalars().all()
    return [
        {
            "dlq_id": r.dlq_id,
            "event_id": r.event_id,
            "topic": r.topic,
            "consumer_group": r.consumer_group,
            "event_type": r.event_type,
            "partition_key": r.partition_key,
            "payload": json.loads(r.payload_json or "{}"),
            "error_type": r.error_type,
            "error_message": r.error_message,
            "retry_count": r.retry_count,
            "status": r.status,
            "replayed_at": r.replayed_at.isoformat() if r.replayed_at else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/dlq/{dlq_id}/replay")
async def replay_dlq_event(
    dlq_id: str,
    db: Session = Depends(get_db),
    bus: EventBusPort = Depends(get_event_bus),
) -> dict[str, object]:
    row = db.get(DeadLetterEvent, dlq_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"DLQ event '{dlq_id}' not found")
    if row.status != "OPEN":
        raise HTTPException(
            status_code=409, detail=f"DLQ event '{dlq_id}' is already {row.status}"
        )

    envelope = EventEnvelope(
        event_id=row.event_id,
        topic=row.topic,
        partition_key=row.partition_key,
        event_type=row.event_type,
        aggregate_type="dlq_replay",
        aggregate_id=row.partition_key,
        payload=json.loads(row.payload_json or "{}"),
        headers={"replayed_from": dlq_id},
    )
    before_processed = int(
        db.execute(
            select(func.count(ProcessedEvent.id)).where(
                ProcessedEvent.event_id == row.event_id,
                ProcessedEvent.consumer_group == row.consumer_group,
            )
        ).scalar_one()
    )
    before_dlq_for_event = int(
        db.execute(
            select(func.count(DeadLetterEvent.dlq_id)).where(
                DeadLetterEvent.event_id == row.event_id
            )
        ).scalar_one()
    )

    if isinstance(bus, InMemoryEventBus):
        await bus.dispatch_direct(envelope)
    else:
        await bus.publish(envelope)

    after_processed = int(
        db.execute(
            select(func.count(ProcessedEvent.id)).where(
                ProcessedEvent.event_id == row.event_id,
                ProcessedEvent.consumer_group == row.consumer_group,
            )
        ).scalar_one()
    )
    after_dlq_for_event = int(
        db.execute(
            select(func.count(DeadLetterEvent.dlq_id)).where(
                DeadLetterEvent.event_id == row.event_id
            )
        ).scalar_one()
    )

    if after_dlq_for_event > before_dlq_for_event:
        outcome = "RE_DLQ"
    elif after_processed > before_processed or not isinstance(bus, InMemoryEventBus):
        outcome = "CONSUMED"
    else:
        outcome = "ALREADY_PROCESSED"

    row.status = "REPLAYED"
    row.replayed_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        event_id=row.event_id,
        topic=row.topic,
        event_type=row.event_type,
        aggregate_id=row.partition_key,
        status="REPLAYED",
        summary=f"Replayed {dlq_id} to {row.topic} -> outcome={outcome}",
        payload=envelope.payload,
    )
    db.commit()
    open_count = db.execute(
        select(func.count(DeadLetterEvent.dlq_id)).where(
            DeadLetterEvent.status == "OPEN"
        )
    ).scalar_one()
    metrics.set_gauge("dlq_depth", float(open_count))
    return {
        "dlq_id": dlq_id,
        "status": "REPLAYED",
        "replay_outcome": outcome,
        "open_dlq_remaining": int(open_count),
    }


@router.post("/dlq/replay-all")
async def replay_all_dlq(
    db: Session = Depends(get_db),
    bus: EventBusPort = Depends(get_event_bus),
) -> dict[str, object]:
    rows = db.execute(
        select(DeadLetterEvent).where(DeadLetterEvent.status == "OPEN")
    ).scalars().all()
    replayed_ids: list[str] = []
    for row in rows:
        envelope = EventEnvelope(
            event_id=row.event_id,
            topic=row.topic,
            partition_key=row.partition_key,
            event_type=row.event_type,
            aggregate_type="dlq_replay",
            aggregate_id=row.partition_key,
            payload=json.loads(row.payload_json or "{}"),
            headers={"replayed_from": row.dlq_id},
        )
        if isinstance(bus, InMemoryEventBus):
            await bus.dispatch_direct(envelope)
        else:
            await bus.publish(envelope)
        row.status = "REPLAYED"
        row.replayed_at = datetime.now(timezone.utc)
        replayed_ids.append(row.dlq_id)
    db.commit()
    metrics.set_gauge("dlq_depth", 0.0)
    return {"replayed_count": len(replayed_ids), "replayed_ids": replayed_ids}


@router.post("/dlq/{dlq_id}/discard")
def discard_dlq_event(dlq_id: str, db: Session = Depends(get_db)) -> dict[str, object]:
    row = db.get(DeadLetterEvent, dlq_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"DLQ event '{dlq_id}' not found")
    row.status = "DISCARDED"
    db.commit()
    open_count = db.execute(
        select(func.count(DeadLetterEvent.dlq_id)).where(
            DeadLetterEvent.status == "OPEN"
        )
    ).scalar_one()
    metrics.set_gauge("dlq_depth", float(open_count))
    return {"dlq_id": dlq_id, "status": "DISCARDED"}


@router.get("/events")
def list_event_audit(
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        db.execute(
            select(EventAuditLog).order_by(desc(EventAuditLog.created_at)).limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": r.id,
            "event_id": r.event_id,
            "topic": r.topic,
            "event_type": r.event_type,
            "aggregate_id": r.aggregate_id,
            "status": r.status,
            "summary": r.summary,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/idempotency")
def list_idempotency_records(
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        db.execute(
            select(IdempotencyRecord)
            .order_by(desc(IdempotencyRecord.created_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {
            "key": r.key,
            "method": r.method,
            "path": r.path,
            "request_hash": r.request_hash[:16] + "...",
            "status_code": r.status_code,
            "created_at": r.created_at.isoformat(),
            "expires_at": r.expires_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/processed")
def list_processed_events(
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        db.execute(
            select(ProcessedEvent).order_by(desc(ProcessedEvent.processed_at)).limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": r.id,
            "consumer_group": r.consumer_group,
            "event_id": r.event_id,
            "topic": r.topic,
            "processed_at": r.processed_at.isoformat(),
        }
        for r in rows
    ]


@router.post("/breakers/{breaker_name}/reset")
def reset_breaker(breaker_name: str) -> dict[str, object]:
    breaker = breakers.get(breaker_name)
    breaker.reset()
    return breaker.status()


@router.post("/breakers/{breaker_name}/trip")
def trip_breaker(breaker_name: str) -> dict[str, object]:
    breaker = breakers.get(breaker_name)
    breaker.force_open(reason="Manually tripped via chaos console")
    return breaker.status()


@router.get("/chaos")
def get_chaos() -> dict[str, object]:
    return chaos.snapshot()


@router.put("/chaos")
def update_chaos(req: ChaosUpdateRequest) -> dict[str, object]:
    return chaos.update(
        carrier_api_fail_rate=req.carrier_api_fail_rate,
        consumer_fail_next_count=req.consumer_fail_next_count,
        force_inventory_shortage=req.force_inventory_shortage,
    )
