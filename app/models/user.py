from pydantic import BaseModel, EmailStr, Field
from typing import List, Optional
from datetime import datetime

class EmergencyContact(BaseModel):
    name: str
    phone: str
    relation: str

class UserBase(BaseModel):
    firebase_uid: str
    name: str
    email: EmailStr
    phone_number: Optional[str] = None
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    gender: Optional[str] = None
    profile_picture_url: Optional[str] = None
    is_profile_complete: bool = False
    emergency_contacts: List[EmergencyContact] = Field(default_factory=list)

class UserCreate(UserBase):
    pass

class UserUpdate(BaseModel):
    name: Optional[str] = None
    phone_number: Optional[str] = None
    emergency_contacts: Optional[List[EmergencyContact]] = None

class UserInDB(UserBase):
    id: str = Field(alias="_id")
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_active: datetime = Field(default_factory=datetime.utcnow)

    class Config:
        populate_by_name = True
        json_encoders = {
            datetime: lambda dt: dt.isoformat()
        }
        json_schema_extra = {
            "example": {
                "_id": "60c72b2f9b1d8a2c2c8b4567",
                "firebase_uid": "user_12345",
                "name": "Jane Doe",
                "email": "jane@example.com",
                "phone_number": "+919876543210",
                "username": "jane_doe_4812",
                "first_name": "Jane",
                "last_name": "Doe",
                "gender": "Female",
                "is_profile_complete": True,
                "emergency_contacts": [
                    {
                        "name": "John Doe",
                        "phone": "+919876543211",
                        "relation": "Father"
                    }
                ],
                "created_at": "2026-06-05T10:00:00Z",
                "last_active": "2026-06-05T10:00:00Z"
            }
        }
class UserResponse(UserBase):
    created_at: datetime
    last_active: datetime
