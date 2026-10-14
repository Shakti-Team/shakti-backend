"""
Watchdog Service (T2-5, T2-6)
Runs periodic safety checks:
1. Silent-Phone Watchdog (T2-5):
   - If no location ping received for >10 min:
     - Step 1: Send high-priority data-only wake-up FCM to child device.
     - Step 2: If still silent after 5 min, alert parent with last-known location.
2. Late-Arrival Watchdog (T2-6):
   - Checks active trips past expected arrival time, alerting parents.
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
from sqlalchemy import select, and_, or_

from app.database import get_db_context
from app.models.sql_models import (
    LiveLocation,
    Guardian,
    User,
    ActiveTrip,
    DeviceToken,
)
from app.services.event_pipeline import dispatch_safety_event, send_fcm_payload

logger = logging.getLogger(__name__)

# Tracks child_id -> timestamp when data-only wake-up was sent
_wake_up_sent: Dict[str, datetime] = {}
_watchdog_running = False


async def check_silent_devices():
    """
    Checks all actively tracked users.
    If no location update for >10 min, sends wake-up ping, then parent alert.
    """
    now = datetime.utcnow()
    silent_threshold = now - timedelta(minutes=10)
    wake_up_grace_period = timedelta(minutes=5)

    async with get_db_context() as session:
        # Find live locations that have become silent
        stmt = select(LiveLocation).where(
            LiveLocation.is_live == True,
            LiveLocation.updated_at < silent_threshold
        )
        res = await session.execute(stmt)
        silent_locs = res.scalars().all()

        for loc in silent_locs:
            child_id = loc.user_id
            last_wake_up = _wake_up_sent.get(child_id)

            if last_wake_up is None or (now - last_wake_up) > timedelta(minutes=20):
                # Step 1: Send data-only high-priority wake-up FCM to child device
                logger.info(f"Watchdog: Sending data-only wake-up ping to silent child {child_id}")
                
                # Fetch child device tokens
                dt_stmt = select(DeviceToken).where(DeviceToken.user_id == child_id)
                dt_res = await session.execute(dt_stmt)
                tokens = [t.token for t in dt_res.scalars().all()]

                u_stmt = select(User).where(or_(User.firebase_uid == child_id, User.id == child_id))
                u_res = await session.execute(u_stmt)
                child_u = u_res.scalars().first()
                if child_u and child_u.fcm_tokens:
                    if isinstance(child_u.fcm_tokens, list):
                        tokens.extend(child_u.fcm_tokens)
                    elif isinstance(child_u.fcm_tokens, str):
                        tokens.append(child_u.fcm_tokens)

                tokens = list(set([t for t in tokens if t]))
                if tokens:
                    await send_fcm_payload(
                        tokens=tokens,
                        title="",
                        body="",
                        data={"action": "wake_up_ping", "child_id": child_id},
                        event_type="WAKE_UP",
                    )
                _wake_up_sent[child_id] = now

            elif (now - last_wake_up) >= wake_up_grace_period:
                # Step 2: Still silent after 5 min wake-up ping -> alert parent!
                u_stmt = select(User).where(or_(User.firebase_uid == child_id, User.id == child_id))
                u_res = await session.execute(u_stmt)
                child_u = u_res.scalars().first()
                child_name = (child_u.name or child_u.first_name or "Your child") if child_u else "Your child"

                mins_silent = int((now - loc.updated_at).total_seconds() / 60)
                title = f"⚠️ {child_name}'s phone is silent"
                body = (
                    f"No location received from {child_name} for {mins_silent} mins. "
                    f"Last known location: {loc.address_short or f'Lat {loc.latitude:.4f}, Lng {loc.longitude:.4f}'} "
                    f"(Battery: {loc.battery}%)."
                )

                await dispatch_safety_event(
                    user_id=child_id,
                    event_type="SILENT_PHONE",
                    title=title,
                    body=body,
                    metadata={
                        "child_id": child_id,
                        "last_lat": loc.latitude,
                        "last_lng": loc.longitude,
                        "last_seen": loc.updated_at.isoformat() if loc.updated_at else None,
                        "battery": loc.battery,
                        "address_short": loc.address_short,
                    }
                )
                # Reset wake-up tracker after alerting parent
                _wake_up_sent[child_id] = now


async def check_late_arrivals():
    """
    Checks active trips that have exceeded expected arrival time (T2-6).
    """
    now = datetime.utcnow()
    async with get_db_context() as session:
        stmt = select(ActiveTrip).where(
            ActiveTrip.status.in_(["active", "in_progress"]),
            ActiveTrip.expected_arrival_time != None,
            ActiveTrip.expected_arrival_time < now
        )
        res = await session.execute(stmt)
        overdue_trips = res.scalars().all()

        for trip in overdue_trips:
            child_id = trip.child_user_id
            parent_id = trip.parent_user_id

            u_stmt = select(User).where(or_(User.firebase_uid == child_id, User.id == child_id))
            u_res = await session.execute(u_stmt)
            child_u = u_res.scalars().first()
            child_name = (child_u.name or child_u.first_name or "Your child") if child_u else "Your child"

            delay_mins = int((now - trip.expected_arrival_time).total_seconds() / 60) if trip.expected_arrival_time else 0
            title = f"⏱️ Late Arrival Alert: {child_name}"
            body = (
                f"{child_name} has not arrived at destination "
                f"({trip.destination_name or 'scheduled place'}). Expected arrival was {delay_mins} mins ago."
            )

            await dispatch_safety_event(
                user_id=child_id,
                event_type="LATE_ARRIVAL",
                title=title,
                body=body,
                metadata={
                    "trip_id": trip.id,
                    "destination": trip.destination_name,
                    "delay_minutes": delay_mins,
                },
                target_parent_id=parent_id,
            )


async def run_watchdog_loop(interval_seconds: int = 90):
    """Continuous background loop running watchdog checks every 1-2 minutes."""
    global _watchdog_running
    if _watchdog_running:
        return
    _watchdog_running = True
    logger.info("Watchdog service started.")

    while _watchdog_running:
        try:
            await check_silent_devices()
            await check_late_arrivals()
        except Exception as e:
            logger.warning(f"Watchdog iteration error: {e}")
        await asyncio.sleep(interval_seconds)


def start_watchdog_background_task():
    """Starts watchdog loop in background asyncio task."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.create_task(run_watchdog_loop())
    except Exception as e:
        logger.debug(f"Watchdog background start error: {e}")
