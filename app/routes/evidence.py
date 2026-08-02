import uuid
import os
import shutil
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends, File, UploadFile, Form
from app.models.evidence import EvidenceUploadRequest, EvidenceUploadResponse, EvidenceCreate, EvidenceLogResponse
from app.services.storage_service import storage_service
from app.database import get_database

router = APIRouter(prefix="/api/evidence", tags=["Evidence"])

@router.post("/upload-url", response_model=EvidenceUploadResponse)
async def generate_upload_url(request: EvidenceUploadRequest):
    """
    Generates a pre-signed Cloudflare R2 upload URL and corresponding access URL.
    The client will use this upload URL to upload their file directly via HTTP PUT.
    """
    unique_id = str(uuid.uuid4())
    # Structure key by user and unique uuid
    r2_key = f"evidence/{request.user_id}/{unique_id}_{request.file_name}"
    
    # Generate the pre-signed upload URL (expires in 15 minutes)
    upload_url = storage_service.generate_presigned_upload_url(
        file_key=r2_key,
        file_type=request.file_type,
        expires_in=900
    )
    
    # Generate the access URL for viewing/downloading the resource
    r2_url = storage_service.generate_presigned_download_url(
        file_key=r2_key,
        expires_in=86400 * 7  # 7-day download URL
    )
    
    return EvidenceUploadResponse(
        upload_url=upload_url,
        r2_key=r2_key,
        r2_url=r2_url
    )

@router.post("/register", response_model=EvidenceLogResponse)
async def register_uploaded_evidence(evidence_data: EvidenceCreate, db = Depends(get_database)):
    """
    Registers metadata in MongoDB after the file has been successfully uploaded to Cloudflare R2.
    """
    # Fetch secure R2 download URL
    r2_key = f"evidence/{evidence_data.user_id}/" # Base pattern
    r2_url = storage_service.generate_presigned_download_url(
        file_key=evidence_data.file_name, # User should pass the generated key back
        expires_in=86400 * 7
    )

    evidence_doc = {
        "user_id": evidence_data.user_id,
        "incident_id": evidence_data.incident_id,
        "file_name": evidence_data.file_name,
        "file_type": evidence_data.file_type,
        "r2_key": evidence_data.file_name, # This is the full R2 Key
        "r2_url": r2_url if not r2_url.startswith("http://localhost") else f"https://cloudflare-r2.com/{evidence_data.file_name}",
        "file_size_bytes": evidence_data.file_size_bytes,
        "device_metadata": evidence_data.device_metadata.dict() if evidence_data.device_metadata else None,
        "captured_at": datetime.utcnow()
    }
    
    if db is not None:
        result = await db.evidence_logs.insert_one(evidence_doc)
        evidence_doc["_id"] = str(result.inserted_id)
    else:
        # Mock mode if database not connected
        evidence_doc["_id"] = str(uuid.uuid4())
        
    return evidence_doc

@router.post("/upload")
async def upload_evidence_file(
    user_id: str = Form(...),
    file_type: str = Form(...),
    file: UploadFile = File(...),
    incident_id: str = Form(None),
    latitude: float = Form(None),
    longitude: float = Form(None),
    accuracy: float = Form(None),
    db = Depends(get_database)
):
    """
    Directly uploads a file (video, audio, or image) to the local backend storage.
    Saves the file to 'uploads/' directory on disk and logs metadata in MongoDB.
    """
    unique_id = str(uuid.uuid4())
    # Generate clean file name on disk
    extension = os.path.splitext(file.filename)[1]
    safe_filename = f"{unique_id}{extension}"
    
    # Target directory path
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    upload_path = os.path.join(parent_dir, "uploads", safe_filename)
    
    # Save file contents
    try:
        with open(upload_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save file: {e}")
        
    # Get actual file size
    file_size_bytes = os.path.getsize(upload_path)
    
    # Create file download URL (assumes hosting on localhost:8000 locally, can be configured dynamically)
    r2_url = f"/uploads/{safe_filename}"
    
    # Create document
    evidence_doc = {
        "user_id": user_id,
        "incident_id": incident_id,
        "file_name": file.filename,
        "file_type": file_type,
        "r2_key": safe_filename, # Saved name
        "r2_url": r2_url,
        "file_size_bytes": file_size_bytes,
        "device_metadata": {
            "latitude": latitude,
            "longitude": longitude,
            "accuracy_meters": accuracy
        } if latitude is not None and longitude is not None else None,
        "captured_at": datetime.utcnow()
    }
    
    if db is not None:
        result = await db.evidence_logs.insert_one(evidence_doc)
        evidence_doc["_id"] = str(result.inserted_id)
    else:
        evidence_doc["_id"] = str(uuid.uuid4())
        
    return evidence_doc

@router.get("/user/{user_id}")
async def get_user_evidence_logs(user_id: str, db = Depends(get_database)):
    """
    Retrieves all evidence metadata logs registered for a specific user.
    """
    if db is None:
        return []

    cursor = db.evidence_logs.find({"user_id": user_id}).sort("captured_at", -1)
    logs = []
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        logs.append(doc)
    return logs

