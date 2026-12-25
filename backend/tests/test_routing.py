from app.domains.routing.optimizer import (
    DEFAULT_HUBS,
    RouteStopInput,
    haversine_km,
    optimize_multi_stop_route,
    shortest_hub_path,
)


def test_haversine_symmetry_and_zero():
    assert haversine_km(19.076, 72.8777, 19.076, 72.8777) == 0.0
    d1 = haversine_km(19.076, 72.8777, 28.7041, 77.1025)
    d2 = haversine_km(28.7041, 77.1025, 19.076, 72.8777)
    assert abs(d1 - d2) < 1e-6
    assert 1100 < d1 < 1200


def test_dijkstra_corridor_returns_valid_path():
    res = shortest_hub_path("WH-BOM", "WH-CCU", priority="PRIME")
    assert res["origin"] == "WH-BOM"
    assert res["destination"] == "WH-CCU"
    assert res["total_distance_km"] > 1500
    waypoints = res["waypoints"]
    assert waypoints[0]["code"] == "WH-BOM"
    assert waypoints[-1]["code"] == "WH-CCU"


def test_multi_stop_2opt_beats_scrambled_baseline():
    depot = DEFAULT_HUBS["WH-BOM"]
    scrambled = [
        RouteStopInput("S1", "Delhi", 28.7041, 77.1025, 15),
        RouteStopInput("S2", "Chennai", 13.0827, 80.2707, 15),
        RouteStopInput("S3", "Jaipur", 26.9124, 75.7873, 15),
        RouteStopInput("S4", "Bengaluru", 12.9716, 77.5946, 15),
        RouteStopInput("S5", "Ahmedabad", 23.0225, 72.5714, 15),
        RouteStopInput("S6", "Hyderabad", 17.385, 78.4867, 15),
    ]
    res = optimize_multi_stop_route(depot, scrambled, vehicle_capacity=120)
    assert len(res["ordered_stops"]) == 6
    assert res["unassigned_stops"] == []
    assert res["total_distance_km"] < res["baseline_distance_km"]
    assert res["savings_pct"] > 10.0


def test_multi_stop_respects_vehicle_capacity():
    depot = DEFAULT_HUBS["WH-BOM"]
    stops = [
        RouteStopInput("A", "Pune", 18.52, 73.85, 40),
        RouteStopInput("B", "Nashik", 19.99, 73.79, 40),
        RouteStopInput("C", "Surat", 21.17, 72.83, 40),
    ]
    res = optimize_multi_stop_route(depot, stops, vehicle_capacity=80)
    assert res["capacity_used"] == 80
    assert len(res["ordered_stops"]) == 2
    assert len(res["unassigned_stops"]) == 1
