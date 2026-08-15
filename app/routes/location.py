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
    zone_type: str = "safe" # 'safe' or 'restricted'
    shape: str = "circle" # 'circle' or 'square'
    notify_on_enter: bool = True
    notify_on_exit: bool = True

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
        "zone_type": req.zone_type,
        "shape": req.shape,
        "notify_on_enter": req.notify_on_enter,
        "notify_on_exit": req.notify_on_exit,
        "created_at": datetime.utcnow()
    }
    
    res = await db["geofences"].insert_one(doc)
    return {"status": "success", "geofence_id": str(res.inserted_id)}

@router.get("/geofences")
async def get_geofences_query(child_id: Optional[str] = None, uid: str = Depends(get_current_user)):
    from app.database import get_database
    db = get_database()
    
    query = {"$or": [{"parent_user_id": uid}, {"child_user_id": uid}]}
    if child_id:
        query = {"$or": [
            {"parent_user_id": uid, "child_user_id": child_id},
            {"child_user_id": child_id},
            {"parent_user_id": uid}
        ]}
    
    cursor = db["geofences"].find(query)
    geofences = await cursor.to_list(length=50)
    
    for g in geofences:
        g["_id"] = str(g["_id"])
        g["id"] = str(g["_id"])
        
    return geofences

@router.get("/geofences/{child_id}")
async def get_geofences(child_id: str, uid: str = Depends(get_current_user)):
    from app.database import get_database
    db = get_database()
    
    cursor = db["geofences"].find({"$or": [
        {"parent_user_id": uid, "child_user_id": child_id},
        {"child_user_id": child_id},
        {"parent_user_id": uid}
    ]})
    geofences = await cursor.to_list(length=50)
    
    for g in geofences:
        g["_id"] = str(g["_id"])
        g["id"] = str(g["_id"])
        
    return geofences


@router.delete("/geofences/{geofence_id}")
async def delete_geofence(geofence_id: str, uid: str = Depends(get_current_user)):
    from app.database import get_database
    from bson import ObjectId
    db = get_database()
    try:
        obj_id = ObjectId(geofence_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid geofence ID.")
    result = await db["geofences"].delete_one({"_id": obj_id, "$or": [{"parent_user_id": uid}, {"child_user_id": uid}]})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Geofence not found or not owned by you.")
    # Clean up state doc
    await db["geofence_states"].delete_many({"geofence_id": geofence_id})
    return {"status": "success"}

