"""APScheduler background job for automated Weekly Research Briefs."""

import asyncio
from apscheduler.schedulers.background import BackgroundScheduler

from app.database.db import SessionLocal
from app.safety.guardrails import log_safety_event
from app.services.report_service import generate_weekly_research_brief

scheduler: BackgroundScheduler | None = None


def _run_scheduled_weekly_brief():
    db = SessionLocal()
    try:
        asyncio.run(generate_weekly_research_brief(db, trigger_type="apscheduler_weekly"))
        log_safety_event(
            db,
            event_type="scheduled_brief_generated",
            severity="info",
            description="APScheduler generated automated Weekly Research Brief.",
        )
    except Exception as exc:
        log_safety_event(
            db,
            event_type="scheduled_brief_failed",
            severity="warning",
            description=f"Scheduled Weekly Research Brief skipped/failed: {exc}",
        )
    finally:
        db.close()


def start_scheduler():
    global scheduler
    if scheduler is None or not scheduler.running:
        scheduler = BackgroundScheduler()
        scheduler.add_job(
            _run_scheduled_weekly_brief,
            trigger="cron",
            day_of_week="mon",
            hour=8,
            minute=0,
            id="weekly_research_brief",
            replace_existing=True,
        )
        scheduler.start()


def stop_scheduler():
    global scheduler
    if scheduler is not None and scheduler.running:
        scheduler.shutdown(wait=False)
    scheduler = None
