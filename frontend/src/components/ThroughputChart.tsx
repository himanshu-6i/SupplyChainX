export function ThroughputChart({
  data,
}: {
  data: Array<{ date: string; orders: number; revenue: number }>;
}) {
  const W = 540;
  const H = 205;
  const padL = 34;
  const padR = 16;
  const padT = 18;
  const padB = 28;
  const maxOrders = Math.max(4, ...data.map((d) => d.orders));
  const barSlot = (W - padL - padR) / Math.max(1, data.length);
  const barW = Math.min(42, barSlot * 0.58);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: 205, display: "block" }}>
      {[0, 0.5, 1].map((t, i) => {
        const y = padT + (1 - t) * (H - padT - padB);
        return (
          <g key={i}>
            <line
              x1={padL}
              y1={y}
              x2={W - padR}
              y2={y}
              stroke="rgba(79,126,240,0.14)"
              strokeDasharray={i === 0 ? undefined : "4 5"}
            />
            <text
              x={padL - 7}
              y={y + 4}
              textAnchor="end"
              fill="#7b8db5"
              fontSize={10}
              fontWeight={600}
              fontFamily="JetBrains Mono, monospace"
            >
              {Math.round(maxOrders * t)}
            </text>
          </g>
        );
      })}

      <defs>
        <linearGradient id="clayBarGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#6a97ff" />
          <stop offset="100%" stopColor="#9c7af7" />
        </linearGradient>
      </defs>

      {data.map((d, i) => {
        const h = (d.orders / maxOrders) * (H - padT - padB);
        const x = padL + i * barSlot + (barSlot - barW) / 2;
        const y = H - padB - h;
        return (
          <g key={d.date}>
            <rect
              x={x}
              y={y}
              width={barW}
              height={Math.max(4, h)}
              rx={10}
              fill="url(#clayBarGrad)"
            />
            <text
              x={x + barW / 2}
              y={y - 6}
              textAnchor="middle"
              fill="#1d2a4d"
              fontSize={10.5}
              fontWeight={700}
              fontFamily="JetBrains Mono, monospace"
            >
              {d.orders}
            </text>
            <text
              x={x + barW / 2}
              y={H - 9}
              textAnchor="middle"
              fill="#7b8db5"
              fontSize={10}
              fontWeight={600}
              fontFamily="JetBrains Mono, monospace"
            >
              {d.date.slice(5)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
