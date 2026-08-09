import logging
from datetime import datetime
from bson import ObjectId
from app.database import get_database
import secrets
import string

logger = logging.getLogger(__name__)

class SocialService:
    async def get_user_by_phone(self, phone: str):
        db = get_database()
        return await db.users.find_one({"phone_number": phone})

    async def get_user_by_id(self, user_id: str):
        db = get_database()
        try:
            return await db.users.find_one({"_id": ObjectId(user_id) if len(user_id) == 24 else user_id})
        except:
            return await db.users.find_one({"firebase_uid": user_id})

    # Friend System
    async def send_friend_request(self, user_id: str, friend_phone: str):
        db = get_database()
        friend = await self.get_user_by_phone(friend_phone)
        if not friend:
            raise ValueError("User with this phone number not found")
        
        friend_id = str(friend.get("_id", friend.get("firebase_uid")))
        if user_id == friend_id:
            raise ValueError("Cannot send friend request to yourself")

        existing = await db.friends.find_one({
            "$or": [
                {"user_id": user_id, "friend_id": friend_id},
                {"user_id": friend_id, "friend_id": user_id}
            ]
        })
        if existing:
            raise ValueError(f"Friend request already exists with status: {existing['status']}")

        req = {
            "user_id": user_id,
            "friend_id": friend_id,
            "status": "pending",
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow()
        }
        res = await db.friends.insert_one(req)
        return {"id": str(res.inserted_id), "status": "pending"}

    async def respond_friend_request(self, request_id: str, user_id: str, action: str):
        db = get_database()
        req = await db.friends.find_one({"_id": ObjectId(request_id)})
        if not req:
            raise ValueError("Friend request not found")
        
        # Verify the user is the recipient (friend_id)
        if req["friend_id"] != user_id:
            raise ValueError("Unauthorized to respond to this request")

        valid_actions = ["accept", "reject", "block"]
        if action not in valid_actions:
            raise ValueError("Invalid action")

        status = "accepted" if action == "accept" else action
        
        await db.friends.update_one(
            {"_id": ObjectId(request_id)},
            {"$set": {"status": status, "updated_at": datetime.utcnow()}}
        )
        return {"status": status}

    async def get_friends(self, user_id: str):
        db = get_database()
        cursor = db.friends.find({
            "$or": [
                {"user_id": user_id},
                {"friend_id": user_id}
            ],
            "status": "accepted"
        })
        friends = []
        async for f in cursor:
            other_id = f["friend_id"] if f["user_id"] == user_id else f["user_id"]
            other_user = await self.get_user_by_id(other_id)
            if other_user:
                friends.append({
                    "friend_id": other_id,
                    "name": other_user.get("name", "Unknown"),
                    "phone_number": other_user.get("phone_number"),
                    "email": other_user.get("email"),
                    "request_id": str(f["_id"])
                })
        return friends

    async def remove_friend(self, request_id: str, user_id: str):
        db = get_database()
        req = await db.friends.find_one({"_id": ObjectId(request_id)})
        if not req or (req["user_id"] != user_id and req["friend_id"] != user_id):
            raise ValueError("Invalid request")
        await db.friends.delete_one({"_id": ObjectId(request_id)})
        return {"status": "removed"}

    # Guardian Mode
    async def generate_guardian_code(self, guardian_id: str):
        db = get_database()
        code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
        # Store temporary code
        await db.guardian_codes.insert_one({
            "guardian_id": guardian_id,
            "code": code,
            "created_at": datetime.utcnow(),
            "expires_at": datetime.utcnow() # TODO: add actual ttl in DB
        })
        return {"code": code}

    async def link_guardian(self, child_id: str, code: str, relationship: str):
        db = get_database()
        code_entry = await db.guardian_codes.find_one({"code": code.upper()})
        if not code_entry:
            raise ValueError("Invalid or expired Guardian code")
        
        guardian_id = code_entry["guardian_id"]
        if guardian_id == child_id:
            raise ValueError("Cannot be your own guardian")

        # Check existing
        existing = await db.guardians.find_one({"child_id": child_id, "guardian_id": guardian_id})
        if existing:
            raise ValueError("Guardian is already linked")

        link = {
            "child_id": child_id,
            "guardian_id": guardian_id,
            "guardian_code": code.upper(),
            "relationship_type": relationship,
            "permissions": ["location", "battery", "network", "status", "history", "alerts"],
            "created_at": datetime.utcnow()
        }
        await db.guardians.insert_one(link)
        await db.guardian_codes.delete_one({"_id": code_entry["_id"]})
        
        guardian_user = await self.get_user_by_id(guardian_id)
        return {
            "status": "linked",
            "guardian_name": guardian_user.get("name") if guardian_user else "Guardian",
            "relationship": relationship
        }

    async def get_guardians(self, user_id: str):
        db = get_database()
        cursor = db.guardians.find({
            "$or": [{"guardian_id": user_id}, {"child_id": user_id}]
        })
        results = []
        async for g in cursor:
            other_id = g["guardian_id"] if g["child_id"] == user_id else g["child_id"]
            other_user = await self.get_user_by_id(other_id)
            if other_user:
                results.append({
                    "user_id": other_id,
                    "name": other_user.get("name"),
                    "relationship": g["relationship_type"],
                    "permissions": g["permissions"],
                    "is_guardian": g["guardian_id"] == other_id
                })
        return results

social_service = SocialService()
