"""SQLAlchemy ORM models for StudyPilot AI."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database.db import Base


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, nullable=False, default="researcher")
    email = Column(String(200), unique=True, nullable=True)
    workspace = Column(String(150), default="Embedded AI & Systems Lab")
    created_at = Column(DateTime, default=utc_now)


class ResearchTopic(Base):
    __tablename__ = "research_topics"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), unique=True, nullable=False)
    keywords = Column(String(500), default="")
    category = Column(String(64), default="")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utc_now)


class ResearchCollection(Base):
    __tablename__ = "research_collections"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), unique=True, nullable=False)
    description = Column(Text, default="")
    created_at = Column(DateTime, default=utc_now)

    papers = relationship("ResearchPaper", back_populates="collection")


class ResearchPaper(Base):
    __tablename__ = "research_papers"
    __table_args__ = (
        UniqueConstraint("normalized_title", name="uq_paper_normalized_title"),
    )

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(500), nullable=False)
    normalized_title = Column(String(500), nullable=False, index=True)
    authors = Column(Text, default="")
    abstract = Column(Text, default="")
    published_date = Column(String(50), default="")
    source = Column(String(100), default="Manual Upload")
    url = Column(String(700), default="", index=True)
    pdf_url = Column(String(700), default="")
    pdf_local_path = Column(String(700), default="")
    file_hash = Column(String(128), default="", index=True)
    extracted_text = Column(Text, default="")
    topic = Column(String(200), default="")
    tags_json = Column(Text, default="[]")
    analysis_status = Column(String(32), default="pending")
    collection_id = Column(Integer, ForeignKey("research_collections.id", ondelete="SET NULL"), nullable=True)
    saved_at = Column(DateTime, default=utc_now)

    collection = relationship("ResearchCollection", back_populates="papers")
    notes = relationship("PaperNote", back_populates="paper", cascade="all, delete-orphan")
    analysis = relationship("AnalysisResult", back_populates="paper", uselist=False, cascade="all, delete-orphan")


class PaperNote(Base):
    __tablename__ = "paper_notes"

    id = Column(Integer, primary_key=True, index=True)
    paper_id = Column(Integer, ForeignKey("research_papers.id", ondelete="CASCADE"), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utc_now)

    paper = relationship("ResearchPaper", back_populates="notes")


class AnalysisResult(Base):
    __tablename__ = "analysis_results"

    id = Column(Integer, primary_key=True, index=True)
    paper_id = Column(Integer, ForeignKey("research_papers.id", ondelete="CASCADE"), unique=True, nullable=False)
    title = Column(String(500), default="")
    authors = Column(Text, default="")
    abstract = Column(Text, default="")
    research_problem = Column(Text, default="")
    objectives = Column(Text, default="")
    methodology = Column(Text, default="")
    technologies_used = Column(Text, default="")
    dataset_info = Column(Text, default="")
    experimental_results = Column(Text, default="")
    advantages = Column(Text, default="")
    limitations = Column(Text, default="")
    research_gaps = Column(Text, default="")
    future_scope = Column(Text, default="")
    conclusion = Column(Text, default="")
    short_summary = Column(Text, default="")
    detailed_summary = Column(Text, default="")
    technical_explanation = Column(Text, default="")
    important_keywords_json = Column(Text, default="[]")
    key_findings_json = Column(Text, default="[]")
    grounding_notice = Column(Text, default="")
    created_at = Column(DateTime, default=utc_now)

    paper = relationship("ResearchPaper", back_populates="analysis")


class AcademicTask(Base):
    __tablename__ = "academic_tasks"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(300), nullable=False)
    subject = Column(String(150), default="General Research")
    description = Column(Text, default="")
    deadline = Column(String(32), nullable=False)
    priority = Column(String(20), default="medium")
    status = Column(String(20), default="pending")
    source_paper_id = Column(Integer, ForeignKey("research_papers.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=utc_now)


class ResearchReport(Base):
    __tablename__ = "research_reports"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(300), nullable=False)
    report_type = Column(String(50), default="weekly_brief")
    trigger_type = Column(String(50), default="manual")
    new_papers_summary = Column(Text, default="")
    important_publications = Column(Text, default="")
    key_findings = Column(Text, default="")
    emerging_trends = Column(Text, default="")
    recommended_papers = Column(Text, default="")
    upcoming_deadlines = Column(Text, default="")
    suggested_reading_plan = Column(Text, default="")
    markdown_content = Column(Text, default="")
    file_path = Column(String(500), default="")
    created_at = Column(DateTime, default=utc_now)


class AgentTask(Base):
    __tablename__ = "agent_tasks"

    id = Column(Integer, primary_key=True, index=True)
    goal = Column(Text, nullable=False)
    status = Column(String(32), default="queued")
    current_step = Column(String(255), default="Queued")
    progress = Column(Integer, default=0)
    steps_executed = Column(Integer, default=0)
    max_steps = Column(Integer, default=15)
    plan_json = Column(Text, default="[]")
    final_report = Column(Text, default="")
    error_message = Column(Text, default="")
    cancel_requested = Column(Boolean, default=False)
    pause_requested = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    logs = relationship("AgentExecutionLog", back_populates="task", cascade="all, delete-orphan")


class AgentExecutionLog(Base):
    __tablename__ = "agent_execution_logs"

    id = Column(Integer, primary_key=True, index=True)
    agent_task_id = Column(Integer, ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=False)
    step_number = Column(Integer, default=1)
    tool_name = Column(String(120), nullable=False)
    status = Column(String(32), default="completed")
    input_summary = Column(Text, default="")
    output_summary = Column(Text, default="")
    duration_ms = Column(Float, default=0.0)
    created_at = Column(DateTime, default=utc_now)

    task = relationship("AgentTask", back_populates="logs")


class SafetyEvent(Base):
    __tablename__ = "safety_events"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String(100), nullable=False, index=True)
    severity = Column(String(32), default="info")
    description = Column(Text, nullable=False)
    requires_approval = Column(Boolean, default=False)
    approved = Column(Boolean, default=False)
    metadata_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=utc_now)


class ChatConversation(Base):
    __tablename__ = "chat_conversations"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), default="New Research Chat")
    created_at = Column(DateTime, default=utc_now)

    messages = relationship("ChatMessage", back_populates="conversation", cascade="all, delete-orphan")


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("chat_conversations.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(32), nullable=False)
    content = Column(Text, nullable=False)
    sources_json = Column(Text, default="[]")
    created_at = Column(DateTime, default=utc_now)

    conversation = relationship("ChatConversation", back_populates="messages")


class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False)
