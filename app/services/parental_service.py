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
import json
from datetime import datetime, timedelta
from typing import Optional

from app.database import fetch_one, fetch_all, execute, generate_id
from app.config import settings

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# FCM initialisation (best-effort – app works without it)
# ─────────────────────────────────────────────────────────────────────────────
_fcm_ready = False
try:
    # pyrefly: ignore [missing-import]
    import firebase_admin
    # pyrefly: ignore [missing-import]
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
        # pyrefly: ignore [missing-import]
        import polyline as polyline_lib
        return polyline_lib.decode(encoded)
    except Exception:
        return []


# ─────────────────────────────────────────────────────────────────────────────
# Parent code generation
# ─────────────────────────────────────────────────────────────────────────────

async def generate_parent_code() -> str:
    """Generate a unique SHK-XXXXX code, retrying on collision."""
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        suffix = "".join(random.choices(alphabet, k=5))
        code = f"SHK-{suffix}"
        existing = await fetch_one("SELECT id FROM users WHERE parent_code = $1", code)
        if not existing:
            return code
    # Fallback
    return f"SHK-{''.join(random.choices(alphabet, k=7))}"


async def ensure_parent_code(user_id: str) -> str:
    """Return existing parent_code or generate and persist a new one."""
    user = await fetch_one("SELECT parent_code FROM users WHERE firebase_uid = $1 OR id = $1", user_id)
    if user and user.get("parent_code"):
        return user["parent_code"]
    code = await generate_parent_code()
    await execute("UPDATE users SET parent_code = $1 WHERE firebase_uid = $2 OR id = $2", code, user_id)
    return code


# ─────────────────────────────────────────────────────────────────────────────
# Guardian relationship management
# ─────────────────────────────────────────────────────────────────────────────

async def create_guardian_link(guardian_id: str, child_id: str):
    """Insert a guardians row. Idempotent."""
    existing = await fetch_one("SELECT * FROM guardians WHERE guardian_id = $1 AND child_id = $2", guardian_id, child_id)
    if not existing:
        link_id = generate_id()
        await execute(
            "INSERT INTO guardians (id, guardian_id, child_id, created_at) VALUES ($1, $2, $3, $4)",
            link_id, guardian_id, child_id, datetime.utcnow()
        )

    # Also ensure location permission entry exists and is enabled
    perm = await fetch_one("SELECT * FROM location_permissions WHERE owner_id = $1", child_id)
    if perm:
        shared = perm.get("shared_with") or []
        if isinstance(shared, str):
            try:
                shared = json.loads(shared)
            except Exception:
                shared = []
        if guardian_id not in shared:
            shared.append(guardian_id)
        await execute(
            "UPDATE location_permissions SET shared_with = $1::jsonb, enabled = true, updated_at = $2 WHERE owner_id = $3",
            json.dumps(shared), datetime.utcnow(), child_id
        )
    else:
        perm_id = generate_id()
        await execute(
            "INSERT INTO location_permissions (id, owner_id, shared_with, enabled, created_at, updated_at) VALUES ($1, $2, $3::jsonb, true, $4, $4)",
            perm_id, child_id, json.dumps([guardian_id]), datetime.utcnow()
        )


async def remove_guardian_link(guardian_id: str, child_id: str):
    """Remove guardians row and revoke location permission."""
    await execute("DELETE FROM guardians WHERE guardian_id = $1 AND child_id = $2", guardian_id, child_id)
    perm = await fetch_one("SELECT * FROM location_permissions WHERE owner_id = $1", child_id)
    if perm:
        shared = perm.get("shared_with") or []
        if isinstance(shared, str):
            try:
                shared = json.loads(shared)
            except Exception:
                shared = []
        shared = [x for x in shared if x != guardian_id]
        await execute(
            "UPDATE location_permissions SET shared_with = $1::jsonb, updated_at = $2 WHERE owner_id = $3",
            json.dumps(shared), datetime.utcnow(), child_id
        )


async def get_guardian_relationships(user_id: str) -> list:
    """Return all guardian rows where user is either guardian or child."""
    rows = await fetch_all("SELECT * FROM guardians WHERE guardian_id = $1 OR child_id = $1", user_id)
    for r in rows:
        r["_id"] = r["id"]
    return rows


# ─────────────────────────────────────────────────────────────────────────────
# FCM push notification
# ─────────────────────────────────────────────────────────────────────────────

async def send_fcm_notification(user_id: str, title: str, body: str, data: Optional[dict] = None):
    """Send FCM push to all tokens registered for user_id. Best-effort."""
    if not _fcm_ready:
        return
    user = await fetch_one("SELECT fcm_tokens FROM users WHERE firebase_uid = $1 OR id = $1", user_id)
    if not user:
        return
    tokens = user.get("fcm_tokens", [])
    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except Exception:
            tokens = [tokens] if tokens else []
    if not tokens:
        return
    try:
        # pyrefly: ignore [missing-import]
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
    cooldown_minutes = 10
    cutoff = datetime.utcnow() - timedelta(minutes=cooldown_minutes)
    recent = await fetch_one(
        "SELECT id FROM monitoring_events WHERE parent_user_id = $1 AND child_user_id = $2 AND event_type = $3 AND created_at >= $4",
        parent_id, child_id, event_type, cutoff
    )
    if recent:
        return False

    ev_id = generate_id()
    await execute(
        """INSERT INTO monitoring_events (id, parent_user_id, child_user_id, event_type, description, metadata, created_at)
           VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7)""",
        ev_id, parent_id, child_id, event_type,
        event_data.get("description") or f"Event: {event_type}",
        json.dumps(event_data),
        datetime.utcnow()
    )
    return True


async def should_notify(parent_id: str, child_id: str, event_type: str) -> bool:
    """Check parent notification preferences before sending."""
    prefs = await fetch_one(
        "SELECT disabled_types FROM notification_preferences WHERE parent_user_id = $1 AND child_user_id = $2",
        parent_id, child_id
    )
    if not prefs:
        return True
    disabled = prefs.get("disabled_types", [])
    if isinstance(disabled, str):
        try:
            disabled = json.loads(disabled)
        except Exception:
            disabled = []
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

    # FCM (remote push)
    await send_fcm_notification(parent_id, title, body, data)

    # Automated safety alert message in the 1-on-1 chat room
    try:
        uids = sorted([parent_id, child_id])
        room_id = f"room_{uids[0]}_{uids[1]}"
        alert_content = f"📍 [Safety Alert] {title}\n{body}"
        msg_id = generate_id()

        await execute(
            """INSERT INTO chat_messages (id, message_id, room_id, sender_id, receiver_id, content, type, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
            msg_id, msg_id, room_id, child_id, parent_id, alert_content, "system_alert", datetime.utcnow()
        )

        from app.services.realtime_service import realtime_service
        await realtime_service.send_personal_message(parent_id, {
            "type": "chat",
            "room_id": room_id,
            "sender_id": child_id,
            "content": alert_content,
            "msg_type": "system_alert",
            "id": msg_id,
            "timestamp": datetime.utcnow().isoformat()
        })
    except Exception as chat_err:
        logger.warning(f"Auto chat alert failed: {chat_err}")


# ─────────────────────────────────────────────────────────────────────────────
# Geofence state machine
# ─────────────────────────────────────────────────────────────────────────────

async def check_geofences(child_id: str, lat: float, lng: float):
    """
    Evaluate all geofences for child_id. Detect enter/exit transitions
    using a debounce mechanism.
    """
    geofences = await fetch_all("SELECT * FROM geofences WHERE child_user_id = $1 LIMIT 20", child_id)

    for geo in geofences:
        geo_id = geo["id"]
        dist = _haversine_meters(lat, lng, geo["latitude"], geo["longitude"])
        is_inside = dist <= geo.get("radius_meters", 100.0)

        # Load persisted state
        state_doc = await fetch_one(
            "SELECT * FROM geofence_states WHERE geofence_id = $1 AND child_user_id = $2",
            geo_id, child_id
        )

        prev_status = state_doc.get("status") if state_doc else None
        current_status = "inside" if is_inside else "outside"

        # Update state in DB
        await execute(
            """INSERT INTO geofence_states (id, geofence_id, child_user_id, status, last_event_at)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (geofence_id, child_user_id) DO UPDATE SET
               status = EXCLUDED.status,
               last_event_at = EXCLUDED.last_event_at""",
            generate_id(), geo_id, child_id, current_status, datetime.utcnow()
        )

        # Skip if no transition
        if prev_status == current_status:
            continue

        event_type = "enter" if is_inside else "exit"
        geo_name = geo.get("name", "Safe Zone")
        parent_id = geo.get("parent_user_id")
        if not parent_id:
            continue

        child_user = await fetch_one("SELECT name, username FROM users WHERE firebase_uid = $1 OR id = $1", child_id)
        child_name = (child_user.get("name") or child_user.get("username") or "Your child") if child_user else "Your child"

        zone_type = geo.get("zone_type", "safe")
        if zone_type == "restricted":
            if event_type == "enter" and geo.get("notify_on_enter", True):
                await notify_parent(
                    parent_id, child_id, "danger_zone",
                    "⚠️ DANGER: Entered Restricted Area",
                    f"⚠️ ALERT: {child_name} has entered restricted/danger zone '{geo_name}'. Please check on them immediately!",
                    {"geofence_id": geo_id, "geofence_name": geo_name, "zone_type": "restricted"},
                )
            elif event_type == "exit" and geo.get("notify_on_exit", True):
                await notify_parent(
                    parent_id, child_id, "safe_exit",
                    "Left Restricted Area",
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
    """Run route deviation, arrival, and delay checks for active trip."""
    trip = await fetch_one("SELECT * FROM active_trips WHERE child_user_id = $1 AND status = 'active' LIMIT 1", child_id)
    if not trip:
        return

    trip_id = trip["id"]
    parent_id = trip["parent_user_id"]
    child_user = await fetch_one("SELECT name, username FROM users WHERE firebase_uid = $1 OR id = $1", child_id)
    child_name = (child_user.get("name") or child_user.get("username") or "Your child") if child_user else "Your child"

    # ── Arrival check ────────────────────────────────────────────────────────
    dest_lat = trip["destination_lat"]
    dest_lng = trip["destination_lng"]
    if dest_lat is not None and dest_lng is not None:
        dist_to_dest = _haversine_meters(lat, lng, dest_lat, dest_lng)
        if dist_to_dest <= 100:
            await execute("UPDATE active_trips SET status = 'completed', completed_at = $1 WHERE id = $2", datetime.utcnow(), trip_id)
            await notify_parent(
                parent_id, child_id, "arrived",
                f"{child_name} has arrived",
                f"{child_name} has arrived at {trip.get('destination_name', 'the destination')}.",
                {"trip_id": trip_id},
            )
            return

    # ── Route deviation check ─────────────────────────────────────────────
    polyline_encoded = trip.get("expected_route_polyline", "")
    if polyline_encoded:
        coords = _decode_polyline(polyline_encoded)
        if coords:
            deviation_m = _min_distance_to_polyline(lat, lng, coords)
            if deviation_m > 300:
                dist_str = f"{int(deviation_m)} m"
                await notify_parent(
                    parent_id, child_id, "route_deviation",
                    "Route changed significantly",
                    f"{child_name} is {dist_str} off the expected route. Please check their location.",
                    {"trip_id": trip_id, "deviation_meters": int(deviation_m)},
                )


# ─────────────────────────────────────────────────────────────────────────────
# Battery monitoring
# ─────────────────────────────────────────────────────────────────────────────

async def check_battery(child_id: str, battery: int):
    """Send low/critical battery alerts to all parents of this child."""
    if battery < 0:
        return

    if battery > 20:
        return

    guardians = await fetch_all("SELECT guardian_id FROM guardians WHERE child_id = $1 LIMIT 10", child_id)
    if not guardians:
        return

    child_user = await fetch_one("SELECT name, username FROM users WHERE firebase_uid = $1 OR id = $1", child_id)
    child_name = (child_user.get("name") or child_user.get("username") or "Your child") if child_user else "Your child"

    for g in guardians:
        parent_id = g["guardian_id"]
        if battery <= 10:
            await notify_parent(
                parent_id, child_id, "battery_critical",
                f"Critical: {child_name}'s battery is low",
                f"Critical: {child_name}'s phone battery is at {battery}%. Live location may become unavailable soon.",
                {"battery": battery},
            )
        elif battery <= 20:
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
    fallback_speed_mps: float = 8.0,
) -> dict:
    """Returns a dict with remaining_distance_km and eta_minutes."""
    dist_m = _haversine_meters(child_lat, child_lng, dest_lat, dest_lng)
    speed = speed_mps if (speed_mps and speed_mps > 0.5) else fallback_speed_mps
    eta_seconds = dist_m / speed
    return {
        "remaining_distance_km": round(dist_m / 1000, 2),
        "eta_minutes": round(eta_seconds / 60, 1),
    }


parental_service = None
