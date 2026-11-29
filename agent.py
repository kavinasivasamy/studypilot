"""Autonomous Agent execution, monitoring, kill switch, and Safety Center routes."""

import asyncio
import json
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.agent.orchestrator import execute_agent_task
from app.database.db import get_db
from app.models.models import AgentExecutionLog, AgentTask, AppSetting, SafetyEvent
from app.safety.guardrails import APPROVED_AGENT_TOOLS, log_safety_event
from app.schemas.schemas import AgentCancelRequest, AgentTaskCreate

router = APIRouter(prefix="/api", tags=["agent_safety"])


def _serialize_agent(t: AgentTask, include_logs: bool = False) -> dict:
    data = {
        "id": t.id,
        "goal": t.goal,
        "status": t.status,
        "current_step": t.current_step,
        "progress": t.progress,
        "steps_executed": t.steps_executed,
        "max_steps": t.max_steps,
        "plan": json.loads(t.plan_json or "[]"),
        "final_report": t.final_report,
        "error_message": t.error_message,
        "created_at": t.created_at.isoformat() if t.created_at else "",
        "updated_at": t.updated_at.isoformat() if t.updated_at else "",
    }
    if include_logs:
        logs = sorted(t.logs, key=lambda l: l.step_number)
        data["logs"] = [
            {
                "id": l.id,
                "step_number": l.step_number,
                "tool_name": l.tool_name,
                "status": l.status,
                "input_summary": l.input_summary,
                "output_summary": l.output_summary,
                "duration_ms": l.duration_ms,
                "timestamp": l.created_at.isoformat() if l.created_at else "",
            }
            for l in logs
        ]
    return data


@router.get("/agent/tasks")
def list_agent_tasks(db: Session = Depends(get_db)):
    tasks = db.query(AgentTask).order_by(AgentTask.created_at.desc()).all()
    return {"tasks": [_serialize_agent(t, include_logs=False) for t in tasks]}


@router.post("/agent/tasks")
async def start_agent_task(payload: AgentTaskCreate, db: Session = Depends(get_db)):
    max_row = db.query(AppSetting).filter(AppSetting.key == "max_agent_steps").first()
    configured_cap = int(max_row.value) if max_row else 15
    effective_max = min(payload.max_steps, configured_cap)

    task = AgentTask(
        goal=payload.goal.strip(),
        status="queued",
        current_step="Queued for execution",
        max_steps=effective_max,
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    log_safety_event(
        db,
        event_type="agent_task_created",
        severity="info",
        description=f"Created autonomous Agent Task #{task.id}: '{task.goal[:120]}' (max_steps={effective_max}).",
        metadata={"task_id": task.id},
    )

    asyncio.create_task(execute_agent_task(task.id))
    return _serialize_agent(task, include_logs=True)


@router.get("/agent/tasks/{task_id}")
def get_agent_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Agent task not found.")
    return _serialize_agent(task, include_logs=True)


@router.post("/agent/tasks/{task_id}/cancel")
def cancel_agent_task(task_id: int, payload: AgentCancelRequest, db: Session = Depends(get_db)):
    task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Agent task not found.")
    task.cancel_requested = True
    task.pause_requested = False
    if task.status in ("queued", "running", "paused"):
        task.status = "cancelled"
        task.current_step = "Cancelled by Kill Switch"
        task.final_report = f"Cancelled: {payload.reason}"
    db.commit()
    log_safety_event(
        db,
        event_type="agent_cancelled",
        severity="warning",
        description=f"Kill switch activated for Agent Task #{task_id}: {payload.reason}",
        metadata={"task_id": task_id},
    )
    return _serialize_agent(task, include_logs=True)


@router.post("/agent/tasks/{task_id}/pause")
def pause_agent_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Agent task not found.")
    task.pause_requested = not task.pause_requested
    db.commit()
    return {"paused": task.pause_requested, "status": task.status}


@router.post("/agent/tasks/{task_id}/retry")
async def retry_agent_task(task_id: int, db: Session = Depends(get_db)):
    old = db.query(AgentTask).filter(AgentTask.id == task_id).first()
    if not old:
        raise HTTPException(status_code=404, detail="Agent task not found.")
    new_task = AgentTask(
        goal=old.goal,
        status="queued",
        current_step="Queued (retry)",
        max_steps=old.max_steps,
    )
    db.add(new_task)
    db.commit()
    db.refresh(new_task)
    log_safety_event(
        db,
        event_type="agent_task_retried",
        severity="info",
        description=f"Retried failed/cancelled Task #{task_id} as new Task #{new_task.id}.",
    )
    asyncio.create_task(execute_agent_task(new_task.id))
    return _serialize_agent(new_task, include_logs=True)


@router.post("/agent/kill-all")
def kill_all_agents(db: Session = Depends(get_db)):
    active = (
        db.query(AgentTask)
        .filter(AgentTask.status.in_(["queued", "running", "paused"]))
        .all()
    )
    for t in active:
        t.cancel_requested = True
        t.pause_requested = False
        t.status = "cancelled"
        t.current_step = "Stopped by Global Kill Switch"
        t.final_report = "Halted by emergency kill switch."
    db.commit()
    log_safety_event(
        db,
        event_type="global_kill_switch",
        severity="critical",
        description=f"Global Kill Switch activated: stopped {len(active)} active agent task(s).",
    )
    return {"stopped_count": len(active), "message": f"Stopped {len(active)} active agent task(s)."}


@router.get("/safety/status")
def get_safety_status(db: Session = Depends(get_db)):
    blocked_injections = (
        db.query(SafetyEvent)
        .filter(SafetyEvent.event_type.in_(["prompt_injection_neutralized", "goal_injection_blocked", "chat_injection_blocked"]))
        .count()
    )
    max_row = db.query(AppSetting).filter(AppSetting.key == "max_agent_steps").first()
    return {
        "prompt_injection_shield": True,
        "approved_tools_count": len(APPROVED_AGENT_TOOLS),
        "injection_attempts_blocked": blocked_injections,
        "max_steps_limit": int(max_row.value) if max_row else 15,
    }


@router.get("/safety/events")
def get_safety_events(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    events = (
        db.query(SafetyEvent)
        .order_by(SafetyEvent.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "events": [
            {
                "id": e.id,
                "event_type": e.event_type,
                "severity": e.severity,
                "description": e.description,
                "requires_approval": e.requires_approval,
                "approved": e.approved,
                "created_at": e.created_at.isoformat() if e.created_at else "",
            }
            for e in events
        ]
    }


@router.post("/safety/approve/{event_id}")
def approve_safety_event(event_id: int, db: Session = Depends(get_db)):
    ev = db.query(SafetyEvent).filter(SafetyEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Safety event not found.")
    ev.approved = True
    db.commit()
    log_safety_event(
        db,
        event_type="user_approval_recorded",
        severity="info",
        description=f"User approved safety event #{event_id} ({ev.event_type}).",
        approved=True,
    )
    return {"approved": True}
