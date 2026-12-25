import {
  Activity,
  AlertTriangle,
  Boxes,
  CheckCircle2,
  Cpu,
  Plus,
  RefreshCw,
  Rocket,
  Search,
  ShieldAlert,
  ShoppingCart,
  Sparkles,
  Truck,
} from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import { formatINR, formatTime, statusBadgeClass } from "../components/badges";
import { RouteMap } from "../components/RouteMap";
import { ThroughputChart } from "../components/ThroughputChart";
import type { DashboardResponse, HubGraph, Shipment } from "../types";

interface OverviewPageProps {
  data: DashboardResponse | null;
  hubGraph: HubGraph | null;
  shipments: Shipment[];
  onNavigate: (tab: string) => void;
  onQuickSearch: (query: string) => void;
  onRefresh: () => void;
}

export function OverviewPage({
  data,
  hubGraph,
  shipments,
  onNavigate,
  onQuickSearch,
  onRefresh,
}: OverviewPageProps) {
  const [heroQuery, setHeroQuery] = useState("");
  const [imgOk, setImgOk] = useState(true);
  const [spawning, setSpawning] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  if (!data) {
    return <div className="card muted">Loading control-tower telemetry...</div>;
  }
  const { kpis, system_health: sys } = data;
  const statusEntries = Object.entries(data.orders_by_status);
  const totalStatus = Math.max(1, statusEntries.reduce((s, [, c]) => s + c, 0));

  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    onQuickSearch(heroQuery.trim());
    onNavigate("orders");
  }

  async function handleSpawnWave() {
    setSpawning(true);
    try {
      const res = await api.spawnDemoWave(3);
      setToast(`Spawned ${res.spawned_count} live orders (${res.order_ids.join(", ")}) -> flowing through Outbox & Saga!`);
      window.setTimeout(onRefresh, 800);
      window.setTimeout(onRefresh, 2400);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Failed to spawn orders");
    } finally {
      setSpawning(false);
    }
  }

  return (
    <div className="stack" style={{ gap: 18 }}>
      {/* Soft 3D Claymorphic Hero Banner */}
      <section className="clay-hero">
        <div className="clay-hero-ribbon top-left" />

        <div className="hero-copy">
          <div className="hero-eyebrow">
            <Sparkles size={13} /> Distributed Logistics · Live Telemetry
          </div>
          <h2 className="hero-headline">
            SUPPLY
            <br />
            CHAINX
          </h2>
          <p className="hero-tagline">
            Smart Fulfillment And Real-Time Shipping
          </p>
          <form className="hero-search" onSubmit={handleSearchSubmit}>
            <input
              placeholder="Track order ID, city, or customer..."
              value={heroQuery}
              onChange={(e) => setHeroQuery(e.target.value)}
            />
            <button type="submit" className="hero-search-btn" aria-label="Search orders">
              <Search size={18} strokeWidth={2.5} />
            </button>
          </form>
          <div className="row-gap" style={{ marginTop: 2 }}>
            <button className="btn btn-sm" onClick={() => onNavigate("orders")}>
              <Plus size={13} /> New Order
            </button>
            <button className="btn btn-sm btn-emerald" onClick={handleSpawnWave} disabled={spawning}>
              <Rocket size={13} /> {spawning ? "Dispatching..." : "Spawn Live Fleet Wave"}
            </button>
            <button className="btn btn-sm" onClick={onRefresh}>
              <RefreshCw size={13} /> Refresh
            </button>
          </div>
        </div>

        <div className="hero-media">
          {imgOk ? (
            <img
              src="/hero-logistics-3d.jpg"
              alt="3D clay smart logistics coordinator with floating parcel and route tiles"
              onError={() => setImgOk(false)}
            />
          ) : (
            <div className="hero-fallback-tiles">
              <div className="kpi-card" style={{ alignItems: "center", width: 120 }}>
                <Truck size={36} color="#4f7ef0" />
                <span className="small muted">Fast Dispatch</span>
              </div>
              <div className="kpi-card" style={{ alignItems: "center", width: 120 }}>
                <Boxes size={36} color="#21a666" />
                <span className="small muted">Zero Oversell</span>
              </div>
            </div>
          )}
        </div>
      </section>

      {toast && (
        <div className="banner banner-emerald">
          <span>{toast}</span>
          <button className="btn btn-sm" onClick={() => setToast(null)}>
            Dismiss
          </button>
        </div>
      )}

      {/* Balanced 3x2 KPI Clay Tile Strip */}
      <div className="kpi-grid-balanced">
        <div className="kpi-card" style={{ cursor: "pointer" }} onClick={() => onNavigate("orders")}>
          <div className="kpi-top">
            <span>Total Orders</span>
            <ShoppingCart size={18} color="#4f7ef0" />
          </div>
          <div className="kpi-value">{kpis.total_orders}</div>
          <div className="kpi-hint">Gross value {formatINR(kpis.total_revenue)}</div>
        </div>

        <div className="kpi-card" style={{ cursor: "pointer" }} onClick={() => onNavigate("shipments")}>
          <div className="kpi-top">
            <span>Active Shipments</span>
            <Truck size={18} color="#7c58e6" />
          </div>
          <div className="kpi-value">{kpis.active_shipments}</div>
          <div className="kpi-hint">
            Fleet {kpis.vehicles_on_route}/{kpis.total_vehicles} vehicles on route
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span>Fulfillment SLA</span>
            <CheckCircle2 size={18} color="#21a666" />
          </div>
          <div className="kpi-value" style={{ color: "#16794a" }}>
            {kpis.fulfillment_sla_pct}%
          </div>
          <div className="kpi-hint">
            API p95 <span className="mono">{sys.http_p95_latency_ms} ms</span>
          </div>
        </div>

        <div className="kpi-card" style={{ cursor: "pointer" }} onClick={() => onNavigate("inventory")}>
          <div className="kpi-top">
            <span>Low-Stock Alerts</span>
            <AlertTriangle size={18} color="#d99000" />
          </div>
          <div
            className="kpi-value"
            style={{ color: kpis.low_stock_alerts > 0 ? "#a86b00" : "#16794a" }}
          >
            {kpis.low_stock_alerts}
          </div>
          <div className="kpi-hint">
            {kpis.available_inventory_units.toLocaleString()} units available
          </div>
        </div>

        <div className="kpi-card" style={{ cursor: "pointer" }} onClick={() => onNavigate("reliability")}>
          <div className="kpi-top">
            <span>DLQ Depth</span>
            <ShieldAlert size={18} color={kpis.dlq_open > 0 ? "#e05263" : "#21a666"} />
          </div>
          <div
            className="kpi-value"
            style={{ color: kpis.dlq_open > 0 ? "#c02c40" : "#16794a" }}
          >
            {kpis.dlq_open}
          </div>
          <div className="kpi-hint">
            Outbox {kpis.outbox_pending} pending / {kpis.outbox_published} sent
          </div>
        </div>

        <div className="kpi-card" style={{ cursor: "pointer" }} onClick={() => onNavigate("reliability")}>
          <div className="kpi-top">
            <span>Cache Hit Rate</span>
            <Cpu size={18} color="#2d9cdb" />
          </div>
          <div className="kpi-value">{sys.cache.hit_rate_pct ?? 0}%</div>
          <div className="kpi-hint">
            Cache: {sys.cache.backend} · Bus: {sys.event_bus.backend}
          </div>
        </div>
      </div>

      {/* Live Network Map & Order Throughput */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Truck size={17} color="#4f7ef0" /> Live Corridor Telemetry
              </div>
              <div className="card-subtitle">
                Real-time GPS markers streamed over WebSocket across Indian fulfillment hubs
              </div>
            </div>
            <button className="btn btn-sm btn-primary" onClick={() => onNavigate("shipments")}>
              Open Tracking
            </button>
          </div>
          {hubGraph && (
            <RouteMap
              hubs={hubGraph.hubs}
              corridors={hubGraph.corridors}
              shipments={shipments}
              height={310}
            />
          )}
        </div>

        <div className="stack" style={{ gap: 16 }}>
          <div className="card">
            <div className="card-header">
              <div>
                <div className="card-title">
                  <Activity size={17} color="#7c58e6" /> 7-Day Order Throughput
                </div>
                <div className="card-subtitle">Orders ingested through idempotent API</div>
              </div>
            </div>
            <ThroughputChart data={data.throughput_7d} />
          </div>

          <div className="card">
            <div className="card-header">
              <div className="card-title">Order Lifecycle Distribution</div>
            </div>
            <div className="stack" style={{ gap: 10 }}>
              {statusEntries.map(([st, cnt]) => {
                const pct = Math.round((cnt / totalStatus) * 100);
                const color =
                  st === "DELIVERED"
                    ? "linear-gradient(90deg, #62d48f, #21a666)"
                    : st === "CANCELLED" || st === "FAILED"
                    ? "linear-gradient(90deg, #ff8b99, #e05263)"
                    : st === "PENDING"
                    ? "linear-gradient(90deg, #ffd154, #e69d00)"
                    : "linear-gradient(90deg, #6a97ff, #7c58e6)";
                return (
                  <div key={st}>
                    <div className="row-between small" style={{ marginBottom: 4 }}>
                      <span className={statusBadgeClass(st)}>{st}</span>
                      <span className="mono muted">
                        {cnt} ({pct}%)
                      </span>
                    </div>
                    <div className="bar-track">
                      <div className="bar-fill" style={{ width: `${pct}%`, background: color }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Row: Warehouse Utilization + Live Event Bus Stream */}
      <div className="grid-equal">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Boxes size={17} color="#21a666" /> Regional Hub Utilization
              </div>
              <div className="card-subtitle">Capacity vs active available + reserved units</div>
            </div>
            <button className="btn btn-sm" onClick={() => onNavigate("inventory")}>
              Manage Stock
            </button>
          </div>
          <div className="stack" style={{ gap: 12 }}>
            {data.warehouse_stats.map((w) => (
              <div key={w.code}>
                <div className="row-between small" style={{ marginBottom: 5 }}>
                  <span>
                    <strong className="mono">{w.code}</strong>{" "}
                    <span className="muted">· {w.city}</span>
                  </span>
                  <span className="mono muted">
                    {w.total_units.toLocaleString()} units · {w.orders_count} orders ({w.utilization_pct}%)
                  </span>
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill"
                    style={{
                      width: `${w.utilization_pct}%`,
                      background:
                        w.utilization_pct > 85
                          ? "linear-gradient(90deg, #ff8b99, #e05263)"
                          : w.utilization_pct > 60
                          ? "linear-gradient(90deg, #ffd154, #e69d00)"
                          : "linear-gradient(90deg, #70d693, #21a666)",
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Activity size={17} color="#4f7ef0" /> Event-Driven Audit Stream
              </div>
              <div className="card-subtitle">Outbox relay, consumer acknowledgements & DLQ</div>
            </div>
            <button className="btn btn-sm" onClick={() => onNavigate("reliability")}>
              Reliability Console
            </button>
          </div>
          <div className="event-feed">
            {data.recent_events.map((ev) => (
              <div key={ev.id} className="event-row">
                <div className="row-between">
                  <div className="row-gap">
                    <span className={statusBadgeClass(ev.status)}>{ev.status}</span>
                    <span className="mono small" style={{ color: "#1d2a4d", fontWeight: 600 }}>
                      {ev.event_type}
                    </span>
                  </div>
                  <span className="mono dim small">{formatTime(ev.created_at)}</span>
                </div>
                <div className="small muted">{ev.summary}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
