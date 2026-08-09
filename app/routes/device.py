import logging
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from app.models.safety import BatteryReportRequest
from app.services.safety_service import safety_service
from app.routes.users import get_current_user_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/device", tags=["Device Telemetry"])

@router.post("/battery", summary="Report device battery level and charging status")
async def report_battery_status(
    req: BatteryReportRequest,
    user_id: str = Depends(get_current_user_id)
):
    """
    Child device posts battery percentage and charging state.
    Triggers parent alert when battery <= 10% with alert debouncing.
    """
    target_child_id = req.child_id or user_id

    # Security check: client cannot modify battery status for another user unless authorised
    if req.child_id and req.child_id != user_id:
        parents = await safety_service.get_parent_ids_for_child(req.child_id)
        if user_id not in parents:
            raise HTTPException(status_code=403, detail="Unauthorized to report battery status for this child ID")

    res = await safety_service.process_battery_status(
        child_id=target_child_id,
        battery_percentage=req.battery_percentage,
        charging=req.charging,
        device_id=req.device_id,
        timestamp=req.timestamp or datetime.utcnow()
    )

    return {"status": "success", "result": res}
