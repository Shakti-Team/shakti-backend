"""
Evidence Upload and Retrieval Routes (PostgreSQL)
"""
import uuid
import os
import asyncio
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, File, UploadFile, Form, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.database import get_db
from app.models.sql_models import Evidence
from app.models.evidence import EvidenceUploadRequest, EvidenceUploadResponse, EvidenceCreate, EvidenceLogResponse
from app.services.storage_service import storage_service
from app.config import settings
from app.routes.users import get_current_user, get_current_user_id
from app.models.sql_models import User

router = APIRouter(prefix="/api/evidence", tags=["Evidence"])

ALLOWED_EVIDENCE_TYPES = {"image/jpeg", "image/png", "image/webp", "video/mp4", "audio/mpeg", "audio/mp4", "audio/wav"}


def _validate_evidence_metadata(file_name: str, file_type: str, file_size: int | None = None) -> None:
    if not file_name or len(file_name) > 255:
        raise HTTPException(status_code=422, detail="Invalid file name")
    if file_type.lower() not in ALLOWED_EVIDENCE_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported evidence file type")
    if file_size is not None and (file_size <= 0 or file_size > settings.MAX_UPLOAD_BYTES):
        raise HTTPException(status_code=413, detail="Evidence file exceeds the permitted size")


def _evidence_key(user_id: str) -> str:
    # No client file names or predictable identifiers are embedded in object keys.
    return f"private/evidence/{user_id}/{uuid.uuid4().hex}"


@router.post("/upload-url", response_model=EvidenceUploadResponse)
async def generate_upload_url(
    request: EvidenceUploadRequest,
    current_user_id: str = Depends(get_current_user_id),
):
    if request.user_id != current_user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot upload evidence for another user")
    _validate_evidence_metadata(request.file_name, request.file_type)
    if not storage_service.initialized:
        raise HTTPException(status_code=503, detail="Private evidence storage is unavailable")
    unique_id = str(uuid.uuid4())
    r2_key = _evidence_key(current_user_id)
    
    upload_url = storage_service.generate_presigned_upload_url(
        file_key=r2_key,
        file_type=request.file_type,
        expires_in=settings.PRESIGNED_URL_TTL_SECONDS
    )
    
    r2_url = storage_service.generate_presigned_download_url(
        file_key=r2_key,
        expires_in=settings.PRESIGNED_URL_TTL_SECONDS
    )
    
    return EvidenceUploadResponse(
        upload_url=upload_url,
        r2_key=r2_key,
        r2_url=r2_url
    )

@router.post("/register", response_model=EvidenceLogResponse)
async def register_uploaded_evidence(
    evidence_data: EvidenceCreate,
    current_user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    if evidence_data.user_id != current_user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot register evidence for another user")
    _validate_evidence_metadata(evidence_data.file_name, evidence_data.file_type, evidence_data.file_size_bytes)
    if not evidence_data.file_name.startswith(f"private/evidence/{current_user_id}/"):
        raise HTTPException(status_code=422, detail="Invalid evidence object reference")
    if not storage_service.initialized or not await asyncio.to_thread(storage_service.object_exists, evidence_data.file_name):
        raise HTTPException(status_code=409, detail="Uploaded evidence object was not found")
    r2_url = storage_service.generate_presigned_download_url(
        file_key=evidence_data.file_name,
        expires_in=settings.PRESIGNED_URL_TTL_SECONDS
    )

    ev = Evidence(
        user_id=current_user_id,
        file_url=evidence_data.file_name,
        file_type=evidence_data.file_type,
        file_name=evidence_data.file_name,
        file_size=evidence_data.file_size_bytes or 0,
        incident_type=evidence_data.incident_id,
        location=evidence_data.device_metadata.dict() if evidence_data.device_metadata else {},
    )
    db.add(ev)
    await db.commit()

    return {
        "_id": ev.id,
        "user_id": current_user_id,
        "incident_id": ev.incident_type,
        "file_name": ev.file_name,
        "file_type": ev.file_type,
        "r2_key": ev.file_name,
        "r2_url": r2_url,
        "file_size_bytes": ev.file_size,
        "device_metadata": ev.location,
        "captured_at": ev.created_at,
    }

@router.post("/upload")
async def upload_evidence_file(
    user_id: str = Form(...),
    file_type: str = Form(...),
    file: UploadFile = File(...),
    incident_id: str = Form(None),
    latitude: float = Form(None),
    longitude: float = Form(None),
    accuracy: float = Form(None),
    current_user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    if user_id != current_user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot upload evidence for another user")
    _validate_evidence_metadata(file.filename or "", file.content_type or file_type)
    # Legacy proxy upload remains bounded for migration only. Production clients
    # should use /upload-url and upload directly to private R2 storage.
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(64 * 1024):
        total += len(chunk)
        if total > settings.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Evidence file exceeds the permitted size")
        chunks.append(chunk)
    _validate_evidence_metadata(file.filename or "", file.content_type or file_type, total)
    if not storage_service.initialized:
        raise HTTPException(status_code=503, detail="Private evidence storage is unavailable")
    r2_key = _evidence_key(current_user_id)
    uploaded_url = await asyncio.to_thread(storage_service.upload_bytes, b"".join(chunks), r2_key, file.content_type or file_type)
    if not uploaded_url:
        raise HTTPException(status_code=503, detail="Private evidence storage is unavailable")
    r2_url = storage_service.generate_presigned_download_url(r2_key, settings.PRESIGNED_URL_TTL_SECONDS)
    
    ev = Evidence(
        user_id=current_user_id,
        file_url=r2_key,
        file_type=file_type,
        file_name=file.filename or f"evidence_{uuid.uuid4().hex[:8]}",
        file_size=total,
        incident_type=incident_id,
        location={"latitude": latitude, "longitude": longitude, "accuracy_meters": accuracy} if latitude is not None and longitude is not None else {},
    )
    db.add(ev)
    await db.commit()

    return {
        "_id": ev.id,
        "user_id": current_user_id,
        "incident_id": incident_id,
        "file_name": file.filename,
        "file_type": file_type,
        "r2_key": r2_key,
        "r2_url": r2_url,
        "file_size_bytes": total,
        "device_metadata": ev.location,
        "captured_at": ev.created_at
    }

@router.get("/user/{user_id}")
async def get_user_evidence_logs(
    user_id: str,
    current_user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    if user_id != current_user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot access another user's evidence")
    stmt = select(Evidence).where(Evidence.user_id == current_user_id).order_by(desc(Evidence.created_at))
    res = await db.execute(stmt)
    records = []
    for ev in res.scalars().all():
        payload = ev.to_dict()
        payload["file_url"] = storage_service.generate_presigned_download_url(ev.file_url, settings.PRESIGNED_URL_TTL_SECONDS)
        records.append(payload)
    return records
