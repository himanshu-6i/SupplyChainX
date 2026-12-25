import { MapPin, Navigation, Pause, Play, Rocket, Truck } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { formatTime, statusBadgeClass } from "../components/badges";
import { RouteMap } from "../components/RouteMap";
import type { HubGraph, Shipment, SimulatorStatus, Vehicle } from "../types";

interface ShipmentsPageProps {
  shipments: Shipment[];
  vehicles: Vehicle[];
  hubGraph: HubGraph | null;
  onRefresh: () => void;
}

export function ShipmentsPage({ shipments, vehicles, hubGraph, onRefresh }: ShipmentsPageProps) {
  const [selectedId, setSelectedId] = useState<string | null>(shipments[0]?.shipment_id ?? null);
  const [ticking, setTicking] = useState(false);
  const [spawning, setSpawning] = useState(false);
  const [sim, setSim] = useState<SimulatorStatus | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // Manual checkpoint form
  const [cpStatus, setCpStatus] = useState<"IN_TRANSIT" | "OUT_FOR_DELIVERY" | "DELAYED" | "DELIVERED">("DELAYED");
  const [cpLocation, setCpLocation] = useState("Highway Weighbridge Checkpoint");
  const [cpProgress, setCpProgress] = useState(65);
  const [cpNote, setCpNote] = useState("Manual scan logged from control tower");

  const selected = shipments.find((s) => s.shipment_id === selectedId) ?? shipments[0] ?? null;

  useEffect(() => {
    api.getSimulator().then(setSim).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (selected) setCpProgress(Math.min(100, Math.round(selected.progress_pct)));
  }, [selected?.shipment_id]);

  async function handleSimulateTick() {
    setTicking(true);
    try {
      const res = await api.simulateTick(14);
      setToast(`Advanced ${res.updated_count} active shipment(s) by 14% via WebSocket telemetry.`);
      onRefresh();
    } finally {
      setTicking(false);
    }
  }

  async function toggleSimulator() {
    if (!sim) return;
    const updated = await api.updateSimulator({ enabled: !sim.enabled });
    setSim(updated);
    setToast(updated.enabled ? "Auto-telemetry simulator RESUMED." : "Auto-telemetry simulator PAUSED.");
  }

  async function handleSpawnWave() {
    setSpawning(true);
    try {
      const res = await api.spawnDemoWave(3);
      setToast(`Dispatched ${res.spawned_count} fresh orders (${res.order_ids.join(", ")}). Saga creates live shipments within ~1s!`);
      window.setTimeout(onRefresh, 900);
      window.setTimeout(onRefresh, 2500);
    } finally {
      setSpawning(false);
    }
  }

  async function submitCheckpoint(e: React.FormEvent) {
    e.preventDefault();
    if (!selected) return;
    await api.addCheckpoint(selected.shipment_id, {
      status: cpStatus,
      location_name: cpLocation,
      lat: selected.current_lat,
      lng: selected.current_lng,
      progress_pct: cpStatus === "DELIVERED" ? 100 : cpProgress,
      note: cpNote,
    });
    setToast(`Recorded ${cpStatus} checkpoint for ${selected.shipment_id} and broadcasted over WebSocket.`);
    onRefresh();
  }

  return (
    <div className="stack" style={{ gap: 16 }}>
      {toast && (
        <div className="banner banner-cyan">
          <span>{toast}</span>
          <button className="btn btn-sm" onClick={() => setToast(null)}>Dismiss</button>
        </div>
      )}

      {/* Simulator control bar */}
      <div className="card row-between" style={{ flexWrap: "wrap", padding: "14px 20px" }}>
        <div className="row-gap">
          <span className={`badge ${sim?.enabled ? "badge-emerald" : "badge-amber"}`}>
            Auto-Simulator: {sim?.enabled ? "RUNNING" : "PAUSED"}
          </span>
          {sim && (
            <span className="small muted mono">
              +{sim.step_pct}% every {sim.interval_seconds}s · {sim.total_ticks} ticks
            </span>
          )}
        </div>
        <div className="row-gap">
          <button className="btn btn-sm" onClick={toggleSimulator} disabled={!sim}>
            {sim?.enabled ? <Pause size={13} /> : <Play size={13} />} {sim?.enabled ? "Pause Sim" : "Resume Sim"}
          </button>
          <button className="btn btn-sm btn-emerald" onClick={handleSpawnWave} disabled={spawning}>
            <Rocket size={13} /> {spawning ? "Spawning..." : "Spawn 3 Live Shipments"}
          </button>
          <button className="btn btn-primary btn-sm" onClick={handleSimulateTick} disabled={ticking}>
            <Play size={13} /> {ticking ? "Advancing..." : "Advance Fleet Tick"}
          </button>
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Navigation size={16} color="#4f7ef0" /> Live Fleet Telemetry Map
              </div>
              <div className="card-subtitle">Click a truck marker or table row to inspect checkpoints</div>
            </div>
          </div>
          {hubGraph && (
            <RouteMap
              hubs={hubGraph.hubs}
              corridors={hubGraph.corridors}
              shipments={shipments}
              selectedShipmentId={selected?.shipment_id}
              onSelectShipment={setSelectedId}
              height={370}
            />
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <div className="card-title">
                <Truck size={16} color="#7c58e6" />{" "}
                {selected ? `${selected.shipment_id} Timeline` : "Select a shipment"}
              </div>
              {selected && (
                <div className="card-subtitle mono">
                  Order {selected.order_id} · {selected.origin_hub_code} → {selected.destination_hub_code}
                </div>
              )}
            </div>
            {selected && <span className={statusBadgeClass(selected.status)}>{selected.status}</span>}
          </div>

          {selected ? (
            <div className="stack" style={{ gap: 12 }}>
              <div>
                <div className="row-between small" style={{ marginBottom: 4 }}>
                  <span className="muted">Route Progress</span>
                  <span className="mono">
                    {selected.progress_pct.toFixed(0)}% ({selected.remaining_distance_km} km left of{" "}
                    {selected.total_distance_km} km)
                  </span>
                </div>
                <div className="bar-track">
                  <div
                    className="bar-fill"
                    style={{
                      width: `${selected.progress_pct}%`,
                      background: selected.status === "DELIVERED" ? "#21a666" : selected.status === "DELAYED" ? "#e05263" : "#4f7ef0",
                    }}
                  />
                </div>
              </div>

              <div className="grid-3">
                <div className="event-row">
                  <span className="dim small">Vehicle</span>
                  <strong className="mono">{selected.vehicle_code}</strong>
                </div>
                <div className="event-row">
                  <span className="dim small">GPS Coords</span>
                  <strong className="mono small">
                    {selected.current_lat.toFixed(2)}, {selected.current_lng.toFixed(2)}
                  </strong>
                </div>
                <div className="event-row">
                  <span className="dim small">Est. CO₂</span>
                  <strong className="mono">{selected.estimated_co2_kg} kg</strong>
                </div>
              </div>

              <div className="event-feed" style={{ maxHeight: 160 }}>
                {selected.checkpoints.map((cp) => (
                  <div key={cp.id} className="event-row">
                    <div className="row-between">
                      <span className={statusBadgeClass(cp.status)}>{cp.status}</span>
                      <span className="mono dim small">{formatTime(cp.recorded_at)}</span>
                    </div>
                    <div style={{ fontWeight: 600 }}>{cp.location_name}</div>
                    {cp.note && <div className="small muted">{cp.note}</div>}
                  </div>
                ))}
              </div>

              {/* Manual Checkpoint Logging Form */}
              <form className="event-row stack" style={{ gap: 8 }} onSubmit={submitCheckpoint}>
                <div className="small" style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
                  <MapPin size={14} color="#4f7ef0" /> Log Manual Telemetry Checkpoint
                </div>
                <div className="grid-equal">
                  <select value={cpStatus} onChange={(e) => setCpStatus(e.target.value as typeof cpStatus)}>
                    <option value="IN_TRANSIT">IN_TRANSIT</option>
                    <option value="OUT_FOR_DELIVERY">OUT_FOR_DELIVERY</option>
                    <option value="DELAYED">DELAYED</option>
                    <option value="DELIVERED">DELIVERED</option>
                  </select>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={cpProgress}
                    onChange={(e) => setCpProgress(Number(e.target.value))}
                    placeholder="Progress %"
                  />
                </div>
                <input value={cpLocation} onChange={(e) => setCpLocation(e.target.value)} placeholder="Location name" />
                <div className="row-gap">
                  <input
                    value={cpNote}
                    onChange={(e) => setCpNote(e.target.value)}
                    placeholder="Scan note"
                    style={{ flex: 1 }}
                  />
                  <button type="submit" className="btn btn-primary btn-sm">
                    Save Scan
                  </button>
                </div>
              </form>
            </div>
          ) : (
            <div className="muted">No shipments found yet — click &quot;Spawn 3 Live Shipments&quot;.</div>
          )}
        </div>
      </div>

      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div className="card-title">Active & Completed Shipments ({shipments.length})</div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Shipment</th>
                  <th>Order</th>
                  <th>Corridor</th>
                  <th>Vehicle</th>
                  <th>Progress</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {shipments.map((s) => (
                  <tr
                    key={s.shipment_id}
                    onClick={() => setSelectedId(s.shipment_id)}
                    style={{
                      cursor: "pointer",
                      background: selected?.shipment_id === s.shipment_id ? "#e8f1ff" : undefined,
                    }}
                  >
                    <td className="mono" style={{ fontWeight: 700 }}>{s.shipment_id}</td>
                    <td className="mono small">{s.order_id}</td>
                    <td className="mono small">{s.origin_hub_code} → {s.destination_hub_code}</td>
                    <td className="mono small">{s.vehicle_code}</td>
                    <td className="mono">{s.progress_pct.toFixed(0)}%</td>
                    <td><span className={statusBadgeClass(s.status)}>{s.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div className="card-title">Fleet Roster</div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Vehicle</th>
                  <th>Driver</th>
                  <th>Type</th>
                  <th>Cap</th>
                  <th>Home</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {vehicles.map((v) => (
                  <tr key={v.vehicle_code}>
                    <td className="mono" style={{ fontWeight: 700 }}>{v.vehicle_code}</td>
                    <td>{v.driver_name}</td>
                    <td className="muted small">{v.vehicle_type}</td>
                    <td className="mono">{v.capacity_units}</td>
                    <td className="mono small">{v.home_warehouse_code}</td>
                    <td><span className={statusBadgeClass(v.status)}>{v.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
