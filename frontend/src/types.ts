export interface DashboardResponse {
  kpis: {
    total_orders: number;
    active_shipments: number;
    total_revenue: number;
    fulfillment_sla_pct: number;
    low_stock_alerts: number;
    available_inventory_units: number;
    vehicles_on_route: number;
    total_vehicles: number;
    dlq_open: number;
    outbox_pending: number;
    outbox_published: number;
  };
  orders_by_status: Record<string, number>;
  throughput_7d: Array<{ date: string; orders: number; revenue: number }>;
  warehouse_stats: Array<{
    code: string;
    city: string;
    utilization_pct: number;
    total_units: number;
    orders_count: number;
  }>;
  recent_events: EventAudit[];
  system_health: {
    cache: { backend: string; status: string; hit_rate_pct?: number; hits?: number; misses?: number };
    event_bus: { backend: string; status: string; published_count?: number; delivered_count?: number };
    circuit_breakers: CircuitBreakerStatus[];
    http_avg_latency_ms: number;
    http_p95_latency_ms: number;
    counter_totals: Record<string, number>;
  };
}

export interface OrderItem {
  sku_code: string;
  qty: number;
  unit_price: number;
}

export interface Order {
  order_id: string;
  customer_name: string;
  customer_email: string;
  warehouse_code: string;
  destination_city: string;
  destination_hub_code: string;
  priority: "STANDARD" | "EXPRESS" | "PRIME";
  status: string;
  total_amount: number;
  idempotency_key: string | null;
  failure_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
  items: OrderItem[];
}

export interface Warehouse {
  code: string;
  name: string;
  city: string;
  state: string;
  lat: number;
  lng: number;
  capacity_units: number;
  used_units: number;
  utilization_pct: number;
}

export interface SKU {
  sku_code: string;
  name: string;
  category: string;
  unit_price: number;
  unit_weight_kg: number;
  lead_time_days: number;
  reorder_threshold: number;
}

export interface InventoryRow {
  id: number;
  warehouse_code: string;
  warehouse_name: string;
  city: string;
  sku_code: string;
  sku_name: string;
  category: string;
  unit_price: number;
  available_qty: number;
  reserved_qty: number;
  damaged_qty: number;
  reorder_threshold: number;
  is_low_stock: boolean;
  version: number;
  updated_at: string;
}

export interface Waypoint {
  code: string;
  name: string;
  lat: number;
  lng: number;
}

export interface ShipmentCheckpoint {
  id: number;
  status: string;
  hub_code: string | null;
  location_name: string;
  lat: number;
  lng: number;
  note: string;
  recorded_at: string;
}

export interface Shipment {
  shipment_id: string;
  order_id: string;
  vehicle_code: string;
  origin_hub_code: string;
  destination_hub_code: string;
  status: string;
  current_lat: number;
  current_lng: number;
  progress_pct: number;
  total_distance_km: number;
  remaining_distance_km: number;
  estimated_co2_kg: number;
  waypoints: Waypoint[];
  dispatched_at: string | null;
  eta_at: string | null;
  delivered_at: string | null;
  checkpoints: ShipmentCheckpoint[];
}

export interface Vehicle {
  vehicle_code: string;
  driver_name: string;
  vehicle_type: string;
  capacity_units: number;
  home_warehouse_code: string;
  current_lat: number;
  current_lng: number;
  status: string;
}

export interface HubGraph {
  hubs: Waypoint[];
  corridors: Array<{ from: string; to: string; traffic_factor: number }>;
}

export interface CorridorRouteResult {
  algorithm: string;
  priority: string;
  origin: string;
  destination: string;
  total_distance_km: number;
  estimated_hours: number;
  estimated_co2_kg: number;
  waypoints: Waypoint[];
}

export interface MultiStopResult {
  algorithm: string;
  depot: Waypoint;
  ordered_stops: Array<{
    sequence: number;
    stop_id: string;
    label: string;
    lat: number;
    lng: number;
    demand_units: number;
    leg_distance_km: number;
    cumulative_distance_km: number;
    eta_minutes: number;
  }>;
  unassigned_stops: Array<{
    stop_id: string;
    label: string;
    lat: number;
    lng: number;
    demand_units: number;
  }>;
  total_distance_km: number;
  baseline_distance_km: number;
  distance_saved_km: number;
  savings_pct: number;
  estimated_duration_minutes: number;
  estimated_co2_kg: number;
  capacity_used: number;
  vehicle_capacity: number;
}

export interface ForecastOverviewItem {
  sku_code: string;
  sku_name: string;
  category: string;
  stockout_risk: "CRITICAL" | "WARNING" | "HEALTHY";
  current_available: number;
  avg_daily_forecast: number;
  total_horizon_demand: number;
  reorder_point: number;
  safety_stock: number;
  recommended_order_qty: number;
  days_of_supply: number;
  backtest_mape_pct: number;
}

export interface SkuForecastDetail {
  sku_code: string;
  sku_name: string;
  category: string;
  warehouse_code: string;
  model: string;
  horizon_days: number;
  lead_time_days: number;
  service_level: number;
  backtest_rmse: number;
  backtest_mape_pct: number;
  moving_avg_baseline_mape_pct: number;
  avg_daily_forecast: number;
  total_horizon_demand: number;
  current_available: number;
  safety_stock: number;
  reorder_point: number;
  recommended_order_qty: number;
  days_of_supply: number;
  stockout_risk: "CRITICAL" | "WARNING" | "HEALTHY";
  history: Array<{ date: string; actual: number; fitted: number }>;
  forecast: Array<{ date: string; predicted: number; lower_95: number; upper_95: number }>;
}

export interface CircuitBreakerStatus {
  name: string;
  state: "CLOSED" | "HALF_OPEN" | "OPEN";
  failure_threshold: number;
  recovery_timeout_seconds: number;
  consecutive_failures: number;
  total_failures: number;
  total_successes: number;
  total_short_circuits: number;
  retry_after_seconds: number;
  last_error: string | null;
}

export interface DlqEvent {
  dlq_id: string;
  event_id: string;
  topic: string;
  consumer_group: string;
  event_type: string;
  partition_key: string;
  payload: Record<string, unknown>;
  error_type: string;
  error_message: string;
  retry_count: number;
  status: "OPEN" | "REPLAYED" | "DISCARDED";
  replayed_at: string | null;
  created_at: string;
}

export interface OutboxRow {
  event_id: string;
  topic: string;
  event_type: string;
  aggregate_id: string;
  partition_key: string;
  status: string;
  retry_count: number;
  last_error: string | null;
  created_at: string;
  published_at: string | null;
}

export interface EventAudit {
  id: number;
  event_id: string;
  topic: string;
  event_type: string;
  aggregate_id: string;
  status: string;
  summary: string;
  created_at: string;
}

export interface ChaosSettings {
  carrier_api_fail_rate: number;
  consumer_fail_next_count: number;
  force_inventory_shortage: boolean;
}

export interface ReliabilityOverview {
  outbox: Record<string, number>;
  dlq: Record<string, number>;
  processed_idempotent_events: number;
  circuit_breakers: CircuitBreakerStatus[];
  chaos: ChaosSettings;
  event_bus: Record<string, unknown>;
  counter_totals: Record<string, number>;
}

export interface InventoryReservation {
  reservation_id: string;
  order_id: string;
  warehouse_code: string;
  sku_code: string;
  qty: number;
  status: string;
  created_at: string;
}

export interface OrderDetailResponse {
  order: Order;
  shipment: Shipment | null;
  reservations: Array<{
    reservation_id: string;
    warehouse_code: string;
    sku_code: string;
    qty: number;
    status: string;
    created_at: string;
  }>;
  events: EventAudit[];
}

export interface ConcurrencyDemoResult {
  run_id: string;
  total_buyers: number;
  initial_available: number;
  qty_per_buyer: number;
  expected_winners: number;
  winners: number;
  rejected: number;
  oversold_units: number;
  final_available_qty: number;
  final_reserved_qty: number;
  final_version: number;
  occ_retries_detected: number;
  invariant_held: boolean;
  attempts: Array<{
    order_id: string;
    outcome: "RESERVED" | "REJECTED";
    reservation_id?: string;
    reason?: string;
  }>;
}

export interface SimulatorStatus {
  enabled: boolean;
  interval_seconds: number;
  step_pct: number;
  total_ticks: number;
}

export interface IdempotencyRecordRow {
  key: string;
  method: string;
  path: string;
  request_hash: string;
  status_code: number;
  created_at: string;
  expires_at: string;
}

export interface ProcessedEventRow {
  id: number;
  consumer_group: string;
  event_id: string;
  topic: string;
  processed_at: string;
}
