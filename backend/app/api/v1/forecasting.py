"""Demand forecasting & inventory reorder recommendation API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_cache
from app.db.models import SKU, DemandHistory, InventoryItem
from app.db.session import get_db
from app.domains.forecasting.forecaster import forecast_demand
from app.infra.cache import CachePort

router = APIRouter(prefix="/forecasting", tags=["forecasting"])


@router.get("/overview")
def get_forecast_overview(
    horizon_days: int = Query(default=14, ge=7, le=30),
    db: Session = Depends(get_db),
    cache: CachePort = Depends(get_cache),
) -> list[dict[str, object]]:
    cache_key = f"forecast:overview:{horizon_days}"
    cached = cache.get_json(cache_key, namespace="forecasting")
    if cached is not None:
        return cached

    skus = db.execute(select(SKU).order_by(SKU.sku_code)).scalars().all()
    results: list[dict[str, object]] = []
    for sku in skus:
        daily = db.execute(
            select(DemandHistory.day, func.sum(DemandHistory.units_sold))
            .where(DemandHistory.sku_code == sku.sku_code)
            .group_by(DemandHistory.day)
            .order_by(DemandHistory.day.asc())
        ).all()
        if not daily:
            continue
        available = db.execute(
            select(func.coalesce(func.sum(InventoryItem.available_qty), 0)).where(
                InventoryItem.sku_code == sku.sku_code
            )
        ).scalar_one()

        fc = forecast_demand(
            history_dates=[r[0] for r in daily],
            history_values=[float(r[1]) for r in daily],
            current_available=int(available),
            horizon_days=horizon_days,
            lead_time_days=sku.lead_time_days,
        )
        results.append(
            {
                "sku_code": sku.sku_code,
                "sku_name": sku.name,
                "category": sku.category,
                "stockout_risk": fc["stockout_risk"],
                "current_available": fc["current_available"],
                "avg_daily_forecast": fc["avg_daily_forecast"],
                "total_horizon_demand": fc["total_horizon_demand"],
                "reorder_point": fc["reorder_point"],
                "safety_stock": fc["safety_stock"],
                "recommended_order_qty": fc["recommended_order_qty"],
                "days_of_supply": fc["days_of_supply"],
                "backtest_mape_pct": fc["backtest_mape_pct"],
            }
        )

    risk_order = {"CRITICAL": 0, "WARNING": 1, "HEALTHY": 2}
    results.sort(key=lambda r: (risk_order.get(str(r["stockout_risk"]), 3), float(r["days_of_supply"])))
    cache.set_json(cache_key, results, ttl_seconds=60, namespace="forecasting")
    return results


@router.get("/sku/{sku_code}")
def get_sku_forecast(
    sku_code: str,
    warehouse_code: str | None = Query(default=None),
    horizon_days: int = Query(default=14, ge=7, le=45),
    service_level: float = Query(default=0.95, ge=0.90, le=0.99),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    sku = db.get(SKU, sku_code)
    if sku is None:
        raise HTTPException(status_code=404, detail=f"SKU '{sku_code}' not found")

    stmt = (
        select(DemandHistory.day, func.sum(DemandHistory.units_sold))
        .where(DemandHistory.sku_code == sku_code)
        .group_by(DemandHistory.day)
        .order_by(DemandHistory.day.asc())
    )
    inv_stmt = select(func.coalesce(func.sum(InventoryItem.available_qty), 0)).where(
        InventoryItem.sku_code == sku_code
    )
    if warehouse_code:
        stmt = stmt.where(DemandHistory.warehouse_code == warehouse_code)
        inv_stmt = inv_stmt.where(InventoryItem.warehouse_code == warehouse_code)

    daily = db.execute(stmt).all()
    if not daily:
        raise HTTPException(
            status_code=404,
            detail=f"No demand history found for {sku_code}"
            + (f" at {warehouse_code}" if warehouse_code else ""),
        )

    available = int(db.execute(inv_stmt).scalar_one())
    payload = forecast_demand(
        history_dates=[r[0] for r in daily],
        history_values=[float(r[1]) for r in daily],
        current_available=available,
        horizon_days=horizon_days,
        lead_time_days=sku.lead_time_days,
        service_level=service_level,
    )
    return {
        "sku_code": sku.sku_code,
        "sku_name": sku.name,
        "category": sku.category,
        "warehouse_code": warehouse_code or "ALL",
        **payload,
    }
