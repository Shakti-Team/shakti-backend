import logging
from datetime import datetime, timedelta
from app.database import get_database

logger = logging.getLogger(__name__)

class LocationService:

    async def update_live_location(self, user_id: str, lat: float, lng: float, battery: int, expires_in_minutes: int = 60, speed: float = None, accuracy: float = None):
        db = get_database()
        expires_at = datetime.utcnow() + timedelta(minutes=expires_in_minutes)
        now = datetime.utcnow()

        # Upsert live location
        await db.live_locations.update_one(
            {"user_id": user_id},
            {"$set": {
                "latitude": lat,
                "longitude": lng,
                "battery": battery,
                "speed": speed,
                "accuracy": accuracy,
                "timestamp": now,
                "expires_at": expires_at
            }},
            upsert=True
        )

        # Invoke safety service monitoring pipeline (vehicle detection, geofence state buffer, battery reporting)
        try:
            from app.services.safety_service import safety_service
            await safety_service.process_location_update_telemetry(
                child_id=user_id,
                lat=lat,
                lng=lng,
                battery=battery,
                timestamp=datetime.utcnow()
            )
        except Exception as e:
            logger.error(f"Error executing safety telemetry pipeline for {user_id}: {e}", exc_info=True)

        # Save to location history (TTL index will clean this up after 7 days)
        await db.location_history.insert_one({
            "user_id": user_id,
            "latitude": lat,
            "longitude": lng,
            "accuracy": accuracy,
            "speed": speed,
            "timestamp": now
        })

        # Geofence breach check
        geofences = await db.geofences.find({"child_user_id": user_id}).to_list(length=10)
        for g in geofences:
            import math
            def haversine(lat1, lon1, lat2, lon2):
                R = 6371000 # radius of Earth in meters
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
        db = get_database()
        authorized = []

        # 1. Guardians
        guardians = await db.guardians.find({"child_id": owner_id}).to_list(None)
        for g in guardians:
            authorized.append(g["guardian_id"])

        # 2. Friends explicitly allowed
        permission = await db.location_permissions.find_one({"owner_id": owner_id, "enabled": True})
        if permission and "shared_with" in permission:
            authorized.extend(permission["shared_with"])

        return list(set(authorized))

    async def get_allowed_locations(self, requester_id: str):
        """Returns live locations of users who have authorized requester_id."""
        db = get_database()

        # 1. Get children where requester_id is guardian
        guardians = await db.guardians.find({"guardian_id": requester_id}).to_list(None)
        allowed_targets = [g["child_id"] for g in guardians]

        # 2. Get friends who explicitly shared with requester_id
        permissions = await db.location_permissions.find({
            "shared_with": requester_id,
            "enabled": True
        }).to_list(None)

        for p in permissions:
            allowed_targets.append(p["owner_id"])

        allowed_targets = list(set(allowed_targets))

        locations = []
        if allowed_targets:
            cursor = db.live_locations.find({
                "user_id": {"$in": allowed_targets}
            })
            async for loc in cursor:
                loc["_id"] = str(loc["_id"])

                is_expired = False
                if "expires_at" in loc and isinstance(loc["expires_at"], datetime):
                    is_expired = loc["expires_at"] < datetime.utcnow()

                loc["is_live"] = not is_expired
                locations.append(loc)

        return locations

    async def save_route_history(self, user_id: str, route_points: list):
        db = get_database()

        docs = []
        for point in route_points:
            docs.append({
                "user_id": user_id,
                "latitude": point.get("latitude"),
                "longitude": point.get("longitude"),
                "accuracy": point.get("accuracy"),
                "speed": point.get("speed"),
                "timestamp": point.get("timestamp") or datetime.utcnow()
            })

        if docs:
            await db.location_history.insert_many(docs)

    async def get_route_history(self, target_user_id: str, requester_id: str, date_str: str = None):
        """Get location history points for a specific date (YYYY-MM-DD) or all available if none provided."""
        # Allow if requester is self or guardian
        if target_user_id != requester_id:
            db = get_database()
            guardian_link = await db.guardians.find_one({"child_id": target_user_id, "guardian_id": requester_id})
            if not guardian_link:
                raise ValueError("Unauthorized to view history")

        db = get_database()

        query = {"user_id": target_user_id}

        if date_str:
            try:
                start_date = datetime.strptime(date_str, "%Y-%m-%d")
                end_date = start_date + timedelta(days=1)
                query["timestamp"] = {"$gte": start_date, "$lt": end_date}
            except ValueError:
                raise ValueError("Invalid date format. Use YYYY-MM-DD.")
        else:
            # Default to last 7 days
            seven_days_ago = datetime.utcnow() - timedelta(days=7)
            query["timestamp"] = {"$gte": seven_days_ago}

        cursor = db.location_history.find(query).sort("timestamp", 1)

        points = []
        async for entry in cursor:
            points.append({
                "latitude": entry.get("latitude"),
                "longitude": entry.get("longitude"),
                "accuracy": entry.get("accuracy"),
                "speed": entry.get("speed"),
                "timestamp": entry["timestamp"].isoformat() if isinstance(entry.get("timestamp"), datetime) else entry.get("timestamp")
            })

        # Structure it properly
        return {
            "user_id": target_user_id,
            "date": date_str,
            "points": points
        }

location_service = LocationService()
