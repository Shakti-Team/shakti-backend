"""
Evidence Upload and Retrieval Routes (PostgreSQL)
"""
import uuid
import os
import shutil
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, File, UploadFile, Form
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.database import get_db
from app.models.sql_models import Evidence
from app.models.evidence import EvidenceUploadRequest, EvidenceUploadResponse, EvidenceCreate, EvidenceLogResponse
from app.services.storage_service import storage_service

router = APIRouter(prefix="/api/evidence", tags=["Evidence"])

@router.post("/upload-url", response_model=EvidenceUploadResponse)
async def generate_upload_url(request: EvidenceUploadRequest):
    unique_id = str(uuid.uuid4())
    r2_key = f"evidence/{request.user_id}/{unique_id}_{request.file_name}"
    
    upload_url = storage_service.generate_presigned_upload_url(
        file_key=r2_key,
        file_type=request.file_type,
        expires_in=900
    )
    
    r2_url = storage_service.generate_presigned_download_url(
        file_key=r2_key,
        expires_in=86400 * 7
    )
    
    return EvidenceUploadResponse(
        upload_url=upload_url,
        r2_key=r2_key,
        r2_url=r2_url
    )

@router.post("/register", response_model=EvidenceLogResponse)
async def register_uploaded_evidence(evidence_data: EvidenceCreate, db: AsyncSession = Depends(get_db)):
    r2_url = storage_service.generate_presigned_download_url(
        file_key=evidence_data.file_name,
        expires_in=86400 * 7
    )

    ev = Evidence(
        user_id=evidence_data.user_id,
        file_url=r2_url,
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
        "user_id": ev.user_id,
        "incident_id": ev.incident_type,
        "file_name": ev.file_name,
        "file_type": ev.file_type,
        "r2_key": ev.file_name,
        "r2_url": ev.file_url,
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
    db: AsyncSession = Depends(get_db)
):
    unique_id = str(uuid.uuid4())
    extension = os.path.splitext(file.filename)[1]
    safe_filename = f"{unique_id}{extension}"
    
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    uploads_dir = os.path.join(parent_dir, "uploads")
    os.makedirs(uploads_dir, exist_ok=True)
    upload_path = os.path.join(uploads_dir, safe_filename)
    
    try:
        with open(upload_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save file: {e}")
        
    file_size_bytes = os.path.getsize(upload_path)
    r2_url = f"/uploads/{safe_filename}"
    
    ev = Evidence(
        user_id=user_id,
        file_url=r2_url,
        file_type=file_type,
        file_name=file.filename or safe_filename,
        file_size=file_size_bytes,
        incident_type=incident_id,
        location={"latitude": latitude, "longitude": longitude, "accuracy_meters": accuracy} if latitude is not None and longitude is not None else {},
    )
    db.add(ev)
    await db.commit()

    return {
        "_id": ev.id,
        "user_id": user_id,
        "incident_id": incident_id,
        "file_name": file.filename,
        "file_type": file_type,
        "r2_key": safe_filename,
        "r2_url": r2_url,
        "file_size_bytes": file_size_bytes,
        "device_metadata": ev.location,
        "captured_at": ev.created_at
    }

@router.get("/user/{user_id}")
async def get_user_evidence_logs(user_id: str, db: AsyncSession = Depends(get_db)):
    stmt = select(Evidence).where(Evidence.user_id == user_id).order_by(desc(Evidence.created_at))
    res = await db.execute(stmt)
    return [ev.to_dict() for ev in res.scalars().all()]
