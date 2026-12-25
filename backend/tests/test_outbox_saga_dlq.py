import asyncio

from sqlalchemy import func, select

from app.core.config import Settings
from app.core.reliability import chaos
from app.db import session as db_session
from app.db.models import DeadLetterEvent, Order, OutboxEvent, ProcessedEvent, Shipment
from app.domains.orders.service import create_order
from app.infra.cache import InMemoryCache
from app.infra.event_bus import InMemoryEventBus
from app.infra.outbox import OutboxRelayWorker
from app.infra.saga import register_saga_handlers
from app.schemas import OrderCreate, OrderItemCreate


def test_outbox_saga_happy_path_and_idempotent_dedup(isolated_db: str):
    settings = Settings(
        database_url=isolated_db,
        event_max_retries=2,
        event_retry_base_delay_seconds=0.005,
    )
    cache = InMemoryCache()
    bus = InMemoryEventBus()
    register_saga_handlers(bus, cache, settings)
    relay = OutboxRelayWorker(bus, poll_interval_seconds=0.05)

    with db_session.SessionLocal() as db:
        created, replayed = create_order(
            db,
            OrderCreate(
                customer_name="Priya Test",
                customer_email="priya@example.com",
                warehouse_code="WH-BOM",
                destination_hub_code="WH-DEL",
                priority="PRIME",
                items=[OrderItemCreate(sku_code="SKU-PKG-201", qty=2)],
            ),
            idempotency_key="saga-happy-1",
        )
        assert not replayed
        order_id = str(created["order_id"])

    async def drive():
        await bus.start()
        try:
            # Wave 1: ORDER_CREATED -> INVENTORY_RESERVED
            await relay.flush_once()
            await bus._queue.join()
            # Wave 2: INVENTORY_RESERVED -> SHIPMENT_CREATED + Order CONFIRMED
            await relay.flush_once()
            await bus._queue.join()
            # Wave 3: SHIPMENT_CREATED broadcast
            await relay.flush_once()
            await bus._queue.join()
        finally:
            await bus.stop()

    asyncio.run(drive())

    with db_session.SessionLocal() as db:
        order = db.get(Order, order_id)
        assert order is not None
        assert order.status == "CONFIRMED"
        ship = db.execute(select(Shipment).where(Shipment.order_id == order_id)).scalar_one()
        assert ship.status == "DISPATCHED"
        pending = db.execute(
            select(func.count(OutboxEvent.event_id)).where(OutboxEvent.status == "PENDING")
        ).scalar_one()
        assert pending == 0
        dedup = db.execute(select(func.count(ProcessedEvent.id))).scalar_one()
        assert dedup >= 3


def test_saga_compensation_and_dlq_on_exhausted_retries(isolated_db: str):
    settings = Settings(
        database_url=isolated_db,
        event_max_retries=2,
        event_retry_base_delay_seconds=0.005,
    )
    cache = InMemoryCache()
    bus = InMemoryEventBus()
    register_saga_handlers(bus, cache, settings)
    relay = OutboxRelayWorker(bus, poll_interval_seconds=0.05)

    async def scenario():
        await bus.start()
        try:
            # 1. Force transient consumer failure exceeding retries -> lands in DLQ
            chaos.update(consumer_fail_next_count=10)
            with db_session.SessionLocal() as db:
                o1, _ = create_order(
                    db,
                    OrderCreate(
                        customer_name="DLQ User",
                        customer_email="dlq@example.com",
                        warehouse_code="WH-BOM",
                        destination_hub_code="HUB-PNQ",
                        priority="STANDARD",
                        items=[OrderItemCreate(sku_code="SKU-PKG-202", qty=1)],
                    ),
                )
                o1_id = str(o1["order_id"])

            await relay.flush_once()
            await bus._queue.join()

            with db_session.SessionLocal() as db:
                dlq_rows = db.execute(
                    select(DeadLetterEvent).where(DeadLetterEvent.partition_key == o1_id)
                ).scalars().all()
                assert len(dlq_rows) == 1
                assert dlq_rows[0].status == "OPEN"

            # 2. Force shortage -> Saga compensating rollback cancels order
            chaos.update(consumer_fail_next_count=0, force_inventory_shortage=True)
            with db_session.SessionLocal() as db:
                o2, _ = create_order(
                    db,
                    OrderCreate(
                        customer_name="Shortage User",
                        customer_email="short@example.com",
                        warehouse_code="WH-BOM",
                        destination_hub_code="HUB-PNQ",
                        priority="STANDARD",
                        items=[OrderItemCreate(sku_code="SKU-PKG-202", qty=1)],
                    ),
                )
                o2_id = str(o2["order_id"])

            await relay.flush_once()
            await bus._queue.join()

            with db_session.SessionLocal() as db:
                order2 = db.get(Order, o2_id)
                assert order2 is not None
                assert order2.status == "CANCELLED"
                assert order2.failure_reason is not None and "Out of stock" in order2.failure_reason
        finally:
            await bus.stop()

    asyncio.run(scenario())
