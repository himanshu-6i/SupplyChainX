import { Plus, Route, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { RouteMap } from "../components/RouteMap";
import type { CorridorRouteResult, HubGraph, MultiStopResult } from "../types";

interface StopItem {
  stop_id: string;
  label: string;
  lat: number;
  lng: number;
  demand_units: number;
}

const INITIAL_STOPS: StopItem[] = [
  { stop_id: "ST-DEL", label: "Delhi Hub", lat: 28.7041, lng: 77.1025, demand_units: 22 },
  { stop_id: "ST-MAA", label: "Chennai Port", lat: 13.0827, lng: 80.2707, demand_units: 18 },
  { stop_id: "ST-JAI", label: "Jaipur Relay", lat: 26.9124, lng: 75.7873, demand_units: 14 },
  { stop_id: "ST-HYD", label: "Hyderabad Central", lat: 17.385, lng: 78.4867, demand_units: 20 },
  { stop_id: "ST-AMD", label: "Ahmedabad Hub", lat: 23.0225, lng: 72.5714, demand_units: 15 },
  { stop_id: "ST-BLR", label: "Bengaluru South", lat: 12.9716, lng: 77.5946, demand_units: 19 },
  { stop_id: "ST-NGP", label: "Nagpur Zero-Mile", lat: 21.1458, lng: 79.0882, demand_units: 12 },
];

export function RoutingPage({ hubGraph }: { hubGraph: HubGraph | null }) {
  const [mode, setMode] = useState<"corridor" | "multistop">("corridor");
  const [origin, setOrigin] = useState("WH-BOM");
  const [dest, setDest] = useState("WH-CCU");
  const [priority, setPriority] = useState<"STANDARD" | "EXPRESS" | "PRIME">("PRIME");
  const [corridorResult, setCorridorResult] = useState<CorridorRouteResult | null>(null);

  const [depot, setDepot] = useState("WH-BOM");
  const [capacity, setCapacity] = useState(110);
  const [allStops, setAllStops] = useState<StopItem[]>(INITIAL_STOPS);
  const [selectedStopIds, setSelectedStopIds] = useState<string[]>(INITIAL_STOPS.map((s) => s.stop_id));
  const [vrpResult, setVrpResult] = useState<MultiStopResult | null>(null);

  // Custom stop form
  const [newLabel, setNewLabel] = useState("Indore Depot");
  const [newLat, setNewLat] = useState(22.7196);
  const [newLng, setNewLng] = useState(75.8577);
  const [newDemand, setNewDemand] = useState(10);

  async function runCorridor() {
    const res = await api.corridor(origin, dest, priority);
    setCorridorResult(res);
  }

  async function runVrp(stopsSource?: StopItem[], idsSource?: string[]) {
    const pool = stopsSource ?? allStops;
    const ids = idsSource ?? selectedStopIds;
    const stops = pool.filter((s) => ids.includes(s.stop_id));
    if (!stops.length) return;
    const res = await api.optimizeMultiStop({
      depot_hub_code: depot,
      vehicle_capacity: capacity,
      return_to_depot: true,
      stops,
    });
    setVrpResult(res);
  }

  function addCustomStop(e: React.FormEvent) {
    e.preventDefault();
    if (!newLabel.trim()) return;
    const sid = `ST-CST-${allStops.length + 1}`;
    const item: StopItem = {
      stop_id: sid,
      label: newLabel.trim(),
      lat: newLat,
      lng: newLng,
      demand_units: newDemand,
    };
    const nextStops = [...allStops, item];
    const nextIds = [...selectedStopIds, sid];
    setAllStops(nextStops);
    setSelectedStopIds(nextIds);
    setNewLabel("");
    runVrp(nextStops, nextIds).catch(() => undefined);
  }

  useEffect(() => {
    runCorridor().catch(() => undefined);
    runVrp().catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const depotPoint = vrpResult
    ? { lat: vrpResult.depot.lat, lng: vrpResult.depot.lng, label: vrpResult.depot.code }
    : null;

  const baselinePolyline =
    vrpResult && depotPoint
      ? [
          depotPoint,
          ...allStops.filter((s) => selectedStopIds.includes(s.stop_id)),
          depotPoint,
        ]
      : undefined;

  const optimizedPolyline = vrpResult
    ? [
        { sequence: 0, lat: vrpResult.depot.lat, lng: vrpResult.depot.lng, label: vrpResult.depot.code },
        ...vrpResult.ordered_stops.map((s) => ({
          sequence: s.sequence,
          lat: s.lat,
          lng: s.lng,
          label: s.label,
        })),
      ]
    : undefined;

  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="row-between">
        <div className="tabs">
          <button
            className={`tab-btn ${mode === "corridor" ? "active" : ""}`}
            onClick={() => setMode("corridor")}
          >
            Dijkstra Corridor Path
          </button>
          <button
            className={`tab-btn ${mode === "multistop" ? "active" : ""}`}
            onClick={() => setMode("multistop")}
          >
            Multi-Stop VRP (2-opt)
          </button>
        </div>
      </div>

      {mode === "corridor" ? (
        <div className="grid-2">
          <div className="card">
            <div className="card-header">
              <div>
                <div className="card-title">
                  <Route size={16} color="#4f7ef0" /> Weighted Corridor Graph Visualization
                </div>
                <div className="card-subtitle">
                  PRIME/EXPRESS penalizes traffic congestion; STANDARD minimizes road distance
                </div>
              </div>
            </div>
            {hubGraph && (
              <RouteMap
                hubs={hubGraph.hubs}
                corridors={hubGraph.corridors}
                activeRoute={corridorResult?.waypoints ?? []}
                height={380}
              />
            )}
          </div>

          <div className="card stack">
            <div className="card-title">Corridor Route Parameters</div>
            <label className="field">
              Origin Hub
              <select value={origin} onChange={(e) => setOrigin(e.target.value)}>
                {(hubGraph?.hubs ?? []).map((h) => (
                  <option key={h.code} value={h.code}>
                    {h.code} — {h.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Destination Hub
              <select value={dest} onChange={(e) => setDest(e.target.value)}>
                {(hubGraph?.hubs ?? []).map((h) => (
                  <option key={h.code} value={h.code}>
                    {h.code} — {h.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              SLA Priority Weighting
              <select
                value={priority}
                onChange={(e) => setPriority(e.target.value as "STANDARD" | "EXPRESS" | "PRIME")}
              >
                <option value="STANDARD">STANDARD (Cost-optimal distance)</option>
                <option value="EXPRESS">EXPRESS (Traffic-aware)</option>
                <option value="PRIME">PRIME (Fastest highway corridor)</option>
              </select>
            </label>
            <button className="btn btn-primary" onClick={runCorridor}>
              <Sparkles size={14} /> Compute Shortest Path
            </button>

            {corridorResult && (
              <div className="stack" style={{ marginTop: 8 }}>
                <div className="grid-3">
                  <div className="event-row">
                    <span className="dim small">Distance</span>
                    <strong className="mono">{corridorResult.total_distance_km} km</strong>
                  </div>
                  <div className="event-row">
                    <span className="dim small">Est. Transit</span>
                    <strong className="mono">{corridorResult.estimated_hours} hrs</strong>
                  </div>
                  <div className="event-row">
                    <span className="dim small">Est. CO₂</span>
                    <strong className="mono">{corridorResult.estimated_co2_kg} kg</strong>
                  </div>
                </div>
                <div className="event-row">
                  <div className="dim small" style={{ marginBottom: 4 }}>
                    Computed Waypoints ({corridorResult.algorithm})
                  </div>
                  <div className="mono small" style={{ color: "#2b5bd7", fontWeight: 700 }}>
                    {corridorResult.waypoints.map((w) => w.code).join(" → ")}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="stack" style={{ gap: 16 }}>
          <div className="grid-2">
            <div className="card">
              <div className="card-header">
                <div>
                  <div className="card-title">
                    <Sparkles size={16} color="#21a666" /> Unoptimized (Red) vs 2-Opt Optimized (Green)
                  </div>
                  <div className="card-subtitle">
                    Nearest-Neighbor construction + 2-opt local search with vehicle capacity check
                  </div>
                </div>
              </div>
              {hubGraph && (
                <RouteMap
                  hubs={hubGraph.hubs}
                  baselineStops={baselinePolyline}
                  optimizedStops={optimizedPolyline}
                  height={390}
                />
              )}
            </div>

            <div className="card stack">
              <div className="grid-equal">
                <label className="field">
                  Start Depot Hub
                  <select value={depot} onChange={(e) => setDepot(e.target.value)}>
                    {(hubGraph?.hubs ?? []).map((h) => (
                      <option key={h.code} value={h.code}>
                        {h.code} — {h.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  Vehicle Capacity ({capacity} units)
                  <input
                    type="range"
                    min={40}
                    max={200}
                    step={5}
                    value={capacity}
                    onChange={(e) => setCapacity(Number(e.target.value))}
                  />
                </label>
              </div>

              <div>
                <div className="small muted" style={{ marginBottom: 6, fontWeight: 700 }}>
                  Select Delivery Stops ({selectedStopIds.length} active)
                </div>
                <div className="row-gap">
                  {allStops.map((st) => {
                    const checked = selectedStopIds.includes(st.stop_id);
                    return (
                      <button
                        key={st.stop_id}
                        className={`btn btn-sm ${checked ? "btn-emerald" : ""}`}
                        onClick={() =>
                          setSelectedStopIds((prev) =>
                            prev.includes(st.stop_id)
                              ? prev.filter((id) => id !== st.stop_id)
                              : [...prev, st.stop_id]
                          )
                        }
                      >
                        {st.label} ({st.demand_units}u)
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* Add Custom Stop Form */}
              <form className="event-row stack" style={{ gap: 8 }} onSubmit={addCustomStop}>
                <div className="small" style={{ fontWeight: 700 }}>Add Custom Stop</div>
                <div className="grid-equal">
                  <input placeholder="City / Stop name" value={newLabel} onChange={(e) => setNewLabel(e.target.value)} />
                  <input type="number" min={1} max={100} value={newDemand} onChange={(e) => setNewDemand(Number(e.target.value))} placeholder="Demand units" />
                  <input type="number" step="0.01" value={newLat} onChange={(e) => setNewLat(Number(e.target.value))} placeholder="Latitude" />
                  <input type="number" step="0.01" value={newLng} onChange={(e) => setNewLng(Number(e.target.value))} placeholder="Longitude" />
                </div>
                <button type="submit" className="btn btn-sm" style={{ width: "fit-content" }}>
                  <Plus size={13} /> Add Stop & Re-Optimize
                </button>
              </form>

              <button className="btn btn-primary" onClick={() => runVrp()}>
                <Sparkles size={14} /> Optimize Multi-Stop Route
              </button>

              {vrpResult && (
                <div className="stack">
                  <div className="grid-3">
                    <div className="event-row">
                      <span className="dim small">Optimized</span>
                      <strong className="mono" style={{ color: "#16794a" }}>
                        {vrpResult.total_distance_km} km
                      </strong>
                    </div>
                    <div className="event-row">
                      <span className="dim small">Baseline</span>
                      <strong className="mono muted">{vrpResult.baseline_distance_km} km</strong>
                    </div>
                    <div className="event-row">
                      <span className="dim small">Saved</span>
                      <strong className="mono" style={{ color: "#16794a" }}>
                        {vrpResult.distance_saved_km} km ({vrpResult.savings_pct}%)
                      </strong>
                    </div>
                  </div>
                  <div className="row-between small muted">
                    <span>
                      Capacity used:{" "}
                      <strong className="mono">
                        {vrpResult.capacity_used}/{vrpResult.vehicle_capacity}
                      </strong>{" "}
                      units
                    </span>
                    <span>
                      Est. Duration: <strong className="mono">{vrpResult.estimated_duration_minutes} min</strong> · CO₂:{" "}
                      <strong className="mono">{vrpResult.estimated_co2_kg} kg</strong>
                    </span>
                  </div>
                  {vrpResult.unassigned_stops.length > 0 && (
                    <div className="banner banner-rose small">
                      Overflow (exceeds vehicle capacity):{" "}
                      {vrpResult.unassigned_stops.map((u) => u.label).join(", ")}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          {vrpResult && vrpResult.ordered_stops.length > 0 && (
            <div className="card">
              <div className="card-header">
                <div className="card-title">Optimized Delivery Stop Sequence</div>
                <span className="badge badge-emerald mono">{vrpResult.algorithm}</span>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Seq</th>
                      <th>Stop ID</th>
                      <th>Label</th>
                      <th>Demand</th>
                      <th>Leg Distance</th>
                      <th>Cumulative</th>
                      <th>Est. Arrival</th>
                    </tr>
                  </thead>
                  <tbody>
                    {vrpResult.ordered_stops.map((st) => (
                      <tr key={st.stop_id}>
                        <td className="mono" style={{ fontWeight: 700 }}>#{st.sequence}</td>
                        <td className="mono small">{st.stop_id}</td>
                        <td style={{ fontWeight: 600 }}>{st.label}</td>
                        <td className="mono">{st.demand_units} units</td>
                        <td className="mono">{st.leg_distance_km} km</td>
                        <td className="mono muted">{st.cumulative_distance_km} km</td>
                        <td className="mono">{st.eta_minutes} min</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
