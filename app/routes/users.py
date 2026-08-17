"""
Users Routes (PostgreSQL)
Covers: Profile completion, get profile (/me), search users, suggestions, and emergency contacts.
"""
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import List, Optional
import random
import base64
import json
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, func

from app.database import get_db
from app.models.sql_models import (
    User,
    Connection,
    ConnectionRequest,
    Guardian,
    Geofence,
    GeofenceState,
    GeofenceEvent,
    Notification,
    ChatMessage,
    LiveLocation,
    LocationHistory,
    LocationPermission,
)

router = APIRouter(prefix="/api/users", tags=["Users"])

class ProfileCompleteRequest(BaseModel):
    first_name: str
    last_name: str
    gender: str
    username_suffix: str
    preferred_language: Optional[str] = "en"

def get_current_user_id(authorization: Optional[str] = Header(None), x_user_id: Optional[str] = Header(None)) -> str:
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

@router.post("/complete-profile")
async def complete_profile(
    req: ProfileCompleteRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    res = await db.execute(stmt)
    user = res.scalars().first()
    if not user:
        user = User(firebase_uid=user_id, is_profile_complete=False)
        db.add(user)
        await db.commit()

    if user.is_profile_complete:
        return {"status": "success", "username": user.username, "message": "Profile already complete"}

    base = f"{req.first_name.lower().strip()}_{req.last_name.lower().strip()}"
    base = "".join(e for e in base if e.isalnum() or e == "_")
    suffix = "".join(e for e in req.username_suffix if e.isalnum() or e == "_")
    if not suffix:
        suffix = str(random.randint(1000, 9999))
    username = f"{base}_{suffix}"

    # Check username uniqueness
    u_stmt = select(User).where(User.username == username, User.id != user.id)
    u_res = await db.execute(u_stmt)
    if u_res.scalars().first():
        raise HTTPException(status_code=400, detail="Username already taken. Please try a different suffix.")

    user.first_name = req.first_name
    user.last_name = req.last_name
    user.gender = req.gender
    user.username = username
    user.name = f"{req.first_name} {req.last_name}".strip()
    user.is_profile_complete = True
    await db.commit()

    return {"status": "success", "username": username}

@router.get("/me")
async def get_my_profile(
    user_id: str = Depends(get_current_user_id),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    res = await db.execute(stmt)
    user = res.scalars().first()
    if not user:
        user = User(firebase_uid=user_id, is_profile_complete=False)
        db.add(user)
        await db.commit()

    picture = ""
    if authorization and authorization.startswith("Bearer "):
        try:
            token = authorization.split(" ")[1]
            payload_b64 = token.split(".")[1]
            payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
            picture = payload.get("picture", "")
            if picture and user.profile_picture_url != picture:
                user.profile_picture_url = picture
                await db.commit()
        except Exception:
            pass

    # Ensure parent_code
    if not user.parent_code:
        from app.services.parental_service import ensure_parent_code
        code = await ensure_parent_code(user_id)
        user.parent_code = code

    contacts = user.emergency_contacts or []

    return {
        "is_profile_complete": user.is_profile_complete,
        "has_emergency_contacts": len(contacts) >= 2,
        "emergency_contacts": contacts,
        "username": user.username or "",
        "name": user.name or f"{user.first_name} {user.last_name}".strip(),
        "profile_picture_url": user.profile_picture_url or picture,
        "parent_code": user.parent_code or "",
    }

@router.get("/search")
async def search_users(
    query: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    pattern = f"%{query}%"
    stmt = select(User).where(
        and_(
            User.id != user_id,
            User.firebase_uid != user_id,
            or_(User.username.ilike(pattern), User.name.ilike(pattern))
        )
    ).limit(10)
    res = await db.execute(stmt)
    users = res.scalars().all()
    result = []
    for u in users:
        result.append({
            "user_id": u.firebase_uid or u.id,
            "firebase_uid": u.firebase_uid or "",
            "username": u.username or "",
            "name": u.name or f"{u.first_name} {u.last_name}".strip(),
            "profile_picture_url": u.profile_picture_url or "",
            "is_profile_complete": u.is_profile_complete
        })
    return result

@router.get("/suggestions")
async def get_suggestions(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(User).where(
        and_(
            User.id != user_id,
            User.firebase_uid != user_id,
            User.username != None,
            User.is_profile_complete == True
        )
    ).order_by(func.random()).limit(5)
    res = await db.execute(stmt)
    users = res.scalars().all()
    result = []
    for u in users:
        result.append({
            "user_id": u.firebase_uid or u.id,
            "firebase_uid": u.firebase_uid or "",
            "username": u.username or "",
            "name": u.name or f"{u.first_name} {u.last_name}".strip(),
            "profile_picture_url": u.profile_picture_url or ""
        })
    return result

class EmergencyContactInput(BaseModel):
    name: str
    phone: str
    relation: str

class EmergencyContactsRequest(BaseModel):
    contacts: List[EmergencyContactInput]

@router.post("/emergency-contacts")
async def add_emergency_contacts(
    req: EmergencyContactsRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    res = await db.execute(stmt)
    user = res.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    contacts_data = [{"name": c.name, "phone": c.phone, "relation": c.relation} for c in req.contacts]
    user.emergency_contacts = contacts_data
    await db.commit()
    return {"status": "success", "message": f"{len(contacts_data)} emergency contacts saved"}

@router.delete("/me")
@router.delete("/delete-account")
async def delete_my_account(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    """
    Permanently delete the user's account and all associated personal data.
    Complies with Google Play Store User Data Deletion Policy.
    """
    stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
    res = await db.execute(stmt)
    user = res.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User account not found")

    uids = list({uid for uid in [user.id, user.firebase_uid, user_id] if uid})

    try:
        # 1. Delete all Connections
        await db.execute(
            delete(Connection).where(
                or_(Connection.user_id_1.in_(uids), Connection.user_id_2.in_(uids))
            )
        )

        # 2. Delete all Guardian links
        await db.execute(
            delete(Guardian).where(
                or_(Guardian.guardian_id.in_(uids), Guardian.child_id.in_(uids))
            )
        )

        # 3. Delete all ConnectionRequests
        await db.execute(
            delete(ConnectionRequest).where(
                or_(ConnectionRequest.from_user_id.in_(uids), ConnectionRequest.to_user_id.in_(uids))
            )
        )

        # 4. Delete all ChatMessages
        await db.execute(
            delete(ChatMessage).where(
                or_(ChatMessage.sender_id.in_(uids), ChatMessage.recipient_id.in_(uids))
            )
        )

        # 5. Delete all Notifications
        await db.execute(
            delete(Notification).where(Notification.user_id.in_(uids))
        )

        # 6. Delete Geofences, States, and Events
        await db.execute(
            delete(GeofenceEvent).where(GeofenceEvent.child_user_id.in_(uids))
        )
        await db.execute(
            delete(GeofenceState).where(GeofenceState.child_user_id.in_(uids))
        )
        await db.execute(
            delete(Geofence).where(
                or_(Geofence.parent_user_id.in_(uids), Geofence.child_user_id.in_(uids))
            )
        )

        # 7. Delete User Locations, History, and Permissions
        await db.execute(
            delete(LiveLocation).where(LiveLocation.user_id.in_(uids))
        )
        await db.execute(
            delete(LocationHistory).where(LocationHistory.user_id.in_(uids))
        )
        await db.execute(
            delete(LocationPermission).where(LocationPermission.owner_id.in_(uids))
        )

        # 8. Delete the User row itself
        await db.delete(user)
        await db.commit()

        return {
            "status": "success",
            "message": "Account and all associated personal data have been permanently deleted."
        }
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete account: {str(e)}")

