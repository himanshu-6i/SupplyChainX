"""Order management REST API with idempotent creation and cancellation compensation."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import get_cache
from app.db.models import EventAuditLog, InventoryReservation, Order, Shipment
from app.db.session import get_db
from app.domains.orders.service import (
    InvalidOrderTransitionError,
    cancel_order,
    create_order,
    list_orders,
    serialize_order,
)
from app.domains.shipments.service import serialize_shipment
from app.infra.cache import CachePort
from app.schemas import OrderCreate

router = APIRouter(prefix="/orders", tags=["orders"])


@router.get("")
def get_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    warehouse_code: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return list_orders(
        db,
        status=status_filter,
        warehouse_code=warehouse_code,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get("/{order_id}")
def get_order(order_id: str, db: Session = Depends(get_db)) -> dict[str, object]:
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"Order '{order_id}' not found")
    return serialize_order(order)


@router.get("/{order_id}/detail")
def get_order_detail(order_id: str, db: Session = Depends(get_db)) -> dict[str, object]:
    """Return full order aggregate: items, linked shipment, reservations, and event timeline."""
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"Order '{order_id}' not found")
    shipment = db.execute(
        select(Shipment).where(Shipment.order_id == order_id)
    ).scalar_one_or_none()
    reservations = db.execute(
        select(InventoryReservation)
        .where(InventoryReservation.order_id == order_id)
        .order_by(desc(InventoryReservation.created_at))
    ).scalars().all()
    agg_ids = [order_id] + ([shipment.shipment_id] if shipment else [])
    events = db.execute(
        select(EventAuditLog)
        .where(EventAuditLog.aggregate_id.in_(agg_ids))
        .order_by(desc(EventAuditLog.created_at))
        .limit(40)
    ).scalars().all()
    return {
        "order": serialize_order(order),
        "shipment": serialize_shipment(shipment) if shipment else None,
        "reservations": [
            {
                "reservation_id": r.reservation_id,
                "warehouse_code": r.warehouse_code,
                "sku_code": r.sku_code,
                "qty": r.qty,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in reservations
        ],
        "events": [
            {
                "id": e.id,
                "event_id": e.event_id,
                "topic": e.topic,
                "event_type": e.event_type,
                "aggregate_id": e.aggregate_id,
                "status": e.status,
                "summary": e.summary,
                "created_at": e.created_at.isoformat(),
            }
            for e in events
        ],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def post_order(
    req: OrderCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        body, replayed = create_order(db, req, idempotency_key=idempotency_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if replayed:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotency-Replay"] = "true"
    else:
        response.headers["X-Idempotency-Replay"] = "false"
    return body


@router.post("/{order_id}/cancel")
def post_cancel_order(
    order_id: str,
    reason: str = Query(default="Cancelled via control tower"),
    db: Session = Depends(get_db),
    cache: CachePort = Depends(get_cache),
) -> dict[str, object]:
    try:
        return cancel_order(db, order_id, cache=cache, reason=reason)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidOrderTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
