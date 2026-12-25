# SupplyChainX — Distributed Smart Logistics Platform

> **Amazon-style Distributed Backend Systems Portfolio Project** built with **Python 3.13, FastAPI, SQLAlchemy 2.0, PostgreSQL, Redis, Kafka (Redpanda), React/TypeScript, Prometheus, Grafana, Docker, and AWS Terraform**.

SupplyChainX runs in **two seamless modes**:
1. **Zero-Docker Local Demo Mode** — Runs instantly with SQLite (WAL mode), partitioned in-memory Event Bus, in-memory TTL Cache/Rate Limiter, and auto-seeded data.
2. **Full Production Stack (Docker / AWS)** — Plugs directly into **PostgreSQL 16**, **Redis 7**, **Kafka / Redpanda / Amazon MSK**, **Prometheus**, and **Grafana** with zero code changes (via environment variables).

---

## Core Engineering Highlights

| Domain / Pattern | Implementation | Where to Inspect |
|---|---|---|
| **Order Management & State Machine** | Strict lifecycle transitions, server-authoritative pricing, `Idempotency-Key` SHA-256 replay protection | [orders/service.py](backend/app/domains/orders/service.py) |
| **Inventory & Concurrency Control** | Multi-warehouse stock, optimistic locking (`version` CAS), `CHECK (available_qty >= 0)`, cache-aside invalidation | [inventory/service.py](backend/app/domains/inventory/service.py) |
| **Transactional Outbox** | Atomic DB commit + `OutboxEvent`, background relay with `FOR UPDATE SKIP LOCKED` on PostgreSQL | [outbox.py](backend/app/infra/outbox.py) |
| **Saga Choreography & Compensation** | Order → Reserve → Dispatch choreography with automatic stock release on shortage or cancellation | [saga.py](backend/app/infra/saga.py) |
| **Reliability & Chaos Console** | AWS Full-Jitter exponential backoff, 3-state Circuit Breaker, Idempotent Consumer, DLQ + one-click replay, live fault injection | [reliability.py](backend/app/core/reliability.py) |
| **Real-Time Shipment Tracking** | Corridor interpolation, GPS checkpoint ledger, WebSocket live broadcast (`/ws/tracking`), fleet simulator | [shipments/service.py](backend/app/domains/shipments/service.py) |
| **Route Optimization** | Dijkstra traffic-weighted shortest path + Nearest-Neighbor + **2-opt** capacitated multi-stop VRP | [optimizer.py](backend/app/domains/routing/optimizer.py) |
| **Demand Forecasting** | Additive Holt-Winters triple exponential smoothing, MAPE/RMSE backtest, Safety Stock & Reorder Point (ROP) | [forecaster.py](backend/app/domains/forecasting/forecaster.py) |
| **Observability** | Structured JSON logs with `X-Correlation-ID`, Prometheus `/metrics`, Grafana dashboard, `/health/ready` | [metrics.py](backend/app/core/metrics.py) |
| **Cloud & IaC** | Multi-AZ AWS Terraform (VPC, ALB, ECS Fargate, RDS Postgres, ElastiCache Redis, MSK Kafka, CloudWatch) | [infra/aws/terraform/main.tf](infra/aws/terraform/main.tf) |

---

## Quickstart

### Option A: Instant Local Mode (Zero Docker)
```powershell
# On Windows (launches both backend :8000 and dashboard :5173)
.\start-local.ps1
```
Or run manually:
```bash
# Backend
cd backend
python -m uvicorn app.main:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
npm install
npm run dev
```

Open:
- **Control Tower Dashboard**: http://localhost:5173
- **Interactive OpenAPI Docs**: http://127.0.0.1:8000/docs
- **Prometheus Metrics**: http://127.0.0.1:8000/metrics
- **Readiness Health Check**: http://127.0.0.1:8000/health/ready

### Option B: Full Production Stack (Docker Compose)
```bash
docker compose -f infra/docker-compose.yml up --build
```
Services started:
- **Dashboard (Nginx)**: http://localhost:3000
- **Backend API**: http://localhost:8000
- **PostgreSQL 16**: `localhost:5432`
- **Redis 7**: `localhost:6379`
- **Kafka (Redpanda)**: `localhost:19092`
- **Prometheus**: http://localhost:9090
- **Grafana**: http://localhost:3001 (`admin` / `admin`)

---

## Running Tests
```bash
cd backend
pytest
```
Test suite validates:
- **10-thread flash-sale concurrency** (zero overselling via optimistic locking)
- **Idempotency-Key replay** & payload mismatch rejection
- **Transactional Outbox → Saga → Shipment dispatch** end-to-end flow
- **Saga compensating rollback** on insufficient stock & order cancel
- **Circuit Breaker state transitions** (`CLOSED` → `OPEN` → `HALF_OPEN` → `CLOSED`)
- **Retry + Full Jitter → DLQ persistence → Replay** lifecycle
- **Dijkstra shortest-path** & **2-opt VRP distance savings + capacity enforcement**
- **Holt-Winters seasonality forecast** & **MAPE/ROP accuracy checks**

---

## Documentation
- [System Design & Architecture](docs/SYSTEM_DESIGN.md)
- [Amazon Distributed Systems Interview Guide](docs/INTERVIEW_GUIDE.md)
- [AWS Terraform Blueprint](infra/aws/terraform/README.md)
