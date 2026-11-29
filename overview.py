"""Health check, live dashboard overview metrics, and workspace settings routes."""

import json
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import DEFAULT_GEMINI_MODEL, DEFAULT_RSS_FEEDS, is_gemini_configured
from app.database.db import get_db
from app.models.models import (
    AcademicTask,
    AgentTask,
    AnalysisResult,
    AppSetting,
    ResearchPaper,
    SafetyEvent,
)
from app.schemas.schemas import SettingsUpdate

router = APIRouter(prefix="/api", tags=["overview"])


def _get_setting(db: Session, key: str, default: str) -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row else default


def _set_setting(db: Session, key: str, value: str):
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()


@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    active_agents = (
        db.query(AgentTask)
        .filter(AgentTask.status.in_(["running", "queued", "paused"]))
        .count()
    )
    recent_events = (
        db.query(SafetyEvent)
        .order_by(SafetyEvent.created_at.desc())
        .limit(5)
        .all()
    )
    notifications = [
        {"title": ev.event_type.replace("_", " ").title(), "message": ev.description}
        for ev in recent_events
    ]
    return {
        "status": "ok",
        "gemini_configured": is_gemini_configured(),
        "active_agents": active_agents,
        "notifications": notifications,
    }


@router.get("/overview")
def get_overview(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    week_ago = now - timedelta(days=7)
    today_str = now.strftime("%Y-%m-%d")
    next_week_str = (now + timedelta(days=7)).strftime("%Y-%m-%d")

    papers = db.query(ResearchPaper).all()
    analyses = db.query(AnalysisResult).all()
    tasks = db.query(AcademicTask).all()
    agent_tasks = db.query(AgentTask).order_by(AgentTask.created_at.desc()).limit(5).all()

    total_papers = len(papers)
    new_papers_week = sum(1 for p in papers if p.saved_at and p.saved_at >= week_ago)
    analyzed_papers = sum(1 for p in papers if p.analysis_status == "completed")
    pending_tasks = sum(1 for t in tasks if t.status != "completed")
    completed_tasks = sum(1 for t in tasks if t.status == "completed")
    upcoming_deadlines = sum(
        1 for t in tasks if t.status != "completed" and today_str <= t.deadline <= next_week_str
    )

    weekly_progress_pct = (
        round((completed_tasks / len(tasks)) * 100)
        if tasks
        else (round((analyzed_papers / total_papers) * 100) if total_papers else 0)
    )

    # 7-day activity time series computed strictly from DB timestamps
    activity_series = []
    for offset in range(6, -1, -1):
        day = (now - timedelta(days=offset)).date()
        day_label = day.strftime("%b %d")
        p_cnt = sum(1 for p in papers if p.saved_at and p.saved_at.date() == day)
        a_cnt = sum(1 for a in analyses if a.created_at and a.created_at.date() == day)
        t_cnt = sum(1 for t in tasks if t.created_at and t.created_at.date() == day)
        activity_series.append({
            "date": day_label,
            "papers": p_cnt,
            "analyses": a_cnt,
            "tasks": t_cnt,
        })

    # Category distribution from saved papers
    cat_counts = {}
    for p in papers:
        cat = (p.topic or p.source or "Uncategorized").strip()
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
    category_distribution = [
        {"category": k[:22], "count": v}
        for k, v in sorted(cat_counts.items(), key=lambda x: x[1], reverse=True)[:6]
    ]

    recent_papers = [
        {
            "id": p.id,
            "title": p.title,
            "source": p.source,
            "analysis_status": p.analysis_status,
            "saved_at": p.saved_at.isoformat() if p.saved_at else "",
        }
        for p in sorted(papers, key=lambda x: x.saved_at or now, reverse=True)[:5]
    ]

    upcoming_task_items = [
        {
            "id": t.id,
            "title": t.title,
            "subject": t.subject,
            "deadline": t.deadline,
            "priority": t.priority,
        }
        for t in sorted(
            [t for t in tasks if t.status != "completed"],
            key=lambda x: x.deadline,
        )[:5]
    ]

    recent_agents = [
        {
            "id": a.id,
            "goal": a.goal,
            "status": a.status,
            "current_step": a.current_step,
            "progress": a.progress,
        }
        for a in agent_tasks
    ]

    return {
        "stats": {
            "total_papers": total_papers,
            "new_papers_week": new_papers_week,
            "analyzed_papers": analyzed_papers,
            "saved_references": total_papers,
            "pending_tasks": pending_tasks,
            "upcoming_deadlines": upcoming_deadlines,
            "weekly_progress_pct": weekly_progress_pct,
        },
        "activity_series": activity_series,
        "category_distribution": category_distribution,
        "recent_papers": recent_papers,
        "upcoming_tasks": upcoming_task_items,
        "recent_agent_tasks": recent_agents,
    }


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return {
        "gemini_configured": is_gemini_configured(),
        "gemini_model": _get_setting(db, "gemini_model", DEFAULT_GEMINI_MODEL),
        "weekly_schedule_enabled": _get_setting(db, "weekly_schedule_enabled", "true") == "true",
        "weekly_schedule_day": _get_setting(db, "weekly_schedule_day", "Monday"),
        "max_agent_steps": int(_get_setting(db, "max_agent_steps", "15")),
        "rss_feeds": json.loads(_get_setting(db, "rss_feeds", json.dumps(DEFAULT_RSS_FEEDS))),
    }


@router.patch("/settings")
def update_settings(payload: SettingsUpdate, db: Session = Depends(get_db)):
    if payload.gemini_model is not None:
        _set_setting(db, "gemini_model", payload.gemini_model)
    if payload.weekly_schedule_enabled is not None:
        _set_setting(db, "weekly_schedule_enabled", "true" if payload.weekly_schedule_enabled else "false")
    if payload.weekly_schedule_day is not None:
        _set_setting(db, "weekly_schedule_day", payload.weekly_schedule_day)
    if payload.max_agent_steps is not None:
        _set_setting(db, "max_agent_steps", str(payload.max_agent_steps))
    if payload.rss_feeds is not None:
        _set_setting(db, "rss_feeds", json.dumps(payload.rss_feeds))
    return get_settings(db)
