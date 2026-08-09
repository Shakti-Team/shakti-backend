# pyrefly: ignore [missing-import]
import pytest
import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch, MagicMock

from app.models.safety import (
    SafetyEvent,
    SafetyEventType,
    GeofenceStatus,
    OfflineEventSyncItem
)
from app.services.safety_service import SafetyService, haversine_distance_meters
from app.services.sms_service import SMSService
from app.services.notification_service import NotificationService
from app.config import settings

class InMemoryAsyncCursor:
    def __init__(self, data):
        self._data = list(data)

    def sort(self, key, direction):
        return self

    def limit(self, limit_num):
        self._data = self._data[:limit_num]
        return self

    async def to_list(self, length=100):
        return self._data[:length]

    def __aiter__(self):
        self._iter = iter(self._data)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration

class InMemoryAsyncCollection:
    def __init__(self):
        self.documents = []

    async def insert_one(self, doc):
        doc = dict(doc)
        if "_id" not in doc:
            import bson
            doc["_id"] = str(bson.ObjectId())
        self.documents.append(doc)
        mock_res = MagicMock()
        mock_res.inserted_id = doc["_id"]
        return mock_res

    async def find_one(self, filter_dict):
        for doc in self.documents:
            if self._matches(doc, filter_dict):
                return doc
        return None

    def find(self, filter_dict=None):
        if filter_dict is None:
            filter_dict = {}
        matched = [doc for doc in self.documents if self._matches(doc, filter_dict)]
        return InMemoryAsyncCursor(matched)

    async def update_one(self, filter_dict, update_dict, upsert=False):
        doc = await self.find_one(filter_dict)
        if not doc:
            if upsert:
                doc = dict(filter_dict)
                if "$set" in update_dict:
                    doc.update(update_dict["$set"])
                if "_id" not in doc:
                    import bson
                    doc["_id"] = str(bson.ObjectId())
                self.documents.append(doc)
                return MagicMock(modified_count=1, upserted_id=doc["_id"])
            return MagicMock(modified_count=0)

        if "$set" in update_dict:
            doc.update(update_dict["$set"])
        return MagicMock(modified_count=1)

    async def create_index(self, keys, **kwargs):
        pass

    def _matches(self, doc, filter_dict):
        for k, v in filter_dict.items():
            if k == "$or":
                if not any(self._matches(doc, cond) for cond in v):
                    return False
            elif k == "$and":
                if not all(self._matches(doc, cond) for cond in v):
                    return False
            elif isinstance(v, dict):
                if "$in" in v:
                    if doc.get(k) not in v["$in"]:
                        return False
                elif "$gt" in v:
                    if not (doc.get(k) and doc.get(k) > v["$gt"]):
                        return False
                elif "$gte" in v:
                    if not (doc.get(k) and doc.get(k) >= v["$gte"]):
                        return False
            else:
                if doc.get(k) != v:
                    return False
        return True

class MockDatabase:
    def __init__(self):
        self.safety_events = InMemoryAsyncCollection()
        self.device_statuses = InMemoryAsyncCollection()
        self.geofence_states = InMemoryAsyncCollection()
        self.vehicle_tracking_state = InMemoryAsyncCollection()
        self.geofences = InMemoryAsyncCollection()
        self.connections = InMemoryAsyncCollection()
        self.connection_requests = InMemoryAsyncCollection()
        self.users = InMemoryAsyncCollection()

@pytest.fixture
def mock_db():
    return MockDatabase()

@pytest.mark.asyncio
async def test_geofence_buffer_zone(mock_db):
    """
    Geofence Test Suite:
    1. Child inside geofence.
    2. Child briefly leaves (<120s).
    3. Child returns within 2 minutes -> no alert.
    4. Child remains outside beyond 120s -> alert generated.
    """
    safety_svc = SafetyService()

    with patch("app.database.get_database", return_value=mock_db), \
         patch("app.services.notification_service.sms_service.send_sms", new_callable=AsyncMock) as mock_send_sms:

        
        mock_send_sms.return_value = {"success": True}

        # Create parent-child link and geofence
        child_id = "child_101"
        parent_id = "parent_202"

        await mock_db.connections.insert_one({
            "user_id_1": parent_id,
            "user_id_2": child_id,
            "connection_type": "parent"
        })

        await mock_db.geofences.insert_one({
            "_id": "fence_home",
            "parent_user_id": parent_id,
            "child_user_id": child_id,
            "name": "Home Base",
            "latitude": 28.6139,
            "longitude": 77.2090,
            "radius_meters": 100.0
        })

        t0 = datetime(2026, 8, 9, 10, 0, 0)

        # 1. Child Inside (28.6139, 77.2090)
        events_1 = await safety_svc.evaluate_geofence_buffer(child_id, 28.6139, 77.2090, t0)
        assert len(events_1) == 0
        state_doc_1 = await mock_db.geofence_states.find_one({"child_id": child_id, "geofence_id": "fence_home"})
        assert state_doc_1["state"] == GeofenceStatus.INSIDE.value

        # 2. Child Brief Exit at t0 + 10s (approx 300m away)
        t1 = t0 + timedelta(seconds=10)
        events_2 = await safety_svc.evaluate_geofence_buffer(child_id, 28.6165, 77.2090, t1)
        assert len(events_2) == 0  # Grace period buffer active
        state_doc_2 = await mock_db.geofence_states.find_one({"child_id": child_id, "geofence_id": "fence_home"})
        assert state_doc_2["state"] == GeofenceStatus.POTENTIAL_BREACH.value

        # 3. Child Returns Inside at t0 + 60s (< 120s buffer duration)
        t2 = t0 + timedelta(seconds=60)
        events_3 = await safety_svc.evaluate_geofence_buffer(child_id, 28.6139, 77.2090, t2)
        assert len(events_3) == 0  # Cancellation of violation, no alert
        state_doc_3 = await mock_db.geofence_states.find_one({"child_id": child_id, "geofence_id": "fence_home"})
        assert state_doc_3["state"] == GeofenceStatus.INSIDE.value

        # 4. Child Exits Again at t3 = t0 + 100s
        t3 = t0 + timedelta(seconds=100)
        await safety_svc.evaluate_geofence_buffer(child_id, 28.6165, 77.2090, t3)

        # 5. Child Remains Outside Beyond 120s at t4 = t3 + 125s (225s total)
        t4 = t3 + timedelta(seconds=125)
        events_4 = await safety_svc.evaluate_geofence_buffer(child_id, 28.6165, 77.2090, t4)
        assert len(events_4) == 1  # Alert confirmed
        assert events_4[0].event_type == SafetyEventType.GEOFENCE_BREACH
        state_doc_4 = await mock_db.geofence_states.find_one({"child_id": child_id, "geofence_id": "fence_home"})
        assert state_doc_4["state"] == GeofenceStatus.CONFIRMED_BREACH.value

@pytest.mark.asyncio
async def test_speed_vehicle_detection(mock_db):
    """
    Speed-Based Vehicle Detection Test Suite:
    1. Walking speed (<15 km/h).
    2. Single speed sample above 15 km/h -> no alert.
    3. Sustained speed above 15 km/h (2 samples) -> Alert generated.
    4. Cooldown prevents immediate duplicate alert.
    """
    safety_svc = SafetyService()

    with patch("app.database.get_database", return_value=mock_db):

        child_id = "child_vehicle_test"
        t0 = datetime(2026, 8, 9, 12, 0, 0)

        # 1. Sample 1 at t0: Lat 28.6139, Lng 77.2090
        ev1 = await safety_svc.evaluate_vehicle_movement(child_id, 28.6139, 77.2090, t0)
        assert ev1 is None

        # 2. Sample 2 at t0 + 30s: 30 meters away (~3.6 km/h - walking speed)
        t1 = t0 + timedelta(seconds=30)
        ev2 = await safety_svc.evaluate_vehicle_movement(child_id, 28.6142, 77.2090, t1)
        assert ev2 is None

        # 3. Sample 3 at t1 + 30s: 200 meters away (~24 km/h - vehicle speed) -> High speed sample 1
        t2 = t1 + timedelta(seconds=30)
        ev3 = await safety_svc.evaluate_vehicle_movement(child_id, 28.6160, 77.2090, t2)
        assert ev3 is None  # Needs 2 consecutive samples

        # 4. Sample 4 at t2 + 30s: another 200 meters away (~24 km/h) -> High speed sample 2
        t3 = t2 + timedelta(seconds=30)
        ev4 = await safety_svc.evaluate_vehicle_movement(child_id, 28.6178, 77.2090, t3)
        assert ev4 is not None  # Alert generated!
        assert ev4.event_type == SafetyEventType.POSSIBLE_VEHICLE_MOVEMENT
        assert ev4.metadata.get("speed_kmph", 0) >= 15.0

        # 5. Sample 5 at t3 + 30s: High speed sample 3, but within 10 min cooldown
        t4 = t3 + timedelta(seconds=30)
        ev5 = await safety_svc.evaluate_vehicle_movement(child_id, 28.6196, 77.2090, t4)
        assert ev5 is None  # Debounced due to cooldown


@pytest.mark.asyncio
async def test_low_battery_alerts(mock_db):
    """
    Low Battery Alert Test Suite:
    1. Battery 50% -> no alert.
    2. Battery 15% -> no alert.
    3. Battery 10% -> alert generated.
    4. Battery 9% -> alert debounced (no spam).
    5. Battery charged to 18% -> alert state reset.
    6. Battery later drops to 10% -> new alert generated.
    """
    safety_svc = SafetyService()

    with patch("app.database.get_database", return_value=mock_db):

        child_id = "child_battery_test"
        device_id = "device_xyz"
        t0 = datetime.utcnow()

        # 1. 50% battery
        res1 = await safety_svc.process_battery_status(child_id, 50, False, device_id, t0)
        assert res1["alert_triggered"] is False

        # 2. 15% battery
        res2 = await safety_svc.process_battery_status(child_id, 15, False, device_id, t0)
        assert res2["alert_triggered"] is False

        # 3. 10% battery -> alert
        res3 = await safety_svc.process_battery_status(child_id, 10, False, device_id, t0)
        assert res3["alert_triggered"] is True

        # 4. 9% battery -> no duplicate alert
        res4 = await safety_svc.process_battery_status(child_id, 9, False, device_id, t0)
        assert res4["alert_triggered"] is False

        # 5. Charged to 18% -> reset state
        res5 = await safety_svc.process_battery_status(child_id, 18, True, device_id, t0)
        assert res5["alert_triggered"] is False

        # 6. Later falls to 10% -> new alert
        res6 = await safety_svc.process_battery_status(child_id, 10, False, device_id, t0)
        assert res6["alert_triggered"] is True

@pytest.mark.asyncio
async def test_offline_event_sync_and_sms_fallback(mock_db):
    """
    Offline Event Synchronization & SMS Fallback Test Suite:
    1. Offline breach event received & stored.
    2. Idempotency: exact duplicate event_id received again -> ignored, single SMS dispatched.
    3. Unauthorized child ID in offline sync -> rejected.
    """
    safety_svc = SafetyService()

    with patch("app.database.get_database", return_value=mock_db), \
         patch("app.services.notification_service.sms_service.send_sms", new_callable=AsyncMock) as mock_send_sms:

        
        mock_send_sms.return_value = {"success": True, "provider": "dummy"}

        child_id = "child_offline_1"
        parent_id = "parent_offline_1"

        # Setup parent phone
        await mock_db.users.insert_one({
            "firebase_uid": parent_id,
            "name": "Super Parent",
            "phone_number": "+919876543210"
        })
        await mock_db.connections.insert_one({
            "user_id_1": parent_id,
            "user_id_2": child_id,
            "connection_type": "parent"
        })

        offline_item = OfflineEventSyncItem(
            child_id=child_id,
            event_type=SafetyEventType.OFFLINE_GEOFENCE_BREACH,
            latitude=28.6139,
            longitude=77.2090,
            timestamp=datetime.utcnow(),
            geofence_id="fence_school",
            device_id="device_child_1",
            event_id="offline_evt_uuid_1001",
            connectivity_state="offline"
        )

        # 1. First sync attempt
        res1 = await safety_svc.process_offline_event_sync(offline_item, authenticated_child_id=child_id)
        assert res1["status"] == "synchronized"
        assert mock_send_sms.call_count == 1

        # 2. Duplicate sync attempt with same event_id
        res2 = await safety_svc.process_offline_event_sync(offline_item, authenticated_child_id=child_id)
        assert res2["status"] == "ignored_duplicate"
        assert mock_send_sms.call_count == 1  # No duplicate SMS sent!

        # 3. Unauthorized sync attempt (for another child)
        unauth_item = OfflineEventSyncItem(
            child_id="other_child",
            event_type=SafetyEventType.OFFLINE_GEOFENCE_BREACH,
            latitude=28.6139,
            longitude=77.2090,
            timestamp=datetime.utcnow(),
            geofence_id="fence_school",
            device_id="device_child_1",
            event_id="offline_evt_uuid_1002",
            connectivity_state="offline"
        )
        res3 = await safety_svc.process_offline_event_sync(unauth_item, authenticated_child_id=child_id)
        assert res3["status"] == "rejected"
