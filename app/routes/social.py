from fastapi import APIRouter, HTTPException, Depends, Header
from typing import Optional
from app.services.social_service import social_service
from app.models.social import CreateFriendRequest, RespondFriendRequest, SetupGuardianRequest

router = APIRouter(prefix="/api/social", tags=["Social"])

# Simple dependency to extract user_id from authorization header for now.
# Real implementation should decode JWT, but we maintain existing auth pattern.
def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization Header")
    # For simplicity assuming "Bearer <uid>"
    token = authorization.replace("Bearer ", "").strip()
    return token

@router.post("/friends/request")
async def send_request(req: CreateFriendRequest, uid: str = Depends(get_current_user)):
    try:
        res = await social_service.send_friend_request(uid, req.friend_phone_number)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/friends/respond")
async def respond_request(req: RespondFriendRequest, uid: str = Depends(get_current_user)):
    try:
        res = await social_service.respond_friend_request(req.request_id, uid, req.action)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/friends")
async def get_friends(uid: str = Depends(get_current_user)):
    friends = await social_service.get_friends(uid)
    return {"friends": friends}

@router.delete("/friends/{request_id}")
async def remove_friend(request_id: str, uid: str = Depends(get_current_user)):
    try:
        res = await social_service.remove_friend(request_id, uid)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/guardian/generate-code")
async def generate_code(uid: str = Depends(get_current_user)):
    res = await social_service.generate_guardian_code(uid)
    return res

@router.post("/guardian/link")
async def link_guardian(req: SetupGuardianRequest, uid: str = Depends(get_current_user)):
    try:
        res = await social_service.link_guardian(uid, req.guardian_code, req.relationship_type)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/guardians")
async def get_guardians(uid: str = Depends(get_current_user)):
    guardians = await social_service.get_guardians(uid)
    return {"guardians": guardians}
