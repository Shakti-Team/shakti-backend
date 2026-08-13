import logging
import json
import math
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

        # Geofence breach check
        geofences = await fetch_all("SELECT * FROM geofences WHERE child_user_id = $1 LIMIT 10", user_id)
        for g in geofences:
            def haversine(lat1, lon1, lat2, lon2):
                R = 6371000  # radius of Earth in meters
                phi1, phi2 = math.radians(lat1), math.radians(lat2)
                dphi = math.radians(lat2 - lat1)
                dlambda = math.radians(lon2 - lon1)
                a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
                return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

            dist = haversine(lat, lng, g["latitude"], g["longitude"])
            is_inside = dist <= g.get("radius_meters", 100.0)

            if not is_inside:
                pass

    async def get_authorized_receivers(self, owner_id: str):
        """Returns a list of user_ids that are authorized to receive owner_id's location."""
        authorized = []

        # 1. Guardians
        guardians = await fetch_all("SELECT guardian_id FROM guardians WHERE child_id = $1", owner_id)
        for g in guardians:
            authorized.append(g["guardian_id"])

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

    async def get_route_history(self, target_user_id: str, requester_id: str, date_str: str = None):
        """Get location history points for a specific date (YYYY-MM-DD) or all available if none provided."""
        # Allow if requester is self or guardian
        if target_user_id != requester_id:
            guardian_link = await fetch_one("SELECT * FROM guardians WHERE child_id = $1 AND guardian_id = $2", target_user_id, requester_id)
            if not guardian_link:
                raise ValueError("Unauthorized to view history")

        if date_str:
            try:
                start_date = datetime.strptime(date_str, "%Y-%m-%d")
                end_date = start_date + timedelta(days=1)
                rows = await fetch_all(
                    "SELECT * FROM location_history WHERE user_id = $1 AND timestamp >= $2 AND timestamp < $3 ORDER BY timestamp ASC",
                    target_user_id, start_date, end_date
                )
            except ValueError:
                raise ValueError("Invalid date format. Use YYYY-MM-DD.")
        else:
            seven_days_ago = datetime.utcnow() - timedelta(days=7)
            rows = await fetch_all(
                "SELECT * FROM location_history WHERE user_id = $1 AND timestamp >= $2 ORDER BY timestamp ASC",
                target_user_id, seven_days_ago
            )

        points = []
        for entry in rows:
            points.append({
                "latitude": entry.get("latitude"),
                "longitude": entry.get("longitude"),
                "accuracy": entry.get("accuracy"),
                "speed": entry.get("speed"),
                "timestamp": entry["timestamp"].isoformat() if isinstance(entry.get("timestamp"), datetime) else entry.get("timestamp")
            })

        return {
            "user_id": target_user_id,
            "date": date_str,
            "points": points
        }


location_service = LocationService()
