"""
Documents Routes (PostgreSQL)
Image & PDF private document Q&A processing using Gemini AI.
"""
import re
import uuid
from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_db
from app.models.sql_models import DocumentRecord
from app.services.gemini_service import gemini_service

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

def _score_chunk(query: str, chunk: str) -> int:
    terms = {t for t in re.findall(r"[A-Za-z0-9]+", query.lower()) if len(t) > 2}
    lower = chunk.lower()
    return sum(lower.count(term) for term in terms)

@router.post("/image")
async def understand_image(
    user_id: str = Form(...),
    conversation_id: str = Form(...),
    message: str = Form("What is in this image?"),
    file: UploadFile = File(...),
):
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
    user_id: str = Form(...),
    conversation_id: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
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
        user_id=user_id,
        title=filename,
        file_url=f"/documents/{filename}",
        file_type="application/pdf",
        description=text[:2000],
    )
    db.add(doc)
    await db.commit()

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
    user_id: str = Form(...),
    question: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(DocumentRecord).where(DocumentRecord.id == document_id, DocumentRecord.user_id == user_id)
    res = await db.execute(stmt)
    doc = res.scalars().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found for this user.")

    context = doc.description or ""
    prompt = (
        "Answer the user's PDF question using only the retrieved private document context. "
        "If the answer is not in the context, say that the PDF text provided does not contain it.\n\n"
        f"PDF: {doc.title}\nQuestion: {question}\n\nContext:\n{context}"
    )
    reply = await gemini_service.generate_response(prompt)
    return {"reply": reply, "document_id": document_id, "file_name": doc.title}
