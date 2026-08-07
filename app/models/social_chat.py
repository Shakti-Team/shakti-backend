from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime

class SocialChatMessage(BaseModel):
    id: Optional[str] = Field(default=None, alias="_id")
    sender_id: str
    receiver_id: str
    content: str
    type: str = Field(default="text") # text, location, voice, image
    status: str = Field(default="sent") # sent, delivered, read
    timestamp: datetime = Field(default_factory=datetime.utcnow)

class SocialChatHistoryRequest(BaseModel):
    other_user_id: str
    limit: int = 50
    offset: int = 0
