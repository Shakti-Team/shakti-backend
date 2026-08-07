from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime

class FriendRequest(BaseModel):
    user_id: str
    friend_id: str
    status: str = Field(default="pending") # pending, accepted, rejected, blocked
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class GuardianLink(BaseModel):
    child_id: str
    guardian_id: str
    guardian_code: str
    relationship_type: str
    permissions: List[str] = Field(default=["location", "battery", "network", "status", "history", "alerts"])
    created_at: datetime = Field(default_factory=datetime.utcnow)

class SocialUserResponse(BaseModel):
    id: str
    name: str
    phone_number: Optional[str] = None
    email: str
    status: Optional[str] = None

class CreateFriendRequest(BaseModel):
    friend_phone_number: str

class RespondFriendRequest(BaseModel):
    request_id: str
    action: str # accept, reject, block

class SetupGuardianRequest(BaseModel):
    guardian_code: str
    relationship_type: str
