"""AI Paper Analysis, Paper Comparison, and Research Gap Finder routes."""

import json
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import DEFAULT_GEMINI_MODEL
from app.database.db import get_db
from app.models.models import AnalysisResult, AppSetting, ResearchPaper
from app.schemas.schemas import ComparisonRequest, GapAnalysisRequest
from app.services.analysis_service import (
    analyze_paper_with_ai,
    compare_papers_with_ai,
    find_research_gaps_with_ai,
)
from app.services.llm_service import GeminiAPIError, GeminiNotConfiguredError
from app.services.pdf_service import download_pdf_from_url, extract_text_from_pdf_bytes, save_pdf_to_uploads

router = APIRouter(prefix="/api", tags=["analysis"])


def _get_model(db: Session) -> str:
    row = db.query(AppSetting).filter(AppSetting.key == "gemini_model").first()
    return row.value if row else DEFAULT_GEMINI_MODEL


def _serialize_analysis(a: AnalysisResult) -> dict:
    return {
        "id": a.id,
        "paper_id": a.paper_id,
        "title": a.title,
        "authors": a.authors,
        "abstract": a.abstract,
        "research_problem": a.research_problem,
        "objectives": a.objectives,
        "methodology": a.methodology,
        "technologies_used": a.technologies_used,
        "dataset_info": a.dataset_info,
        "experimental_results": a.experimental_results,
        "advantages": a.advantages,
        "limitations": a.limitations,
        "research_gaps": a.research_gaps,
        "future_scope": a.future_scope,
        "conclusion": a.conclusion,
        "short_summary": a.short_summary,
        "detailed_summary": a.detailed_summary,
        "technical_explanation": a.technical_explanation,
        "important_keywords": json.loads(a.important_keywords_json or "[]"),
        "key_findings": json.loads(a.key_findings_json or "[]"),
        "grounding_notice": a.grounding_notice,
    }


@router.get("/analysis/paper/{paper_id}")
def get_analysis(paper_id: int, db: Session = Depends(get_db)):
    res = db.query(AnalysisResult).filter(AnalysisResult.paper_id == paper_id).first()
    return {"analysis": _serialize_analysis(res) if res else None}


@router.post("/analysis/paper/{paper_id}")
async def run_analysis(paper_id: int, force: bool = Query(False), db: Session = Depends(get_db)):
    paper = db.query(ResearchPaper).filter(ResearchPaper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found.")

    if not force:
        existing = db.query(AnalysisResult).filter(AnalysisResult.paper_id == paper_id).first()
        if existing:
            return {"analysis": _serialize_analysis(existing)}

    # Attempt real PDF extraction if pdf_url exists and extracted_text is empty
    if not paper.extracted_text and paper.pdf_url:
        try:
            raw = await download_pdf_from_url(paper.pdf_url)
            path, digest = save_pdf_to_uploads(raw, f"paper_{paper.id}.pdf")
            ext = extract_text_from_pdf_bytes(raw)
            paper.pdf_local_path = path
            paper.file_hash = digest
            paper.extracted_text = ext["text"]
            db.commit()
        except Exception:
            pass

    try:
        res = await analyze_paper_with_ai(db, paper, model=_get_model(db))
        return {"analysis": _serialize_analysis(res)}
    except GeminiNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/comparison")
async def compare_papers(payload: ComparisonRequest, db: Session = Depends(get_db)):
    papers = db.query(ResearchPaper).filter(ResearchPaper.id.in_(payload.paper_ids)).all()
    if len(papers) < 2:
        raise HTTPException(status_code=400, detail="Select at least 2 valid saved papers.")
    try:
        return await compare_papers_with_ai(db, papers, model=_get_model(db))
    except GeminiNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/gaps")
async def research_gaps(payload: GapAnalysisRequest, db: Session = Depends(get_db)):
    papers = db.query(ResearchPaper).filter(ResearchPaper.id.in_(payload.paper_ids)).all()
    if not papers:
        raise HTTPException(status_code=400, detail="Select at least 1 saved paper.")
    try:
        return await find_research_gaps_with_ai(db, papers, topic=payload.topic, model=_get_model(db))
    except GeminiNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
