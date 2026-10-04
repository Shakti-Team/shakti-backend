"""
Geofence Hysteresis Engine (T1-6, T2-3)
Implements strictly-evaluated boundary hysteresis:
- INSIDE only if distance + accuracy <= radius
- OUTSIDE only if distance - accuracy >= radius
- Ambiguous fixes ignored (|distance - radius| < accuracy)
- State changes only after 2 consecutive confident readings
- No alert on initial UNKNOWN -> state transition
- Emits ZONE_ENTER and ZONE_EXIT events
"""
import math
import logging
from datetime import datetime
from typing import Optional, Tuple, List, Dict, Any
from sqlalchemy import select, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sql_models import Zone, ZoneState, EventLog, Geofence, GeofenceState, User

logger = logging.getLogger(__name__)

def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres between two lat/lng points."""
    R = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def evaluate_hysteresis(
    radius: float,
    distance: float,
    accuracy: float,
    current_state: str,
    pending_state: Optional[str],
    pending_count: int,
) -> Tuple[str, Optional[str], int, Optional[str]]:
    """
    Pure mathematical evaluation of geofence state transition.
    
    Returns:
        (new_current_state, new_pending_state, new_pending_count, event_to_emit)
        where event_to_emit is either "ZONE_ENTER", "ZONE_EXIT", or None.
    """
    # 1. Hysteresis boundary classification
    # If the reading circle is completely inside the zone boundary
    is_confident_inside = (distance + accuracy) <= radius
    # If the reading circle is completely outside the zone boundary
    is_confident_outside = (distance - accuracy) >= radius

    if not is_confident_inside and not is_confident_outside:
        # Ambiguous fix: the GPS uncertainty circle intersects the zone boundary.
        # Ignore this reading completely to avoid boundary jitter.
        return current_state, pending_state, pending_count, None

    observed_state = "INSIDE" if is_confident_inside else "OUTSIDE"

    # If the observed state matches the established current state, reset pending
    if observed_state == current_state:
        return current_state, None, 0, None

    # Observed state differs from established current state
    if pending_state == observed_state:
        new_pending_count = pending_count + 1
        if new_pending_count >= 2:
            # 2 consecutive confident readings achieved -> confirm transition!
            new_current = observed_state
            event_to_emit = None

            # Suppress alert on first transition from UNKNOWN
            if current_state != "UNKNOWN":
                if observed_state == "INSIDE":
                    event_to_emit = "ZONE_ENTER"
                elif observed_state == "OUTSIDE":
                    event_to_emit = "ZONE_EXIT"

            return new_current, None, 0, event_to_emit
        else:
            return current_state, observed_state, new_pending_count, None
    else:
        # First reading observing this new candidate state
        return current_state, observed_state, 1, None


async def evaluate_geofences_for_user(
    session: AsyncSession,
    user_id: str,
    lat: float,
    lng: float,
    accuracy: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """
    Evaluates all zones configured for user_id against new coordinates with accuracy.
    Updates ZoneState in DB and returns any triggered events.
    """
    # Default GPS accuracy if not supplied or mock
    acc = max(1.0, accuracy if (accuracy is not None and accuracy > 0) else 15.0)
    
    # 1. Fetch all zones configured for this user
    stmt = select(Zone).where(Zone.user_id == user_id)
    res = await session.execute(stmt)
    zones = res.scalars().all()

    # Also include any legacy Geofence rows converted conceptually
    geo_stmt = select(Geofence).where(Geofence.child_user_id == user_id)
    geo_res = await session.execute(geo_stmt)
    legacy_geos = geo_res.scalars().all()

    emitted_events = []

    for z in zones:
        dist = haversine_meters(lat, lng, z.latitude, z.longitude)
        radius = z.radius_meters or 100.0

        # Load existing state
        state_stmt = select(ZoneState).where(
            ZoneState.zone_id == z.id,
            ZoneState.user_id == user_id
        )
        state_res = await session.execute(state_stmt)
        state_obj = state_res.scalars().first()

        if not state_obj:
            state_obj = ZoneState(
                zone_id=z.id,
                user_id=user_id,
                current_state="UNKNOWN",
                pending_state=None,
                pending_count=0,
            )
            session.add(state_obj)
            await session.flush()

        new_curr, new_pend, new_count, event_name = evaluate_hysteresis(
            radius=radius,
            distance=dist,
            accuracy=acc,
            current_state=state_obj.current_state or "UNKNOWN",
            pending_state=state_obj.pending_state,
            pending_count=state_obj.pending_count or 0,
        )

        state_obj.current_state = new_curr
        state_obj.pending_state = new_pend
        state_obj.pending_count = new_count
        if event_name:
            state_obj.last_transition_at = datetime.utcnow()
        state_obj.updated_at = datetime.utcnow()

        if event_name:
            should_notify = (
                (event_name == "ZONE_ENTER" and z.notify_on_enter) or
                (event_name == "ZONE_EXIT" and z.notify_on_exit)
            )
            if should_notify:
                ev_data = {
                    "event_type": event_name,
                    "zone_id": z.id,
                    "zone_name": z.name,
                    "category": z.category,
                    "user_id": user_id,
                    "parent_id": z.created_by,
                    "distance": round(dist, 1),
                    "accuracy": round(acc, 1),
                    "radius": radius,
                    "lat": lat,
                    "lng": lng,
                    "timestamp": datetime.utcnow().isoformat(),
                }
                emitted_events.append(ev_data)

                # Persist to events table
                title = f"Arrived at {z.name}" if event_name == "ZONE_ENTER" else f"Left {z.name}"
                desc = f"Safely {event_name.lower().replace('_', ' ')}: {z.name}"
                ev_log = EventLog(
                    user_id=user_id,
                    parent_id=z.created_by,
                    event_type=event_name,
                    title=title,
                    description=desc,
                    metadata_json=ev_data,
                    delivered=False,
                )
                session.add(ev_log)

    return emitted_events
