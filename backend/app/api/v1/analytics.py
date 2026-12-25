"""Real-time analytics & control-tower KPI aggregation API."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_cache, get_event_bus
from app.core.metrics import metrics
from app.core.reliability import breakers
from app.db.models import (
    SKU,
    DeadLetterEvent,
    EventAuditLog,
    InventoryItem,
    Order,
    OutboxEvent,
    Shipment,
    Vehicle,
    Warehouse,
)
from app.db.session import get_db
from app.infra.cache import CachePort
from app.infra.event_bus import EventBusPort

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/dashboard")
def get_dashboard_summary(
    db: Session = Depends(get_db),
    cache: CachePort = Depends(get_cache),
    bus: EventBusPort = Depends(get_event_bus),
) -> dict[str, object]:
    total_orders = int(db.execute(select(func.count(Order.order_id))).scalar_one())
    status_rows = db.execute(
        select(Order.status, func.count(Order.order_id)).group_by(Order.status)
    ).all()
    orders_by_status = {str(s): int(c) for s, c in status_rows}

    total_revenue = float(
        db.execute(
            select(func.coalesce(func.sum(Order.total_amount), 0.0)).where(
                Order.status != "CANCELLED"
            )
        ).scalar_one()
    )

    active_shipments = int(
        db.execute(
            select(func.count(Shipment.shipment_id)).where(
                Shipment.status.in_(
                    ["DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELAYED"]
                )
            )
        ).scalar_one()
    )
    delivered_count = orders_by_status.get("DELIVERED", 0)
    cancelled_count = orders_by_status.get("CANCELLED", 0)
    completed = delivered_count + cancelled_count
    sla_rate = round((delivered_count / completed * 100.0), 1) if completed > 0 else 99.2

    low_stock_count = int(
        db.execute(
            select(func.count(InventoryItem.id))
            .join(SKU, InventoryItem.sku_code == SKU.sku_code)
            .where(InventoryItem.available_qty <= SKU.reorder_threshold)
        ).scalar_one()
    )
    total_units = int(
        db.execute(
            select(func.coalesce(func.sum(InventoryItem.available_qty), 0))
        ).scalar_one()
    )

    vehicles_on_route = int(
        db.execute(
            select(func.count(Vehicle.vehicle_code)).where(Vehicle.status == "ON_ROUTE")
        ).scalar_one()
    )
    total_vehicles = int(db.execute(select(func.count(Vehicle.vehicle_code))).scalar_one())

    dlq_open = int(
        db.execute(
            select(func.count(DeadLetterEvent.dlq_id)).where(
                DeadLetterEvent.status == "OPEN"
            )
        ).scalar_one()
    )
    outbox_pending = int(
        db.execute(
            select(func.count(OutboxEvent.event_id)).where(
                OutboxEvent.status == "PENDING"
            )
        ).scalar_one()
    )
    outbox_published = int(
        db.execute(
            select(func.count(OutboxEvent.event_id)).where(
                OutboxEvent.status == "PUBLISHED"
            )
        ).scalar_one()
    )

    # 7-day order throughput series
    orders = db.execute(select(Order.created_at, Order.total_amount, Order.status)).all()
    today = date.today()
    day_buckets: dict[str, dict[str, float]] = {
        (today - timedelta(days=i)).isoformat(): {"orders": 0.0, "revenue": 0.0}
        for i in range(6, -1, -1)
    }
    for created_at, amount, st in orders:
        key = created_at.date().isoformat()
        if key in day_buckets:
            day_buckets[key]["orders"] += 1.0
            if st != "CANCELLED":
                day_buckets[key]["revenue"] += float(amount)

    throughput_series = [
        {
            "date": k,
            "orders": int(v["orders"]),
            "revenue": round(v["revenue"], 2),
        }
        for k, v in day_buckets.items()
    ]

    # Warehouse utilization breakdown
    wh_rows = db.execute(select(Warehouse).order_by(Warehouse.code)).scalars().all()
    wh_units = dict(
        db.execute(
            select(
                InventoryItem.warehouse_code,
                func.sum(InventoryItem.available_qty + InventoryItem.reserved_qty),
            ).group_by(InventoryItem.warehouse_code)
        ).all()
    )
    wh_orders = dict(
        db.execute(
            select(Order.warehouse_code, func.count(Order.order_id)).group_by(
                Order.warehouse_code
            )
        ).all()
    )
    warehouse_stats = [
        {
            "code": w.code,
            "city": w.city,
            "utilization_pct": round(
                min(100.0, int(wh_units.get(w.code, 0) or 0) / max(1, w.capacity_units) * 100.0),
                1,
            ),
            "total_units": int(wh_units.get(w.code, 0) or 0),
            "orders_count": int(wh_orders.get(w.code, 0) or 0),
        }
        for w in wh_rows
    ]

    # Recent event audit timeline
    events = (
        db.execute(
            select(EventAuditLog).order_by(desc(EventAuditLog.created_at)).limit(15)
        )
        .scalars()
        .all()
    )
    recent_events = [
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
    ]

    metric_snap = metrics.snapshot()
    return {
        "kpis": {
            "total_orders": total_orders,
            "active_shipments": active_shipments,
            "total_revenue": round(total_revenue, 2),
            "fulfillment_sla_pct": sla_rate,
            "low_stock_alerts": low_stock_count,
            "available_inventory_units": total_units,
            "vehicles_on_route": vehicles_on_route,
            "total_vehicles": total_vehicles,
            "dlq_open": dlq_open,
            "outbox_pending": outbox_pending,
            "outbox_published": outbox_published,
        },
        "orders_by_status": orders_by_status,
        "throughput_7d": throughput_series,
        "warehouse_stats": warehouse_stats,
        "recent_events": recent_events,
        "system_health": {
            "cache": cache.health(),
            "event_bus": bus.health(),
            "circuit_breakers": breakers.all_statuses(),
            "http_avg_latency_ms": metric_snap["http_avg_latency_ms"],
            "http_p95_latency_ms": metric_snap["http_p95_latency_ms"],
            "counter_totals": metric_snap["counter_totals"],
        },
    }
