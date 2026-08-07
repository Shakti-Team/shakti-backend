from fastapi import APIRouter, HTTPException, Depends, Header
from typing import Optional
from app.services.location_service import location_service
from app.models.location import LocationShareRequest
from pydantic import BaseModel
from typing import List

router = APIRouter(prefix="/api/location", tags=["Location"])

def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization Header")
    token = authorization.replace("Bearer ", "").strip()
    return token

class LiveLocationUpdate(BaseModel):
    latitude: float
    longitude: float
    battery: int
    expires_in_minutes: int = 60

@router.post("/live")
async def update_live_location(req: LiveLocationUpdate, uid: str = Depends(get_current_user)):
    await location_service.update_live_location(uid, req.latitude, req.longitude, req.battery, req.expires_in_minutes)
    return {"status": "updated"}

@router.get("/shared")
async def get_shared_locations(uid: str = Depends(get_current_user)):
    locations = await location_service.get_allowed_locations(uid)
    return {"locations": locations}

class RouteHistorySave(BaseModel):
    points: List[dict]

@router.post("/history")
async def save_history(req: RouteHistorySave, uid: str = Depends(get_current_user)):
    await location_service.save_route_history(uid, req.points)
    return {"status": "saved"}

@router.get("/history/{target_id}")
async def get_history(target_id: str, uid: str = Depends(get_current_user)):
    try:
        history = await location_service.get_route_history(target_id, uid)
        return {"history": history}
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))
