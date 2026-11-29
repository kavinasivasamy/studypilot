"""PDF validation, download, and PyMuPDF/pypdf text extraction service."""

import hashlib
import io
import re
from pathlib import Path
from typing import Dict, Tuple

import httpx

from app.config import MAX_UPLOAD_BYTES, UPLOADS_DIR


def compute_bytes_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sanitize_filename(filename: str) -> str:
    base = Path(filename or "paper.pdf").name
    safe = re.sub(r"[^a-zA-Z0-9._-]", "_", base)
    if not safe.lower().endswith(".pdf"):
        safe += ".pdf"
    return safe


def _extract_with_pymupdf(data: bytes) -> Dict[str, str]:
    import fitz  # PyMuPDF

    doc = fitz.open(stream=data, filetype="pdf")
    try:
        pages_text = []
        for idx, page in enumerate(doc):
            txt = page.get_text("text") or ""
            if txt.strip():
                pages_text.append(f"--- Page {idx + 1} ---\n{txt.strip()}")
        full_text = "\n\n".join(pages_text).strip()
        meta = doc.metadata or {}
        title = (meta.get("title") or "").strip()
        author = (meta.get("author") or "").strip()
        page_count = str(len(doc))
        return {
            "text": full_text,
            "title": title,
            "authors": author,
            "page_count": page_count,
        }
    finally:
        doc.close()


def _extract_with_pypdf(data: bytes) -> Dict[str, str]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages_text = []
    for idx, page in enumerate(reader.pages):
        txt = page.extract_text() or ""
        if txt.strip():
            pages_text.append(f"--- Page {idx + 1} ---\n{txt.strip()}")
    full_text = "\n\n".join(pages_text).strip()
    meta = reader.metadata or {}
    title = str(meta.get("/Title") or "").strip()
    author = str(meta.get("/Author") or "").strip()
    return {
        "text": full_text,
        "title": title,
        "authors": author,
        "page_count": str(len(reader.pages)),
    }


def extract_text_from_pdf_bytes(data: bytes) -> Dict[str, str]:
    """Extract real text and PDF metadata using PyMuPDF, with pure-Python pypdf fallback."""
    if not data.startswith(b"%PDF"):
        raise ValueError("Invalid PDF file signature.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"PDF exceeds maximum size limit ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")

    try:
        res = _extract_with_pymupdf(data)
    except (ImportError, OSError):
        res = _extract_with_pypdf(data)

    if not res["title"] and res["text"]:
        first_lines = [l.strip() for l in res["text"].splitlines() if len(l.strip()) > 8]
        for line in first_lines[:6]:
            if not line.startswith("--- Page"):
                res["title"] = line[:240]
                break
    return res


def save_pdf_to_uploads(data: bytes, filename: str) -> Tuple[str, str]:
    """Save validated PDF under uploads/ and return (relative_safe_path, sha256)."""
    digest = compute_bytes_hash(data)
    safe_name = f"{digest[:12]}_{sanitize_filename(filename)}"
    target = UPLOADS_DIR / safe_name
    if not target.exists():
        target.write_bytes(data)
    return str(target), digest


async def download_pdf_from_url(pdf_url: str) -> bytes:
    """Download a PDF from an academic URL with timeout and size enforcement."""
    if not pdf_url or not (pdf_url.startswith("https://") or pdf_url.startswith("http://")):
        raise ValueError("Invalid PDF URL scheme.")

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        resp = await client.get(pdf_url, headers={"User-Agent": "StudyPilotAI/1.0"})
        resp.raise_for_status()
        content = resp.content
        if len(content) > MAX_UPLOAD_BYTES:
            raise ValueError("Remote PDF exceeds maximum allowed upload size.")
        if not content.startswith(b"%PDF"):
            raise ValueError("Remote resource did not return a valid PDF document.")
        return content
