"""Weekly Research Brief generation service."""

from datetime import datetime, timezone
from typing import Any, Dict, List
from sqlalchemy.orm import Session

from app.config import REPORTS_DIR
from app.models.models import AcademicTask, ResearchPaper, ResearchReport, ResearchTopic
from app.services.discovery_service import discover_research
from app.services.llm_service import call_gemini, parse_json_response


async def generate_weekly_research_brief(
    db: Session,
    focus_topic: str = "",
    trigger_type: str = "manual",
    model: str | None = None,
) -> ResearchReport:
    topics = db.query(ResearchTopic).filter(ResearchTopic.is_active == True).all()  # noqa: E712
    topic_names = [t.name for t in topics]
    if focus_topic:
        topic_names.insert(0, focus_topic)
    if not topic_names:
        topic_names = ["Artificial Intelligence"]

    discovered: List[Dict[str, Any]] = []
    for tname in topic_names[:3]:
        res = await discover_research(topic=tname, date_range="last_month", max_results=4, source="arxiv")
        discovered.extend(res.get("papers", []))

    recent_saved = db.query(ResearchPaper).order_by(ResearchPaper.saved_at.desc()).limit(6).all()
    pending_tasks = (
        db.query(AcademicTask)
        .filter(AcademicTask.status != "completed")
        .order_by(AcademicTask.deadline.asc())
        .limit(8)
        .all()
    )

    papers_context = "\n".join(
        f"- {p['title']} ({p.get('published_date', 'N/A')}): {p.get('abstract', '')[:320]}"
        for p in discovered[:8]
    )
    saved_context = "\n".join(
        f"- [Saved #{p.id}] {p.title} ({p.source})"
        for p in recent_saved
    )
    tasks_context = "\n".join(
        f"- {t.title} ({t.subject}) due {t.deadline} [priority={t.priority}]"
        for t in pending_tasks
    )

    system_prompt = """You are StudyPilot AI Weekly Research Brief synthesizer.
Summarize ONLY the real discovered papers, saved papers, and upcoming deadlines provided below.
Do not invent papers or deadlines. Return valid JSON."""

    user_prompt = f"""Monitored Topics: {', '.join(topic_names)}

Discovered Recent Papers:
{papers_context or 'None fetched.'}

Saved Library Papers:
{saved_context or 'None saved.'}

Upcoming Academic Deadlines:
{tasks_context or 'No pending tasks.'}

Return JSON with exact string keys:
- title
- new_papers_summary
- important_publications
- key_findings
- emerging_trends
- recommended_papers
- upcoming_deadlines
- suggested_reading_plan"""

    raw = await call_gemini(
        system_instruction=system_prompt,
        user_prompt=user_prompt,
        model=model,
        json_mode=True,
        temperature=0.2,
    )
    parsed = parse_json_response(raw)

    now_label = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    title = parsed.get("title") or f"Weekly Research Brief ({now_label})"

    md_content = "\n\n".join([
        f"# {title}",
        f"**Generated:** {now_label} | **Trigger:** {trigger_type}",
        f"## New Papers Discovered\n{parsed.get('new_papers_summary', '')}",
        f"## Important Publications\n{parsed.get('important_publications', '')}",
        f"## Key Findings\n{parsed.get('key_findings', '')}",
        f"## Emerging Research Trends\n{parsed.get('emerging_trends', '')}",
        f"## Recommended Papers\n{parsed.get('recommended_papers', '')}",
        f"## Upcoming Academic Deadlines\n{parsed.get('upcoming_deadlines', '')}",
        f"## Suggested Weekly Reading Plan\n{parsed.get('suggested_reading_plan', '')}",
    ])

    file_path = REPORTS_DIR / f"weekly_brief_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.md"
    file_path.write_text(md_content, encoding="utf-8")

    report = ResearchReport(
        title=title,
        report_type="weekly_brief",
        trigger_type=trigger_type,
        new_papers_summary=str(parsed.get("new_papers_summary", "")),
        important_publications=str(parsed.get("important_publications", "")),
        key_findings=str(parsed.get("key_findings", "")),
        emerging_trends=str(parsed.get("emerging_trends", "")),
        recommended_papers=str(parsed.get("recommended_papers", "")),
        upcoming_deadlines=str(parsed.get("upcoming_deadlines", "")),
        suggested_reading_plan=str(parsed.get("suggested_reading_plan", "")),
        markdown_content=md_content,
        file_path=str(file_path),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report
