"""
Parental Mode Routes (PostgreSQL)
Covers: parent code lookup, guardian relationships, active trips,
monitoring events, notification preferences, and FCM token registration.
"""
import logging
from datetime import datetime, timedelta
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, desc
import base64
import json

from app.database import get_db
from app.models.sql_models import (
    User,
    Guardian,
    Connection,
    ActiveTrip,
    MonitoringEvent,
    NotificationPreference,
    LiveLocation,
    LocationPermission
)
from app.services.parental_service import (
    ensure_parent_code,
    create_guardian_link,
    remove_guardian_link,
    get_guardian_relationships,
    calculate_eta,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/parental", tags=["Parental Mode"])

def get_current_user(authorization: Optional[str] = Header(None), x_user_id: Optional[str] = Header(None)) -> str:
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
        try:
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
            for key in ("user_id", "uid", "sub"):
                if key in payload:
                    return payload[key]
        except Exception:
            pass
    if x_user_id:
        return x_user_id
    raise HTTPException(status_code=401, detail="Unauthorized")


# ── Parent Code ─────────────────────────────────────────────────────────────

@router.get("/my-code")
async def get_my_parent_code(uid: str = Depends(get_current_user)):
    """Return (and lazily create) the caller's parent code."""
    code = await ensure_parent_code(uid)
    return {"parent_code": code}


@router.get("/lookup/{code}")
async def lookup_by_parent_code(code: str, db: AsyncSession = Depends(get_db)):
    """Resolve a parent code to minimal public info."""
    code = code.strip().upper()
    if not code:
        raise HTTPException(status_code=400, detail="Parent code is required.")
    
    clean_code = code if code.startswith("SHK-") else f"SHK-{code}"
    
    stmt = select(User).where(or_(User.parent_code == clean_code, User.parent_code == code))
    res = await db.execute(stmt)
    user = res.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="No account found with this parent code.")
    return {
        "user_id": user.firebase_uid or user.id,
        "name": user.name or f"{user.first_name} {user.last_name}".strip(),
        "profile_picture_url": user.profile_picture_url or "",
    }


# ── Guardian Relationships ─────────────────────────────────────────────────

@router.get("/guardians")
async def list_guardians(uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Return all guardian relationships for the current user."""
    rows = await get_guardian_relationships(uid)
    enriched = []
    for row in rows:
        other_id = row["child_id"] if row["guardian_id"] == uid else row["guardian_id"]
        stmt = select(User).where(or_(User.firebase_uid == other_id, User.id == other_id))
        res = await db.execute(stmt)
        other_user = res.scalars().first()
        enriched.append({
            "guardian_id": row["guardian_id"],
            "child_id": row["child_id"],
            "user_id": other_id,
            "other_user_id": other_id,
            "role": "guardian" if row["guardian_id"] == uid else "child",
            "is_my_child": (row["guardian_id"] == uid),
            "is_my_guardian": (row["child_id"] == uid),
            "other_name": (other_user.name or f"{other_user.first_name} {other_user.last_name}".strip()) if other_user else "",
            "other_profile_pic": other_user.profile_picture_url if other_user else "",
            "created_at": row.get("created_at"),
        })
    return enriched


class RevokeRequest(BaseModel):
    other_user_id: str


@router.post("/guardians/revoke")
async def revoke_guardian(req: RevokeRequest, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Child revokes a parent relationship, or parent removes a child."""
    # Check direction
    stmt1 = select(Guardian).where(Guardian.guardian_id == req.other_user_id, Guardian.child_id == uid)
    res1 = await db.execute(stmt1)
    as_child = res1.scalars().first()

    stmt2 = select(Guardian).where(Guardian.guardian_id == uid, Guardian.child_id == req.other_user_id)
    res2 = await db.execute(stmt2)
    as_guardian = res2.scalars().first()

    if as_child:
        await remove_guardian_link(req.other_user_id, uid)
    elif as_guardian:
        await remove_guardian_link(uid, req.other_user_id)
    else:
        raise HTTPException(status_code=404, detail="No guardian relationship found.")

    # Remove connection
    del_stmt = delete(Connection).where(
        or_(
            and_(Connection.user_id_1 == uid, Connection.user_id_2 == req.other_user_id, Connection.connection_type == "parent"),
            and_(Connection.user_id_1 == req.other_user_id, Connection.user_id_2 == uid, Connection.connection_type == "parent")
        )
    )
    await db.execute(del_stmt)
    await db.commit()
    return {"status": "success", "message": "Guardian relationship removed."}


# ── FCM Token ───────────────────────────────────────────────────────────────

class FcmTokenRequest(BaseModel):
    token: str


@router.post("/fcm-token")
async def register_fcm_token(req: FcmTokenRequest, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Store or update FCM token for push notifications."""
    stmt = select(User).where(or_(User.firebase_uid == uid, User.id == uid))
    res = await db.execute(stmt)
    user = res.scalars().first()
    if user:
        tokens = list(user.fcm_tokens or [])
        if req.token not in tokens:
            tokens.append(req.token)
            user.fcm_tokens = tokens
            await db.commit()
    return {"status": "success"}


# ── Active Trips ───────────────────────────────────────────────────────────

class TripCreateRequest(BaseModel):
    child_user_id: str
    origin_lat: float
    origin_lng: float
    origin_name: str
    destination_lat: float
    destination_lng: float
    destination_name: str
    expected_route_polyline: Optional[str] = None
    expected_duration_minutes: Optional[int] = None


@router.post("/trips")
async def create_trip(req: TripCreateRequest, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Create an active trip."""
    # Verify guardian relationship
    g_stmt = select(Guardian).where(Guardian.guardian_id == uid, Guardian.child_id == req.child_user_id)
    g_res = await db.execute(g_stmt)
    if not g_res.scalars().first():
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    now = datetime.utcnow()
    # Mark old trips completed
    upd_stmt = update(ActiveTrip).where(
        ActiveTrip.parent_user_id == uid,
        ActiveTrip.child_user_id == req.child_user_id,
        ActiveTrip.status == "active"
    ).values(status="completed", completed_at=now)
    await db.execute(upd_stmt)

    expected_arrival = None
    if req.expected_duration_minutes:
        expected_arrival = now + timedelta(minutes=req.expected_duration_minutes)

    trip = ActiveTrip(
        parent_user_id=uid,
        child_user_id=req.child_user_id,
        origin_lat=req.origin_lat,
        origin_lng=req.origin_lng,
        origin_name=req.origin_name,
        destination_lat=req.destination_lat,
        destination_lng=req.destination_lng,
        destination_name=req.destination_name,
        expected_route_polyline=req.expected_route_polyline or "",
        expected_arrival_time=expected_arrival,
        status="active",
        started_at=now,
        deviation_state={"consecutive_over_threshold": 0, "notified": False},
    )
    db.add(trip)
    await db.commit()
    return {"status": "success", "trip_id": trip.id}


@router.get("/trips/{child_id}/active")
async def get_active_trip(child_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Get active trip for child."""
    g_stmt = select(Guardian).where(Guardian.guardian_id == uid, Guardian.child_id == child_id)
    g_res = await db.execute(g_stmt)
    if not g_res.scalars().first():
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    stmt = select(ActiveTrip).where(ActiveTrip.child_user_id == child_id, ActiveTrip.status == "active")
    res = await db.execute(stmt)
    trip = res.scalars().first()
    if not trip:
        return {"trip": None}
    return {"trip": trip.to_dict()}


@router.post("/trips/{trip_id}/complete")
async def complete_trip(trip_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Parent manually ends a trip."""
    stmt = select(ActiveTrip).where(ActiveTrip.id == trip_id, ActiveTrip.parent_user_id == uid)
    res = await db.execute(stmt)
    trip = res.scalars().first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    trip.status = "completed"
    trip.completed_at = datetime.utcnow()
    await db.commit()
    return {"status": "success"}


@router.get("/trips/{child_id}/eta")
async def get_eta(child_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Real-time ETA for child's active trip."""
    g_stmt = select(Guardian).where(Guardian.guardian_id == uid, Guardian.child_id == child_id)
    g_res = await db.execute(g_stmt)
    if not g_res.scalars().first():
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    trip_stmt = select(ActiveTrip).where(ActiveTrip.child_user_id == child_id, ActiveTrip.status == "active")
    trip_res = await db.execute(trip_stmt)
    trip = trip_res.scalars().first()
    if not trip:
        raise HTTPException(status_code=404, detail="No active trip.")

    loc_stmt = select(LiveLocation).where(LiveLocation.user_id == child_id)
    loc_res = await db.execute(loc_stmt)
    loc = loc_res.scalars().first()
    if not loc:
        raise HTTPException(status_code=404, detail="No live location available.")

    eta_info = calculate_eta(
        loc.latitude, loc.longitude,
        trip.destination_lat, trip.destination_lng,
        loc.speed,
    )
    return {
        "destination_name": trip.destination_name or "",
        "remaining_distance_km": eta_info["remaining_distance_km"],
        "eta_minutes": eta_info["eta_minutes"],
        "child_speed_kmh": round((loc.speed or 0) * 3.6, 1),
    }


# ── Monitoring Events Log ──────────────────────────────────────────────────

@router.get("/monitoring-events/{child_id}")
async def get_monitoring_events(child_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Return last 50 monitoring events for a child."""
    g_stmt = select(Guardian).where(Guardian.guardian_id == uid, Guardian.child_id == child_id)
    g_res = await db.execute(g_stmt)
    if not g_res.scalars().first():
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    stmt = select(MonitoringEvent).where(
        MonitoringEvent.parent_user_id == uid,
        MonitoringEvent.child_user_id == child_id
    ).order_by(desc(MonitoringEvent.created_at)).limit(50)
    
    res = await db.execute(stmt)
    events = [ev.to_dict() for ev in res.scalars().all()]
    return {"events": events}


# ── Notification Preferences ───────────────────────────────────────────────

class NotificationPrefsRequest(BaseModel):
    child_user_id: str
    disabled_types: List[str]


@router.post("/notification-preferences")
async def set_notification_prefs(req: NotificationPrefsRequest, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(NotificationPreference).where(
        NotificationPreference.parent_user_id == uid,
        NotificationPreference.child_user_id == req.child_user_id
    )
    res = await db.execute(stmt)
    pref = res.scalars().first()
    if pref:
        pref.disabled_types = req.disabled_types
        pref.updated_at = datetime.utcnow()
    else:
        pref = NotificationPreference(
            parent_user_id=uid,
            child_user_id=req.child_user_id,
            disabled_types=req.disabled_types
        )
        db.add(pref)
    await db.commit()
    return {"status": "success"}


@router.get("/notification-preferences/{child_id}")
async def get_notification_prefs(child_id: str, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = select(NotificationPreference).where(
        NotificationPreference.parent_user_id == uid,
        NotificationPreference.child_user_id == child_id
    )
    res = await db.execute(stmt)
    pref = res.scalars().first()
    if not pref:
        return {"disabled_types": []}
    return {"disabled_types": pref.disabled_types or []}


# ── Location Pausing ───────────────────────────────────────────────────────

class PauseRequest(BaseModel):
    parent_user_id: str
    paused: bool


@router.post("/location-sharing/pause")
async def pause_location_for_parent(req: PauseRequest, uid: str = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Child pauses or resumes location sharing with a specific parent."""
    stmt = select(LocationPermission).where(LocationPermission.owner_id == uid)
    res = await db.execute(stmt)
    perm = res.scalars().first()
    if not perm:
        perm = LocationPermission(owner_id=uid, shared_with=[req.parent_user_id] if not req.paused else [], enabled=not req.paused)
        db.add(perm)
    else:
        shared = list(perm.shared_with or [])
        if req.paused:
            shared = [p for p in shared if p != req.parent_user_id]
        else:
            if req.parent_user_id not in shared:
                shared.append(req.parent_user_id)
            perm.enabled = True
        perm.shared_with = shared
        perm.updated_at = datetime.utcnow()
    await db.commit()
    return {"status": "success", "paused": req.paused}
