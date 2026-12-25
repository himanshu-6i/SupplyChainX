"""Real-time shipment tracking, fleet listing, checkpoints, and telemetry simulation API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import SKU, Shipment, Vehicle
from app.db.session import get_db
from app.domains.orders.service import create_order
from app.domains.shipments.service import (
    advance_active_shipments,
    list_shipments,
    record_checkpoint,
    serialize_shipment,
)
from app.infra.simulator import simulator_ctrl
from app.infra.ws_manager import ws_manager
from app.schemas import CheckpointCreate, OrderCreate, OrderItemCreate, SimulatorUpdateRequest

router = APIRouter(prefix="/shipments", tags=["shipments"])


@router.get("")
def get_shipments(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    return list_shipments(db, status=status_filter)


@router.get("/vehicles")
def get_vehicles(db: Session = Depends(get_db)) -> list[dict[str, object]]:
    rows = db.execute(select(Vehicle).order_by(Vehicle.vehicle_code)).scalars().all()
    return [
        {
            "vehicle_code": v.vehicle_code,
            "driver_name": v.driver_name,
            "vehicle_type": v.vehicle_type,
            "capacity_units": v.capacity_units,
            "home_warehouse_code": v.home_warehouse_code,
            "current_lat": round(v.current_lat, 4),
            "current_lng": round(v.current_lng, 4),
            "status": v.status,
        }
        for v in rows
    ]


@router.get("/simulator")
def get_simulator() -> dict[str, object]:
    return simulator_ctrl.snapshot()


@router.put("/simulator")
def update_simulator(req: SimulatorUpdateRequest) -> dict[str, object]:
    return simulator_ctrl.update(
        enabled=req.enabled,
        interval_seconds=req.interval_seconds,
        step_pct=req.step_pct,
    )


@router.post("/spawn-demo")
async def spawn_demo_wave(
    count: int = Query(default=3, ge=1, le=5),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Create fresh real orders that flow through Outbox -> OCC -> Dijkstra -> Shipment."""
    corridors = [
        ("WH-BOM", "WH-DEL", "PRIME", "Aarav Mehta", "aarav@novaretail.in"),
        ("WH-DEL", "WH-CCU", "EXPRESS", "Diya Verma", "diya@quickmart.in"),
        ("WH-BLR", "HUB-MAA", "PRIME", "Karthik Nair", "karthik@medexpress.in"),
        ("WH-HYD", "HUB-PNQ", "STANDARD", "Ananya Iyer", "ananya@freshbox.in"),
        ("WH-CCU", "WH-BOM", "EXPRESS", "Riya Sen", "riya@eastcommerce.in"),
    ]
    skus = db.execute(select(SKU).order_by(SKU.sku_code)).scalars().all()
    if not skus:
        raise HTTPException(status_code=400, detail="No SKUs found in catalog")

    created_ids: list[str] = []
    for idx in range(count):
        orig, dest, prio, cname, cemail = corridors[idx % len(corridors)]
        sku = skus[(idx + 4) % len(skus)]  # pick well-stocked SKUs
        body, _ = create_order(
            db,
            OrderCreate(
                customer_name=cname,
                customer_email=cemail,
                warehouse_code=orig,
                destination_hub_code=dest,
                priority=prio,  # type: ignore[arg-type]
                items=[OrderItemCreate(sku_code=sku.sku_code, qty=1)],
            ),
        )
        created_ids.append(str(body["order_id"]))

    await ws_manager.broadcast("order_updated", {"spawned": created_ids})
    return {
        "spawned_count": len(created_ids),
        "order_ids": created_ids,
        "message": "Orders queued in Outbox; Saga relay will reserve stock and dispatch live shipments momentarily.",
    }


@router.get("/{shipment_id}")
def get_shipment(shipment_id: str, db: Session = Depends(get_db)) -> dict[str, object]:
    shipment = db.get(Shipment, shipment_id)
    if shipment is None:
        raise HTTPException(status_code=404, detail=f"Shipment '{shipment_id}' not found")
    return serialize_shipment(shipment)


@router.post("/{shipment_id}/checkpoints")
async def post_checkpoint(
    shipment_id: str,
    req: CheckpointCreate,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        updated = record_checkpoint(db, shipment_id, req)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await ws_manager.broadcast("shipment_updated", updated)
    return updated


@router.post("/simulate-tick")
async def simulate_tick(
    step_pct: float = Query(default=10.0, ge=1.0, le=50.0),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    updates = advance_active_shipments(db, step_pct=step_pct)
    if updates:
        await ws_manager.broadcast("telemetry_batch", {"shipments": updates})
    return {"updated_count": len(updates), "shipments": updates}
