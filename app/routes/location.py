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

@router.get("/child/{child_id}")
async def get_child_live_location(child_id: str, uid: str = Depends(get_current_user)):
    from app.database import get_database
    db = get_database()
    # Check guardian or connection permission
    is_allowed = False
    if uid == child_id:
        is_allowed = True
    else:
        g = await db.guardians.find_one({"$or": [{"guardian_id": uid, "child_id": child_id}, {"guardian_id": child_id, "child_id": uid}]})
        if g:
            is_allowed = True
        else:
            conn = await db.connections.find_one({
                "$or": [
                    {"user_id_1": uid, "user_id_2": child_id, "connection_type": "parent"},
                    {"user_id_1": child_id, "user_id_2": uid, "connection_type": "parent"},
                ]
            })
            if conn:
                is_allowed = True

    if not is_allowed:
        raise HTTPException(status_code=403, detail="Not authorized to view this location.")

    loc = await db.live_locations.find_one({"user_id": child_id})
    if not loc:
        return {"location": None}
    loc["_id"] = str(loc["_id"])
    loc["is_live"] = True
    u = await db.users.find_one({"firebase_uid": child_id})
    if u:
        loc["name"] = u.get("name") or u.get("username") or ""
        loc["username"] = u.get("username") or u.get("name") or ""
        loc["profile_picture_url"] = u.get("profile_picture_url") or ""
    return {"location": loc}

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
    zone_type: str = "safe" # 'safe' or 'restricted'
    shape: str = "circle" # 'circle' or 'square'
    notify_on_enter: bool = True
    notify_on_exit: bool = True


@router.post("/geofences")
async def create_geofence(req: GeofenceCreate, uid: str = Depends(get_current_user)):
    from app.database import execute, generate_id
    geo_id = generate_id()
    now = datetime.utcnow()

    await execute(
        """INSERT INTO geofences (id, parent_user_id, child_user_id, name, latitude, longitude, radius_meters, zone_type, shape, notify_on_enter, notify_on_exit, created_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)""",
        geo_id, uid, req.child_user_id, req.name, req.latitude, req.longitude, req.radius_meters, req.zone_type, req.shape, req.notify_on_enter, req.notify_on_exit, now
    )
    return {"status": "success", "geofence_id": geo_id}


@router.get("/geofences")
async def get_geofences_query(child_id: Optional[str] = None, uid: str = Depends(get_current_user)):
    from app.database import fetch_all
    if child_id:
        geofences = await fetch_all(
            "SELECT * FROM geofences WHERE (parent_user_id = $1 AND child_user_id = $2) OR (child_user_id = $2) OR (parent_user_id = $1) ORDER BY created_at DESC LIMIT 50",
            uid, child_id
        )
    else:
        geofences = await fetch_all(
            "SELECT * FROM geofences WHERE parent_user_id = $1 OR child_user_id = $1 ORDER BY created_at DESC LIMIT 50",
            uid
        )
    for g in geofences:
        g["_id"] = str(g["id"])
    return geofences


@router.get("/geofences/{child_id}")
async def get_geofences(child_id: str, uid: str = Depends(get_current_user)):
    from app.database import fetch_all
    geofences = await fetch_all(
        "SELECT * FROM geofences WHERE (parent_user_id = $1 AND child_user_id = $2) OR (child_user_id = $2) OR (parent_user_id = $1) ORDER BY created_at DESC LIMIT 50",
        uid, child_id
    )
    for g in geofences:
        g["_id"] = str(g["id"])
    return geofences


@router.delete("/geofences/{geofence_id}")
async def delete_geofence(geofence_id: str, uid: str = Depends(get_current_user)):
    from app.database import execute, fetch_one
    geo = await fetch_one("SELECT * FROM geofences WHERE id = $1 AND (parent_user_id = $2 OR child_user_id = $2)", geofence_id, uid)
    if not geo:
        raise HTTPException(status_code=404, detail="Geofence not found or not owned by you.")
    await execute("DELETE FROM geofences WHERE id = $1", geofence_id)
    await execute("DELETE FROM geofence_states WHERE geofence_id = $1", geofence_id)
    return {"status": "success"}
