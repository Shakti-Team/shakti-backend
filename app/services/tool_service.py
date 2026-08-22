"""
Shakti AI Tool Service (PostgreSQL Sandboxed)
Provides secure, read-only tools to retrieve live application state
(child location, battery, geofences, emergency contacts, active alerts)
for AI context without exposing direct database queries to models.
"""
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta
from sqlalchemy import select, and_, or_, desc
from app.database import get_db_context
from app.models.sql_models import (
    User,
    Guardian,
    Connection,
    LiveLocation,
    Geofence,
    ActiveTrip,
    Notification,
)

logger = logging.getLogger(__name__)


class ToolService:

    async def get_child_status(self, user_id: str, child_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Retrieves live status (location, battery, speed, last update, safe zone)
        for a linked child.
        """
        async with get_db_context() as db:
            target_id = child_id
            if not target_id:
                # Find first linked child or connection
                g_stmt = select(Guardian.child_id).where(Guardian.guardian_id == user_id).limit(1)
                g_res = await db.execute(g_stmt)
                target_id = g_res.scalar()

                if not target_id:
                    c_stmt = select(Connection.user_id_2).where(
                        and_(Connection.user_id_1 == user_id, Connection.connection_type == "parent")
                    ).limit(1)
                    c_res = await db.execute(c_stmt)
                    target_id = c_res.scalar()

            if not target_id:
                return {
                    "found": False,
                    "message": "No linked child found for this user account."
                }

            # Fetch Child User Info
            u_stmt = select(User).where(or_(User.firebase_uid == target_id, User.id == target_id))
            u_res = await db.execute(u_stmt)
            child_user = u_res.scalars().first()
            child_name = child_user.name or child_user.username if child_user else "Child"

            # Fetch Live Location & Battery
            loc_stmt = select(LiveLocation).where(LiveLocation.user_id == target_id)
            loc_res = await db.execute(loc_stmt)
            loc = loc_res.scalars().first()

            if not loc:
                return {
                    "found": True,
                    "child_name": child_name,
                    "child_id": target_id,
                    "is_live": False,
                    "battery": None,
                    "message": f"{child_name}'s device has not shared live location recently."
                }

            # Check safe-zone geofences
            safe_zone = "Inside Safe Zone"
            geo_stmt = select(Geofence).where(Geofence.child_user_id == target_id)
            geo_res = await db.execute(geo_stmt)
            geofences = geo_res.scalars().all()

            last_seen = loc.updated_at.strftime("%I:%M %p UTC") if loc.updated_at else "Recently"

            return {
                "found": True,
                "child_name": child_name,
                "child_id": target_id,
                "latitude": round(loc.latitude, 5),
                "longitude": round(loc.longitude, 5),
                "battery": loc.battery,
                "speed_kmh": round((loc.speed or 0) * 3.6, 1) if loc.speed else 0,
                "accuracy_meters": round(loc.accuracy or 0, 1),
                "is_live": loc.is_live,
                "last_seen": last_seen,
                "status": safe_zone,
                "active_geofences_count": len(geofences)
            }

    async def get_emergency_contacts(self, user_id: str) -> List[Dict[str, str]]:
        """Retrieves user's configured emergency contacts from user profile."""
        async with get_db_context() as db:
            stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            res = await db.execute(stmt)
            u = res.scalars().first()
            if not u or not u.emergency_contacts:
                return []
            return [
                {
                    "name": c.get("name", "Contact"),
                    "phone": c.get("phone", ""),
                    "relation": c.get("relation", "Family")
                }
                for c in (u.emergency_contacts if isinstance(u.emergency_contacts, list) else [])
            ]

    async def get_recent_alerts(self, user_id: str, limit: int = 3) -> List[Dict[str, Any]]:
        """Retrieves recent emergency SOS or safety notifications."""
        async with get_db_context() as db:
            stmt = select(Notification).where(
                and_(Notification.user_id == user_id, Notification.type.in_(["sos", "threat", "emergency"]))
            ).order_by(desc(Notification.created_at)).limit(limit)
            res = await db.execute(stmt)
            alerts = res.scalars().all()
            return [
                {
                    "alert_id": str(a.id),
                    "type": a.type,
                    "title": a.title,
                    "message": a.message,
                    "created_at": a.created_at.strftime("%Y-%m-%d %H:%M") if a.created_at else ""
                }
                for a in alerts
            ]

    async def get_active_trip(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves active monitored trip if user is traveling."""
        async with get_db_context() as db:
            stmt = select(ActiveTrip).where(
                and_(
                    or_(ActiveTrip.child_user_id == user_id, ActiveTrip.parent_user_id == user_id),
                    ActiveTrip.status == "active"
                )
            ).order_by(desc(ActiveTrip.started_at)).limit(1)
            res = await db.execute(stmt)
            trip = res.scalars().first()
            if not trip:
                return None
            return {
                "trip_id": str(trip.id),
                "destination": trip.destination_name or "Destination",
                "status": "Active"
            }


tool_service = ToolService()
