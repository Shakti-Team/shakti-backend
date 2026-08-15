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
from bson import ObjectId
import base64
import json

from app.database import get_database
from app.services.parental_service import (
    ensure_parent_code,
    create_guardian_link,
    remove_guardian_link,
    get_guardian_relationships,
    calculate_eta,
)
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/parental", tags=["Parental Mode"])


# ─────────────────────────────────────────────────────────────────────────────
# Auth helper (reuse same pattern as rest of app)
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
    db = get_database()
    user = await db["users"].find_one({"parent_code": code})
    if not user:
        raise HTTPException(status_code=404, detail="No account found with this parent code.")
    return {
        "user_id": user.get("firebase_uid", str(user["_id"])),
        "name": user.get("name", ""),
        "profile_picture_url": user.get("profile_picture_url", ""),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Guardian Relationships
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/guardians")
async def list_guardians(uid: str = Depends(get_current_user)):
    """Return all guardian relationships for the current user (as guardian and as child)."""
    db = get_database()
    rows = await get_guardian_relationships(uid)
    enriched = []
    for row in rows:
        other_id = row["child_id"] if row["guardian_id"] == uid else row["guardian_id"]
        other_user = await db["users"].find_one({"firebase_uid": other_id})
        enriched.append({
            "guardian_id": row["guardian_id"],
            "child_id": row["child_id"],
            "role": "guardian" if row["guardian_id"] == uid else "child",
            "other_name": other_user.get("name", "") if other_user else "",
            "other_profile_pic": other_user.get("profile_picture_url", "") if other_user else "",
            "created_at": row.get("created_at"),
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
    db = get_database()
    # Determine direction
    as_child = await db["guardians"].find_one({"guardian_id": req.other_user_id, "child_id": uid})
    as_guardian = await db["guardians"].find_one({"guardian_id": uid, "child_id": req.other_user_id})

    if as_child:
        await remove_guardian_link(req.other_user_id, uid)
    elif as_guardian:
        await remove_guardian_link(uid, req.other_user_id)
    else:
        raise HTTPException(status_code=404, detail="No guardian relationship found.")

    # Remove from connections collection too
    await db["connections"].delete_one({
        "$or": [
            {"user_id_1": uid, "user_id_2": req.other_user_id, "connection_type": "parent"},
            {"user_id_1": req.other_user_id, "user_id_2": uid, "connection_type": "parent"},
        ]
    })
    return {"status": "success", "message": "Guardian relationship removed."}


# ─────────────────────────────────────────────────────────────────────────────
# FCM Token
# ─────────────────────────────────────────────────────────────────────────────

class FcmTokenRequest(BaseModel):
    token: str


@router.post("/fcm-token")
async def register_fcm_token(req: FcmTokenRequest, uid: str = Depends(get_current_user)):
    """Store or update FCM token for push notifications."""
    db = get_database()
    await db["users"].update_one(
        {"firebase_uid": uid},
        {"$addToSet": {"fcm_tokens": req.token}},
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
    db = get_database()

    # Verify guardian relationship
    guardian = await db["guardians"].find_one({"guardian_id": uid, "child_id": req.child_user_id})
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    # Complete existing active trip
    now = datetime.utcnow()
    await db["active_trips"].update_many(
        {"parent_user_id": uid, "child_user_id": req.child_user_id, "status": "active"},
        {"$set": {"status": "completed", "completed_at": now}},
    )

    expected_arrival = None
    if req.expected_duration_minutes:
        expected_arrival = now + timedelta(minutes=req.expected_duration_minutes)

    doc = {
        "parent_user_id": uid,
        "child_user_id": req.child_user_id,
        "origin_lat": req.origin_lat,
        "origin_lng": req.origin_lng,
        "origin_name": req.origin_name,
        "destination_lat": req.destination_lat,
        "destination_lng": req.destination_lng,
        "destination_name": req.destination_name,
        "expected_route_polyline": req.expected_route_polyline or "",
        "expected_arrival_time": expected_arrival,
        "status": "active",
        "started_at": now,
        "deviation_state": {"consecutive_over_threshold": 0, "notified": False},
    }
    res = await db["active_trips"].insert_one(doc)
    return {"status": "success", "trip_id": str(res.inserted_id)}


@router.get("/trips/{child_id}/active")
async def get_active_trip(child_id: str, uid: str = Depends(get_current_user)):
    """Get active trip for a child the caller is monitoring."""
    db = get_database()
    guardian = await db["guardians"].find_one({"guardian_id": uid, "child_id": child_id})
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")
    trip = await db["active_trips"].find_one({"child_user_id": child_id, "status": "active"})
    if not trip:
        return {"trip": None}
    trip["_id"] = str(trip["_id"])
    if trip.get("expected_arrival_time"):
        trip["expected_arrival_time"] = trip["expected_arrival_time"].isoformat()
    if trip.get("started_at"):
        trip["started_at"] = trip["started_at"].isoformat()
    return {"trip": trip}


@router.post("/trips/{trip_id}/complete")
async def complete_trip(trip_id: str, uid: str = Depends(get_current_user)):
    """Parent manually ends a trip."""
    db = get_database()
    try:
        obj_id = ObjectId(trip_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid trip ID.")
    trip = await db["active_trips"].find_one({"_id": obj_id, "parent_user_id": uid})
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    await db["active_trips"].update_one(
        {"_id": obj_id},
        {"$set": {"status": "completed", "completed_at": datetime.utcnow()}},
    )
    return {"status": "success"}


@router.get("/trips/{child_id}/eta")
async def get_eta(child_id: str, uid: str = Depends(get_current_user)):
    """Real-time ETA for child's active trip."""
    db = get_database()
    guardian = await db["guardians"].find_one({"guardian_id": uid, "child_id": child_id})
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")

    trip = await db["active_trips"].find_one({"child_user_id": child_id, "status": "active"})
    if not trip:
        raise HTTPException(status_code=404, detail="No active trip.")

    loc = await db["live_locations"].find_one({"user_id": child_id})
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
    db = get_database()
    guardian = await db["guardians"].find_one({"guardian_id": uid, "child_id": child_id})
    if not guardian:
        raise HTTPException(status_code=403, detail="No approved guardian relationship.")
    cursor = db["monitoring_events"].find(
        {"parent_user_id": uid, "child_user_id": child_id}
    ).sort("created_at", -1).limit(50)
    events = []
    async for ev in cursor:
        ev["_id"] = str(ev["_id"])
        if ev.get("created_at"):
            ev["created_at"] = ev["created_at"].isoformat()
        events.append(ev)
    return {"events": events}


# ─────────────────────────────────────────────────────────────────────────────
# Notification Preferences
# ─────────────────────────────────────────────────────────────────────────────

class NotificationPrefsRequest(BaseModel):
    child_user_id: str
    disabled_types: List[str]  # e.g. ["battery_low", "journey_delayed"]


@router.post("/notification-preferences")
async def set_notification_prefs(req: NotificationPrefsRequest, uid: str = Depends(get_current_user)):
    db = get_database()
    await db["notification_preferences"].update_one(
        {"parent_user_id": uid, "child_user_id": req.child_user_id},
        {"$set": {"disabled_types": req.disabled_types, "updated_at": datetime.utcnow()},
         "$setOnInsert": {"created_at": datetime.utcnow()}},
        upsert=True,
    )
    return {"status": "success"}


@router.get("/notification-preferences/{child_id}")
async def get_notification_prefs(child_id: str, uid: str = Depends(get_current_user)):
    db = get_database()
    prefs = await db["notification_preferences"].find_one(
        {"parent_user_id": uid, "child_user_id": child_id}
    )
    if not prefs:
        return {"disabled_types": []}
    return {"disabled_types": prefs.get("disabled_types", [])}


# ─────────────────────────────────────────────────────────────────────────────
# Location pausing
# ─────────────────────────────────────────────────────────────────────────────

class PauseRequest(BaseModel):
    parent_user_id: str
    paused: bool


@router.post("/location-sharing/pause")
async def pause_location_for_parent(req: PauseRequest, uid: str = Depends(get_current_user)):
    """Child pauses or resumes location sharing with a specific parent."""
    db = get_database()
    if req.paused:
        await db["location_permissions"].update_one(
            {"owner_id": uid},
            {"$pull": {"shared_with": req.parent_user_id}, "$set": {"updated_at": datetime.utcnow()}},
        )
    else:
        await db["location_permissions"].update_one(
            {"owner_id": uid},
            {"$addToSet": {"shared_with": req.parent_user_id},
             "$set": {"enabled": True, "updated_at": datetime.utcnow()},
             "$setOnInsert": {"created_at": datetime.utcnow()}},
            upsert=True,
        )
    return {"status": "success", "paused": req.paused}
