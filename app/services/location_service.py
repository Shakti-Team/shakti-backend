import logging
import json
import math
import asyncio
from datetime import datetime, timedelta
from app.database import fetch_one, fetch_all, execute, generate_id

logger = logging.getLogger(__name__)


class LocationService:

    async def update_live_location(self, user_id: str, lat: float, lng: float, battery: int, expires_in_minutes: int = 60, speed: float = None, accuracy: float = None):
        expires_at = datetime.utcnow() + timedelta(minutes=expires_in_minutes)
        now = datetime.utcnow()
        loc_id = generate_id()

        # Upsert live location
        await execute(
            """INSERT INTO live_locations (id, user_id, latitude, longitude, battery, speed, accuracy, timestamp, expires_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
               ON CONFLICT (user_id) DO UPDATE SET
               latitude = EXCLUDED.latitude,
               longitude = EXCLUDED.longitude,
               battery = EXCLUDED.battery,
               speed = EXCLUDED.speed,
               accuracy = EXCLUDED.accuracy,
               timestamp = EXCLUDED.timestamp,
               expires_at = EXCLUDED.expires_at""",
            loc_id, user_id, lat, lng, battery, speed, accuracy, now, expires_at
        )

        # Save to location history
        hist_id = generate_id()
        await execute(
            """INSERT INTO location_history (id, user_id, latitude, longitude, accuracy, speed, timestamp)
               VALUES ($1, $2, $3, $4, $5, $6, $7)""",
            hist_id, user_id, lat, lng, accuracy, speed, now
        )

        # Geofence + active trip monitoring (async, non-blocking)
        from app.services.parental_service import check_geofences, check_active_trip, check_battery
        asyncio.create_task(check_geofences(user_id, lat, lng))
        asyncio.create_task(check_active_trip(user_id, lat, lng, speed))
        if battery is not None and battery >= 0:
            asyncio.create_task(check_battery(user_id, battery))

        # Real-time WebSocket broadcast to all authorized receivers (Guardians & Friends)
        asyncio.create_task(self._broadcast_to_receivers(user_id, lat, lng, battery, speed, accuracy, now))

    async def _broadcast_to_receivers(self, user_id: str, lat: float, lng: float, battery: int, speed: float, accuracy: float, timestamp: datetime):
        try:
            from app.services.realtime_service import realtime_service
            receivers = await self.get_authorized_receivers(user_id)
            if not receivers:
                return

            user_doc = await fetch_one("SELECT name, username, profile_picture_url FROM users WHERE firebase_uid = $1 OR id = $1", user_id)
            name = (user_doc.get("name") or user_doc.get("username") or "User") if user_doc else "User"
            profile_pic = user_doc.get("profile_picture_url", "") if user_doc else ""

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

    async def get_authorized_receivers(self, owner_id: str):
        """Returns a list of user_ids that are authorized to receive owner_id's location."""
        authorized = []

        # 1. Guardians
        guardians = await fetch_all("SELECT guardian_id FROM guardians WHERE child_id = $1", owner_id)
        for g in guardians:
            authorized.append(g["guardian_id"])

        # Also check connections table for parent connections
        parent_conns = await fetch_all(
            "SELECT user_id_1, user_id_2 FROM connections WHERE (user_id_1 = $1 OR user_id_2 = $1) AND connection_type = 'parent'",
            owner_id
        )
        for c in parent_conns:
            other = c["user_id_2"] if c["user_id_1"] == owner_id else c["user_id_1"]
            authorized.append(other)

        # 2. Friends explicitly allowed
        permission = await fetch_one("SELECT shared_with FROM location_permissions WHERE owner_id = $1 AND enabled = true", owner_id)
        if permission and permission.get("shared_with"):
            shared = permission["shared_with"]
            if isinstance(shared, str):
                try:
                    shared = json.loads(shared)
                except Exception:
                    shared = []
            authorized.extend(shared)

        return list(set(authorized))

    async def get_allowed_locations(self, requester_id: str):
        """Returns live locations of users who have authorized requester_id."""
        # 1. Get children where requester_id is guardian
        guardians = await fetch_all("SELECT child_id FROM guardians WHERE guardian_id = $1", requester_id)
        allowed_targets = [g["child_id"] for g in guardians]

        # Also check connections table for parent connections
        parent_conns = await fetch_all(
            "SELECT user_id_1, user_id_2 FROM connections WHERE (user_id_1 = $1 OR user_id_2 = $1) AND connection_type = 'parent'",
            requester_id
        )
        for c in parent_conns:
            other = c["user_id_2"] if c["user_id_1"] == requester_id else c["user_id_1"]
            allowed_targets.append(other)

        # 2. Get friends who explicitly shared with requester_id
        permissions = await fetch_all("SELECT owner_id, shared_with FROM location_permissions WHERE enabled = true")
        for p in permissions:
            shared = p.get("shared_with")
            if isinstance(shared, str):
                try:
                    shared = json.loads(shared)
                except Exception:
                    shared = []
            if requester_id in shared:
                allowed_targets.append(p["owner_id"])

        allowed_targets = list(set(allowed_targets))

        locations = []
        if allowed_targets:
            rows = await fetch_all("SELECT * FROM live_locations WHERE user_id = ANY($1::text[])", allowed_targets)
            for loc in rows:
                loc["_id"] = loc["id"]

                # Attach user details
                u = await fetch_one("SELECT name, username, profile_picture_url FROM users WHERE firebase_uid = $1 OR id = $1", loc["user_id"])
                if u:
                    loc["name"] = u.get("name") or u.get("username") or ""
                    loc["username"] = u.get("username") or u.get("name") or ""
                    loc["profile_picture_url"] = u.get("profile_picture_url") or ""

                is_expired = False
                if loc.get("expires_at") and isinstance(loc["expires_at"], datetime):
                    is_expired = loc["expires_at"] < datetime.utcnow()

                loc["is_live"] = not is_expired
                locations.append(loc)

        return locations

    async def save_route_history(self, user_id: str, route_points: list):
        for point in route_points:
            hist_id = generate_id()
            ts = point.get("timestamp") or datetime.utcnow()
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except Exception:
                    ts = datetime.utcnow()

            await execute(
                """INSERT INTO location_history (id, user_id, latitude, longitude, accuracy, speed, timestamp)
                   VALUES ($1, $2, $3, $4, $5, $6, $7)""",
                hist_id, user_id, point.get("latitude"), point.get("longitude"), point.get("accuracy"), point.get("speed"), ts
            )

    def _smooth_location_points(self, raw_entries: list) -> list:
        """Filters stationary jitter, GPS spikes, and inaccurate noise to produce clean route lines."""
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
            acc = entry.get("accuracy")
            if lat is None or lng is None:
                continue

            # 1. Filter out poor GPS accuracy fixes (> 40m)
            if acc is not None and acc > 40.0:
                continue

            if last_kept is None:
                filtered.append(entry)
                last_kept = entry
                continue

            dist = _calc_dist(last_kept["latitude"], last_kept["longitude"], lat, lng)

            # 2. Filter stationary jitter (< 12 meters)
            if dist < 12.0:
                continue

            # 3. Filter unrealistic speed spikes (> 160 km/h)
            dt1 = last_kept.get("timestamp")
            dt2 = entry.get("timestamp")
            if dt1 and dt2 and isinstance(dt1, datetime) and isinstance(dt2, datetime):
                sec = abs((dt2 - dt1).total_seconds())
                if sec > 0 and (dist / sec) > 45:  # > 160 km/h
                    continue

            filtered.append(entry)
            last_kept = entry

        # Format output points
        result = []
        for p in filtered:
            result.append({
                "latitude": p.get("latitude"),
                "longitude": p.get("longitude"),
                "accuracy": p.get("accuracy"),
                "speed": p.get("speed"),
                "timestamp": p["timestamp"].isoformat() if isinstance(p.get("timestamp"), datetime) else p.get("timestamp")
            })
        return result

    async def get_route_history(self, target_user_id: str, requester_id: str, date_str: str = None):
        """Get location history points for a specific date (YYYY-MM-DD) or all available if none provided."""
        # Resolve user IDs to match Firebase UID / Postgres ID
        target_u = await fetch_one("SELECT * FROM users WHERE firebase_uid = $1 OR id = $1", target_user_id)
        actual_target_uid = target_u.get("firebase_uid", target_user_id) if target_u else target_user_id

        # Allow if requester is self or guardian or connected parent/friend
        if actual_target_uid != requester_id and target_user_id != requester_id:
            is_authorized = False
            guardian_link = await fetch_one(
                "SELECT * FROM guardians WHERE (child_id = $1 AND guardian_id = $2) OR (child_id = $3 AND guardian_id = $2) OR (child_id = $2 AND guardian_id = $1) OR (child_id = $2 AND guardian_id = $3)",
                actual_target_uid, requester_id, target_user_id
            )
            if guardian_link:
                is_authorized = True
            else:
                conn = await fetch_one(
                    """SELECT * FROM connections WHERE
                       (user_id_1 = $1 AND user_id_2 = $2) OR (user_id_1 = $2 AND user_id_2 = $1) OR
                       (user_id_1 = $3 AND user_id_2 = $2) OR (user_id_1 = $2 AND user_id_2 = $3)""",
                    actual_target_uid, requester_id, target_user_id
                )
                if conn:
                    is_authorized = True

            if not is_authorized:
                perm = await fetch_one(
                    "SELECT shared_with FROM location_permissions WHERE owner_id = ANY($1::text[]) AND enabled = true",
                    [actual_target_uid, target_user_id]
                )
                if perm and perm.get("shared_with"):
                    shared = perm["shared_with"]
                    if isinstance(shared, str):
                        try:
                            shared = json.loads(shared)
                        except Exception:
                            shared = []
                    if requester_id in shared:
                        is_authorized = True

            if not is_authorized:
                raise ValueError("Unauthorized to view history")

        user_ids = list(set([target_user_id, actual_target_uid]))

        if date_str:
            try:
                base_dt = datetime.strptime(date_str, "%Y-%m-%d")
                # Add timezone buffer (-12h to +36h) to safely cover local day in all timezones
                start_date = base_dt - timedelta(hours=12)
                end_date = base_dt + timedelta(days=1, hours=12)
                rows = await fetch_all(
                    "SELECT * FROM location_history WHERE user_id = ANY($1::text[]) AND timestamp >= $2 AND timestamp < $3 ORDER BY timestamp ASC",
                    user_ids, start_date, end_date
                )
            except ValueError:
                raise ValueError("Invalid date format. Use YYYY-MM-DD.")
        else:
            seven_days_ago = datetime.utcnow() - timedelta(days=7)
            rows = await fetch_all(
                "SELECT * FROM location_history WHERE user_id = ANY($1::text[]) AND timestamp >= $2 ORDER BY timestamp ASC",
                user_ids, seven_days_ago
            )

        points = self._smooth_location_points(rows)

        return {
            "user_id": target_user_id,
            "date": date_str,
            "points": points
        }


location_service = LocationService()
