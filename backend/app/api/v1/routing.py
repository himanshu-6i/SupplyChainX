"""Delivery route optimization API (Dijkstra hub routing + 2-opt multi-stop VRP)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.domains.routing.optimizer import (
    DEFAULT_CORRIDORS,
    DEFAULT_HUBS,
    RouteStopInput,
    optimize_multi_stop_route,
    shortest_hub_path,
)
from app.schemas import HubRouteRequest, MultiStopOptimizeRequest

router = APIRouter(prefix="/routing", tags=["routing"])


@router.get("/hubs")
def get_hubs() -> dict[str, object]:
    return {
        "hubs": [
            {
                "code": h.code,
                "name": h.name,
                "lat": h.lat,
                "lng": h.lng,
            }
            for h in DEFAULT_HUBS.values()
        ],
        "corridors": [
            {"from": u, "to": v, "traffic_factor": tf}
            for u, v, tf in DEFAULT_CORRIDORS
        ],
    }


@router.post("/corridor")
def compute_corridor(req: HubRouteRequest) -> dict[str, object]:
    try:
        return shortest_hub_path(
            origin_code=req.origin_hub_code,
            destination_code=req.destination_hub_code,
            priority=req.priority,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/optimize")
def optimize_stops(req: MultiStopOptimizeRequest) -> dict[str, object]:
    depot = DEFAULT_HUBS.get(req.depot_hub_code)
    if depot is None:
        raise HTTPException(
            status_code=400, detail=f"Unknown depot hub code: {req.depot_hub_code}"
        )
    stops = [
        RouteStopInput(
            stop_id=s.stop_id,
            label=s.label,
            lat=s.lat,
            lng=s.lng,
            demand_units=s.demand_units,
        )
        for s in req.stops
    ]
    return optimize_multi_stop_route(
        depot=depot,
        stops=stops,
        vehicle_capacity=req.vehicle_capacity,
        return_to_depot=req.return_to_depot,
    )
