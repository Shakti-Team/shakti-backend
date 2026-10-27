"""
Location Service (PostgreSQL + Redis)
Handles: Real-time Live location state management, GPS validation,
monotonic sequencing, presence-aware freshness policies (LIVE/STALE/OFFLINE/RECONNECTING),
authorized receiver broadcasting, geofences, and 7-day route history with smoothing.
"""
import logging
import math
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any, Union

from sqlalchemy import select, update, delete, and_, or_, desc, func
from app.database import get_db_context
from app.cache import cache_service, CacheKeys
from app.config import settings
from app.models.sql_models import (
    User,
    Guardian,
    Connection,
    LiveLocation,
    LocationHistory,
    LocationPermission,
    LocationPoint,
    Zone,
    ZoneState,
    ConsentRecord,
    EventLog
)
from app.services.geocoding_service import geocoding_service

logger = logging.getLogger(__name__)



def _haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculates great-circle distance between two GPS coordinates in meters."""
    R = 6371000.0  # Earth radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * R * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _parse_utc_datetime(dt_val: Optional[Union[datetime, str]]) -> datetime:
    if not dt_val:
        return datetime.utcnow()
    if isinstance(dt_val, datetime):
        if dt_val.tzinfo is not None:
            return dt_val.astimezone(timezone.utc).replace(tzinfo=None)
        return dt_val
    if isinstance(dt_val, str):
        try:
            cleaned = dt_val.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(cleaned)
            if parsed.tzinfo is not None:
                return parsed.astimezone(timezone.utc).replace(tzinfo=None)
            return parsed
        except Exception:
            return datetime.utcnow()
    return datetime.utcnow()


class LocationService:

    def __init__(self):
        # In-memory fallback dictionary if Redis is temporarily offline: user_id -> dict
        self._memory_live_state: Dict[str, Dict[str, Any]] = {}
        # High-speed in-memory cache for user metadata to avoid DB SELECT on every live ping (1000+ users scaling)
        self._user_meta_cache: Dict[str, Dict[str, Any]] = {}
        # Write-behind persistence throttle: user_id -> { "time": datetime, "lat": float, "lng": float, "battery": int, "status": str }
        self._last_db_persist: Dict[str, Dict[str, Any]] = {}
        # Safety checks throttle: user_id -> { "time": datetime, "lat": float, "lng": float }
        self._last_safety_check: Dict[str, Dict[str, Any]] = {}

    def _determine_freshness_status(
        self,
        captured_at: datetime,
        is_socket_connected: bool,
    ) -> tuple[str, bool, str]:
        """
        Determines the explicit location state:
        LIVE | STALE | OFFLINE | RECONNECTING | LOCATION_UNAVAILABLE
        """
        now = datetime.utcnow()
        diff = max(0.0, (now - captured_at).total_seconds())

        # 1. Fresh GPS fix within live threshold (< 60s) is considered LIVE
        if diff <= settings.LOCATION_LIVE_THRESHOLD_SECONDS:
            return "live", True, "🟢 Live Now"

        # 2. GPS fix is older than live threshold
        if is_socket_connected and diff <= settings.LOCATION_STALE_THRESHOLD_SECONDS:
            mins = max(1, int(diff // 60))
            return "stale", False, f"🟡 Stale Signal — Last updated {mins}m ago"

        # 3. Older fix or device disconnected
        if diff < 60:
            return "offline", False, f"⚪ Offline — Last seen {int(diff)}s ago"
        elif diff < 3600:
            mins = max(1, int(diff // 60))
            return "offline", False, f"⚪ Offline — Last seen {mins}m ago"
        elif diff < 86400:
            hrs = int(diff // 3600)
            return "offline", False, f"⚪ Offline — Last seen {hrs}h ago"
        else:
            days = int(diff // 86400)
            return "offline", False, f"⚪ Offline — Last seen {days}d ago"

    async def _resolve_place_label(self, child_id: str, lat: float, lng: float) -> Optional[str]:
        """Matches current location against child's configured Safe/Restricted zones."""
        try:
            async with get_db_context() as session:
                stmt = select(Zone).where(Zone.child_user_id == child_id)
                res = await session.execute(stmt)
                zones = res.scalars().all()
                for z in zones:
                    dist = _haversine_distance_meters(lat, lng, z.latitude, z.longitude)
                    if dist <= (z.radius_meters or 100.0):
                        return z.place_label or z.name
        except Exception:
            pass
        return None

    async def update_live_location(
        self,
        user_id: str,
        lat: float,
        lng: float,
        battery: int = 100,
        expires_in_minutes: int = 60,
        speed: Optional[float] = None,
        accuracy: Optional[float] = None,
        bearing: Optional[float] = None,
        heading: Optional[float] = None,
        network_type: Optional[str] = "unknown",
        activity: Optional[str] = "unknown",
        client_ts: Optional[int] = None,
        address_short: Optional[str] = None,
        place_label: Optional[str] = None,
        captured_at: Optional[Union[datetime, str]] = None,
        status: Optional[str] = "live",
        sequence: Optional[int] = 0,
        tracking_session_id: Optional[str] = None,
        is_mock: Optional[bool] = False,
    ) -> Dict[str, Any]:
        """
        Authoritative entry point for live GPS samples (T1-1, T1-4, T4-3).
        Validates timestamps, monotonic sequence, and GPS plausibility.
        Enriches with server-side reverse geocoding & place labels.
        Updates in-memory/Redis state for 0-latency live streaming,
        then asynchronously persists to durable storage.
        """
        server_received_at = datetime.utcnow()
        captured_dt = _parse_utc_datetime(captured_at)
        expires_at = server_received_at + timedelta(minutes=expires_in_minutes)
        recorded_date = server_received_at.strftime("%Y-%m-%d")

        resolved_heading = float(heading) if heading is not None else (float(bearing) if bearing is not None else 0.0)
        resolved_client_ts = int(client_ts) if client_ts is not None else int(captured_dt.timestamp() * 1000)

        # Resolve canonical user ID & user metadata (Cached in-memory to prevent DB bottleneck for 1000+ users)
        cached_meta = self._user_meta_cache.get(user_id)
        if cached_meta and (server_received_at - cached_meta["cached_at"]).total_seconds() < 900:
            canonical_uid = cached_meta["canonical_uid"]
            name = cached_meta["name"]
            profile_pic = cached_meta["profile_pic"]
        else:
            async with get_db_context() as session:
                u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
                u_res = await session.execute(u_stmt)
                user_obj = u_res.scalars().first()
                canonical_uid = (user_obj.firebase_uid or user_obj.id) if user_obj else user_id
                name = (user_obj.name or f"{user_obj.first_name or ''} {user_obj.last_name or ''}".strip() or user_obj.username or "User") if user_obj else "User"
                profile_pic = (user_obj.profile_picture_url or "") if user_obj else ""
                meta_entry = {
                    "canonical_uid": canonical_uid,
                    "name": name,
                    "profile_pic": profile_pic,
                    "cached_at": server_received_at,
                }
                self._user_meta_cache[user_id] = meta_entry
                if canonical_uid != user_id:
                    self._user_meta_cache[canonical_uid] = meta_entry

        # ── 1. Check existing state for Monotonicity & GPS Jump validation ──
        existing_state = await self._get_cached_state(canonical_uid)
        prev_lat = existing_state.get("latitude") if existing_state else None
        prev_lng = existing_state.get("longitude") if existing_state else None
        prev_addr = existing_state.get("address_short") if existing_state else None

        if existing_state:
            prev_captured_str = existing_state.get("captured_at")
            if prev_captured_str:
                prev_captured_dt = _parse_utc_datetime(prev_captured_str)
                # Check for delayed out-of-order packets (allow 2.5s jitter tolerance for rapid parallel bursts)
                time_lag_seconds = (prev_captured_dt - captured_dt).total_seconds()
                if time_lag_seconds > 2.5:
                    logger.debug(
                        f"Discarding genuinely outdated live GPS packet for {canonical_uid}: "
                        f"captured_at ({captured_dt}) < existing ({prev_captured_dt}) by {time_lag_seconds:.2f}s"
                    )
                    # Write to history only, do NOT overwrite active live state!
                    await self._append_to_history(canonical_uid, lat, lng, speed, battery, captured_dt, recorded_date)
                    return existing_state

            # Sequence check (if session matches)
            prev_session = existing_state.get("tracking_session_id")
            prev_seq = existing_state.get("sequence") or 0
            if tracking_session_id and prev_session == tracking_session_id and sequence is not None:
                if sequence < prev_seq:
                    logger.warning(
                        f"⚠️ Discarding out-of-sequence packet for {canonical_uid}: seq {sequence} < {prev_seq}"
                    )
                    await self._append_to_history(canonical_uid, lat, lng, speed, battery, captured_dt, recorded_date)
                    return existing_state

            # GPS Teleportation / Jump validation:
            if prev_lat is not None and prev_lng is not None and prev_captured_str:
                prev_captured_dt = _parse_utc_datetime(prev_captured_str)
                delta_seconds = max(0.5, (captured_dt - prev_captured_dt).total_seconds())
                dist_meters = _haversine_distance_meters(prev_lat, prev_lng, lat, lng)
                implied_speed_mps = dist_meters / delta_seconds

                # If implied speed > 60 m/s (~216 km/h) and accuracy is poor (> 60m), flag as unreliable jump
                if implied_speed_mps > settings.LOCATION_MAX_SPEED_MPS and (accuracy or 0) > 60.0:
                    logger.warning(
                        f"⚠️ GPS Jump rejected for {canonical_uid}: {dist_meters:.1f}m in {delta_seconds:.1f}s "
                        f"({implied_speed_mps:.1f} m/s) with poor accuracy ({accuracy}m)"
                    )
                    return existing_state

        # ── 2. Reverse Geocoding with Geohash Cache & Zone Place Matching (T1-4) ──
        if not address_short:
            try:
                address_short = await geocoding_service.get_address(
                    lat, lng, prev_lat=prev_lat, prev_lng=prev_lng, prev_address=prev_addr
                )
            except Exception as ge:
                logger.debug(f"Reverse geocode lookup warning: {ge}")
                address_short = prev_addr or f"Near {lat:.4f}, {lng:.4f}"

        if not place_label:
            place_label = await self._resolve_place_label(canonical_uid, lat, lng)

        from app.services.realtime_service import realtime_service
        is_online = realtime_service.is_user_online(canonical_uid)
        computed_status, is_live, status_text = self._determine_freshness_status(captured_dt, is_online)

        # ── 3. Construct Canonical Location Record (T1-1) ──
        loc_record = {
            "user_id": canonical_uid,
            "name": name,
            "username": name,
            "profile_picture_url": profile_pic,
            "latitude": float(lat),
            "longitude": float(lng),
            "lat": float(lat),
            "lng": float(lng),
            "battery": int(battery) if battery is not None else 100,
            "speed": float(speed) if speed is not None else 0.0,
            "accuracy": float(accuracy) if accuracy is not None else 0.0,
            "bearing": resolved_heading,
            "heading": resolved_heading,
            "network_type": network_type or "unknown",
            "activity": activity or "unknown",
            "client_ts": resolved_client_ts,
            "address_short": address_short,
            "place_label": place_label,
            "status": computed_status,
            "sequence": int(sequence) if sequence is not None else 0,
            "tracking_session_id": tracking_session_id,
            "is_mock": bool(is_mock),
            "captured_at": captured_dt.isoformat(),
            "server_received_at": server_received_at.isoformat(),
            "last_seen_at": server_received_at.isoformat(),
            "last_seen": server_received_at.isoformat(),
            "is_live": is_live,
            "is_online": is_online,
            "status_text": status_text,
            "timestamp": captured_dt.isoformat(),
        }

        # ── 4. Update Redis & Local Memory (Fast In-Memory State) ──
        await self._set_cached_state(canonical_uid, loc_record)

        # ── 5. Real-time Broadcast to Socket.IO room & WebSocket Receivers (0ms DB Latency) ──
        asyncio.create_task(self._broadcast_to_receivers(canonical_uid, loc_record))

        # ── 6. Asynchronous DB Writes (Throttled Write-Behind: 95% DB Load Reduction for 1000+ Users) ──
        prev_persist = self._last_db_persist.get(canonical_uid)
        need_db_persist = False
        if not prev_persist:
            need_db_persist = True
        else:
            time_since_db = (server_received_at - prev_persist["time"]).total_seconds()
            dist_moved_db = _haversine_distance_meters(prev_persist["lat"], prev_persist["lng"], lat, lng)
            battery_diff = abs((battery or 100) - prev_persist.get("battery", battery or 100))
            status_changed = (computed_status != prev_persist.get("status"))

            # Persist to database if:
            # 1. User physically moved >= 15 meters
            # 2. Or >= 60 seconds have elapsed (periodic heartbeat/history breadcrumb)
            # 3. Or critical state change (SOS/emergency, battery drop >= 5%, or status change)
            if dist_moved_db >= 15.0 or time_since_db >= 60.0 or status_changed or battery_diff >= 5:
                need_db_persist = True

        if need_db_persist:
            self._last_db_persist[canonical_uid] = {
                "time": server_received_at,
                "lat": float(lat),
                "lng": float(lng),
                "battery": battery,
                "status": computed_status,
            }
            asyncio.create_task(
                self._persist_to_db(
                    canonical_uid, lat, lng, battery, speed, accuracy, resolved_heading,
                    network_type, activity, resolved_client_ts, address_short, place_label,
                    computed_status, sequence, tracking_session_id, is_mock,
                    captured_dt, expires_at, server_received_at, recorded_date
                )
            )

        # ── 7. Parental Geofence, Active Trip & Battery Alerts (Throttled Non-blocking) ──
        prev_safety = self._last_safety_check.get(canonical_uid)
        need_safety_check = False
        if not prev_safety:
            need_safety_check = True
        else:
            time_since_safety = (server_received_at - prev_safety["time"]).total_seconds()
            dist_moved_safety = _haversine_distance_meters(prev_safety["lat"], prev_safety["lng"], lat, lng)
            if dist_moved_safety >= 15.0 or time_since_safety >= 45.0:
                need_safety_check = True

        if need_safety_check:
            self._last_safety_check[canonical_uid] = {
                "time": server_received_at,
                "lat": float(lat),
                "lng": float(lng),
            }
            from app.services.parental_service import check_geofences, check_active_trip
            asyncio.create_task(check_geofences(canonical_uid, lat, lng, accuracy))
            asyncio.create_task(check_active_trip(canonical_uid, lat, lng, speed))

        if battery is not None and battery >= 0:
            last_bat = self._last_safety_check.get(f"bat_{canonical_uid}")
            if last_bat is None or abs(battery - last_bat) >= 5 or battery <= 20:
                self._last_safety_check[f"bat_{canonical_uid}"] = battery
                from app.services.parental_service import check_battery
                asyncio.create_task(check_battery(canonical_uid, battery, lat=lat, lng=lng, address=address_short))

        return loc_record

    async def get_cached_location(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves active live location from Redis, falling back to local memory."""
        return await self._get_cached_state(user_id)

    async def _get_cached_state(self, user_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves active live location from Redis, falling back to memory."""
        try:
            cached = await cache_service.get(CacheKeys.user_live_location(user_id))
            if cached and isinstance(cached, dict):
                return cached
        except Exception as e:
            logger.debug(f"Redis get live location fallback: {e}")
        return self._memory_live_state.get(user_id)

    async def _set_cached_state(self, user_id: str, record: Dict[str, Any]):
        """Sets active live location in Redis (1hr TTL) and memory."""
        self._memory_live_state[user_id] = record
        try:
            await cache_service.set(CacheKeys.user_live_location(user_id), record, ttl=3600)
        except Exception as e:
            logger.debug(f"Redis set live location fallback: {e}")

    async def _append_to_history(
        self,
        user_id: str,
        lat: float,
        lng: float,
        speed: Optional[float],
        battery: int,
        timestamp: datetime,
        recorded_date: str
    ):
        try:
            async with get_db_context() as session:
                history_entry = LocationHistory(
                    user_id=user_id,
                    latitude=lat,
                    longitude=lng,
                    speed=speed,
                    battery=battery,
                    timestamp=timestamp,
                    recorded_date=recorded_date
                )
                session.add(history_entry)
                await session.commit()
        except Exception as e:
            logger.warning(f"Error appending location history: {e}")

    async def _persist_to_db(
        self,
        canonical_uid: str,
        lat: float,
        lng: float,
        battery: int,
        speed: Optional[float],
        accuracy: Optional[float],
        heading: Optional[float],
        network_type: Optional[str],
        activity: Optional[str],
        client_ts: Optional[int],
        address_short: Optional[str],
        place_label: Optional[str],
        status: str,
        sequence: Optional[int],
        tracking_session_id: Optional[str],
        is_mock: Optional[bool],
        captured_dt: datetime,
        expires_at: datetime,
        now: datetime,
        recorded_date: str
    ):
        try:
            async with get_db_context() as session:
                # 1. Insert into location_points telemetry table (T1-1, T4-3)
                point_entry = LocationPoint(
                    user_id=canonical_uid,
                    lat=lat,
                    lng=lng,
                    accuracy=accuracy or 0.0,
                    speed=speed or 0.0,
                    heading=heading or 0.0,
                    battery=battery,
                    network_type=network_type or "unknown",
                    activity=activity or "unknown",
                    client_ts=client_ts or int(captured_dt.timestamp() * 1000),
                    address_short=address_short,
                    place_label=place_label,
                    sequence=sequence or 0,
                    tracking_session_id=tracking_session_id,
                    is_mock=bool(is_mock),
                    server_received_at=now,
                    recorded_date=recorded_date,
                    created_at=now
                )
                session.add(point_entry)

                # 2. Upsert LiveLocation
                stmt = select(LiveLocation).where(LiveLocation.user_id == canonical_uid)
                res = await session.execute(stmt)
                loc = res.scalars().first()
                if loc:
                    loc.latitude = lat
                    loc.longitude = lng
                    loc.battery = battery
                    loc.speed = speed
                    loc.accuracy = accuracy
                    loc.bearing = heading
                    loc.heading = heading
                    loc.network_type = network_type
                    loc.activity = activity
                    loc.client_ts = client_ts
                    loc.address_short = address_short
                    loc.place_label = place_label
                    loc.status = status
                    loc.sequence = sequence or 0
                    loc.tracking_session_id = tracking_session_id
                    loc.captured_at = captured_dt
                    loc.is_live = (status == "live")
                    loc.expires_at = expires_at
                    loc.last_seen = now
                    loc.updated_at = now
                else:
                    loc = LiveLocation(
                        user_id=canonical_uid,
                        latitude=lat,
                        longitude=lng,
                        battery=battery,
                        speed=speed,
                        accuracy=accuracy,
                        bearing=heading,
                        heading=heading,
                        network_type=network_type,
                        activity=activity,
                        client_ts=client_ts,
                        address_short=address_short,
                        place_label=place_label,
                        status=status,
                        sequence=sequence or 0,
                        tracking_session_id=tracking_session_id,
                        captured_at=captured_dt,
                        is_live=(status == "live"),
                        expires_at=expires_at,
                        last_seen=now,
                        updated_at=now
                    )
                    session.add(loc)

                # 3. Add to Location History
                history_entry = LocationHistory(
                    user_id=canonical_uid,
                    latitude=lat,
                    longitude=lng,
                    speed=speed,
                    battery=battery,
                    timestamp=captured_dt,
                    recorded_date=recorded_date
                )
                session.add(history_entry)
                await session.commit()
        except Exception as e:
            logger.warning(f"DB persist error in location_service: {e}")

    async def ingest_batch_locations(self, user_id: str, points: List[Dict[str, Any]]) -> int:
        """
        Batch ingest for SQLite offline queue (T4-3).
        Validates, sorts points by client_ts ascending, persists all points into location_points and history,
        and sets latest point as current live state.
        """
        if not points:
            return 0

        # Sort chronologically by client_ts
        sorted_points = sorted(points, key=lambda p: p.get("client_ts") or 0)
        now = datetime.utcnow()
        recorded_date = now.strftime("%Y-%m-%d")

        # Resolve user
        async with get_db_context() as session:
            u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            u_res = await session.execute(u_stmt)
            user_obj = u_res.scalars().first()
            canonical_uid = (user_obj.firebase_uid or user_obj.id) if user_obj else user_id

            for p in sorted_points:
                lat = float(p.get("lat") or p.get("latitude") or 0.0)
                lng = float(p.get("lng") or p.get("longitude") or 0.0)
                if lat == 0.0 and lng == 0.0:
                    continue

                c_ts = p.get("client_ts") or int(now.timestamp() * 1000)
                dt = datetime.utcfromtimestamp(c_ts / 1000.0) if c_ts > 1e11 else now
                
                point_entry = LocationPoint(
                    user_id=canonical_uid,
                    lat=lat,
                    lng=lng,
                    accuracy=float(p.get("accuracy") or 0.0),
                    speed=float(p.get("speed") or 0.0),
                    heading=float(p.get("heading") or p.get("bearing") or 0.0),
                    battery=int(p.get("battery") or 100),
                    network_type=p.get("network_type") or "offline",
                    activity=p.get("activity") or "unknown",
                    client_ts=c_ts,
                    address_short=p.get("address_short"),
                    place_label=p.get("place_label"),
                    sequence=int(p.get("sequence") or 0),
                    tracking_session_id=p.get("tracking_session_id"),
                    is_mock=bool(p.get("is_mock")),
                    server_received_at=now,
                    recorded_date=recorded_date,
                    created_at=dt
                )
                session.add(point_entry)

                history_entry = LocationHistory(
                    user_id=canonical_uid,
                    latitude=lat,
                    longitude=lng,
                    speed=float(p.get("speed") or 0.0),
                    battery=int(p.get("battery") or 100),
                    timestamp=dt,
                    recorded_date=recorded_date
                )
                session.add(history_entry)

            await session.commit()

        # Update live location with the latest point
        latest = sorted_points[-1]
        await self.update_live_location(
            user_id=canonical_uid,
            lat=float(latest.get("lat") or latest.get("latitude") or 0.0),
            lng=float(latest.get("lng") or latest.get("longitude") or 0.0),
            battery=int(latest.get("battery") or 100),
            speed=float(latest.get("speed") or 0.0),
            accuracy=float(latest.get("accuracy") or 0.0),
            heading=float(latest.get("heading") or latest.get("bearing") or 0.0),
            network_type=latest.get("network_type") or "unknown",
            activity=latest.get("activity") or "unknown",
            client_ts=latest.get("client_ts"),
            sequence=int(latest.get("sequence") or 0),
            tracking_session_id=latest.get("tracking_session_id"),
            status="live"
        )

        return len(sorted_points)

    async def mark_user_offline(self, user_id: str):
        """Called when a user's WebSocket disconnects or presence drops."""
        try:
            cached = await self._get_cached_state(user_id)
            if cached:
                cached["is_live"] = False
                cached["is_online"] = False
                cached["status"] = "offline"
                cached["status_text"] = "⚪ Offline — Last seen just now"
                cached["last_seen_at"] = datetime.utcnow().isoformat()
                cached["last_seen"] = cached["last_seen_at"]
                await self._set_cached_state(user_id, cached)

            async with get_db_context() as session:
                stmt = select(LiveLocation).where(LiveLocation.user_id == user_id)
                res = await session.execute(stmt)
                loc = res.scalars().first()
                if loc:
                    loc.is_live = False
                    loc.status = "offline"
                    loc.updated_at = datetime.utcnow()
                    await session.commit()
        except Exception as e:
            logger.debug(f"mark_user_offline error: {e}")

    async def _broadcast_to_receivers(self, user_id: str, loc_record: Dict[str, Any]):
        try:
            # 1. Broadcast to Socket.IO room child:{user_id} (Phase 1)
            try:
                from app.services.chat_socket import sio
                await sio.emit("location_update", loc_record, room=f"child:{user_id}")
            except Exception as se:
                logger.debug(f"Socket.IO room broadcast error: {se}")

            # 2. Personal WebSocket delivery to individual authorized connections
            from app.services.realtime_service import realtime_service
            receivers = await self.get_authorized_receivers(user_id)
            if not receivers:
                return

            broadcast_msg = {
                "type": "location",
                **loc_record,
                "sender_id": user_id,
            }
            for r_id in receivers:
                await realtime_service.send_personal_message(r_id, broadcast_msg)
        except Exception as e:
            logger.warning(f"Error broadcasting location to receivers: {e}")


    async def get_authorized_receivers(self, owner_id: str) -> List[str]:
        """Returns list of user_ids authorized to receive owner_id's location."""
        authorized = []
        async with get_db_context() as session:
            # Resolve owner canonical UIDs and aliases
            u_stmt = select(User).where(or_(User.firebase_uid == owner_id, User.id == owner_id))
            u_res = await session.execute(u_stmt)
            owner_user = u_res.scalars().first()
            owner_uids = {owner_id}
            if owner_user:
                if owner_user.firebase_uid:
                    owner_uids.add(owner_user.firebase_uid)
                if owner_user.id:
                    owner_uids.add(owner_user.id)

            # 1. Guardians (Parents always authorized to see child's location)
            g_stmt = select(Guardian).where(Guardian.child_id.in_(owner_uids))
            g_res = await session.execute(g_stmt)
            for g in g_res.scalars().all():
                authorized.append(g.guardian_id)

            # 2. Parent Connections: If owner is Child (user_id_2), Parent (user_id_1) is authorized.
            # Child is NEVER authorized to receive Parent's location!
            c_stmt = select(Connection).where(
                and_(
                    Connection.user_id_2.in_(owner_uids),
                    Connection.connection_type.in_(["parent", "guardian"])
                )
            )
            c_res = await session.execute(c_stmt)
            for c in c_res.scalars().all():
                authorized.append(c.user_id_1)

            # 3. Friends who have an ACTIVE Friend Connection (excluding parent/guardian) AND are in LocationPermission.shared_with
            p_stmt = select(LocationPermission).where(
                LocationPermission.owner_id.in_(owner_uids),
                LocationPermission.enabled == True
            )
            p_res = await session.execute(p_stmt)
            perm = p_res.scalars().first()
            if perm and perm.shared_with:
                conn_stmt = select(Connection).where(
                    or_(Connection.user_id_1.in_(owner_uids), Connection.user_id_2.in_(owner_uids))
                )
                conn_res = await session.execute(conn_stmt)
                active_connections = conn_res.scalars().all()
                active_connected_user_ids = set()
                for c in active_connections:
                    other_id = c.user_id_2 if c.user_id_1 in owner_uids else c.user_id_1
                    active_connected_user_ids.add(other_id)
                    ou_stmt = select(User).where(or_(User.firebase_uid == other_id, User.id == other_id))
                    ou = (await session.execute(ou_stmt)).scalars().first()
                    if ou:
                        if ou.firebase_uid:
                            active_connected_user_ids.add(ou.firebase_uid)
                        if ou.id:
                            active_connected_user_ids.add(ou.id)

                for peer in perm.shared_with:
                    if peer in active_connected_user_ids:
                        authorized.append(peer)

        # Exclude self and deduplicate
        return list(set(r for r in authorized if r not in owner_uids))

    async def get_allowed_locations(self, requester_id: str) -> List[Dict[str, Any]]:
        """Returns live/last-known locations of users who have authorized requester_id."""
        allowed_targets = []
        async with get_db_context() as session:
            # Resolve requester canonical UIDs and aliases
            u_stmt = select(User).where(or_(User.firebase_uid == requester_id, User.id == requester_id))
            u_res = await session.execute(u_stmt)
            requester_user = u_res.scalars().first()
            requester_uids = {requester_id}
            if requester_user:
                if requester_user.firebase_uid:
                    requester_uids.add(requester_user.firebase_uid)
                if requester_user.id:
                    requester_uids.add(requester_user.id)

            # 1. Children where requester_id is guardian (Parents see 24x7)
            g_stmt = select(Guardian).where(Guardian.guardian_id.in_(requester_uids))
            g_res = await session.execute(g_stmt)
            for g in g_res.scalars().all():
                allowed_targets.append(g.child_id)

            # 2. Family / Parent Connections
            c_stmt = select(Connection).where(
                and_(
                    or_(Connection.user_id_1.in_(requester_uids), Connection.user_id_2.in_(requester_uids)),
                    Connection.connection_type.in_(["parent", "guardian", "family"])
                )
            )
            c_res = await session.execute(c_stmt)
            for c in c_res.scalars().all():
                if c.user_id_1 in requester_uids:
                    # Requester is Parent, other is Child -> 24x7 monitoring
                    allowed_targets.append(c.user_id_2)
                elif c.user_id_2 in requester_uids:
                    # Requester is Child, other is Parent -> ONLY if Parent explicitly granted permission
                    parent_id = c.user_id_1
                    pu_stmt = select(User).where(or_(User.firebase_uid == parent_id, User.id == parent_id))
                    pu = (await session.execute(pu_stmt)).scalars().first()
                    parent_uids = {parent_id}
                    if pu:
                        if pu.firebase_uid:
                            parent_uids.add(pu.firebase_uid)
                        if pu.id:
                            parent_uids.add(pu.id)
                    p_stmt = select(LocationPermission).where(
                        LocationPermission.owner_id.in_(parent_uids),
                        LocationPermission.enabled == True
                    )
                    perm = (await session.execute(p_stmt)).scalars().first()
                    if perm and perm.shared_with and any(r in perm.shared_with for r in requester_uids):
                        allowed_targets.append(parent_id)

            # 3. Friends who have an ACTIVE Connection AND explicitly granted permission to requester
            conn_stmt = select(Connection).where(
                and_(
                    or_(Connection.user_id_1.in_(requester_uids), Connection.user_id_2.in_(requester_uids)),
                    Connection.connection_type.notin_(["parent", "guardian"])
                )
            )
            conn_res = await session.execute(conn_stmt)
            for c in conn_res.scalars().all():
                friend_id = c.user_id_2 if c.user_id_1 in requester_uids else c.user_id_1
                fu_stmt = select(User).where(or_(User.firebase_uid == friend_id, User.id == friend_id))
                fu = (await session.execute(fu_stmt)).scalars().first()
                friend_uids = {friend_id}
                if fu:
                    if fu.firebase_uid:
                        friend_uids.add(fu.firebase_uid)
                    if fu.id:
                        friend_uids.add(fu.id)

                p_stmt = select(LocationPermission).where(
                    LocationPermission.owner_id.in_(friend_uids),
                    LocationPermission.enabled == True
                )
                p_res = await session.execute(p_stmt)
                perm = p_res.scalars().first()
                if perm and perm.shared_with:
                    if any(r in perm.shared_with for r in requester_uids):
                        allowed_targets.append(friend_id)

            # Ensure requester themself is never included
            allowed_targets = list(set(t for t in allowed_targets if t not in requester_uids))
            locations = []

            from app.services.realtime_service import realtime_service

            for target_id in allowed_targets:
                if target_id in requester_uids:
                    continue

                tu_stmt = select(User).where(or_(User.firebase_uid == target_id, User.id == target_id))
                tu = (await session.execute(tu_stmt)).scalars().first()
                tu_uids = {target_id}
                if tu:
                    if tu.firebase_uid:
                        tu_uids.add(tu.firebase_uid)
                    if tu.id:
                        tu_uids.add(tu.id)

                if tu_uids & requester_uids:
                    continue

                # 1. Try in-memory / Redis state first across all aliases
                cached = None
                for candidate_uid in tu_uids:
                    cached = await self._get_cached_state(candidate_uid)
                    if cached:
                        break

                if cached:
                    c_uid = cached.get("user_id") or cached.get("sender_id")
                    if c_uid and c_uid in requester_uids:
                        continue
                    is_online = any(realtime_service.is_user_online(u) for u in tu_uids)
                    cap_dt = _parse_utc_datetime(cached.get("captured_at") or cached.get("last_seen"))
                    status, is_live, status_text = self._determine_freshness_status(cap_dt, is_online)
                    cached["status"] = status
                    cached["is_live"] = is_live
                    cached["is_online"] = is_online
                    cached["status_text"] = status_text
                    if tu:
                        cached["name"] = cached.get("name") or tu.name or tu.username or "User"
                        cached["username"] = tu.username or cached.get("username") or ""
                        cached["profile_picture_url"] = cached.get("profile_picture_url") or tu.profile_picture_url or ""
                    locations.append(cached)
                    continue

                # 2. DB Fallback
                loc_stmt = select(LiveLocation).where(LiveLocation.user_id.in_(tu_uids))
                loc_res = await session.execute(loc_stmt)
                loc = loc_res.scalars().first()
                if loc:
                    loc_dict = loc.to_dict()
                    if tu:
                        loc_dict["name"] = tu.name or f"{tu.first_name or ''} {tu.last_name or ''}".strip() or tu.username or "Protected User"
                        loc_dict["username"] = tu.username or loc_dict["name"]
                        loc_dict["profile_picture_url"] = tu.profile_picture_url or ""

                    is_online = realtime_service.is_user_online(target_id)
                    last_dt = loc.captured_at or loc.last_seen or loc.updated_at
                    cap_dt = _parse_utc_datetime(last_dt)
                    status, is_live, status_text = self._determine_freshness_status(cap_dt, is_online)
                    loc_dict["status"] = status
                    loc_dict["is_live"] = is_live
                    loc_dict["is_online"] = is_online
                    loc_dict["status_text"] = status_text
                    locations.append(loc_dict)

            return locations

    async def get_user_live_location(self, target_user_id: str, requester_id: str) -> Optional[Dict[str, Any]]:
        """
        Securely returns live or last-known location for a specific target user.
        Strictly verifies authorization and computes active freshness.
        """
        async with get_db_context() as session:
            # Resolve canonical user IDs and all aliases
            t_stmt = select(User).where(or_(User.firebase_uid == target_user_id, User.id == target_user_id))
            t_user = (await session.execute(t_stmt)).scalars().first()
            canonical_target = (t_user.firebase_uid or t_user.id) if t_user else target_user_id
            t_uids = {target_user_id, canonical_target}
            if t_user:
                if t_user.firebase_uid:
                    t_uids.add(t_user.firebase_uid)
                if t_user.id:
                    t_uids.add(t_user.id)

            r_stmt = select(User).where(or_(User.firebase_uid == requester_id, User.id == requester_id))
            r_user = (await session.execute(r_stmt)).scalars().first()
            canonical_requester = (r_user.firebase_uid or r_user.id) if r_user else requester_id
            r_uids = {requester_id, canonical_requester}
            if r_user:
                if r_user.firebase_uid:
                    r_uids.add(r_user.firebase_uid)
                if r_user.id:
                    r_uids.add(r_user.id)

            is_authorized = bool(t_uids.intersection(r_uids))

            if not is_authorized:
                # Check guardian link: Requester is Guardian, Target is Child (Child NEVER authorized to see Guardian)
                g_stmt = select(Guardian).where(
                    and_(Guardian.guardian_id.in_(r_uids), Guardian.child_id.in_(t_uids))
                )
                if (await session.execute(g_stmt)).scalars().first():
                    is_authorized = True

            if not is_authorized:
                # Check family/parent connection: Requester is Parent (user_id_1), Target is Child (user_id_2)
                c_stmt = select(Connection).where(
                    and_(
                        Connection.user_id_1.in_(r_uids),
                        Connection.user_id_2.in_(t_uids),
                        Connection.connection_type.in_(["parent", "guardian"])
                    )
                )
                if (await session.execute(c_stmt)).scalars().first():
                    is_authorized = True

            if not is_authorized:
                # Check confirmed active friend connection (NOT parent/guardian) AND explicit location permission
                c_stmt = select(Connection).where(
                    and_(
                        or_(
                            and_(Connection.user_id_1.in_(r_uids), Connection.user_id_2.in_(t_uids)),
                            and_(Connection.user_id_1.in_(t_uids), Connection.user_id_2.in_(r_uids)),
                        ),
                        Connection.connection_type.notin_(["parent", "guardian"])
                    )
                )
                conn = (await session.execute(c_stmt)).scalars().first()
                if conn:
                    p_stmt = select(LocationPermission).where(
                        LocationPermission.owner_id.in_(t_uids),
                        LocationPermission.enabled == True
                    )
                    perm = (await session.execute(p_stmt)).scalars().first()
                    if perm and perm.shared_with and any(r in perm.shared_with for r in r_uids):
                        is_authorized = True

            if not is_authorized:
                raise ValueError("Location sharing is currently off or unauthorized for this user")

            from app.services.realtime_service import realtime_service
            is_online = realtime_service.is_user_online(canonical_target)

            # 1. Fast path: In-memory / Redis cache across all aliases
            cached = None
            for candidate_uid in t_uids:
                cached = await self._get_cached_state(candidate_uid)
                if cached:
                    break

            if cached:
                cap_dt = _parse_utc_datetime(cached.get("captured_at") or cached.get("last_seen"))
                status, is_live, status_text = self._determine_freshness_status(cap_dt, is_online)
                cached["status"] = status
                cached["is_live"] = is_live
                cached["is_online"] = is_online
                cached["status_text"] = status_text
                if t_user:
                    cached["name"] = cached.get("name") or t_user.name or t_user.username or "User"
                    cached["username"] = t_user.username or cached.get("username") or ""
                    cached["profile_picture_url"] = cached.get("profile_picture_url") or t_user.profile_picture_url or ""
                return cached

            # 2. Database path
            loc_stmt = select(LiveLocation).where(LiveLocation.user_id.in_(t_uids))
            loc = (await session.execute(loc_stmt)).scalars().first()
            if not loc:
                return None

            loc_dict = loc.to_dict()
            if t_user:
                loc_dict["name"] = t_user.name or f"{t_user.first_name or ''} {t_user.last_name or ''}".strip() or t_user.username or "User"
                loc_dict["username"] = t_user.username or loc_dict["name"]
                loc_dict["profile_picture_url"] = t_user.profile_picture_url or ""

            last_dt = loc.captured_at or loc.last_seen or loc.updated_at
            cap_dt = _parse_utc_datetime(last_dt)
            status, is_live, status_text = self._determine_freshness_status(cap_dt, is_online)
            loc_dict["status"] = status
            loc_dict["is_live"] = is_live
            loc_dict["is_online"] = is_online
            loc_dict["status_text"] = status_text
            return loc_dict

    async def save_route_history(self, user_id: str, route_points: list):
        """
        Saves offline queued breadcrumb points without accidentally
        overwriting newer live location fixes.
        """
        if not route_points:
            return

        latest_pt = None
        latest_ts = datetime.min

        async with get_db_context() as session:
            u_stmt = select(User).where(or_(User.firebase_uid == user_id, User.id == user_id))
            u_res = await session.execute(u_stmt)
            user_obj = u_res.scalars().first()
            canonical_uid = (user_obj.firebase_uid or user_obj.id) if user_obj else user_id

            for pt in route_points:
                lat = pt.get("latitude")
                lng = pt.get("longitude")
                if lat is None or lng is None:
                    continue

                ts_dt = _parse_utc_datetime(pt.get("timestamp") or pt.get("captured_at"))

                if ts_dt > latest_ts:
                    latest_ts = ts_dt
                    latest_pt = (lat, lng, pt.get("battery", 100), pt.get("speed"), pt.get("accuracy"), pt.get("bearing"))

                entry = LocationHistory(
                    user_id=canonical_uid,
                    latitude=lat,
                    longitude=lng,
                    speed=pt.get("speed"),
                    battery=pt.get("battery", 100),
                    timestamp=ts_dt,
                    recorded_date=ts_dt.strftime("%Y-%m-%d")
                )
                session.add(entry)

            # Check if this batch contains a point NEWER than active cached live location
            cached = await self._get_cached_state(canonical_uid)
            cached_captured = _parse_utc_datetime(cached.get("captured_at")) if cached else datetime.min

            if latest_pt and latest_ts > cached_captured:
                lat, lng, bat, spd, acc, bearing = latest_pt
                loc_stmt = select(LiveLocation).where(LiveLocation.user_id == canonical_uid)
                loc_res = await session.execute(loc_stmt)
                loc_entry = loc_res.scalars().first()
                if loc_entry:
                    loc_entry.latitude = lat
                    loc_entry.longitude = lng
                    loc_entry.battery = bat
                    loc_entry.speed = spd
                    loc_entry.accuracy = acc
                    loc_entry.bearing = bearing
                    loc_entry.captured_at = latest_ts
                    loc_entry.last_seen = latest_ts
                    loc_entry.updated_at = datetime.utcnow()
                else:
                    loc_entry = LiveLocation(
                        user_id=canonical_uid,
                        latitude=lat,
                        longitude=lng,
                        battery=bat,
                        speed=spd,
                        accuracy=acc,
                        bearing=bearing,
                        captured_at=latest_ts,
                        expires_at=datetime.utcnow() + timedelta(hours=2),
                        last_seen=latest_ts,
                        created_at=datetime.utcnow(),
                        updated_at=datetime.utcnow()
                    )
                    session.add(loc_entry)

            await session.commit()

    def _smooth_location_points(self, raw_entries: list) -> list:
        filtered = []
        last_kept = None

        for entry in raw_entries:
            lat = entry.get("latitude")
            lng = entry.get("longitude")
            if lat is None or lng is None:
                continue

            if last_kept is None:
                filtered.append(entry)
                last_kept = entry
                continue

            dist = _haversine_distance_meters(last_kept["latitude"], last_kept["longitude"], lat, lng)
            if dist < 10.0:  # Noise threshold: 10m
                continue

            filtered.append(entry)
            last_kept = entry

        result = []
        for p in filtered:
            ts = p.get("timestamp")
            result.append({
                "latitude": p.get("latitude"),
                "longitude": p.get("longitude"),
                "speed": p.get("speed"),
                "battery": p.get("battery", 100),
                "timestamp": ts.isoformat() if isinstance(ts, datetime) else ts
            })
        return result

    async def get_route_history(self, target_user_id: str, requester_id: str, date_str: str = None):
        async with get_db_context() as session:
            # Check authorization
            if target_user_id != requester_id:
                is_authorized = False
                # 1. Requester is Guardian, Target is Child (Child NEVER authorized to see Guardian history)
                g_stmt = select(Guardian).where(
                    and_(Guardian.child_id == target_user_id, Guardian.guardian_id == requester_id)
                )
                g_res = await session.execute(g_stmt)
                if g_res.scalars().first():
                    is_authorized = True
                else:
                    # 2. Peer connection: ONLY authorized if target has actively granted sharing to requester
                    t_stmt = select(User).where(or_(User.id == target_user_id, User.firebase_uid == target_user_id))
                    target_user = (await session.execute(t_stmt)).scalars().first()
                    target_aliases = {target_user_id}
                    if target_user:
                        if target_user.id: target_aliases.add(str(target_user.id))
                        if target_user.firebase_uid: target_aliases.add(str(target_user.firebase_uid))

                    r_stmt = select(User).where(or_(User.id == requester_id, User.firebase_uid == requester_id))
                    req_user = (await session.execute(r_stmt)).scalars().first()
                    req_aliases = {requester_id}
                    if req_user:
                        if req_user.id: req_aliases.add(str(req_user.id))
                        if req_user.firebase_uid: req_aliases.add(str(req_user.firebase_uid))
                        if req_user.phone_number: req_aliases.add(str(req_user.phone_number))

                    # Must have an active mutual Connection
                    c_stmt = select(Connection).where(
                        or_(
                            and_(Connection.user_id_1.in_(list(target_aliases)), Connection.user_id_2.in_(list(req_aliases))),
                            and_(Connection.user_id_1.in_(list(req_aliases)), Connection.user_id_2.in_(list(target_aliases))),
                        )
                    )
                    has_conn = (await session.execute(c_stmt)).scalars().first() is not None

                    if has_conn:
                        # Must have enabled LocationPermission where shared_with contains requester
                        p_stmt = select(LocationPermission).where(
                            and_(
                                LocationPermission.owner_id.in_(list(target_aliases)),
                                LocationPermission.enabled == True
                            )
                        )
                        perm = (await session.execute(p_stmt)).scalars().first()
                        if perm and perm.shared_with:
                            shared_list = list(perm.shared_with)
                            if any(alias in shared_list for alias in req_aliases):
                                is_authorized = True

                if not is_authorized:
                    raise ValueError("Unauthorized to view location history")

            stmt = select(LocationHistory).where(LocationHistory.user_id == target_user_id)
            if date_str:
                try:
                    base_dt = datetime.strptime(date_str, "%Y-%m-%d")
                    start_date = base_dt - timedelta(hours=12)
                    end_date = base_dt + timedelta(days=1, hours=12)
                    stmt = stmt.where(LocationHistory.timestamp >= start_date, LocationHistory.timestamp < end_date)
                except ValueError:
                    raise ValueError("Invalid date format. Use YYYY-MM-DD.")
            else:
                seven_days_ago = datetime.utcnow() - timedelta(days=7)
                stmt = stmt.where(LocationHistory.timestamp >= seven_days_ago)

            stmt = stmt.order_by(LocationHistory.timestamp.asc())
            res = await session.execute(stmt)
            raw_entries = [h.to_dict() for h in res.scalars().all()]
            points = self._smooth_location_points(raw_entries)
            return {
                "user_id": target_user_id,
                "date": date_str,
                "points": points
            }

location_service = LocationService()
