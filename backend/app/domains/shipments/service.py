"""Shipment creation, GPS waypoint interpolation, real-time tracking & telemetry simulation."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.metrics import metrics
from app.core.reliability import breakers, chaos
from app.db.models import Order, Shipment, ShipmentCheckpoint, Vehicle
from app.domains.orders.service import transition_order_status
from app.domains.routing.optimizer import shortest_hub_path
from app.infra.outbox import enqueue_outbox_event
from app.schemas import CheckpointCreate


class ExternalCarrierError(RuntimeError):
    pass


def serialize_shipment(s: Shipment) -> dict[str, object]:
    waypoints = json.loads(s.route_waypoints_json or "[]")
    return {
        "shipment_id": s.shipment_id,
        "order_id": s.order_id,
        "vehicle_code": s.vehicle_code,
        "origin_hub_code": s.origin_hub_code,
        "destination_hub_code": s.destination_hub_code,
        "status": s.status,
        "current_lat": round(s.current_lat, 4),
        "current_lng": round(s.current_lng, 4),
        "progress_pct": round(s.progress_pct, 1),
        "total_distance_km": round(s.total_distance_km, 1),
        "remaining_distance_km": round(s.remaining_distance_km, 1),
        "estimated_co2_kg": round(s.estimated_co2_kg, 2),
        "waypoints": waypoints,
        "dispatched_at": s.dispatched_at.isoformat() if s.dispatched_at else None,
        "eta_at": s.eta_at.isoformat() if s.eta_at else None,
        "delivered_at": s.delivered_at.isoformat() if s.delivered_at else None,
        "created_at": s.created_at.isoformat(),
        "updated_at": s.updated_at.isoformat(),
        "checkpoints": [
            {
                "id": cp.id,
                "status": cp.status,
                "hub_code": cp.hub_code,
                "location_name": cp.location_name,
                "lat": round(cp.lat, 4),
                "lng": round(cp.lng, 4),
                "note": cp.note,
                "recorded_at": cp.recorded_at.isoformat(),
            }
            for cp in s.checkpoints
        ],
    }


def _interpolate_along_waypoints(
    waypoints: list[dict[str, object]], progress_pct: float
) -> tuple[float, float, str]:
    if not waypoints:
        return 19.0760, 72.8777, "Unknown"
    if len(waypoints) == 1 or progress_pct <= 0:
        w = waypoints[0]
        return float(w["lat"]), float(w["lng"]), str(w["name"])
    if progress_pct >= 100:
        w = waypoints[-1]
        return float(w["lat"]), float(w["lng"]), str(w["name"])

    frac = progress_pct / 100.0
    seg_count = len(waypoints) - 1
    scaled = frac * seg_count
    idx = min(seg_count - 1, int(scaled))
    local_t = scaled - idx
    a = waypoints[idx]
    b = waypoints[idx + 1]
    lat = float(a["lat"]) + (float(b["lat"]) - float(a["lat"])) * local_t
    lng = float(a["lng"]) + (float(b["lng"]) - float(a["lng"])) * local_t
    label = f"En route {a['code']} -> {b['code']}"
    return lat, lng, label


def create_shipment_for_order(db: Session, order: Order) -> dict[str, object]:
    """Allocate vehicle, compute optimal corridor path, and guard external carrier booking."""
    existing = db.execute(
        select(Shipment).where(Shipment.order_id == order.order_id)
    ).scalar_one_or_none()
    if existing is not None:
        return serialize_shipment(existing)

    # Protect external carrier API booking behind circuit breaker + chaos fault injection
    carrier_breaker = breakers.get("carrier_gateway")

    def _book_carrier() -> str:
        if chaos.should_fail_carrier():
            raise ExternalCarrierError(
                "Carrier gateway HTTP 503: upstream booking service unavailable"
            )
        return f"AWB-{uuid.uuid4().hex[:10].upper()}"

    carrier_breaker.call_sync(_book_carrier)

    route = shortest_hub_path(
        origin_code=order.warehouse_code,
        destination_code=order.destination_hub_code,
        priority=order.priority,
    )
    waypoints = route["waypoints"]
    assert isinstance(waypoints, list)
    origin_wp = waypoints[0]

    # Pick available vehicle (prefer home warehouse)
    vehicle = db.execute(
        select(Vehicle)
        .where(
            Vehicle.home_warehouse_code == order.warehouse_code,
            Vehicle.status == "AVAILABLE",
        )
        .limit(1)
    ).scalar_one_or_none()
    if vehicle is None:
        vehicle = db.execute(
            select(Vehicle).where(Vehicle.status == "AVAILABLE").limit(1)
        ).scalar_one_or_none()
    if vehicle is None:
        vehicle = db.execute(select(Vehicle).limit(1)).scalar_one()

    now = datetime.now(timezone.utc)
    eta_hours = float(route["estimated_hours"])
    shipment_id = f"SHP-{uuid.uuid4().hex[:8].upper()}"
    shipment = Shipment(
        shipment_id=shipment_id,
        order_id=order.order_id,
        vehicle_code=vehicle.vehicle_code,
        origin_hub_code=order.warehouse_code,
        destination_hub_code=order.destination_hub_code,
        status="DISPATCHED",
        current_lat=float(origin_wp["lat"]),
        current_lng=float(origin_wp["lng"]),
        progress_pct=4.0,
        total_distance_km=float(route["total_distance_km"]),
        remaining_distance_km=float(route["total_distance_km"]),
        estimated_co2_kg=float(route["estimated_co2_kg"]),
        route_waypoints_json=json.dumps(waypoints),
        dispatched_at=now,
        eta_at=now + timedelta(hours=max(1.0, eta_hours)),
    )
    db.add(shipment)
    db.flush()

    db.add(
        ShipmentCheckpoint(
            shipment_id=shipment_id,
            status="DISPATCHED",
            hub_code=str(origin_wp["code"]),
            location_name=str(origin_wp["name"]),
            lat=float(origin_wp["lat"]),
            lng=float(origin_wp["lng"]),
            note=f"Auto-dispatched via {vehicle.vehicle_code} ({order.priority} corridor)",
            recorded_at=now,
        )
    )
    vehicle.status = "ON_ROUTE"
    transition_order_status(db, order, "CONFIRMED")

    enqueue_outbox_event(
        db,
        topic="shipments.events",
        event_type="SHIPMENT_CREATED",
        aggregate_type="shipment",
        aggregate_id=shipment_id,
        payload={
            "shipment_id": shipment_id,
            "order_id": order.order_id,
            "vehicle_code": vehicle.vehicle_code,
            "origin": order.warehouse_code,
            "destination": order.destination_hub_code,
            "total_distance_km": shipment.total_distance_km,
        },
    )
    db.flush()
    return serialize_shipment(shipment)


def list_shipments(db: Session, status: str | None = None) -> list[dict[str, object]]:
    stmt = select(Shipment).order_by(desc(Shipment.updated_at))
    if status:
        stmt = stmt.where(Shipment.status == status)
    rows = db.execute(stmt).scalars().all()
    active_count = sum(
        1 for s in rows if s.status in {"DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELAYED"}
    )
    metrics.set_gauge("active_shipments_gauge", float(active_count))
    return [serialize_shipment(s) for s in rows]


def record_checkpoint(
    db: Session, shipment_id: str, req: CheckpointCreate
) -> dict[str, object]:
    shipment = db.get(Shipment, shipment_id)
    if shipment is None:
        raise LookupError(f"Shipment {shipment_id} not found")
    now = datetime.now(timezone.utc)
    shipment.status = req.status
    shipment.current_lat = req.lat
    shipment.current_lng = req.lng
    shipment.progress_pct = req.progress_pct
    shipment.remaining_distance_km = round(
        shipment.total_distance_km * max(0.0, 1.0 - req.progress_pct / 100.0), 1
    )
    shipment.updated_at = now

    db.add(
        ShipmentCheckpoint(
            shipment_id=shipment_id,
            status=req.status,
            hub_code=req.hub_code,
            location_name=req.location_name,
            lat=req.lat,
            lng=req.lng,
            note=req.note,
            recorded_at=now,
        )
    )

    order = db.get(Order, shipment.order_id)
    if req.status in {"IN_TRANSIT", "OUT_FOR_DELIVERY"} and order and order.status == "CONFIRMED":
        transition_order_status(db, order, "IN_TRANSIT")
    elif req.status == "DELIVERED":
        shipment.delivered_at = now
        shipment.remaining_distance_km = 0.0
        shipment.progress_pct = 100.0
        if order and order.status in {"CONFIRMED", "IN_TRANSIT"}:
            if order.status == "CONFIRMED":
                transition_order_status(db, order, "IN_TRANSIT")
            transition_order_status(db, order, "DELIVERED")
        vehicle = db.get(Vehicle, shipment.vehicle_code)
        if vehicle is not None:
            vehicle.status = "AVAILABLE"
        enqueue_outbox_event(
            db,
            topic="shipments.events",
            event_type="SHIPMENT_DELIVERED",
            aggregate_type="shipment",
            aggregate_id=shipment_id,
            payload={"shipment_id": shipment_id, "order_id": shipment.order_id},
        )

    db.commit()
    db.refresh(shipment)
    return serialize_shipment(shipment)


def advance_active_shipments(
    db: Session, step_pct: float = 8.0
) -> list[dict[str, object]]:
    """Advance live GPS telemetry for all active shipments along their corridors."""
    active = db.execute(
        select(Shipment).where(
            Shipment.status.in_(["DISPATCHED", "IN_TRANSIT", "OUT_FOR_DELIVERY"])
        )
    ).scalars().all()
    updates: list[dict[str, object]] = []
    now = datetime.now(timezone.utc)

    for s in active:
        waypoints = json.loads(s.route_waypoints_json or "[]")
        new_pct = min(100.0, s.progress_pct + step_pct)
        lat, lng, label = _interpolate_along_waypoints(waypoints, new_pct)

        if new_pct >= 100.0:
            new_status = "DELIVERED"
        elif new_pct >= 85.0:
            new_status = "OUT_FOR_DELIVERY"
        else:
            new_status = "IN_TRANSIT"

        s.progress_pct = new_pct
        s.current_lat = lat
        s.current_lng = lng
        s.status = new_status
        s.remaining_distance_km = round(
            s.total_distance_km * max(0.0, 1.0 - new_pct / 100.0), 1
        )
        s.updated_at = now

        vehicle = db.get(Vehicle, s.vehicle_code)
        if vehicle is not None:
            vehicle.current_lat = lat
            vehicle.current_lng = lng

        order = db.get(Order, s.order_id)
        if new_status in {"IN_TRANSIT", "OUT_FOR_DELIVERY"} and order and order.status == "CONFIRMED":
            transition_order_status(db, order, "IN_TRANSIT")
        elif new_status == "DELIVERED":
            s.delivered_at = now
            if order and order.status in {"CONFIRMED", "IN_TRANSIT"}:
                if order.status == "CONFIRMED":
                    transition_order_status(db, order, "IN_TRANSIT")
                transition_order_status(db, order, "DELIVERED")
            if vehicle is not None:
                vehicle.status = "AVAILABLE"
            db.add(
                ShipmentCheckpoint(
                    shipment_id=s.shipment_id,
                    status="DELIVERED",
                    hub_code=s.destination_hub_code,
                    location_name=label,
                    lat=lat,
                    lng=lng,
                    note="Proof of delivery confirmed via automated telemetry.",
                    recorded_at=now,
                )
            )
            enqueue_outbox_event(
                db,
                topic="shipments.events",
                event_type="SHIPMENT_DELIVERED",
                aggregate_type="shipment",
                aggregate_id=s.shipment_id,
                payload={"shipment_id": s.shipment_id, "order_id": s.order_id},
            )
        else:
            # Update ETA proportionally
            rem_hours = s.remaining_distance_km / 62.0
            s.eta_at = now + timedelta(hours=max(0.25, rem_hours))

        updates.append(
            {
                "shipment_id": s.shipment_id,
                "order_id": s.order_id,
                "status": s.status,
                "lat": round(lat, 4),
                "lng": round(lng, 4),
                "progress_pct": round(new_pct, 1),
                "remaining_distance_km": s.remaining_distance_km,
                "location_label": label,
            }
        )

    if updates:
        db.commit()
    return updates
