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

class Geofence(BaseModel):
    parent_user_id: str
    child_user_id: str
    name: str # e.g. "Home", "College"
    latitude: float
    longitude: float
    radius_meters: float = 100.0
    created_at: datetime = Field(default_factory=datetime.utcnow)

class GeofenceEvent(BaseModel):
    geofence_id: str
    child_user_id: str
    event_type: str # "enter" or "exit"
    timestamp: datetime = Field(default_factory=datetime.utcnow)
