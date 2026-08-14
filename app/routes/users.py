from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import List, Optional
import random
from app.database import get_database

router = APIRouter(prefix="/api/users", tags=["Users"])

class ProfileCompleteRequest(BaseModel):
    first_name: str
    last_name: str
    gender: str
    username_suffix: str

import base64
import json

# Mock Auth Dependency (replace with real one when auth is implemented)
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

async def generate_unique_username(db, first_name: str, last_name: str) -> str:
    base = f"{first_name.lower().strip()}_{last_name.lower().strip()}"
    base = "".join(e for e in base if e.isalnum() or e == "_")
    
    # Try just the base first with a small random number
    for _ in range(5):
        num = random.randint(1000, 9999)
        username = f"{base}_{num}"
        existing = await db["users"].find_one({"username": username})
        if not existing:
            return username
            
    # If still colliding, use a larger random string
    num = random.randint(100000, 999999)
    return f"{base}_{num}"

@router.post("/complete-profile")
async def complete_profile(req: ProfileCompleteRequest, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
        
    user = await db["users"].find_one({"firebase_uid": user_id})
    if not user:
        # If user not found by firebase_uid, try finding by string ID if mocked
        user = await db["users"].find_one({"_id": user_id})
        
    if not user:
        # Create a stub if doesn't exist to allow profile completion
        doc = {
            "firebase_uid": user_id,
            "is_profile_complete": False
        }
        res = await db["users"].insert_one(doc)
        user = {"_id": res.inserted_id, "is_profile_complete": False}
        
    if user.get("is_profile_complete"):
        return {"status": "success", "username": user.get("username"), "message": "Profile already complete"}
        
    base = f"{req.first_name.lower().strip()}_{req.last_name.lower().strip()}"
    base = "".join(e for e in base if e.isalnum() or e == "_")
    
    suffix = "".join(e for e in req.username_suffix if e.isalnum() or e == "_")
    if not suffix:
        suffix = str(random.randint(1000, 9999))
        
    username = f"{base}_{suffix}"
    
    # Check uniqueness
    existing_username = await db["users"].find_one({"username": username})
    if existing_username and str(existing_username.get("_id")) != str(user["_id"]):
        raise HTTPException(status_code=400, detail="Username already taken. Please try a different suffix.")

    update_data = {
        "first_name": req.first_name,
        "last_name": req.last_name,
        "gender": req.gender,
        "username": username,
        "is_profile_complete": True,
        "name": f"{req.first_name} {req.last_name}"
    }
    
    await db["users"].update_one(
        {"_id": user["_id"]},
        {"$set": update_data}
    )
    
    return {"status": "success", "username": username}

@router.get("/me")
async def get_my_profile(user_id: str = Depends(get_current_user_id), authorization: str = Header(None)):
    db = get_database()
    user = await db["users"].find_one({"firebase_uid": user_id})
    if not user:
        user = await db["users"].find_one({"_id": user_id})
    if not user:
        # Create a stub if doesn't exist to allow profile completion
        doc = {
            "firebase_uid": user_id,
            "is_profile_complete": False
        }
        res = await db["users"].insert_one(doc)
        user = {"_id": res.inserted_id, "is_profile_complete": False}
        
    # Attempt to extract picture from JWT and update DB
    if authorization and authorization.startswith("Bearer "):
        try:
            token = authorization.split(" ")[1]
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
            picture = payload.get("picture", "")
            if picture and user.get("profile_picture_url") != picture:
                await db["users"].update_one(
                    {"_id": user["_id"]},
                    {"$set": {"profile_picture_url": picture}}
                )
        except Exception as e:
            pass
            
    contacts = user.get("emergency_contacts", [])
    
    # Auto-generate parent_code if missing
    if not user.get("parent_code"):
        from app.services.parental_service import ensure_parent_code
        await ensure_parent_code(user_id)
        user = await db["users"].find_one({"firebase_uid": user_id}) or user

    return {
        "is_profile_complete": user.get("is_profile_complete", False),
        "has_emergency_contacts": len(contacts) >= 2,
        "emergency_contacts": contacts,
        "username": user.get("username", ""),
        "name": user.get("name", ""),
        "profile_picture_url": user.get("profile_picture_url", picture if 'picture' in locals() else ""),
        "parent_code": user.get("parent_code", ""),
    }

@router.get("/search")
async def search_users(query: str, user_id: str = Depends(get_current_user_id)):
    db = get_database()
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
        
    # Search by username or name, excluding current user
    from bson import ObjectId
    try:
        obj_id = ObjectId(user_id)
    except:
        obj_id = None

    match_cond = {
        "$and": [
            {"_id": {"$ne": user_id}}, 
            {"firebase_uid": {"$ne": user_id}},
            {"$or": [
                {"username": {"$regex": query, "$options": "i"}},
                {"name": {"$regex": query, "$options": "i"}}
            ]}
        ]
    }
    if obj_id:
        match_cond["$and"].append({"_id": {"$ne": obj_id}})
        
    cursor = db["users"].find(match_cond).limit(10)
    
    users = await cursor.to_list(length=10)
    
    result = []
    for u in users:
        result.append({
            "user_id": u.get("firebase_uid", str(u["_id"])),
            "firebase_uid": u.get("firebase_uid", ""),
            "username": u.get("username", ""),
            "name": u.get("name", ""),
            "profile_picture_url": u.get("profile_picture_url", ""),
            "is_profile_complete": u.get("is_profile_complete", False)
        })
        
    return result

@router.get("/suggestions")
async def get_suggestions(user_id: str = Depends(get_current_user_id)):
    db = get_database()
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
        
    from bson import ObjectId
    try:
        obj_id = ObjectId(user_id)
    except:
        obj_id = None

    match_cond = {"$and": [
        {"_id": {"$ne": user_id}}, 
        {"firebase_uid": {"$ne": user_id}},
        {"username": {"$exists": True, "$ne": ""}},
        {"is_profile_complete": True}
    ]}
    if obj_id:
        match_cond["$and"].append({"_id": {"$ne": obj_id}})

    # Return a few random users for demonstration, excluding current user
    cursor = db["users"].aggregate([
        {"$match": match_cond},
        {"$sample": {"size": 5}}
    ])
    users = await cursor.to_list(length=5)
    
    result = []
    for u in users:
        result.append({
            "user_id": u.get("firebase_uid", str(u["_id"])),
            "firebase_uid": u.get("firebase_uid", ""),
            "username": u.get("username", ""),
            "name": u.get("name", ""),
            "profile_picture_url": u.get("profile_picture_url", "")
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
    db = get_database()
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
        
    user = await db["users"].find_one({"firebase_uid": user_id})
    if not user:
        user = await db["users"].find_one({"_id": user_id})
        
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    contacts_data = [{"name": c.name, "phone": c.phone, "relation": c.relation} for c in req.contacts]
    
    await db["users"].update_one(
        {"_id": user["_id"]},
        {"$set": {"emergency_contacts": contacts_data}}
    )
    
    return {"status": "success", "message": f"{len(contacts_data)} emergency contacts saved"}
