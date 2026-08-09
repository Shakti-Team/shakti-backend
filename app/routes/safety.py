import logging
from fastapi import APIRouter, HTTPException, Depends, Header, Query
from typing import Optional, List, Union
from datetime import datetime

from app.database import get_database
from app.models.safety import (
    OfflineEventSyncItem,
    OfflineSyncRequest,
    OfflineSyncSingleRequest,
    SafetyEvent
)
from app.services.safety_service import safety_service
from app.routes.users import get_current_user_id

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Child Safety Monitoring"])

@router.post("/api/safety/offline-events/sync", summary="Synchronize offline safety breach events")
async def sync_offline_events(
    payload: Union[OfflineSyncRequest, OfflineSyncSingleRequest, OfflineEventSyncItem, List[OfflineEventSyncItem]],
    user_id: str = Depends(get_current_user_id)
):
    """
    Accepts offline safety events cached by the child's phone when connectivity is restored.
    Enforces idempotency using unique event_id to prevent duplicate SMS/push notifications.
    """
    events_to_process: List[OfflineEventSyncItem] = []

    if isinstance(payload, OfflineSyncRequest):
        events_to_process = payload.events
    elif isinstance(payload, list):
        events_to_process = payload
    elif isinstance(payload, (OfflineSyncSingleRequest, OfflineEventSyncItem)):
        events_to_process = [
            OfflineEventSyncItem(
                child_id=payload.child_id or user_id,
                event_type=payload.event_type,
                latitude=payload.latitude,
                longitude=payload.longitude,
                timestamp=payload.timestamp,
                geofence_id=payload.geofence_id,
                device_id=payload.device_id,
                event_id=payload.event_id,
                connectivity_state=payload.connectivity_state
            )
        ]

    if not events_to_process:
        raise HTTPException(status_code=400, detail="No offline events provided in request body.")

    results = []
    for event_item in events_to_process:
        # Enforce that authenticated child ID is attached if missing
        if not event_item.child_id:
            event_item.child_id = user_id
            
        res = await safety_service.process_offline_event_sync(event_item, authenticated_child_id=user_id)
        results.append(res)

    return {
        "status": "success",
        "processed_count": len(results),
        "results": results
    }

@router.get("/api/safety/events", summary="Fetch safety events for child or parent")
async def get_safety_events(
    child_id: Optional[str] = Query(None, description="Optional child user ID filter"),
    event_type: Optional[str] = Query(None, description="Optional event type filter"),
    limit: int = Query(50, ge=1, le=200),
    user_id: str = Depends(get_current_user_id)
):
    """
    Fetches recorded safety events for an authorized parent or child.
    """
    db = get_database()
    if db is None:
        raise HTTPException(status_code=500, detail="Database not connected")

    query = {}
    
    if child_id:
        # Verify user is self or connected parent
        if child_id != user_id:
            parents = await safety_service.get_parent_ids_for_child(child_id)
            if user_id not in parents:
                raise HTTPException(status_code=403, detail="Unauthorized to view safety events for this child")
        query["child_id"] = child_id
    else:
        # Return events where user is either parent or child
        query["$or"] = [{"parent_id": user_id}, {"child_id": user_id}]

    if event_type:
        query["event_type"] = event_type

    cursor = db.safety_events.find(query).sort("created_at", -1).limit(limit)
    events = await cursor.to_list(length=limit)

    for ev in events:
        ev["_id"] = str(ev["_id"])

    return {"status": "success", "count": len(events), "events": events}

@router.get("/api/parent/alerts", summary="Fetch alerts for authenticated parent")
async def get_parent_alerts(
    limit: int = Query(50, ge=1, le=200),
    user_id: str = Depends(get_current_user_id)
):
    """
    Returns safety alert feed for all children linked to the authenticated parent.
    """
    db = get_database()
    if db is None:
        raise HTTPException(status_code=500, detail="Database not connected")

    # Find children linked to parent
    connections_cursor = db.connections.find({
        "connection_type": "parent",
        "$or": [{"user_id_1": user_id}, {"user_id_2": user_id}]
    })

    child_ids = set()
    async for conn in connections_cursor:
        child = conn["user_id_2"] if conn["user_id_1"] == user_id else conn["user_id_1"]
        child_ids.add(child)

    # Also check pending parent requests
    req_cursor = db.connection_requests.find({
        "connection_type": "parent",
        "to_user_id": user_id
    })
    async for req in req_cursor:
        child_ids.add(req["from_user_id"])

    query = {
        "$or": [
            {"parent_id": user_id},
            {"child_id": {"$in": list(child_ids)}}
        ]
    } if child_ids else {"parent_id": user_id}

    cursor = db.safety_events.find(query).sort("created_at", -1).limit(limit)
    events = await cursor.to_list(length=limit)

    for ev in events:
        ev["_id"] = str(ev["_id"])

    return {"status": "success", "alerts_count": len(events), "alerts": events}
