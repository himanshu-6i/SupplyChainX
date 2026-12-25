import type { Shipment, Waypoint } from "../types";

interface RouteMapProps {
  hubs: Waypoint[];
  corridors?: Array<{ from: string; to: string }>;
  activeRoute?: Waypoint[];
  baselineStops?: Array<{ lat: number; lng: number; label: string }>;
  optimizedStops?: Array<{ sequence: number; lat: number; lng: number; label: string }>;
  shipments?: Shipment[];
  selectedShipmentId?: string | null;
  onSelectShipment?: (id: string) => void;
  height?: number;
}

const MIN_LAT = 10.5;
const MAX_LAT = 31.0;
const MIN_LNG = 69.0;
const MAX_LNG = 91.5;

const W = 640;
const H = 430;
const PAD = 34;

function project(lat: number, lng: number): { x: number; y: number } {
  const x = PAD + ((lng - MIN_LNG) / (MAX_LNG - MIN_LNG)) * (W - PAD * 2);
  const y = PAD + ((MAX_LAT - lat) / (MAX_LAT - MIN_LAT)) * (H - PAD * 2);
  return { x, y };
}

export function RouteMap({
  hubs,
  corridors = [],
  activeRoute = [],
  baselineStops,
  optimizedStops,
  shipments = [],
  selectedShipmentId,
  onSelectShipment,
  height = 360,
}: RouteMapProps) {
  const hubMap = new Map(hubs.map((h) => [h.code, h]));

  const buildPolyline = (pts: Array<{ lat: number; lng: number }>) =>
    pts
      .map((p) => {
        const { x, y } = project(p.lat, p.lng);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");

  return (
    <div
      style={{
        width: "100%",
        borderRadius: 20,
        border: "1.5px solid #e1ecff",
        background:
          "radial-gradient(circle at 50% 45%, #f8fbff 0%, #e7f0ff 100%)",
        boxShadow: "inset 0 4px 12px rgba(79, 126, 240, 0.12)",
        overflow: "hidden",
      }}
    >
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height, display: "block" }}>
        {/* Soft lat/lng grid */}
        {[15, 20, 25].map((lat) => {
          const { y } = project(lat, MIN_LNG);
          return (
            <g key={`lat-${lat}`}>
              <line
                x1={PAD}
                y1={y}
                x2={W - PAD}
                y2={y}
                stroke="rgba(79,126,240,0.14)"
                strokeDasharray="4 6"
              />
              <text x={8} y={y + 4} fill="#7b8db5" fontSize={10} fontWeight={600} fontFamily="JetBrains Mono, monospace">
                {lat}°N
              </text>
            </g>
          );
        })}
        {[72, 78, 84, 90].map((lng) => {
          const { x } = project(MIN_LAT, lng);
          return (
            <g key={`lng-${lng}`}>
              <line
                x1={x}
                y1={PAD}
                x2={x}
                y2={H - PAD}
                stroke="rgba(79,126,240,0.14)"
                strokeDasharray="4 6"
              />
              <text x={x - 12} y={H - 10} fill="#7b8db5" fontSize={10} fontWeight={600} fontFamily="JetBrains Mono, monospace">
                {lng}°E
              </text>
            </g>
          );
        })}

        {/* Base corridor network */}
        {corridors.map((c, idx) => {
          const a = hubMap.get(c.from);
          const b = hubMap.get(c.to);
          if (!a || !b) return null;
          const pa = project(a.lat, a.lng);
          const pb = project(b.lat, b.lng);
          return (
            <line
              key={idx}
              x1={pa.x}
              y1={pa.y}
              x2={pb.x}
              y2={pb.y}
              stroke="rgba(125, 164, 245, 0.42)"
              strokeWidth={2}
            />
          );
        })}

        {/* Active shipment corridor polylines */}
        {shipments
          .filter((s) => s.status !== "DELIVERED" && s.status !== "CANCELLED")
          .map((s) => {
            const isSel = s.shipment_id === selectedShipmentId;
            return (
              <polyline
                key={`line-${s.shipment_id}`}
                points={buildPolyline(s.waypoints)}
                fill="none"
                stroke={isSel ? "#4f7ef0" : "rgba(79, 126, 240, 0.45)"}
                strokeWidth={isSel ? 3.8 : 2.4}
                strokeDasharray={isSel ? undefined : "5 4"}
              />
            );
          })}

        {/* Baseline unoptimized multi-stop dashed route */}
        {baselineStops && baselineStops.length > 1 && (
          <polyline
            points={buildPolyline(baselineStops)}
            fill="none"
            stroke="rgba(224, 82, 99, 0.65)"
            strokeWidth={2.2}
            strokeDasharray="6 6"
          />
        )}

        {/* Active Dijkstra shortest path */}
        {activeRoute.length > 1 && (
          <polyline
            points={buildPolyline(activeRoute)}
            fill="none"
            stroke="#4f7ef0"
            strokeWidth={4.2}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}

        {/* Optimized VRP tour */}
        {optimizedStops && optimizedStops.length > 0 && (
          <g>
            <polyline
              points={buildPolyline(optimizedStops)}
              fill="none"
              stroke="#21a666"
              strokeWidth={3.5}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            {optimizedStops.map((st) => {
              const p = project(st.lat, st.lng);
              return (
                <g key={`opt-${st.sequence}-${st.label}`}>
                  <circle cx={p.x} cy={p.y} r={11} fill="#21a666" stroke="#ffffff" strokeWidth={2.5} />
                  <text
                    x={p.x}
                    y={p.y + 3.5}
                    textAnchor="middle"
                    fill="#ffffff"
                    fontSize={9.5}
                    fontWeight={700}
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {st.sequence}
                  </text>
                </g>
              );
            })}
          </g>
        )}

        {/* Hub nodes */}
        {hubs.map((h) => {
          const p = project(h.lat, h.lng);
          const isPrimary = h.code.startsWith("WH-");
          const onActiveRoute = activeRoute.some((w) => w.code === h.code);
          return (
            <g key={h.code}>
              <circle
                cx={p.x}
                cy={p.y}
                r={onActiveRoute ? 8 : isPrimary ? 6.5 : 4.6}
                fill={onActiveRoute ? "#f5b92a" : isPrimary ? "#7c58e6" : "#8aa3d6"}
                stroke="#ffffff"
                strokeWidth={2.5}
              />
              <text
                x={p.x + 11}
                y={p.y + 4}
                fill={onActiveRoute ? "#1d2a4d" : isPrimary ? "#1d2a4d" : "#6b7ea8"}
                fontSize={isPrimary ? 10.5 : 9.2}
                fontWeight={isPrimary || onActiveRoute ? 700 : 600}
                fontFamily="Plus Jakarta Sans, sans-serif"
              >
                {h.code.replace("WH-", "").replace("HUB-", "")}
              </text>
            </g>
          );
        })}

        {/* Live shipment GPS markers */}
        {shipments
          .filter((s) => s.status !== "DELIVERED" && s.status !== "CANCELLED")
          .map((s) => {
            const p = project(s.current_lat, s.current_lng);
            const isSel = s.shipment_id === selectedShipmentId;
            const color = s.status === "OUT_FOR_DELIVERY" ? "#21a666" : "#4f7ef0";
            return (
              <g
                key={`truck-${s.shipment_id}`}
                style={{ cursor: onSelectShipment ? "pointer" : "default" }}
                onClick={() => onSelectShipment?.(s.shipment_id)}
              >
                <circle cx={p.x} cy={p.y} r={isSel ? 16 : 12} fill={color} opacity={0.22} />
                <circle cx={p.x} cy={p.y} r={isSel ? 7.5 : 6} fill={color} stroke="#ffffff" strokeWidth={2.5} />
                {isSel && (
                  <g>
                    <rect
                      x={p.x - 52}
                      y={p.y - 31}
                      width={104}
                      height={19}
                      rx={9.5}
                      fill="#1d2a4d"
                    />
                    <text
                      x={p.x}
                      y={p.y - 18}
                      textAnchor="middle"
                      fill="#ffffff"
                      fontSize={9.5}
                      fontWeight={700}
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {s.vehicle_code} ({s.progress_pct.toFixed(0)}%)
                    </text>
                  </g>
                )}
              </g>
            );
          })}
      </svg>
    </div>
  );
}
