"""
Location Service (PostgreSQL)
Handles: Live location updates, authorized receivers broadcasting,
location permissions, and 7-day route history with noise smoothing.
"""
import logging
import math
import asyncio
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from sqlalchemy import select, update, delete, and_, or_, desc, func
from app.database import get_db_context
from app.models.sql_models import (
    User,
    Guardian,
    Connection,
    LiveLocation,
    LocationHistory,
    LocationPermission
)

logger = logging.getLogger(__name__)

class LocationService:

    async def update_live_location(
        self,
        user_id: str,
        lat: float,
        lng: float,
        battery: int = 100,
        expires_in_minutes: int = 60,
        speed: Optional[float] = None,
        accuracy: Optional[float] = None
    ):
        expires_at = datetime.utcnow() + timedelta(minutes=expires_in_minutes)
        now = datetime.utcnow()
        recorded_date = now.strftime("%Y-%m-%d")

        async with get_db_context() as session:
            # 1. Upsert live location
            stmt = select(LiveLocation).where(LiveLocation.user_id == user_id)
            res = await session.execute(stmt)
            loc = res.scalars().first()
            if loc:
                loc.latitude = lat
                loc.longitude = lng
                loc.battery = battery
                loc.speed = speed
                loc.accuracy = accuracy
                loc.is_live = True
                loc.expires_at = expires_at
                loc.updated_at = now
            else:
                loc = LiveLocation(
                    user_id=user_id,
                    latitude=lat,
                    longitude=lng,
                    battery=battery,
                    speed=speed,
                    accuracy=accuracy,
                    is_live=True,
                    expires_at=expires_at,
                    updated_at=now
                )
                session.add(loc)

            # 2. Add to location history
            history_entry = LocationHistory(
                user_id=user_id,
                latitude=lat,
                longitude=lng,
                speed=speed,
                battery=battery,
                timestamp=now,
                recorded_date=recorded_date
            )
            session.add(history_entry)
            await session.commit()

        # 3. Geofence + trip + battery checks (non-blocking)
        from app.services.parental_service import check_geofences, check_active_trip, check_battery
        asyncio.create_task(check_geofences(user_id, lat, lng))
        asyncio.create_task(check_active_trip(user_id, lat, lng, speed))
        if battery is not None and battery >= 0:
            asyncio.create_task(check_battery(user_id, battery))

        # 4. Real-time WebSocket broadcast
        asyncio.create_task(self._broadcast_to_receivers(user_id, lat, lng, battery, speed, accuracy, now))

    async def _broadcast_to_receivers(
        self,
        user_id: str,
        lat: float,
        lng: float,
        battery: int,
        speed: Optional[float],
        accuracy: Optional[float],
        timestamp: datetime
    ):
        try:
            from app.services.realtime_service import realtime_service
            receivers = await self.get_authorized_receivers(user_id)
            if not receivers:
                return

            name = "User"
            profile_pic = ""
            async with get_db_context() as session:
                stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
                res = await session.execute(stmt)
                u = res.scalars().first()
                if u:
                    name = u.name or u.username or "User"
                    profile_pic = u.profile_picture_url or ""

            loc_msg = {
                "type": "location",
                "sender_id": user_id,
                "user_id": user_id,
                "name": name,
                "username": name,
                "profile_picture_url": profile_pic,
                "latitude": lat,
                "longitude": lng,
                "battery": battery,
                "speed": speed,
                "accuracy": accuracy,
                "is_live": True,
                "timestamp": timestamp.isoformat(),
            }
            for r_id in receivers:
                await realtime_service.send_personal_message(r_id, loc_msg)
        except Exception as e:
            logger.warning(f"Error broadcasting location to receivers: {e}")

    async def get_authorized_receivers(self, owner_id: str) -> List[str]:
        """Returns list of user_ids authorized to receive owner_id's location."""
        authorized = []
        async with get_db_context() as session:
            # 1. Guardians
            g_stmt = select(Guardian).where(Guardian.child_id == owner_id)
            g_res = await session.execute(g_stmt)
            for g in g_res.scalars().all():
                authorized.append(g.guardian_id)

            # 2. Parent connections
            c_stmt = select(Connection).where(
                and_(
                    Connection.connection_type == "parent",
                    or_(Connection.user_id_1 == owner_id, Connection.user_id_2 == owner_id)
                )
            )
            c_res = await session.execute(c_stmt)
            for c in c_res.scalars().all():
                other = c.user_id_2 if c.user_id_1 == owner_id else c.user_id_1
                authorized.append(other)

            # 3. Friends explicitly in location_permissions
            p_stmt = select(LocationPermission).where(
                LocationPermission.owner_id == owner_id,
                LocationPermission.enabled == True
            )
            p_res = await session.execute(p_stmt)
            perm = p_res.scalars().first()
            if perm and perm.shared_with:
                authorized.extend(perm.shared_with)

        return list(set(authorized))

    async def get_allowed_locations(self, requester_id: str) -> List[Dict[str, Any]]:
        """Returns live locations of users who have authorized requester_id."""
        allowed_targets = []
        async with get_db_context() as session:
            # 1. Children where requester_id is guardian
            g_stmt = select(Guardian).where(Guardian.guardian_id == requester_id)
            g_res = await session.execute(g_stmt)
            for g in g_res.scalars().all():
                allowed_targets.append(g.child_id)

            # 2. Parent connections
            c_stmt = select(Connection).where(
                and_(
                    Connection.connection_type == "parent",
                    or_(Connection.user_id_1 == requester_id, Connection.user_id_2 == requester_id)
                )
            )
            c_res = await session.execute(c_stmt)
            for c in c_res.scalars().all():
                other = c.user_id_2 if c.user_id_1 == requester_id else c.user_id_1
                allowed_targets.append(other)

            # 3. Friends who shared with requester_id
            p_stmt = select(LocationPermission).where(LocationPermission.enabled == True)
            p_res = await session.execute(p_stmt)
            for p in p_res.scalars().all():
                if p.shared_with and requester_id in p.shared_with:
                    allowed_targets.append(p.owner_id)

            allowed_targets = list(set(allowed_targets))
            locations = []
            if allowed_targets:
                loc_stmt = select(LiveLocation).where(LiveLocation.user_id.in_(allowed_targets))
                loc_res = await session.execute(loc_stmt)
                for loc in loc_res.scalars().all():
                    loc_dict = loc.to_dict()
                    u_stmt = select(User).where(or_(User.firebase_uid == loc.user_id, User.id == loc.user_id))
                    u_res = await session.execute(u_stmt)
                    u = u_res.scalars().first()
                    if u:
                        loc_dict["name"] = u.name or u.username or ""
                        loc_dict["username"] = u.username or u.name or ""
                        loc_dict["profile_picture_url"] = u.profile_picture_url or ""
                    
                    is_expired = False
                    if loc.expires_at and loc.expires_at < datetime.utcnow():
                        is_expired = True
                    loc_dict["is_live"] = not is_expired
                    locations.append(loc_dict)
            return locations

    async def save_route_history(self, user_id: str, route_points: list):
        async with get_db_context() as session:
            for pt in route_points:
                ts = pt.get("timestamp")
                if isinstance(ts, str):
                    try:
                        ts = datetime.fromisoformat(ts)
                    except Exception:
                        ts = datetime.utcnow()
                elif not isinstance(ts, datetime):
                    ts = datetime.utcnow()

                entry = LocationHistory(
                    user_id=user_id,
                    latitude=pt.get("latitude"),
                    longitude=pt.get("longitude"),
                    speed=pt.get("speed"),
                    battery=pt.get("battery", 100),
                    timestamp=ts,
                    recorded_date=ts.strftime("%Y-%m-%d")
                )
                session.add(entry)
            await session.commit()

    def _smooth_location_points(self, raw_entries: list) -> list:
        def _calc_dist(lat1, lon1, lat2, lon2):
            R = 6371000
            phi1, phi2 = math.radians(lat1), math.radians(lat2)
            dphi = math.radians(lat2 - lat1)
            dlambda = math.radians(lon2 - lon1)
            a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
            return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

        filtered = []
        last_kept = None

        for entry in raw_entries:
            lat = entry.get("latitude")
            lng = entry.get("longitude")
            if lat is None or lng is None:
                continue

            if last_kept is None:
                filtered.append(entry)
                last_kept = entry
                continue

            dist = _calc_dist(last_kept["latitude"], last_kept["longitude"], lat, lng)
            if dist < 12.0:
                continue

            filtered.append(entry)
            last_kept = entry

        result = []
        for p in filtered:
            ts = p.get("timestamp")
            result.append({
                "latitude": p.get("latitude"),
                "longitude": p.get("longitude"),
                "speed": p.get("speed"),
                "battery": p.get("battery", 100),
                "timestamp": ts.isoformat() if isinstance(ts, datetime) else ts
            })
        return result

    async def get_route_history(self, target_user_id: str, requester_id: str, date_str: str = None):
        async with get_db_context() as session:
            # Check authorization
            if target_user_id != requester_id:
                is_authorized = False
                g_stmt = select(Guardian).where(
                    or_(
                        and_(Guardian.child_id == target_user_id, Guardian.guardian_id == requester_id),
                        and_(Guardian.child_id == requester_id, Guardian.guardian_id == target_user_id),
                    )
                )
                g_res = await session.execute(g_stmt)
                if g_res.scalars().first():
                    is_authorized = True
                else:
                    c_stmt = select(Connection).where(
                        or_(
                            and_(Connection.user_id_1 == target_user_id, Connection.user_id_2 == requester_id),
                            and_(Connection.user_id_1 == requester_id, Connection.user_id_2 == target_user_id),
                        )
                    )
                    c_res = await session.execute(c_stmt)
                    if c_res.scalars().first():
                        is_authorized = True

                if not is_authorized:
                    raise ValueError("Unauthorized to view location history")

            stmt = select(LocationHistory).where(LocationHistory.user_id == target_user_id)
            if date_str:
                try:
                    base_dt = datetime.strptime(date_str, "%Y-%m-%d")
                    start_date = base_dt - timedelta(hours=12)
                    end_date = base_dt + timedelta(days=1, hours=12)
                    stmt = stmt.where(LocationHistory.timestamp >= start_date, LocationHistory.timestamp < end_date)
                except ValueError:
                    raise ValueError("Invalid date format. Use YYYY-MM-DD.")
            else:
                seven_days_ago = datetime.utcnow() - timedelta(days=7)
                stmt = stmt.where(LocationHistory.timestamp >= seven_days_ago)

            stmt = stmt.order_by(LocationHistory.timestamp.asc())
            res = await session.execute(stmt)
            raw_entries = [h.to_dict() for h in res.scalars().all()]
            points = self._smooth_location_points(raw_entries)
            return {
                "user_id": target_user_id,
                "date": date_str,
                "points": points
            }

location_service = LocationService()
