from fastapi import APIRouter, HTTPException, Depends
from app.services.social_service import social_service
from app.models.social import CreateFriendRequest, RespondFriendRequest, SetupGuardianRequest
from app.routes.users import get_current_user_id as get_current_user

router = APIRouter(prefix="/api/social", tags=["Social"])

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
