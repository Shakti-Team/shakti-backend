import logging
from typing import Dict, Any, Optional
from app import database
from app.models.safety import SafetyEvent, SafetyEventType
from app.services.realtime_service import realtime_service
from app.services.sms_service import sms_service

logger = logging.getLogger(__name__)

class NotificationService:
    async def process_safety_notification(self, event: SafetyEvent, child_name: Optional[str] = None) -> bool:
        """
        Dispatches notification across appropriate channels based on event type.
        Channels:
        - LOW_BATTERY: Push notification
        - POSSIBLE_VEHICLE_MOVEMENT: Push notification
        - CONFIRMED_GEOFENCE_BREACH: Push notification + SMS
        - OFFLINE_GEOFENCE_BREACH: SMS + Push (when available)
        """
        db = database.get_database()

        
        # Resolve child details if not provided
        if not child_name and db is not None:
            child_user = await db.users.find_one({"$or": [{"_id": event.child_id}, {"firebase_uid": event.child_id}]})
            if child_user:
                child_name = child_user.get("name") or child_user.get("username") or "Child"
        if not child_name:
            child_name = "Child"

        # Format message body
        msg_text = self._build_notification_text(event, child_name)

        # Prepare realtime/push payload
        push_payload = {
            "type": "safety_alert",
            "event_id": event.event_id,
            "event_type": event.event_type.value if hasattr(event.event_type, "value") else str(event.event_type),
            "child_id": event.child_id,
            "title": f"Safety Alert: {child_name}",
            "message": msg_text,
            "latitude": event.latitude,
            "longitude": event.longitude,
            "timestamp": event.timestamp.isoformat() if hasattr(event.timestamp, "isoformat") else str(event.timestamp),
            "metadata": event.metadata
        }

        sent_push = False
        sent_sms = False

        # Send Realtime/WebSocket notification to Parent if parent_id is known
        if event.parent_id:
            try:
                await realtime_service.send_personal_message(event.parent_id, push_payload)
                sent_push = True
                logger.info(f"Realtime push notification dispatched to parent {event.parent_id} for event {event.event_id}")
            except Exception as e:
                logger.error(f"Failed sending push notification to parent {event.parent_id}: {e}")

        # Send Push to Child device as well
        try:
            await realtime_service.send_personal_message(event.child_id, push_payload)
        except Exception:
            pass

        # Send SMS if required by event type (CONFIRMED_GEOFENCE_BREACH or OFFLINE_GEOFENCE_BREACH)
        etype_val = event.event_type.value if hasattr(event.event_type, "value") else str(event.event_type)
        should_send_sms = etype_val in (
            SafetyEventType.OFFLINE_GEOFENCE_BREACH.value,
            SafetyEventType.GEOFENCE_BREACH.value,
            "OFFLINE_GEOFENCE_BREACH",
            "GEOFENCE_BREACH"
        ) or event.metadata.get("offline_event", False)


        if should_send_sms and event.parent_id and db is not None:
            # Find parent user phone number or emergency contact phone number
            parent_user = await db.users.find_one({"$or": [{"_id": event.parent_id}, {"firebase_uid": event.parent_id}]})
            parent_phone = None
            if parent_user:
                parent_phone = parent_user.get("phone_number")
                if not parent_phone and parent_user.get("emergency_contacts"):
                    contacts = parent_user.get("emergency_contacts")
                    if contacts and isinstance(contacts, list) and len(contacts) > 0:
                        parent_phone = contacts[0].get("phone")

            if not parent_phone:
                # Try finding emergency contact on child's profile
                child_user = await db.users.find_one({"$or": [{"_id": event.child_id}, {"firebase_uid": event.child_id}]})
                if child_user and child_user.get("emergency_contacts"):
                    contacts = child_user.get("emergency_contacts")
                    if contacts and isinstance(contacts, list) and len(contacts) > 0:
                        parent_phone = contacts[0].get("phone")

            if parent_phone:
                sms_res = await sms_service.send_sms(parent_phone, f"[SHAKTI ALERT] {msg_text}")
                sent_sms = sms_res.get("success", False)
            else:
                logger.warning(f"Could not send SMS for event {event.event_id}: Parent phone number not found.")

        # Update notification status in database
        final_status = "sent" if (sent_push or sent_sms) else "pending"
        if db is not None:
            await db.safety_events.update_one(
                {"event_id": event.event_id},
                {"$set": {
                    "notification_status": final_status,
                    "metadata.sent_push": sent_push,
                    "metadata.sent_sms": sent_sms
                }}
            )

        return (sent_push or sent_sms)

    def _build_notification_text(self, event: SafetyEvent, child_name: str) -> str:
        etype = event.event_type.value if hasattr(event.event_type, "value") else str(event.event_type)
        
        if etype == SafetyEventType.POSSIBLE_VEHICLE_MOVEMENT.value:
            speed = event.metadata.get("speed_kmph", "unknown")
            return f"Possible vehicle movement detected for {child_name}. Current estimated speed: {speed} km/h."
        elif etype == SafetyEventType.LOW_BATTERY.value:
            battery = event.metadata.get("battery_percentage", "low")
            return f"Low battery alert for {child_name}. Current battery: {battery}%."
        elif etype in (SafetyEventType.GEOFENCE_BREACH.value, SafetyEventType.OFFLINE_GEOFENCE_BREACH.value):
            geofence_name = event.metadata.get("geofence_name", "designated area")
            is_offline = event.metadata.get("offline_event", False)
            prefix = "[OFFLINE ALERT] " if is_offline else ""
            return f"{prefix}Geofence breach confirmed for {child_name}. Outside zone '{geofence_name}'."
        else:
            return f"Safety alert for {child_name}: {etype}"

notification_service = NotificationService()
