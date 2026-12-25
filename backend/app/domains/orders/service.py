"""Order management domain service with strict state machine & API idempotency."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.metrics import metrics
from app.db.models import (
    SKU,
    IdempotencyRecord,
    Order,
    OrderItem,
    Shipment,
    Vehicle,
    Warehouse,
)
from app.domains.inventory.service import release_order_reservations
from app.domains.routing.optimizer import DEFAULT_HUBS
from app.infra.cache import CachePort
from app.infra.outbox import enqueue_outbox_event
from app.schemas import OrderCreate

# Explicit allowed state transitions prevent illegal lifecycle mutations.
ALLOWED_ORDER_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"INVENTORY_RESERVED", "CANCELLED", "FAILED"},
    "INVENTORY_RESERVED": {"CONFIRMED", "CANCELLED", "FAILED"},
    "CONFIRMED": {"IN_TRANSIT", "CANCELLED"},
    "IN_TRANSIT": {"DELIVERED", "FAILED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
    "FAILED": {"PENDING"},
}


class InvalidOrderTransitionError(RuntimeError):
    pass


def _request_hash(payload: dict[str, object]) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_idempotency(
    db: Session, key: str | None, method: str, path: str, payload: dict[str, object]
) -> dict[str, object] | None:
    if not key:
        return None
    record = db.get(IdempotencyRecord, key)
    if record is None:
        return None
    now = datetime.now(timezone.utc)
    expires = record.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < now:
        db.delete(record)
        db.commit()
        return None
    if record.request_hash != _request_hash(payload):
        raise ValueError(
            "Idempotency-Key already used with a different request payload."
        )
    return json.loads(record.response_json)


def store_idempotency(
    db: Session,
    key: str | None,
    method: str,
    path: str,
    payload: dict[str, object],
    status_code: int,
    response_body: dict[str, object],
) -> None:
    if not key:
        return
    record = IdempotencyRecord(
        key=key,
        method=method,
        path=path,
        request_hash=_request_hash(payload),
        status_code=status_code,
        response_json=json.dumps(response_body, default=str),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
    )
    db.merge(record)


def transition_order_status(
    db: Session, order: Order, new_status: str, reason: str | None = None
) -> None:
    if order.status == new_status:
        return
    allowed = ALLOWED_ORDER_TRANSITIONS.get(order.status, set())
    if new_status not in allowed:
        raise InvalidOrderTransitionError(
            f"Illegal order state transition {order.status} -> {new_status} for {order.order_id}"
        )
    old_status = order.status
    order.status = new_status
    order.version += 1
    order.updated_at = datetime.now(timezone.utc)
    if reason:
        order.failure_reason = reason
    metrics.inc_counter(
        "orders_status_transitions_total",
        labels={"from": old_status, "to": new_status},
    )


def serialize_order(order: Order) -> dict[str, object]:
    return {
        "order_id": order.order_id,
        "customer_name": order.customer_name,
        "customer_email": order.customer_email,
        "warehouse_code": order.warehouse_code,
        "destination_city": order.destination_city,
        "destination_hub_code": order.destination_hub_code,
        "destination_lat": order.destination_lat,
        "destination_lng": order.destination_lng,
        "priority": order.priority,
        "status": order.status,
        "total_amount": round(order.total_amount, 2),
        "idempotency_key": order.idempotency_key,
        "failure_reason": order.failure_reason,
        "version": order.version,
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
        "items": [
            {
                "sku_code": i.sku_code,
                "qty": i.qty,
                "unit_price": i.unit_price,
            }
            for i in order.items
        ],
    }


def create_order(
    db: Session,
    req: OrderCreate,
    idempotency_key: str | None = None,
) -> tuple[dict[str, object], bool]:
    """Create order + Outbox event atomically. Returns (order_dict, was_replayed)."""
    payload_dict = req.model_dump()
    replay = check_idempotency(
        db, idempotency_key, "POST", "/api/v1/orders", payload_dict
    )
    if replay is not None:
        return replay, True

    wh = db.get(Warehouse, req.warehouse_code)
    if wh is None:
        raise ValueError(f"Unknown warehouse_code: {req.warehouse_code}")

    dest_hub = DEFAULT_HUBS.get(req.destination_hub_code)
    if dest_hub is None:
        raise ValueError(f"Unknown destination_hub_code: {req.destination_hub_code}")

    # Validate SKUs and compute server-authoritative totals
    sku_codes = [i.sku_code for i in req.items]
    skus = {
        s.sku_code: s
        for s in db.execute(select(SKU).where(SKU.sku_code.in_(sku_codes))).scalars().all()
    }
    missing = sorted(set(sku_codes) - set(skus.keys()))
    if missing:
        raise ValueError(f"Unknown SKU(s): {', '.join(missing)}")

    total = 0.0
    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    order = Order(
        order_id=order_id,
        customer_name=req.customer_name,
        customer_email=req.customer_email,
        warehouse_code=req.warehouse_code,
        destination_city=dest_hub.name.split()[0],
        destination_hub_code=dest_hub.code,
        destination_lat=dest_hub.lat,
        destination_lng=dest_hub.lng,
        priority=req.priority,
        status="PENDING",
        total_amount=0.0,
        idempotency_key=idempotency_key,
        version=1,
    )
    db.add(order)

    event_items: list[dict[str, object]] = []
    for item_req in req.items:
        sku = skus[item_req.sku_code]
        line_total = sku.unit_price * item_req.qty
        total += line_total
        db.add(
            OrderItem(
                order_id=order_id,
                sku_code=sku.sku_code,
                qty=item_req.qty,
                unit_price=sku.unit_price,
            )
        )
        event_items.append({"sku_code": sku.sku_code, "qty": item_req.qty})

    order.total_amount = round(total, 2)
    db.flush()

    enqueue_outbox_event(
        db,
        topic="orders.events",
        event_type="ORDER_CREATED",
        aggregate_type="order",
        aggregate_id=order_id,
        partition_key=order_id,
        payload={
            "order_id": order_id,
            "warehouse_code": order.warehouse_code,
            "destination_hub_code": order.destination_hub_code,
            "priority": order.priority,
            "total_amount": order.total_amount,
            "items": event_items,
        },
    )

    body = serialize_order(order)
    store_idempotency(
        db, idempotency_key, "POST", "/api/v1/orders", payload_dict, 201, body
    )
    db.commit()
    metrics.inc_counter(
        "orders_created_total",
        labels={"priority": order.priority, "warehouse": order.warehouse_code},
    )
    return body, False


def list_orders(
    db: Session,
    status: str | None = None,
    warehouse_code: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, object]:
    stmt = select(Order)
    count_stmt = select(func.count(Order.order_id))
    if status:
        stmt = stmt.where(Order.status == status)
        count_stmt = count_stmt.where(Order.status == status)
    if warehouse_code:
        stmt = stmt.where(Order.warehouse_code == warehouse_code)
        count_stmt = count_stmt.where(Order.warehouse_code == warehouse_code)
    if search:
        pattern = f"%{search.strip()}%"
        cond = (
            Order.order_id.ilike(pattern)
            | Order.customer_name.ilike(pattern)
            | Order.destination_city.ilike(pattern)
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = db.execute(count_stmt).scalar_one()
    rows = (
        db.execute(
            stmt.order_by(desc(Order.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return {
        "items": [serialize_order(o) for o in rows],
        "total": int(total),
        "page": page,
        "page_size": page_size,
    }


def cancel_order(
    db: Session,
    order_id: str,
    cache: CachePort,
    reason: str = "Cancelled by operator",
) -> dict[str, object]:
    """Saga compensation: release reserved stock and cancel open shipment."""
    order = db.get(Order, order_id)
    if order is None:
        raise LookupError(f"Order {order_id} not found")
    if order.status in {"DELIVERED", "CANCELLED"}:
        raise InvalidOrderTransitionError(
            f"Cannot cancel order {order_id} in terminal state {order.status}"
        )

    released = release_order_reservations(db, order_id, cache=cache, emit_event=True)
    shipment = db.execute(
        select(Shipment).where(Shipment.order_id == order_id)
    ).scalar_one_or_none()
    if shipment is not None and shipment.status != "DELIVERED":
        shipment.status = "CANCELLED"
        shipment.updated_at = datetime.now(timezone.utc)
        vehicle = db.get(Vehicle, shipment.vehicle_code)
        if vehicle is not None and vehicle.status == "ON_ROUTE":
            vehicle.status = "AVAILABLE"

    transition_order_status(db, order, "CANCELLED", reason=reason)
    enqueue_outbox_event(
        db,
        topic="orders.events",
        event_type="ORDER_CANCELLED",
        aggregate_type="order",
        aggregate_id=order_id,
        payload={"order_id": order_id, "reason": reason, "released_units": released},
    )
    db.commit()
    db.refresh(order)
    cache.delete_prefix("inv:")
    return serialize_order(order)
