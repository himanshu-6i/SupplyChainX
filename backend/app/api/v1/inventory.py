"""Inventory, warehouse, SKU catalog, and optimistic locking endpoints."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_cache
from app.db import session as db_session
from app.db.models import SKU, InventoryItem, InventoryReservation, Order, Warehouse
from app.db.session import get_db
from app.domains.inventory.service import (
    INVENTORY_CACHE_PREFIX,
    ConcurrencyConflictError,
    InsufficientStockError,
    list_inventory,
    list_warehouses,
    reserve_single_sku_optimistic,
    restock_inventory,
)
from app.infra.cache import CachePort
from app.schemas import (
    ConcurrencyDemoRequest,
    InventoryReserveRequest,
    InventoryRestockRequest,
    SKUCreateRequest,
)

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.get("/warehouses")
def get_warehouses(db: Session = Depends(get_db)) -> list[dict[str, object]]:
    return list_warehouses(db)


@router.get("/skus")
def get_skus(db: Session = Depends(get_db)) -> list[dict[str, object]]:
    rows = db.execute(select(SKU).order_by(SKU.sku_code)).scalars().all()
    return [
        {
            "sku_code": s.sku_code,
            "name": s.name,
            "category": s.category,
            "unit_price": s.unit_price,
            "unit_weight_kg": s.unit_weight_kg,
            "lead_time_days": s.lead_time_days,
            "reorder_threshold": s.reorder_threshold,
        }
        for s in rows
    ]


@router.post("/skus", status_code=status.HTTP_201_CREATED)
def create_sku(
    req: SKUCreateRequest,
    db: Session = Depends(get_db),
    cache: CachePort = Depends(get_cache),
) -> dict[str, object]:
    sku_code = req.sku_code.strip().upper()
    if db.get(SKU, sku_code) is not None:
        raise HTTPException(status_code=409, detail=f"SKU '{sku_code}' already exists")
    sku = SKU(
        sku_code=sku_code,
        name=req.name.strip(),
        category=req.category.strip(),
        unit_price=req.unit_price,
        unit_weight_kg=req.unit_weight_kg,
        lead_time_days=req.lead_time_days,
        reorder_threshold=req.reorder_threshold,
    )
    db.add(sku)
    db.flush()
    warehouses = db.execute(select(Warehouse)).scalars().all()
    for wh in warehouses:
        db.add(
            InventoryItem(
                warehouse_code=wh.code,
                sku_code=sku_code,
                available_qty=req.initial_stock,
                reserved_qty=0,
                version=1,
            )
        )
    db.commit()
    cache.delete_prefix(INVENTORY_CACHE_PREFIX)
    return {
        "sku_code": sku.sku_code,
        "name": sku.name,
        "category": sku.category,
        "unit_price": sku.unit_price,
        "warehouses_stocked": len(warehouses),
        "initial_stock_each": req.initial_stock,
    }


@router.post("/concurrency-demo")
def run_concurrency_demo(req: ConcurrencyDemoRequest) -> dict[str, object]:
    """Run a real multi-threaded flash-sale race proving zero overselling via OCC."""
    import uuid
    from app.core.metrics import metrics
    from app.core.reliability import chaos

    if chaos.force_inventory_shortage:
        raise HTTPException(
            status_code=409,
            detail="Disable 'Force Inventory Shortage' in Chaos Console before running the OCC race lab.",
        )

    run_id = uuid.uuid4().hex[:6].upper()
    sku_code = f"SKU-RACE-{run_id}"
    wh_code = "WH-BOM"

    before_conflicts = sum(
        v
        for series in metrics._counters.get("inventory_reservation_conflicts_total", {}).values()
        for v in ([series] if isinstance(series, (int, float)) else [])
    )

    with db_session.SessionLocal() as db:
        db.add(
            SKU(
                sku_code=sku_code,
                name=f"Flash-Sale Sandbox Item ({run_id})",
                category="OCC Lab",
                unit_price=1999.0,
                unit_weight_kg=0.5,
                lead_time_days=3,
                reorder_threshold=2,
            )
        )
        db.flush()
        db.add(
            InventoryItem(
                warehouse_code=wh_code,
                sku_code=sku_code,
                available_qty=req.available_stock,
                reserved_qty=0,
                version=1,
            )
        )
        order_ids = [f"ORD-LAB-{run_id}-{i:02d}" for i in range(req.total_buyers)]
        for oid in order_ids:
            db.add(
                Order(
                    order_id=oid,
                    customer_name="Flash Buyer",
                    customer_email="buyer@occlab.in",
                    warehouse_code=wh_code,
                    destination_city="Mumbai",
                    destination_hub_code="WH-BOM",
                    destination_lat=19.0760,
                    destination_lng=72.8777,
                    priority="PRIME",
                    status="PENDING",
                    total_amount=1999.0 * req.qty_per_buyer,
                )
            )
        db.commit()

    def _attempt(oid: str) -> dict[str, object]:
        with db_session.SessionLocal() as tdb:
            try:
                res = reserve_single_sku_optimistic(
                    tdb, oid, wh_code, sku_code, req.qty_per_buyer, max_attempts=12
                )
                tdb.commit()
                return {"order_id": oid, "outcome": "RESERVED", "reservation_id": res.reservation_id}
            except (InsufficientStockError, ConcurrencyConflictError) as exc:
                tdb.rollback()
                return {"order_id": oid, "outcome": "REJECTED", "reason": type(exc).__name__}

    with ThreadPoolExecutor(max_workers=req.total_buyers) as pool:
        results = list(pool.map(_attempt, order_ids))

    with db_session.SessionLocal() as db:
        final_inv = db.execute(
            select(InventoryItem).where(
                InventoryItem.warehouse_code == wh_code,
                InventoryItem.sku_code == sku_code,
            )
        ).scalar_one()
        final_avail = final_inv.available_qty
        final_reserved = final_inv.reserved_qty
        final_ver = final_inv.version
        # Clean up synthetic lab records so production catalog stays tidy
        for oid in order_ids:
            o = db.get(Order, oid)
            if o is not None:
                db.delete(o)
        db.delete(final_inv)
        sku = db.get(SKU, sku_code)
        if sku is not None:
            db.delete(sku)
        db.commit()

    after_conflicts = sum(
        v
        for series in metrics._counters.get("inventory_reservation_conflicts_total", {}).values()
        for v in ([series] if isinstance(series, (int, float)) else [])
    )

    won = sum(1 for r in results if r["outcome"] == "RESERVED")
    expected_winners = min(req.total_buyers, req.available_stock // req.qty_per_buyer)
    oversold = max(0, (won * req.qty_per_buyer) - req.available_stock)

    return {
        "run_id": run_id,
        "total_buyers": req.total_buyers,
        "initial_available": req.available_stock,
        "qty_per_buyer": req.qty_per_buyer,
        "expected_winners": expected_winners,
        "winners": won,
        "rejected": req.total_buyers - won,
        "oversold_units": oversold,
        "final_available_qty": final_avail,
        "final_reserved_qty": final_reserved,
        "final_version": final_ver,
        "occ_retries_detected": int(max(0, after_conflicts - before_conflicts)),
        "invariant_held": oversold == 0 and final_avail >= 0 and won == expected_winners,
        "attempts": results,
    }


@router.get("")
def get_inventory(
    warehouse_code: str | None = Query(default=None),
    sku_code: str | None = Query(default=None),
    low_stock_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    cache: CachePort = Depends(get_cache),
) -> list[dict[str, object]]:
    return list_inventory(
        db,
        cache=cache,
        warehouse_code=warehouse_code,
        sku_code=sku_code,
        low_stock_only=low_stock_only,
    )


@router.post("/restock")
def post_restock(
    req: InventoryRestockRequest,
    db: Session = Depends(get_db),
    cache: CachePort = Depends(get_cache),
) -> dict[str, object]:
    try:
        return restock_inventory(db, cache, req.warehouse_code, req.sku_code, req.qty)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reserve")
def post_reserve(
    req: InventoryReserveRequest,
    db: Session = Depends(get_db),
    cache: CachePort = Depends(get_cache),
) -> dict[str, object]:
    try:
        res = reserve_single_sku_optimistic(
            db, req.order_id, req.warehouse_code, req.sku_code, req.qty
        )
        db.commit()
        cache.delete_prefix(INVENTORY_CACHE_PREFIX)
        return {
            "reservation_id": res.reservation_id,
            "order_id": res.order_id,
            "warehouse_code": res.warehouse_code,
            "sku_code": res.sku_code,
            "qty": res.qty,
            "status": res.status,
        }
    except InsufficientStockError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ConcurrencyConflictError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/reservations")
def get_reservations(
    order_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    stmt = select(InventoryReservation).order_by(InventoryReservation.created_at.desc()).limit(100)
    if order_id:
        stmt = stmt.where(InventoryReservation.order_id == order_id)
    rows = db.execute(stmt).scalars().all()
    return [
        {
            "reservation_id": r.reservation_id,
            "order_id": r.order_id,
            "warehouse_code": r.warehouse_code,
            "sku_code": r.sku_code,
            "qty": r.qty,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
