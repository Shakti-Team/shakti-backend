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
        
        # Save to location history (TTL index will clean this up after 7 days)
        await db.location_history.insert_one({
            "user_id": user_id,
            "latitude": lat,
            "longitude": lng,
            "accuracy": accuracy,
            "speed": speed,
            "timestamp": now
        })
        
        # Geofence + active trip monitoring (async, non-blocking)
        import asyncio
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
            
            db = get_database()
            user_doc = await db.users.find_one({"firebase_uid": user_id})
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
        db = get_database()
        authorized = []
        
        # 1. Guardians
        guardians = await db.guardians.find({"child_id": owner_id}).to_list(None)
        for g in guardians:
            authorized.append(g["guardian_id"])

        # Also check connections collection for parent connections
        parent_conns = await db.connections.find({
            "$or": [
                {"user_id_1": owner_id, "connection_type": "parent"},
                {"user_id_2": owner_id, "connection_type": "parent"},
            ]
        }).to_list(None)
        for c in parent_conns:
            other = c["user_id_2"] if c["user_id_1"] == owner_id else c["user_id_1"]
            authorized.append(other)
            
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

        # Also check connections collection for parent connections
        parent_conns = await db.connections.find({
            "$or": [
                {"user_id_1": requester_id, "connection_type": "parent"},
                {"user_id_2": requester_id, "connection_type": "parent"},
            ]
        }).to_list(None)
        for c in parent_conns:
            other = c["user_id_2"] if c["user_id_1"] == requester_id else c["user_id_1"]
            allowed_targets.append(other)
        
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
                
                # Attach user details
                u = await db.users.find_one({"firebase_uid": loc["user_id"]})
                if u:
                    loc["name"] = u.get("name") or u.get("username") or ""
                    loc["username"] = u.get("username") or u.get("name") or ""
                    loc["profile_picture_url"] = u.get("profile_picture_url") or ""
                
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
            
    def _smooth_location_points(self, raw_entries: list) -> list:
        """Filters stationary jitter, GPS spikes, and inaccurate noise to produce clean route lines."""
        import math
        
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
                if sec > 0 and (dist / sec) > 45: # > 160 km/h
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
        db = get_database()
        from bson import ObjectId

        # Resolve user IDs to match Firebase UID / Mongo ID
        target_u = await db.users.find_one({
            "$or": [
                {"firebase_uid": target_user_id},
                {"_id": ObjectId(target_user_id) if ObjectId.is_valid(target_user_id) else None}
            ]
        })
        actual_target_uid = target_u.get("firebase_uid", target_user_id) if target_u else target_user_id

        # Allow if requester is self or guardian or connected parent/friend
        if actual_target_uid != requester_id and target_user_id != requester_id:
            is_authorized = False
            guardian_link = await db.guardians.find_one({
                "$or": [
                    {"child_id": actual_target_uid, "guardian_id": requester_id},
                    {"child_id": target_user_id, "guardian_id": requester_id},
                    {"child_id": requester_id, "guardian_id": actual_target_uid},
                    {"child_id": requester_id, "guardian_id": target_user_id}
                ]
            })
            if guardian_link:
                is_authorized = True
            else:
                conn = await db.connections.find_one({
                    "$or": [
                        {"user_id_1": actual_target_uid, "user_id_2": requester_id},
                        {"user_id_1": requester_id, "user_id_2": actual_target_uid},
                        {"user_id_1": target_user_id, "user_id_2": requester_id},
                        {"user_id_1": requester_id, "user_id_2": target_user_id}
                    ]
                })
                if conn:
                    is_authorized = True
            if not is_authorized:
                # Also check location_permissions
                perm = await db.location_permissions.find_one({
                    "owner_id": {"$in": [actual_target_uid, target_user_id]},
                    "shared_with": requester_id,
                    "enabled": True
                })
                if perm:
                    is_authorized = True
            if not is_authorized:
                raise ValueError("Unauthorized to view history")
                
        user_ids = list(set([target_user_id, actual_target_uid]))
        query = {"user_id": {"$in": user_ids}}
        
        if date_str:
            try:
                base_dt = datetime.strptime(date_str, "%Y-%m-%d")
                # Add timezone buffer (-12h to +36h) to safely cover local day in all timezones
                start_date = base_dt - timedelta(hours=12)
                end_date = base_dt + timedelta(days=1, hours=12)
                query["timestamp"] = {"$gte": start_date, "$lt": end_date}
            except ValueError:
                raise ValueError("Invalid date format. Use YYYY-MM-DD.")
        else:
            # Default to last 7 days
            seven_days_ago = datetime.utcnow() - timedelta(days=7)
            query["timestamp"] = {"$gte": seven_days_ago}
            
        cursor = db.location_history.find(query).sort("timestamp", 1)
        
        raw_entries = []
        async for entry in cursor:
            raw_entries.append(entry)
            
        points = self._smooth_location_points(raw_entries)
            
        return {
            "user_id": target_user_id,
            "date": date_str,
            "points": points
        }

location_service = LocationService()
