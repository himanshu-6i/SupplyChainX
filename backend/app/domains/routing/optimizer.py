"""Delivery Route Optimization engine.

Combines:
1. Haversine geodesic distance computation.
2. Dijkstra's shortest-path algorithm across the regional hub graph.
3. Multi-stop VRP/TSP solver using Nearest-Neighbor + 2-opt local search
   with vehicle capacity checking and CO2/time/savings estimation.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from typing import Iterable

EARTH_RADIUS_KM = 6371.0
AVG_HIGHWAY_SPEED_KMH = 62.0
CO2_KG_PER_KM = 0.27  # Heavy logistics van/truck average factor


@dataclass(frozen=True)
class GeoNode:
    code: str
    name: str
    lat: float
    lng: float


@dataclass(frozen=True)
class RouteStopInput:
    stop_id: str
    label: str
    lat: float
    lng: float
    demand_units: int = 1


# Canonical Indian logistics fulfillment network (edges in km with traffic multiplier)
DEFAULT_HUBS: dict[str, GeoNode] = {
    "WH-BOM": GeoNode("WH-BOM", "Mumbai Fulfillment Hub", 19.0760, 72.8777),
    "WH-DEL": GeoNode("WH-DEL", "Delhi NCR Mega Hub", 28.7041, 77.1025),
    "WH-BLR": GeoNode("WH-BLR", "Bengaluru South Hub", 12.9716, 77.5946),
    "WH-HYD": GeoNode("WH-HYD", "Hyderabad Central Hub", 17.3850, 78.4867),
    "WH-CCU": GeoNode("WH-CCU", "Kolkata East Hub", 22.5726, 88.3639),
    "HUB-PNQ": GeoNode("HUB-PNQ", "Pune Cross-Dock", 18.5204, 73.8567),
    "HUB-AMD": GeoNode("HUB-AMD", "Ahmedabad Relay", 23.0225, 72.5714),
    "HUB-JAI": GeoNode("HUB-JAI", "Jaipur Relay", 26.9124, 75.7873),
    "HUB-NGP": GeoNode("HUB-NGP", "Nagpur Zero-Mile Hub", 21.1458, 79.0882),
    "HUB-MAA": GeoNode("HUB-MAA", "Chennai Port Hub", 13.0827, 80.2707),
    "HUB-LKO": GeoNode("HUB-LKO", "Lucknow North Relay", 26.8467, 80.9462),
}

# Undirected corridor graph (u, v, traffic_factor)
DEFAULT_CORRIDORS: list[tuple[str, str, float]] = [
    ("WH-BOM", "HUB-PNQ", 1.18),
    ("WH-BOM", "HUB-AMD", 1.12),
    ("WH-BOM", "HUB-NGP", 1.10),
    ("HUB-PNQ", "WH-BLR", 1.15),
    ("HUB-PNQ", "WH-HYD", 1.12),
    ("HUB-AMD", "HUB-JAI", 1.08),
    ("HUB-JAI", "WH-DEL", 1.15),
    ("WH-DEL", "HUB-LKO", 1.10),
    ("WH-DEL", "HUB-NGP", 1.12),
    ("HUB-LKO", "WH-CCU", 1.14),
    ("HUB-NGP", "WH-HYD", 1.06),
    ("HUB-NGP", "WH-CCU", 1.12),
    ("WH-HYD", "WH-BLR", 1.09),
    ("WH-HYD", "HUB-MAA", 1.10),
    ("WH-BLR", "HUB-MAA", 1.14),
    ("HUB-MAA", "WH-CCU", 1.16),
]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance between two lat/lng points in kilometers."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def build_hub_graph(
    hubs: dict[str, GeoNode] = DEFAULT_HUBS,
    corridors: Iterable[tuple[str, str, float]] = DEFAULT_CORRIDORS,
) -> dict[str, list[tuple[str, float, float]]]:
    """Build adjacency list: node -> [(neighbor, road_distance_km, traffic_factor)]."""
    graph: dict[str, list[tuple[str, float, float]]] = {k: [] for k in hubs}
    for u, v, traffic_factor in corridors:
        if u not in hubs or v not in hubs:
            continue
        straight = haversine_km(hubs[u].lat, hubs[u].lng, hubs[v].lat, hubs[v].lng)
        road_km = straight * 1.18  # typical highway circuity factor
        graph[u].append((v, road_km, traffic_factor))
        graph[v].append((u, road_km, traffic_factor))
    return graph


def shortest_hub_path(
    origin_code: str,
    destination_code: str,
    priority: str = "STANDARD",
    hubs: dict[str, GeoNode] = DEFAULT_HUBS,
) -> dict[str, object]:
    """Dijkstra shortest path across hub corridors.

    EXPRESS/PRIME orders weight traffic congestion more heavily (time-optimal).
    STANDARD orders optimize for raw road distance (cost-optimal).
    """
    if origin_code not in hubs or destination_code not in hubs:
        raise ValueError(f"Unknown hub code: {origin_code} or {destination_code}")

    graph = build_hub_graph(hubs)
    traffic_penalty_power = 1.6 if priority.upper() in {"PRIME", "EXPRESS"} else 1.0

    dist_cost: dict[str, float] = {origin_code: 0.0}
    raw_km: dict[str, float] = {origin_code: 0.0}
    prev: dict[str, str | None] = {origin_code: None}
    pq: list[tuple[float, str]] = [(0.0, origin_code)]

    while pq:
        cost, node = heapq.heappop(pq)
        if node == destination_code:
            break
        if cost > dist_cost.get(node, math.inf):
            continue
        for nbr, road_km, tf in graph[node]:
            edge_cost = road_km * (tf**traffic_penalty_power)
            cand_cost = cost + edge_cost
            if cand_cost < dist_cost.get(nbr, math.inf):
                dist_cost[nbr] = cand_cost
                raw_km[nbr] = raw_km[node] + road_km
                prev[nbr] = node
                heapq.heappush(pq, (cand_cost, nbr))

    if destination_code not in prev:
        raise ValueError(f"No corridor path between {origin_code} and {destination_code}")

    path_codes: list[str] = []
    curr: str | None = destination_code
    while curr is not None:
        path_codes.append(curr)
        curr = prev[curr]
    path_codes.reverse()

    total_km = round(raw_km[destination_code], 1)
    speed = 70.0 if priority.upper() == "PRIME" else AVG_HIGHWAY_SPEED_KMH
    eta_hours = round(total_km / speed, 2)
    return {
        "algorithm": "dijkstra_weighted_corridor",
        "priority": priority.upper(),
        "origin": origin_code,
        "destination": destination_code,
        "total_distance_km": total_km,
        "estimated_hours": eta_hours,
        "estimated_co2_kg": round(total_km * CO2_KG_PER_KM, 2),
        "waypoints": [
            {
                "code": hubs[c].code,
                "name": hubs[c].name,
                "lat": hubs[c].lat,
                "lng": hubs[c].lng,
            }
            for c in path_codes
        ],
    }


def _tour_length(
    order: list[int], dist_matrix: list[list[float]], return_to_depot: bool
) -> float:
    total = 0.0
    for i in range(len(order) - 1):
        total += dist_matrix[order[i]][order[i + 1]]
    if return_to_depot and len(order) > 1:
        total += dist_matrix[order[-1]][order[0]]
    return total


def _two_opt(
    order: list[int], dist_matrix: list[list[float]], return_to_depot: bool
) -> list[int]:
    """2-opt local search keeping depot fixed at index 0."""
    best = order[:]
    best_dist = _tour_length(best, dist_matrix, return_to_depot)
    n = len(best)
    if n < 4:
        return best

    improved = True
    iterations = 0
    max_iterations = 200
    while improved and iterations < max_iterations:
        improved = False
        iterations += 1
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                candidate = best[:i] + best[i : j + 1][::-1] + best[j + 1 :]
                cand_dist = _tour_length(candidate, dist_matrix, return_to_depot)
                if cand_dist + 1e-6 < best_dist:
                    best = candidate
                    best_dist = cand_dist
                    improved = True
    return best


def optimize_multi_stop_route(
    depot: GeoNode,
    stops: list[RouteStopInput],
    vehicle_capacity: int = 100,
    return_to_depot: bool = True,
    avg_speed_kmh: float = AVG_HIGHWAY_SPEED_KMH,
) -> dict[str, object]:
    """Optimize multi-stop delivery route using Nearest-Neighbor + 2-opt."""
    if not stops:
        return {
            "algorithm": "nearest_neighbor_2opt",
            "depot": {"code": depot.code, "name": depot.name, "lat": depot.lat, "lng": depot.lng},
            "ordered_stops": [],
            "unassigned_stops": [],
            "total_distance_km": 0.0,
            "baseline_distance_km": 0.0,
            "distance_saved_km": 0.0,
            "savings_pct": 0.0,
            "estimated_duration_minutes": 0,
            "estimated_co2_kg": 0.0,
            "capacity_used": 0,
            "vehicle_capacity": vehicle_capacity,
            "return_to_depot": return_to_depot,
        }

    # Capacity-aware split (greedy fit preserving highest-impact stops)
    selected: list[RouteStopInput] = []
    unassigned: list[RouteStopInput] = []
    used = 0
    for s in stops:
        if used + s.demand_units <= vehicle_capacity:
            selected.append(s)
            used += s.demand_units
        else:
            unassigned.append(s)

    if not selected:
        return {
            "algorithm": "nearest_neighbor_2opt",
            "depot": {"code": depot.code, "name": depot.name, "lat": depot.lat, "lng": depot.lng},
            "ordered_stops": [],
            "unassigned_stops": [
                {
                    "stop_id": s.stop_id,
                    "label": s.label,
                    "lat": s.lat,
                    "lng": s.lng,
                    "demand_units": s.demand_units,
                }
                for s in unassigned
            ],
            "total_distance_km": 0.0,
            "baseline_distance_km": 0.0,
            "distance_saved_km": 0.0,
            "savings_pct": 0.0,
            "estimated_duration_minutes": 0,
            "estimated_co2_kg": 0.0,
            "capacity_used": 0,
            "vehicle_capacity": vehicle_capacity,
            "return_to_depot": return_to_depot,
        }

    nodes = [(depot.lat, depot.lng)] + [(s.lat, s.lng) for s in selected]
    n = len(nodes)
    dist_matrix = [
        [
            0.0
            if i == j
            else haversine_km(nodes[i][0], nodes[i][1], nodes[j][0], nodes[j][1]) * 1.18
            for j in range(n)
        ]
        for i in range(n)
    ]

    # Unoptimized baseline: input order
    baseline_order = list(range(n))
    baseline_km = _tour_length(baseline_order, dist_matrix, return_to_depot)

    # Nearest-neighbor construction starting from depot (index 0)
    unvisited = set(range(1, n))
    nn_order = [0]
    curr = 0
    while unvisited:
        nxt = min(unvisited, key=lambda idx: dist_matrix[curr][idx])
        unvisited.remove(nxt)
        nn_order.append(nxt)
        curr = nxt

    optimized_order = _two_opt(nn_order, dist_matrix, return_to_depot)
    optimized_km = _tour_length(optimized_order, dist_matrix, return_to_depot)

    # Guard against numerical edge cases
    if optimized_km > baseline_km:
        optimized_order = baseline_order
        optimized_km = baseline_km

    saved_km = max(0.0, baseline_km - optimized_km)
    savings_pct = (saved_km / baseline_km * 100.0) if baseline_km > 0 else 0.0

    cumulative_km = 0.0
    ordered_stops: list[dict[str, object]] = []
    for seq, node_idx in enumerate(optimized_order[1:], start=1):
        prev_idx = optimized_order[seq - 1]
        leg_km = dist_matrix[prev_idx][node_idx]
        cumulative_km += leg_km
        stop = selected[node_idx - 1]
        ordered_stops.append(
            {
                "sequence": seq,
                "stop_id": stop.stop_id,
                "label": stop.label,
                "lat": stop.lat,
                "lng": stop.lng,
                "demand_units": stop.demand_units,
                "leg_distance_km": round(leg_km, 1),
                "cumulative_distance_km": round(cumulative_km, 1),
                "eta_minutes": int(round(cumulative_km / avg_speed_kmh * 60.0 + seq * 12)),
            }
        )

    duration_minutes = int(
        round((optimized_km / avg_speed_kmh) * 60.0 + len(ordered_stops) * 12)
    )

    return {
        "algorithm": "nearest_neighbor_2opt",
        "depot": {
            "code": depot.code,
            "name": depot.name,
            "lat": depot.lat,
            "lng": depot.lng,
        },
        "ordered_stops": ordered_stops,
        "unassigned_stops": [
            {
                "stop_id": s.stop_id,
                "label": s.label,
                "lat": s.lat,
                "lng": s.lng,
                "demand_units": s.demand_units,
            }
            for s in unassigned
        ],
        "total_distance_km": round(optimized_km, 1),
        "baseline_distance_km": round(baseline_km, 1),
        "distance_saved_km": round(saved_km, 1),
        "savings_pct": round(savings_pct, 1),
        "estimated_duration_minutes": duration_minutes,
        "estimated_co2_kg": round(optimized_km * CO2_KG_PER_KM, 2),
        "capacity_used": used,
        "vehicle_capacity": vehicle_capacity,
        "return_to_depot": return_to_depot,
    }
