export function statusBadgeClass(status: string): string {
  switch (status.toUpperCase()) {
    case "DELIVERED":
    case "PUBLISHED":
    case "CONSUMED":
    case "CLOSED":
    case "HEALTHY":
    case "AVAILABLE":
    case "REPLAYED":
      return "badge badge-emerald";
    case "IN_TRANSIT":
    case "OUT_FOR_DELIVERY":
    case "DISPATCHED":
    case "INVENTORY_RESERVED":
    case "CONFIRMED":
    case "ON_ROUTE":
    case "PRIME":
      return "badge badge-cyan";
    case "PENDING":
    case "RETRYING":
    case "HALF_OPEN":
    case "WARNING":
    case "DELAYED":
    case "EXPRESS":
    case "QUEUED":
      return "badge badge-amber";
    case "CANCELLED":
    case "FAILED":
    case "DLQ":
    case "OPEN":
    case "CRITICAL":
      return "badge badge-rose";
    default:
      return "badge badge-slate";
  }
}

export function formatINR(value: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(value);
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
