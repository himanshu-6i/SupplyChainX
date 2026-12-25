"""Inventory management service with optimistic concurrency control and cache-aside."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.metrics import metrics
from app.core.reliability import chaos
from app.db.models import (
    SKU,
    InventoryItem,
    InventoryReservation,
    Warehouse,
)
from app.infra.cache import CachePort
from app.infra.outbox import enqueue_outbox_event

logger = logging.getLogger(__name__)

INVENTORY_CACHE_PREFIX = "inv:"


class InsufficientStockError(RuntimeError):
    def __init__(self, warehouse_code: str, sku_code: str, requested: int, available: int) -> None:
        self.warehouse_code = warehouse_code
        self.sku_code = sku_code
        self.requested = requested
        self.available = available
        super().__init__(
            f"Insufficient stock for {sku_code} at {warehouse_code}: requested={requested}, available={available}"
        )


class ConcurrencyConflictError(RuntimeError):
    pass


def list_warehouses(db: Session) -> list[dict[str, object]]:
    warehouses = db.execute(select(Warehouse).order_by(Warehouse.code)).scalars().all()
    stock_totals = dict(
        db.execute(
            select(
                InventoryItem.warehouse_code,
                func.sum(InventoryItem.available_qty + InventoryItem.reserved_qty),
            ).group_by(InventoryItem.warehouse_code)
        ).all()
    )
    return [
        {
            "code": w.code,
            "name": w.name,
            "city": w.city,
            "state": w.state,
            "lat": w.lat,
            "lng": w.lng,
            "capacity_units": w.capacity_units,
            "used_units": int(stock_totals.get(w.code, 0) or 0),
            "utilization_pct": round(
                min(100.0, (int(stock_totals.get(w.code, 0) or 0) / max(1, w.capacity_units)) * 100.0),
                1,
            ),
            "is_active": w.is_active,
        }
        for w in warehouses
    ]


def list_inventory(
    db: Session,
    cache: CachePort,
    warehouse_code: str | None = None,
    sku_code: str | None = None,
    low_stock_only: bool = False,
) -> list[dict[str, object]]:
    cache_key = f"{INVENTORY_CACHE_PREFIX}list:{warehouse_code or 'all'}:{sku_code or 'all'}:{int(low_stock_only)}"
    cached = cache.get_json(cache_key, namespace="inventory")
    if cached is not None:
        return cached

    stmt = (
        select(InventoryItem, SKU, Warehouse)
        .join(SKU, InventoryItem.sku_code == SKU.sku_code)
        .join(Warehouse, InventoryItem.warehouse_code == Warehouse.code)
        .order_by(InventoryItem.warehouse_code, InventoryItem.sku_code)
    )
    if warehouse_code:
        stmt = stmt.where(InventoryItem.warehouse_code == warehouse_code)
    if sku_code:
        stmt = stmt.where(InventoryItem.sku_code == sku_code)

    rows = db.execute(stmt).all()
    result: list[dict[str, object]] = []
    for inv, sku, wh in rows:
        is_low = inv.available_qty <= sku.reorder_threshold
        if low_stock_only and not is_low:
            continue
        result.append(
            {
                "id": inv.id,
                "warehouse_code": inv.warehouse_code,
                "warehouse_name": wh.name,
                "city": wh.city,
                "sku_code": inv.sku_code,
                "sku_name": sku.name,
                "category": sku.category,
                "unit_price": sku.unit_price,
                "available_qty": inv.available_qty,
                "reserved_qty": inv.reserved_qty,
                "damaged_qty": inv.damaged_qty,
                "reorder_threshold": sku.reorder_threshold,
                "is_low_stock": is_low,
                "version": inv.version,
                "updated_at": inv.updated_at.isoformat(),
            }
        )

    cache.set_json(cache_key, result, ttl_seconds=20, namespace="inventory")
    return result


def reserve_single_sku_optimistic(
    db: Session,
    order_id: str,
    warehouse_code: str,
    sku_code: str,
    qty: int,
    max_attempts: int = 5,
) -> InventoryReservation:
    """Atomically reserve stock using optimistic locking (`version` compare-and-swap).

    Prevents overselling under concurrent flash-sale orders without long-held row locks.
    """
    if chaos.force_inventory_shortage:
        raise InsufficientStockError(warehouse_code, sku_code, qty, 0)

    for attempt in range(1, max_attempts + 1):
        item = db.execute(
            select(InventoryItem).where(
                InventoryItem.warehouse_code == warehouse_code,
                InventoryItem.sku_code == sku_code,
            )
        ).scalar_one_or_none()
        if item is None:
            raise InsufficientStockError(warehouse_code, sku_code, qty, 0)
        if item.available_qty < qty:
            raise InsufficientStockError(
                warehouse_code, sku_code, qty, item.available_qty
            )

        expected_version = item.version
        res = db.execute(
            update(InventoryItem)
            .where(
                InventoryItem.id == item.id,
                InventoryItem.version == expected_version,
                InventoryItem.available_qty >= qty,
            )
            .values(
                available_qty=InventoryItem.available_qty - qty,
                reserved_qty=InventoryItem.reserved_qty + qty,
                version=InventoryItem.version + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        if res.rowcount == 1:
            # Expire stale ORM attributes so subsequent reads reflect updated values
            db.expire(item)
            reservation = InventoryReservation(
                reservation_id=f"RES-{uuid.uuid4().hex[:10].upper()}",
                order_id=order_id,
                warehouse_code=warehouse_code,
                sku_code=sku_code,
                qty=qty,
                status="RESERVED",
            )
            db.add(reservation)
            db.flush()
            return reservation

        metrics.inc_counter(
            "inventory_reservation_conflicts_total",
            labels={"warehouse": warehouse_code, "sku": sku_code},
        )
        logger.info(
            "Optimistic lock retry %s/%s for %s@%s",
            attempt,
            max_attempts,
            sku_code,
            warehouse_code,
        )
        db.expire(item)

    raise ConcurrencyConflictError(
        f"Exceeded {max_attempts} optimistic lock retries reserving {sku_code}@{warehouse_code}"
    )


def release_order_reservations(
    db: Session,
    order_id: str,
    cache: CachePort | None = None,
    emit_event: bool = True,
) -> int:
    """Compensating transaction: release all RESERVED stock belonging to an order."""
    reservations = db.execute(
        select(InventoryReservation).where(
            InventoryReservation.order_id == order_id,
            InventoryReservation.status == "RESERVED",
        )
    ).scalars().all()
    if not reservations:
        return 0

    released_units = 0
    for r in reservations:
        db.execute(
            update(InventoryItem)
            .where(
                InventoryItem.warehouse_code == r.warehouse_code,
                InventoryItem.sku_code == r.sku_code,
                InventoryItem.reserved_qty >= r.qty,
            )
            .values(
                available_qty=InventoryItem.available_qty + r.qty,
                reserved_qty=InventoryItem.reserved_qty - r.qty,
                version=InventoryItem.version + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        r.status = "RELEASED"
        r.updated_at = datetime.now(timezone.utc)
        released_units += r.qty

    if emit_event:
        enqueue_outbox_event(
            db,
            topic="inventory.events",
            event_type="INVENTORY_RELEASED",
            aggregate_type="order",
            aggregate_id=order_id,
            payload={"order_id": order_id, "released_units": released_units},
        )
    if cache is not None:
        cache.delete_prefix(INVENTORY_CACHE_PREFIX)
    return released_units


def commit_order_reservations(db: Session, order_id: str) -> int:
    """Finalize reserved inventory upon dispatch/shipment confirmation."""
    reservations = db.execute(
        select(InventoryReservation).where(
            InventoryReservation.order_id == order_id,
            InventoryReservation.status == "RESERVED",
        )
    ).scalars().all()
    committed = 0
    for r in reservations:
        db.execute(
            update(InventoryItem)
            .where(
                InventoryItem.warehouse_code == r.warehouse_code,
                InventoryItem.sku_code == r.sku_code,
                InventoryItem.reserved_qty >= r.qty,
            )
            .values(
                reserved_qty=InventoryItem.reserved_qty - r.qty,
                version=InventoryItem.version + 1,
                updated_at=datetime.now(timezone.utc),
            )
        )
        r.status = "COMMITTED"
        r.updated_at = datetime.now(timezone.utc)
        committed += r.qty
    return committed


def restock_inventory(
    db: Session,
    cache: CachePort,
    warehouse_code: str,
    sku_code: str,
    qty: int,
) -> dict[str, object]:
    item = db.execute(
        select(InventoryItem).where(
            InventoryItem.warehouse_code == warehouse_code,
            InventoryItem.sku_code == sku_code,
        )
    ).scalar_one_or_none()
    if item is None:
        wh = db.get(Warehouse, warehouse_code)
        sku = db.get(SKU, sku_code)
        if wh is None or sku is None:
            raise ValueError(f"Unknown warehouse '{warehouse_code}' or SKU '{sku_code}'")
        item = InventoryItem(
            warehouse_code=warehouse_code,
            sku_code=sku_code,
            available_qty=qty,
            reserved_qty=0,
            version=1,
        )
        db.add(item)
    else:
        item.available_qty += qty
        item.version += 1
        item.updated_at = datetime.now(timezone.utc)

    enqueue_outbox_event(
        db,
        topic="inventory.events",
        event_type="INVENTORY_RESTOCKED",
        aggregate_type="inventory",
        aggregate_id=f"{warehouse_code}:{sku_code}",
        payload={"warehouse_code": warehouse_code, "sku_code": sku_code, "qty": qty},
    )
    db.commit()
    db.refresh(item)
    cache.delete_prefix(INVENTORY_CACHE_PREFIX)
    return {
        "warehouse_code": item.warehouse_code,
        "sku_code": item.sku_code,
        "available_qty": item.available_qty,
        "reserved_qty": item.reserved_qty,
        "version": item.version,
    }
