from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.services.realtime_service import realtime_service
import json

router = APIRouter(tags=["WebSockets"])

@router.websocket("/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: str):
    await realtime_service.connect(user_id, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
                await realtime_service.handle_message(user_id, message)
            except json.JSONDecodeError:
                pass # Ignore malformed json
    except (WebSocketDisconnect, Exception):
        realtime_service.disconnect(user_id, websocket)
