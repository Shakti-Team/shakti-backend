"""
Single Event Pipeline for Safety Alerts (T2-1, T2-2, T2-3, T2-4, T2-5, T2-6)
Architecture:
event -> dedupe / cooldown -> parent preferences check -> FCM push -> delivery log (events table)
"""
import os
import json
import logging
import asyncio
from datetime import datetime, timedelta, time
from typing import Optional, Dict, Any, List
from sqlalchemy import select, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db_context
from app.models.sql_models import (
    User,
    Guardian,
    EventLog,
    NotificationPref,
    DeviceToken,
)
from app.config import settings

logger = logging.getLogger(__name__)

# Cooldown durations per event type (in minutes)
COOLDOWNS_MINUTES = {
    "SOS": 0,  # SOS must NEVER be throttled
    "BATTERY_LOW": 30,  # Once per threshold cross, 30 min cooldown (T2-4)
    "ZONE_ENTER": 5,
    "ZONE_EXIT": 5,
    "SILENT_PHONE": 15,
    "LATE_ARRIVAL": 30,
    "ROUTE_DEVIATION": 10,
    "HALT_DETECTED": 10,
    "WAKE_UP": 5,
}

# Best-effort FCM initialization
_fcm_initialized = False
try:
    import firebase_admin
    from firebase_admin import messaging, credentials

    if not firebase_admin._apps:
        cred_path = getattr(settings, "FIREBASE_ADMIN_CREDENTIALS", None)
        if cred_path and os.path.exists(cred_path):
            firebase_admin.initialize_app(credentials.Certificate(cred_path))
            _fcm_initialized = True
        elif os.path.exists("credentials/firebase-key.json"):
            firebase_admin.initialize_app(credentials.Certificate("credentials/firebase-key.json"))
            _fcm_initialized = True
    else:
        _fcm_initialized = True
except Exception as e:
    logger.warning(f"EventPipeline: Firebase admin init warning: {e}")


def _is_in_quiet_hours(start_str: Optional[str], end_str: Optional[str]) -> bool:
    """Check if current UTC time falls within parent's configured quiet hours."""
    if not start_str or not end_str:
        return False
    try:
        now_t = datetime.utcnow().time()
        s_parts = [int(p) for p in start_str.split(":")]
        e_parts = [int(p) for p in end_str.split(":")]
        s_time = time(s_parts[0], s_parts[1])
        e_time = time(e_parts[0], e_parts[1])

        if s_time <= e_time:
            return s_time <= now_t <= e_time
        else:  # Overnight span (e.g. 22:00 to 07:00)
            return now_t >= s_time or now_t <= e_time
    except Exception:
        return False


async def check_event_cooldown(
    session: AsyncSession,
    user_id: str,
    parent_id: str,
    event_type: str,
    dedupe_key: Optional[str] = None
) -> bool:
    """
    Returns True if event is allowed (cooldown elapsed).
    Returns False if event is throttled by cooldown.
    """
    cd_minutes = COOLDOWNS_MINUTES.get(event_type, 10)
    if cd_minutes == 0:
        return True  # Zero cooldown for SOS

    cutoff = datetime.utcnow() - timedelta(minutes=cd_minutes)
    stmt = select(EventLog).where(
        EventLog.user_id == user_id,
        EventLog.parent_id == parent_id,
        EventLog.event_type == event_type,
        EventLog.created_at >= cutoff
    )
    res = await session.execute(stmt)
    existing = res.scalars().first()
    if existing:
        logger.info(f"Event {event_type} throttled for child {user_id} -> parent {parent_id}")
        return False
    return True


async def check_parent_preferences(
    session: AsyncSession,
    parent_id: str,
    child_id: str,
    event_type: str,
) -> bool:
    """
    Returns True if parent allows this notification type.
    SOS always bypasses preferences and quiet hours.
    """
    if event_type == "SOS":
        return True

    stmt = select(NotificationPref).where(
        NotificationPref.parent_id == parent_id,
        NotificationPref.child_id == child_id
    )
    res = await session.execute(stmt)
    pref = res.scalars().first()
    if not pref:
        return True  # Default to allowed

    # Check quiet hours
    if _is_in_quiet_hours(pref.quiet_hours_start, pref.quiet_hours_end):
        logger.info(f"Parent {parent_id} in quiet hours; suppressing {event_type}")
        return False

    types = pref.notification_types or {}
    return types.get(event_type, True)


async def send_fcm_payload(
    tokens: List[str],
    title: str,
    body: str,
    data: Dict[str, Any],
    event_type: str,
) -> bool:
    """
    Sends FCM message with proper high-priority and Critical Alert channels (T2-2).
    - Android: channel 'sos_critical' for SOS, priority 'high', alarm audio stream.
    - iOS: APNs priority 10, sound={'critical': 1, 'name': 'siren.caf', 'volume': 1.0}.
    """
    if not _fcm_initialized or not tokens:
        logger.debug(f"FCM skipped (initialized={_fcm_initialized}, tokens={len(tokens)})")
        return False

    is_sos = (event_type == "SOS")
    channel_id = "sos_critical" if is_sos else "safety_alerts"
    sound_name = "siren" if is_sos else "default"

    # Android specific config
    android_config = messaging.AndroidConfig(
        priority="high",
        notification=messaging.AndroidNotification(
            channel_id=channel_id,
            priority="max" if is_sos else "high",
            sound=sound_name,
            default_sound=not is_sos,
            default_vibrate_timings=True,
        ),
    )

    # iOS APNs specific config (Critical Alert payload)
    apns_payload = {
        "aps": {
            "sound": {
                "critical": 1 if is_sos else 0,
                "name": "siren.caf" if is_sos else "default",
                "volume": 1.0,
            } if is_sos else "default",
            "content-available": 1,
        }
    }
    if is_sos:
        apns_payload["aps"]["interruption-level"] = "critical"

    apns_config = messaging.ApnsConfig(
        headers={
            "apns-priority": "10",
            "apns-push-type": "alert",
        },
        payload=messaging.APNSPayload(**apns_payload),
    )

    data_payload = {k: str(v) for k, v in data.items()}
    data_payload["event_type"] = event_type
    data_payload["timestamp"] = datetime.utcnow().isoformat()

    def _sync_send():
        delivered_any = False
        for token in tokens:
            try:
                msg = messaging.Message(
                    notification=messaging.Notification(title=title, body=body),
                    data=data_payload,
                    token=token,
                    android=android_config,
                    apns=apns_config,
                )
                messaging.send(msg)
                delivered_any = True
            except Exception as exc:
                logger.warning(f"FCM token delivery error ({token[:10]}...): {exc}")
        return delivered_any

    return await asyncio.to_thread(_sync_send)


async def dispatch_safety_event(
    user_id: str,
    event_type: str,
    title: str,
    body: str,
    metadata: Optional[Dict[str, Any]] = None,
    target_parent_id: Optional[str] = None,
) -> bool:
    """
    Main entry point for Single Event Pipeline (T2-1).
    Processes event -> dedupe/cooldown -> parent preferences -> FCM -> log in events table.
    """
    meta = metadata or {}
    delivered_overall = False

    async with get_db_context() as session:
        # Determine recipient parents / guardians
        parents = []
        if target_parent_id:
            parents = [target_parent_id]
        else:
            g_stmt = select(Guardian).where(Guardian.child_id == user_id)
            g_res = await session.execute(g_stmt)
            guardians = g_res.scalars().all()
            parents = [g.guardian_id for g in guardians]

        # If user has no registered guardians (adult user SOS), also send to emergency contacts if provided
        if not parents and target_parent_id:
            parents = [target_parent_id]

        for p_id in parents:
            # 1. Dedupe & cooldown check
            allowed_by_cooldown = await check_event_cooldown(session, user_id, p_id, event_type)
            if not allowed_by_cooldown:
                continue

            # 2. Parent preferences check
            allowed_by_pref = await check_parent_preferences(session, p_id, user_id, event_type)
            if not allowed_by_pref:
                continue

            # 3. Create EventLog entry
            ev_log = EventLog(
                user_id=user_id,
                parent_id=p_id,
                event_type=event_type,
                title=title,
                description=body,
                metadata_json=meta,
                delivered=False,
            )
            session.add(ev_log)
            await session.flush()

            # 4. Fetch FCM tokens for parent
            tokens = []
            dt_stmt = select(DeviceToken).where(DeviceToken.user_id == p_id)
            dt_res = await session.execute(dt_stmt)
            tokens.extend([t.token for t in dt_res.scalars().all()])

            u_stmt = select(User).where(or_(User.firebase_uid == p_id, User.id == p_id))
            u_res = await session.execute(u_stmt)
            parent_u = u_res.scalars().first()
            if parent_u and parent_u.fcm_tokens:
                if isinstance(parent_u.fcm_tokens, list):
                    tokens.extend(parent_u.fcm_tokens)
                elif isinstance(parent_u.fcm_tokens, str):
                    tokens.append(parent_u.fcm_tokens)

            unique_tokens = list(set([t for t in tokens if t]))

            # 5. Send FCM
            delivered = False
            if unique_tokens:
                delivered = await send_fcm_payload(
                    tokens=unique_tokens,
                    title=title,
                    body=body,
                    data=meta,
                    event_type=event_type,
                )

            ev_log.delivered = delivered
            if delivered:
                delivered_overall = True

            # Also publish real-time in-app alert via WebSocket if connected
            try:
                from app.services.realtime_service import realtime_service
                await realtime_service.send_personal_message(p_id, {
                    "type": "safety_alert",
                    "event_type": event_type,
                    "title": title,
                    "body": body,
                    "child_id": user_id,
                    "data": meta,
                    "timestamp": datetime.utcnow().isoformat(),
                })
            except Exception as ws_err:
                logger.debug(f"WS broadcast fallback: {ws_err}")

        await session.commit()

    return delivered_overall
