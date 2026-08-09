import logging
import json
from datetime import datetime, timedelta
from app.database import get_database
# For a real implementation, use cryptography.fernet for AES encryption.
# from cryptography.fernet import Fernet
import base64

logger = logging.getLogger(__name__)

# Dummy encryption key for prototype - DO NOT USE IN PROD
SECRET_KEY = b"shakti-super-secret-key-12345678"

class LocationService:
    def _encrypt(self, data: str) -> str:
        # Placeholder for AES encryption.
        return base64.b64encode(data.encode()).decode()
        
    def _decrypt(self, data: str) -> str:
        # Placeholder for AES decryption.
        return base64.b64decode(data.encode()).decode()

    async def update_live_location(self, user_id: str, lat: float, lng: float, battery: int, expires_in_minutes: int = 60):
        db = get_database()
        expires_at = datetime.utcnow() + timedelta(minutes=expires_in_minutes)
        
        # Upsert live location
        await db.live_locations.update_one(
            {"user_id": user_id},
            {"$set": {
                "latitude": lat,
                "longitude": lng,
                "battery": battery,
                "timestamp": datetime.utcnow(),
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


    async def get_allowed_locations(self, user_id: str):
        db = get_database()
        
        # Get connections
        connections_cursor = db.connections.find({
            "$or": [{"user_id_1": user_id}, {"user_id_2": user_id}]
        })
        
        allowed_ids = []
        async for c in connections_cursor:
            other_id = c["user_id_2"] if c["user_id_1"] == user_id else c["user_id_1"]
            allowed_ids.append(other_id)
            
        # Get guardians
        guardians_cursor = db.guardians.find({
            "$or": [{"guardian_id": user_id}, {"child_id": user_id}]
        })
        async for g in guardians_cursor:
            other_id = g["child_id"] if g["guardian_id"] == user_id else g["guardian_id"]
            if other_id not in allowed_ids:
                allowed_ids.append(other_id)
            
        # Fetch all known locations (even if expired) to act as "Last Known Location"
        locations = []
        if allowed_ids:
            cursor = db.live_locations.find({
                "user_id": {"$in": allowed_ids}
            })
            async for loc in cursor:
                loc["_id"] = str(loc["_id"])
                
                # Determine if it's currently live or if it's an offline last known location
                is_expired = False
                if "expires_at" in loc and isinstance(loc["expires_at"], datetime):
                    is_expired = loc["expires_at"] < datetime.utcnow()
                    
                loc["is_live"] = not is_expired
                # We identify if they are guardian or friend on the client side
                locations.append(loc)
                
        return locations

    async def save_route_history(self, user_id: str, route_points: list):
        db = get_database()
        data = json.dumps(route_points)
        encrypted = self._encrypt(data)
        
        await db.location_history.insert_one({
            "user_id": user_id,
            "encrypted_data": encrypted,
            "timestamp": datetime.utcnow()
        })
        
    async def get_route_history(self, target_user_id: str, requester_id: str):
        # Allow if requester is self or guardian
        if target_user_id != requester_id:
            db = get_database()
            guardian_link = await db.guardians.find_one({"child_id": target_user_id, "guardian_id": requester_id})
            if not guardian_link:
                raise ValueError("Unauthorized to view history")
                
        db = get_database()
        # Fetch last 7 days
        seven_days_ago = datetime.utcnow() - timedelta(days=7)
        cursor = db.location_history.find({
            "user_id": target_user_id,
            "timestamp": {"$gte": seven_days_ago}
        }).sort("timestamp", 1)
        
        history = []
        async for entry in cursor:
            try:
                decrypted = self._decrypt(entry["encrypted_data"])
                points = json.loads(decrypted)
                history.append({
                    "timestamp": entry["timestamp"].isoformat(),
                    "points": points
                })
            except Exception as e:
                logger.error(f"Failed to decrypt history: {e}")
                
        return history

location_service = LocationService()
