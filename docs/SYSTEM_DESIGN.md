# SupplyChainX — System Design Document

## 1. Problem Statement & Goals

**SupplyChainX** is a distributed, event-driven smart logistics backend engineered for high-reliability order fulfillment, accurate multi-warehouse inventory reservation, real-time shipment telemetry, algorithmic route optimization, and statistical demand forecasting.

### Functional Requirements
- Order lifecycle management with strict state transitions and idempotent API ingestion.
- Multi-warehouse SKU inventory with zero overselling under concurrent traffic.
- Real-time GPS shipment tracking with WebSocket push updates and checkpoint history.
- Delivery route optimization (weighted hub corridor routing + multi-stop capacitated VRP).
- Demand forecasting with holdout accuracy metrics and actionable reorder recommendations.
- Fault-tolerant event-driven pipeline with retry, circuit breakers, Saga compensation, and DLQ replay.
- Control-tower monitoring dashboard + Prometheus/Grafana observability.

### Non-Functional Requirements & Target SLOs
| Metric | Target |
|---|---|
| Order Ingestion API Availability | 99.95% |
| Order Ingestion p95 Latency | < 120 ms (decoupled via Outbox) |
| Inventory Oversell Tolerance | **0** (hard invariant via OCC + CHECK constraint) |
| Event Delivery Guarantee | At-least-once publish + idempotent consumer (effectively-once) |
| Duplicate Order Protection | 24-hour `Idempotency-Key` TTL window |
| Recovery (DLQ Replay) | One-click replay preserving partition key ordering |

---

## 2. High-Level Architecture

```mermaid
flowchart LR
    Client["Control Tower UI (React)"] -->|REST + Idempotency-Key| ALB["AWS ALB / Nginx"]
    Client <-->|WebSocket /ws/tracking| API["FastAPI Services (ECS Fargate)"]
    ALB --> API

    API -->|Cache-Aside + Rate Limit| Redis["Redis (ElastiCache)"]
    API -->|ACID Tx: Domain + Outbox| PG["PostgreSQL 16 (RDS Multi-AZ)"]

    Relay["Outbox Relay Worker (SKIP LOCKED)"] -->|Poll PENDING| PG
    Relay -->|Keyed Partition Publish| Kafka["Kafka / MSK / Redpanda"]

    Kafka -->|orders.events| InvW["Inventory Consumer (OCC + Saga)"]
    Kafka -->|inventory.events| ShipW["Shipment Consumer (Circuit Breaker)"]
    Kafka -->|shipments.events| NotifW["Telemetry & WS Broadcaster"]

    InvW -->|Max retries exhausted| DLQ["Dead Letter Queue Table"]
    ShipW -->|Carrier 503 / Breaker OPEN| DLQ
    ShipW -->|External Booking| Carrier["Carrier Gateway"]

    API -->|/metrics| Prom["Prometheus"]
    Prom --> Graf["Grafana Dashboard"]
```

---

## 3. Core Distributed-Systems Patterns

### 3.1 Transactional Outbox (Eliminating Dual Writes)
Writing to PostgreSQL and publishing to Kafka in two separate network calls risks split-brain state if the process crashes between calls.
In `backend/app/infra/outbox.py`:
1. Domain mutation (e.g., `INSERT INTO orders`) and `INSERT INTO outbox_events (status='PENDING')` commit inside **one ACID transaction**.
2. `OutboxRelayWorker` polls pending rows using `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL (enabling horizontal scaling of multiple relay workers with zero contention), publishes keyed by `aggregate_id` to Kafka, and marks `PUBLISHED`.

### 3.2 Saga Choreography with Compensating Transactions
```mermaid
sequenceDiagram
    participant C as Client
    participant O as Order API
    participant I as Inventory Consumer
    participant S as Shipment Consumer
    participant D as DLQ

    C->>O: POST /orders (Idempotency-Key)
    O->>O: Commit Order(PENDING) + Outbox(ORDER_CREATED)
    O-->>C: 201 Created
    O->>I: ORDER_CREATED
    alt Sufficient Stock
        I->>I: Optimistic CAS Reserve (version++)
        I->>S: INVENTORY_RESERVED
        S->>S: CircuitBreaker(CarrierAPI) + Dijkstra Route
        S-->>O: Order(CONFIRMED) + Shipment(DISPATCHED)
    else Insufficient Stock
        I->>I: Compensate -> Release partial reservations
        I-->>O: Order(CANCELLED) + INVENTORY_RESERVATION_FAILED
    else Transient Failure / Breaker OPEN
        S->>S: Retry x3 (Exponential Backoff + Full Jitter)
        S->>D: Route to Dead Letter Queue (OPEN)
    end
```

### 3.3 Optimistic Concurrency Control (Preventing Flash-Sale Overselling)
Instead of holding pessimistic row locks across network hops, `inventory_items` carries a monotonic `version` column and a database-level `CHECK (available_qty >= 0)` constraint:
```sql
UPDATE inventory_items
SET available_qty = available_qty - :qty,
    reserved_qty  = reserved_qty + :qty,
    version       = version + 1
WHERE id = :id
  AND version = :expected_version
  AND available_qty >= :qty;
```
If `rowcount == 0`, the worker increments `inventory_reservation_conflicts_total` and retries (up to 5 attempts) against fresh state.

### 3.4 Idempotency Everywhere
- **API Edge (`Idempotency-Key`)**: Computes SHA-256 request payload hash; duplicate keys with matching payloads return cached responses (`X-Idempotency-Replay: true`). Mismatched payloads fail fast with HTTP 400.
- **Event Consumers (`processed_events`)**: Enforces `UNIQUE(consumer_group, event_id)` before committing side effects, turning Kafka's *at-least-once* guarantee into *effectively-once* processing.

### 3.5 Fault Isolation & Backpressure
- **Full-Jitter Exponential Backoff** (`delay = random(0, min(max_delay, base * 2^(attempt-1)))`): Prevents synchronized retry storms ("thundering herd") when an upstream recovers.
- **Three-State Circuit Breaker** (`CLOSED` → `OPEN` → `HALF_OPEN`): Trips after consecutive failures, fast-fails requests during outage, and probes recovery after timeout.
- **Sliding-Window Rate Limiter**: Implemented via Redis sorted sets (`ZREMRANGEBYSCORE` + `ZADD` + `ZCARD`) with an in-memory `deque` adapter for local mode.

---

## 4. Algorithmic Modules

### 4.1 Delivery Route Optimization (`backend/app/domains/routing/optimizer.py`)
1. **Weighted Hub Corridor Routing (Dijkstra)**: Computes great-circle distances via Haversine × road circuity (`1.18`). `EXPRESS`/`PRIME` priorities apply `traffic_factor^1.6` to favor faster highways; `STANDARD` minimizes distance/cost.
2. **Multi-Stop Capacitated VRP (Nearest-Neighbor + 2-opt)**: Filters stops within vehicle capacity, constructs an initial greedy tour from the depot, then applies **2-opt edge swaps** (up to 200 iterations) to untangle crossing legs—reporting distance saved (km & %), duration, and CO₂ emissions.

### 4.2 Demand Forecasting (`backend/app/domains/forecasting/forecaster.py`)
- **Additive Holt-Winters Triple Exponential Smoothing** (`season_length=7`) captures level, linear trend, and weekly seasonality; gracefully falls back to **Holt Double Exponential Smoothing** for shorter histories.
- Reports holdout backtest **MAPE / RMSE** vs a 7-day moving-average baseline.
- Computes statistically grounded **Safety Stock** (`z * sigma_d * sqrt(lead_time)`) and **Reorder Point (ROP)** with `CRITICAL` / `WARNING` / `HEALTHY` stockout badges.

---

## 5. Back-of-the-Envelope Capacity Estimation (Target Scale)
- **Peak Load**: 2,000 orders/sec (~170M orders/day peak event).
- **Event Fan-out**: ~4 domain events per order = 8,000 Kafka msgs/sec (~12 MB/s at 1.5 KB JSON payload).
- **Storage**: ~2 KB per order row + items + outbox → ~350 GB/day raw; partition `orders`, `outbox_events`, and `event_audit_logs` monthly, archive `PUBLISHED` outbox rows older than 7 days to S3 Glacier.
- **Scaling Path**: Stateless ECS Fargate API tasks scale horizontally behind ALB; Kafka partitions (e.g., 24–64 partitions keyed by `order_id`) match consumer group concurrency; PostgreSQL scales reads via Read Replicas + ElastiCache Redis cache-aside.
