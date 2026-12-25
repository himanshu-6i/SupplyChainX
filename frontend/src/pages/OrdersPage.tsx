import { Copy, Eye, Plus, Search, X, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { formatINR, formatTime, statusBadgeClass } from "../components/badges";
import type { HubGraph, Order, OrderDetailResponse, SKU, Warehouse } from "../types";

interface OrdersPageProps {
  orders: Order[];
  warehouses: Warehouse[];
  skus: SKU[];
  hubGraph: HubGraph | null;
  initialSearch?: string;
  onRefresh: () => void;
}

export function OrdersPage({
  orders,
  warehouses,
  skus,
  hubGraph,
  initialSearch = "",
  onRefresh,
}: OrdersPageProps) {
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState(initialSearch);
  useEffect(() => {
    setSearch(initialSearch);
  }, [initialSearch]);

  const [modalOpen, setModalOpen] = useState(false);
  const [detail, setDetail] = useState<OrderDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [banner, setBanner] = useState<{ kind: "emerald" | "rose" | "cyan"; text: string } | null>(null);

  // Create form state
  const [customerName, setCustomerName] = useState("Rohan Kapoor");
  const [customerEmail, setCustomerEmail] = useState("rohan.kapoor@fastcart.in");
  const [warehouseCode, setWarehouseCode] = useState(warehouses[0]?.code ?? "WH-BOM");
  const [destHub, setDestHub] = useState("WH-DEL");
  const [priority, setPriority] = useState<"STANDARD" | "EXPRESS" | "PRIME">("EXPRESS");
  const [skuCode, setSkuCode] = useState(skus[0]?.sku_code ?? "SKU-ELC-101");
  const [qty, setQty] = useState(2);
  const [idemKey, setIdemKey] = useState(() => `idem-${Date.now()}`);
  const [submitting, setSubmitting] = useState(false);

  const filtered = orders.filter((o) => {
    if (statusFilter && o.status !== statusFilter) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      return (
        o.order_id.toLowerCase().includes(q) ||
        o.customer_name.toLowerCase().includes(q) ||
        o.destination_city.toLowerCase().includes(q)
      );
    }
    return true;
  });

  async function openDetail(orderId: string) {
    setDetailLoading(true);
    try {
      const res = await api.orderDetail(orderId);
      setDetail(res);
    } catch (err) {
      setBanner({ kind: "rose", text: err instanceof Error ? err.message : "Could not load order" });
    } finally {
      setDetailLoading(false);
    }
  }

  async function submitOrder(reuseKey: boolean) {
    setSubmitting(true);
    try {
      const key = reuseKey ? idemKey : `idem-${Date.now()}`;
      if (!reuseKey) setIdemKey(key);
      const res = await api.createOrder(
        {
          customer_name: customerName,
          customer_email: customerEmail,
          warehouse_code: warehouseCode,
          destination_hub_code: destHub,
          priority,
          items: [{ sku_code: skuCode, qty }],
        },
        key
      );
      setBanner({
        kind: res.replayed ? "cyan" : "emerald",
        text: res.replayed
          ? `Idempotency replay verified! Duplicate POST returned cached ${res.order.order_id} (X-Idempotency-Replay: true, cid=${res.correlationId})`
          : `Created ${res.order.order_id} in PENDING state + queued ORDER_CREATED in Outbox (cid=${res.correlationId}). Saga will auto-reserve inventory & dispatch!`,
      });
      onRefresh();
    } catch (err) {
      setBanner({ kind: "rose", text: err instanceof Error ? err.message : "Failed to create order" });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCancel(orderId: string) {
    try {
      await api.cancelOrder(orderId);
      setBanner({
        kind: "cyan",
        text: `Cancelled ${orderId} — Saga compensation released reserved inventory and freed assigned vehicle.`,
      });
      if (detail?.order.order_id === orderId) {
        openDetail(orderId);
      }
      onRefresh();
    } catch (err) {
      setBanner({ kind: "rose", text: err instanceof Error ? err.message : "Cancel failed" });
    }
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {banner && (
        <div className={`banner banner-${banner.kind}`}>
          <span>{banner.text}</span>
          <button className="btn btn-sm" onClick={() => setBanner(null)}>
            <X size={13} />
          </button>
        </div>
      )}

      <div className="card">
        <div className="row-between" style={{ flexWrap: "wrap", marginBottom: 14 }}>
          <div className="toolbar">
            <div style={{ position: "relative" }}>
              <Search
                size={14}
                style={{ position: "absolute", left: 11, top: 10, color: "#7b8db5" }}
              />
              <input
                placeholder="Search order ID, customer, city..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                style={{ paddingLeft: 32, width: 260 }}
              />
            </div>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">All Statuses</option>
              <option value="PENDING">PENDING</option>
              <option value="INVENTORY_RESERVED">INVENTORY_RESERVED</option>
              <option value="CONFIRMED">CONFIRMED</option>
              <option value="IN_TRANSIT">IN_TRANSIT</option>
              <option value="DELIVERED">DELIVERED</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
            <span className="badge badge-slate mono">{filtered.length} orders</span>
          </div>
          <button
            className="btn btn-primary"
            onClick={() => {
              setIdemKey(`idem-${Date.now()}`);
              setModalOpen(true);
            }}
          >
            <Plus size={15} /> Create Order
          </button>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Order ID</th>
                <th>Customer</th>
                <th>Corridor</th>
                <th>Items</th>
                <th>Priority</th>
                <th>Total</th>
                <th>Status</th>
                <th>Ver</th>
                <th>Created</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((o) => (
                <tr key={o.order_id}>
                  <td
                    className="mono"
                    style={{ fontWeight: 700, color: "#2b5bd7", cursor: "pointer" }}
                    onClick={() => openDetail(o.order_id)}
                  >
                    {o.order_id}
                  </td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{o.customer_name}</div>
                    <div className="dim small">{o.customer_email}</div>
                  </td>
                  <td className="mono small">
                    {o.warehouse_code} → {o.destination_hub_code}
                  </td>
                  <td className="mono small">
                    {o.items.map((i) => `${i.sku_code} ×${i.qty}`).join(", ")}
                  </td>
                  <td>
                    <span className={statusBadgeClass(o.priority)}>{o.priority}</span>
                  </td>
                  <td className="mono">{formatINR(o.total_amount)}</td>
                  <td>
                    <span className={statusBadgeClass(o.status)}>{o.status}</span>
                    {o.failure_reason && (
                      <div className="small" style={{ color: "#c02c40", marginTop: 2, fontWeight: 600 }}>
                        {o.failure_reason.slice(0, 48)}
                      </div>
                    )}
                  </td>
                  <td className="mono dim">v{o.version}</td>
                  <td className="mono dim small">{formatTime(o.created_at)}</td>
                  <td>
                    <div className="row-gap">
                      <button className="btn btn-sm" onClick={() => openDetail(o.order_id)} title="Inspect full aggregate">
                        <Eye size={13} /> Details
                      </button>
                      {o.status !== "DELIVERED" && o.status !== "CANCELLED" && (
                        <button
                          className="btn btn-danger btn-sm"
                          onClick={() => handleCancel(o.order_id)}
                        >
                          <XCircle size={13} /> Cancel
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Create Order Modal */}
      {modalOpen && (
        <div className="modal-backdrop" onClick={() => setModalOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="row-between">
              <div>
                <div style={{ fontSize: 18, fontWeight: 700, fontFamily: "var(--font-display)" }}>
                  Create Idempotent Order
                </div>
                <div className="small muted">
                  Persists Order + Transactional Outbox event atomically in one DB transaction
                </div>
              </div>
              <button className="btn btn-sm" onClick={() => setModalOpen(false)}>
                <X size={14} />
              </button>
            </div>

            <div className="grid-equal">
              <label className="field">
                Customer Name
                <input value={customerName} onChange={(e) => setCustomerName(e.target.value)} />
              </label>
              <label className="field">
                Customer Email
                <input value={customerEmail} onChange={(e) => setCustomerEmail(e.target.value)} />
              </label>
              <label className="field">
                Origin Warehouse
                <select value={warehouseCode} onChange={(e) => setWarehouseCode(e.target.value)}>
                  {warehouses.map((w) => (
                    <option key={w.code} value={w.code}>
                      {w.code} — {w.city}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Destination Hub
                <select value={destHub} onChange={(e) => setDestHub(e.target.value)}>
                  {(hubGraph?.hubs ?? []).map((h) => (
                    <option key={h.code} value={h.code}>
                      {h.code} — {h.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                SKU
                <select value={skuCode} onChange={(e) => setSkuCode(e.target.value)}>
                  {skus.map((s) => (
                    <option key={s.sku_code} value={s.sku_code}>
                      {s.sku_code} ({s.name})
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Quantity & Priority
                <div className="row-gap">
                  <input
                    type="number"
                    min={1}
                    max={200}
                    value={qty}
                    onChange={(e) => setQty(Number(e.target.value))}
                    style={{ width: 86 }}
                  />
                  <select
                    value={priority}
                    onChange={(e) => setPriority(e.target.value as "STANDARD" | "EXPRESS" | "PRIME")}
                    style={{ flex: 1 }}
                  >
                    <option value="STANDARD">STANDARD</option>
                    <option value="EXPRESS">EXPRESS</option>
                    <option value="PRIME">PRIME</option>
                  </select>
                </div>
              </label>
            </div>

            <label className="field">
              Idempotency-Key Header (click &quot;Send Duplicate Key&quot; to test safe replay)
              <input className="mono" value={idemKey} onChange={(e) => setIdemKey(e.target.value)} />
            </label>

            <div className="row-between">
              <button
                className="btn"
                disabled={submitting}
                onClick={() => submitOrder(true)}
                title="Sends the exact same Idempotency-Key to prove duplicate protection"
              >
                <Copy size={14} /> Send Duplicate Key
              </button>
              <div className="row-gap">
                <button className="btn" onClick={() => setModalOpen(false)}>
                  Close
                </button>
                <button
                  className="btn btn-primary"
                  disabled={submitting}
                  onClick={async () => {
                    await submitOrder(true);
                    setModalOpen(false);
                  }}
                >
                  {submitting ? "Submitting..." : "Place Order"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Order Aggregate Detail Modal */}
      {(detail || detailLoading) && (
        <div className="modal-backdrop" onClick={() => setDetail(null)}>
          <div className="modal" style={{ width: "min(680px, 100%)", maxHeight: "86vh", overflowY: "auto" }} onClick={(e) => e.stopPropagation()}>
            {detailLoading && !detail ? (
              <div className="muted">Loading order aggregate...</div>
            ) : detail ? (
              <>
                <div className="row-between">
                  <div>
                    <div style={{ fontSize: 18, fontWeight: 700, fontFamily: "var(--font-display)" }}>
                      Order {detail.order.order_id}
                    </div>
                    <div className="small muted">
                      {detail.order.customer_name} · {detail.order.warehouse_code} → {detail.order.destination_hub_code}
                    </div>
                  </div>
                  <div className="row-gap">
                    <span className={statusBadgeClass(detail.order.status)}>{detail.order.status}</span>
                    <button className="btn btn-sm" onClick={() => setDetail(null)}>
                      <X size={14} />
                    </button>
                  </div>
                </div>

                <div className="grid-3">
                  <div className="event-row">
                    <span className="dim small">Total Amount</span>
                    <strong className="mono">{formatINR(detail.order.total_amount)}</strong>
                  </div>
                  <div className="event-row">
                    <span className="dim small">Priority</span>
                    <strong className="mono">{detail.order.priority}</strong>
                  </div>
                  <div className="event-row">
                    <span className="dim small">Idempotency Key</span>
                    <strong className="mono small">{detail.order.idempotency_key ?? "none"}</strong>
                  </div>
                </div>

                <div>
                  <div className="small muted" style={{ fontWeight: 700, marginBottom: 6 }}>Order Items</div>
                  <div className="stack" style={{ gap: 6 }}>
                    {detail.order.items.map((item, idx) => (
                      <div key={idx} className="event-row" style={{ flexDirection: "row", justifyContent: "space-between" }}>
                        <span className="mono" style={{ fontWeight: 700 }}>{item.sku_code}</span>
                        <span className="mono small">Qty {item.qty} × {formatINR(item.unit_price)}</span>
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="small muted" style={{ fontWeight: 700, marginBottom: 6 }}>
                    Linked Shipment ({detail.shipment ? detail.shipment.shipment_id : "Pending dispatch"})
                  </div>
                  {detail.shipment ? (
                    <div className="event-row">
                      <div className="row-between">
                        <span className="mono" style={{ fontWeight: 700 }}>
                          {detail.shipment.vehicle_code} · {detail.shipment.progress_pct.toFixed(0)}% complete
                        </span>
                        <span className={statusBadgeClass(detail.shipment.status)}>{detail.shipment.status}</span>
                      </div>
                      <div className="small muted">
                        Remaining {detail.shipment.remaining_distance_km} km of {detail.shipment.total_distance_km} km · CO₂ {detail.shipment.estimated_co2_kg} kg
                      </div>
                    </div>
                  ) : (
                    <div className="small dim">No shipment dispatched yet.</div>
                  )}
                </div>

                <div>
                  <div className="small muted" style={{ fontWeight: 700, marginBottom: 6 }}>
                    Inventory Reservations ({detail.reservations.length})
                  </div>
                  {detail.reservations.length ? (
                    <div className="stack" style={{ gap: 6 }}>
                      {detail.reservations.map((r) => (
                        <div key={r.reservation_id} className="event-row" style={{ flexDirection: "row", justifyContent: "space-between" }}>
                          <span className="mono small">{r.reservation_id} · {r.sku_code} ×{r.qty} @ {r.warehouse_code}</span>
                          <span className={statusBadgeClass(r.status)}>{r.status}</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="small dim">No reservations recorded (seeded historical order or pending relay).</div>
                  )}
                </div>

                <div>
                  <div className="small muted" style={{ fontWeight: 700, marginBottom: 6 }}>
                    Domain Event Timeline ({detail.events.length})
                  </div>
                  <div className="event-feed" style={{ maxHeight: 190 }}>
                    {detail.events.map((ev) => (
                      <div key={ev.id} className="event-row">
                        <div className="row-between">
                          <span className={statusBadgeClass(ev.status)}>{ev.status} · {ev.event_type}</span>
                          <span className="mono dim small">{formatTime(ev.created_at)}</span>
                        </div>
                        <div className="small muted">{ev.summary}</div>
                      </div>
                    ))}
                  </div>
                </div>

                {detail.order.status !== "DELIVERED" && detail.order.status !== "CANCELLED" && (
                  <div className="row-between">
                    <span className="small dim">Cancelling triggers Saga stock release compensation</span>
                    <button className="btn btn-danger btn-sm" onClick={() => handleCancel(detail.order.order_id)}>
                      <XCircle size={13} /> Cancel Order
                    </button>
                  </div>
                )}
              </>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
