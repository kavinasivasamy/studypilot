"""AI Research Assistant conversational chat routes."""

import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import DEFAULT_GEMINI_MODEL
from app.database.db import get_db
from app.models.models import AppSetting, ChatConversation, ChatMessage, ResearchPaper
from app.safety.guardrails import detect_prompt_injection, log_safety_event
from app.schemas.schemas import ChatMessageRequest, ConversationCreate
from app.services.analysis_service import answer_research_chat
from app.services.llm_service import GeminiAPIError, GeminiNotConfiguredError

router = APIRouter(prefix="/api/chat", tags=["assistant"])


def _get_model(db: Session) -> str:
    row = db.query(AppSetting).filter(AppSetting.key == "gemini_model").first()
    return row.value if row else DEFAULT_GEMINI_MODEL


@router.get("/conversations")
def list_conversations(db: Session = Depends(get_db)):
    convs = db.query(ChatConversation).order_by(ChatConversation.created_at.desc()).all()
    return {
        "conversations": [
            {"id": c.id, "title": c.title, "created_at": c.created_at.isoformat()}
            for c in convs
        ]
    }


@router.post("/conversations")
def create_conversation(payload: ConversationCreate, db: Session = Depends(get_db)):
    conv = ChatConversation(title=payload.title.strip() or "New Research Chat")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return {"id": conv.id, "title": conv.title}


@router.get("/conversations/{conv_id}")
def get_conversation(conv_id: int, db: Session = Depends(get_db)):
    conv = db.query(ChatConversation).filter(ChatConversation.id == conv_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    msgs = (
        db.query(ChatMessage)
        .filter(ChatMessage.conversation_id == conv_id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    return {
        "id": conv.id,
        "title": conv.title,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "sources": json.loads(m.sources_json or "[]"),
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
    }


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: int, db: Session = Depends(get_db)):
    conv = db.query(ChatConversation).filter(ChatConversation.id == conv_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    db.delete(conv)
    db.commit()
    return {"deleted": True}


@router.post("/conversations/{conv_id}/messages")
async def send_message(conv_id: int, payload: ChatMessageRequest, db: Session = Depends(get_db)):
    conv = db.query(ChatConversation).filter(ChatConversation.id == conv_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    flagged, matches = detect_prompt_injection(payload.message)
    if flagged:
        log_safety_event(
            db,
            event_type="chat_injection_blocked",
            severity="warning",
            description=f"Blocked suspicious instruction override in chat #{conv_id}: {matches}",
        )
        raise HTTPException(
            status_code=400,
            detail="Message rejected by Safety Guardrails due to instruction-override pattern.",
        )

    user_msg = ChatMessage(
        conversation_id=conv_id,
        role="user",
        content=payload.message.strip(),
        sources_json="[]",
    )
    db.add(user_msg)
    db.commit()

    papers = []
    if payload.paper_ids:
        papers = db.query(ResearchPaper).filter(ResearchPaper.id.in_(payload.paper_ids)).all()

    history_rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.conversation_id == conv_id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    history = [{"role": h.role, "content": h.content} for h in history_rows[:-1]]

    try:
        res = await answer_research_chat(
            db,
            question=payload.message.strip(),
            papers=papers,
            history=history,
            model=_get_model(db),
        )
    except GeminiNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    assistant_msg = ChatMessage(
        conversation_id=conv_id,
        role="assistant",
        content=res["reply"],
        sources_json=json.dumps(res["sources"]),
    )
    db.add(assistant_msg)
    db.commit()
    return {"reply": res["reply"], "sources": res["sources"]}
