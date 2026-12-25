import { PackagePlus, TrendingUp } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { statusBadgeClass } from "../components/badges";
import { ForecastChart } from "../components/ForecastChart";
import type { ForecastOverviewItem, SkuForecastDetail, Warehouse } from "../types";

export function ForecastingPage({
  warehouses,
  onInventoryChanged,
}: {
  warehouses: Warehouse[];
  onInventoryChanged: () => void;
}) {
  const [overview, setOverview] = useState<ForecastOverviewItem[]>([]);
  const [selectedSku, setSelectedSku] = useState<string>("");
  const [warehouseCode, setWarehouseCode] = useState<string>("");
  const [horizon, setHorizon] = useState(14);
  const [serviceLevel, setServiceLevel] = useState(0.95);
  const [detail, setDetail] = useState<SkuForecastDetail | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function refreshOverview() {
    api.forecastOverview(horizon).then((items) => {
      setOverview(items);
      if (!selectedSku && items.length) {
        setSelectedSku(items[0].sku_code);
      }
    });
  }

  useEffect(() => {
    refreshOverview();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [horizon]);

  useEffect(() => {
    if (!selectedSku) return;
    setError(null);
    api
      .skuForecast(selectedSku, horizon, serviceLevel, warehouseCode || undefined)
      .then(setDetail)
      .catch((err) => {
        setError(err instanceof Error ? err.message : "No demand history for this warehouse");
      });
  }, [selectedSku, horizon, serviceLevel, warehouseCode]);

  async function handleAutoReplenish(skuCode: string, qty: number) {
    const targetWh = warehouseCode || warehouses[0]?.code || "WH-BOM";
    const orderQty = Math.max(10, qty);
    await api.restock(targetWh, skuCode, orderQty);
    setBanner(`Auto-replenished +${orderQty} units of ${skuCode} at ${targetWh} — refreshing risk matrix!`);
    onInventoryChanged();
    refreshOverview();
    api
      .skuForecast(skuCode, horizon, serviceLevel, warehouseCode || undefined)
      .then(setDetail)
      .catch(() => undefined);
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {banner && (
        <div className="banner banner-emerald">
          <span>{banner}</span>
          <button className="btn btn-sm" onClick={() => setBanner(null)}>Dismiss</button>
        </div>
      )}
      {error && (
        <div className="banner banner-rose">
          <span>{error} — Try selecting &quot;All Warehouses&quot; or one of the primary hubs (WH-BOM / WH-DEL / WH-BLR).</span>
        </div>
      )}

      <div className="card">
        <div className="row-between" style={{ flexWrap: "wrap", marginBottom: 14 }}>
          <div>
            <div className="card-title">
              <TrendingUp size={16} color="#4f7ef0" />{" "}
              {detail ? `${detail.sku_code} — ${detail.sku_name}` : "Holt-Winters Demand Forecast"}
            </div>
            <div className="card-subtitle">
              Model: <strong className="mono">{detail?.model ?? "holt_winters_additive_weekly"}</strong> · Holdout backtesting & ROP calculation
            </div>
          </div>
          <div className="toolbar">
            <select value={selectedSku} onChange={(e) => setSelectedSku(e.target.value)}>
              {overview.map((it) => (
                <option key={it.sku_code} value={it.sku_code}>
                  {it.sku_code} ({it.stockout_risk})
                </option>
              ))}
            </select>
            <select value={warehouseCode} onChange={(e) => setWarehouseCode(e.target.value)}>
              <option value="">All Warehouses</option>
              {warehouses.map((w) => (
                <option key={w.code} value={w.code}>
                  {w.code} — {w.city}
                </option>
              ))}
            </select>
            <select value={horizon} onChange={(e) => setHorizon(Number(e.target.value))}>
              <option value={7}>7-day horizon</option>
              <option value={14}>14-day horizon</option>
              <option value={28}>28-day horizon</option>
            </select>
            <select value={serviceLevel} onChange={(e) => setServiceLevel(Number(e.target.value))}>
              <option value={0.9}>90% service level</option>
              <option value={0.95}>95% service level</option>
              <option value={0.99}>99% service level</option>
            </select>
          </div>
        </div>

        {detail && (
          <div className="stack" style={{ gap: 14 }}>
            <ForecastChart detail={detail} />
            <div className="kpi-grid">
              <div className="kpi-card">
                <span className="kpi-top">Stockout Risk</span>
                <div>
                  <span className={statusBadgeClass(detail.stockout_risk)}>{detail.stockout_risk}</span>
                </div>
                <span className="kpi-hint">{detail.days_of_supply} days of supply</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-top">Avg Daily Forecast</span>
                <div className="kpi-value" style={{ fontSize: 22 }}>
                  {detail.avg_daily_forecast}
                </div>
                <span className="kpi-hint">Total {detail.total_horizon_demand} units ({detail.horizon_days}d)</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-top">Reorder Point (ROP)</span>
                <div className="kpi-value" style={{ fontSize: 22 }}>
                  {detail.reorder_point}
                </div>
                <span className="kpi-hint">Safety stock: {detail.safety_stock} units</span>
              </div>
              <div className="kpi-card">
                <span className="kpi-top">Suggested PO Qty</span>
                <div className="kpi-value" style={{ fontSize: 22, color: "#2b5bd7" }}>
                  {detail.recommended_order_qty}
                </div>
                {detail.recommended_order_qty > 0 ? (
                  <button
                    className="btn btn-sm btn-emerald"
                    style={{ width: "fit-content" }}
                    onClick={() => handleAutoReplenish(detail.sku_code, detail.recommended_order_qty)}
                  >
                    <PackagePlus size={12} /> Auto-Replenish
                  </button>
                ) : (
                  <span className="kpi-hint">Available now: {detail.current_available} units</span>
                )}
              </div>
              <div className="kpi-card">
                <span className="kpi-top">Holdout Backtest MAPE</span>
                <div className="kpi-value" style={{ fontSize: 22, color: "#16794a" }}>
                  {detail.backtest_mape_pct}%
                </div>
                <span className="kpi-hint">
                  vs {detail.moving_avg_baseline_mape_pct}% MA baseline (RMSE {detail.backtest_rmse})
                </span>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-header">
          <div className="card-title">All-SKU Replenishment & Stockout Risk Matrix</div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>SKU</th>
                <th>Category</th>
                <th>Risk</th>
                <th>Available</th>
                <th>Avg/Day</th>
                <th>Safety Stock</th>
                <th>ROP</th>
                <th>Days Supply</th>
                <th>Rec. PO Qty</th>
                <th>MAPE</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {overview.map((row) => (
                <tr
                  key={row.sku_code}
                  onClick={() => setSelectedSku(row.sku_code)}
                  style={{
                    cursor: "pointer",
                    background: selectedSku === row.sku_code ? "#e8f1ff" : undefined,
                  }}
                >
                  <td>
                    <strong className="mono">{row.sku_code}</strong>
                    <div className="dim small">{row.sku_name}</div>
                  </td>
                  <td><span className="badge badge-slate">{row.category}</span></td>
                  <td><span className={statusBadgeClass(row.stockout_risk)}>{row.stockout_risk}</span></td>
                  <td className="mono">{row.current_available}</td>
                  <td className="mono">{row.avg_daily_forecast}</td>
                  <td className="mono muted">{row.safety_stock}</td>
                  <td className="mono">{row.reorder_point}</td>
                  <td className="mono">{row.days_of_supply}d</td>
                  <td className="mono" style={{ color: row.recommended_order_qty > 0 ? "#2b5bd7" : "#7b8db5", fontWeight: 700 }}>
                    {row.recommended_order_qty}
                  </td>
                  <td className="mono dim">{row.backtest_mape_pct}%</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    {row.recommended_order_qty > 0 ? (
                      <button
                        className="btn btn-sm btn-emerald"
                        onClick={() => handleAutoReplenish(row.sku_code, row.recommended_order_qty)}
                      >
                        <PackagePlus size={12} /> Order PO
                      </button>
                    ) : (
                      <span className="dim small">Stocked</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
