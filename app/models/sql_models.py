"""
SQLAlchemy Models for Shakti Application (PostgreSQL)
"""
import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
from sqlalchemy import (
    Column,
    String,
    Integer,
    Float,
    Boolean,
    DateTime,
    Text,
    JSON,
    ForeignKey,
    Index
)
from sqlalchemy.orm import declarative_base

Base = declarative_base()

def generate_uuid() -> str:
    return str(uuid.uuid4())

class User(Base):
    __tablename__ = "users"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    firebase_uid = Column(String(128), unique=True, index=True, nullable=True)
    username = Column(String(128), unique=True, index=True, nullable=True)
    name = Column(String(255), default="")
    first_name = Column(String(128), default="")
    last_name = Column(String(128), default="")
    gender = Column(String(32), default="Prefer not to say")
    profile_picture_url = Column(Text, default="")
    is_profile_complete = Column(Boolean, default=False)
    parent_code = Column(String(32), index=True, nullable=True)
    fcm_tokens = Column(JSON, default=list)
    emergency_contacts = Column(JSON, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "firebase_uid": self.firebase_uid,
            "username": self.username,
            "name": self.name or f"{self.first_name} {self.last_name}".strip(),
            "first_name": self.first_name,
            "last_name": self.last_name,
            "gender": self.gender,
            "profile_picture_url": self.profile_picture_url,
            "is_profile_complete": self.is_profile_complete,
            "parent_code": self.parent_code,
            "fcm_tokens": self.fcm_tokens or [],
            "emergency_contacts": self.emergency_contacts or [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class Connection(Base):
    __tablename__ = "connections"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id_1 = Column(String(128), index=True, nullable=False)
    user_id_2 = Column(String(128), index=True, nullable=False)
    connection_type = Column(String(32), default="friend")  # 'friend' or 'parent'
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id_1": self.user_id_1,
            "user_id_2": self.user_id_2,
            "connection_type": self.connection_type,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class ConnectionRequest(Base):
    __tablename__ = "connection_requests"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    from_user_id = Column(String(128), index=True, nullable=False)
    to_user_id = Column(String(128), index=True, nullable=False)
    connection_type = Column(String(32), default="friend")
    status = Column(String(32), default="pending")  # 'pending', 'accepted', 'rejected'
    pairing_code = Column(String(32), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "from_user_id": self.from_user_id,
            "to_user_id": self.to_user_id,
            "connection_type": self.connection_type,
            "status": self.status,
            "pairing_code": self.pairing_code,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class Guardian(Base):
    __tablename__ = "guardians"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    guardian_id = Column(String(128), index=True, nullable=False)
    child_id = Column(String(128), index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "guardian_id": self.guardian_id,
            "child_id": self.child_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class Geofence(Base):
    __tablename__ = "geofences"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    parent_user_id = Column(String(128), index=True, nullable=False)
    child_user_id = Column(String(128), index=True, nullable=False)
    name = Column(String(255), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    radius_meters = Column(Float, default=100.0)
    zone_type = Column(String(32), default="safe")  # 'safe' or 'restricted'
    shape = Column(String(32), default="circle")     # 'circle' or 'square'
    notify_on_enter = Column(Boolean, default=True)
    notify_on_exit = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "parent_user_id": self.parent_user_id,
            "child_user_id": self.child_user_id,
            "name": self.name,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "radius_meters": self.radius_meters,
            "zone_type": self.zone_type,
            "shape": self.shape,
            "notify_on_enter": self.notify_on_enter,
            "notify_on_exit": self.notify_on_exit,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class GeofenceState(Base):
    __tablename__ = "geofence_states"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    geofence_id = Column(String(64), index=True, nullable=False)
    child_user_id = Column(String(128), index=True, nullable=False)
    is_inside = Column(Boolean, default=False)
    last_status_change = Column(DateTime, nullable=True)
    last_notified_at = Column(DateTime, nullable=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "geofence_id": self.geofence_id,
            "child_user_id": self.child_user_id,
            "is_inside": self.is_inside,
            "last_status_change": self.last_status_change.isoformat() if self.last_status_change else None,
            "last_notified_at": self.last_notified_at.isoformat() if self.last_notified_at else None,
        }

class GeofenceEvent(Base):
    __tablename__ = "geofence_events"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    child_user_id = Column(String(128), index=True, nullable=False)
    geofence_id = Column(String(64), index=True, nullable=False)
    zone_name = Column(String(255), default="")
    event_type = Column(String(32), nullable=False)  # 'entered', 'exited'
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "child_user_id": self.child_user_id,
            "geofence_id": self.geofence_id,
            "zone_name": self.zone_name,
            "event_type": self.event_type,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }

class ActiveTrip(Base):
    __tablename__ = "active_trips"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    parent_user_id = Column(String(128), index=True, nullable=False)
    child_user_id = Column(String(128), index=True, nullable=False)
    origin_lat = Column(Float, nullable=False)
    origin_lng = Column(Float, nullable=False)
    origin_name = Column(String(255), default="")
    destination_lat = Column(Float, nullable=False)
    destination_lng = Column(Float, nullable=False)
    destination_name = Column(String(255), default="")
    expected_route_polyline = Column(Text, default="")
    expected_arrival_time = Column(DateTime, nullable=True)
    status = Column(String(32), default="active")  # 'active', 'completed', 'cancelled'
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    deviation_state = Column(JSON, default=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "parent_user_id": self.parent_user_id,
            "child_user_id": self.child_user_id,
            "origin_lat": self.origin_lat,
            "origin_lng": self.origin_lng,
            "origin_name": self.origin_name,
            "destination_lat": self.destination_lat,
            "destination_lng": self.destination_lng,
            "destination_name": self.destination_name,
            "expected_route_polyline": self.expected_route_polyline or "",
            "expected_arrival_time": self.expected_arrival_time.isoformat() if self.expected_arrival_time else None,
            "status": self.status,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "deviation_state": self.deviation_state or {},
        }

class MonitoringEvent(Base):
    __tablename__ = "monitoring_events"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    parent_user_id = Column(String(128), index=True, nullable=False)
    child_user_id = Column(String(128), index=True, nullable=False)
    event_type = Column(String(64), nullable=False)
    title = Column(String(255), default="")
    description = Column(Text, default="")
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "parent_user_id": self.parent_user_id,
            "child_user_id": self.child_user_id,
            "event_type": self.event_type,
            "title": self.title,
            "description": self.description,
            "metadata": self.metadata_json or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class LiveLocation(Base):
    __tablename__ = "live_locations"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), unique=True, index=True, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    battery = Column(Integer, default=100)
    speed = Column(Float, nullable=True)
    accuracy = Column(Float, nullable=True)
    is_live = Column(Boolean, default=True)
    expires_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "battery": self.battery,
            "speed": self.speed,
            "accuracy": self.accuracy,
            "is_live": self.is_live,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "timestamp": self.updated_at.isoformat() if self.updated_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class LocationHistory(Base):
    __tablename__ = "location_history"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    speed = Column(Float, nullable=True)
    battery = Column(Integer, default=100)
    timestamp = Column(DateTime, default=datetime.utcnow)
    recorded_date = Column(String(32), index=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "speed": self.speed,
            "battery": self.battery,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "recorded_date": self.recorded_date,
        }

class LocationPermission(Base):
    __tablename__ = "location_permissions"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    owner_id = Column(String(128), unique=True, index=True, nullable=False)
    shared_with = Column(JSON, default=list)  # list of target user_ids
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "owner_id": self.owner_id,
            "shared_with": self.shared_with or [],
            "enabled": self.enabled,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    room_id = Column(String(128), index=True, nullable=False)
    sender_id = Column(String(128), index=True, nullable=False)
    recipient_id = Column(String(128), index=True, nullable=True)
    content = Column(Text, nullable=False)
    message_type = Column(String(32), default="text")
    media_url = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "room_id": self.room_id,
            "sender_id": self.sender_id,
            "recipient_id": self.recipient_id,
            "content": self.content,
            "message_type": self.message_type,
            "media_url": self.media_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class NotificationPreference(Base):
    __tablename__ = "notification_preferences"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    parent_user_id = Column(String(128), index=True, nullable=False)
    child_user_id = Column(String(128), index=True, nullable=False)
    disabled_types = Column(JSON, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "parent_user_id": self.parent_user_id,
            "child_user_id": self.child_user_id,
            "disabled_types": self.disabled_types or [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class Notification(Base):
    __tablename__ = "notifications"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    sender_id = Column(String(128), nullable=True)
    sender_name = Column(String(255), default="")
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    type = Column(String(64), default="general")  # 'sos', 'low_battery', 'chat', 'request', 'geofence', 'system'
    priority = Column(String(32), default="normal")  # 'high', 'normal', 'low'
    data_json = Column(JSON, default=dict)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "sender_id": self.sender_id,
            "sender_name": self.sender_name,
            "title": self.title,
            "message": self.message,
            "type": self.type,
            "priority": self.priority,
            "data": self.data_json or {},
            "is_read": self.is_read,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Evidence(Base):
    __tablename__ = "evidence"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    file_url = Column(Text, nullable=False)
    file_type = Column(String(64), nullable=False)
    file_name = Column(String(255), nullable=False)
    file_size = Column(Integer, default=0)
    description = Column(Text, nullable=True)
    incident_type = Column(String(64), nullable=True)
    location = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "file_url": self.file_url,
            "file_type": self.file_type,
            "file_name": self.file_name,
            "file_size": self.file_size,
            "description": self.description,
            "incident_type": self.incident_type,
            "location": self.location or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class CommunityPost(Base):
    __tablename__ = "community_posts"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    author_name = Column(String(255), default="")
    author_avatar = Column(Text, nullable=True)
    content = Column(Text, nullable=False)
    post_type = Column(String(64), default="general")
    likes = Column(Integer, default=0)
    liked_by = Column(JSON, default=list)
    comments_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "author_name": self.author_name,
            "author_avatar": self.author_avatar,
            "content": self.content,
            "post_type": self.post_type,
            "likes": self.likes,
            "liked_by": self.liked_by or [],
            "comments_count": self.comments_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class CommunityComment(Base):
    __tablename__ = "community_comments"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    post_id = Column(String(64), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    author_name = Column(String(255), default="")
    author_avatar = Column(Text, nullable=True)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "post_id": self.post_id,
            "user_id": self.user_id,
            "author_name": self.author_name,
            "author_avatar": self.author_avatar,
            "content": self.content,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class TravelTogether(Base):
    __tablename__ = "travel_together"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    author_name = Column(String(255), default="")
    origin = Column(String(255), default="")
    destination = Column(String(255), default="")
    travel_time = Column(DateTime, default=datetime.utcnow)
    mode_of_transport = Column(String(64), default="Cab")
    notes = Column(Text, default="")
    status = Column(String(32), default="open")
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "author_name": self.author_name,
            "origin": self.origin,
            "destination": self.destination,
            "travel_time": self.travel_time.isoformat() if self.travel_time else None,
            "mode_of_transport": self.mode_of_transport,
            "notes": self.notes,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class SafeJourney(Base):
    __tablename__ = "safe_journeys"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    origin_name = Column(String(255), default="")
    origin_lat = Column(Float, nullable=True)
    origin_lng = Column(Float, nullable=True)
    destination_name = Column(String(255), default="")
    destination_lat = Column(Float, nullable=True)
    destination_lng = Column(Float, nullable=True)
    expected_duration_minutes = Column(Integer, default=30)
    status = Column(String(32), default="active")
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "origin_name": self.origin_name,
            "origin_lat": self.origin_lat,
            "origin_lng": self.origin_lng,
            "destination_name": self.destination_name,
            "destination_lat": self.destination_lat,
            "destination_lng": self.destination_lng,
            "expected_duration_minutes": self.expected_duration_minutes,
            "status": self.status,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }

class TrustedPlace(Base):
    __tablename__ = "trusted_places"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    name = Column(String(255), nullable=False)
    address = Column(Text, default="")
    place_type = Column(String(64), default="safe_haven")  # 'police', 'hospital', 'safe_haven', 'verified_store'
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    phone = Column(String(64), nullable=True)
    is_verified = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "address": self.address,
            "place_type": self.place_type,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "phone": self.phone,
            "is_verified": self.is_verified,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class HelpRequest(Base):
    __tablename__ = "help_requests"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, default="")
    category = Column(String(64), default="emergency")
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    status = Column(String(32), default="open")
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class MarketplaceListing(Base):
    __tablename__ = "marketplace_listings"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, default="")
    price = Column(Float, default=0.0)
    category = Column(String(64), default="safety_gear")
    image_url = Column(Text, nullable=True)
    contact_phone = Column(String(64), nullable=True)
    status = Column(String(32), default="available")
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "title": self.title,
            "description": self.description,
            "price": self.price,
            "category": self.category,
            "image_url": self.image_url,
            "contact_phone": self.contact_phone,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class DocumentRecord(Base):
    __tablename__ = "documents"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    title = Column(String(255), nullable=False)
    file_url = Column(Text, nullable=False)
    file_type = Column(String(64), default="pdf")
    description = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "title": self.title,
            "file_url": self.file_url,
            "file_type": self.file_type,
            "description": self.description,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class VoiceCall(Base):
    __tablename__ = "voice_calls"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    call_id = Column(String(128), unique=True, index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    contact_name = Column(String(255), default="")
    contact_number = Column(String(64), default="")
    persona = Column(String(64), default="friend")
    status = Column(String(32), default="active")  # 'active', 'ended'
    threat_level = Column(String(32), default="none")  # 'none', 'medium', 'high', 'critical'
    duration_seconds = Column(Integer, default=0)
    transcript = Column(Text, default="")
    metadata_json = Column(JSON, default=dict)
    started_at = Column(DateTime, default=datetime.utcnow)
    ended_at = Column(DateTime, nullable=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "call_id": self.call_id,
            "user_id": self.user_id,
            "contact_name": self.contact_name,
            "contact_number": self.contact_number,
            "persona": self.persona,
            "status": self.status,
            "threat_level": self.threat_level,
            "duration_seconds": self.duration_seconds,
            "transcript": self.transcript,
            "metadata": self.metadata_json or {},
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
        }
