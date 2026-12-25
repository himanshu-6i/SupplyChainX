import type { SkuForecastDetail } from "../types";

export function ForecastChart({ detail }: { detail: SkuForecastDetail }) {
  const hist = detail.history;
  const fc = detail.forecast;
  const totalLen = hist.length + fc.length;
  const W = 760;
  const H = 290;
  const padL = 48;
  const padR = 22;
  const padT = 20;
  const padB = 34;

  const allVals: number[] = [];
  hist.forEach((h) => allVals.push(h.actual, h.fitted));
  fc.forEach((f) => allVals.push(f.upper_95, f.predicted));
  // Show ROP line when it is on the same scale as daily demand (or clamp label)
  const dataMax = Math.max(10, ...allVals);
  const maxVal = dataMax * 1.15;

  const xOf = (idx: number) =>
    padL + (idx / Math.max(1, totalLen - 1)) * (W - padL - padR);
  const yOf = (val: number) =>
    padT + (1 - val / maxVal) * (H - padT - padB);

  const histPath = hist
    .map((h, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(h.actual).toFixed(1)}`)
    .join(" ");

  const fittedPath = hist
    .map((h, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(h.fitted).toFixed(1)}`)
    .join(" ");

  const fcStartIdx = Math.max(0, hist.length - 1);
  const lastHistVal = hist.length ? hist[hist.length - 1].actual : 0;

  const fcLine = [
    `M${xOf(fcStartIdx).toFixed(1)},${yOf(lastHistVal).toFixed(1)}`,
    ...fc.map(
      (f, i) => `L${xOf(hist.length + i).toFixed(1)},${yOf(f.predicted).toFixed(1)}`
    ),
  ].join(" ");

  const bandUpper = fc.map(
    (f, i) => `${xOf(hist.length + i).toFixed(1)},${yOf(f.upper_95).toFixed(1)}`
  );
  const bandLower = [...fc]
    .reverse()
    .map(
      (f, i) =>
        `${xOf(hist.length + fc.length - 1 - i).toFixed(1)},${yOf(f.lower_95).toFixed(1)}`
    );
  const bandPath = fc.length ? `M${bandUpper.join(" L")} L${bandLower.join(" L")} Z` : "";

  const splitX = xOf(hist.length - 1);
  const gridTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => maxVal * t);
  const dailyRop = detail.reorder_point / Math.max(1, detail.lead_time_days);
  const showDailyThreshold = dailyRop <= maxVal * 0.96;

  return (
    <div
      style={{
        borderRadius: 18,
        background: "#f6f9ff",
        border: "1.5px solid #e4edfc",
        padding: "10px 10px 8px",
        boxShadow: "inset 0 2px 6px rgba(79,126,240,0.08)",
      }}
    >
      <div className="row-gap small" style={{ marginBottom: 4, paddingLeft: 10, fontWeight: 700, color: "#52648f" }}>
        <span>
          <span style={{ display: "inline-block", width: 12, height: 3, background: "#52648f", borderRadius: 2, marginRight: 5, verticalAlign: "middle" }} />
          Actual Demand
        </span>
        <span>
          <span style={{ display: "inline-block", width: 12, height: 2.5, background: "#70d693", borderRadius: 2, marginRight: 5, verticalAlign: "middle" }} />
          Fitted Trend
        </span>
        <span>
          <span style={{ display: "inline-block", width: 12, height: 3, background: "#4f7ef0", borderRadius: 2, marginRight: 5, verticalAlign: "middle" }} />
          Forecast + 95% CI Band
        </span>
        <span>
          <span style={{ display: "inline-block", width: 12, height: 2, background: "#e05263", borderRadius: 2, marginRight: 5, verticalAlign: "middle" }} />
          Daily Replenishment Pace ({dailyRop.toFixed(1)}/d)
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: 280, display: "block" }}>
        {gridTicks.map((val, idx) => (
          <g key={idx}>
            <line
              x1={padL}
              y1={yOf(val)}
              x2={W - padR}
              y2={yOf(val)}
              stroke="rgba(79,126,240,0.14)"
              strokeDasharray={idx === 0 ? undefined : "4 5"}
            />
            <text
              x={padL - 8}
              y={yOf(val) + 4}
              textAnchor="end"
              fill="#7b8db5"
              fontSize={10}
              fontWeight={600}
              fontFamily="JetBrains Mono, monospace"
            >
              {Math.round(val)}
            </text>
          </g>
        ))}

        {/* Daily equivalent reorder pace */}
        {showDailyThreshold && (
          <g>
            <line
              x1={padL}
              y1={yOf(dailyRop)}
              x2={W - padR}
              y2={yOf(dailyRop)}
              stroke="rgba(224,82,99,0.55)"
              strokeWidth={1.6}
              strokeDasharray="6 4"
            />
            <text
              x={padL + 6}
              y={yOf(dailyRop) - 5}
              fill="#c02c40"
              fontSize={9.5}
              fontWeight={700}
              fontFamily="JetBrains Mono, monospace"
            >
              ROP pace: {dailyRop.toFixed(0)}/day (total ROP {detail.reorder_point})
            </text>
          </g>
        )}

        {/* Forecast horizon divider */}
        <line
          x1={splitX}
          y1={padT}
          x2={splitX}
          y2={H - padB}
          stroke="#7c58e6"
          strokeWidth={1.5}
          strokeDasharray="4 4"
        />
        <text
          x={splitX + 6}
          y={padT + 12}
          fill="#5b37c9"
          fontSize={10.5}
          fontWeight={700}
          fontFamily="Plus Jakarta Sans, sans-serif"
        >
          Forecast →
        </text>

        {/* Confidence interval band */}
        {bandPath && <path d={bandPath} fill="rgba(79, 126, 240, 0.16)" stroke="none" />}

        {/* Fitted curve */}
        <path d={fittedPath} fill="none" stroke="#70d693" strokeWidth={2} strokeLinejoin="round" opacity={0.9} />

        {/* Actual demand */}
        <path d={histPath} fill="none" stroke="#52648f" strokeWidth={2.4} strokeLinejoin="round" />

        {/* Forecast line */}
        <path
          d={fcLine}
          fill="none"
          stroke="#4f7ef0"
          strokeWidth={3}
          strokeDasharray="6 3"
          strokeLinejoin="round"
        />

        {/* X labels */}
        {[0, Math.floor(hist.length / 2), hist.length - 1, totalLen - 1].map((idx) => {
          const clamped = Math.max(0, Math.min(totalLen - 1, idx));
          const label =
            clamped < hist.length
              ? hist[clamped].date.slice(5)
              : fc[clamped - hist.length]?.date.slice(5) ?? "";
          return (
            <text
              key={`xl-${idx}`}
              x={xOf(clamped)}
              y={H - 10}
              textAnchor="middle"
              fill="#7b8db5"
              fontSize={10}
              fontWeight={600}
              fontFamily="JetBrains Mono, monospace"
            >
              {label}
            </text>
          );
        })}
      </svg>
    </div>
  );
}
