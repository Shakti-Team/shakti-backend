from fastapi import APIRouter, HTTPException, Depends, Header, Query
from typing import Optional, List
from datetime import datetime
from app.services.location_service import location_service
from app.models.location import LocationShareRequest
from pydantic import BaseModel

router = APIRouter(prefix="/api/location", tags=["Location"])

import base64
import json

def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization Header")
    token = authorization.replace("Bearer ", "").strip()
    try:
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
        if "user_id" in payload:
            return payload["user_id"]
        if "uid" in payload:
            return payload["uid"]
        if "sub" in payload:
            return payload["sub"]
    except Exception:
        pass
    return token

class LiveLocationUpdate(BaseModel):
    latitude: float
    longitude: float
    battery: int = 100
    speed: Optional[float] = None
    accuracy: Optional[float] = None
    expires_in_minutes: int = 60

@router.post("/live")
async def update_live_location(req: LiveLocationUpdate, uid: str = Depends(get_current_user)):
    await location_service.update_live_location(uid, req.latitude, req.longitude, req.battery, req.expires_in_minutes, req.speed, req.accuracy)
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
async def get_history(target_id: str, date: Optional[str] = Query(None, description="Date in YYYY-MM-DD format"), uid: str = Depends(get_current_user)):
    try:
        history = await location_service.get_route_history(target_id, uid, date)
        return {"history": history}
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))

class ShareLocationRequest(BaseModel):
    friend_ids: List[str]

@router.post("/share")
async def share_location(req: ShareLocationRequest, uid: str = Depends(get_current_user)):
    from app.database import execute, generate_id
    perm_id = generate_id()
    now = datetime.utcnow()
    shared_json = json.dumps(req.friend_ids)

    await execute(
        """INSERT INTO location_permissions (id, owner_id, shared_with, enabled, created_at, updated_at)
           VALUES ($1, $2, $3::jsonb, TRUE, $4, $4)
           ON CONFLICT (owner_id) DO UPDATE
           SET shared_with = EXCLUDED.shared_with, enabled = TRUE, updated_at = EXCLUDED.updated_at""",
        perm_id, uid, shared_json, now
    )
    return {"status": "success", "shared_with": req.friend_ids, "enabled": True}


@router.post("/share/stop")
async def stop_location_sharing(uid: str = Depends(get_current_user)):
    from app.database import execute, generate_id
    perm_id = generate_id()
    now = datetime.utcnow()

    await execute(
        """INSERT INTO location_permissions (id, owner_id, enabled, created_at, updated_at)
           VALUES ($1, $2, FALSE, $3, $3)
           ON CONFLICT (owner_id) DO UPDATE
           SET enabled = FALSE, updated_at = EXCLUDED.updated_at""",
        perm_id, uid, now
    )
    return {"status": "success", "enabled": False}


@router.get("/sharing")
async def get_sharing_status(uid: str = Depends(get_current_user)):
    from app.database import fetch_one
    perm = await fetch_one("SELECT * FROM location_permissions WHERE owner_id = $1", uid)
    if not perm:
        return {"enabled": False, "shared_with": []}

    shared = perm.get("shared_with", [])
    if isinstance(shared, str):
        try:
            shared = json.loads(shared)
        except Exception:
            shared = []

    return {
        "enabled": perm.get("enabled", False),
        "shared_with": shared
    }


class GeofenceCreate(BaseModel):
    child_user_id: str
    name: str
    latitude: float
    longitude: float
    radius_meters: float = 100.0


@router.post("/geofences")
async def create_geofence(req: GeofenceCreate, uid: str = Depends(get_current_user)):
    from app.database import execute, generate_id
    geo_id = generate_id()
    now = datetime.utcnow()

    await execute(
        """INSERT INTO geofences (id, parent_user_id, child_user_id, name, latitude, longitude, radius_meters, created_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
        geo_id, uid, req.child_user_id, req.name, req.latitude, req.longitude, req.radius_meters, now
    )
    return {"status": "success", "geofence_id": geo_id}


@router.get("/geofences/{child_id}")
async def get_geofences(child_id: str, uid: str = Depends(get_current_user)):
    from app.database import fetch_all
    geofences = await fetch_all(
        "SELECT * FROM geofences WHERE parent_user_id = $1 AND child_user_id = $2 LIMIT 20",
        uid, child_id
    )

    for g in geofences:
        g["_id"] = str(g["id"])

    return geofences
