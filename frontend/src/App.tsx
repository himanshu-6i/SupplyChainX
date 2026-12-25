import {
  Activity,
  Boxes,
  LayoutDashboard,
  RefreshCw,
  Route,
  ShieldAlert,
  ShoppingCart,
  TrendingUp,
  Truck,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, createTrackingSocket } from "./api";
import { ForecastingPage } from "./pages/ForecastingPage";
import { InventoryPage } from "./pages/InventoryPage";
import { OrdersPage } from "./pages/OrdersPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ReliabilityPage } from "./pages/ReliabilityPage";
import { RoutingPage } from "./pages/RoutingPage";
import { ShipmentsPage } from "./pages/ShipmentsPage";
import type {
  DashboardResponse,
  DlqEvent,
  EventAudit,
  HubGraph,
  InventoryRow,
  Order,
  OutboxRow,
  ReliabilityOverview,
  Shipment,
  SKU,
  Vehicle,
  Warehouse,
} from "./types";

const NAV_ITEMS = [
  { id: "overview", label: "Control Tower", icon: LayoutDashboard },
  { id: "orders", label: "Orders & Saga", icon: ShoppingCart },
  { id: "inventory", label: "Inventory (OCC)", icon: Boxes },
  { id: "shipments", label: "Live Tracking", icon: Truck },
  { id: "routing", label: "Route Optimizer", icon: Route },
  { id: "forecasting", label: "Demand Forecast", icon: TrendingUp },
  { id: "reliability", label: "Reliability & DLQ", icon: ShieldAlert },
] as const;

const TITLES: Record<string, { title: string; sub: string }> = {
  overview: {
    title: "Logistics Control Tower",
    sub: "Real-time distributed order fulfillment, telemetry, and reliability observability",
  },
  orders: {
    title: "Order Management & Saga Choreography",
    sub: "Strict state machine, Idempotency-Key deduplication, and compensating rollbacks",
  },
  inventory: {
    title: "Multi-Warehouse Inventory",
    sub: "Optimistic locking (version CAS), reservation ledger, and cache-aside invalidation",
  },
  shipments: {
    title: "Real-Time Shipment Tracking",
    sub: "Live WebSocket telemetry pings across regional fulfillment corridors",
  },
  routing: {
    title: "Delivery Route Optimization",
    sub: "Dijkstra traffic-weighted corridors & Nearest-Neighbor + 2-opt multi-stop VRP",
  },
  forecasting: {
    title: "Demand Forecasting & Replenishment",
    sub: "Additive Holt-Winters smoothing, holdout MAPE backtesting & reorder points",
  },
  reliability: {
    title: "Reliability, Chaos & Dead Letter Queue",
    sub: "Transactional Outbox, Circuit Breakers, retry + full jitter, and DLQ replay",
  },
};

export default function App() {
  const [tab, setTab] = useState<string>("overview");
  const [orderSearchQuery, setOrderSearchQuery] = useState<string>("");
  const [wsConnected, setWsConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const [dashboard, setDashboard] = useState<DashboardResponse | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [skus, setSkus] = useState<SKU[]>([]);
  const [inventory, setInventory] = useState<InventoryRow[]>([]);
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [hubGraph, setHubGraph] = useState<HubGraph | null>(null);
  const [reliabilityOverview, setReliabilityOverview] = useState<ReliabilityOverview | null>(null);
  const [dlq, setDlq] = useState<DlqEvent[]>([]);
  const [outbox, setOutbox] = useState<OutboxRow[]>([]);
  const [events, setEvents] = useState<EventAudit[]>([]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [dash, ord, wh, skuList, inv, ship, veh, hubs, rel, dlqList, ob, ev] =
        await Promise.all([
          api.dashboard(),
          api.listOrders(),
          api.warehouses(),
          api.skus(),
          api.inventory(),
          api.shipments(),
          api.vehicles(),
          api.hubs(),
          api.reliabilityOverview(),
          api.dlq(),
          api.outbox(),
          api.events(),
        ]);
      setDashboard(dash);
      setOrders(ord.items);
      setWarehouses(wh);
      setSkus(skuList);
      setInventory(inv);
      setShipments(ship);
      setVehicles(veh);
      setHubGraph(hubs);
      setReliabilityOverview(rel);
      setDlq(dlqList);
      setOutbox(ob);
      setEvents(ev);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error
          ? `Backend unreachable: ${err.message}. Start FastAPI on port 8000.`
          : "Failed to load data"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
    const timer = window.setInterval(loadAll, 8000);
    return () => window.clearInterval(timer);
  }, [loadAll]);

  useEffect(() => {
    let ws: WebSocket | null = null;
    try {
      ws = createTrackingSocket((msg) => {
        if (msg.type === "telemetry_batch") {
          const payload = msg.data as {
            shipments?: Array<{
              shipment_id: string;
              status: string;
              lat: number;
              lng: number;
              progress_pct: number;
              remaining_distance_km: number;
            }>;
          };
          if (payload.shipments?.length) {
            setShipments((prev) =>
              prev.map((s) => {
                const hit = payload.shipments!.find((u) => u.shipment_id === s.shipment_id);
                return hit
                  ? {
                      ...s,
                      status: hit.status,
                      current_lat: hit.lat,
                      current_lng: hit.lng,
                      progress_pct: hit.progress_pct,
                      remaining_distance_km: hit.remaining_distance_km,
                    }
                  : s;
              })
            );
          }
        } else if (
          msg.type === "order_updated" ||
          msg.type === "shipment_created" ||
          msg.type === "shipment_updated"
        ) {
          loadAll();
        }
      });
      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => setWsConnected(false);
      ws.onerror = () => setWsConnected(false);
    } catch {
      setWsConnected(false);
    }
    return () => {
      ws?.close();
    };
  }, [loadAll]);

  const dlqOpenCount = dashboard?.kpis.dlq_open ?? 0;
  const meta = TITLES[tab] ?? TITLES.overview;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">SX</div>
          <div>
            <div className="brand-title">SupplyChainX</div>
            <div className="brand-sub">Smart Logistics</div>
          </div>
        </div>

        <nav className="nav-list">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={`nav-btn ${tab === id ? "active" : ""}`}
              onClick={() => setTab(id)}
            >
              <Icon size={17} />
              <span>{label}</span>
              {id === "reliability" && dlqOpenCount > 0 && (
                <span className="nav-badge mono">{dlqOpenCount}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="row-between">
            <span style={{ fontWeight: 700, color: "#1d2a4d" }}>
              <span className={`live-dot ${wsConnected ? "" : "offline"}`} />
              {wsConnected ? "WebSocket Live" : "Polling Sync"}
            </span>
            <Activity size={14} color="#4f7ef0" />
          </div>
          <div className="mono dim" style={{ fontSize: 11 }}>
            Bus: {dashboard?.system_health.event_bus.backend ?? "..."} · Cache:{" "}
            {dashboard?.system_health.cache.backend ?? "..."}
          </div>
          <a
            href="/docs"
            target="_blank"
            rel="noreferrer"
            style={{ color: "#3b6be0", fontSize: 12, fontWeight: 700, textDecoration: "none" }}
          >
            OpenAPI Swagger ↗
          </a>
        </div>
      </aside>

      <main className="main-area">
        {tab !== "overview" && (
          <header className="page-header">
            <div>
              <h1 className="page-title">{meta.title}</h1>
              <p className="page-sub">{meta.sub}</p>
            </div>
            <div className="header-actions">
              <a href="/metrics" target="_blank" rel="noreferrer" className="btn btn-sm">
                Prometheus /metrics
              </a>
              <button className="btn btn-sm btn-primary" onClick={loadAll} disabled={loading}>
                <RefreshCw size={13} className={loading ? "spin" : ""} /> Refresh
              </button>
            </div>
          </header>
        )}

        {error && <div className="banner banner-rose">{error}</div>}

        {tab === "overview" && (
          <OverviewPage
            data={dashboard}
            hubGraph={hubGraph}
            shipments={shipments}
            onNavigate={setTab}
            onQuickSearch={(q) => setOrderSearchQuery(q)}
            onRefresh={loadAll}
          />
        )}
        {tab === "orders" && (
          <OrdersPage
            orders={orders}
            warehouses={warehouses}
            skus={skus}
            hubGraph={hubGraph}
            initialSearch={orderSearchQuery}
            onRefresh={loadAll}
          />
        )}
        {tab === "inventory" && (
          <InventoryPage
            rows={inventory}
            warehouses={warehouses}
            cacheHitRate={dashboard?.system_health.cache.hit_rate_pct}
            onRefresh={loadAll}
          />
        )}
        {tab === "shipments" && (
          <ShipmentsPage
            shipments={shipments}
            vehicles={vehicles}
            hubGraph={hubGraph}
            onRefresh={loadAll}
          />
        )}
        {tab === "routing" && <RoutingPage hubGraph={hubGraph} />}
        {tab === "forecasting" && (
          <ForecastingPage warehouses={warehouses} onInventoryChanged={loadAll} />
        )}
        {tab === "reliability" && (
          <ReliabilityPage
            overview={reliabilityOverview}
            dashboard={dashboard}
            dlq={dlq}
            outbox={outbox}
            events={events}
            onRefresh={loadAll}
          />
        )}
      </main>
    </div>
  );
}
