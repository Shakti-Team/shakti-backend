from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime

class LocationMetadata(BaseModel):
    latitude: float
    longitude: float
    accuracy_meters: Optional[float] = None

class EvidenceCreate(BaseModel):
    user_id: str
    incident_id: Optional[str] = None
    file_name: str
    file_type: str  # e.g., 'image/jpeg', 'video/mp4', 'audio/m4a'
    file_size_bytes: int
    device_metadata: Optional[LocationMetadata] = None

class EvidenceUploadRequest(BaseModel):
    user_id: str
    file_name: str
    file_type: str  # e.g., 'image/jpeg', 'video/mp4', 'audio/m4a'

class EvidenceUploadResponse(BaseModel):
    upload_url: str
    r2_key: str
    r2_url: str

class EvidenceLogResponse(BaseModel):
    id: str = Field(alias="_id")
    user_id: str
    incident_id: Optional[str] = None
    file_name: str
    file_type: str
    r2_key: str
    r2_url: str
    file_size_bytes: int
    captured_at: datetime

    class Config:
        populate_by_name = True
        json_encoders = {
            datetime: lambda dt: dt.isoformat()
        }
