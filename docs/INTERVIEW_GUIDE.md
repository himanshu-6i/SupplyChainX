# Amazon Distributed Backend Interview Guide — Mapped to SupplyChainX

Use this guide to walk recruiters and hiring managers straight through concrete code inside this repo.

## 1. "How do you prevent overselling during a flash sale?"
- **Answer**: Optimistic Concurrency Control (`version` compare-and-swap) + atomic conditional `UPDATE` with `available_qty >= :qty`, backed by a PostgreSQL `CHECK (available_qty >= 0)` safety net. Zero long-held pessimistic row locks.
- **Code**: `backend/app/domains/inventory/service.py` (`reserve_single_sku_optimistic`)
- **Proof**: `backend/tests/test_concurrency_inventory.py` runs 10 concurrent threads against 5 units of stock and asserts *exactly* 5 succeed, 5 fail with `InsufficientStockError`, and `available_qty == 0`.

## 2. "What happens if PostgreSQL commits the order but Kafka is down?"
- **Answer**: **Transactional Outbox Pattern**. The order row and `outbox_events` row commit inside the *same* ACID transaction. A background relay (`OutboxRelayWorker`) polls `PENDING` rows with `FOR UPDATE SKIP LOCKED` and retries with backoff until Kafka acknowledges (`acks=all`, idempotent producer enabled).
- **Code**: `backend/app/infra/outbox.py`

## 3. "How do you guarantee duplicate retries don't double-create orders?"
- **Answer**: Two layers of idempotency:
  1. Edge API `Idempotency-Key` stored with SHA-256 request payload hash (`idempotency_records`), returning cached responses with `X-Idempotency-Replay: true`.
  2. Event Consumer `processed_events` table with `UNIQUE(consumer_group, event_id)` preventing duplicate processing after Kafka rebalances.
- **Code**: `backend/app/domains/orders/service.py` (`check_idempotency`), `backend/app/infra/outbox.py` (`wrap_reliable_consumer`)

## 4. "How does your system handle a downstream carrier API outage?"
- **Answer**: Layered defense following AWS Builders' Library patterns:
  1. **Exponential backoff + Full Jitter** avoids thundering herds.
  2. **Three-state Circuit Breaker** (`CLOSED` → `OPEN` → `HALF_OPEN`) stops wasting threads on a dead dependency.
  3. **Dead Letter Queue (DLQ)** captures exhausted messages with full error context and payload so operators can inspect and click **Replay** once the carrier recovers.
- **Code**: `backend/app/core/reliability.py`, `backend/app/api/v1/reliability.py`
- **Live Demo**: Open **Reliability & DLQ** tab → raise Carrier Fail Rate to `100%` or click **Inject 4 Failures** → place an order → watch retries, circuit breaker trip, DLQ grow → reset & replay!

## 5. "What happens if item 2 of a multi-item order is out of stock?"
- **Answer**: **Saga compensating transaction**. Item 1's reservation is rolled back (`available_qty += qty`, `reserved_qty -= qty`, reservation marked `RELEASED`), the order transitions to `CANCELLED`, and `INVENTORY_RESERVATION_FAILED` + `INVENTORY_RELEASED` events are emitted.
- **Code**: `backend/app/infra/saga.py` (`handle_order_event`)

## 6. "How would you evolve this for 100× traffic on AWS?"
1. Split monolith routers into independent ECS Fargate microservices per bounded context (`order-svc`, `inventory-svc`, `shipment-svc`, `forecast-worker`).
2. Replace outbox polling with **Debezium CDC** streaming Postgres WAL directly into **Amazon MSK** for sub-10ms publish latency.
3. Add **PostgreSQL range partitioning** by `created_at` month and **ElastiCache Redis Cluster** for hot SKU stock lookups.
4. Add **OpenTelemetry** distributed tracing exported to AWS X-Ray alongside Prometheus/Grafana metrics and CloudWatch SLO burn-rate alarms.
