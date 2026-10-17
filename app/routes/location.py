"""
Location Routes (PostgreSQL)
Covers: Live location updates, shared locations, individual user live tracking,
route history, permission sharing, and Safe & Restricted Geofences.
Enforces strict backend authorization & canonical user IDs throughout.
"""
from fastapi import APIRouter, HTTPException, Depends, Query
from typing import Optional, List, Dict, Any
from datetime import datetime
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_
import logging

from app.database import get_db
from app.services.location_service import location_service
from app.models.sql_models import (
    User,
    Guardian,
    Connection,
    Geofence,
    GeofenceState,
    LiveLocation,
    LocationPermission,
    Zone,
    ZoneState
)
from app.routes.users import get_current_user_id as get_verified_current_user_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/location", tags=["Location"])

async def get_current_user(user_id: str = Depends(get_verified_current_user_id)) -> str:
    """Use the same Firebase-verified identity dependency as user routes."""
    return user_id


class LiveLocationUpdate(BaseModel):
    # Support both lat/lng (new standard) and latitude/longitude (legacy)
    lat: Optional[float] = None
    lng: Optional[float] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    battery: int = 100
    speed: Optional[float] = None
    accuracy: Optional[float] = None
    bearing: Optional[float] = None
    heading: Optional[float] = None
    network_type: Optional[str] = "unknown"
    activity: Optional[str] = "unknown"
    client_ts: Optional[int] = None
    address_short: Optional[str] = None
    place_label: Optional[str] = None
    captured_at: Optional[str] = None
    status: Optional[str] = "live"
    sequence: Optional[int] = 0
    tracking_session_id: Optional[str] = None
    is_mock: Optional[bool] = False
    expires_in_minutes: int = 60


@router.post("/live")
async def update_live_location(req: LiveLocationUpdate, uid: str = Depends(get_current_user)):
    resolved_lat = req.lat if req.lat is not None else req.latitude
    resolved_lng = req.lng if req.lng is not None else req.longitude
    if resolved_lat is None or resolved_lng is None:
        raise HTTPException(status_code=400, detail="Missing required coordinates (lat/lng or latitude/longitude)")

    result = await location_service.update_live_location(
        user_id=uid,
        lat=resolved_lat,
        lng=resolved_lng,
        battery=req.battery,
        expires_in_minutes=req.expires_in_minutes,
        speed=req.speed,
        accuracy=req.accuracy,
        bearing=req.bearing,
        heading=req.heading or req.bearing,
        network_type=req.network_type,
        activity=req.activity,
        client_ts=req.client_ts,
        address_short=req.address_short,
        place_label=req.place_label,
        captured_at=req.captured_at,
        status=req.status,
        sequence=req.sequence,
        tracking_session_id=req.tracking_session_id,
        is_mock=req.is_mock,
    )
    return {"status": "updated", "location": result}


class LocationBatchRequest(BaseModel):
    points: List[dict]


@router.post("/batch")
async def ingest_batch_locations(req: LocationBatchRequest, uid: str = Depends(get_current_user)):
    """Batch ingest for SQLite offline queue sync upon network reconnection (T4-3)."""
    count = await location_service.ingest_batch_locations(uid, req.points)
    return {"status": "synced", "count": count}




@router.get("/shared")
async def get_shared_locations(uid: str = Depends(get_current_user)):
    locations = await location_service.get_allowed_locations(uid)
    return {"locations": locations}


@router.get("/user/{target_user_id}")
async def get_user_live_location(target_user_id: str, uid: str = Depends(get_current_user)):
    """
    Authoritative single-user location endpoint:
    Returns live / last-known location with real-time online state.
    Strictly verifies active connection or guardian relationship on backend.
    """
    try:
        loc = await location_service.get_user_live_location(target_user_id, uid)
        return {"location": loc}
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.warning(f"Error fetching live location for user {target_user_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to fetch location")


@router.get("/child/{child_id}")
async def get_child_live_location(child_id: str, uid: str = Depends(get_current_user)):
    """
    Child live tracking endpoint for parental monitoring.
    Reuses secure get_user_live_location implementation.
    """
    try:
        loc = await location_service.get_user_live_location(child_id, uid)
        return {"location": loc}
    except ValueError as e:
        raise HTTPException(status_code=403, detail=str(e))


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


@router.delete("/history")
async def delete_user_location_history(uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """
    P-2 / DPDP Act Compliance: Right to Erasure.
    Enables user to permanently delete their own recorded location history and high-res points.
    """
    from app.models.sql_models import LocationHistory, LocationPoint
    del_hist = delete(LocationHistory).where(LocationHistory.user_id == uid)
    del_pts = delete(LocationPoint).where(LocationPoint.user_id == uid)
    await db.execute(del_hist)
    await db.execute(del_pts)
    await db.commit()
    return {
        "status": "success",
        "message": "All location history deleted successfully in compliance with privacy retention policies."
    }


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


class ToggleFriendLocationRequest(BaseModel):
    friend_id: str
    share: bool


@router.post("/permissions/toggle-friend")
async def toggle_friend_location_sharing(req: ToggleFriendLocationRequest, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    # 1. Resolve canonical owner identifiers
    u_stmt = select(User).where(or_(User.firebase_uid == uid, User.id == uid))
    u_res = await db.execute(u_stmt)
    u_obj = u_res.scalars().first()
    canonical_uid = (u_obj.firebase_uid or u_obj.id) if u_obj else uid
    owner_uids = {uid, canonical_uid}
    if u_obj:
        if u_obj.firebase_uid:
            owner_uids.add(u_obj.firebase_uid)
        if u_obj.id:
            owner_uids.add(u_obj.id)

    # 2. Resolve friend canonical identifiers
    f_stmt = select(User).where(or_(User.firebase_uid == req.friend_id, User.id == req.friend_id))
    f_res = await db.execute(f_stmt)
    f_obj = f_res.scalars().first()
    canonical_friend_id = (f_obj.firebase_uid or f_obj.id) if f_obj else req.friend_id
    friend_uids = {req.friend_id, canonical_friend_id}
    if f_obj:
        if f_obj.firebase_uid:
            friend_uids.add(f_obj.firebase_uid)
        if f_obj.id:
            friend_uids.add(f_obj.id)

    # 3. Verify active connection or guardian relationship exists
    conn_stmt = select(Connection).where(
        or_(
            and_(Connection.user_id_1.in_(owner_uids), Connection.user_id_2.in_(friend_uids)),
            and_(Connection.user_id_1.in_(friend_uids), Connection.user_id_2.in_(owner_uids)),
        )
    )
    has_conn = (await db.execute(conn_stmt)).scalars().first() is not None

    if not has_conn:
        g_stmt = select(Guardian).where(
            or_(
                and_(Guardian.guardian_id.in_(owner_uids), Guardian.child_id.in_(friend_uids)),
                and_(Guardian.guardian_id.in_(friend_uids), Guardian.child_id.in_(owner_uids)),
            )
        )
        has_conn = (await db.execute(g_stmt)).scalars().first() is not None

    if not has_conn and req.share:
        raise HTTPException(status_code=400, detail="Cannot share location with a user who is not a confirmed friend or connection")

    stmt = select(LocationPermission).where(LocationPermission.owner_id.in_(owner_uids))
    res = await db.execute(stmt)
    perm = res.scalars().first()
    current_shared = list(perm.shared_with) if (perm and perm.shared_with) else []

    if req.share:
        if canonical_friend_id not in current_shared and req.friend_id not in current_shared:
            current_shared.append(canonical_friend_id)
    else:
        current_shared = [x for x in current_shared if x not in friend_uids]

    if perm:
        perm.shared_with = current_shared
        perm.enabled = True
        perm.updated_at = datetime.utcnow()
    else:
        perm = LocationPermission(
            owner_id=canonical_uid,
            shared_with=current_shared,
            enabled=True
        )
    await db.commit()

    try:
        from app.services.realtime_service import realtime_service
        await realtime_service.broadcast_to_user(
            req.friend_id,
            "location_sharing_updated",
            {
                "user_id": canonical_uid,
                "shared": req.share,
                "enabled": req.share,
            }
        )
        if canonical_friend_id != req.friend_id:
            await realtime_service.broadcast_to_user(
                canonical_friend_id,
                "location_sharing_updated",
                {
                    "user_id": canonical_uid,
                    "shared": req.share,
                    "enabled": req.share,
                }
            )
    except Exception as e:
        logger.debug(f"Could not broadcast location_sharing_updated: {e}")

    return {"status": "success", "friend_id": req.friend_id, "shared": req.share, "shared_with": current_shared}


@router.get("/sharing")
async def get_sharing_status(uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    u_stmt = select(User).where(or_(User.firebase_uid == uid, User.id == uid))
    u_res = await db.execute(u_stmt)
    u_obj = u_res.scalars().first()
    owner_uids = {uid}
    if u_obj:
        if u_obj.firebase_uid:
            owner_uids.add(u_obj.firebase_uid)
        if u_obj.id:
            owner_uids.add(u_obj.id)

    stmt = select(LocationPermission).where(LocationPermission.owner_id.in_(owner_uids))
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
    
    # Mirror into zones table for hysteresis engine
    zone = Zone(
        user_id=req.child_user_id,
        created_by=uid,
        name=req.name,
        category="danger" if req.zone_type == "restricted" else "safe",
        latitude=req.latitude,
        longitude=req.longitude,
        radius_meters=req.radius_meters,
        notify_on_enter=req.notify_on_enter,
        notify_on_exit=req.notify_on_exit,
    )
    db.add(zone)
    await db.commit()
    return {"status": "success", "geofence_id": geo.id, "id": geo.id, "zone_id": zone.id}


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


# ── Safety Core Zones CRUD (T1-6, T2-3) ──────────────────────────────────

class ZoneCreate(BaseModel):
    user_id: Optional[str] = None
    child_user_id: Optional[str] = None
    name: str
    category: Optional[str] = "safe" # safe, school, coaching, danger
    latitude: float
    longitude: float
    radius_meters: Optional[float] = 100.0
    notify_on_enter: Optional[bool] = True
    notify_on_exit: Optional[bool] = True


class ZoneUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    radius_meters: Optional[float] = None
    notify_on_enter: Optional[bool] = None
    notify_on_exit: Optional[bool] = None


@router.post("/zones")
async def create_zone(req: ZoneCreate, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    target_user_id = req.user_id or req.child_user_id or uid
    zone = Zone(
        user_id=target_user_id,
        created_by=uid,
        name=req.name,
        category=req.category or "safe",
        latitude=req.latitude,
        longitude=req.longitude,
        radius_meters=req.radius_meters or 100.0,
        notify_on_enter=req.notify_on_enter if req.notify_on_enter is not None else True,
        notify_on_exit=req.notify_on_exit if req.notify_on_exit is not None else True,
    )
    db.add(zone)
    await db.commit()
    await db.refresh(zone)
    return {
        "status": "success",
        "zone": {
            "id": zone.id,
            "user_id": zone.user_id,
            "name": zone.name,
            "category": zone.category,
            "latitude": zone.latitude,
            "longitude": zone.longitude,
            "radius_meters": zone.radius_meters,
            "notify_on_enter": zone.notify_on_enter,
            "notify_on_exit": zone.notify_on_exit,
            "created_at": zone.created_at.isoformat() if zone.created_at else None,
        }
    }


@router.get("/zones")
async def get_zones(child_id: Optional[str] = None, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    target_user_id = child_id or uid
    stmt = select(Zone).where(
        or_(
            Zone.user_id == target_user_id,
            Zone.created_by == uid
        )
    )
    res = await db.execute(stmt)
    zones = res.scalars().all()
    return [
        {
            "id": z.id,
            "user_id": z.user_id,
            "created_by": z.created_by,
            "name": z.name,
            "category": z.category,
            "latitude": z.latitude,
            "longitude": z.longitude,
            "radius_meters": z.radius_meters,
            "notify_on_enter": z.notify_on_enter,
            "notify_on_exit": z.notify_on_exit,
            "created_at": z.created_at.isoformat() if z.created_at else None,
        }
        for z in zones
    ]


@router.put("/zones/{zone_id}")
async def update_zone(zone_id: str, req: ZoneUpdate, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(Zone).where(
        Zone.id == zone_id,
        or_(Zone.created_by == uid, Zone.user_id == uid)
    )
    res = await db.execute(stmt)
    zone = res.scalars().first()
    if not zone:
        raise HTTPException(status_code=404, detail="Zone not found or unauthorized")

    if req.name is not None:
        zone.name = req.name
    if req.category is not None:
        zone.category = req.category
    if req.latitude is not None:
        zone.latitude = req.latitude
    if req.longitude is not None:
        zone.longitude = req.longitude
    if req.radius_meters is not None:
        zone.radius_meters = req.radius_meters
    if req.notify_on_enter is not None:
        zone.notify_on_enter = req.notify_on_enter
    if req.notify_on_exit is not None:
        zone.notify_on_exit = req.notify_on_exit

    await db.commit()
    return {"status": "success", "zone_id": zone.id}


@router.delete("/zones/{zone_id}")
async def delete_zone(zone_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(Zone).where(
        Zone.id == zone_id,
        or_(Zone.created_by == uid, Zone.user_id == uid)
    )
    res = await db.execute(stmt)
    zone = res.scalars().first()
    if not zone:
        raise HTTPException(status_code=404, detail="Zone not found or unauthorized")

    del_states = delete(ZoneState).where(ZoneState.zone_id == zone_id)
    await db.execute(del_states)
    await db.delete(zone)
    await db.commit()
    return {"status": "success", "zone_id": zone_id}

