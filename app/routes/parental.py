"""
Parental Mode Routes
Covers: parent code lookup, guardian relationships, active trips,
monitoring events, notification preferences, and FCM token registration.
"""
import logging
from datetime import datetime, timedelta
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
import base64
import json

from app.database import fetch_one, fetch_all, execute, generate_id
from app.services.parental_service import (
    ensure_parent_code,
    create_guardian_link,
    remove_guardian_link,
    get_guardian_relationships,
    calculate_eta,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/parental", tags=["Parental Mode"])


# ─────────────────────────────────────────────────────────────────────────────
# Auth helper
# ─────────────────────────────────────────────────────────────────────────────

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


# ─────────────────────────────────────────────────────────────────────────────
# Parent Code
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/my-code")
async def get_my_parent_code(uid: str = Depends(get_current_user)):
    """Return (and lazily create) the caller's parent code."""
    code = await ensure_parent_code(uid)
    return {"parent_code": code}


@router.get("/lookup/{code}")
async def lookup_by_parent_code(code: str):
    """
    Resolve a parent code to minimal public info.
    Does NOT require auth so the child can resolve before account linking.
    Returns only name, user_id, profile_picture_url — no private data.
    """
    code = code.strip().upper()
    if not code.startswith("SHK-") or len(code) != 9:
        raise HTTPException(status_code=400, detail="Invalid parent code format.")
    user = await fetch_one("SELECT * FROM users WHERE parent_code = $1", code)
    if not user:
        raise HTTPException(status_code=404, detail="No account found with this parent code.")
    return {
        "user_id": user.get("firebase_uid") or user["id"],
        "name": user.get("name", ""),
        "profile_picture_url": user.get("profile_picture_url", ""),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Guardian Relationships
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/guardians")
async def list_guardians(uid: str = Depends(get_current_user)):
    """Return all guardian relationships for the current user (as guardian and as child)."""
    rows = await get_guardian_relationships(uid)
    enriched = []
    for row in rows:
        other_id = row["child_id"] if row["guardian_id"] == uid else row["guardian_id"]
        other_user = await fetch_one("SELECT name, profile_picture_url FROM users WHERE firebase_uid = $1 OR id = $1", other_id)
        enriched.append({
            "guardian_id": row["guardian_id"],
            "child_id": row["child_id"],
            "role": "guardian" if row["guardian_id"] == uid else "child",
            "other_name": other_user.get("name", "") if other_user else "",
            "other_profile_pic": other_user.get("profile_picture_url", "") if other_user else "",
            "created_at": row.get("created_at").isoformat() if isinstance(row.get("created_at"), datetime) else row.get("created_at"),
        })
    return enriched


class RevokeRequest(BaseModel):
    other_user_id: str


@router.post("/guardians/revoke")
async def revoke_guardian(req: RevokeRequest, uid: str = Depends(get_current_user)):
    """
    Child revokes a parent relationship, or parent removes a child.
    Accepts either direction.
    """
    as_child = await fetch_one("SELECT * FROM guardians WHERE guardian_id = $1 AND child_id = $2", req.other_user_id, uid)
    as_guardian = await fetch_one("SELECT * FROM guardians WHERE guardian_id = $1 AND child_id = $2", uid, req.other_user_id)

    if as_child:
        await remove_guardian_link(req.other_user_id, uid)
    elif as_guardian:
        await remove_guardian_link(uid, req.other_user_id)
    else:
        raise HTTPException(status_code=404, detail="No guardian relationship found.")

    # Remove from connections table too
    await execute(
        """DELETE FROM connections WHERE
           ((user_id_1 = $1 AND user_id_2 = $2) OR (user_id_1 = $2 AND user_id_2 = $1))
           AND connection_type = 'parent'""",
        uid, req.other_user_id
    )
    return {"status": "success", "message": "Guardian relationship removed."}


# ─────────────────────────────────────────────────────────────────────────────
# FCM Token
# ─────────────────────────────────────────────────────────────────────────────

class FcmTokenRequest(BaseModel):
    token: str


@router.post("/fcm-token")
async def register_fcm_token(req: FcmTokenRequest, uid: str = Depends(get_current_user)):
    """Store or update FCM token for push notifications."""
    user = await fetch_one("SELECT fcm_tokens FROM users WHERE firebase_uid = $1 OR id = $1", uid)
    tokens = []
    if user and user.get("fcm_tokens"):
        tokens = user["fcm_tokens"]
        if isinstance(tokens, str):
            try:
                tokens = json.loads(tokens)
            except Exception:
                tokens = []
    if req.token not in tokens:
        tokens.append(req.token)
    await execute(
        "UPDATE users SET fcm_tokens = $1::jsonb WHERE firebase_uid = $2 OR id = $2",
        json.dumps(tokens), uid
    )
    return {"status": "success"}


# ─────────────────────────────────────────────────────────────────────────────
# Active Trips
# ─────────────────────────────────────────────────────────────────────────────

class TripCreateRequest(BaseModel):
    child_user_id: str
    origin_lat: float
    origin_lng: float
    origin_name: str
    destination_lat: float
    destination_lng: float
    destination_name: str
    expected_route_polyline: Optional[str] = None  # Google encoded polyline
    expected_duration_minutes: Optional[int] = None


@router.post("/trips")
async def create_trip(req: TripCreateRequest, uid: str = Depends(get_current_user)):
    """Create an active trip. Marks any previous active trip completed."""
    # Verify guardian relationship
    guardian = await fetch_one("SELECT * FROM guardians WHERE guardian_id = $1 AND child_id = $2", uid, req.child_user_id)
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    now = datetime.utcnow()
    await execute(
        "UPDATE active_trips SET status = 'completed', completed_at = $1 WHERE parent_user_id = $2 AND child_user_id = $3 AND status = 'active'",
        now, uid, req.child_user_id
    )

    expected_arrival = None
    if req.expected_duration_minutes:
        expected_arrival = now + timedelta(minutes=req.expected_duration_minutes)

    trip_id = generate_id()
    await execute(
        """INSERT INTO active_trips (id, parent_user_id, child_user_id, origin_lat, origin_lng, origin_name, destination_lat, destination_lng, destination_name, expected_route_polyline, expected_arrival_time, status, started_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, 'active', $12)""",
        trip_id, uid, req.child_user_id, req.origin_lat, req.origin_lng, req.origin_name,
        req.destination_lat, req.destination_lng, req.destination_name,
        req.expected_route_polyline or "", expected_arrival, now
    )
    return {"status": "success", "trip_id": trip_id}


@router.get("/trips/{child_id}/active")
async def get_active_trip(child_id: str, uid: str = Depends(get_current_user)):
    """Get active trip for a child the caller is monitoring."""
    guardian = await fetch_one("SELECT * FROM guardians WHERE guardian_id = $1 AND child_id = $2", uid, child_id)
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")
    trip = await fetch_one("SELECT * FROM active_trips WHERE child_user_id = $1 AND status = 'active' LIMIT 1", child_id)
    if not trip:
        return {"trip": None}
    trip["_id"] = str(trip["id"])
    if trip.get("expected_arrival_time") and isinstance(trip["expected_arrival_time"], datetime):
        trip["expected_arrival_time"] = trip["expected_arrival_time"].isoformat()
    if trip.get("started_at") and isinstance(trip["started_at"], datetime):
        trip["started_at"] = trip["started_at"].isoformat()
    return {"trip": trip}


@router.post("/trips/{trip_id}/complete")
async def complete_trip(trip_id: str, uid: str = Depends(get_current_user)):
    """Parent manually ends a trip."""
    trip = await fetch_one("SELECT * FROM active_trips WHERE id = $1 AND parent_user_id = $2", trip_id, uid)
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    await execute(
        "UPDATE active_trips SET status = 'completed', completed_at = $1 WHERE id = $2",
        datetime.utcnow(), trip_id
    )
    return {"status": "success"}


@router.get("/trips/{child_id}/eta")
async def get_eta(child_id: str, uid: str = Depends(get_current_user)):
    """Real-time ETA for child's active trip."""
    guardian = await fetch_one("SELECT * FROM guardians WHERE guardian_id = $1 AND child_id = $2", uid, child_id)
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    trip = await fetch_one("SELECT * FROM active_trips WHERE child_user_id = $1 AND status = 'active' LIMIT 1", child_id)
    if not trip:
        raise HTTPException(status_code=404, detail="No active trip.")

    loc = await fetch_one("SELECT * FROM live_locations WHERE user_id = $1", child_id)
    if not loc:
        raise HTTPException(status_code=404, detail="No live location available.")

    eta_info = calculate_eta(
        loc["latitude"], loc["longitude"],
        trip["destination_lat"], trip["destination_lng"],
        loc.get("speed"),
    )
    return {
        "destination_name": trip.get("destination_name", ""),
        "remaining_distance_km": eta_info["remaining_distance_km"],
        "eta_minutes": eta_info["eta_minutes"],
        "child_speed_kmh": round((loc.get("speed") or 0) * 3.6, 1),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Monitoring Events Log
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/monitoring-events/{child_id}")
async def get_monitoring_events(child_id: str, uid: str = Depends(get_current_user)):
    """Return last 50 monitoring events for a child the caller is monitoring."""
    guardian = await fetch_one("SELECT * FROM guardians WHERE guardian_id = $1 AND child_id = $2", uid, child_id)
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")
    events = await fetch_all(
        "SELECT * FROM monitoring_events WHERE parent_user_id = $1 AND child_user_id = $2 ORDER BY created_at DESC LIMIT 50",
        uid, child_id
    )
    result = []
    for ev in events:
        ev["_id"] = str(ev["id"])
        if ev.get("created_at") and isinstance(ev["created_at"], datetime):
            ev["created_at"] = ev["created_at"].isoformat()
        result.append(ev)
    return {"events": result}


# ─────────────────────────────────────────────────────────────────────────────
# Notification Preferences
# ─────────────────────────────────────────────────────────────────────────────

class NotificationPrefsRequest(BaseModel):
    child_user_id: str
    disabled_types: List[str]  # e.g. ["battery_low", "journey_delayed"]


@router.post("/notification-preferences")
async def set_notification_prefs(req: NotificationPrefsRequest, uid: str = Depends(get_current_user)):
    pref_id = generate_id()
    now = datetime.utcnow()
    await execute(
        """INSERT INTO notification_preferences (id, parent_user_id, child_user_id, disabled_types, created_at, updated_at)
           VALUES ($1, $2, $3, $4::jsonb, $5, $5)
           ON CONFLICT (parent_user_id, child_user_id) DO UPDATE SET
           disabled_types = EXCLUDED.disabled_types,
           updated_at = EXCLUDED.updated_at""",
        pref_id, uid, req.child_user_id, json.dumps(req.disabled_types), now
    )
    return {"status": "success"}


@router.get("/notification-preferences/{child_id}")
async def get_notification_prefs(child_id: str, uid: str = Depends(get_current_user)):
    prefs = await fetch_one(
        "SELECT disabled_types FROM notification_preferences WHERE parent_user_id = $1 AND child_user_id = $2",
        uid, child_id
    )
    if not prefs:
        return {"disabled_types": []}
    disabled = prefs.get("disabled_types", [])
    if isinstance(disabled, str):
        try:
            disabled = json.loads(disabled)
        except Exception:
            disabled = []
    return {"disabled_types": disabled}


# ─────────────────────────────────────────────────────────────────────────────
# Location pausing
# ─────────────────────────────────────────────────────────────────────────────

class PauseRequest(BaseModel):
    parent_user_id: str
    paused: bool


@router.post("/location-sharing/pause")
async def pause_location_for_parent(req: PauseRequest, uid: str = Depends(get_current_user)):
    """Child pauses or resumes location sharing with a specific parent."""
    perm = await fetch_one("SELECT * FROM location_permissions WHERE owner_id = $1", uid)
    shared = []
    if perm and perm.get("shared_with"):
        shared = perm["shared_with"]
        if isinstance(shared, str):
            try:
                shared = json.loads(shared)
            except Exception:
                shared = []

    now = datetime.utcnow()
    if req.paused:
        shared = [x for x in shared if x != req.parent_user_id]
        if perm:
            await execute(
                "UPDATE location_permissions SET shared_with = $1::jsonb, updated_at = $2 WHERE owner_id = $3",
                json.dumps(shared), now, uid
            )
    else:
        if req.parent_user_id not in shared:
            shared.append(req.parent_user_id)
        if perm:
            await execute(
                "UPDATE location_permissions SET shared_with = $1::jsonb, enabled = true, updated_at = $2 WHERE owner_id = $3",
                json.dumps(shared), now, uid
            )
        else:
            await execute(
                "INSERT INTO location_permissions (id, owner_id, shared_with, enabled, created_at, updated_at) VALUES ($1, $2, $3::jsonb, true, $4, $4)",
                generate_id(), uid, json.dumps(shared), now
            )
    return {"status": "success", "paused": req.paused}
