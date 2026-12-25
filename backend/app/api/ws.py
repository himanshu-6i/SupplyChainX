"""WebSocket endpoint streaming real-time shipment telemetry & domain events."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.infra.ws_manager import ws_manager

router = APIRouter()


@router.websocket("/ws/tracking")
async def tracking_websocket(websocket: WebSocket) -> None:
    await ws_manager.connect(websocket)
    try:
        await websocket.send_json(
            {
                "type": "connected",
                "data": {
                    "message": "Connected to SupplyChainX real-time control-tower stream",
                    "clients": ws_manager.connection_count(),
                },
            }
        )
        while True:
            msg = await websocket.receive_text()
            if msg.strip().lower() == "ping":
                await websocket.send_json({"type": "pong", "data": {}})
    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
    except Exception:
        await ws_manager.disconnect(websocket)
