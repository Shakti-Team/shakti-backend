from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime

class LiveLocation(BaseModel):
    user_id: str
    latitude: float
    longitude: float
    heading: Optional[float] = None
    speed: Optional[float] = None
    battery: Optional[int] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime # Used for TTL index

class LocationHistory(BaseModel):
    user_id: str
    encrypted_data: str # AES encrypted JSON of route data
    timestamp: datetime = Field(default_factory=datetime.utcnow)

class LocationShareRequest(BaseModel):
    duration_minutes: int
