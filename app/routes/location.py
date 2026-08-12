from fastapi import APIRouter, HTTPException, Depends, Header, Query
from typing import Optional, List
from datetime import datetime
from app.services.location_service import location_service
from app.models.location import LocationShareRequest
from pydantic import BaseModel

router = APIRouter(prefix="/api/location", tags=["Location"])

import base64
import json

def get_current_user(
    authorization: Optional[str] = Header(None),
    x_user_id: Optional[str] = Header(None)
):
    if authorization:
        token = authorization.replace("Bearer ", "").strip()

        try:
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
            payload = json.loads(
                base64.urlsafe_b64decode(payload_b64).decode("utf-8")
            )

            if "user_id" in payload:
                return payload["user_id"]
            if "uid" in payload:
                return payload["uid"]
            if "sub" in payload:
                return payload["sub"]

        except Exception:
            pass

        return token

    if x_user_id:
        return x_user_id

    raise HTTPException(
        status_code=401,
        detail="Missing Authorization Header"
    )

class LiveLocationUpdate(BaseModel):
    latitude: float
    longitude: float
    battery: int = 100
    speed: Optional[float] = None
    accuracy: Optional[float] = None
    expires_in_minutes: int = 60

class LocationUpdatePayload(BaseModel):
    latitude: float
    longitude: float
    battery: Optional[int] = None
    device_id: Optional[str] = "default_device"
    expires_in_minutes: int = 60

@router.post("/live")
async def update_live_location(req: LiveLocationUpdate, uid: str = Depends(get_current_user)):
    await location_service.update_live_location(uid, req.latitude, req.longitude, req.battery, req.expires_in_minutes, req.speed, req.accuracy)
    return {"status": "updated"}

@router.post("/update")
async def update_location(req: LocationUpdatePayload, uid: str = Depends(get_current_user)):
    battery_val = req.battery if req.battery is not None else 100
    await location_service.update_live_location(uid, req.latitude, req.longitude, battery_val, req.expires_in_minutes)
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
    from app.database import get_database
    db = get_database()

    await db.location_permissions.update_one(
        {"owner_id": uid},
        {
            "$set": {
                "shared_with": req.friend_ids,
                "enabled": True,
                "updated_at": datetime.utcnow()
            },
            "$setOnInsert": {
                "created_at": datetime.utcnow()
            }
        },
        upsert=True
    )
    return {"status": "success", "shared_with": req.friend_ids, "enabled": True}

@router.post("/share/stop")
async def stop_location_sharing(uid: str = Depends(get_current_user)):
    from app.database import get_database
    db = get_database()

    await db.location_permissions.update_one(
        {"owner_id": uid},
        {"$set": {"enabled": False, "updated_at": datetime.utcnow()}},
        upsert=True
    )
    return {"status": "success", "enabled": False}

@router.get("/sharing")
async def get_sharing_status(uid: str = Depends(get_current_user)):
    from app.database import get_database
    db = get_database()

    perm = await db.location_permissions.find_one({"owner_id": uid})
    if not perm:
        return {"enabled": False, "shared_with": []}

    return {
        "enabled": perm.get("enabled", False),
        "shared_with": perm.get("shared_with", [])
    }

class GeofenceCreate(BaseModel):
    child_user_id: str
    name: str
    latitude: float
    longitude: float
    radius_meters: float = 100.0

@router.post("/geofences")
async def create_geofence(req: GeofenceCreate, uid: str = Depends(get_current_user)):
    from app.database import get_database
    db = get_database()

    doc = {
        "parent_user_id": uid,
        "child_user_id": req.child_user_id,
        "name": req.name,
        "latitude": req.latitude,
        "longitude": req.longitude,
        "radius_meters": req.radius_meters,
        "created_at": datetime.utcnow()
    }

    res = await db["geofences"].insert_one(doc)
    return {"status": "success", "geofence_id": str(res.inserted_id)}

@router.get("/geofences/{child_id}")
async def get_geofences(child_id: str, uid: str = Depends(get_current_user)):
    from app.database import get_database
    db = get_database()

    cursor = db["geofences"].find({"parent_user_id": uid, "child_user_id": child_id})
    geofences = await cursor.to_list(length=20)

    for g in geofences:
        g["_id"] = str(g["_id"])

    return geofences
