import re
import uuid
from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.database import get_database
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
    db=Depends(get_database),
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

    if db is not None:
        from app.database import execute, generate_id
        await execute(
            """INSERT INTO chat_attachments (id, user_id, conversation_id, kind, file_name, content_type, size, created_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
            generate_id(), user_id, conversation_id, "image", filename, mime, len(data), datetime.utcnow()
        )
    return {"reply": reply}


@router.post("/upload")
async def upload_pdf(
    user_id: str = Form(...),
    conversation_id: str = Form(...),
    file: UploadFile = File(...),
    db=Depends(get_database),
):
    data = await file.read()
    filename = _clean_filename(file.filename or "document.pdf")
    _validate_pdf(filename, file.content_type or "", data)
    if db is None:
        raise HTTPException(status_code=503, detail="Database is required for private PDF storage.")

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
            detail="No selectable text found in this PDF. OCR fallback is not configured on this backend.",
        )

    document_id = str(uuid.uuid4())
    chunks = [{"index": i, "text": chunk} for i, chunk in enumerate(_chunk_text(text))]
    import json
    from app.database import execute, generate_id
    await execute(
        """INSERT INTO documents (id, user_id, conversation_id, document_id, file_name, content_type, page_count, chunks, created_at)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9)""",
        generate_id(), user_id, conversation_id, document_id, filename, "application/pdf", len(pages), json.dumps(chunks), datetime.utcnow()
    )
    return {
        "document_id": document_id,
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
    db=Depends(get_database),
):
    if db is None:
        raise HTTPException(status_code=503, detail="Database is required for private PDF Q&A.")

    from app.database import fetch_one
    doc = await fetch_one("SELECT * FROM documents WHERE document_id = $1 AND user_id = $2", document_id, user_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found for this user.")

    chunks = doc.get("chunks", [])
    if isinstance(chunks, str):
        try:
            chunks = json.loads(chunks)
        except Exception:
            chunks = []

    ranked = sorted(chunks, key=lambda c: _score_chunk(question, c.get("text", "")), reverse=True)[:5]
    context = "\n\n".join(
        f"[chunk {chunk.get('index')}] {chunk.get('text', '')}" for chunk in ranked if chunk.get("text")
    )
    if not context:
        raise HTTPException(status_code=422, detail="No searchable text is available for this PDF.")

    prompt = (
        "Answer the user's PDF question using only the retrieved private document context. "
        "If the answer is not in the context, say that the PDF text provided does not contain it.\n\n"
        f"PDF: {doc.get('file_name')}\nQuestion: {question}\n\nContext:\n{context}"
    )
    reply = await gemini_service.generate_response(prompt)
    return {"reply": reply, "document_id": document_id, "file_name": doc.get("file_name")}
