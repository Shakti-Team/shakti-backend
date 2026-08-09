from pydantic import BaseModel, Field, field_validator
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import Enum

class SafetyEventType(str, Enum):
    GEOFENCE_BREACH = "GEOFENCE_BREACH"
    POSSIBLE_VEHICLE_MOVEMENT = "POSSIBLE_VEHICLE_MOVEMENT"
    LOW_BATTERY = "LOW_BATTERY"
    OFFLINE_GEOFENCE_BREACH = "OFFLINE_GEOFENCE_BREACH"

class GeofenceStatus(str, Enum):
    INSIDE = "INSIDE"
    POTENTIAL_BREACH = "POTENTIAL_BREACH"
    CONFIRMED_BREACH = "CONFIRMED_BREACH"

class NotificationStatus(str, Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"

class EventStatus(str, Enum):
    ACTIVE = "active"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"

class SafetyEvent(BaseModel):
    event_id: str
    child_id: str
    parent_id: Optional[str] = None
    event_type: SafetyEventType
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    status: EventStatus = EventStatus.ACTIVE
    notification_status: NotificationStatus = NotificationStatus.PENDING
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.utcnow)

    @field_validator("latitude")
    @classmethod
    def validate_latitude(cls, v: float) -> float:
        if not (-90.0 <= v <= 90.0):
            raise ValueError("Latitude must be between -90 and 90")
        return v

    @field_validator("longitude")
    @classmethod
    def validate_longitude(cls, v: float) -> float:
        if not (-180.0 <= v <= 180.0):
            raise ValueError("Longitude must be between -180 and 180")
        return v

class BatteryReportRequest(BaseModel):
    child_id: Optional[str] = None
    battery_percentage: int = Field(..., ge=0, le=100)
    charging: bool = False
    timestamp: Optional[datetime] = None
    device_id: str

    @field_validator("battery_percentage")
    @classmethod
    def validate_battery(cls, v: int) -> int:
        if not (0 <= v <= 100):
            raise ValueError("Battery percentage must be between 0 and 100")
        return v

class DeviceStatus(BaseModel):
    device_id: str
    child_id: str
    battery_percentage: int
    charging: bool = False
    last_location: Optional[Dict[str, float]] = None
    last_seen: datetime = Field(default_factory=datetime.utcnow)
    low_battery_alert_sent: bool = False
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class GeofenceState(BaseModel):
    child_id: str
    geofence_id: str
    state: GeofenceStatus = GeofenceStatus.INSIDE
    outside_since: Optional[datetime] = None
    last_latitude: Optional[float] = None
    last_longitude: Optional[float] = None
    alert_sent: bool = False
    updated_at: datetime = Field(default_factory=datetime.utcnow)

class OfflineEventSyncItem(BaseModel):
    child_id: Optional[str] = None
    event_type: SafetyEventType
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    timestamp: datetime
    geofence_id: Optional[str] = None
    device_id: str
    event_id: str
    connectivity_state: str = "offline"

class OfflineSyncRequest(BaseModel):
    events: List[OfflineEventSyncItem]

class OfflineSyncSingleRequest(BaseModel):
    child_id: Optional[str] = None
    event_type: SafetyEventType
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    timestamp: datetime
    geofence_id: Optional[str] = None
    device_id: str
    event_id: str
    connectivity_state: str = "offline"
