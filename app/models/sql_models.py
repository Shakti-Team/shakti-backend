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
    BigInteger,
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
    email = Column(String(255), index=True, nullable=True)
    username = Column(String(128), unique=True, index=True, nullable=True)
    name = Column(String(255), default="")
    first_name = Column(String(128), default="")
    last_name = Column(String(128), default="")
    gender = Column(String(32), default="Prefer not to say")
    age = Column(Integer, nullable=True)
    profile_picture_url = Column(Text, default="")
    is_profile_complete = Column(Boolean, default=False)
    profile_completed_at = Column(DateTime, nullable=True)
    is_voice_setup_complete = Column(Boolean, default=False)
    city_id = Column(String(64), nullable=True)
    city_name = Column(String(128), default="")
    preferred_language = Column(String(32), default="en")
    parent_code = Column(String(32), index=True, nullable=True)
    status = Column(String(32), default="active")
    fcm_tokens = Column(JSON, default=list)
    emergency_contacts = Column(JSON, default=list)
    phone_number = Column(String(64), index=True, nullable=True)
    password_hash = Column(String(255), nullable=True)
    is_merchant = Column(Boolean, default=False)
    merchant_id = Column(String(64), nullable=True)
    last_login_at = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        contacts = self.emergency_contacts or []
        canonical_id = self.firebase_uid or self.id
        return {
            "_id": canonical_id,
            "id": canonical_id,
            "user_id": canonical_id,
            "firebase_uid": self.firebase_uid,
            "email": self.email or "",
            "username": self.username or "",
            "name": self.name or f"{self.first_name} {self.last_name}".strip(),
            "first_name": self.first_name or "",
            "last_name": self.last_name or "",
            "gender": self.gender or "Prefer not to say",
            "age": self.age,
            "profile_picture_url": self.profile_picture_url or "",
            "is_profile_complete": bool(self.is_profile_complete) or bool((self.first_name and self.first_name.strip()) or (self.name and self.name.strip())),
            "profile_completed_at": self.profile_completed_at.isoformat() if self.profile_completed_at else None,
            "is_voice_setup_complete": bool(self.is_voice_setup_complete),
            "is_merchant": bool(self.is_merchant),
            "merchant_id": self.merchant_id or "",
            "has_emergency_contacts": len(contacts) > 0,
            "emergency_contacts": contacts,
            "phone_number": self.phone_number or "",
            "city_id": self.city_id or "",
            "city_name": self.city_name or "",
            "preferred_language": self.preferred_language or "en",
            "status": self.status or "active",
            "last_login_at": self.last_login_at.isoformat() if self.last_login_at else None,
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
    bearing = Column(Float, nullable=True)
    heading = Column(Float, nullable=True)
    network_type = Column(String(32), default="unknown")
    activity = Column(String(32), default="unknown")
    client_ts = Column(BigInteger, nullable=True)
    address_short = Column(String(255), nullable=True)
    place_label = Column(String(64), nullable=True)
    status = Column(String(32), default="live")  # 'live', 'stale', 'offline', 'reconnecting', 'location_unavailable'
    sequence = Column(BigInteger, default=0)
    tracking_session_id = Column(String(128), nullable=True)
    captured_at = Column(DateTime, nullable=True)
    is_live = Column(Boolean, default=True)
    expires_at = Column(DateTime, nullable=True)
    last_seen = Column(DateTime, default=datetime.utcnow, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "lat": self.latitude,
            "lng": self.longitude,
            "battery": self.battery,
            "speed": self.speed or 0.0,
            "accuracy": self.accuracy or 0.0,
            "bearing": self.bearing or self.heading or 0.0,
            "heading": self.heading or self.bearing or 0.0,
            "network_type": self.network_type or "unknown",
            "activity": self.activity or "unknown",
            "client_ts": self.client_ts or (int(self.captured_at.timestamp() * 1000) if self.captured_at else None),
            "address_short": self.address_short,
            "place_label": self.place_label,
            "status": self.status or "live",
            "sequence": self.sequence or 0,
            "tracking_session_id": self.tracking_session_id,
            "captured_at": self.captured_at.isoformat() if self.captured_at else None,
            "is_live": bool(self.is_live),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "last_seen": (self.last_seen or self.updated_at).isoformat() if (self.last_seen or self.updated_at) else None,
            "last_seen_at": (self.last_seen or self.updated_at).isoformat() if (self.last_seen or self.updated_at) else None,
            "server_received_at": self.updated_at.isoformat() if self.updated_at else None,
            "timestamp": (self.captured_at or self.updated_at).isoformat() if (self.captured_at or self.updated_at) else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }



class LocationHistory(Base):
    __tablename__ = "location_history"
    __table_args__ = (
        Index("ix_location_history_user_timestamp", "user_id", "timestamp"),
    )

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
    status = Column(String(32), default="sent", index=True)
    client_message_id = Column(String(64), index=True, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    read_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index("ix_chat_messages_room_created_desc", "room_id", "created_at"),
        Index("ix_chat_messages_room_status", "room_id", "status"),
        Index("ix_chat_messages_client_msg_id", "client_message_id"),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "_id": self.id,
            "id": self.id,
            "message_id": self.id,
            "client_message_id": self.client_message_id or self.id,
            "room_id": self.room_id,
            "sender_id": self.sender_id,
            "recipient_id": self.recipient_id,
            "content": self.content,
            "message_type": self.message_type,
            "media_url": self.media_url,
            "status": self.status or "sent",
            "delivered_at": self.delivered_at.isoformat() if self.delivered_at else None,
            "read_at": self.read_at.isoformat() if self.read_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "timestamp": self.created_at.isoformat() if self.created_at else None,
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

class City(Base):
    __tablename__ = "cities"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    name = Column(String(128), unique=True, index=True, nullable=False)
    state = Column(String(128), default="Maharashtra")
    country = Column(String(64), default="India")
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state,
            "country": self.country,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class CommunityPost(Base):
    __tablename__ = "community_posts"
    __table_args__ = (
        Index("ix_community_posts_feed", "city_id", "status", "created_at"),
    )

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    city_id = Column(String(64), index=True, nullable=True)
    city_name = Column(String(128), index=True, default="Nanded")
    author_name = Column(String(255), default="")
    author_avatar = Column(Text, nullable=True)
    author_role = Column(String(128), nullable=True)
    approximate_area = Column(String(128), default="")
    content = Column(Text, nullable=False)
    post_type = Column(String(64), default="Safe Spots & Cafes")  # category
    media_url = Column(Text, nullable=True)
    media_type = Column(String(32), default="image")
    image_urls = Column(JSON, default=list)
    tags = Column(JSON, default=list)
    is_anonymous = Column(Boolean, default=False)
    is_business_post = Column(Boolean, default=False)
    is_sensitive = Column(Boolean, default=False)
    sensitivity_reason = Column(String(255), nullable=True)
    original_price = Column(Float, nullable=True)
    offer_price = Column(Float, nullable=True)
    deal_valid_until = Column(DateTime, nullable=True)
    whatsapp_cta = Column(String(32), nullable=True)
    duration_hours = Column(Integer, default=24)
    expires_at = Column(DateTime, index=True, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    likes = Column(Integer, default=0)
    comments_count = Column(Integer, default=0)
    shares_count = Column(Integer, default=0)
    saves_count = Column(Integer, default=0)
    status = Column(String(32), default="active")  # 'active', 'under_review', 'hidden', 'removed'
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self, current_user_id: Optional[str] = None) -> Dict[str, Any]:
        is_anon = bool(self.is_anonymous)
        is_owner = bool(current_user_id and (current_user_id == self.user_id))
        return {
            "_id": self.id,
            "id": self.id,
            "user_id": self.user_id if is_owner else ("anonymous_sister" if is_anon else self.user_id),
            "author_id": self.user_id if is_owner else ("anonymous_sister" if is_anon else self.user_id),
            "is_author": is_owner,
            "author_name": "Anonymous Sister" if (is_anon and not is_owner) else (self.author_name or "Sister"),
            "author_avatar": "" if (is_anon and not is_owner) else (self.author_avatar or ""),
            "author_role": "Protected Member" if is_anon else (self.author_role or "Verified Member"),
            "approximate_area": self.approximate_area or self.city_name or "Nearby",
            "city": self.city_name or "Nanded",
            "city_id": self.city_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "category": self.post_type,
            "content": self.content,
            "media_url": self.media_url,
            "media_type": self.media_type,
            "image_url": self.media_url,
            "image_urls": self.image_urls or ([self.media_url] if self.media_url else []),
            "tags": self.tags or [],
            "anonymous": is_anon,
            "is_anonymous": is_anon,
            "is_sensitive": bool(self.is_sensitive),
            "sensitivity_reason": self.sensitivity_reason or "",
            "is_business_post": bool(self.is_business_post),
            "original_price": self.original_price,
            "offer_price": self.offer_price,
            "deal_valid_until": (self.deal_valid_until.isoformat() + "Z") if self.deal_valid_until else None,
            "whatsapp_cta": self.whatsapp_cta,
            "duration_hours": self.duration_hours,
            "expires_at": (self.expires_at.isoformat() + "Z") if self.expires_at else None,
            "likes": self.likes or 0,
            "comments": self.comments_count or 0,
            "comments_count": self.comments_count or 0,
            "shares_count": self.shares_count or 0,
            "saves_count": self.saves_count or 0,
            "status": self.status,
            "created_at": (self.created_at.isoformat() + "Z") if self.created_at else None,
            "updated_at": (self.updated_at.isoformat() + "Z") if self.updated_at else None,
        }

class PostLike(Base):
    __tablename__ = "post_likes"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    post_id = Column(String(64), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class SavedPost(Base):
    __tablename__ = "saved_posts"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    post_id = Column(String(64), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class CommunityRepost(Base):
    __tablename__ = "community_reposts"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    post_id = Column(String(64), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    city_id = Column(String(64), index=True, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class CommunityComment(Base):
    __tablename__ = "community_comments"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    post_id = Column(String(64), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    parent_comment_id = Column(String(64), index=True, nullable=True)
    author_name = Column(String(255), default="")
    author_avatar = Column(Text, nullable=True)
    content = Column(Text, nullable=False)
    is_anonymous = Column(Boolean, default=False)
    status = Column(String(32), default="active")  # 'active', 'hidden', 'deleted'
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        is_anon = bool(self.is_anonymous)
        return {
            "_id": self.id,
            "id": self.id,
            "post_id": self.post_id,
            "parent_comment_id": self.parent_comment_id,
            "user_id": "anonymous_sister" if is_anon else self.user_id,
            "author_id": "anonymous_sister" if is_anon else self.user_id,
            "author_name": "Anonymous Sister" if is_anon else (self.author_name or "Sister"),
            "author": "Anonymous Sister" if is_anon else (self.author_name or "Sister"),
            "author_avatar": "" if is_anon else (self.author_avatar or ""),
            "content": self.content,
            "text": self.content,
            "is_anonymous": is_anon,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class CommunityJob(Base):
    __tablename__ = "community_jobs"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), nullable=True, index=True)  # Who posted this job
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=False)
    salary = Column(String(128), default="Negotiable")
    description = Column(Text, default="")
    location = Column(String(255), default="")
    city_name = Column(String(128), index=True, default="Nanded")
    category = Column(String(64), default="Gigs & Jobs")
    apply_url = Column(Text, nullable=True)
    contact_email = Column(String(128), nullable=True)
    status = Column(String(32), default="active")
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id or "",
            "title": self.title,
            "company": self.company,
            "salary": self.salary,
            "description": self.description,
            "distance": self.location or f"{self.city_name}, Nearby",
            "location": self.location,
            "city": self.city_name,
            "category": self.category,
            "apply_url": self.apply_url,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class CommunityEvent(Base):
    __tablename__ = "community_events"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    title = Column(String(255), nullable=False)
    description = Column(Text, default="")
    organizer = Column(String(255), default="Shakti Community")
    location = Column(String(255), default="")
    city_name = Column(String(128), index=True, default="Nanded")
    date_str = Column(String(64), default="Upcoming")
    time_str = Column(String(64), default="10:00 AM")
    registration_url = Column(Text, nullable=True)
    category = Column(String(64), default="Events & Meetups")
    status = Column(String(32), default="active")
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "organizer": self.organizer,
            "location": self.location or self.city_name,
            "city": self.city_name,
            "date": self.date_str,
            "time": self.time_str,
            "registration_url": self.registration_url,
            "category": self.category,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class CommunityPromo(Base):
    __tablename__ = "community_promos"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    tag = Column(String(64), default="COMMUNITY SPOTLIGHT")
    title = Column(String(255), nullable=False)
    subtitle = Column(Text, default="")
    cta_text = Column(String(64), default="Explore")
    badge_color = Column(String(32), default="#E11D48")
    gradient_colors = Column(JSON, default=lambda: ["#FFF1F5", "#FFE4EC"])
    action_type = Column(String(64), default="internal")
    action_value = Column(String(255), default="")
    image_url = Column(Text, nullable=True)
    company_name = Column(String(255), nullable=True)
    city_name = Column(String(128), index=True, nullable=True)
    tier = Column(String(32), default="standard")  # 'standard', 'top_sponsored'
    merchant_id = Column(String(64), index=True, nullable=True)
    impressions_count = Column(Integer, default=0)
    clicks_count = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "tag": self.tag,
            "title": self.title,
            "subtitle": self.subtitle,
            "cta_text": self.cta_text,
            "badge_color": self.badge_color,
            "gradient_colors": self.gradient_colors or ["#FFF1F5", "#FFE4EC"],
            "action_type": self.action_type,
            "action_value": self.action_value,
            "image_url": self.image_url,
            "company_name": self.company_name,
            "city": self.city_name,
            "tier": self.tier or "standard",
            "merchant_id": self.merchant_id,
            "impressions_count": self.impressions_count or 0,
            "clicks_count": self.clicks_count or 0,
            "is_active": self.is_active,
        }

class MerchantProfile(Base):
    __tablename__ = "merchant_profiles"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), unique=True, index=True, nullable=False)
    shop_name = Column(String(255), nullable=False)
    category = Column(String(64), nullable=False)
    address = Column(Text, default="")
    landmark = Column(String(255), default="")
    city_name = Column(String(128), index=True, default="Nanded")
    whatsapp_number = Column(String(20), nullable=False)
    logo_url = Column(Text, nullable=True)
    banner_url = Column(Text, nullable=True)
    description = Column(Text, default="")
    is_verified = Column(Boolean, default=True)
    is_prime_active = Column(Boolean, default=True)
    prime_tier = Column(String(32), default="prime_partner")  # 'prime_partner', 'prime_featured'
    prime_expires_at = Column(DateTime, nullable=True)
    safe_haven_committed = Column(Boolean, default=True)
    total_deals_posted = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "shop_name": self.shop_name,
            "category": self.category,
            "address": self.address,
            "landmark": self.landmark,
            "city": self.city_name,
            "whatsapp_number": self.whatsapp_number,
            "logo_url": self.logo_url or "",
            "banner_url": self.banner_url or "",
            "description": self.description or "",
            "is_verified": bool(self.is_verified),
            "is_prime_active": bool(self.is_prime_active),
            "prime_tier": self.prime_tier or "prime_partner",
            "prime_expires_at": self.prime_expires_at.isoformat() if self.prime_expires_at else None,
            "safe_haven_committed": bool(self.safe_haven_committed),
            "total_deals_posted": self.total_deals_posted or 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class PostReport(Base):
    __tablename__ = "post_reports"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    post_id = Column(String(64), index=True, nullable=False)
    reporter_user_id = Column(String(128), index=True, nullable=False)
    reason = Column(String(255), default="inappropriate_content")
    notes = Column(Text, default="")
    status = Column(String(32), default="pending")  # 'pending', 'reviewed', 'dismissed', 'action_taken'
    created_at = Column(DateTime, default=datetime.utcnow)

class CommentReport(Base):
    __tablename__ = "comment_reports"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    comment_id = Column(String(64), index=True, nullable=False)
    reporter_user_id = Column(String(128), index=True, nullable=False)
    reason = Column(String(255), default="inappropriate_content")
    status = Column(String(32), default="pending")
    created_at = Column(DateTime, default=datetime.utcnow)

class BlockedUser(Base):
    __tablename__ = "blocked_users"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    blocked_user_id = Column(String(128), index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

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

class DeviceBan(Base):
    """Tracks blacklisted hardware devices across multiple email/Google IDs"""
    __tablename__ = "device_bans"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    device_id = Column(String(128), unique=True, index=True, nullable=False)
    ip_address = Column(String(64), nullable=True)
    reason = Column(String(255), default="Repeated safety violations / Nudity / Harassment")
    violation_count = Column(Integer, default=1)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "device_id": self.device_id,
            "ip_address": self.ip_address,
            "reason": self.reason,
            "violation_count": self.violation_count,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class SafetyAuditLog(Base):
    """Immutable forensic evidence log for severe cyber-harassment and police / legal reporting"""
    __tablename__ = "safety_audit_logs"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    device_id = Column(String(128), index=True, nullable=True)
    ip_address = Column(String(64), nullable=True)
    violation_type = Column(String(64), default="inappropriate_content") # nudity, sexual_harassment, threats, explicit_language
    severity = Column(String(32), default="severe") # medium, severe, critical
    flagged_text = Column(Text, nullable=True)
    media_urls = Column(JSON, default=list)
    action_taken = Column(String(64), default="blocked") # blocked, account_suspended, device_banned
    moderator_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "device_id": self.device_id,
            "ip_address": self.ip_address,
            "violation_type": self.violation_type,
            "severity": self.severity,
            "flagged_text": self.flagged_text,
            "media_urls": self.media_urls or [],
            "action_taken": self.action_taken,
            "moderator_notes": self.moderator_notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


# =============================================================================
# SAFETY CORE DATA MODELS (PHASE 1)
# =============================================================================

class LocationPoint(Base):
    """High-frequency location ingestion point history with network/activity context (T1-1, T4-3)."""
    __tablename__ = "location_points"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    accuracy = Column(Float, default=0.0)
    speed = Column(Float, default=0.0)
    heading = Column(Float, default=0.0)
    battery = Column(Integer, default=100)
    network_type = Column(String(32), default="unknown")  # 'wifi', 'cellular', 'offline', 'unknown'
    activity = Column(String(32), default="unknown")  # 'still', 'walking', 'running', 'in_vehicle', 'on_bicycle', 'unknown'
    client_ts = Column(BigInteger, index=True, nullable=False)
    address_short = Column(String(255), nullable=True)
    place_label = Column(String(64), nullable=True)
    sequence = Column(BigInteger, default=0)
    tracking_session_id = Column(String(128), nullable=True)
    is_mock = Column(Boolean, default=False)
    server_received_at = Column(DateTime, default=datetime.utcnow, index=True)
    recorded_date = Column(String(32), index=True, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "lat": self.lat,
            "lng": self.lng,
            "accuracy": self.accuracy,
            "speed": self.speed,
            "heading": self.heading,
            "battery": self.battery,
            "network_type": self.network_type,
            "activity": self.activity,
            "client_ts": self.client_ts,
            "address_short": self.address_short,
            "place_label": self.place_label,
            "sequence": self.sequence,
            "tracking_session_id": self.tracking_session_id,
            "is_mock": self.is_mock,
            "server_received_at": self.server_received_at.isoformat() if self.server_received_at else None,
            "recorded_date": self.recorded_date,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Zone(Base):
    """Parent-defined safe or restricted zones (Home, School, Coaching) (T1-6)."""
    __tablename__ = "zones"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    child_user_id = Column(String(128), index=True, nullable=False)
    parent_user_id = Column(String(128), index=True, nullable=False)
    name = Column(String(128), nullable=False)
    place_label = Column(String(64), default="Safe Zone")  # 'Home', 'School', 'Coaching', 'Danger'
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    radius_meters = Column(Float, default=100.0)
    zone_type = Column(String(32), default="safe")  # 'safe' | 'restricted'
    notify_on_enter = Column(Boolean, default=True)
    notify_on_exit = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "_id": self.id,
            "child_user_id": self.child_user_id,
            "parent_user_id": self.parent_user_id,
            "name": self.name,
            "place_label": self.place_label,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "radius_meters": self.radius_meters,
            "zone_type": self.zone_type,
            "notify_on_enter": self.notify_on_enter,
            "notify_on_exit": self.notify_on_exit,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ZoneState(Base):
    """State tracking for geofence hysteresis state machine (T1-6)."""
    __tablename__ = "zone_state"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    zone_id = Column(String(64), index=True, nullable=False)
    child_user_id = Column(String(128), index=True, nullable=False)
    state = Column(String(32), default="UNKNOWN")  # 'INSIDE', 'OUTSIDE', 'UNKNOWN'
    consecutive_inside_count = Column(Integer, default=0)
    consecutive_outside_count = Column(Integer, default=0)
    last_transition_at = Column(DateTime, nullable=True)
    last_evaluated_at = Column(DateTime, default=datetime.utcnow)
    last_lat = Column(Float, nullable=True)
    last_lng = Column(Float, nullable=True)
    last_accuracy = Column(Float, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "zone_id": self.zone_id,
            "child_user_id": self.child_user_id,
            "state": self.state,
            "consecutive_inside_count": self.consecutive_inside_count,
            "consecutive_outside_count": self.consecutive_outside_count,
            "last_transition_at": self.last_transition_at.isoformat() if self.last_transition_at else None,
            "last_evaluated_at": self.last_evaluated_at.isoformat() if self.last_evaluated_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class EventLog(Base):
    """Unified safety and monitoring events delivery & audit log (T2-1)."""
    __tablename__ = "events"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    event_type = Column(String(64), index=True, nullable=False)  # 'ZONE_ENTER', 'ZONE_EXIT', 'SOS', 'BATTERY_LOW', 'SILENT_PHONE', 'LATE_ARRIVAL', 'ROUTE_DEVIATION', 'STOPPAGE', 'SAFE_CHECKIN'
    child_user_id = Column(String(128), index=True, nullable=False)
    parent_user_id = Column(String(128), index=True, nullable=True)
    title = Column(String(255), nullable=False)
    body = Column(Text, nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    accuracy = Column(Float, nullable=True)
    metadata_json = Column(JSON, default=dict)
    fcm_sent = Column(Boolean, default=False)
    fcm_message_id = Column(String(128), nullable=True)
    delivery_status = Column(String(32), default="sent")  # 'sent', 'suppressed_cooldown', 'suppressed_preference', 'failed'
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "event_type": self.event_type,
            "child_user_id": self.child_user_id,
            "parent_user_id": self.parent_user_id,
            "title": self.title,
            "body": self.body,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "accuracy": self.accuracy,
            "metadata": self.metadata_json or {},
            "fcm_sent": self.fcm_sent,
            "fcm_message_id": self.fcm_message_id,
            "delivery_status": self.delivery_status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class NotificationPref(Base):
    """Parent notification preference matrix per child (T2-1)."""
    __tablename__ = "notification_prefs"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    parent_user_id = Column(String(128), index=True, nullable=False)
    child_user_id = Column(String(128), index=True, nullable=False)
    disabled_types = Column(JSON, default=list)
    sos_alerts_enabled = Column(Boolean, default=True)
    battery_alerts_enabled = Column(Boolean, default=True)
    zone_alerts_enabled = Column(Boolean, default=True)
    deviation_alerts_enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "parent_user_id": self.parent_user_id,
            "child_user_id": self.child_user_id,
            "disabled_types": self.disabled_types or [],
            "sos_alerts_enabled": self.sos_alerts_enabled,
            "battery_alerts_enabled": self.battery_alerts_enabled,
            "zone_alerts_enabled": self.zone_alerts_enabled,
            "deviation_alerts_enabled": self.deviation_alerts_enabled,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class DeviceToken(Base):
    """FCM and APNs device token registry for push delivery (T2-1, T2-2)."""
    __tablename__ = "device_tokens"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    user_id = Column(String(128), index=True, nullable=False)
    token = Column(String(512), unique=True, index=True, nullable=False)
    platform = Column(String(32), default="android")  # 'android' | 'ios'
    is_active = Column(Boolean, default=True)
    device_model = Column(String(128), default="")
    app_version = Column(String(64), default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "token": self.token,
            "platform": self.platform,
            "is_active": self.is_active,
            "device_model": self.device_model,
            "app_version": self.app_version,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ConsentRecord(Base):
    """Verifiable consent tracking for minors (<18) and adults (P-1)."""
    __tablename__ = "consent_records"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    child_user_id = Column(String(128), index=True, nullable=False)
    parent_user_id = Column(String(128), index=True, nullable=False)
    consent_type = Column(String(64), default="parental_live_location")  # 'parental_live_location', 'adult_temporary', 'adult_continuous'
    is_minor = Column(Boolean, default=True)
    parent_verified = Column(Boolean, default=True)
    consented_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)  # Set for temporary shares
    revoked_at = Column(DateTime, nullable=True)
    revoked_by = Column(String(128), nullable=True)
    status = Column(String(32), default="active")  # 'active', 'revoked', 'expired'
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "child_user_id": self.child_user_id,
            "parent_user_id": self.parent_user_id,
            "consent_type": self.consent_type,
            "is_minor": self.is_minor,
            "parent_verified": self.parent_verified,
            "consented_at": self.consented_at.isoformat() if self.consented_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "revoked_at": self.revoked_at.isoformat() if self.revoked_at else None,
            "revoked_by": self.revoked_by,
            "status": self.status,
            "metadata": self.metadata_json or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class CommunityCircle(Base):
    __tablename__ = "community_circles"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    name = Column(String(128), nullable=False)
    description = Column(Text, default="")
    category = Column(String(64), default="Safety Watch")
    is_public = Column(Boolean, default=True)
    invite_code = Column(String(32), unique=True, index=True, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    address = Column(String(255), default="")
    city_name = Column(String(128), default="Nanded")
    city_id = Column(String(64), nullable=True)
    avatar_color = Column(String(32), default="#4F46E5")
    icon_url = Column(Text, default="")
    creator_id = Column(String(128), index=True, nullable=False)
    creator_name = Column(String(128), default="")
    creator_avatar = Column(Text, default="")
    member_count = Column(Integer, default=1)
    status = Column(String(32), default="active")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "circle_id": self.id,
            "name": self.name,
            "description": self.description or "",
            "category": self.category or "Safety Watch",
            "is_public": bool(self.is_public),
            "invite_code": self.invite_code or "",
            "latitude": self.latitude,
            "longitude": self.longitude,
            "address": self.address or "",
            "city_name": self.city_name or "",
            "city_id": self.city_id or "",
            "avatar_color": self.avatar_color or "#4F46E5",
            "icon_url": self.icon_url or "",
            "creator_id": self.creator_id,
            "creator_name": self.creator_name or "",
            "creator_avatar": self.creator_avatar or "",
            "member_count": self.member_count or 1,
            "status": self.status or "active",
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

class CircleMember(Base):
    __tablename__ = "circle_members"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    circle_id = Column(String(64), ForeignKey("community_circles.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    user_name = Column(String(128), default="")
    user_avatar = Column(Text, default="")
    role = Column(String(32), default="member")
    joined_at = Column(DateTime, default=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "circle_id": self.circle_id,
            "user_id": self.user_id,
            "user_name": self.user_name or "",
            "user_avatar": self.user_avatar or "",
            "role": self.role or "member",
            "joined_at": self.joined_at.isoformat() if self.joined_at else None,
        }


class FriendGroup(Base):
    __tablename__ = "friend_groups"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    name = Column(String(128), nullable=False)
    description = Column(Text, default="")
    avatar_url = Column(Text, default="")
    creator_id = Column(String(128), index=True, nullable=False)
    member_count = Column(Integer, default=1)
    status = Column(String(32), default="active")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "group_id": self.id,
            "name": self.name,
            "description": self.description or "",
            "avatar_url": self.avatar_url or "",
            "creator_id": self.creator_id,
            "member_count": self.member_count or 1,
            "status": self.status or "active",
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class GroupMember(Base):
    __tablename__ = "group_members"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    group_id = Column(String(64), ForeignKey("friend_groups.id", ondelete="CASCADE"), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    user_name = Column(String(128), default="")
    user_avatar = Column(Text, default="")
    role = Column(String(32), default="member")  # 'admin', 'member'
    joined_at = Column(DateTime, default=datetime.utcnow)
    muted_until = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_group_members_group_user", "group_id", "user_id", unique=True),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "group_id": self.group_id,
            "user_id": self.user_id,
            "user_name": self.user_name or "",
            "user_avatar": self.user_avatar or "",
            "role": self.role or "member",
            "joined_at": self.joined_at.isoformat() if self.joined_at else None,
            "is_muted": bool(self.muted_until and self.muted_until > datetime.utcnow()),
        }


class ConversationReadState(Base):
    __tablename__ = "conversation_read_states"

    id = Column(String(64), primary_key=True, default=generate_uuid)
    room_id = Column(String(128), index=True, nullable=False)
    user_id = Column(String(128), index=True, nullable=False)
    last_read_message_id = Column(String(64), nullable=True)
    last_read_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index("ix_conv_read_room_user", "room_id", "user_id", unique=True),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "room_id": self.room_id,
            "user_id": self.user_id,
            "last_read_message_id": self.last_read_message_id,
            "last_read_at": self.last_read_at.isoformat() if self.last_read_at else None,
        }



