def test_health_and_prometheus_metrics(client):
    r_live = client.get("/health/live")
    assert r_live.status_code == 200
    assert r_live.json()["status"] == "alive"

    r_ready = client.get("/health/ready")
    assert r_ready.status_code == 200
    body = r_ready.json()
    assert body["status"] == "ready"
    assert body["database"]["status"] == "UP"

    r_metrics = client.get("/metrics")
    assert r_metrics.status_code == 200
    assert "http_requests_total" in r_metrics.text
    assert "dlq_depth" in r_metrics.text


def test_order_idempotency_replay_and_mismatch(client):
    payload = {
        "customer_name": "Karan Mehta",
        "customer_email": "karan@supply.in",
        "warehouse_code": "WH-BOM",
        "destination_hub_code": "WH-DEL",
        "priority": "EXPRESS",
        "items": [{"sku_code": "SKU-ELC-101", "qty": 2}],
    }
    headers = {"Idempotency-Key": "e2e-key-001"}

    first = client.post("/api/v1/orders", json=payload, headers=headers)
    assert first.status_code == 201
    assert first.headers["X-Idempotency-Replay"] == "false"
    oid = first.json()["order_id"]

    # Duplicate request -> 200 replay with same order_id
    second = client.post("/api/v1/orders", json=payload, headers=headers)
    assert second.status_code == 200
    assert second.headers["X-Idempotency-Replay"] == "true"
    assert second.json()["order_id"] == oid

    # Same key with tampered payload -> 400 conflict
    tampered = {**payload, "priority": "PRIME"}
    bad = client.post("/api/v1/orders", json=tampered, headers=headers)
    assert bad.status_code == 400


def test_inventory_cache_restock_and_order_cancel(client):
    r1 = client.get("/api/v1/inventory?warehouse_code=WH-BOM")
    assert r1.status_code == 200
    assert len(r1.json()) > 0
    # Second call should populate cache hit
    r2 = client.get("/api/v1/inventory?warehouse_code=WH-BOM")
    assert r2.status_code == 200

    restock = client.post(
        "/api/v1/inventory/restock",
        json={"warehouse_code": "WH-BOM", "sku_code": "SKU-ELC-101", "qty": 25},
    )
    assert restock.status_code == 200

    created = client.post(
        "/api/v1/orders",
        json={
            "customer_name": "Cancel Me",
            "customer_email": "cancel@supply.in",
            "warehouse_code": "WH-BOM",
            "destination_hub_code": "HUB-PNQ",
            "priority": "STANDARD",
            "items": [{"sku_code": "SKU-ELC-101", "qty": 1}],
        },
    )
    oid = created.json()["order_id"]
    cancelled = client.post(f"/api/v1/orders/{oid}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"


def test_routing_forecasting_dlq_and_chaos_endpoints(client):
    route = client.post(
        "/api/v1/routing/corridor",
        json={"origin_hub_code": "WH-BOM", "destination_hub_code": "WH-CCU", "priority": "PRIME"},
    )
    assert route.status_code == 200
    assert route.json()["total_distance_km"] > 1000

    fc = client.get("/api/v1/forecasting/overview?horizon_days=14")
    assert fc.status_code == 200
    assert len(fc.json()) == 12
    sku_code = fc.json()[0]["sku_code"]

    detail = client.get(f"/api/v1/forecasting/sku/{sku_code}?horizon_days=14")
    assert detail.status_code == 200
    assert len(detail.json()["forecast"]) == 14

    dash = client.get("/api/v1/analytics/dashboard")
    assert dash.status_code == 200
    assert dash.json()["kpis"]["dlq_open"] == 2

    # Replay a pre-seeded DLQ event
    dlq_list = client.get("/api/v1/reliability/dlq").json()
    target_id = dlq_list[0]["dlq_id"]
    replay = client.post(f"/api/v1/reliability/dlq/{target_id}/replay")
    assert replay.status_code == 200
    assert replay.json()["status"] == "REPLAYED"

    # Chaos toggle & breaker trip/reset
    ch = client.put("/api/v1/reliability/chaos", json={"carrier_api_fail_rate": 0.5})
    assert ch.status_code == 200
    assert ch.json()["carrier_api_fail_rate"] == 0.5
    tripped = client.post("/api/v1/reliability/breakers/carrier_gateway/trip")
    assert tripped.json()["state"] == "OPEN"
    reset = client.post("/api/v1/reliability/breakers/carrier_gateway/reset")
    assert reset.json()["state"] == "CLOSED"


def test_new_complete_workflow_endpoints(client):
    # 1. Create SKU & verify stocked across all 5 warehouses
    sku_res = client.post(
        "/api/v1/inventory/skus",
        json={
            "sku_code": "SKU-NEW-901",
            "name": "Drone Parcel Cage",
            "category": "Fleet Gear",
            "unit_price": 7500.0,
            "initial_stock": 60,
        },
    )
    assert sku_res.status_code == 201
    assert sku_res.json()["warehouses_stocked"] == 5

    # 2. Live 10-thread OCC flash-sale race lab
    race = client.post(
        "/api/v1/inventory/concurrency-demo",
        json={"total_buyers": 10, "available_stock": 5, "qty_per_buyer": 1},
    )
    assert race.status_code == 200
    rb = race.json()
    assert rb["invariant_held"] is True
    assert rb["winners"] == 5
    assert rb["oversold_units"] == 0

    # 3. Telemetry simulator control + spawn demo wave
    sim_put = client.put(
        "/api/v1/shipments/simulator",
        json={"enabled": False, "step_pct": 2.5},
    )
    assert sim_put.status_code == 200
    assert sim_put.json()["enabled"] is False
    assert client.get("/api/v1/shipments/simulator").json()["step_pct"] == 2.5

    spawn = client.post("/api/v1/shipments/spawn-demo?count=2")
    assert spawn.status_code == 200
    oid = spawn.json()["order_ids"][0]

    # 4. Order detail aggregate view
    detail = client.get(f"/api/v1/orders/{oid}/detail")
    assert detail.status_code == 200
    assert detail.json()["order"]["order_id"] == oid
    assert len(detail.json()["events"]) >= 1

    # 5. Reliability inspection endpoints (idempotency keys & processed consumer events)
    client.post(
        "/api/v1/orders",
        json={
            "customer_name": "Idem Check",
            "customer_email": "idem@test.in",
            "warehouse_code": "WH-BOM",
            "destination_hub_code": "HUB-PNQ",
            "priority": "STANDARD",
            "items": [{"sku_code": "SKU-NEW-901", "qty": 1}],
        },
        headers={"Idempotency-Key": "audit-key-99"},
    )
    idem_rows = client.get("/api/v1/reliability/idempotency")
    assert idem_rows.status_code == 200
    assert any(r["key"] == "audit-key-99" for r in idem_rows.json())

    proc_rows = client.get("/api/v1/reliability/processed")
    assert proc_rows.status_code == 200

    # 6. Manual shipment checkpoint update
    ships = client.get("/api/v1/shipments").json()
    sid = ships[0]["shipment_id"]
    cp = client.post(
        f"/api/v1/shipments/{sid}/checkpoints",
        json={
            "status": "DELAYED",
            "location_name": "Highway Toll Plaza",
            "lat": 20.5,
            "lng": 75.5,
            "progress_pct": 55.0,
            "note": "Heavy rain delay",
        },
    )
    assert cp.status_code == 200
    assert cp.json()["status"] == "DELAYED"
    assert any(c["note"] == "Heavy rain delay" for c in cp.json()["checkpoints"])
