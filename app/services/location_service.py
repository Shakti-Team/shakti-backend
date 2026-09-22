"""
Location Service (PostgreSQL)
Handles: Live location updates, authorized receivers broadcasting,
location permissions, and 7-day route history with noise smoothing.
"""
import logging
import math
import asyncio
from datetime import datetime, timedelta, timezone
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
            # Resolve canonical user ID
            u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            u_res = await session.execute(u_stmt)
            user_obj = u_res.scalars().first()
            canonical_uid = (user_obj.firebase_uid or user_obj.id) if user_obj else user_id

            # 1. Upsert live location
            stmt = select(LiveLocation).where(
                or_(LiveLocation.user_id == canonical_uid, LiveLocation.user_id == user_id)
            )
            res = await session.execute(stmt)
            loc = res.scalars().first()
            if loc:
                loc.user_id = canonical_uid
                loc.latitude = lat
                loc.longitude = lng
                loc.battery = battery
                loc.speed = speed
                loc.accuracy = accuracy
                loc.is_live = True
                loc.expires_at = expires_at
                loc.last_seen = now
                loc.updated_at = now
            else:
                loc = LiveLocation(
                    user_id=canonical_uid,
                    latitude=lat,
                    longitude=lng,
                    battery=battery,
                    speed=speed,
                    accuracy=accuracy,
                    is_live=True,
                    expires_at=expires_at,
                    last_seen=now,
                    updated_at=now
                )
                session.add(loc)

            # 2. Add to location history
            history_entry = LocationHistory(
                user_id=canonical_uid,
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
        asyncio.create_task(check_geofences(canonical_uid, lat, lng))
        asyncio.create_task(check_active_trip(canonical_uid, lat, lng, speed))
        if battery is not None and battery >= 0:
            asyncio.create_task(check_battery(canonical_uid, battery))

        # 4. Real-time WebSocket broadcast
        asyncio.create_task(self._broadcast_to_receivers(canonical_uid, lat, lng, battery, speed, accuracy, now))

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

    def _format_last_seen(self, last_dt: Optional[datetime]) -> tuple[bool, str, Optional[str]]:
        if not last_dt:
            return False, "Offline — No recent location", None
        now = datetime.utcnow()
        diff = (now - last_dt).total_seconds()
        if diff < 120:  # < 2 minutes is active real-time tracking
            return True, "🟢 Live Now", last_dt.isoformat()
        elif diff < 3600:
            mins = max(1, int(diff // 60))
            return False, f"⚪ Offline — Last seen {mins}m ago", last_dt.isoformat()
        elif diff < 86400:
            hrs = int(diff // 3600)
            return False, f"⚪ Offline — Last seen {hrs}h ago", last_dt.isoformat()
        else:
            days = int(diff // 86400)
            return False, f"⚪ Offline — Last seen {days}d ago", last_dt.isoformat()

    async def get_authorized_receivers(self, owner_id: str) -> List[str]:
        """Returns list of user_ids authorized to receive owner_id's location."""
        authorized = []
        async with get_db_context() as session:
            # 1. Guardians (Parents always authorized for safety)
            g_stmt = select(Guardian).where(Guardian.child_id == owner_id)
            g_res = await session.execute(g_stmt)
            for g in g_res.scalars().all():
                authorized.append(g.guardian_id)

            # 2. Family / Parent Connections (always authorized)
            c_stmt = select(Connection).where(
                and_(
                    or_(Connection.user_id_1 == owner_id, Connection.user_id_2 == owner_id),
                    Connection.connection_type.in_(["parent", "guardian", "family"])
                )
            )
            c_res = await session.execute(c_stmt)
            for c in c_res.scalars().all():
                other = c.user_id_2 if c.user_id_1 == owner_id else c.user_id_1
                authorized.append(other)

            # 3. Friends explicitly granted permission in location_permissions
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
            # 1. Children where requester_id is guardian (Parents see 24x7)
            g_stmt = select(Guardian).where(Guardian.guardian_id == requester_id)
            g_res = await session.execute(g_stmt)
            for g in g_res.scalars().all():
                allowed_targets.append(g.child_id)

            # 2. Family / Parent Connections
            c_stmt = select(Connection).where(
                and_(
                    or_(Connection.user_id_1 == requester_id, Connection.user_id_2 == requester_id),
                    Connection.connection_type.in_(["parent", "guardian", "family"])
                )
            )
            c_res = await session.execute(c_stmt)
            for c in c_res.scalars().all():
                other = c.user_id_2 if c.user_id_1 == requester_id else c.user_id_1
                allowed_targets.append(other)

            # 3. Friends who explicitly granted permission to requester_id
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
                        loc_dict["name"] = u.name or f"{u.first_name} {u.last_name}".strip() or u.username or "Protected User"
                        loc_dict["username"] = u.username or loc_dict["name"]
                        loc_dict["profile_picture_url"] = u.profile_picture_url or ""
                    
                    last_dt = loc.last_seen or loc.updated_at
                    is_live, status_text, last_seen_iso = self._format_last_seen(last_dt)
                    loc_dict["is_live"] = is_live
                    loc_dict["is_online"] = is_live
                    loc_dict["status_text"] = status_text
                    loc_dict["last_seen"] = last_seen_iso
                    locations.append(loc_dict)
            return locations

    async def get_user_live_location(self, target_user_id: str, requester_id: str) -> Optional[Dict[str, Any]]:
        """
        Securely returns live or last known location for a specific target user.
        Verifies active connection or guardian relationship.
        """
        async with get_db_context() as session:
            # Resolve canonical user IDs
            t_stmt = select(User).where(or_(User.firebase_uid == target_user_id, User.id == target_user_id))
            t_user = (await session.execute(t_stmt)).scalars().first()
            canonical_target = (t_user.firebase_uid or t_user.id) if t_user else target_user_id

            r_stmt = select(User).where(or_(User.firebase_uid == requester_id, User.id == requester_id))
            r_user = (await session.execute(r_stmt)).scalars().first()
            canonical_requester = (r_user.firebase_uid or r_user.id) if r_user else requester_id

            is_authorized = (canonical_target == canonical_requester)

            if not is_authorized:
                # Check guardian link (Parents always authorized)
                g_stmt = select(Guardian).where(
                    or_(
                        and_(Guardian.guardian_id == canonical_requester, Guardian.child_id == canonical_target),
                        and_(Guardian.guardian_id == canonical_target, Guardian.child_id == canonical_requester),
                    )
                )
                if (await session.execute(g_stmt)).scalars().first():
                    is_authorized = True

            if not is_authorized:
                # Check family/parent connection
                c_stmt = select(Connection).where(
                    and_(
                        or_(
                            and_(Connection.user_id_1 == canonical_requester, Connection.user_id_2 == canonical_target),
                            and_(Connection.user_id_1 == canonical_target, Connection.user_id_2 == canonical_requester),
                        ),
                        Connection.connection_type.in_(["parent", "guardian", "family"])
                    )
                )
                if (await session.execute(c_stmt)).scalars().first():
                    is_authorized = True

            if not is_authorized:
                # Check explicit friend location permission
                p_stmt = select(LocationPermission).where(
                    LocationPermission.owner_id == canonical_target,
                    LocationPermission.enabled == True
                )
                perm = (await session.execute(p_stmt)).scalars().first()
                if perm and perm.shared_with and (canonical_requester in perm.shared_with or requester_id in perm.shared_with):
                    is_authorized = True

            if not is_authorized:
                raise ValueError("Location sharing is currently off for this connection")

            loc_stmt = select(LiveLocation).where(
                or_(LiveLocation.user_id == canonical_target, LiveLocation.user_id == target_user_id)
            )
            loc = (await session.execute(loc_stmt)).scalars().first()
            if not loc:
                return None

            loc_dict = loc.to_dict()
            if t_user:
                loc_dict["name"] = t_user.name or f"{t_user.first_name} {t_user.last_name}".strip() or t_user.username or "User"
                loc_dict["username"] = t_user.username or loc_dict["name"]
                loc_dict["profile_picture_url"] = t_user.profile_picture_url or ""

            last_dt = loc.last_seen or loc.updated_at
            is_live, status_text, last_seen_iso = self._format_last_seen(last_dt)
            loc_dict["is_live"] = is_live
            loc_dict["is_online"] = is_live
            loc_dict["status_text"] = status_text
            loc_dict["last_seen"] = last_seen_iso
            return loc_dict

            return loc_dict

    async def save_route_history(self, user_id: str, route_points: list):
        if not route_points:
            return

        latest_pt = None
        latest_ts = datetime.min

        async with get_db_context() as session:
            # Resolve canonical user ID
            u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            u_res = await session.execute(u_stmt)
            user_obj = u_res.scalars().first()
            canonical_uid = (user_obj.firebase_uid or user_obj.id) if user_obj else user_id

            for pt in route_points:
                lat = pt.get("latitude")
                lng = pt.get("longitude")
                if lat is None or lng is None:
                    continue

                ts = pt.get("timestamp")
                if isinstance(ts, str):
                    try:
                        ts_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        if ts_dt.tzinfo is not None:
                            ts_dt = ts_dt.astimezone(timezone.utc).replace(tzinfo=None)
                    except Exception:
                        ts_dt = datetime.utcnow()
                elif isinstance(ts, datetime):
                    ts_dt = ts
                else:
                    ts_dt = datetime.utcnow()

                if ts_dt > latest_ts:
                    latest_ts = ts_dt
                    latest_pt = (lat, lng, pt.get("battery", 100), pt.get("speed"), pt.get("accuracy"))

                entry = LocationHistory(
                    user_id=canonical_uid,
                    latitude=lat,
                    longitude=lng,
                    speed=pt.get("speed"),
                    battery=pt.get("battery", 100),
                    timestamp=ts_dt,
                    recorded_date=ts_dt.strftime("%Y-%m-%d")
                )
                session.add(entry)

            # If we found a latest valid point from the batch, refresh LiveLocation
            if latest_pt:
                lat, lng, bat, spd, acc = latest_pt
                loc_stmt = select(LiveLocation).where(LiveLocation.user_id == canonical_uid)
                loc_res = await session.execute(loc_stmt)
                loc_entry = loc_res.scalars().first()
                if loc_entry:
                    loc_entry.latitude = lat
                    loc_entry.longitude = lng
                    loc_entry.battery = bat
                    loc_entry.speed = spd
                    loc_entry.accuracy = acc
                    loc_entry.last_seen = latest_ts
                    loc_entry.updated_at = datetime.utcnow()
                else:
                    loc_entry = LiveLocation(
                        user_id=canonical_uid,
                        latitude=lat,
                        longitude=lng,
                        battery=bat,
                        speed=spd,
                        accuracy=acc,
                        expires_at=datetime.utcnow() + timedelta(hours=2),
                        last_seen=latest_ts,
                        created_at=datetime.utcnow(),
                        updated_at=datetime.utcnow()
                    )
                    session.add(loc_entry)

            await session.commit()

        if latest_pt:
            lat, lng, bat, spd, acc = latest_pt
            asyncio.create_task(self._broadcast_to_receivers(canonical_uid, lat, lng, bat, spd, acc, latest_ts))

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
