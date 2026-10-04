"""
Pydantic Schemas for Shakti Safety Core Location, Geofence, and Notification Pipeline
Matches the mobile Dart LocationPayload model 1:1.
"""
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from datetime import datetime


class LocationPayload(BaseModel):
    """Authoritative shared location point schema (T1-1)."""
    lat: float = Field(..., description="Latitude in decimal degrees", ge=-90.0, le=90.0)
    lng: float = Field(..., description="Longitude in decimal degrees", ge=-180.0, le=180.0)
    accuracy: float = Field(default=0.0, description="Horizontal GPS accuracy in meters")
    speed: float = Field(default=0.0, description="Speed over ground in meters/second")
    heading: float = Field(default=0.0, description="Bearing/direction of travel (0..360)")
    battery: int = Field(default=100, description="Battery percentage (0..100)", ge=0, le=100)
    network_type: str = Field(default="unknown", description="'wifi' | 'cellular' | 'offline' | 'unknown'")
    activity: str = Field(default="unknown", description="'still' | 'walking' | 'running' | 'in_vehicle' | 'on_bicycle' | 'unknown'")
    client_ts: int = Field(..., description="Client epoch timestamp in milliseconds")

    # Optional metadata / server-enriched fields
    address_short: Optional[str] = Field(default=None, description="Short reverse-geocoded address label")
    place_label: Optional[str] = Field(default=None, description="Matched zone or landmark label (e.g. 'Home', 'Coaching')")
    sequence: Optional[int] = Field(default=0, description="Monotonic packet sequence counter")
    tracking_session_id: Optional[str] = Field(default=None, description="Client session UUID")
    is_mock: Optional[bool] = Field(default=False, description="Flag if GPS provider is spoofed/mocked")
    status: Optional[str] = Field(default="live", description="'live' | 'stale' | 'offline' | 'reconnecting'")


class LocationIngestRequest(LocationPayload):
    """Inbound HTTP / Socket.IO location ingest request payload."""
    expires_in_minutes: Optional[int] = Field(default=60, description="Live view expiration duration")


class LocationBatchIngestRequest(BaseModel):
    """Batch ingest for SQLite offline queue sync upon network reconnection."""
    points: List[LocationPayload] = Field(..., description="List of queued offline location points ordered by client_ts")


class ZoneCreate(BaseModel):
    """Safe or Restricted Zone creation schema (T1-6)."""
    child_user_id: str
    name: str = Field(..., min_length=1, max_length=128)
    place_label: Optional[str] = Field(default="Safe Zone", max_length=64)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    radius_meters: float = Field(default=100.0, ge=20.0, le=10000.0)
    zone_type: str = Field(default="safe", description="'safe' | 'restricted'")
    notify_on_enter: bool = Field(default=True)
    notify_on_exit: bool = Field(default=True)


class ConsentRecordCreate(BaseModel):
    """Parental & adult location consent record schema (P-1)."""
    child_user_id: str = Field(..., description="User being tracked")
    parent_user_id: str = Field(..., description="Viewer / parent user id")
    consent_type: str = Field(default="parental_live_location", description="'parental_live_location' | 'adult_temporary' | 'adult_continuous'")
    is_minor: bool = Field(default=True, description="True if tracked person is under 18")
    parent_verified: bool = Field(default=True, description="True if verified parent relationship")
    duration_hours: Optional[int] = Field(default=None, description="Optional temporary sharing lifetime in hours (e.g. 2)")


class DeviceTokenRegister(BaseModel):
    """FCM device token registration (T2-1, T2-2)."""
    token: str = Field(..., min_length=10)
    platform: str = Field(default="android", description="'android' | 'ios'")
    device_model: Optional[str] = Field(default="")
    app_version: Optional[str] = Field(default="")


class NotificationPrefUpdate(BaseModel):
    """Parent notification preferences (T2-1)."""
    child_user_id: str
    disabled_types: List[str] = Field(default_factory=list)
    sos_alerts_enabled: bool = Field(default=True)
    battery_alerts_enabled: bool = Field(default=True)
    zone_alerts_enabled: bool = Field(default=True)
    deviation_alerts_enabled: bool = Field(default=True)
