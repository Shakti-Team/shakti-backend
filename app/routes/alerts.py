from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional

from app.cache import cache_service, CacheKeys
from app.config import settings
from app.routes.users import get_current_user_id

router = APIRouter(prefix="/api/alerts", tags=["Threat Alerts"])

class ThreatAlertTrigger(BaseModel):
    phrase: str

class AlertStatusResponse(BaseModel):
    active: bool
    phrase: Optional[str] = None

# Thread-safe in-memory alert state (fallback if Redis is not running)
_alert_state = {
    "active": False,
    "phrase": None
}

@router.post("/trigger")
async def trigger_alert(payload: ThreatAlertTrigger, user_id: str = Depends(get_current_user_id)):
    global _alert_state
    _alert_state["active"] = True
    _alert_state["phrase"] = payload.phrase

    # Store in Redis for multi-instance distribution with 5-minute TTL
    cache_key = CacheKeys.threat_alert(user_id)
    saved = await cache_service.set(
        cache_key,
        {"active": True, "phrase": payload.phrase},
        ttl=settings.CACHE_TTL_SOS_STATE,
    )
    if settings.is_production and not saved:
        raise HTTPException(status_code=503, detail="Alert state service is unavailable")
    return {"status": "alert_triggered"}

@router.get("/status", response_model=AlertStatusResponse)
async def check_alert_status(user_id: str = Depends(get_current_user_id)):
    global _alert_state
    cache_key = CacheKeys.threat_alert(user_id)
    cached = await cache_service.get(cache_key)

    if cached and cached.get("active"):
        # Clear alert on read to avoid duplicate triggers in client
        await cache_service.delete(cache_key)
        _alert_state["active"] = False
        _alert_state["phrase"] = None
        return cached

    if settings.is_production:
        raise HTTPException(status_code=503, detail="Alert state service is unavailable")
    # Development-only fallback for local work without Redis.
    state = {
        "active": _alert_state["active"],
        "phrase": _alert_state["phrase"]
    }
    _alert_state["active"] = False
    _alert_state["phrase"] = None
    return state
