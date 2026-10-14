"""
Production Monitoring and Metrics Endpoint (PostgreSQL)
Provides system health, performance metrics, and status information.
"""
import psutil
import time
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.database import get_db
from app.cache.redis_client import is_redis_healthy
from app.config import settings
from app.routes.users import get_current_user_id

router = APIRouter(prefix="/api/monitoring", tags=["Monitoring"])

# Store startup time for uptime calculation
startup_time = time.time()

@router.get("/metrics")
async def get_metrics(_user_id: str = Depends(get_current_user_id)) -> Dict[str, Any]:
    try:
        uptime_seconds = time.time() - startup_time
        uptime_hours = uptime_seconds / 3600
        cpu_percent = psutil.cpu_percent(interval=0.1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        
        return {
            "timestamp": datetime.utcnow().isoformat(),
            "uptime": {
                "seconds": int(uptime_seconds),
                "hours": round(uptime_hours, 2),
                "days": round(uptime_hours / 24, 2)
            },
            "system": {
                "cpu_usage_percent": cpu_percent,
                "cpu_count": psutil.cpu_count(),
                "memory": {
                    "total_mb": round(memory.total / 1024 / 1024, 2),
                    "used_mb": round(memory.used / 1024 / 1024, 2),
                    "available_mb": round(memory.available / 1024 / 1024, 2),
                    "percent_used": memory.percent
                },
                "disk": {
                    "total_gb": round(disk.total / 1024 / 1024 / 1024, 2),
                    "used_gb": round(disk.used / 1024 / 1024 / 1024, 2),
                    "free_gb": round(disk.free / 1024 / 1024 / 1024, 2),
                    "percent_used": disk.percent
                }
            },
            "status": "healthy" if cpu_percent < 80 and memory.percent < 90 else "degraded"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get metrics: {str(e)}")

@router.get("/status")
async def get_status() -> Dict[str, Any]:
    return {
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat(),
        "service": "shakti-backend",
        "version": "2.0.0 (PostgreSQL)"
    }

@router.get("/ready")
async def readiness_check(db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    try:
        await db.execute(text("SELECT 1"))
        redis_ok = await is_redis_healthy()
        # Redis is a required security dependency for distributed OTP in prod.
        if settings.is_production and settings.REDIS_REQUIRED_FOR_OTP and not redis_ok:
            raise HTTPException(status_code=503, detail={"ready": False, "error": "required authentication dependency unavailable"})
        return {
            "ready": True,
            "database": "connected",
            "redis": "connected" if redis_ok else "not_configured",
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(
            status_code=503,
            detail={"ready": False, "error": "database unavailable"}
        )

@router.get("/liveness")
async def liveness_check() -> Dict[str, Any]:
    return {
        "alive": True,
        "timestamp": datetime.utcnow().isoformat()
    }
