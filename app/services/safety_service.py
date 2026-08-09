import logging
import math
import uuid
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

from app.config import settings
from app import database
from app.models.safety import (

    SafetyEvent,
    SafetyEventType,
    GeofenceStatus,
    NotificationStatus,
    EventStatus,
    DeviceStatus,
    GeofenceState,
    OfflineEventSyncItem
)
from app.services.notification_service import notification_service

logger = logging.getLogger(__name__)

def haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculates the great-circle distance between two points on Earth in meters."""
    R = 6371000.0  # Earth's radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    
    a = math.sin(dphi / 2.0)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0)**2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c

class SafetyService:

    async def get_parent_ids_for_child(self, child_id: str) -> List[str]:
        """Finds all connected parent user IDs for a given child user ID."""
        db = database.get_database()

        if db is None:
            return []

        parents = set()

        # Check accepted connections
        cursor = db.connections.find({
            "connection_type": "parent",
            "$or": [{"user_id_1": child_id}, {"user_id_2": child_id}]
        })
        async for conn in cursor:
            parent_id = conn["user_id_2"] if conn["user_id_1"] == child_id else conn["user_id_1"]
            parents.add(parent_id)

        # Also check connection_requests if any pending/accepted parent relationships exist
        req_cursor = db.connection_requests.find({
            "connection_type": "parent",
            "from_user_id": child_id
        })
        async for req in req_cursor:
            parents.add(req["to_user_id"])

        req_cursor_2 = db.connection_requests.find({
            "connection_type": "parent",
            "to_user_id": child_id
        })
        async for req in req_cursor_2:
            parents.add(req["from_user_id"])

        return list(parents)

    # -------------------------------------------------------------------------
    # FEATURE 1: OFFLINE EVENT SYNC & SMS FALLBACK
    # -------------------------------------------------------------------------
    async def process_offline_event_sync(self, event_item: OfflineEventSyncItem, authenticated_child_id: str) -> Dict[str, Any]:
        """
        Synchronizes an offline safety event sent by a reconnected client.
        Enforces idempotency using unique `event_id`.
        Dispatches SMS and Push notifications to parents.
        """
        db = database.get_database()

        child_id = event_item.child_id or authenticated_child_id

        # Security/Authorization check: ensure request belongs to authenticated child
        if event_item.child_id and event_item.child_id != authenticated_child_id:
            logger.warning(f"Unauthorized offline sync attempt by {authenticated_child_id} for child {event_item.child_id}")
            return {"status": "rejected", "reason": "Unauthorized child ID", "event_id": event_item.event_id}

        # Idempotency check: verify if event_id was already processed
        existing = await db.safety_events.find_one({"event_id": event_item.event_id})
        if existing:
            logger.info(f"Duplicate offline safety event ignored: {event_item.event_id}")
            return {"status": "ignored_duplicate", "event_id": event_item.event_id, "message": "Event already synchronized"}

        parents = await self.get_parent_ids_for_child(child_id)
        primary_parent_id = parents[0] if parents else None

        # Build SafetyEvent
        safety_event = SafetyEvent(
            event_id=event_item.event_id,
            child_id=child_id,
            parent_id=primary_parent_id,
            event_type=event_item.event_type,
            latitude=event_item.latitude,
            longitude=event_item.longitude,
            timestamp=event_item.timestamp,
            status=EventStatus.ACTIVE,
            notification_status=NotificationStatus.PENDING,
            metadata={
                "geofence_id": event_item.geofence_id,
                "device_id": event_item.device_id,
                "connectivity_state": event_item.connectivity_state,
                "offline_event": True,
                "synced_at": datetime.utcnow().isoformat()
            },
            created_at=datetime.utcnow()
        )

        # Save event in database
        event_dict = safety_event.dict()
        await db.safety_events.insert_one(event_dict)
        logger.info(f"Offline safety event stored: {event_item.event_id} ({event_item.event_type})")

        # Dispatch notifications (Push + SMS)
        notification_sent = await notification_service.process_safety_notification(safety_event)

        return {
            "status": "synchronized",
            "event_id": event_item.event_id,
            "notification_dispatched": notification_sent
        }

    # -------------------------------------------------------------------------
    # FEATURE 2: SPEED-BASED VEHICLE DETECTION
    # -------------------------------------------------------------------------
    async def evaluate_vehicle_movement(
        self,
        child_id: str,
        current_lat: float,
        current_lng: float,
        current_timestamp: datetime
    ) -> Optional[SafetyEvent]:
        """
        Calculates speed using location samples, filters noise, checks consecutive samples,
        enforces alert cooldown, and returns a SafetyEvent if possible vehicle movement is detected.
        """
        db = database.get_database()

        if db is None:
            return None

        state_doc = await db.vehicle_tracking_state.find_one({"child_id": child_id})
        
        if not state_doc:
            # First location sample: initialize state
            init_doc = {
                "child_id": child_id,
                "last_lat": current_lat,
                "last_lng": current_lng,
                "last_timestamp": current_timestamp,
                "consecutive_high_speed_count": 0,
                "last_alert_time": None,
                "updated_at": datetime.utcnow()
            }
            await db.vehicle_tracking_state.insert_one(init_doc)
            return None

        last_lat = state_doc["last_lat"]
        last_lng = state_doc["last_lng"]
        last_timestamp = state_doc["last_timestamp"]
        
        # Ensure timestamp is offset-naive UTC datetime
        if isinstance(last_timestamp, str):
            try:
                last_timestamp = datetime.fromisoformat(last_timestamp.replace("Z", "+00:00")).replace(tzinfo=None)
            except Exception:
                last_timestamp = datetime.utcnow()
        elif hasattr(last_timestamp, "tzinfo") and last_timestamp.tzinfo is not None:
            last_timestamp = last_timestamp.replace(tzinfo=None)

        time_delta_seconds = (current_timestamp - last_timestamp).total_seconds()

        # Noise filter 1: ignore rapid consecutive samples (< 1 sec apart)
        if time_delta_seconds < 1.0:
            return None

        dist_meters = haversine_distance_meters(last_lat, last_lng, current_lat, current_lng)
        speed_kmph = (dist_meters / time_delta_seconds) * 3.6

        # Noise filter 2: ignore impossible GPS jumps (> 250 km/h)
        if speed_kmph > 250.0:
            logger.warning(f"GPS anomaly discarded for {child_id}: speed {speed_kmph:.1f} km/h")
            # Update position without triggering speed alert
            await db.vehicle_tracking_state.update_one(
                {"child_id": child_id},
                {"$set": {
                    "last_lat": current_lat,
                    "last_lng": current_lng,
                    "last_timestamp": current_timestamp,
                    "consecutive_high_speed_count": 0,
                    "updated_at": datetime.utcnow()
                }}
            )
            return None

        speed_threshold = settings.VEHICLE_SPEED_THRESHOLD_KMPH
        required_samples = settings.VEHICLE_ALERT_CONFIRMATION_SAMPLES
        cooldown_minutes = settings.VEHICLE_ALERT_COOLDOWN_MINUTES

        consecutive_count = state_doc.get("consecutive_high_speed_count", 0)

        if speed_kmph >= speed_threshold:
            consecutive_count += 1
            logger.info(f"Vehicle speed sample {consecutive_count}/{required_samples} for {child_id}: {speed_kmph:.1f} km/h")
        else:
            consecutive_count = 0

        last_alert_time = state_doc.get("last_alert_time")
        if isinstance(last_alert_time, str):
            try:
                last_alert_time = datetime.fromisoformat(last_alert_time.replace("Z", "+00:00")).replace(tzinfo=None)
            except Exception:
                last_alert_time = None
        elif hasattr(last_alert_time, "tzinfo") and last_alert_time.tzinfo is not None:
            last_alert_time = last_alert_time.replace(tzinfo=None)

        should_trigger = False
        if consecutive_count >= required_samples:
            if last_alert_time is None:
                should_trigger = True
            else:
                elapsed_cooldown = (current_timestamp - last_alert_time).total_seconds() / 60.0
                if elapsed_cooldown >= cooldown_minutes:
                    should_trigger = True
                else:
                    logger.info(f"Vehicle movement alert debounced for {child_id}: Cooldown remaining {cooldown_minutes - elapsed_cooldown:.1f} mins")

        created_event = None
        if should_trigger:
            parents = await self.get_parent_ids_for_child(child_id)
            primary_parent = parents[0] if parents else None

            event_id = str(uuid.uuid4())
            created_event = SafetyEvent(
                event_id=event_id,
                child_id=child_id,
                parent_id=primary_parent,
                event_type=SafetyEventType.POSSIBLE_VEHICLE_MOVEMENT,
                latitude=current_lat,
                longitude=current_lng,
                timestamp=current_timestamp,
                status=EventStatus.ACTIVE,
                notification_status=NotificationStatus.PENDING,
                metadata={
                    "speed_kmph": round(speed_kmph, 1),
                    "threshold_kmph": speed_threshold,
                    "consecutive_samples": consecutive_count
                },
                created_at=datetime.utcnow()
            )
            
            await db.safety_events.insert_one(created_event.dict())
            await notification_service.process_safety_notification(created_event)
            last_alert_time = current_timestamp

        # Update tracking state in database
        await db.vehicle_tracking_state.update_one(
            {"child_id": child_id},
            {"$set": {
                "last_lat": current_lat,
                "last_lng": current_lng,
                "last_timestamp": current_timestamp,
                "consecutive_high_speed_count": consecutive_count,
                "last_alert_time": last_alert_time,
                "updated_at": datetime.utcnow()
            }}
        )

        return created_event

    # -------------------------------------------------------------------------
    # FEATURE 3: LOW BATTERY ALERTS
    # -------------------------------------------------------------------------
    async def process_battery_status(
        self,
        child_id: str,
        battery_percentage: int,
        charging: bool,
        device_id: str,
        timestamp: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Updates battery state for device, triggers alert when battery <= threshold (10%),
        and resets alert state when battery > reset threshold (15%) or charging.
        """
        db = database.get_database()

        if timestamp is None:
            timestamp = datetime.utcnow()

        threshold = settings.LOW_BATTERY_THRESHOLD
        reset_threshold = settings.LOW_BATTERY_RESET_THRESHOLD

        device_status = await db.device_statuses.find_one({"child_id": child_id, "device_id": device_id})

        if not device_status:
            device_status = {
                "device_id": device_id,
                "child_id": child_id,
                "battery_percentage": battery_percentage,
                "charging": charging,
                "last_seen": timestamp,
                "low_battery_alert_sent": False,
                "updated_at": datetime.utcnow()
            }
            await db.device_statuses.insert_one(device_status)

        alert_sent = device_status.get("low_battery_alert_sent", False)
        triggered = False
        event_created = None

        # Check reset condition (battery charged above 15% or currently charging)
        if battery_percentage > reset_threshold or charging:
            if alert_sent:
                alert_sent = False
                logger.info(f"Low battery state reset for child {child_id} (battery: {battery_percentage}%, charging: {charging})")

        # Check alert trigger condition (battery <= 10% and not charging and alert not yet sent)
        elif battery_percentage <= threshold and not charging and not alert_sent:
            parents = await self.get_parent_ids_for_child(child_id)
            primary_parent = parents[0] if parents else None

            event_id = str(uuid.uuid4())
            event_created = SafetyEvent(
                event_id=event_id,
                child_id=child_id,
                parent_id=primary_parent,
                event_type=SafetyEventType.LOW_BATTERY,
                latitude=0.0,
                longitude=0.0,
                timestamp=timestamp,
                status=EventStatus.ACTIVE,
                notification_status=NotificationStatus.PENDING,
                metadata={
                    "battery_percentage": battery_percentage,
                    "charging": charging,
                    "device_id": device_id
                },
                created_at=datetime.utcnow()
            )

            await db.safety_events.insert_one(event_created.dict())
            await notification_service.process_safety_notification(event_created)
            alert_sent = True
            triggered = True
            logger.info(f"Low battery alert triggered for child {child_id} ({battery_percentage}%)")

        # Update device status document
        await db.device_statuses.update_one(
            {"child_id": child_id, "device_id": device_id},
            {"$set": {
                "battery_percentage": battery_percentage,
                "charging": charging,
                "last_seen": timestamp,
                "low_battery_alert_sent": alert_sent,
                "updated_at": datetime.utcnow()
            }},
            upsert=True
        )

        return {
            "status": "updated",
            "battery_percentage": battery_percentage,
            "charging": charging,
            "alert_triggered": triggered,
            "event_id": event_created.event_id if event_created else None
        }

    # -------------------------------------------------------------------------
    # FEATURE 4: TIME-BASED GEOFENCE BUFFER ZONE STATE MACHINE
    # -------------------------------------------------------------------------
    async def evaluate_geofence_buffer(
        self,
        child_id: str,
        current_lat: float,
        current_lng: float,
        current_timestamp: datetime
    ) -> List[SafetyEvent]:
        """
        Evaluates geofence boundaries for a child using state machine:
        INSIDE -> POTENTIAL_BREACH -> CONFIRMED_BREACH.
        Prevents false alarms caused by GPS drift by enforcing a grace buffer period.
        """
        db = database.get_database()

        if db is None:
            return []

        # Find active geofences targeting this child
        geofences_cursor = db.geofences.find({"child_user_id": child_id})
        geofences = await geofences_cursor.to_list(length=50)

        buffer_seconds = settings.GEOFENCE_BUFFER_SECONDS
        triggered_events = []

        for g in geofences:
            geofence_id = str(g["_id"])
            geofence_name = g.get("name", "Zone")
            g_lat = g["latitude"]
            g_lng = g["longitude"]
            g_radius = g.get("radius_meters", 100.0)

            dist_meters = haversine_distance_meters(current_lat, current_lng, g_lat, g_lng)
            is_inside = dist_meters <= g_radius

            # Get existing geofence state record
            state_doc = await db.geofence_states.find_one({"child_id": child_id, "geofence_id": geofence_id})

            if is_inside:
                # User is inside boundary -> State = INSIDE
                if state_doc and state_doc.get("state") != GeofenceStatus.INSIDE.value:
                    logger.info(f"Child {child_id} returned inside geofence '{geofence_name}'. Resetting buffer state to INSIDE.")

                await db.geofence_states.update_one(
                    {"child_id": child_id, "geofence_id": geofence_id},
                    {"$set": {
                        "state": GeofenceStatus.INSIDE.value,
                        "outside_since": None,
                        "last_latitude": current_lat,
                        "last_longitude": current_lng,
                        "alert_sent": False,
                        "updated_at": datetime.utcnow()
                    }},
                    upsert=True
                )

            else:
                # User is outside boundary
                if not state_doc or state_doc.get("state") == GeofenceStatus.INSIDE.value:
                    # Transition INSIDE -> POTENTIAL_BREACH
                    logger.info(f"Child {child_id} crossed outside geofence '{geofence_name}'. Starting buffer timer ({buffer_seconds}s).")
                    await db.geofence_states.update_one(
                        {"child_id": child_id, "geofence_id": geofence_id},
                        {"$set": {
                            "state": GeofenceStatus.POTENTIAL_BREACH.value,
                            "outside_since": current_timestamp,
                            "last_latitude": current_lat,
                            "last_longitude": current_lng,
                            "alert_sent": False,
                            "updated_at": datetime.utcnow()
                        }},
                        upsert=True
                    )

                elif state_doc.get("state") == GeofenceStatus.POTENTIAL_BREACH.value:
                    outside_since = state_doc.get("outside_since")
                    if isinstance(outside_since, str):
                        try:
                            outside_since = datetime.fromisoformat(outside_since.replace("Z", "+00:00")).replace(tzinfo=None)
                        except Exception:
                            outside_since = current_timestamp
                    elif hasattr(outside_since, "tzinfo") and outside_since.tzinfo is not None:
                        outside_since = outside_since.replace(tzinfo=None)

                    if outside_since is None:
                        outside_since = current_timestamp

                    elapsed_seconds = (current_timestamp - outside_since).total_seconds()
                    alert_already_sent = state_doc.get("alert_sent", False)

                    if elapsed_seconds >= buffer_seconds and not alert_already_sent:
                        # Transition POTENTIAL_BREACH -> CONFIRMED_BREACH
                        logger.info(f"Geofence breach CONFIRMED for child {child_id} outside '{geofence_name}' for {elapsed_seconds:.1f}s.")
                        parents = await self.get_parent_ids_for_child(child_id)
                        primary_parent = parents[0] if parents else None

                        event_id = str(uuid.uuid4())
                        confirmed_event = SafetyEvent(
                            event_id=event_id,
                            child_id=child_id,
                            parent_id=primary_parent,
                            event_type=SafetyEventType.GEOFENCE_BREACH,
                            latitude=current_lat,
                            longitude=current_lng,
                            timestamp=current_timestamp,
                            status=EventStatus.ACTIVE,
                            notification_status=NotificationStatus.PENDING,
                            metadata={
                                "geofence_id": geofence_id,
                                "geofence_name": geofence_name,
                                "radius_meters": g_radius,
                                "distance_meters": round(dist_meters, 1),
                                "outside_duration_seconds": round(elapsed_seconds, 1)
                            },
                            created_at=datetime.utcnow()
                        )

                        await db.safety_events.insert_one(confirmed_event.dict())
                        await notification_service.process_safety_notification(confirmed_event)
                        triggered_events.append(confirmed_event)

                        await db.geofence_states.update_one(
                            {"child_id": child_id, "geofence_id": geofence_id},
                            {"$set": {
                                "state": GeofenceStatus.CONFIRMED_BREACH.value,
                                "alert_sent": True,
                                "last_latitude": current_lat,
                                "last_longitude": current_lng,
                                "updated_at": datetime.utcnow()
                            }}
                        )
                    else:
                        logger.info(f"Child {child_id} outside geofence '{geofence_name}' for {elapsed_seconds:.1f}s / {buffer_seconds}s (Grace period active).")

        return triggered_events

    # -------------------------------------------------------------------------
    # PIPELINE INTEGRATION
    # -------------------------------------------------------------------------
    async def process_location_update_telemetry(
        self,
        child_id: str,
        lat: float,
        lng: float,
        battery: Optional[int] = None,
        device_id: Optional[str] = "default_device",
        timestamp: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Unified telemetry pipeline executed whenever a location update is received.
        Processes speed detection, geofence state evaluation, and battery reporting.
        """
        if timestamp is None:
            timestamp = datetime.utcnow()

        # 1. Vehicle Movement Check
        vehicle_event = await self.evaluate_vehicle_movement(child_id, lat, lng, timestamp)

        # 2. Geofence Buffer Check
        geofence_events = await self.evaluate_geofence_buffer(child_id, lat, lng, timestamp)

        # 3. Battery Status Check (if battery is provided in location payload)
        battery_res = None
        if battery is not None:
            battery_res = await self.process_battery_status(
                child_id=child_id,
                battery_percentage=battery,
                charging=False,
                device_id=device_id or "default_device",
                timestamp=timestamp
            )

        return {
            "vehicle_event_triggered": bool(vehicle_event),
            "geofence_breaches_confirmed": len(geofence_events),
            "battery_status": battery_res
        }

safety_service = SafetyService()
