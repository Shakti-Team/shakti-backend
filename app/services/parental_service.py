"""
Parental Monitoring Service (PostgreSQL)
Handles: parent code generation, guardian linking, geofence state machine,
route deviation, stationary detection, journey delay, battery alerts,
and FCM push notification delivery.
"""
import logging
import math
import os
import random
import string
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from sqlalchemy import select, update, delete, and_, or_, desc
from app.database import get_db_context
from app.config import settings
from app.models.sql_models import (
    User,
    Guardian,
    Geofence,
    GeofenceState,
    GeofenceEvent,
    ActiveTrip,
    MonitoringEvent,
    NotificationPreference,
    LiveLocation,
    LocationPermission,
    ChatMessage
)

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# FCM initialisation (best-effort)
# ─────────────────────────────────────────────────────────────────────────────
_fcm_ready = False
try:
    import firebase_admin
    from firebase_admin import credentials as fb_creds, messaging
    import json
    import base64

    def _get_firebase_cert():
        raw = (getattr(settings, "FIREBASE_ADMIN_CREDENTIALS", None) or "").strip()
        if not raw:
            for fallback in ["credentials/google-tts-key.json", "credentials/firebase-key.json"]:
                if os.path.exists(fallback):
                    return fb_creds.Certificate(fallback)
            return None
        if os.path.exists(raw):
            return fb_creds.Certificate(raw)
        if raw.startswith("{") and raw.endswith("}"):
            try:
                return fb_creds.Certificate(json.loads(raw))
            except Exception:
                pass
        try:
            decoded = base64.b64decode(raw).decode("utf-8")
            if decoded.startswith("{"):
                return fb_creds.Certificate(json.loads(decoded))
        except Exception:
            pass
        return fb_creds.Certificate(raw)

    if not firebase_admin._apps:
        cert = _get_firebase_cert()
        if cert:
            firebase_admin.initialize_app(cert)
            _fcm_ready = True
            logger.info("Firebase Admin SDK initialised for FCM.")
    elif firebase_admin._apps:
        _fcm_ready = True
except Exception as exc:
    logger.warning(f"Firebase Admin SDK not available – FCM disabled: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
# Geometry & Math Helpers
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
# Guardian relationship management
# ─────────────────────────────────────────────────────────────────────────────

async def create_guardian_link(guardian_id: str, child_id: str):
    """Insert a guardians row. Idempotent."""
    async with get_db_context() as session:
        stmt = select(Guardian).where(
            Guardian.guardian_id == guardian_id,
            Guardian.child_id == child_id
        )
        res = await session.execute(stmt)
        if not res.scalars().first():
            g = Guardian(guardian_id=guardian_id, child_id=child_id)
            session.add(g)
            
        # Ensure location permission entry exists and is enabled
        perm_stmt = select(LocationPermission).where(LocationPermission.owner_id == child_id)
        perm_res = await session.execute(perm_stmt)
        perm = perm_res.scalars().first()
        if perm:
            shared = list(perm.shared_with or [])
            if guardian_id not in shared:
                shared.append(guardian_id)
                perm.shared_with = shared
            perm.enabled = True
            perm.updated_at = datetime.utcnow()
        else:
            perm = LocationPermission(
                owner_id=child_id,
                shared_with=[guardian_id],
                enabled=True,
            )
            session.add(perm)
        await session.commit()


async def remove_guardian_link(guardian_id: str, child_id: str):
    """Remove guardians row and revoke location permission."""
    async with get_db_context() as session:
        stmt = delete(Guardian).where(
            Guardian.guardian_id == guardian_id,
            Guardian.child_id == child_id
        )
        await session.execute(stmt)
        
        perm_stmt = select(LocationPermission).where(LocationPermission.owner_id == child_id)
        perm_res = await session.execute(perm_stmt)
        perm = perm_res.scalars().first()
        if perm and perm.shared_with:
            shared = [uid for uid in perm.shared_with if uid != guardian_id]
            perm.shared_with = shared
            perm.updated_at = datetime.utcnow()
        await session.commit()


async def get_guardian_relationships(user_id: str) -> list:
    """Return all guardian rows where user is either guardian or child."""
    async with get_db_context() as session:
        stmt = select(Guardian).where(
            or_(Guardian.guardian_id == user_id, Guardian.child_id == user_id)
        )
        res = await session.execute(stmt)
        rows = res.scalars().all()
        return [g.to_dict() for g in rows]


# ─────────────────────────────────────────────────────────────────────────────
async def send_fcm_notification(user_id: str, title: str, body: str, data: Optional[dict] = None):
    """Send FCM push to all tokens registered for user_id. Best-effort and non-blocking."""
    if not _fcm_ready:
        return
    try:
        async with get_db_context() as session:
            stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            res = await session.execute(stmt)
            user = res.scalars().first()
            if not user or not user.fcm_tokens:
                return
            tokens = user.fcm_tokens
            if isinstance(tokens, str):
                tokens = [tokens]
            
            import asyncio
            from firebase_admin import messaging

            def _send_sync(t_list):
                for token in t_list:
                    try:
                        msg = messaging.Message(
                            notification=messaging.Notification(title=title, body=body),
                            data={k: str(v) for k, v in (data or {}).items()},
                            token=token,
                        )
                        messaging.send(msg)
                    except Exception as e:
                        logger.warning(f"Failed to send FCM to token {token}: {e}")

            await asyncio.to_thread(_send_sync, tokens)
    except Exception as exc:
        logger.warning(f"FCM send failed for {user_id}: {exc}")


async def send_fcm_call_notification(
    user_id: str,
    caller_id: str,
    caller_name: str,
    room_id: str,
    sdp_offer: Optional[str] = None,
    is_emergency: bool = False,
):
    """Send high-priority VoIP call notification via FCM to wake up device."""
    if not _fcm_ready:
        return
    try:
        async with get_db_context() as session:
            stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            res = await session.execute(stmt)
            user = res.scalars().first()
            if not user or not user.fcm_tokens:
                return
            tokens = user.fcm_tokens
            if isinstance(tokens, str):
                tokens = [tokens]

            import asyncio
            from firebase_admin import messaging

            call_type_label = "🚨 EMERGENCY CALL" if is_emergency else "📞 Incoming Voice Call"
            title = f"{call_type_label} from {caller_name}"
            body = "Tap to accept call"
            data_payload = {
                "type": "webrtc_call_start",
                "call_id": room_id,
                "room_id": room_id,
                "caller_id": caller_id,
                "caller_name": caller_name,
                "is_emergency": str(is_emergency).lower(),
                "sdp": sdp_offer or "",
                "timestamp": str(int(datetime.utcnow().timestamp())),
            }

            def _send_call_sync(t_list):
                for token in t_list:
                    try:
                        msg = messaging.Message(
                            notification=messaging.Notification(title=title, body=body),
                            data=data_payload,
                            token=token,
                            android=messaging.AndroidConfig(
                                priority="high",
                                notification=messaging.AndroidNotification(
                                    channel_id="incoming_calls_channel",
                                    priority="max",
                                    default_vibrate_timings=True,
                                    default_sound=True,
                                ),
                            ),
                            apns=messaging.ApnsConfig(
                                headers={"apns-priority": "10"},
                                payload=messaging.APNSPayload(
                                    aps=messaging.Aps(
                                        sound="default",
                                        content_available=True,
                                    )
                                ),
                            ),
                        )
                        messaging.send(msg)
                    except Exception as e:
                        logger.warning(f"Failed to send Call FCM to token {token}: {e}")

            await asyncio.to_thread(_send_call_sync, tokens)
    except Exception as exc:
        logger.warning(f"Call FCM send failed for {user_id}: {exc}")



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
    """Persist a monitoring event and check cooldown."""
    cooldown_minutes = 10
    cutoff = datetime.utcnow() - timedelta(minutes=cooldown_minutes)
    
    async with get_db_context() as session:
        stmt = select(MonitoringEvent).where(
            MonitoringEvent.parent_user_id == parent_id,
            MonitoringEvent.child_user_id == child_id,
            MonitoringEvent.event_type == event_type,
            MonitoringEvent.created_at >= cutoff
        )
        res = await session.execute(stmt)
        if res.scalars().first():
            return False

        ev = MonitoringEvent(
            parent_user_id=parent_id,
            child_user_id=child_id,
            event_type=event_type,
            title=event_data.get("title", ""),
            description=event_data.get("description", ""),
            metadata_json=event_data,
        )
        session.add(ev)
        await session.commit()
        return True


async def should_notify(parent_id: str, child_id: str, event_type: str) -> bool:
    """Check parent notification preferences before sending."""
    async with get_db_context() as session:
        stmt = select(NotificationPreference).where(
            NotificationPreference.parent_user_id == parent_id,
            NotificationPreference.child_user_id == child_id
        )
        res = await session.execute(stmt)
        prefs = res.scalars().first()
        if not prefs or not prefs.disabled_types:
            return True
        return event_type not in prefs.disabled_types


async def notify_parent(parent_id: str, child_id: str, event_type: str, title: str, body: str, data: Optional[dict] = None):
    """Record event + send WebSocket + FCM to parent if preferences allow."""
    if not await should_notify(parent_id, child_id, event_type):
        return
    
    ev_data = {**(data or {}), "title": title, "description": body}
    recorded = await record_monitoring_event(parent_id, child_id, event_type, ev_data)
    if not recorded:
        return

    # WebSocket (real-time)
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

    # Automated safety alert message in chat room
    try:
        uids = sorted([parent_id, child_id])
        room_id = f"dm_{uids[0]}_{uids[1]}"
        alert_content = f"📍 [Safety Alert] {title}\n{body}"
        
        async with get_db_context() as session:
            msg = ChatMessage(
                room_id=room_id,
                sender_id=child_id,
                recipient_id=parent_id,
                content=alert_content,
                message_type="system_alert",
            )
            session.add(msg)
            await session.commit()
            
            from app.services.realtime_service import realtime_service
            await realtime_service.send_personal_message(parent_id, {
                "type": "chat",
                "room_id": room_id,
                "sender_id": child_id,
                "content": alert_content,
                "msg_type": "system_alert",
                "id": msg.id,
                "timestamp": msg.created_at.isoformat()
            })
    except Exception as chat_err:
        logger.warning(f"Auto chat alert failed: {chat_err}")


# ─────────────────────────────────────────────────────────────────────────────
# Geofence state machine
# ─────────────────────────────────────────────────────────────────────────────

async def check_geofences(child_id: str, lat: float, lng: float, accuracy: Optional[float] = None):
    """
    Evaluate all geofences and zones for child_id using strict boundary hysteresis (T1-6, T2-3):
    - INSIDE only if distance + accuracy <= radius
    - OUTSIDE only if distance - accuracy >= radius
    - Ambiguous fixes ignored
    - 2 consecutive confident readings required
    - Initial UNKNOWN -> state transition suppressed from alerting
    """
    try:
        from app.services.geofence_engine import evaluate_geofences_for_user
        async with get_db_context() as session:
            events = await evaluate_geofences_for_user(session, child_id, lat, lng, accuracy)
            await session.commit()

            for ev in events:
                parent_id = ev.get("parent_id")
                if not parent_id:
                    g_stmt = select(Guardian).where(Guardian.child_id == child_id)
                    g_res = await session.execute(g_stmt)
                    guardians = g_res.scalars().all()
                    parent_ids = [g.guardian_id for g in guardians]
                else:
                    parent_ids = [parent_id]

                zone_name = ev.get("zone_name", "Safe Zone")
                ev_type = ev.get("event_type")
                category = ev.get("category", "safe")

                u_stmt = select(User).where(or_(User.firebase_uid == child_id, User.id == child_id))
                u_res = await session.execute(u_stmt)
                child_u = u_res.scalars().first()
                child_name = (child_u.name or child_u.first_name or "Your child") if child_u else "Your child"

                if ev_type == "ZONE_ENTER":
                    if category == "danger":
                        title = "⚠️ DANGER: Entered Restricted Area"
                        body = f"⚠️ ALERT: {child_name} has entered restricted/danger zone '{zone_name}'. Please check on them immediately!"
                        alert_type = "danger_zone"
                    else:
                        title = f"Arrived at {zone_name}"
                        body = f"{child_name} has safely reached {zone_name}."
                        alert_type = "geofence_enter"
                else:
                    if category == "danger":
                        title = "Left Restricted Area"
                        body = f"{child_name} has left restricted zone '{zone_name}'."
                        alert_type = "safe_exit"
                    else:
                        title = f"Left {zone_name}"
                        body = f"{child_name} has left {zone_name}."
                        alert_type = "geofence_exit"

                for pid in parent_ids:
                    await notify_parent(
                        parent_id=pid,
                        child_id=child_id,
                        event_type=alert_type,
                        title=title,
                        body=body,
                        data=ev
                    )
    except Exception as e:
        logger.warning(f"Error checking geofences for {child_id}: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Active trip monitoring
# ─────────────────────────────────────────────────────────────────────────────

async def check_active_trip(child_id: str, lat: float, lng: float, speed: Optional[float]):
    """Run route deviation, stationary, delay, and arrival checks for any active trip."""
    async with get_db_context() as session:
        stmt = select(ActiveTrip).where(
            ActiveTrip.child_user_id == child_id,
            ActiveTrip.status == "active"
        )
        res = await session.execute(stmt)
        trip = res.scalars().first()
        if not trip:
            return

        trip_id = trip.id
        parent_id = trip.parent_user_id
        user_stmt = select(User).where(User.firebase_uid == child_id)
        user_res = await session.execute(user_stmt)
        child_user = user_res.scalars().first()
        child_name = child_user.name if child_user and child_user.name else "Your child"

        # ── Arrival check ────────────────────────────────────────────────────
        dist_to_dest = _haversine_meters(lat, lng, trip.destination_lat, trip.destination_lng)
        if dist_to_dest <= 100:
            trip.status = "completed"
            trip.completed_at = datetime.utcnow()
            await session.commit()
            await notify_parent(
                parent_id, child_id, "arrived",
                f"{child_name} has arrived",
                f"{child_name} has arrived at {trip.destination_name or 'the destination'}.",
                {"trip_id": trip_id},
            )
            return

        # ── Route deviation check ─────────────────────────────────────────────
        polyline_encoded = trip.expected_route_polyline or ""
        if polyline_encoded:
            coords = _decode_polyline(polyline_encoded)
            if coords:
                deviation_m = _min_distance_to_polyline(lat, lng, coords)
                dev_state = dict(trip.deviation_state or {})
                prev_deviation = dev_state.get("consecutive_over_threshold", 0)

                if deviation_m > 300:
                    new_count = prev_deviation + 1
                    dev_state["consecutive_over_threshold"] = new_count
                    trip.deviation_state = dev_state
                    await session.commit()

                    if new_count >= 2 and not dev_state.get("notified"):
                        dist_str = f"{int(deviation_m)} m"
                        await notify_parent(
                            parent_id, child_id, "route_deviation",
                            "Route changed significantly",
                            f"{child_name} is {dist_str} off the expected route. Please check their location.",
                            {"trip_id": trip_id, "deviation_meters": int(deviation_m)},
                        )
                        dev_state["notified"] = True
                        trip.deviation_state = dev_state
                        await session.commit()
                else:
                    if dev_state.get("notified") and deviation_m < 150:
                        dev_state = {"consecutive_over_threshold": 0, "notified": False}
                        trip.deviation_state = dev_state
                        await session.commit()

        # ── Unusual halt / stoppage detection (> 4 min / 240s) (T3-5) ──────────
        speed_mps = speed if speed is not None else 0.0
        now_dt = datetime.utcnow()
        dev_state = dict(trip.deviation_state or {})
        if speed_mps < 0.6:  # stationary
            halt_started = dev_state.get("halt_started_at")
            if not halt_started:
                dev_state["halt_started_at"] = now_dt.isoformat()
                trip.deviation_state = dev_state
                await session.commit()
            else:
                try:
                    halt_dt = datetime.fromisoformat(halt_started)
                    halt_seconds = (now_dt - halt_dt).total_seconds()
                    if halt_seconds >= 240 and not dev_state.get("halt_notified"):  # > 4 min
                        dev_state["halt_notified"] = True
                        trip.deviation_state = dev_state
                        await session.commit()

                        # 1. Alert parent via event pipeline
                        await notify_parent(
                            parent_id, child_id, "unusual_stop",
                            f"⚠️ Unusual halt detected: {child_name}",
                            f"{child_name} has remained stopped for > 4 minutes along journey route.",
                            {"trip_id": trip_id, "halt_seconds": int(halt_seconds), "lat": lat, "lng": lng}
                        )

                        # 2. Prompt rider with safety check
                        try:
                            from app.services.realtime_service import realtime_service
                            await realtime_service.send_personal_message(child_id, {
                                "type": "safety_check_prompt",
                                "title": "Are you safe?",
                                "body": "Your cab/vehicle has been stopped for over 4 minutes. Please tap to confirm you are safe.",
                                "trip_id": trip_id,
                            })
                        except Exception as ws_err:
                            logger.debug(f"Safety check prompt fallback: {ws_err}")
                except Exception as e:
                    logger.debug(f"Halt timestamp parse error: {e}")
        else:
            # Moving again: reset halt state
            if dev_state.get("halt_started_at"):
                dev_state.pop("halt_started_at", None)
                dev_state.pop("halt_notified", None)
                trip.deviation_state = dev_state
                await session.commit()


# ─────────────────────────────────────────────────────────────────────────────
# Battery monitoring
# ─────────────────────────────────────────────────────────────────────────────

async def check_battery(
    child_id: str,
    battery: int,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    address: Optional[str] = None,
    **kwargs: Any,
):
    """Send low/critical battery alerts to all parents of this child."""
    if battery < 0:
        return

    async with get_db_context() as session:
        loc_lat = lat
        loc_lng = lng
        loc_addr = address

        if loc_lat is None or loc_lng is None:
            loc_stmt = select(LiveLocation).where(LiveLocation.user_id == child_id)
            loc_res = await session.execute(loc_stmt)
            loc = loc_res.scalars().first()
            if loc:
                loc_lat = loc.latitude
                loc_lng = loc.longitude
                loc_addr = loc_addr or loc.address_short

        guardians_stmt = select(Guardian).where(Guardian.child_id == child_id)
        guardians_res = await session.execute(guardians_stmt)
        guardians = guardians_res.scalars().all()
        if not guardians:
            return

        user_stmt = select(User).where(or_(User.firebase_uid == child_id, User.id == child_id))
        user_res = await session.execute(user_stmt)
        child_user = user_res.scalars().first()
        child_name = (child_user.name or child_user.first_name) if child_user else "Your child"

        alert_data = {
            "battery": battery,
            "child_id": child_id,
            "latitude": loc_lat,
            "longitude": loc_lng,
            "address": loc_addr,
        }

        if battery <= 10:
            for g in guardians:
                await notify_parent(
                    g.guardian_id, child_id, "battery_critical",
                    f"Critical: {child_name}'s battery is low",
                    f"Critical: {child_name}'s phone battery is at {battery}%. Live location may become unavailable soon.",
                    alert_data,
                )
        elif battery <= 20:
            for g in guardians:
                await notify_parent(
                    g.guardian_id, child_id, "battery_low",
                    f"{child_name}'s battery is low",
                    f"{child_name}'s phone battery is low ({battery}%). Their location sharing may stop soon.",
                    alert_data,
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
    """Returns remaining_distance_km and eta_minutes."""
    dist_m = _haversine_meters(child_lat, child_lng, dest_lat, dest_lng)
    speed = speed_mps if (speed_mps and speed_mps > 0.5) else fallback_speed_mps
    eta_seconds = dist_m / speed
    return {
        "remaining_distance_km": round(dist_m / 1000, 2),
        "eta_minutes": round(eta_seconds / 60, 1),
    }

parental_service = None
