"""
Parental Monitoring Service
Handles: parent code generation, guardian linking, geofence state machine,
route deviation, stationary detection, journey delay, battery alerts,
and FCM push notification delivery.
"""
import logging
import math
import random
import string
from datetime import datetime, timedelta
from typing import Optional

from app.database import get_database
from app.config import settings

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# FCM initialisation (best-effort – app works without it)
# ─────────────────────────────────────────────────────────────────────────────
_fcm_ready = False
try:
    import firebase_admin
    from firebase_admin import credentials as fb_creds, messaging

    if settings.FIREBASE_ADMIN_CREDENTIALS and not firebase_admin._apps:
        cred = fb_creds.Certificate(settings.FIREBASE_ADMIN_CREDENTIALS)
        firebase_admin.initialize_app(cred)
        _fcm_ready = True
        logger.info("Firebase Admin SDK initialised for FCM.")
    elif firebase_admin._apps:
        _fcm_ready = True
except Exception as exc:
    logger.warning(f"Firebase Admin SDK not available – FCM disabled: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres between two lat/lng points."""
    R = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _point_to_segment_distance(px, py, ax, ay, bx, by) -> float:
    """Minimum great-circle distance (m) from point P to segment AB (lat/lng)."""
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return _haversine_meters(px, py, ax, ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return _haversine_meters(px, py, ax + t * dx, ay + t * dy)


def _min_distance_to_polyline(lat: float, lng: float, coords: list) -> float:
    """Minimum distance (m) from a point to a list of (lat, lng) tuples."""
    if not coords:
        return float("inf")
    min_d = float("inf")
    for i in range(len(coords) - 1):
        d = _point_to_segment_distance(lat, lng, coords[i][0], coords[i][1],
                                        coords[i + 1][0], coords[i + 1][1])
        if d < min_d:
            min_d = d
    return min_d


def _decode_polyline(encoded: str) -> list:
    """Decode a Google encoded polyline string to a list of (lat, lng) tuples."""
    try:
        import polyline as polyline_lib
        return polyline_lib.decode(encoded)
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────────
# Parent code generation
# ─────────────────────────────────────────────────────────────────────────────

async def generate_parent_code() -> str:
    """Generate a unique SHK-XXXXX code, retrying on collision."""
    db = get_database()
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        suffix = "".join(random.choices(alphabet, k=5))
        code = f"SHK-{suffix}"
        existing = await db["users"].find_one({"parent_code": code})
        if not existing:
            return code
    # Extremely unlikely fallback
    return f"SHK-{''.join(random.choices(alphabet, k=7))}"


async def ensure_parent_code(user_id: str) -> str:
    """Return existing parent_code or generate and persist a new one."""
    db = get_database()
    user = await db["users"].find_one({"firebase_uid": user_id})
    if user and user.get("parent_code"):
        return user["parent_code"]
    code = await generate_parent_code()
    await db["users"].update_one(
        {"firebase_uid": user_id},
        {"$set": {"parent_code": code}},
        upsert=True,
    )
    return code


# ─────────────────────────────────────────────────────────────────────────────
# Guardian relationship management
# ─────────────────────────────────────────────────────────────────────────────

async def create_guardian_link(guardian_id: str, child_id: str):
    """Insert a guardians document. Idempotent."""
    db = get_database()
    existing = await db["guardians"].find_one({"guardian_id": guardian_id, "child_id": child_id})
    if not existing:
        await db["guardians"].insert_one({
            "guardian_id": guardian_id,
            "child_id": child_id,
            "created_at": datetime.utcnow(),
        })
    # Also ensure location permission entry exists and is enabled
    await db["location_permissions"].update_one(
        {"owner_id": child_id},
        {
            "$addToSet": {"shared_with": guardian_id},
            "$set": {"enabled": True, "updated_at": datetime.utcnow()},
            "$setOnInsert": {"created_at": datetime.utcnow()},
        },
        upsert=True,
    )


async def remove_guardian_link(guardian_id: str, child_id: str):
    """Remove guardians document and revoke location permission."""
    db = get_database()
    await db["guardians"].delete_one({"guardian_id": guardian_id, "child_id": child_id})
    await db["location_permissions"].update_one(
        {"owner_id": child_id},
        {"$pull": {"shared_with": guardian_id}, "$set": {"updated_at": datetime.utcnow()}},
    )


async def get_guardian_relationships(user_id: str) -> list:
    """Return all guardian rows where user is either guardian or child."""
    db = get_database()
    cursor = db["guardians"].find({"$or": [{"guardian_id": user_id}, {"child_id": user_id}]})
    results = []
    async for g in cursor:
        g["_id"] = str(g["_id"])
        results.append(g)
    return results


# ─────────────────────────────────────────────────────────────────────────────
# FCM push notification
# ─────────────────────────────────────────────────────────────────────────────

async def send_fcm_notification(user_id: str, title: str, body: str, data: Optional[dict] = None):
    """Send FCM push to all tokens registered for user_id. Best-effort."""
    if not _fcm_ready:
        return
    db = get_database()
    user = await db["users"].find_one({"firebase_uid": user_id})
    if not user:
        return
    tokens = user.get("fcm_tokens", [])
    if isinstance(tokens, str) and tokens:
        tokens = [tokens]
    if not tokens:
        return
    try:
        from firebase_admin import messaging
        for token in tokens:
            msg = messaging.Message(
                notification=messaging.Notification(title=title, body=body),
                data={k: str(v) for k, v in (data or {}).items()},
                token=token,
            )
            messaging.send(msg)
    except Exception as exc:
        logger.warning(f"FCM send failed for {user_id}: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# Monitoring event recording
# ─────────────────────────────────────────────────────────────────────────────

async def record_monitoring_event(
    parent_id: str,
    child_id: str,
    event_type: str,
    event_data: dict,
    trip_id: Optional[str] = None,
) -> bool:
    """
    Persist a monitoring event and check cooldown.
    Returns True if the event was new (cooldown not hit), False otherwise.
    """
    db = get_database()
    cooldown_minutes = 10
    cutoff = datetime.utcnow() - timedelta(minutes=cooldown_minutes)
    recent = await db["monitoring_events"].find_one({
        "parent_user_id": parent_id,
        "child_user_id": child_id,
        "event_type": event_type,
        "created_at": {"$gte": cutoff},
    })
    if recent:
        return False

    await db["monitoring_events"].insert_one({
        "parent_user_id": parent_id,
        "child_user_id": child_id,
        "event_type": event_type,
        "event_data": event_data,
        "trip_id": trip_id,
        "created_at": datetime.utcnow(),
    })
    return True


async def should_notify(parent_id: str, child_id: str, event_type: str) -> bool:
    """Check parent notification preferences before sending."""
    db = get_database()
    prefs = await db["notification_preferences"].find_one({
        "parent_user_id": parent_id,
        "child_user_id": child_id,
    })
    if not prefs:
        return True  # default: all notifications enabled
    disabled = prefs.get("disabled_types", [])
    return event_type not in disabled


async def notify_parent(parent_id: str, child_id: str, event_type: str, title: str, body: str, data: Optional[dict] = None):
    """Record event + send WebSocket + FCM to parent if preferences allow."""
    if not await should_notify(parent_id, child_id, event_type):
        return
    recorded = await record_monitoring_event(parent_id, child_id, event_type, data or {})
    if not recorded:
        return  # cooldown hit

    # WebSocket (real-time, if parent is online)
    try:
        from app.services.realtime_service import realtime_service
        await realtime_service.send_personal_message(parent_id, {
            "type": "parental_alert",
            "event_type": event_type,
            "title": title,
            "body": body,
            "child_id": child_id,
            "data": data or {},
            "timestamp": datetime.utcnow().isoformat(),
        })
    except Exception as exc:
        logger.warning(f"WS parental alert failed: {exc}")

    # FCM (remote push, works when parent app is closed)
    await send_fcm_notification(parent_id, title, body, data)

    # Automated safety alert message in the 1-on-1 chat room
    try:
        uids = sorted([parent_id, child_id])
        room_id = f"room_{uids[0]}_{uids[1]}"
        
        db = get_database()
        alert_content = f"📍 [Safety Alert] {title}\n{body}"
        
        chat_msg = {
            "room_id": room_id,
            "sender_id": child_id,
            "receiver_id": parent_id,
            "content": alert_content,
            "msg_type": "system_alert",
            "status": "sent",
            "timestamp": datetime.utcnow()
        }
        res = await db.chat_messages.insert_one(chat_msg)
        
        from app.services.realtime_service import realtime_service
        await realtime_service.send_personal_message(parent_id, {
            "type": "chat",
            "room_id": room_id,
            "sender_id": child_id,
            "content": alert_content,
            "msg_type": "system_alert",
            "id": str(res.inserted_id),
            "timestamp": chat_msg["timestamp"].isoformat()
        })
    except Exception as chat_err:
        logger.warning(f"Auto chat alert failed: {chat_err}")


# ─────────────────────────────────────────────────────────────────────────────
# Geofence state machine
# ─────────────────────────────────────────────────────────────────────────────

async def check_geofences(child_id: str, lat: float, lng: float):
    """
    Evaluate all geofences for child_id. Detect enter/exit transitions
    using a debounce mechanism (2 consecutive updates required).
    """
    db = get_database()
    geofences = await db["geofences"].find({"child_user_id": child_id}).to_list(length=20)

    for geo in geofences:
        geo_id = str(geo["_id"])
        dist = _haversine_meters(lat, lng, geo["latitude"], geo["longitude"])
        is_inside = dist <= geo.get("radius_meters", 100.0)

        # Load persisted state
        state_doc = await db["geofence_states"].find_one({
            "geofence_id": geo_id,
            "child_user_id": child_id,
        })

        prev_inside = state_doc.get("is_inside") if state_doc else None
        consecutive = state_doc.get("consecutive_count", 0) if state_doc else 0
        last_event = state_doc.get("last_event_type") if state_doc else None

        # Increment or reset consecutive counter
        if prev_inside is None:
            new_consecutive = 1
        elif prev_inside == is_inside:
            new_consecutive = consecutive + 1
        else:
            new_consecutive = 1  # direction changed

        # Update state
        await db["geofence_states"].update_one(
            {"geofence_id": geo_id, "child_user_id": child_id},
            {"$set": {
                "is_inside": is_inside,
                "consecutive_count": new_consecutive,
                "updated_at": datetime.utcnow(),
            }, "$setOnInsert": {"created_at": datetime.utcnow()}},
            upsert=True,
        )

        # Need 2 consecutive updates in the new direction before firing event
        if new_consecutive < 2:
            continue

        event_type = "enter" if is_inside else "exit"

        # Skip if the last recorded event was the same direction (no transition)
        if last_event == event_type:
            continue

        # Record geofence event
        geo_name = geo.get("name", "Safe Zone")
        await db["geofence_events"].insert_one({
            "geofence_id": geo_id,
            "child_user_id": child_id,
            "event_type": event_type,
            "latitude": lat,
            "longitude": lng,
            "timestamp": datetime.utcnow(),
        })

        # Update last event direction
        await db["geofence_states"].update_one(
            {"geofence_id": geo_id, "child_user_id": child_id},
            {"$set": {"last_event_type": event_type}},
        )

        # Notify parent
        parent_id = geo.get("parent_user_id")
        if not parent_id:
            continue

        # Fetch child name for notification
        child_user = await db["users"].find_one({"firebase_uid": child_id})
        child_name = child_user.get("name", "Your child") if child_user else "Your child"

        zone_type = geo.get("zone_type", "safe")
        if zone_type == "restricted":
            if event_type == "enter" and geo.get("notify_on_enter", True):
                await notify_parent(
                    parent_id, child_id, "danger_zone",
                    f"⚠️ DANGER: Entered Restricted Area",
                    f"⚠️ ALERT: {child_name} has entered restricted/danger zone '{geo_name}'. Please check on them immediately!",
                    {"geofence_id": geo_id, "geofence_name": geo_name, "zone_type": "restricted"},
                )
            elif event_type == "exit" and geo.get("notify_on_exit", True):
                await notify_parent(
                    parent_id, child_id, "safe_exit",
                    f"Left Restricted Area",
                    f"{child_name} has left restricted zone '{geo_name}'.",
                    {"geofence_id": geo_id, "geofence_name": geo_name, "zone_type": "restricted"},
                )
        else:
            if event_type == "enter" and geo.get("notify_on_enter", True):
                await notify_parent(
                    parent_id, child_id, "geofence_enter",
                    f"Arrived at {geo_name}",
                    f"{child_name} has arrived at {geo_name}.",
                    {"geofence_id": geo_id, "geofence_name": geo_name},
                )
            elif event_type == "exit" and geo.get("notify_on_exit", True):
                await notify_parent(
                    parent_id, child_id, "geofence_exit",
                    f"Left {geo_name}",
                    f"{child_name} has left {geo_name}.",
                    {"geofence_id": geo_id, "geofence_name": geo_name},
                )


# ─────────────────────────────────────────────────────────────────────────────
# Active trip monitoring
# ─────────────────────────────────────────────────────────────────────────────

async def check_active_trip(child_id: str, lat: float, lng: float, speed: Optional[float]):
    """
    Run route deviation, stationary, delay, and arrival checks for any
    active trip assigned to child_id.
    """
    db = get_database()
    trip = await db["active_trips"].find_one({"child_user_id": child_id, "status": "active"})
    if not trip:
        return

    trip_id = str(trip["_id"])
    parent_id = trip["parent_user_id"]
    child_user = await db["users"].find_one({"firebase_uid": child_id})
    child_name = child_user.get("name", "Your child") if child_user else "Your child"

    # ── Arrival check ────────────────────────────────────────────────────────
    dest_lat = trip["destination_lat"]
    dest_lng = trip["destination_lng"]
    dist_to_dest = _haversine_meters(lat, lng, dest_lat, dest_lng)
    if dist_to_dest <= 100:
        await db["active_trips"].update_one(
            {"_id": trip["_id"]},
            {"$set": {"status": "completed", "completed_at": datetime.utcnow()}},
        )
        await notify_parent(
            parent_id, child_id, "arrived",
            f"{child_name} has arrived",
            f"{child_name} has arrived at {trip.get('destination_name', 'the destination')}.",
            {"trip_id": trip_id},
        )
        return  # no further checks needed once arrived

    # ── Route deviation check ─────────────────────────────────────────────
    polyline_encoded = trip.get("expected_route_polyline", "")
    if polyline_encoded:
        coords = _decode_polyline(polyline_encoded)
        if coords:
            deviation_m = _min_distance_to_polyline(lat, lng, coords)
            dev_state = trip.get("deviation_state", {})
            prev_deviation = dev_state.get("consecutive_over_threshold", 0)

            if deviation_m > 300:
                new_count = prev_deviation + 1
                await db["active_trips"].update_one(
                    {"_id": trip["_id"]},
                    {"$set": {"deviation_state.consecutive_over_threshold": new_count}},
                )
                if new_count >= 2:
                    # Check if already notified and child hasn't returned
                    if not dev_state.get("notified"):
                        dist_str = f"{int(deviation_m)} m"
                        await notify_parent(
                            parent_id, child_id, "route_deviation",
                            "Route changed significantly",
                            f"{child_name} is {dist_str} off the expected route. Please check their location.",
                            {"trip_id": trip_id, "deviation_meters": int(deviation_m)},
                        )
                        await db["active_trips"].update_one(
                            {"_id": trip["_id"]},
                            {"$set": {"deviation_state.notified": True}},
                        )
            else:
                # Reset when back on route
                if dev_state.get("notified") and deviation_m < 150:
                    await db["active_trips"].update_one(
                        {"_id": trip["_id"]},
                        {"$set": {"deviation_state": {"consecutive_over_threshold": 0, "notified": False}}},
                    )
                elif not dev_state.get("notified"):
                    await db["active_trips"].update_one(
                        {"_id": trip["_id"]},
                        {"$set": {"deviation_state.consecutive_over_threshold": 0}},
                    )

    # ── Stationary detection ──────────────────────────────────────────────
    now = datetime.utcnow()
    is_stationary = speed is not None and speed < 0.5  # ~1.8 km/h threshold

    if is_stationary:
        stationary_since = trip.get("stationary_since")
        if stationary_since is None:
            await db["active_trips"].update_one(
                {"_id": trip["_id"]},
                {"$set": {"stationary_since": now}},
            )
        else:
            # Ensure it's a datetime
            if isinstance(stationary_since, str):
                stationary_since = datetime.fromisoformat(stationary_since)
            elapsed = (now - stationary_since).total_seconds() / 60
            if elapsed >= 15 and not trip.get("unusual_stop_notified"):
                await notify_parent(
                    parent_id, child_id, "unusual_stop",
                    f"{child_name} has stopped",
                    f"{child_name} has been stationary for {int(elapsed)} minutes.",
                    {"trip_id": trip_id, "elapsed_minutes": int(elapsed)},
                )
                await db["active_trips"].update_one(
                    {"_id": trip["_id"]},
                    {"$set": {"unusual_stop_notified": True}},
                )
    else:
        # Moving — clear stationary state
        if trip.get("stationary_since") is not None:
            await db["active_trips"].update_one(
                {"_id": trip["_id"]},
                {"$unset": {"stationary_since": "", "unusual_stop_notified": ""}},
            )

    # ── Journey delay detection ───────────────────────────────────────────
    expected_arrival = trip.get("expected_arrival_time")
    if expected_arrival and not trip.get("delay_notified"):
        if isinstance(expected_arrival, str):
            expected_arrival = datetime.fromisoformat(expected_arrival)
        overdue_minutes = (now - expected_arrival).total_seconds() / 60
        if overdue_minutes >= 20:
            original_str = expected_arrival.strftime("%H:%M")
            await notify_parent(
                parent_id, child_id, "journey_delayed",
                f"{child_name}'s journey is delayed",
                f"{child_name}'s journey is delayed by {int(overdue_minutes)} minutes (expected: {original_str}).",
                {"trip_id": trip_id, "delay_minutes": int(overdue_minutes)},
            )
            await db["active_trips"].update_one(
                {"_id": trip["_id"]},
                {"$set": {"delay_notified": True}},
            )


# ─────────────────────────────────────────────────────────────────────────────
# Battery monitoring
# ─────────────────────────────────────────────────────────────────────────────

async def check_battery(child_id: str, battery: int):
    """Send low/critical battery alerts to all parents of this child."""
    if battery < 0:
        return
    db = get_database()

    # Fetch current stored alert level
    loc_doc = await db["live_locations"].find_one({"user_id": child_id})
    last_alert_level = loc_doc.get("last_battery_alert_level") if loc_doc else None

    # Determine if we need to send a new alert
    new_alert_level: Optional[int] = None
    if battery <= 10 and (last_alert_level is None or last_alert_level > 10):
        new_alert_level = 10
    elif battery <= 20 and (last_alert_level is None or last_alert_level > 20):
        new_alert_level = 20

    # Clear alert level if battery recovered
    if battery > 20 and last_alert_level is not None:
        await db["live_locations"].update_one(
            {"user_id": child_id},
            {"$unset": {"last_battery_alert_level": ""}},
        )
        return

    if new_alert_level is None:
        return

    # Update persisted alert level
    await db["live_locations"].update_one(
        {"user_id": child_id},
        {"$set": {"last_battery_alert_level": new_alert_level}},
    )

    # Notify all guardians
    guardians = await db["guardians"].find({"child_id": child_id}).to_list(length=10)
    child_user = await db["users"].find_one({"firebase_uid": child_id})
    child_name = child_user.get("name", "Your child") if child_user else "Your child"

    for g in guardians:
        parent_id = g["guardian_id"]
        if new_alert_level <= 10:
            await notify_parent(
                parent_id, child_id, "battery_critical",
                f"Critical: {child_name}'s battery is low",
                f"Critical: {child_name}'s phone battery is at {battery}%. Live location may become unavailable soon.",
                {"battery": battery},
            )
        else:
            await notify_parent(
                parent_id, child_id, "battery_low",
                f"{child_name}'s battery is low",
                f"{child_name}'s phone battery is low ({battery}%). Their location sharing may stop soon.",
                {"battery": battery},
            )


# ─────────────────────────────────────────────────────────────────────────────
# ETA calculation
# ─────────────────────────────────────────────────────────────────────────────

def calculate_eta(
    child_lat: float, child_lng: float,
    dest_lat: float, dest_lng: float,
    speed_mps: Optional[float],
    fallback_speed_mps: float = 8.0,  # ~29 km/h default walking/driving avg
) -> dict:
    """
    Returns a dict with remaining_distance_km and eta_minutes.
    Uses actual speed when available, falls back to mode-based estimate.
    """
    dist_m = _haversine_meters(child_lat, child_lng, dest_lat, dest_lng)
    speed = speed_mps if (speed_mps and speed_mps > 0.5) else fallback_speed_mps
    eta_seconds = dist_m / speed
    return {
        "remaining_distance_km": round(dist_m / 1000, 2),
        "eta_minutes": round(eta_seconds / 60, 1),
    }


parental_service = None  # module-level singleton placeholder (functions used directly)
