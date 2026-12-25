"""Rich, deterministic seed data so SupplyChainX looks alive from first launch."""

from __future__ import annotations

import json
import math
import random
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.metrics import metrics
from app.db.models import (
    SKU,
    DeadLetterEvent,
    DemandHistory,
    EventAuditLog,
    InventoryItem,
    Order,
    OrderItem,
    OutboxEvent,
    Shipment,
    ShipmentCheckpoint,
    Vehicle,
    Warehouse,
)
from app.domains.routing.optimizer import DEFAULT_HUBS, shortest_hub_path

WAREHOUSE_SEED = [
    ("WH-BOM", "Mumbai Fulfillment Hub", "Mumbai", "Maharashtra", 19.0760, 72.8777, 14000),
    ("WH-DEL", "Delhi NCR Mega Hub", "New Delhi", "Delhi", 28.7041, 77.1025, 16000),
    ("WH-BLR", "Bengaluru South Hub", "Bengaluru", "Karnataka", 12.9716, 77.5946, 13000),
    ("WH-HYD", "Hyderabad Central Hub", "Hyderabad", "Telangana", 17.3850, 78.4867, 11000),
    ("WH-CCU", "Kolkata East Hub", "Kolkata", "West Bengal", 22.5726, 88.3639, 10000),
]

SKU_SEED = [
    ("SKU-ELC-101", "Smart Barcode Scanner Pro", "Electronics", 4299.0, 0.8, 5, 45),
    ("SKU-ELC-102", "Industrial Thermal Printer", "Electronics", 8990.0, 2.4, 7, 30),
    ("SKU-ELC-103", "RFID Pallet Sensor Pack", "Electronics", 3150.0, 0.5, 6, 55),
    ("SKU-ELC-104", "Cold-Chain Temp Logger", "Electronics", 2499.0, 0.3, 4, 50),
    ("SKU-PKG-201", "Corrugated Heavy Box (50pk)", "Packaging", 1650.0, 6.2, 3, 120),
    ("SKU-PKG-202", "Tamper-Evident Courier Bag", "Packaging", 890.0, 1.5, 3, 150),
    ("SKU-PKG-203", "Insulated Gel Cooler Tote", "Packaging", 2100.0, 2.1, 4, 60),
    ("SKU-SAF-301", "Hi-Vis Smart Vest Kit", "Safety", 1299.0, 0.9, 5, 70),
    ("SKU-AUT-401", "EV Fleet Fast-Charger Cable", "Fleet Gear", 5499.0, 3.2, 8, 25),
    ("SKU-AUT-402", "GPS OBD-II Telematics Unit", "Fleet Gear", 3890.0, 0.4, 6, 40),
    ("SKU-WRH-501", "Hydraulic Pallet Jack Wheel", "Warehouse", 2750.0, 4.5, 7, 35),
    ("SKU-WRH-502", "Ergonomic Anti-Fatigue Mat", "Warehouse", 1950.0, 3.8, 4, 45),
]

VEHICLE_SEED = [
    ("TRK-MH-01", "Arjun Kulkarni", "EV Cargo Van", 120, "WH-BOM", 19.0760, 72.8777, "ON_ROUTE"),
    ("TRK-MH-02", "Rohan Deshmukh", "Heavy Container", 300, "WH-BOM", 19.1200, 72.9050, "AVAILABLE"),
    ("TRK-DL-01", "Vikram Singh", "Linehaul Truck", 260, "WH-DEL", 28.7041, 77.1025, "ON_ROUTE"),
    ("TRK-DL-02", "Neha Sharma", "Express Van", 90, "WH-DEL", 28.5900, 77.2100, "ON_ROUTE"),
    ("TRK-KA-01", "Karthik Rao", "EV Cargo Van", 120, "WH-BLR", 12.9716, 77.5946, "ON_ROUTE"),
    ("TRK-TS-01", "Srinivas Reddy", "Linehaul Truck", 240, "WH-HYD", 17.3850, 78.4867, "ON_ROUTE"),
    ("TRK-WB-01", "Anirban Das", "Express Van", 100, "WH-CCU", 22.5726, 88.3639, "AVAILABLE"),
    ("TRK-KA-02", "Priya Nair", "Heavy Container", 280, "WH-BLR", 12.9300, 77.6200, "AVAILABLE"),
]

CUSTOMERS = [
    ("Aarav Mehta", "aarav.mehta@novaretail.in"),
    ("Diya Verma", "diya.verma@quickmart.in"),
    ("Kabir Joshi", "kabir.joshi@bluecart.in"),
    ("Ananya Iyer", "ananya.iyer@medexpress.in"),
    ("Siddharth Patel", "sid.patel@urbanfleet.in"),
    ("Meera Nair", "meera.nair@freshbox.in"),
    ("Ishaan Gupta", "ishaan.gupta@voltmotors.in"),
    ("Riya Banerjee", "riya.b@eastcommerce.in"),
]


def seed_if_empty(db: Session) -> bool:
    existing = db.execute(select(func.count(Warehouse.code))).scalar_one()
    if existing > 0:
        return False

    rng = random.Random(42)
    now = datetime.now(timezone.utc)

    # 1. Warehouses
    for code, name, city, state, lat, lng, cap in WAREHOUSE_SEED:
        db.add(
            Warehouse(
                code=code,
                name=name,
                city=city,
                state=state,
                lat=lat,
                lng=lng,
                capacity_units=cap,
                is_active=True,
            )
        )

    # 2. SKUs
    sku_prices: dict[str, float] = {}
    for code, name, category, price, weight, lead, threshold in SKU_SEED:
        sku_prices[code] = price
        db.add(
            SKU(
                sku_code=code,
                name=name,
                category=category,
                unit_price=price,
                unit_weight_kg=weight,
                lead_time_days=lead,
                reorder_threshold=threshold,
            )
        )

    db.flush()

    # 3. Inventory matrix (with a few realistic low-stock alerts!)
    low_stock_pairs = {
        ("WH-BOM", "SKU-ELC-101"),
        ("WH-DEL", "SKU-AUT-401"),
        ("WH-BLR", "SKU-ELC-104"),
        ("WH-HYD", "SKU-PKG-203"),
        ("WH-CCU", "SKU-ELC-102"),
    }
    for wh_code, *_ in WAREHOUSE_SEED:
        for sku_code, _, _, _, _, _, threshold in SKU_SEED:
            if (wh_code, sku_code) in low_stock_pairs:
                avail = rng.randint(max(6, threshold // 5), max(14, threshold - 12))
                reserved = rng.randint(4, 14)
            else:
                avail = rng.randint(threshold + 35, threshold + 280)
                reserved = rng.randint(0, 22)
            db.add(
                InventoryItem(
                    warehouse_code=wh_code,
                    sku_code=sku_code,
                    available_qty=avail,
                    reserved_qty=reserved,
                    damaged_qty=rng.randint(0, 4),
                    version=1,
                )
            )

    # 4. Vehicles
    for v in VEHICLE_SEED:
        db.add(
            Vehicle(
                vehicle_code=v[0],
                driver_name=v[1],
                vehicle_type=v[2],
                capacity_units=v[3],
                home_warehouse_code=v[4],
                current_lat=v[5],
                current_lng=v[6],
                status=v[7],
            )
        )

    db.flush()

    # 5. 60 days of seasonal + trended demand history per SKU (primary hubs)
    today = date.today()
    for sku_idx, (sku_code, *_rest) in enumerate(SKU_SEED):
        base = 18 + (sku_idx % 5) * 9
        trend_slope = 0.08 + (sku_idx % 4) * 0.04
        for wh_idx, (wh_code, *_) in enumerate(WAREHOUSE_SEED[:3]):
            wh_scale = [1.25, 1.15, 0.95][wh_idx]
            for day_offset in range(60, 0, -1):
                d = today - timedelta(days=day_offset)
                t = 60 - day_offset
                dow = d.weekday()
                # Strong weekly seasonality (peak Fri-Sat, softer Sun)
                seasonal = 1.0 + 0.24 * math.sin(2.0 * math.pi * dow / 7.0)
                noise = rng.uniform(-3.0, 3.5)
                units = max(1, int(round((base + trend_slope * t) * seasonal * wh_scale + noise)))
                db.add(
                    DemandHistory(
                        sku_code=sku_code,
                        warehouse_code=wh_code,
                        day=d,
                        units_sold=units,
                    )
                )

    # 6. Historical & Live Orders + Active Shipments
    active_routes = [
        ("WH-BOM", "WH-DEL", "TRK-MH-01", "IN_TRANSIT", 38.0, "PRIME"),
        ("WH-DEL", "WH-CCU", "TRK-DL-01", "IN_TRANSIT", 52.0, "EXPRESS"),
        ("WH-BLR", "WH-HYD", "TRK-KA-01", "OUT_FOR_DELIVERY", 86.0, "PRIME"),
        ("WH-HYD", "HUB-MAA", "TRK-TS-01", "IN_TRANSIT", 28.0, "STANDARD"),
        ("WH-DEL", "HUB-AMD", "TRK-DL-02", "DISPATCHED", 14.0, "EXPRESS"),
    ]

    for i, (orig, dest, vcode, s_status, pct, prio) in enumerate(active_routes, start=1):
        cust_name, cust_email = CUSTOMERS[(i - 1) % len(CUSTOMERS)]
        dest_hub = DEFAULT_HUBS[dest]
        order_id = f"ORD-LIVE{i:04d}"
        sku_pick = SKU_SEED[(i * 2) % len(SKU_SEED)][0]
        qty = rng.randint(2, 8)
        total = round(sku_prices[sku_pick] * qty, 2)
        created_at = now - timedelta(hours=rng.randint(3, 18))

        order_status = "IN_TRANSIT" if s_status in {"IN_TRANSIT", "OUT_FOR_DELIVERY"} else "CONFIRMED"
        db.add(
            Order(
                order_id=order_id,
                customer_name=cust_name,
                customer_email=cust_email,
                warehouse_code=orig,
                destination_city=dest_hub.name.split()[0],
                destination_hub_code=dest,
                destination_lat=dest_hub.lat,
                destination_lng=dest_hub.lng,
                priority=prio,
                status=order_status,
                total_amount=total,
                version=3,
                created_at=created_at,
                updated_at=now - timedelta(minutes=rng.randint(5, 45)),
            )
        )
        db.add(
            OrderItem(
                order_id=order_id,
                sku_code=sku_pick,
                qty=qty,
                unit_price=sku_prices[sku_pick],
            )
        )
        db.flush()

        route = shortest_hub_path(orig, dest, priority=prio)
        waypoints = route["waypoints"]
        assert isinstance(waypoints, list)
        seg = len(waypoints) - 1
        scaled = (pct / 100.0) * seg
        idx = min(max(0, seg - 1), int(scaled))
        lt = scaled - idx
        a = waypoints[idx]
        b = waypoints[min(idx + 1, seg)]
        lat = float(a["lat"]) + (float(b["lat"]) - float(a["lat"])) * lt
        lng = float(a["lng"]) + (float(b["lng"]) - float(a["lng"])) * lt
        total_km = float(route["total_distance_km"])
        rem_km = round(total_km * (1.0 - pct / 100.0), 1)
        ship_id = f"SHP-LIVE{i:04d}"

        db.add(
            Shipment(
                shipment_id=ship_id,
                order_id=order_id,
                vehicle_code=vcode,
                origin_hub_code=orig,
                destination_hub_code=dest,
                status=s_status,
                current_lat=lat,
                current_lng=lng,
                progress_pct=pct,
                total_distance_km=total_km,
                remaining_distance_km=rem_km,
                estimated_co2_kg=float(route["estimated_co2_kg"]),
                route_waypoints_json=json.dumps(waypoints),
                dispatched_at=created_at + timedelta(hours=1),
                eta_at=now + timedelta(hours=max(1.5, rem_km / 62.0)),
                created_at=created_at + timedelta(minutes=20),
                updated_at=now - timedelta(minutes=rng.randint(2, 20)),
            )
        )
        db.flush()
        db.add(
            ShipmentCheckpoint(
                shipment_id=ship_id,
                status="DISPATCHED",
                hub_code=orig,
                location_name=str(waypoints[0]["name"]),
                lat=float(waypoints[0]["lat"]),
                lng=float(waypoints[0]["lng"]),
                note=f"Loaded onto {vcode} at origin fulfillment center.",
                recorded_at=created_at + timedelta(hours=1),
            )
        )
        if s_status in {"IN_TRANSIT", "OUT_FOR_DELIVERY"}:
            db.add(
                ShipmentCheckpoint(
                    shipment_id=ship_id,
                    status=s_status,
                    hub_code=str(a["code"]),
                    location_name=f"Corridor checkpoint near {a['name']}",
                    lat=lat,
                    lng=lng,
                    note="GPS telemetry ping healthy; on SLA schedule.",
                    recorded_at=now - timedelta(minutes=rng.randint(5, 25)),
                )
            )
        metrics.inc_counter("orders_created_total", labels={"priority": prio, "warehouse": orig})

    # Add 18 completed/historical orders across last 7 days for rich analytics
    hub_keys = list(DEFAULT_HUBS.keys())
    for i in range(1, 19):
        cust_name, cust_email = CUSTOMERS[i % len(CUSTOMERS)]
        orig = WAREHOUSE_SEED[i % len(WAREHOUSE_SEED)][0]
        dest = hub_keys[(i * 3) % len(hub_keys)]
        if dest == orig:
            dest = "HUB-PNQ"
        dest_hub = DEFAULT_HUBS[dest]
        days_ago = i % 7
        created_at = now - timedelta(days=days_ago, hours=rng.randint(1, 14))
        status = "DELIVERED" if i % 6 != 0 else "CANCELLED"
        prio = ["STANDARD", "EXPRESS", "PRIME"][i % 3]
        order_id = f"ORD-HIST{i:04d}"
        sku_pick = SKU_SEED[i % len(SKU_SEED)][0]
        qty = rng.randint(1, 12)
        total = round(sku_prices[sku_pick] * qty, 2)

        db.add(
            Order(
                order_id=order_id,
                customer_name=cust_name,
                customer_email=cust_email,
                warehouse_code=orig,
                destination_city=dest_hub.name.split()[0],
                destination_hub_code=dest,
                destination_lat=dest_hub.lat,
                destination_lng=dest_hub.lng,
                priority=prio,
                status=status,
                total_amount=total,
                failure_reason="Cancelled due to customer address change" if status == "CANCELLED" else None,
                version=4 if status == "DELIVERED" else 2,
                created_at=created_at,
                updated_at=created_at + timedelta(hours=rng.randint(4, 28)),
            )
        )
        db.add(
            OrderItem(
                order_id=order_id,
                sku_code=sku_pick,
                qty=qty,
                unit_price=sku_prices[sku_pick],
            )
        )
        db.add(
            OutboxEvent(
                event_id=f"EVT-SEED{i:06d}",
                topic="orders.events",
                partition_key=order_id,
                event_type="ORDER_CREATED",
                aggregate_type="order",
                aggregate_id=order_id,
                payload_json=json.dumps({"order_id": order_id, "warehouse_code": orig}),
                status="PUBLISHED",
                published_at=created_at + timedelta(seconds=2),
                created_at=created_at,
            )
        )
        db.add(
            EventAuditLog(
                event_id=f"EVT-SEED{i:06d}",
                topic="orders.events",
                event_type="ORDER_CREATED",
                aggregate_id=order_id,
                status="CONSUMED" if status == "DELIVERED" else "PUBLISHED",
                summary=f"Order {order_id} processed ({status}) via {orig} -> {dest}",
                payload_json=json.dumps({"order_id": order_id, "status": status}),
                created_at=created_at,
            )
        )
        metrics.inc_counter("orders_created_total", labels={"priority": prio, "warehouse": orig})
        metrics.inc_counter("events_published_total", labels={"topic": "orders.events", "event_type": "ORDER_CREATED"})
        metrics.inc_counter("events_consumed_total", labels={"topic": "orders.events", "event_type": "ORDER_CREATED"})

    # 7. Seed 2 realistic OPEN DLQ events so the Reliability tab showcases replay immediately
    dlq_samples = [
        (
            "DLQ-DEMO0001",
            "EVT-DLQ00001",
            "inventory.events",
            "supplychainx-fulfillment-workers:inventory",
            "INVENTORY_RESERVED",
            "ORD-HIST0006",
            {"order_id": "ORD-HIST0006", "warehouse_code": "WH-BOM", "item_count": 2},
            "ExternalCarrierError",
            "Carrier gateway HTTP 503: upstream booking timeout after 3 retries (jitter backoff)",
        ),
        (
            "DLQ-DEMO0002",
            "EVT-DLQ00002",
            "orders.events",
            "supplychainx-fulfillment-workers:orders",
            "ORDER_CREATED",
            "ORD-HIST0012",
            {"order_id": "ORD-HIST0012", "warehouse_code": "WH-DEL", "items": [{"sku_code": "SKU-ELC-101", "qty": 1}]},
            "TimeoutError",
            "Transient downstream inventory replica read timeout during peak traffic spike",
        ),
    ]
    for dlq_id, evt_id, topic, cg, etype, pkey, payload, err_type, err_msg in dlq_samples:
        db.add(
            DeadLetterEvent(
                dlq_id=dlq_id,
                event_id=evt_id,
                topic=topic,
                consumer_group=cg,
                event_type=etype,
                partition_key=pkey,
                payload_json=json.dumps(payload),
                error_type=err_type,
                error_message=err_msg,
                retry_count=3,
                status="OPEN",
                created_at=now - timedelta(minutes=rng.randint(8, 50)),
            )
        )
        db.add(
            EventAuditLog(
                event_id=evt_id,
                topic=topic,
                event_type=etype,
                aggregate_id=pkey,
                status="DLQ",
                summary=f"Routed to {dlq_id}: {err_type}",
                payload_json=json.dumps(payload),
                created_at=now - timedelta(minutes=rng.randint(8, 50)),
            )
        )
    metrics.set_gauge("dlq_depth", float(len(dlq_samples)))
    metrics.set_gauge("active_shipments_gauge", float(len(active_routes)))

    db.commit()
    return True
