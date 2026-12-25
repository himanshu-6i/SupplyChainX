import { Activity, Flame, RefreshCw, RotateCcw, ShieldCheck, Trash2, X, Zap } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { api } from "../api";
import { formatTime, statusBadgeClass } from "../components/badges";
import type {
  DashboardResponse,
  DlqEvent,
  EventAudit,
  IdempotencyRecordRow,
  OutboxRow,
  ProcessedEventRow,
  ReliabilityOverview,
} from "../types";

interface ReliabilityPageProps {
  overview: ReliabilityOverview | null;
  dashboard: DashboardResponse | null;
  dlq: DlqEvent[];
  outbox: OutboxRow[];
  events: EventAudit[];
  onRefresh: () => void;
}

export function ReliabilityPage({
  overview,
  dashboard,
  dlq,
  outbox,
  events,
  onRefresh,
}: ReliabilityPageProps) {
  const [expandedDlq, setExpandedDlq] = useState<string | null>(null);
  const [subTab, setSubTab] = useState<"dlq" | "outbox" | "audit" | "idempotency" | "processed">("dlq");
  const [message, setMessage] = useState<string | null>(null);
  const [idemRows, setIdemRows] = useState<IdempotencyRecordRow[]>([]);
  const [procRows, setProcRows] = useState<ProcessedEventRow[]>([]);
  const [metricsModal, setMetricsModal] = useState<string | null>(null);

  useEffect(() => {
    if (subTab === "idempotency") {
      api.idempotencyRecords().then(setIdemRows).catch(() => undefined);
    } else if (subTab === "processed") {
      api.processedEvents().then(setProcRows).catch(() => undefined);
    }
  }, [subTab, events]);

  if (!overview) {
    return <div className="card muted">Loading reliability telemetry...</div>;
  }

  const openDlq = dlq.filter((d) => d.status === "OPEN");

  async function runAction(label: string, fn: () => Promise<unknown>) {
    try {
      const result = await fn();
      const outcome = (result as { replay_outcome?: string })?.replay_outcome;
      setMessage(outcome ? `${label} (outcome: ${outcome})` : label);
      onRefresh();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Action failed");
    }
  }

  async function openMetricsViewer() {
    try {
      const raw = await api.rawMetrics();
      setMetricsModal(raw);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Failed to load /metrics");
    }
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {message && (
        <div className="banner banner-cyan">
          <span>{message}</span>
          <button className="btn btn-sm" onClick={() => setMessage(null)}>
            Dismiss
          </button>
        </div>
      )}

      {/* Summary strip */}
      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-top">Outbox Published</span>
          <div className="kpi-value" style={{ color: "#16794a" }}>
            {overview.outbox.PUBLISHED ?? 0}
          </div>
          <span className="kpi-hint">{overview.outbox.PENDING ?? 0} pending relay</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-top">Idempotent Processed</span>
          <div className="kpi-value">{overview.processed_idempotent_events}</div>
          <span className="kpi-hint">Deduplicated consumer events</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-top">Retry Attempts</span>
          <div className="kpi-value" style={{ color: "#a86b00" }}>
            {overview.counter_totals.event_retries_total ?? 0}
          </div>
          <span className="kpi-hint">Exponential backoff + full jitter</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-top">Open DLQ Messages</span>
          <div className="kpi-value" style={{ color: openDlq.length > 0 ? "#c02c40" : "#16794a" }}>
            {openDlq.length}
          </div>
          <span className="kpi-hint">{overview.dlq.REPLAYED ?? 0} replayed total</span>
        </div>
      </div>

      {/* Live Infrastructure Diagnostics */}
      {dashboard && (
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Activity size={16} color="#4f7ef0" /> Live System & Observability Diagnostics
              </div>
              <div className="card-subtitle">Real-time health of cache, event bus, and API latency</div>
            </div>
            <button className="btn btn-sm btn-primary" onClick={openMetricsViewer}>
              Inspect Prometheus /metrics
            </button>
          </div>
          <div className="grid-3">
            <div className="event-row">
              <span className="dim small">Cache Adapter</span>
              <strong className="mono">{dashboard.system_health.cache.backend} · {dashboard.system_health.cache.status}</strong>
              <span className="small muted">Hit rate {dashboard.system_health.cache.hit_rate_pct ?? 0}% ({dashboard.system_health.cache.hits ?? 0} hits / {dashboard.system_health.cache.misses ?? 0} misses)</span>
            </div>
            <div className="event-row">
              <span className="dim small">Event Bus Adapter</span>
              <strong className="mono">{dashboard.system_health.event_bus.backend} · {dashboard.system_health.event_bus.status}</strong>
              <span className="small muted">{dashboard.system_health.event_bus.published_count ?? 0} published · {dashboard.system_health.event_bus.delivered_count ?? 0} delivered</span>
            </div>
            <div className="event-row">
              <span className="dim small">API Latency</span>
              <strong className="mono">avg {dashboard.system_health.http_avg_latency_ms} ms · p95 {dashboard.system_health.http_p95_latency_ms} ms</strong>
              <span className="small muted">Rate limit sliding window active</span>
            </div>
          </div>
        </div>
      )}

      {/* Circuit Breakers + Chaos Console */}
      <div className="grid-equal">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <ShieldCheck size={16} color="#21a666" /> Circuit Breakers
              </div>
              <div className="card-subtitle">
                CLOSED → OPEN → HALF_OPEN dependency isolation
              </div>
            </div>
          </div>
          <div className="stack" style={{ gap: 10 }}>
            {overview.circuit_breakers.map((cb) => (
              <div key={cb.name} className="event-row" style={{ gap: 7 }}>
                <div className="row-between">
                  <strong className="mono">{cb.name}</strong>
                  <span className={statusBadgeClass(cb.state)}>{cb.state}</span>
                </div>
                <div className="row-between small muted">
                  <span className="mono">
                    fails={cb.total_failures} · ok={cb.total_successes} · blocked={cb.total_short_circuits}
                  </span>
                  <div className="row-gap">
                    {cb.state === "OPEN" ? (
                      <button
                        className="btn btn-sm btn-emerald"
                        onClick={() =>
                          runAction(`Reset circuit breaker ${cb.name} -> CLOSED`, () =>
                            api.resetBreaker(cb.name)
                          )
                        }
                      >
                        Reset
                      </button>
                    ) : (
                      <button
                        className="btn btn-sm btn-danger"
                        onClick={() =>
                          runAction(`Tripped circuit breaker ${cb.name} -> OPEN`, () =>
                            api.tripBreaker(cb.name)
                          )
                        }
                      >
                        Trip OPEN
                      </button>
                    )}
                  </div>
                </div>
                {cb.last_error && (
                  <div className="small" style={{ color: "#c02c40", fontWeight: 600 }}>
                    Last error: {cb.last_error}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Flame size={16} color="#d99000" /> Chaos & Fault Injection Console
              </div>
              <div className="card-subtitle">
                Trigger live retries, breaker trips, Saga rollbacks, and DLQ growth
              </div>
            </div>
          </div>
          <div className="stack" style={{ gap: 14 }}>
            <label className="field">
              <div className="row-between">
                <span>Carrier API Failure Rate (trips carrier_gateway breaker)</span>
                <span className="mono" style={{ color: "#a86b00", fontWeight: 700 }}>
                  {Math.round(overview.chaos.carrier_api_fail_rate * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.1}
                value={overview.chaos.carrier_api_fail_rate}
                onChange={(e) =>
                  runAction(
                    `Updated carrier API fail rate to ${Math.round(Number(e.target.value) * 100)}%`,
                    () => api.updateChaos({ carrier_api_fail_rate: Number(e.target.value) })
                  )
                }
              />
            </label>

            <div className="row-between event-row" style={{ flexDirection: "row", alignItems: "center" }}>
              <div>
                <div style={{ fontWeight: 700 }}>Force Next Consumer Failures</div>
                <div className="small dim">
                  Queued failures: <strong className="mono">{overview.chaos.consumer_fail_next_count}</strong>{" "}
                  (next orders retry & land in DLQ)
                </div>
              </div>
              <button
                className="btn btn-sm btn-danger"
                onClick={() =>
                  runAction("Armed 4 consecutive transient consumer failures", () =>
                    api.updateChaos({ consumer_fail_next_count: 4 })
                  )
                }
              >
                <Zap size={13} /> Inject 4 Failures
              </button>
            </div>

            <div className="row-between event-row" style={{ flexDirection: "row", alignItems: "center" }}>
              <div>
                <div style={{ fontWeight: 700 }}>Simulate Global Inventory Shortage</div>
                <div className="small dim">
                  Forces Saga compensating rollback (CANCELLED + INVENTORY_RELEASED)
                </div>
              </div>
              <button
                className={`btn btn-sm ${overview.chaos.force_inventory_shortage ? "btn-danger" : ""}`}
                onClick={() =>
                  runAction(
                    `Force inventory shortage: ${!overview.chaos.force_inventory_shortage ? "ON" : "OFF"}`,
                    () =>
                      api.updateChaos({
                        force_inventory_shortage: !overview.chaos.force_inventory_shortage,
                      })
                  )
                }
              >
                {overview.chaos.force_inventory_shortage ? "ON (Disable)" : "OFF (Enable)"}
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Subtabs */}
      <div className="card">
        <div className="row-between" style={{ flexWrap: "wrap", marginBottom: 14 }}>
          <div className="tabs" style={{ flexWrap: "wrap" }}>
            <button className={`tab-btn ${subTab === "dlq" ? "active" : ""}`} onClick={() => setSubTab("dlq")}>
              DLQ ({openDlq.length} open)
            </button>
            <button className={`tab-btn ${subTab === "outbox" ? "active" : ""}`} onClick={() => setSubTab("outbox")}>
              Outbox ({outbox.length})
            </button>
            <button className={`tab-btn ${subTab === "audit" ? "active" : ""}`} onClick={() => setSubTab("audit")}>
              Audit ({events.length})
            </button>
            <button className={`tab-btn ${subTab === "idempotency" ? "active" : ""}`} onClick={() => setSubTab("idempotency")}>
              Idempotency Keys
            </button>
            <button className={`tab-btn ${subTab === "processed" ? "active" : ""}`} onClick={() => setSubTab("processed")}>
              Consumer Dedup
            </button>
          </div>
          {subTab === "dlq" && openDlq.length > 0 && (
            <button
              className="btn btn-primary btn-sm"
              onClick={() => runAction(`Replayed ${openDlq.length} DLQ messages`, () => api.replayAllDlq())}
            >
              <RotateCcw size={13} /> Replay All Open
            </button>
          )}
          {subTab === "outbox" && (
            <button
              className="btn btn-sm"
              onClick={() => runAction("Flushed pending outbox relay", () => api.flushOutbox())}
            >
              <RefreshCw size={13} /> Flush Outbox Relay
            </button>
          )}
        </div>

        {subTab === "dlq" && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>DLQ ID</th>
                  <th>Topic / Event</th>
                  <th>Error</th>
                  <th>Retries</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {dlq.map((row) => (
                  <Fragment key={row.dlq_id}>
                    <tr>
                      <td
                        className="mono"
                        style={{ fontWeight: 700, cursor: "pointer", color: "#2b5bd7" }}
                        onClick={() => setExpandedDlq(expandedDlq === row.dlq_id ? null : row.dlq_id)}
                      >
                        {row.dlq_id}
                      </td>
                      <td>
                        <div className="mono small">{row.event_type}</div>
                        <div className="dim small mono">{row.topic} · key={row.partition_key}</div>
                      </td>
                      <td>
                        <div style={{ color: "#c02c40", fontWeight: 700 }}>{row.error_type}</div>
                        <div className="dim small">{row.error_message.slice(0, 72)}</div>
                      </td>
                      <td className="mono">{row.retry_count}</td>
                      <td><span className={statusBadgeClass(row.status)}>{row.status}</span></td>
                      <td>
                        {row.status === "OPEN" ? (
                          <div className="row-gap">
                            <button
                              className="btn btn-sm btn-emerald"
                              onClick={() => runAction(`Replayed ${row.dlq_id}`, () => api.replayDlq(row.dlq_id))}
                            >
                              <RotateCcw size={12} /> Replay
                            </button>
                            <button
                              className="btn btn-sm btn-danger"
                              onClick={() => runAction(`Discarded ${row.dlq_id}`, () => api.discardDlq(row.dlq_id))}
                            >
                              <Trash2 size={12} />
                            </button>
                          </div>
                        ) : (
                          <span className="dim small mono">{formatTime(row.replayed_at)}</span>
                        )}
                      </td>
                    </tr>
                    {expandedDlq === row.dlq_id && (
                      <tr>
                        <td colSpan={6}>
                          <pre className="pre-box">{JSON.stringify(row.payload, null, 2)}</pre>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {subTab === "outbox" && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Event ID</th>
                  <th>Topic</th>
                  <th>Event Type</th>
                  <th>Aggregate</th>
                  <th>Status</th>
                  <th>Retries</th>
                  <th>Published</th>
                </tr>
              </thead>
              <tbody>
                {outbox.map((row) => (
                  <tr key={row.event_id}>
                    <td className="mono small">{row.event_id}</td>
                    <td className="mono small muted">{row.topic}</td>
                    <td className="mono small">{row.event_type}</td>
                    <td className="mono small">{row.aggregate_id}</td>
                    <td><span className={statusBadgeClass(row.status)}>{row.status}</span></td>
                    <td className="mono">{row.retry_count}</td>
                    <td className="mono dim small">{formatTime(row.published_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {subTab === "audit" && (
          <div className="event-feed" style={{ maxHeight: 380 }}>
            {events.map((ev) => (
              <div key={ev.id} className="event-row">
                <div className="row-between">
                  <div className="row-gap">
                    <span className={statusBadgeClass(ev.status)}>{ev.status}</span>
                    <span className="mono small">{ev.event_type}</span>
                    <span className="mono dim small">({ev.topic})</span>
                  </div>
                  <span className="mono dim small">{formatTime(ev.created_at)}</span>
                </div>
                <div className="small muted">{ev.summary}</div>
              </div>
            ))}
          </div>
        )}

        {subTab === "idempotency" && (
          idemRows.length === 0 ? (
            <div className="muted small">No `Idempotency-Key` records yet — create an order from Orders & Saga to inspect SHA-256 request hashes.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Idempotency Key</th>
                    <th>Endpoint</th>
                    <th>SHA-256 Hash</th>
                    <th>Status</th>
                    <th>Created</th>
                    <th>Expires</th>
                  </tr>
                </thead>
                <tbody>
                  {idemRows.map((r) => (
                    <tr key={r.key}>
                      <td className="mono small" style={{ fontWeight: 700 }}>{r.key}</td>
                      <td className="mono small">{r.method} {r.path}</td>
                      <td className="mono small muted">{r.request_hash}</td>
                      <td><span className="badge badge-emerald mono">{r.status_code}</span></td>
                      <td className="mono dim small">{formatTime(r.created_at)}</td>
                      <td className="mono dim small">{formatTime(r.expires_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}

        {subTab === "processed" && (
          procRows.length === 0 ? (
            <div className="muted small">No deduplicated consumer events yet.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Event ID</th>
                    <th>Consumer Group</th>
                    <th>Topic</th>
                    <th>Processed At</th>
                  </tr>
                </thead>
                <tbody>
                  {procRows.map((r) => (
                    <tr key={r.id}>
                      <td className="mono small" style={{ fontWeight: 700 }}>{r.event_id}</td>
                      <td className="mono small muted">{r.consumer_group}</td>
                      <td className="mono small">{r.topic}</td>
                      <td className="mono dim small">{formatTime(r.processed_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        )}
      </div>

      {/* Live Prometheus Metrics Modal */}
      {metricsModal !== null && (
        <div className="modal-backdrop" onClick={() => setMetricsModal(null)}>
          <div className="modal" style={{ width: "min(760px, 100%)", maxHeight: "84vh" }} onClick={(e) => e.stopPropagation()}>
            <div className="row-between">
              <div style={{ fontSize: 17, fontWeight: 700, fontFamily: "var(--font-display)" }}>
                Live Prometheus Exposition (`/metrics`)
              </div>
              <button className="btn btn-sm" onClick={() => setMetricsModal(null)}>
                <X size={14} />
              </button>
            </div>
            <pre className="pre-box" style={{ maxHeight: "62vh", overflowY: "auto" }}>
              {metricsModal}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
