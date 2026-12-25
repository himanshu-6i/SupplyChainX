import { CheckCircle2, PackagePlus, Plus, X, Zap } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { formatINR, formatTime, statusBadgeClass } from "../components/badges";
import type { ConcurrencyDemoResult, InventoryReservation, InventoryRow, Warehouse } from "../types";

interface InventoryPageProps {
  rows: InventoryRow[];
  warehouses: Warehouse[];
  cacheHitRate?: number;
  onRefresh: () => void;
}

export function InventoryPage({ rows, warehouses, cacheHitRate, onRefresh }: InventoryPageProps) {
  const [subTab, setSubTab] = useState<"stock" | "reservations" | "occ">("stock");
  const [whFilter, setWhFilter] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [restockTarget, setRestockTarget] = useState<InventoryRow | null>(null);
  const [restockQty, setRestockQty] = useState(50);

  // Add SKU modal state
  const [skuModal, setSkuModal] = useState(false);
  const [newSkuCode, setNewSkuCode] = useState("SKU-DRN-601");
  const [newSkuName, setNewSkuName] = useState("Smart Parcel Sensor Pod");
  const [newSkuCategory, setNewSkuCategory] = useState("Electronics");
  const [newSkuPrice, setNewSkuPrice] = useState(2999);
  const [newSkuStock, setNewSkuStock] = useState(120);

  // Reservations & OCC lab state
  const [reservations, setReservations] = useState<InventoryReservation[]>([]);
  const [buyers, setBuyers] = useState(10);
  const [stockRace, setStockRace] = useState(5);
  const [runningRace, setRunningRace] = useState(false);
  const [raceResult, setRaceResult] = useState<ConcurrencyDemoResult | null>(null);

  useEffect(() => {
    if (subTab === "reservations") {
      api.reservations().then(setReservations).catch(() => undefined);
    }
  }, [subTab, rows]);

  const filtered = rows.filter((r) => {
    if (whFilter && r.warehouse_code !== whFilter) return false;
    if (lowOnly && !r.is_low_stock) return false;
    return true;
  });

  async function confirmRestock() {
    if (!restockTarget) return;
    await api.restock(restockTarget.warehouse_code, restockTarget.sku_code, restockQty);
    setBanner(
      `Restocked +${restockQty} of ${restockTarget.sku_code} at ${restockTarget.warehouse_code} and invalidated cache prefix.`
    );
    setRestockTarget(null);
    onRefresh();
  }

  async function handleAddSku() {
    try {
      await api.createSku({
        sku_code: newSkuCode,
        name: newSkuName,
        category: newSkuCategory,
        unit_price: newSkuPrice,
        initial_stock: newSkuStock,
      });
      setBanner(`Added SKU ${newSkuCode.toUpperCase()} across all ${warehouses.length} warehouses (${newSkuStock} units each).`);
      setSkuModal(false);
      onRefresh();
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Failed to add SKU");
    }
  }

  async function runFlashSale() {
    setRunningRace(true);
    try {
      const res = await api.runConcurrencyDemo({
        total_buyers: buyers,
        available_stock: stockRace,
        qty_per_buyer: 1,
      });
      setRaceResult(res);
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "OCC stress test failed");
    } finally {
      setRunningRace(false);
    }
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {banner && (
        <div className="banner banner-emerald">
          <span>{banner}</span>
          <button className="btn btn-sm" onClick={() => setBanner(null)}>
            <X size={13} />
          </button>
        </div>
      )}

      <div className="row-between" style={{ flexWrap: "wrap" }}>
        <div className="tabs">
          <button className={`tab-btn ${subTab === "stock" ? "active" : ""}`} onClick={() => setSubTab("stock")}>
            Stock Matrix ({rows.length})
          </button>
          <button className={`tab-btn ${subTab === "reservations" ? "active" : ""}`} onClick={() => setSubTab("reservations")}>
            Reservations Ledger
          </button>
          <button className={`tab-btn ${subTab === "occ" ? "active" : ""}`} onClick={() => setSubTab("occ")}>
            Flash-Sale OCC Lab
          </button>
        </div>
        <div className="row-gap">
          <span className="badge badge-cyan mono">
            Cache-Aside Hit Rate: {cacheHitRate ?? 0}%
          </span>
          {subTab === "stock" && (
            <button className="btn btn-primary btn-sm" onClick={() => setSkuModal(true)}>
              <Plus size={14} /> Add SKU
            </button>
          )}
        </div>
      </div>

      {subTab === "stock" && (
        <div className="card">
          <div className="toolbar" style={{ marginBottom: 14 }}>
            <select value={whFilter} onChange={(e) => setWhFilter(e.target.value)}>
              <option value="">All Warehouses ({warehouses.length})</option>
              {warehouses.map((w) => (
                <option key={w.code} value={w.code}>
                  {w.code} — {w.city}
                </option>
              ))}
            </select>
            <label className="row-gap small muted" style={{ cursor: "pointer" }}>
              <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} />
              Low-stock alerts only
            </label>
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Warehouse</th>
                  <th>SKU</th>
                  <th>Category</th>
                  <th>Unit Price</th>
                  <th>Available</th>
                  <th>Reserved</th>
                  <th>Threshold</th>
                  <th>Status</th>
                  <th>OCC Ver</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <strong className="mono">{r.warehouse_code}</strong>
                      <div className="dim small">{r.city}</div>
                    </td>
                    <td>
                      <div className="mono" style={{ fontWeight: 700 }}>{r.sku_code}</div>
                      <div className="muted small">{r.sku_name}</div>
                    </td>
                    <td><span className="badge badge-slate">{r.category}</span></td>
                    <td className="mono">{formatINR(r.unit_price)}</td>
                    <td className="mono" style={{ fontWeight: 700, color: r.is_low_stock ? "#a86b00" : "#16794a" }}>
                      {r.available_qty}
                    </td>
                    <td className="mono muted">{r.reserved_qty}</td>
                    <td className="mono dim">{r.reorder_threshold}</td>
                    <td>
                      {r.is_low_stock ? (
                        <span className="badge badge-amber">LOW STOCK</span>
                      ) : (
                        <span className="badge badge-emerald">HEALTHY</span>
                      )}
                    </td>
                    <td className="mono dim">v{r.version}</td>
                    <td>
                      <button
                        className="btn btn-sm btn-emerald"
                        onClick={() => {
                          setRestockTarget(r);
                          setRestockQty(50);
                        }}
                      >
                        <PackagePlus size={13} /> Restock
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {subTab === "reservations" && (
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">Inventory Reservation Ledger</div>
              <div className="card-subtitle">Tracks RESERVED → COMMITTED / RELEASED Saga stock locks</div>
            </div>
            <button className="btn btn-sm" onClick={() => api.reservations().then(setReservations)}>
              Refresh Ledger
            </button>
          </div>
          {reservations.length === 0 ? (
            <div className="muted small">No live reservations yet — place an order or spawn a fleet wave to see live Saga locks.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Reservation ID</th>
                    <th>Order ID</th>
                    <th>Warehouse</th>
                    <th>SKU</th>
                    <th>Qty</th>
                    <th>Status</th>
                    <th>Created</th>
                  </tr>
                </thead>
                <tbody>
                  {reservations.map((r) => (
                    <tr key={r.reservation_id}>
                      <td className="mono small" style={{ fontWeight: 700 }}>{r.reservation_id}</td>
                      <td className="mono small">{r.order_id}</td>
                      <td className="mono small">{r.warehouse_code}</td>
                      <td className="mono small">{r.sku_code}</td>
                      <td className="mono">{r.qty}</td>
                      <td><span className={statusBadgeClass(r.status)}>{r.status}</span></td>
                      <td className="mono dim small">{formatTime(r.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {subTab === "occ" && (
        <div className="card stack" style={{ gap: 16 }}>
          <div className="row-between" style={{ flexWrap: "wrap" }}>
            <div>
              <div className="card-title">
                <Zap size={17} color="#d99000" /> Live Flash-Sale Concurrency Lab (Optimistic Locking)
              </div>
              <div className="card-subtitle">
                Fires real parallel DB threads racing for limited stock using version compare-and-swap (CAS)
              </div>
            </div>
          </div>

          <div className="grid-equal">
            <label className="field">
              Concurrent Buyers ({buyers} threads)
              <input type="range" min={4} max={20} value={buyers} onChange={(e) => setBuyers(Number(e.target.value))} />
            </label>
            <label className="field">
              Available Units ({stockRace} in stock)
              <input type="range" min={1} max={12} value={stockRace} onChange={(e) => setStockRace(Number(e.target.value))} />
            </label>
          </div>

          <div>
            <button className="btn btn-primary" onClick={runFlashSale} disabled={runningRace}>
              <Zap size={14} /> {runningRace ? "Running Concurrent Threads..." : `Run ${buyers}-Buyer Race for ${stockRace} Units`}
            </button>
          </div>

          {raceResult && (
            <div className="stack" style={{ gap: 14 }}>
              <div className={`banner ${raceResult.invariant_held ? "banner-emerald" : "banner-rose"}`}>
                <span className="row-gap">
                  <CheckCircle2 size={16} />
                  <strong>
                    {raceResult.invariant_held ? "INVARIANT HELD — ZERO OVERSELLING!" : "INVARIANT BROKEN"}
                  </strong>
                  <span>
                    ({raceResult.winners} reserved, {raceResult.rejected} rejected, {raceResult.oversold_units} oversold, {raceResult.occ_retries_detected} CAS lock retries)
                  </span>
                </span>
              </div>

              <div className="kpi-grid">
                <div className="kpi-card">
                  <span className="kpi-top">Winners / Expected</span>
                  <div className="kpi-value" style={{ fontSize: 22, color: "#16794a" }}>
                    {raceResult.winners} / {raceResult.expected_winners}
                  </div>
                </div>
                <div className="kpi-card">
                  <span className="kpi-top">Rejected Cleanly</span>
                  <div className="kpi-value" style={{ fontSize: 22 }}>{raceResult.rejected}</div>
                </div>
                <div className="kpi-card">
                  <span className="kpi-top">Oversold Units</span>
                  <div className="kpi-value" style={{ fontSize: 22, color: "#16794a" }}>{raceResult.oversold_units}</div>
                </div>
                <div className="kpi-card">
                  <span className="kpi-top">OCC Version / Retries</span>
                  <div className="kpi-value" style={{ fontSize: 22 }}>
                    v{raceResult.final_version} ({raceResult.occ_retries_detected})
                  </div>
                </div>
              </div>

              <div className="row-gap">
                {raceResult.attempts.map((a) => (
                  <span
                    key={a.order_id}
                    className={`badge ${a.outcome === "RESERVED" ? "badge-emerald" : "badge-rose"} mono`}
                  >
                    {a.order_id.slice(-2)}: {a.outcome}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {restockTarget && (
        <div className="modal-backdrop" onClick={() => setRestockTarget(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="row-between">
              <div style={{ fontSize: 17, fontWeight: 700, fontFamily: "var(--font-display)" }}>
                Restock {restockTarget.sku_code}
              </div>
              <button className="btn btn-sm" onClick={() => setRestockTarget(null)}><X size={14} /></button>
            </div>
            <div className="small muted">
              Warehouse: <strong className="mono">{restockTarget.warehouse_code}</strong> · Current available:{" "}
              <strong className="mono">{restockTarget.available_qty}</strong> · Version:{" "}
              <strong className="mono">v{restockTarget.version}</strong>
            </div>
            <label className="field">
              Quantity to Add
              <input type="number" min={1} max={10000} value={restockQty} onChange={(e) => setRestockQty(Number(e.target.value))} />
            </label>
            <div className="row-between">
              <span className="small dim">Emits INVENTORY_RESTOCKED & invalidates cache</span>
              <div className="row-gap">
                <button className="btn" onClick={() => setRestockTarget(null)}>Cancel</button>
                <button className="btn btn-primary" onClick={confirmRestock}>Confirm Restock</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {skuModal && (
        <div className="modal-backdrop" onClick={() => setSkuModal(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="row-between">
              <div style={{ fontSize: 17, fontWeight: 700, fontFamily: "var(--font-display)" }}>
                Add New SKU to Catalog
              </div>
              <button className="btn btn-sm" onClick={() => setSkuModal(false)}><X size={14} /></button>
            </div>
            <div className="grid-equal">
              <label className="field">
                SKU Code
                <input className="mono" value={newSkuCode} onChange={(e) => setNewSkuCode(e.target.value)} />
              </label>
              <label className="field">
                Category
                <input value={newSkuCategory} onChange={(e) => setNewSkuCategory(e.target.value)} />
              </label>
              <label className="field">
                Product Name
                <input value={newSkuName} onChange={(e) => setNewSkuName(e.target.value)} />
              </label>
              <label className="field">
                Unit Price (INR)
                <input type="number" value={newSkuPrice} onChange={(e) => setNewSkuPrice(Number(e.target.value))} />
              </label>
              <label className="field">
                Initial Stock (per warehouse)
                <input type="number" value={newSkuStock} onChange={(e) => setNewSkuStock(Number(e.target.value))} />
              </label>
            </div>
            <div className="row-between">
              <span className="small dim">Provisions stock row across all {warehouses.length} hubs</span>
              <div className="row-gap">
                <button className="btn" onClick={() => setSkuModal(false)}>Cancel</button>
                <button className="btn btn-primary" onClick={handleAddSku}>Create SKU</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
