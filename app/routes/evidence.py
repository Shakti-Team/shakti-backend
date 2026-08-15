import uuid
import os
import shutil
import json
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends, File, UploadFile, Form
from app.models.evidence import EvidenceUploadRequest, EvidenceUploadResponse, EvidenceCreate, EvidenceLogResponse
from app.services.storage_service import storage_service
from app.database import get_database, fetch_all, execute, generate_id

router = APIRouter(prefix="/api/evidence", tags=["Evidence"])


@router.post("/upload-url", response_model=EvidenceUploadResponse)
async def generate_upload_url(request: EvidenceUploadRequest):
    """
    Generates a pre-signed Cloudflare R2 upload URL and corresponding access URL.
    The client will use this upload URL to upload their file directly via HTTP PUT.
    """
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
async def register_uploaded_evidence(evidence_data: EvidenceCreate, db=Depends(get_database)):
    """
    Registers metadata in PostgreSQL after the file has been successfully uploaded to Cloudflare R2.
    """
    r2_url = storage_service.generate_presigned_download_url(
        file_key=evidence_data.file_name,
        expires_in=86400 * 7
    )

    doc_id = generate_id()
    captured_at = datetime.utcnow()
    final_r2_url = r2_url if not r2_url.startswith("http://localhost") else f"https://cloudflare-r2.com/{evidence_data.file_name}"
    device_meta = evidence_data.device_metadata.dict() if evidence_data.device_metadata else None

    if db is not None:
        device_meta_json = json.dumps(device_meta) if device_meta else None
        await execute(
            """INSERT INTO evidence_logs (id, user_id, incident_id, file_name, file_type, r2_key, r2_url, file_size_bytes, device_metadata, captured_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10)""",
            doc_id, evidence_data.user_id, evidence_data.incident_id, evidence_data.file_name, evidence_data.file_type, evidence_data.file_name, final_r2_url, evidence_data.file_size_bytes, device_meta_json, captured_at
        )

    return {
        "_id": doc_id,
        "id": doc_id,
        "user_id": evidence_data.user_id,
        "incident_id": evidence_data.incident_id,
        "file_name": evidence_data.file_name,
        "file_type": evidence_data.file_type,
        "r2_key": evidence_data.file_name,
        "r2_url": final_r2_url,
        "file_size_bytes": evidence_data.file_size_bytes,
        "device_metadata": device_meta,
        "captured_at": captured_at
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
    db=Depends(get_database)
):
    """
    Directly uploads a file (video, audio, or image) to local storage and logs metadata in PostgreSQL.
    """
    unique_id = str(uuid.uuid4())
    extension = os.path.splitext(file.filename)[1]
    safe_filename = f"{unique_id}{extension}"

    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    upload_path = os.path.join(parent_dir, "uploads", safe_filename)

    try:
        with open(upload_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save file: {e}")

    file_size_bytes = os.path.getsize(upload_path)
    r2_url = f"/uploads/{safe_filename}"
    doc_id = generate_id()
    captured_at = datetime.utcnow()

    device_meta = {
        "latitude": latitude,
        "longitude": longitude,
        "accuracy_meters": accuracy
    } if latitude is not None and longitude is not None else None

    if db is not None:
        device_meta_json = json.dumps(device_meta) if device_meta else None
        await execute(
            """INSERT INTO evidence_logs (id, user_id, incident_id, file_name, file_type, r2_key, r2_url, file_size_bytes, device_metadata, captured_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10)""",
            doc_id, user_id, incident_id, file.filename, file_type, safe_filename, r2_url, file_size_bytes, device_meta_json, captured_at
        )

    return {
        "_id": doc_id,
        "id": doc_id,
        "user_id": user_id,
        "incident_id": incident_id,
        "file_name": file.filename,
        "file_type": file_type,
        "r2_key": safe_filename,
        "r2_url": r2_url,
        "file_size_bytes": file_size_bytes,
        "device_metadata": device_meta,
        "captured_at": captured_at
    }


@router.get("/user/{user_id}")
async def get_user_evidence_logs(user_id: str, db=Depends(get_database)):
    """
    Retrieves all evidence metadata logs registered for a specific user.
    """
    if db is None:
        return []

    rows = await fetch_all("SELECT * FROM evidence_logs WHERE user_id = $1 ORDER BY captured_at DESC", user_id)
    logs = []
    for doc in rows:
        doc["_id"] = str(doc["id"])
        meta = doc.get("device_metadata")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except Exception:
                meta = None
        doc["device_metadata"] = meta
        logs.append(doc)
    return logs
