"""
Documents Routes (PostgreSQL)
Image & PDF private document Q&A processing using Gemini AI.
Enforces strict token-derived user authentication and document ownership verification.
"""
import re
import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, delete

from app.database import get_db
from app.models.sql_models import DocumentRecord, User
from app.services.gemini_service import gemini_service
from app.routes.users import get_current_user_id
from app.services.rate_limiter import rate_limit_documents

router = APIRouter(prefix="/api/documents", tags=["Documents"])

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PDF_BYTES = 20 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {
    "image/jpeg": (".jpg", ".jpeg"),
    "image/png": (".png",),
    "image/webp": (".webp",),
}


def _clean_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name or "upload").strip()[:120]


def _extension(filename: str) -> str:
    return "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _validate_image(filename: str, content_type: str, data: bytes) -> str:
    ext = _extension(filename)
    mime = (content_type or "").lower()
    if mime not in ALLOWED_IMAGE_TYPES or ext not in ALLOWED_IMAGE_TYPES[mime]:
        raise HTTPException(status_code=400, detail="Only jpg, jpeg, png, and webp images are supported.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image is too large. Maximum size is 8 MB.")
    signatures = {
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    }
    if not signatures.get(mime):
        raise HTTPException(status_code=400, detail="Image signature does not match the file type.")
    return mime


def _validate_pdf(filename: str, content_type: str, data: bytes) -> None:
    if _extension(filename) != ".pdf" or (content_type or "").lower() not in {
        "application/pdf",
        "application/octet-stream",
    }:
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF is too large. Maximum size is 20 MB.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="PDF signature is invalid.")


def _chunk_text(text: str, size: int = 2200, overlap: int = 250) -> List[str]:
    normalized = re.sub(r"\s+", " ", text).strip()
    chunks = []
    start = 0
    while start < len(normalized):
        chunks.append(normalized[start : start + size])
        start += max(size - overlap, 1)
    return chunks


async def _verify_user_match(db: AsyncSession, caller_id: str, claimed_user_id: Optional[str]) -> str:
    """
    Ensures that if a client supplied an optional user_id, it matches the verified caller token or their aliases.
    Always returns the authoritative caller ID.
    """
    if not claimed_user_id:
        return caller_id

    if claimed_user_id == caller_id:
        return caller_id

    # Check database aliases (firebase_uid vs canonical id)
    stmt = select(User).where(or_(User.id == caller_id, User.firebase_uid == caller_id))
    caller = (await db.execute(stmt)).scalars().first()
    allowed_aliases = {caller_id}
    if caller:
        if caller.id:
            allowed_aliases.add(str(caller.id))
        if caller.firebase_uid:
            allowed_aliases.add(str(caller.firebase_uid))
        if caller.phone_number:
            allowed_aliases.add(str(caller.phone_number))

    if claimed_user_id not in allowed_aliases:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Cannot perform document operation for another user",
        )
    return caller_id


@router.post("/image")
async def understand_image(
    conversation_id: str = Form(...),
    message: str = Form("What is in this image?"),
    file: UploadFile = File(...),
    user_id: Optional[str] = Form(None),
    current_user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    await _verify_user_match(db, current_user_id, user_id)
    await rate_limit_documents(current_user_id)

    data = await file.read()
    filename = _clean_filename(file.filename or "image")
    mime = _validate_image(filename, file.content_type or "", data)
    prompt = (
        "The authenticated Shakti user uploaded an image inside their private chat. "
        "Answer their question using only visible image evidence. If uncertain, say so.\n\n"
        f"User question: {message.strip() or 'What is in this image?'}"
    )
    try:
        reply = await gemini_service.generate_image_response(prompt, data, mime)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Image understanding unavailable: {exc}")

    return {"reply": reply}


@router.post("/upload")
async def upload_pdf(
    conversation_id: str = Form(...),
    file: UploadFile = File(...),
    user_id: Optional[str] = Form(None),
    current_user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    authoritative_uid = await _verify_user_match(db, current_user_id, user_id)
    await rate_limit_documents(current_user_id)

    data = await file.read()
    filename = _clean_filename(file.filename or "document.pdf")
    _validate_pdf(filename, file.content_type or "", data)

    try:
        import fitz
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"PDF extraction requires PyMuPDF: {exc}")

    try:
        pdf = fitz.open(stream=data, filetype="pdf")
        pages = [page.get_text("text") for page in pdf]
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not extract text from this PDF: {exc}")

    text = "\n".join(pages).strip()
    if not text:
        raise HTTPException(
            status_code=422,
            detail="No selectable text found in this PDF.",
        )

    chunks = [{"index": i, "text": chunk} for i, chunk in enumerate(_chunk_text(text))]
    doc = DocumentRecord(
        user_id=authoritative_uid,
        title=filename,
        file_url=f"/documents/{filename}",
        file_type="application/pdf",
        description=text[:2000],
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    return {
        "document_id": doc.id,
        "file_name": filename,
        "page_count": len(pages),
        "chunk_count": len(chunks),
        "status": "processed",
    }


@router.post("/{document_id}/query")
async def query_pdf(
    document_id: str,
    question: str = Form(...),
    user_id: Optional[str] = Form(None),
    current_user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    authoritative_uid = await _verify_user_match(db, current_user_id, user_id)
    await rate_limit_documents(current_user_id)

    stmt = select(DocumentRecord).where(DocumentRecord.id == document_id)
    res = await db.execute(stmt)
    doc = res.scalars().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    if doc.user_id != authoritative_uid:
        # Check aliases
        u_stmt = select(User).where(or_(User.id == authoritative_uid, User.firebase_uid == authoritative_uid))
        caller = (await db.execute(u_stmt)).scalars().first()
        allowed_aliases = {authoritative_uid}
        if caller:
            if caller.id: allowed_aliases.add(str(caller.id))
            if caller.firebase_uid: allowed_aliases.add(str(caller.firebase_uid))
        if doc.user_id not in allowed_aliases:
            raise HTTPException(status_code=403, detail="Forbidden: You do not own this document.")

    context = doc.description or ""
    prompt = (
        "Answer the user's PDF question using only the retrieved private document context. "
        "If the answer is not in the context, say that the PDF text provided does not contain it.\n\n"
        f"PDF: {doc.title}\nQuestion: {question}\n\nContext:\n{context}"
    )
    reply = await gemini_service.generate_response(prompt)
    return {"reply": reply, "document_id": document_id, "file_name": doc.title}


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    current_user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(DocumentRecord).where(DocumentRecord.id == document_id)
    res = await db.execute(stmt)
    doc = res.scalars().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    if doc.user_id != current_user_id:
        # Check aliases
        u_stmt = select(User).where(or_(User.id == current_user_id, User.firebase_uid == current_user_id))
        caller = (await db.execute(u_stmt)).scalars().first()
        allowed_aliases = {current_user_id}
        if caller:
            if caller.id: allowed_aliases.add(str(caller.id))
            if caller.firebase_uid: allowed_aliases.add(str(caller.firebase_uid))
        if doc.user_id not in allowed_aliases:
            raise HTTPException(status_code=403, detail="Forbidden: You do not own this document.")

    await db.delete(doc)
    await db.commit()
    return {"status": "deleted", "document_id": document_id}
