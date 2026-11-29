"""Research Discovery & Monitored Topics API routes."""

import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import DEFAULT_RSS_FEEDS
from app.database.db import get_db
from app.models.models import AppSetting, ResearchTopic
from app.safety.guardrails import log_safety_event
from app.schemas.schemas import DiscoveryRequest, TopicCreate
from app.services.discovery_service import discover_research

router = APIRouter(prefix="/api/discovery", tags=["discovery"])


@router.post("/search")
async def search_research(payload: DiscoveryRequest, db: Session = Depends(get_db)):
    rss_row = db.query(AppSetting).filter(AppSetting.key == "rss_feeds").first()
    feed_urls = json.loads(rss_row.value) if rss_row else DEFAULT_RSS_FEEDS

    res = await discover_research(
        topic=payload.topic,
        keywords=payload.keywords,
        category=payload.category,
        date_range=payload.date_range,
        max_results=payload.max_results,
        source=payload.source,
        feed_urls=feed_urls,
    )
    log_safety_event(
        db,
        event_type="research_discovery",
        severity="info",
        description=f"Discovered {len(res['papers'])} papers for '{payload.topic}' via {res['sources_queried']}.",
    )
    return res


@router.get("/topics")
def list_topics(db: Session = Depends(get_db)):
    topics = db.query(ResearchTopic).order_by(ResearchTopic.created_at.desc()).all()
    return {
        "topics": [
            {
                "id": t.id,
                "name": t.name,
                "keywords": t.keywords,
                "category": t.category,
                "is_active": t.is_active,
            }
            for t in topics
        ]
    }


@router.post("/topics")
def create_topic(payload: TopicCreate, db: Session = Depends(get_db)):
    existing = db.query(ResearchTopic).filter(ResearchTopic.name == payload.name.strip()).first()
    if existing:
        raise HTTPException(status_code=409, detail="Topic already monitored.")
    topic = ResearchTopic(
        name=payload.name.strip(),
        keywords=payload.keywords.strip(),
        category=payload.category.strip(),
    )
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return {"id": topic.id, "name": topic.name}


@router.delete("/topics/{topic_id}")
def delete_topic(topic_id: int, db: Session = Depends(get_db)):
    topic = db.query(ResearchTopic).filter(ResearchTopic.id == topic_id).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found.")
    db.delete(topic)
    db.commit()
    return {"deleted": True}
