"""
Location Routes (PostgreSQL)
Covers: Live location updates, shared locations, child live tracking,
route history, permission sharing, and Safe & Restricted Geofences.
"""
from fastapi import APIRouter, HTTPException, Depends, Header, Query
from typing import Optional, List, Dict, Any
from datetime import datetime
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_
import base64
import json

from app.database import get_db
from app.services.location_service import location_service
from app.models.sql_models import (
    User,
    Guardian,
    Connection,
    Geofence,
    GeofenceState,
    LiveLocation,
    LocationPermission
)

router = APIRouter(prefix="/api/location", tags=["Location"])

def get_current_user(authorization: Optional[str] = Header(None)) -> str:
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
    await location_service.update_live_location(
        uid, req.latitude, req.longitude, req.battery,
        req.expires_in_minutes, req.speed, req.accuracy
    )
    return {"status": "updated"}


@router.get("/shared")
async def get_shared_locations(uid: str = Depends(get_current_user)):
    locations = await location_service.get_allowed_locations(uid)
    return {"locations": locations}


@router.get("/child/{child_id}")
async def get_child_live_location(child_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    # Check guardian or connection permission
    is_allowed = False
    if uid == child_id:
        is_allowed = True
    else:
        g_stmt = select(Guardian).where(
            or_(
                and_(Guardian.guardian_id == uid, Guardian.child_id == child_id),
                and_(Guardian.guardian_id == child_id, Guardian.child_id == uid),
            )
        )
        g_res = await db.execute(g_stmt)
        if g_res.scalars().first():
            is_allowed = True
        else:
            c_stmt = select(Connection).where(
                and_(
                    Connection.connection_type == "parent",
                    or_(
                        and_(Connection.user_id_1 == uid, Connection.user_id_2 == child_id),
                        and_(Connection.user_id_1 == child_id, Connection.user_id_2 == uid),
                    )
                )
            )
            c_res = await db.execute(c_stmt)
            if c_res.scalars().first():
                is_allowed = True

    if not is_allowed:
        raise HTTPException(status_code=403, detail="Not authorized to view this location.")

    loc_stmt = select(LiveLocation).where(LiveLocation.user_id == child_id)
    loc_res = await db.execute(loc_stmt)
    loc = loc_res.scalars().first()
    if not loc:
        return {"location": None}

    loc_dict = loc.to_dict()
    u_stmt = select(User).where(or_(User.firebase_uid == child_id, User.id == child_id))
    u_res = await db.execute(u_stmt)
    u = u_res.scalars().first()
    if u:
        loc_dict["name"] = u.name or u.username or ""
        loc_dict["username"] = u.username or u.name or ""
        loc_dict["profile_picture_url"] = u.profile_picture_url or ""
    return {"location": loc_dict}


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
async def share_location(req: ShareLocationRequest, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(LocationPermission).where(LocationPermission.owner_id == uid)
    res = await db.execute(stmt)
    perm = res.scalars().first()
    if perm:
        perm.shared_with = req.friend_ids
        perm.enabled = True
        perm.updated_at = datetime.utcnow()
    else:
        perm = LocationPermission(
            owner_id=uid,
            shared_with=req.friend_ids,
            enabled=True
        )
        db.add(perm)
    await db.commit()
    return {"status": "success", "shared_with": req.friend_ids, "enabled": True}


@router.post("/share/stop")
async def stop_location_sharing(uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(LocationPermission).where(LocationPermission.owner_id == uid)
    res = await db.execute(stmt)
    perm = res.scalars().first()
    if perm:
        perm.enabled = False
        perm.updated_at = datetime.utcnow()
        await db.commit()
    return {"status": "success", "enabled": False}


@router.get("/sharing")
async def get_sharing_status(uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(LocationPermission).where(LocationPermission.owner_id == uid)
    res = await db.execute(stmt)
    perm = res.scalars().first()
    if not perm:
        return {"enabled": False, "shared_with": []}
    return {
        "enabled": perm.enabled,
        "shared_with": perm.shared_with or []
    }


# ── Safe & Restricted Geofences ──────────────────────────────────────────

class GeofenceCreate(BaseModel):
    child_user_id: str
    name: str
    latitude: float
    longitude: float
    radius_meters: float = 100.0
    zone_type: str = "safe"  # 'safe' or 'restricted'
    shape: str = "circle"    # 'circle' or 'square'
    notify_on_enter: bool = True
    notify_on_exit: bool = True


@router.post("/geofences")
async def create_geofence(req: GeofenceCreate, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    geo = Geofence(
        parent_user_id=uid,
        child_user_id=req.child_user_id,
        name=req.name,
        latitude=req.latitude,
        longitude=req.longitude,
        radius_meters=req.radius_meters,
        zone_type=req.zone_type,
        shape=req.shape,
        notify_on_enter=req.notify_on_enter,
        notify_on_exit=req.notify_on_exit,
    )
    db.add(geo)
    await db.commit()
    return {"status": "success", "geofence_id": geo.id, "id": geo.id}


@router.get("/geofences")
async def get_geofences_query(child_id: Optional[str] = None, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if child_id:
        stmt = select(Geofence).where(
            or_(
                and_(Geofence.parent_user_id == uid, Geofence.child_user_id == child_id),
                Geofence.child_user_id == child_id,
                Geofence.parent_user_id == uid
            )
        )
    else:
        stmt = select(Geofence).where(
            or_(Geofence.parent_user_id == uid, Geofence.child_user_id == uid)
        )

    res = await db.execute(stmt)
    geofences = [g.to_dict() for g in res.scalars().all()]
    return geofences


@router.get("/geofences/{child_id}")
async def get_geofences(child_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(Geofence).where(
        or_(
            and_(Geofence.parent_user_id == uid, Geofence.child_user_id == child_id),
            Geofence.child_user_id == child_id,
            Geofence.parent_user_id == uid
        )
    )
    res = await db.execute(stmt)
    geofences = [g.to_dict() for g in res.scalars().all()]
    return geofences


@router.delete("/geofences/{geofence_id}")
async def delete_geofence(geofence_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(Geofence).where(
        Geofence.id == geofence_id,
        or_(Geofence.parent_user_id == uid, Geofence.child_user_id == uid)
    )
    res = await db.execute(stmt)
    geo = res.scalars().first()
    if not geo:
        raise HTTPException(status_code=404, detail="Geofence not found or not owned by you.")

    del_states = delete(GeofenceState).where(GeofenceState.geofence_id == geofence_id)
    await db.execute(del_states)
    await db.delete(geo)
    await db.commit()
    return {"status": "success"}
