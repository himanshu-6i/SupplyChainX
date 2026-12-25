import type {
  ChaosSettings,
  CircuitBreakerStatus,
  ConcurrencyDemoResult,
  CorridorRouteResult,
  DashboardResponse,
  DlqEvent,
  EventAudit,
  ForecastOverviewItem,
  HubGraph,
  IdempotencyRecordRow,
  InventoryReservation,
  InventoryRow,
  MultiStopResult,
  Order,
  OrderDetailResponse,
  OutboxRow,
  ProcessedEventRow,
  ReliabilityOverview,
  Shipment,
  SimulatorStatus,
  SKU,
  SkuForecastDetail,
  Vehicle,
  Warehouse,
} from "./types";

const BASE = "/api/v1";

async function request<T>(path: string, init?: RequestInit): Promise<{ data: T; headers: Headers }> {
  const res = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) message = String(errBody.detail);
    } catch {
      // ignore json parse error
    }
    throw new Error(message);
  }
  const data = (await res.json()) as T;
  return { data, headers: res.headers };
}

export const api = {
  dashboard: async () => (await request<DashboardResponse>(`${BASE}/analytics/dashboard`)).data,

  // Orders
  listOrders: async (params?: { status?: string; search?: string; warehouse_code?: string }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.search) qs.set("search", params.search);
    if (params?.warehouse_code) qs.set("warehouse_code", params.warehouse_code);
    qs.set("page_size", "50");
    return (await request<{ items: Order[]; total: number }>(`${BASE}/orders?${qs}`)).data;
  },
  createOrder: async (
    payload: {
      customer_name: string;
      customer_email: string;
      warehouse_code: string;
      destination_hub_code: string;
      priority: "STANDARD" | "EXPRESS" | "PRIME";
      items: Array<{ sku_code: string; qty: number }>;
    },
    idempotencyKey?: string
  ) => {
    const headers: Record<string, string> = {};
    if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
    const res = await request<Order>(`${BASE}/orders`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    return {
      order: res.data,
      replayed: res.headers.get("X-Idempotency-Replay") === "true",
      correlationId: res.headers.get("X-Correlation-ID") ?? "-",
    };
  },
  cancelOrder: async (orderId: string) =>
    (await request<Order>(`${BASE}/orders/${orderId}/cancel`, { method: "POST" })).data,
  orderDetail: async (orderId: string) =>
    (await request<OrderDetailResponse>(`${BASE}/orders/${orderId}/detail`)).data,

  // Inventory
  warehouses: async () => (await request<Warehouse[]>(`${BASE}/inventory/warehouses`)).data,
  skus: async () => (await request<SKU[]>(`${BASE}/inventory/skus`)).data,
  createSku: async (payload: {
    sku_code: string;
    name: string;
    category: string;
    unit_price: number;
    unit_weight_kg?: number;
    lead_time_days?: number;
    reorder_threshold?: number;
    initial_stock?: number;
  }) =>
    (
      await request<Record<string, unknown>>(`${BASE}/inventory/skus`, {
        method: "POST",
        body: JSON.stringify(payload),
      })
    ).data,
  reservations: async () =>
    (await request<InventoryReservation[]>(`${BASE}/inventory/reservations`)).data,
  runConcurrencyDemo: async (payload: {
    total_buyers: number;
    available_stock: number;
    qty_per_buyer: number;
  }) =>
    (
      await request<ConcurrencyDemoResult>(`${BASE}/inventory/concurrency-demo`, {
        method: "POST",
        body: JSON.stringify(payload),
      })
    ).data,
  inventory: async (params?: { warehouse_code?: string; low_stock_only?: boolean }) => {
    const qs = new URLSearchParams();
    if (params?.warehouse_code) qs.set("warehouse_code", params.warehouse_code);
    if (params?.low_stock_only) qs.set("low_stock_only", "true");
    return (await request<InventoryRow[]>(`${BASE}/inventory?${qs}`)).data;
  },
  restock: async (warehouse_code: string, sku_code: string, qty: number) =>
    (
      await request<Record<string, unknown>>(`${BASE}/inventory/restock`, {
        method: "POST",
        body: JSON.stringify({ warehouse_code, sku_code, qty }),
      })
    ).data,

  // Shipments
  shipments: async () => (await request<Shipment[]>(`${BASE}/shipments`)).data,
  vehicles: async () => (await request<Vehicle[]>(`${BASE}/shipments/vehicles`)).data,
  simulateTick: async (stepPct = 12) =>
    (
      await request<{ updated_count: number }>(`${BASE}/shipments/simulate-tick?step_pct=${stepPct}`, {
        method: "POST",
      })
    ).data,
  getSimulator: async () => (await request<SimulatorStatus>(`${BASE}/shipments/simulator`)).data,
  updateSimulator: async (payload: Partial<Pick<SimulatorStatus, "enabled" | "interval_seconds" | "step_pct">>) =>
    (
      await request<SimulatorStatus>(`${BASE}/shipments/simulator`, {
        method: "PUT",
        body: JSON.stringify(payload),
      })
    ).data,
  spawnDemoWave: async (count = 3) =>
    (
      await request<{ spawned_count: number; order_ids: string[]; message: string }>(
        `${BASE}/shipments/spawn-demo?count=${count}`,
        { method: "POST" }
      )
    ).data,
  addCheckpoint: async (
    shipmentId: string,
    payload: {
      status: string;
      location_name: string;
      lat: number;
      lng: number;
      progress_pct: number;
      note: string;
    }
  ) =>
    (
      await request<Shipment>(`${BASE}/shipments/${shipmentId}/checkpoints`, {
        method: "POST",
        body: JSON.stringify(payload),
      })
    ).data,

  // Routing
  hubs: async () => (await request<HubGraph>(`${BASE}/routing/hubs`)).data,
  corridor: async (origin_hub_code: string, destination_hub_code: string, priority: string) =>
    (
      await request<CorridorRouteResult>(`${BASE}/routing/corridor`, {
        method: "POST",
        body: JSON.stringify({ origin_hub_code, destination_hub_code, priority }),
      })
    ).data,
  optimizeMultiStop: async (payload: {
    depot_hub_code: string;
    vehicle_capacity: number;
    return_to_depot: boolean;
    stops: Array<{ stop_id: string; label: string; lat: number; lng: number; demand_units: number }>;
  }) =>
    (
      await request<MultiStopResult>(`${BASE}/routing/optimize`, {
        method: "POST",
        body: JSON.stringify(payload),
      })
    ).data,

  // Forecasting
  forecastOverview: async (horizonDays = 14) =>
    (await request<ForecastOverviewItem[]>(`${BASE}/forecasting/overview?horizon_days=${horizonDays}`))
      .data,
  skuForecast: async (
    skuCode: string,
    horizonDays = 14,
    serviceLevel = 0.95,
    warehouseCode?: string
  ) => {
    const qs = new URLSearchParams({
      horizon_days: String(horizonDays),
      service_level: String(serviceLevel),
    });
    if (warehouseCode) qs.set("warehouse_code", warehouseCode);
    return (await request<SkuForecastDetail>(`${BASE}/forecasting/sku/${skuCode}?${qs}`)).data;
  },

  // Reliability
  reliabilityOverview: async () =>
    (await request<ReliabilityOverview>(`${BASE}/reliability/overview`)).data,
  outbox: async () => (await request<OutboxRow[]>(`${BASE}/reliability/outbox?limit=40`)).data,
  flushOutbox: async () =>
    (await request<{ flushed_count: number }>(`${BASE}/reliability/outbox/flush`, { method: "POST" }))
      .data,
  dlq: async () => (await request<DlqEvent[]>(`${BASE}/reliability/dlq`)).data,
  replayDlq: async (dlqId: string) =>
    (
      await request<{ dlq_id: string; status: string; replay_outcome?: string; open_dlq_remaining: number }>(
        `${BASE}/reliability/dlq/${dlqId}/replay`,
        { method: "POST" }
      )
    ).data,
  replayAllDlq: async () =>
    (await request<{ replayed_count: number }>(`${BASE}/reliability/dlq/replay-all`, { method: "POST" }))
      .data,
  discardDlq: async (dlqId: string) =>
    (await request<Record<string, unknown>>(`${BASE}/reliability/dlq/${dlqId}/discard`, { method: "POST" }))
      .data,
  events: async () => (await request<EventAudit[]>(`${BASE}/reliability/events?limit=40`)).data,
  idempotencyRecords: async () =>
    (await request<IdempotencyRecordRow[]>(`${BASE}/reliability/idempotency`)).data,
  processedEvents: async () =>
    (await request<ProcessedEventRow[]>(`${BASE}/reliability/processed`)).data,
  rawMetrics: async () => {
    const res = await fetch("/metrics");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.text();
  },
  resetBreaker: async (name: string) =>
    (await request<CircuitBreakerStatus>(`${BASE}/reliability/breakers/${name}/reset`, { method: "POST" }))
      .data,
  tripBreaker: async (name: string) =>
    (await request<CircuitBreakerStatus>(`${BASE}/reliability/breakers/${name}/trip`, { method: "POST" }))
      .data,
  updateChaos: async (payload: Partial<ChaosSettings>) =>
    (
      await request<ChaosSettings>(`${BASE}/reliability/chaos`, {
        method: "PUT",
        body: JSON.stringify(payload),
      })
    ).data,
};

export function createTrackingSocket(onEvent: (msg: { type: string; data: unknown }) => void): WebSocket {
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${window.location.host}/ws/tracking`);
  ws.onmessage = (ev) => {
    try {
      const parsed = JSON.parse(ev.data);
      onEvent(parsed);
    } catch {
      // ignore malformed messages
    }
  };
  return ws;
}
