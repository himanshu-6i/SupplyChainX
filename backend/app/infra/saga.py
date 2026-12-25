"""Event-driven Saga orchestration across Orders -> Inventory -> Shipments.

Demonstrates choreography with compensating transactions, optimistic locking,
idempotent consumers, circuit breakers, retry + jitter, and DLQ routing.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import Settings
from app.core.reliability import RetryPolicy, chaos
from app.db import session as db_session
from app.db.models import Order
from app.domains.inventory.service import (
    INVENTORY_CACHE_PREFIX,
    InsufficientStockError,
    commit_order_reservations,
    release_order_reservations,
    reserve_single_sku_optimistic,
)
from app.domains.orders.service import transition_order_status
from app.domains.shipments.service import create_shipment_for_order
from app.infra.cache import CachePort
from app.infra.event_bus import EventBusPort, EventEnvelope
from app.infra.outbox import enqueue_outbox_event, wrap_reliable_consumer
from app.infra.ws_manager import ws_manager

logger = logging.getLogger(__name__)


class SimulatedTransientConsumerError(RuntimeError):
    pass


def register_saga_handlers(
    event_bus: EventBusPort,
    cache: CachePort,
    settings: Settings,
) -> dict[str, object]:
    """Subscribe reliable idempotent consumer handlers to domain event topics."""
    retry_policy = RetryPolicy(
        max_retries=settings.event_max_retries,
        base_delay_seconds=settings.event_retry_base_delay_seconds,
        max_delay_seconds=0.8,
        jitter=True,
    )

    async def handle_order_event(envelope: EventEnvelope) -> None:
        if envelope.event_type != "ORDER_CREATED":
            return

        if chaos.consume_forced_consumer_failure():
            raise SimulatedTransientConsumerError(
                "Injected transient failure in inventory reservation consumer"
            )

        order_id = str(envelope.payload["order_id"])
        warehouse_code = str(envelope.payload["warehouse_code"])
        items = list(envelope.payload.get("items", []))

        with db_session.SessionLocal() as db:
            order = db.get(Order, order_id)
            if order is None or order.status != "PENDING":
                return

            try:
                for line in items:
                    reserve_single_sku_optimistic(
                        db,
                        order_id=order_id,
                        warehouse_code=warehouse_code,
                        sku_code=str(line["sku_code"]),
                        qty=int(line["qty"]),
                    )
            except InsufficientStockError as exc:
                # Saga compensation: rollback any items already reserved for this order
                release_order_reservations(db, order_id, cache=cache, emit_event=True)
                transition_order_status(
                    db, order, "CANCELLED", reason=f"Out of stock: {exc}"
                )
                enqueue_outbox_event(
                    db,
                    topic="inventory.events",
                    event_type="INVENTORY_RESERVATION_FAILED",
                    aggregate_type="order",
                    aggregate_id=order_id,
                    payload={"order_id": order_id, "reason": str(exc)},
                )
                db.commit()
                cache.delete_prefix(INVENTORY_CACHE_PREFIX)
                await ws_manager.broadcast(
                    "order_updated",
                    {"order_id": order_id, "status": "CANCELLED", "reason": str(exc)},
                )
                return

            transition_order_status(db, order, "INVENTORY_RESERVED")
            enqueue_outbox_event(
                db,
                topic="inventory.events",
                event_type="INVENTORY_RESERVED",
                aggregate_type="order",
                aggregate_id=order_id,
                payload={
                    "order_id": order_id,
                    "warehouse_code": warehouse_code,
                    "item_count": len(items),
                },
            )
            db.commit()
            cache.delete_prefix(INVENTORY_CACHE_PREFIX)
            await ws_manager.broadcast(
                "order_updated",
                {"order_id": order_id, "status": "INVENTORY_RESERVED"},
            )

    async def handle_inventory_event(envelope: EventEnvelope) -> None:
        if envelope.event_type != "INVENTORY_RESERVED":
            return

        order_id = str(envelope.payload["order_id"])
        with db_session.SessionLocal() as db:
            order = db.get(Order, order_id)
            if order is None or order.status != "INVENTORY_RESERVED":
                return

            shipment_data = create_shipment_for_order(db, order)
            commit_order_reservations(db, order_id)
            db.commit()
            cache.delete_prefix(INVENTORY_CACHE_PREFIX)

        await ws_manager.broadcast(
            "shipment_created",
            {
                "order_id": order_id,
                "shipment_id": shipment_data["shipment_id"],
                "status": shipment_data["status"],
                "origin": shipment_data["origin_hub_code"],
                "destination": shipment_data["destination_hub_code"],
            },
        )

    async def handle_shipment_event(envelope: EventEnvelope) -> None:
        # Hook for analytics/notifications downstream consumers
        await ws_manager.broadcast(
            "domain_event",
            {
                "event_id": envelope.event_id,
                "topic": envelope.topic,
                "event_type": envelope.event_type,
                "aggregate_id": envelope.aggregate_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )

    wrapped_orders = wrap_reliable_consumer(
        consumer_group=f"{settings.kafka_consumer_group}:orders",
        handler=handle_order_event,
        retry_policy=retry_policy,
    )
    wrapped_inventory = wrap_reliable_consumer(
        consumer_group=f"{settings.kafka_consumer_group}:inventory",
        handler=handle_inventory_event,
        retry_policy=retry_policy,
    )
    wrapped_shipments = wrap_reliable_consumer(
        consumer_group=f"{settings.kafka_consumer_group}:shipments",
        handler=handle_shipment_event,
        retry_policy=retry_policy,
    )

    event_bus.subscribe("orders.events", wrapped_orders)
    event_bus.subscribe("inventory.events", wrapped_inventory)
    event_bus.subscribe("shipments.events", wrapped_shipments)

    return {
        "orders.events": wrapped_orders,
        "inventory.events": wrapped_inventory,
        "shipments.events": wrapped_shipments,
    }


def get_pending_outbox_summary(db) -> dict[str, int]:
    from sqlalchemy import func
    from app.db.models import OutboxEvent

    rows = db.execute(
        select(OutboxEvent.status, func.count(OutboxEvent.event_id)).group_by(
            OutboxEvent.status
        )
    ).all()
    counts = {"PENDING": 0, "PUBLISHED": 0, "FAILED": 0}
    for status, cnt in rows:
        counts[str(status)] = int(cnt)
    return counts
