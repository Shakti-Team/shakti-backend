import base64
import json
import random
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from app.database import get_database, fetch_one, fetch_all, execute, generate_id

router = APIRouter(prefix="/api/users", tags=["Users"])


class ProfileCompleteRequest(BaseModel):
    first_name: str
    last_name: str
    gender: str
    username_suffix: str


# Mock Auth Dependency
def get_current_user_id(authorization: str = Header(None), x_user_id: str = Header(None)):
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
        try:
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
            if "user_id" in payload:
                return payload["user_id"]
            if "uid" in payload:
                return payload["uid"]
        except Exception:
            pass

    if x_user_id:
        return x_user_id

    return "current_user_id"


async def generate_unique_username(first_name: str, last_name: str) -> str:
    base = f"{first_name.lower().strip()}_{last_name.lower().strip()}"
    base = "".join(e for e in base if e.isalnum() or e == "_")

    for _ in range(5):
        num = random.randint(1000, 9999)
        username = f"{base}_{num}"
        existing = await fetch_one("SELECT * FROM users WHERE username = $1", username)
        if not existing:
            return username

    num = random.randint(100000, 999999)
    return f"{base}_{num}"


@router.post("/complete-profile")
async def complete_profile(req: ProfileCompleteRequest, user_id: str = Depends(get_current_user_id)):
    if get_database() is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    user = await fetch_one("SELECT * FROM users WHERE firebase_uid = $1 OR id = $1", user_id)

    if not user:
        new_id = generate_id()
        await execute(
            "INSERT INTO users (id, firebase_uid, is_profile_complete) VALUES ($1, $2, FALSE)",
            new_id, user_id
        )
        user = {"id": new_id, "firebase_uid": user_id, "is_profile_complete": False}

    if user.get("is_profile_complete"):
        return {"status": "success", "username": user.get("username"), "message": "Profile already complete"}

    base = f"{req.first_name.lower().strip()}_{req.last_name.lower().strip()}"
    base = "".join(e for e in base if e.isalnum() or e == "_")

    suffix = "".join(e for e in req.username_suffix if e.isalnum() or e == "_")
    if not suffix:
        suffix = str(random.randint(1000, 9999))

    username = f"{base}_{suffix}"

    existing_username = await fetch_one("SELECT * FROM users WHERE username = $1", username)
    if existing_username and str(existing_username.get("id")) != str(user.get("id")):
        raise HTTPException(status_code=400, detail="Username already taken. Please try a different suffix.")

    full_name = f"{req.first_name} {req.last_name}"
    await execute(
        """UPDATE users SET first_name = $1, last_name = $2, gender = $3, username = $4,
           is_profile_complete = TRUE, name = $5 WHERE id = $6""",
        req.first_name, req.last_name, req.gender, username, full_name, user["id"]
    )

    return {"status": "success", "username": username}


@router.get("/me")
async def get_my_profile(user_id: str = Depends(get_current_user_id), authorization: str = Header(None)):
    user = await fetch_one("SELECT * FROM users WHERE firebase_uid = $1 OR id = $1", user_id)
    if not user:
        new_id = generate_id()
        await execute(
            "INSERT INTO users (id, firebase_uid, is_profile_complete) VALUES ($1, $2, FALSE)",
            new_id, user_id
        )
        user = {"id": new_id, "firebase_uid": user_id, "is_profile_complete": False}

    picture = ""
    if authorization and authorization.startswith("Bearer "):
        try:
            token = authorization.split(" ")[1]
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
            picture = payload.get("picture", "")
            if picture and user.get("profile_picture_url") != picture:
                await execute("UPDATE users SET profile_picture_url = $1 WHERE id = $2", picture, user["id"])
        except Exception:
            pass

    contacts = user.get("emergency_contacts", [])
    if isinstance(contacts, str):
        try:
            contacts = json.loads(contacts)
        except Exception:
            contacts = []

    # Auto-generate parent_code if missing
    if not user.get("parent_code"):
        from app.services.parental_service import ensure_parent_code
        parent_code = await ensure_parent_code(user_id)
        user["parent_code"] = parent_code

    return {
        "is_profile_complete": user.get("is_profile_complete", False),
        "has_emergency_contacts": len(contacts) >= 2,
        "emergency_contacts": contacts,
        "username": user.get("username", "") or "",
        "name": user.get("name", "") or "",
        "profile_picture_url": user.get("profile_picture_url", "") or (picture if 'picture' in locals() else ""),
        "parent_code": user.get("parent_code", "") or "",
    }


@router.get("/search")
async def search_users(query: str, user_id: str = Depends(get_current_user_id)):
    if get_database() is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    pattern = f"%{query}%"
    users = await fetch_all(
        """SELECT * FROM users
           WHERE id != $1 AND (firebase_uid IS NULL OR firebase_uid != $1)
           AND (username ILIKE $2 OR name ILIKE $2)
           LIMIT 10""",
        user_id, pattern
    )

    result = []
    for u in users:
        result.append({
            "user_id": u.get("firebase_uid") or u.get("id"),
            "firebase_uid": u.get("firebase_uid", "") or "",
            "username": u.get("username", "") or "",
            "name": u.get("name", "") or "",
            "profile_picture_url": u.get("profile_picture_url", "") or "",
            "is_profile_complete": u.get("is_profile_complete", False)
        })

    return result


@router.get("/suggestions")
async def get_suggestions(user_id: str = Depends(get_current_user_id)):
    if get_database() is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    users = await fetch_all(
        """SELECT * FROM users
           WHERE id != $1 AND (firebase_uid IS NULL OR firebase_uid != $1)
           AND username IS NOT NULL AND username != ''
           AND is_profile_complete = TRUE
           ORDER BY RANDOM() LIMIT 5""",
        user_id
    )

    result = []
    for u in users:
        result.append({
            "user_id": u.get("firebase_uid") or u.get("id"),
            "firebase_uid": u.get("firebase_uid", "") or "",
            "username": u.get("username", "") or "",
            "name": u.get("name", "") or "",
            "profile_picture_url": u.get("profile_picture_url", "") or ""
        })

    return result


class EmergencyContactInput(BaseModel):
    name: str
    phone: str
    relation: str


class EmergencyContactsRequest(BaseModel):
    contacts: List[EmergencyContactInput]


@router.post("/emergency-contacts")
async def add_emergency_contacts(req: EmergencyContactsRequest, user_id: str = Depends(get_current_user_id)):
    if get_database() is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    user = await fetch_one("SELECT * FROM users WHERE firebase_uid = $1 OR id = $1", user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    contacts_data = [{"name": c.name, "phone": c.phone, "relation": c.relation} for c in req.contacts]

    await execute(
        "UPDATE users SET emergency_contacts = $1::jsonb WHERE id = $2",
        json.dumps(contacts_data), user["id"]
    )

    return {"status": "success", "message": f"{len(contacts_data)} emergency contacts saved"}
