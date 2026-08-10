"""
Production Monitoring and Metrics Endpoint
Provides system health, performance metrics, and status information
"""
import psutil
import time
from datetime import datetime
from fastapi import APIRouter, HTTPException
from typing import Dict, Any

router = APIRouter(prefix="/api/monitoring", tags=["Monitoring"])

# Store startup time for uptime calculation
startup_time = time.time()


@router.get("/metrics")
async def get_metrics() -> Dict[str, Any]:
    """
    Get system metrics for monitoring dashboard
    Useful for tracking performance and resource usage
    """
    try:
        # Calculate uptime
        uptime_seconds = time.time() - startup_time
        uptime_hours = uptime_seconds / 3600
        
        # Get system metrics
        cpu_percent = psutil.cpu_percent(interval=1)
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
    """
    Quick status check for load balancers and monitoring tools
    Returns 200 OK if service is running properly
    """
    return {
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat(),
        "service": "shakti-backend",
        "version": "1.0.0"
    }


@router.get("/ready")
async def readiness_check() -> Dict[str, Any]:
    """
    Kubernetes/Docker readiness probe endpoint
    Checks if service is ready to accept traffic
    """
    try:
        from app.database import get_database
        db = get_database()
        
        # Quick database ping
        if db is not None:
            await db.command("ping")
            return {
                "ready": True,
                "database": "connected",
                "timestamp": datetime.utcnow().isoformat()
            }
        else:
            return {
                "ready": False,
                "database": "not_connected",
                "timestamp": datetime.utcnow().isoformat()
            }
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail={"ready": False, "error": str(e)}
        )


@router.get("/liveness")
async def liveness_check() -> Dict[str, Any]:
    """
    Kubernetes/Docker liveness probe endpoint
    Returns 200 if service is alive (even if not fully ready)
    """
    return {
        "alive": True,
        "timestamp": datetime.utcnow().isoformat()
    }
