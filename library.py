"""Smart Research Library, PDF upload, collections, and notes routes."""

import json
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.config import MAX_UPLOAD_BYTES
from app.database.db import get_db
from app.models.models import PaperNote, ResearchCollection, ResearchPaper
from app.safety.guardrails import log_safety_event, validate_tool_call
from app.schemas.schemas import CollectionCreate, NoteCreate, PaperCreate, PaperUpdate
from app.services.discovery_service import normalize_title
from app.services.pdf_service import (
    compute_bytes_hash,
    extract_text_from_pdf_bytes,
    save_pdf_to_uploads,
)

router = APIRouter(prefix="/api", tags=["library"])


def _serialize_paper(p: ResearchPaper) -> dict:
    return {
        "id": p.id,
        "title": p.title,
        "authors": p.authors,
        "abstract": p.abstract,
        "published_date": p.published_date,
        "source": p.source,
        "url": p.url,
        "pdf_url": p.pdf_url,
        "pdf_local_path": p.pdf_local_path,
        "has_extracted_text": bool(p.extracted_text),
        "topic": p.topic,
        "tags": json.loads(p.tags_json or "[]"),
        "analysis_status": p.analysis_status,
        "collection_id": p.collection_id,
        "saved_at": p.saved_at.isoformat() if p.saved_at else "",
        "notes": [
            {
                "id": n.id,
                "content": n.content,
                "created_at": n.created_at.isoformat() if n.created_at else "",
            }
            for n in sorted(p.notes, key=lambda x: x.created_at, reverse=True)
        ],
    }


@router.get("/papers")
def list_papers(
    search: Optional[str] = Query(None),
    topic: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    collection_id: Optional[str] = Query(None),
    sort: str = Query("newest"),
    db: Session = Depends(get_db),
):
    q = db.query(ResearchPaper)
    if topic:
        q = q.filter(ResearchPaper.topic == topic)
    if status:
        q = q.filter(ResearchPaper.analysis_status == status)
    if collection_id:
        q = q.filter(ResearchPaper.collection_id == int(collection_id))
    papers = q.all()

    if search:
        s = search.lower().strip()
        papers = [
            p
            for p in papers
            if s in (p.title or "").lower()
            or s in (p.authors or "").lower()
            or s in (p.abstract or "").lower()
            or s in (p.topic or "").lower()
        ]

    if sort == "title":
        papers.sort(key=lambda p: (p.title or "").lower())
    elif sort == "published":
        papers.sort(key=lambda p: p.published_date or "", reverse=True)
    else:
        papers.sort(key=lambda p: p.saved_at, reverse=True)

    return {"papers": [_serialize_paper(p) for p in papers]}


@router.get("/papers/{paper_id}")
def get_paper(paper_id: int, db: Session = Depends(get_db)):
    paper = db.query(ResearchPaper).filter(ResearchPaper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found.")
    return _serialize_paper(paper)


@router.post("/papers")
def save_paper(payload: PaperCreate, db: Session = Depends(get_db)):
    nt = normalize_title(payload.title)
    existing = db.query(ResearchPaper).filter(ResearchPaper.normalized_title == nt).first()
    if existing:
        return _serialize_paper(existing)

    paper = ResearchPaper(
        title=payload.title.strip(),
        normalized_title=nt,
        authors=payload.authors.strip(),
        abstract=payload.abstract.strip(),
        published_date=payload.published_date.strip(),
        source=payload.source.strip(),
        url=payload.url.strip(),
        pdf_url=payload.pdf_url.strip(),
        topic=payload.topic.strip(),
        tags_json=json.dumps(payload.tags),
        collection_id=payload.collection_id,
        analysis_status="pending",
    )
    db.add(paper)
    db.commit()
    db.refresh(paper)
    return _serialize_paper(paper)


@router.post("/papers/upload")
async def upload_pdf_paper(
    file: UploadFile = File(...),
    title: str = Form(""),
    authors: str = Form(""),
    topic: str = Form(""),
    tags: str = Form(""),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files (.pdf) are allowed.")

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded PDF exceeds maximum size limit.")

    file_hash = compute_bytes_hash(data)
    dup_by_hash = db.query(ResearchPaper).filter(ResearchPaper.file_hash == file_hash).first()
    if dup_by_hash:
        raise HTTPException(
            status_code=409,
            detail=f"Duplicate PDF detected: already saved as '{dup_by_hash.title}'.",
        )

    try:
        extracted = extract_text_from_pdf_bytes(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse PDF: {exc}") from exc

    saved_path, _ = save_pdf_to_uploads(data, file.filename)
    final_title = title.strip() or extracted["title"] or file.filename.rsplit(".", 1)[0]
    nt = normalize_title(final_title)

    dup_by_title = db.query(ResearchPaper).filter(ResearchPaper.normalized_title == nt).first()
    if dup_by_title:
        raise HTTPException(
            status_code=409,
            detail=f"Paper with title '{dup_by_title.title}' already exists in library.",
        )

    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    paper = ResearchPaper(
        title=final_title,
        normalized_title=nt,
        authors=authors.strip() or extracted["authors"] or "Unknown Authors",
        abstract=extracted["text"][:1000] if extracted["text"] else "",
        source="PDF Upload",
        pdf_local_path=saved_path,
        file_hash=file_hash,
        extracted_text=extracted["text"],
        topic=topic.strip() or "Uploaded Research",
        tags_json=json.dumps(tag_list),
        analysis_status="pending",
    )
    db.add(paper)
    db.commit()
    db.refresh(paper)

    log_safety_event(
        db,
        event_type="pdf_uploaded",
        severity="info",
        description=f"Uploaded and extracted PDF '{paper.title}' ({extracted['page_count']} pages).",
    )
    return _serialize_paper(paper)


@router.patch("/papers/{paper_id}")
def update_paper(paper_id: int, payload: PaperUpdate, db: Session = Depends(get_db)):
    paper = db.query(ResearchPaper).filter(ResearchPaper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found.")
    if payload.topic is not None:
        paper.topic = payload.topic
    if payload.tags is not None:
        paper.tags_json = json.dumps(payload.tags)
    paper.collection_id = payload.collection_id
    db.commit()
    db.refresh(paper)
    return _serialize_paper(paper)


@router.delete("/papers/{paper_id}")
def delete_paper(paper_id: int, approved: bool = Query(False), db: Session = Depends(get_db)):
    allowed, reason = validate_tool_call(db, "delete_paper", user_approved=approved)
    if not allowed:
        raise HTTPException(status_code=403, detail=reason)

    paper = db.query(ResearchPaper).filter(ResearchPaper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found.")
    title = paper.title
    db.delete(paper)
    db.commit()
    log_safety_event(
        db,
        event_type="paper_deleted",
        severity="warning",
        description=f"User-approved deletion of paper #{paper_id}: '{title}'.",
        approved=True,
    )
    return {"deleted": True}


@router.post("/papers/{paper_id}/notes")
def add_paper_note(paper_id: int, payload: NoteCreate, db: Session = Depends(get_db)):
    paper = db.query(ResearchPaper).filter(ResearchPaper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found.")
    note = PaperNote(paper_id=paper_id, content=payload.content.strip())
    db.add(note)
    db.commit()
    db.refresh(note)
    return {"id": note.id, "content": note.content}


@router.get("/collections")
def list_collections(db: Session = Depends(get_db)):
    cols = db.query(ResearchCollection).order_by(ResearchCollection.name.asc()).all()
    return {
        "collections": [{"id": c.id, "name": c.name, "description": c.description} for c in cols]
    }


@router.post("/collections")
def create_collection(payload: CollectionCreate, db: Session = Depends(get_db)):
    existing = db.query(ResearchCollection).filter(ResearchCollection.name == payload.name.strip()).first()
    if existing:
        raise HTTPException(status_code=409, detail="Collection already exists.")
    col = ResearchCollection(name=payload.name.strip(), description=payload.description.strip())
    db.add(col)
    db.commit()
    db.refresh(col)
    return {"id": col.id, "name": col.name}
