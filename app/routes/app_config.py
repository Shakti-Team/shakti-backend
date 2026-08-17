"""
App Configuration & Version Update API
Provides dynamic version check and force update mechanisms for Shakti Safety App.
"""
from fastapi import APIRouter
from pydantic import BaseModel
from typing import List, Optional

router = APIRouter(prefix="/api/app", tags=["App Config"])

class AppVersionResponse(BaseModel):
    latest_version: str
    min_supported_version: str
    latest_version_code: int
    min_version_code: int
    force_update: bool
    title: str
    message: str
    update_url: str
    release_notes: List[str]

@router.get("/version", response_model=AppVersionResponse)
async def get_app_version():
    """
    Returns the latest version configuration for Shakti Safety App.
    Clients compare their local version code / name against these values
    to determine if a recommended or mandatory force update is required.
    """
    return {
        "latest_version": "1.0.1",
        "min_supported_version": "1.0.0",
        "latest_version_code": 2,
        "min_version_code": 1,
        "force_update": False,
        "title": "New Shakti Update Available! 🛡️",
        "message": "A newer, safer version of Shakti is available with enhanced AI Voice Guard, faster SOS response, and crucial bug fixes.",
        "update_url": "https://play.google.com/store/apps/details?id=com.shakti.app",
        "release_notes": [
            "⚡ Faster SOS & One-Tap Emergency Alert response",
            "🛡️ Enhanced AI Voice Guard threat listening in background",
            "💬 High-priority Realtime Chat & Push Notifications",
            "✨ Smooth onboarding & unified safety permissions"
        ]
    }
