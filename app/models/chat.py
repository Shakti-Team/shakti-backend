from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime

class ChatMessageDTO(BaseModel):
    role: str  # 'user' or 'assistant'
    content: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    has_audio: bool = False
    audio_url: Optional[str] = None

class ChatSessionCreate(BaseModel):
    user_id: str
    session_id: str

class ChatMessageCreate(BaseModel):
    content: str
    session_id: str
    user_id: str
    generate_voice: bool = False

class ChatSessionResponse(BaseModel):
    id: str = Field(alias="_id")
    user_id: str
    session_id: str
    messages: List[ChatMessageDTO] = Field(default_factory=list)

    class Config:
        populate_by_name = True
        json_encoders = {
            datetime: lambda dt: dt.isoformat()
        }
