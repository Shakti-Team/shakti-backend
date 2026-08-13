import logging
import json
import secrets
import string
from datetime import datetime
from app.database import fetch_one, fetch_all, execute, generate_id

logger = logging.getLogger(__name__)


class SocialService:
    async def get_user_by_phone(self, phone: str):
        return await fetch_one("SELECT * FROM users WHERE phone_number = $1", phone)

    async def get_user_by_id(self, user_id: str):
        user = await fetch_one("SELECT * FROM users WHERE id = $1 OR firebase_uid = $1", user_id)
        if not user:
            user = await fetch_one("SELECT * FROM users WHERE username = $1", user_id)
        return user

    # Friend System
    async def send_friend_request(self, user_id: str, friend_phone: str):
        friend = await self.get_user_by_phone(friend_phone)
        if not friend:
            raise ValueError("User with this phone number not found")

        friend_id = friend.get("id") or friend.get("firebase_uid")
        if user_id == friend_id:
            raise ValueError("Cannot send friend request to yourself")

        existing = await fetch_one(
            "SELECT * FROM friends WHERE (user_id = $1 AND friend_id = $2) OR (user_id = $2 AND friend_id = $1)",
            user_id, friend_id
        )
        if existing:
            raise ValueError(f"Friend request already exists with status: {existing['status']}")

        req_id = generate_id()
        now = datetime.utcnow()
        await execute(
            "INSERT INTO friends (id, user_id, friend_id, status, created_at, updated_at) VALUES ($1, $2, $3, $4, $5, $6)",
            req_id, user_id, friend_id, "pending", now, now
        )
        return {"id": req_id, "status": "pending"}

    async def respond_friend_request(self, request_id: str, user_id: str, action: str):
        req = await fetch_one("SELECT * FROM friends WHERE id = $1", request_id)
        if not req:
            raise ValueError("Friend request not found")

        # Verify the user is the recipient (friend_id)
        if req["friend_id"] != user_id:
            raise ValueError("Unauthorized to respond to this request")

        valid_actions = ["accept", "reject", "block"]
        if action not in valid_actions:
            raise ValueError("Invalid action")

        status = "accepted" if action == "accept" else action

        await execute(
            "UPDATE friends SET status = $1, updated_at = $2 WHERE id = $3",
            status, datetime.utcnow(), request_id
        )
        return {"status": status}

    async def get_friends(self, user_id: str):
        rows = await fetch_all(
            "SELECT * FROM friends WHERE (user_id = $1 OR friend_id = $1) AND status = 'accepted'",
            user_id
        )
        friends = []
        for f in rows:
            other_id = f["friend_id"] if f["user_id"] == user_id else f["user_id"]
            other_user = await self.get_user_by_id(other_id)
            if other_user:
                friends.append({
                    "friend_id": other_id,
                    "name": other_user.get("name", "Unknown"),
                    "phone_number": other_user.get("phone_number"),
                    "email": other_user.get("email"),
                    "request_id": f["id"]
                })
        return friends

    async def remove_friend(self, request_id: str, user_id: str):
        req = await fetch_one("SELECT * FROM friends WHERE id = $1", request_id)
        if not req or (req["user_id"] != user_id and req["friend_id"] != user_id):
            raise ValueError("Invalid request")
        await execute("DELETE FROM friends WHERE id = $1", request_id)
        return {"status": "removed"}

    # Guardian Mode
    async def generate_guardian_code(self, guardian_id: str):
        code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
        code_id = generate_id()
        await execute(
            "INSERT INTO guardian_codes (id, guardian_id, code, created_at) VALUES ($1, $2, $3, $4)",
            code_id, guardian_id, code, datetime.utcnow()
        )
        return {"code": code}

    async def link_guardian(self, child_id: str, code: str, relationship: str):
        code_entry = await fetch_one("SELECT * FROM guardian_codes WHERE code = $1", code.upper())
        if not code_entry:
            raise ValueError("Invalid or expired Guardian code")

        guardian_id = code_entry["guardian_id"]
        if guardian_id == child_id:
            raise ValueError("Cannot be your own guardian")

        existing = await fetch_one(
            "SELECT * FROM guardians WHERE child_id = $1 AND guardian_id = $2",
            child_id, guardian_id
        )
        if existing:
            raise ValueError("Guardian is already linked")

        permissions_list = ["location", "battery", "network", "status", "history", "alerts"]
        link_id = generate_id()
        await execute(
            """INSERT INTO guardians (id, child_id, guardian_id, guardian_code, relationship_type, permissions, created_at)
               VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7)""",
            link_id, child_id, guardian_id, code.upper(), relationship, json.dumps(permissions_list), datetime.utcnow()
        )
        await execute("DELETE FROM guardian_codes WHERE id = $1", code_entry["id"])

        guardian_user = await self.get_user_by_id(guardian_id)
        return {
            "status": "linked",
            "guardian_name": guardian_user.get("name") if guardian_user else "Guardian",
            "relationship": relationship
        }

    async def get_guardians(self, user_id: str):
        rows = await fetch_all(
            "SELECT * FROM guardians WHERE guardian_id = $1 OR child_id = $1",
            user_id
        )
        results = []
        for g in rows:
            other_id = g["guardian_id"] if g["child_id"] == user_id else g["child_id"]
            other_user = await self.get_user_by_id(other_id)
            permissions = g["permissions"]
            if isinstance(permissions, str):
                try:
                    permissions = json.loads(permissions)
                except Exception:
                    permissions = []
            if other_user:
                results.append({
                    "user_id": other_id,
                    "name": other_user.get("name"),
                    "relationship": g["relationship_type"],
                    "permissions": permissions,
                    "is_guardian": g["guardian_id"] == other_id
                })
        return results


social_service = SocialService()
