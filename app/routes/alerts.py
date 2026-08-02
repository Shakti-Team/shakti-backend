from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/api/alerts", tags=["Threat Alerts"])

class ThreatAlertTrigger(BaseModel):
    phrase: str

class AlertStatusResponse(BaseModel):
    active: bool
    phrase: Optional[str] = None

# Thread-safe in-memory alert state
_alert_state = {
    "active": False,
    "phrase": None
}

@router.post("/trigger")
async def trigger_alert(payload: ThreatAlertTrigger):
    global _alert_state
    _alert_state["active"] = True
    _alert_state["phrase"] = payload.phrase
    return {"status": "alert_triggered", "phrase": payload.phrase}

@router.get("/status", response_model=AlertStatusResponse)
async def check_alert_status():
    global _alert_state
    state = {
        "active": _alert_state["active"],
        "phrase": _alert_state["phrase"]
    }
    # Clear alert status on read so it triggers only once in the client
    _alert_state["active"] = False
    _alert_state["phrase"] = None
    return state
