"""Academic Planner and Weekly Research Brief API routes."""

from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import DEFAULT_GEMINI_MODEL
from app.database.db import get_db
from app.models.models import AcademicTask, AppSetting, ResearchPaper, ResearchReport
from app.safety.guardrails import log_safety_event
from app.schemas.schemas import (
    AcademicTaskCreate,
    AcademicTaskUpdate,
    SuggestReadingRequest,
    WeeklyBriefRequest,
)
from app.services.llm_service import GeminiAPIError, GeminiNotConfiguredError
from app.services.report_service import generate_weekly_research_brief

router = APIRouter(prefix="/api", tags=["planner_reports"])


def _serialize_task(t: AcademicTask) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "subject": t.subject,
        "description": t.description,
        "deadline": t.deadline,
        "priority": t.priority,
        "status": t.status,
        "source_paper_id": t.source_paper_id,
        "created_at": t.created_at.isoformat() if t.created_at else "",
    }


@router.get("/planner/tasks")
def list_tasks(db: Session = Depends(get_db)):
    tasks = db.query(AcademicTask).order_by(AcademicTask.deadline.asc()).all()
    return {"tasks": [_serialize_task(t) for t in tasks]}


@router.post("/planner/tasks")
def create_task(payload: AcademicTaskCreate, db: Session = Depends(get_db)):
    task = AcademicTask(
        title=payload.title.strip(),
        subject=payload.subject.strip(),
        description=payload.description.strip(),
        deadline=payload.deadline.strip(),
        priority=payload.priority,
        status=payload.status,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return _serialize_task(task)


@router.patch("/planner/tasks/{task_id}")
def update_task(task_id: int, payload: AcademicTaskUpdate, db: Session = Depends(get_db)):
    task = db.query(AcademicTask).filter(AcademicTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")
    for field in ("title", "subject", "description", "deadline", "priority", "status"):
        val = getattr(payload, field)
        if val is not None:
            setattr(task, field, val)
    db.commit()
    db.refresh(task)
    return _serialize_task(task)


@router.delete("/planner/tasks/{task_id}")
def delete_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(AcademicTask).filter(AcademicTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")
    db.delete(task)
    db.commit()
    return {"deleted": True}


@router.post("/planner/suggest-reading")
def suggest_reading_tasks(payload: SuggestReadingRequest, db: Session = Depends(get_db)):
    papers = db.query(ResearchPaper).filter(ResearchPaper.id.in_(payload.paper_ids)).all()
    created = []
    now = datetime.now(timezone.utc)
    for idx, p in enumerate(papers[:5]):
        due = (now + timedelta(days=idx + 2)).strftime("%Y-%m-%d")
        t = AcademicTask(
            title=f"Read & annotate: {p.title[:180]}",
            subject=p.topic or "Research Reading",
            description=f"Review methodology & take structured notes (Source: {p.source}).",
            deadline=due,
            priority="medium",
            status="pending",
            source_paper_id=p.id,
        )
        db.add(t)
        created.append(t)
    db.commit()
    log_safety_event(
        db,
        event_type="planner_tasks_created",
        severity="info",
        description=f"Created {len(created)} local study reading tasks from saved papers (no external calendar touched).",
    )
    return {"created_count": len(created)}


def _serialize_report(r: ResearchReport) -> dict:
    return {
        "id": r.id,
        "title": r.title,
        "report_type": r.report_type,
        "trigger_type": r.trigger_type,
        "new_papers_summary": r.new_papers_summary,
        "important_publications": r.important_publications,
        "key_findings": r.key_findings,
        "emerging_trends": r.emerging_trends,
        "recommended_papers": r.recommended_papers,
        "upcoming_deadlines": r.upcoming_deadlines,
        "suggested_reading_plan": r.suggested_reading_plan,
        "markdown_content": r.markdown_content,
        "created_at": r.created_at.isoformat() if r.created_at else "",
    }


@router.get("/reports")
def list_reports(db: Session = Depends(get_db)):
    reports = db.query(ResearchReport).order_by(ResearchReport.created_at.desc()).all()
    return {"reports": [_serialize_report(r) for r in reports]}


@router.get("/reports/{report_id}")
def get_report(report_id: int, db: Session = Depends(get_db)):
    report = db.query(ResearchReport).filter(ResearchReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found.")
    return _serialize_report(report)


@router.post("/reports/weekly/generate")
async def generate_weekly(payload: WeeklyBriefRequest, db: Session = Depends(get_db)):
    model_row = db.query(AppSetting).filter(AppSetting.key == "gemini_model").first()
    model = model_row.value if model_row else DEFAULT_GEMINI_MODEL
    try:
        report = await generate_weekly_research_brief(
            db,
            focus_topic=payload.topic.strip(),
            trigger_type="manual",
            model=model,
        )
        return {"report": _serialize_report(report)}
    except GeminiNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
