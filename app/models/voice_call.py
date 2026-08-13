"""
Voice Call Session Models for PostgreSQL
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict
from datetime import datetime


class ConversationMessage(BaseModel):
    """Single message in a voice conversation"""
    role: str  # "user" or "assistant"
    content: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    audio_duration: Optional[float] = None
    language_detected: Optional[str] = None  # "en", "hi", "mr", "hinglish"


class EmergencyDetection(BaseModel):
    """Emergency threat detection event"""
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    threat_phrase: str
    confidence: float
    keywords_matched: List[str]
    action_taken: str


class VoiceCallSession(BaseModel):
    """Complete voice call session record"""
    id: Optional[str] = Field(alias="_id", default=None)
    user_id: str
    session_id: str
    start_time: datetime = Field(default_factory=datetime.utcnow)
    end_time: Optional[datetime] = None
    duration_seconds: Optional[float] = None

    # Conversation data
    messages: List[ConversationMessage] = Field(default_factory=list)
    language_preference: str = "auto"

    # Emergency events
    emergency_detections: List[EmergencyDetection] = Field(default_factory=list)
    emergency_triggered: bool = False

    # Call metadata
    connection_quality: Optional[str] = None
    disconnect_reason: Optional[str] = None
    user_location: Optional[Dict] = None

    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True


class VoiceCallStats(BaseModel):
    """Statistics for voice calls"""
    total_calls: int = 0
    total_duration_seconds: float = 0
    emergency_triggers: int = 0
    average_call_duration: float = 0
    languages_used: Dict[str, int] = Field(default_factory=dict)