import json
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from app.services.realtime_service import realtime_service
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["WebSockets"])


async def authenticate_ws_connection(websocket: WebSocket, user_id: str) -> bool:
    """
    Validates authentication token before granting access to real-time events.
    In production, cryptographic verification of Firebase ID token is mandatory.
    Derives identity from verified token and verifies it matches requested user_id.
    """
    token = websocket.query_params.get("token")
    if not token:
        auth_header = websocket.headers.get("authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1].strip()

    verified_uid = None

    if token:
        try:
            import firebase_admin
            from firebase_admin import auth as fb_auth
            if firebase_admin._apps:
                decoded = fb_auth.verify_id_token(token)
                verified_uid = decoded.get("uid") or decoded.get("user_id")
            elif settings.ALLOW_INSECURE_DEV_AUTH:
                verified_uid = token
        except Exception as e:
            logger.warning(f"WebSocket auth token invalid for user {user_id}: {e}")

    # Fallback to dev mode if explicitly configured
    if not verified_uid and settings.ALLOW_INSECURE_DEV_AUTH:
        logger.warning(f"ALLOW_INSECURE_DEV_AUTH enabled: permitting unauthenticated WebSocket for {user_id}")
        return True

    if not verified_uid:
        return False

    # Check direct match
    if verified_uid == user_id:
        return True

    # Check if user_id is internal UUID corresponding to this firebase_uid
    try:
        from app.database import get_db_context
        from app.models.sql_models import User
        from sqlalchemy import select, or_

        async with get_db_context() as db:
            stmt = select(User).where(or_(User.firebase_uid == verified_uid, User.id == verified_uid))
            res = await db.execute(stmt)
            db_user = res.scalars().first()
            if db_user and (str(db_user.id) == user_id or str(db_user.firebase_uid) == user_id):
                return True
    except Exception as e:
        logger.error(f"Error checking DB identity match for WebSocket: {e}")

    return False


@router.websocket("/ws/{user_id}")
async def websocket_endpoint(websocket: WebSocket, user_id: str):
    # Authenticate before accepting/processing
    is_authenticated = await authenticate_ws_connection(websocket, user_id)
    if not is_authenticated:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Unauthorized")
        return

    await realtime_service.connect(user_id, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
                await realtime_service.handle_message(user_id, message)
            except json.JSONDecodeError:
                pass  # Ignore malformed json
    except (WebSocketDisconnect, Exception):
        realtime_service.disconnect(user_id, websocket)
