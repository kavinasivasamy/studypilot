"""Pydantic request and response schemas for StudyPilot AI."""

from typing import Any, List, Optional
from pydantic import BaseModel, Field


class DiscoveryRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=300)
    keywords: str = Field("", max_length=400)
    category: str = Field("", max_length=64)
    date_range: str = Field("last_year", max_length=32)
    max_results: int = Field(8, ge=1, le=25)
    source: str = Field("both", pattern="^(both|arxiv|rss)$")


class TopicCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    keywords: str = Field("", max_length=400)
    category: str = Field("", max_length=64)


class PaperCreate(BaseModel):
    title: str = Field(..., min_length=2, max_length=500)
    authors: str = ""
    abstract: str = ""
    published_date: str = ""
    source: str = "Manual Entry"
    url: str = ""
    pdf_url: str = ""
    topic: str = ""
    tags: List[str] = Field(default_factory=list)
    collection_id: Optional[int] = None


class PaperUpdate(BaseModel):
    topic: Optional[str] = None
    tags: Optional[List[str]] = None
    collection_id: Optional[int] = None


class NoteCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=5000)


class CollectionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    description: str = ""


class ComparisonRequest(BaseModel):
    paper_ids: List[int] = Field(..., min_length=2)


class GapAnalysisRequest(BaseModel):
    paper_ids: List[int] = Field(..., min_length=1)
    topic: str = ""


class ConversationCreate(BaseModel):
    title: str = Field("New Research Chat", max_length=255)


class ChatMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    paper_ids: List[int] = Field(default_factory=list)


class AcademicTaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    subject: str = Field("General Research", max_length=150)
    description: str = ""
    deadline: str = Field(..., min_length=8, max_length=32)
    priority: str = Field("medium", pattern="^(low|medium|high)$")
    status: str = Field("pending", pattern="^(pending|in_progress|completed)$")


class AcademicTaskUpdate(BaseModel):
    title: Optional[str] = None
    subject: Optional[str] = None
    description: Optional[str] = None
    deadline: Optional[str] = None
    priority: Optional[str] = Field(None, pattern="^(low|medium|high)$")
    status: Optional[str] = Field(None, pattern="^(pending|in_progress|completed)$")


class SuggestReadingRequest(BaseModel):
    paper_ids: List[int] = Field(..., min_length=1)


class WeeklyBriefRequest(BaseModel):
    topic: str = ""


class AgentTaskCreate(BaseModel):
    goal: str = Field(..., min_length=3, max_length=1000)
    max_steps: int = Field(15, ge=1, le=30)


class AgentCancelRequest(BaseModel):
    reason: str = "User requested cancellation"


class SettingsUpdate(BaseModel):
    gemini_model: Optional[str] = None
    weekly_schedule_enabled: Optional[bool] = None
    weekly_schedule_day: Optional[str] = None
    max_agent_steps: Optional[int] = Field(None, ge=1, le=30)
    rss_feeds: Optional[List[str]] = None
