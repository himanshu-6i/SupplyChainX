"""Pydantic v2 request and response DTOs for SupplyChainX API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class OrderItemCreate(BaseModel):
    sku_code: str = Field(..., min_length=2, max_length=32)
    qty: int = Field(..., ge=1, le=500)


class OrderCreate(BaseModel):
    customer_name: str = Field(..., min_length=2, max_length=120)
    customer_email: str = Field(..., min_length=5, max_length=160)
    warehouse_code: str = Field(..., min_length=2, max_length=24)
    destination_hub_code: str = Field(..., min_length=2, max_length=24)
    priority: Literal["STANDARD", "EXPRESS", "PRIME"] = "STANDARD"
    items: list[OrderItemCreate] = Field(..., min_length=1, max_length=20)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sku_code: str
    qty: int
    unit_price: float


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    order_id: str
    customer_name: str
    customer_email: str
    warehouse_code: str
    destination_city: str
    destination_hub_code: str
    destination_lat: float
    destination_lng: float
    priority: str
    status: str
    total_amount: float
    idempotency_key: str | None = None
    failure_reason: str | None = None
    version: int
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemOut] = []


class InventoryRestockRequest(BaseModel):
    warehouse_code: str
    sku_code: str
    qty: int = Field(..., ge=1, le=50000)


class InventoryReserveRequest(BaseModel):
    order_id: str
    warehouse_code: str
    sku_code: str
    qty: int = Field(..., ge=1, le=5000)


class CheckpointCreate(BaseModel):
    status: Literal[
        "DISPATCHED",
        "IN_TRANSIT",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
        "DELAYED",
    ]
    location_name: str = Field(..., min_length=2, max_length=120)
    hub_code: str | None = None
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    progress_pct: float = Field(..., ge=0, le=100)
    note: str = ""


class HubRouteRequest(BaseModel):
    origin_hub_code: str = "WH-BOM"
    destination_hub_code: str = "WH-DEL"
    priority: Literal["STANDARD", "EXPRESS", "PRIME"] = "STANDARD"


class MultiStopInput(BaseModel):
    stop_id: str
    label: str
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    demand_units: int = Field(default=5, ge=1, le=1000)


class MultiStopOptimizeRequest(BaseModel):
    depot_hub_code: str = "WH-BOM"
    vehicle_capacity: int = Field(default=100, ge=1, le=5000)
    return_to_depot: bool = True
    stops: list[MultiStopInput] = Field(..., min_length=1, max_length=25)


class ChaosUpdateRequest(BaseModel):
    carrier_api_fail_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    consumer_fail_next_count: int | None = Field(default=None, ge=0, le=50)
    force_inventory_shortage: bool | None = None


class SKUCreateRequest(BaseModel):
    sku_code: str = Field(..., min_length=3, max_length=32)
    name: str = Field(..., min_length=2, max_length=140)
    category: str = Field(..., min_length=2, max_length=64)
    unit_price: float = Field(..., gt=0, le=10_000_000)
    unit_weight_kg: float = Field(default=1.0, gt=0, le=1000)
    lead_time_days: int = Field(default=5, ge=1, le=60)
    reorder_threshold: int = Field(default=40, ge=1, le=10_000)
    initial_stock: int = Field(default=100, ge=0, le=50_000)


class ConcurrencyDemoRequest(BaseModel):
    total_buyers: int = Field(default=10, ge=2, le=25)
    available_stock: int = Field(default=5, ge=1, le=20)
    qty_per_buyer: int = Field(default=1, ge=1, le=5)


class SimulatorUpdateRequest(BaseModel):
    enabled: bool | None = None
    interval_seconds: float | None = Field(default=None, ge=1.0, le=60.0)
    step_pct: float | None = Field(default=None, ge=0.5, le=25.0)


class PaginatedResponse(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int
