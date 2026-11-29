"""Multi-step Autonomous AI Research Agent Orchestrator."""

import asyncio
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List
from sqlalchemy.orm import Session

from app.config import REPORTS_DIR, TRACES_DIR
from app.database.db import SessionLocal
from app.models.models import (
    AgentExecutionLog,
    AgentTask,
    ResearchPaper,
    ResearchReport,
)
from app.safety.guardrails import (
    detect_prompt_injection,
    log_safety_event,
    validate_tool_call,
)
from app.services.analysis_service import (
    analyze_paper_with_ai,
    compare_papers_with_ai,
)
from app.services.discovery_service import discover_research, normalize_title
from app.services.llm_service import GeminiNotConfiguredError, call_gemini, parse_json_response
from app.services.pdf_service import (
    download_pdf_from_url,
    extract_text_from_pdf_bytes,
    save_pdf_to_uploads,
)


def _record_log(
    db: Session,
    task: AgentTask,
    step_num: int,
    tool_name: str,
    status: str,
    input_summary: str,
    output_summary: str,
    duration_ms: float,
):
    log = AgentExecutionLog(
        agent_task_id=task.id,
        step_number=step_num,
        tool_name=tool_name,
        status=status,
        input_summary=input_summary[:1000],
        output_summary=output_summary[:1500],
        duration_ms=round(duration_ms, 2),
    )
    db.add(log)
    task.steps_executed = step_num
    db.commit()


def _write_trace(task: AgentTask, logs: List[Dict[str, Any]]):
    trace_file = TRACES_DIR / f"agent_task_{task.id}.json"
    payload = {
        "task_id": task.id,
        "goal": task.goal,
        "status": task.status,
        "steps_executed": task.steps_executed,
        "max_steps": task.max_steps,
        "logs": logs,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    trace_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")


async def _check_controls(db: Session, task_id: int) -> str:
    """Refresh task from DB and handle kill switch or pause."""
    while True:
        db.expire_all()
        task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
        if not task:
            return "missing"
        if task.cancel_requested:
            return "cancelled"
        if task.pause_requested:
            task.status = "paused"
            task.current_step = "Paused by user"
            db.commit()
            await asyncio.sleep(1.0)
            continue
        if task.status == "paused":
            task.status = "running"
            db.commit()
        return "ok"


async def _plan_goal(goal: str) -> Dict[str, Any]:
    """Use Gemini to create a structured execution plan from user goal."""
    system_prompt = """You are StudyPilot AI Task Planner.
Convert the user's research goal into an execution plan using ONLY our approved workflow:
discover -> deduplicate -> download_pdf -> extract_pdf -> save_library -> analyze -> compare -> report -> verify.
Return JSON with keys:
- topic (string: core search topic)
- keywords (string: comma-separated keywords)
- target_count (integer between 1 and 10)
- should_analyze (boolean)
- should_compare (boolean)
- should_generate_report (boolean)
- plan_steps (array of short step strings)"""

    raw = await call_gemini(
        system_instruction=system_prompt,
        user_prompt=f"User Research Goal: {goal}",
        json_mode=True,
        temperature=0.1,
    )
    parsed = parse_json_response(raw)
    count = int(parsed.get("target_count") or 5)
    parsed["target_count"] = max(1, min(count, 10))
    return parsed


def _fallback_parse_goal(goal: str) -> Dict[str, Any]:
    """Deterministic intent parser used only for initial plan preview before Gemini step check."""
    m = re.search(r"\b(\d+)\b", goal)
    count = int(m.group(1)) if m else 5
    count = max(1, min(count, 10))
    return {
        "topic": goal[:120],
        "keywords": "",
        "target_count": count,
        "should_analyze": "analy" in goal.lower() or "summar" in goal.lower() or True,
        "should_compare": "compar" in goal.lower(),
        "should_generate_report": "report" in goal.lower() or "compar" in goal.lower(),
        "plan_steps": [
            "Understand research goal & plan workflow",
            "Discover papers from arXiv & RSS",
            "Deduplicate against library",
            "Download & extract PDF text",
            "Analyze & save valid papers",
            "Compare papers & generate report",
            "Verify completion",
        ],
    }


async def execute_agent_task(task_id: int):
    """Background async runner for a multi-step autonomous research agent task."""
    db = SessionLocal()
    trace_logs: List[Dict[str, Any]] = []
    try:
        task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
        if not task:
            return

        flagged, matches = detect_prompt_injection(task.goal)
        if flagged:
            log_safety_event(
                db,
                event_type="goal_injection_blocked",
                severity="critical",
                description=f"Blocked agent Task #{task.id} due to prompt-injection signature in goal: {matches}",
                metadata={"task_id": task.id, "matches": matches},
            )
            task.status = "failed"
            task.current_step = "Blocked by Safety Guardrails"
            task.error_message = "Goal rejected due to unsafe instruction override pattern."
            db.commit()
            return

        task.status = "running"
        task.current_step = "Planning multi-step research workflow"
        task.progress = 5
        db.commit()

        step_num = 0
        max_steps = max(1, min(task.max_steps or 15, 30))

        def check_step_budget() -> bool:
            return step_num < max_steps

        async def run_step(tool_name: str, input_desc: str, coro):
            nonlocal step_num
            ctrl = await _check_controls(db, task_id)
            if ctrl == "cancelled":
                raise InterruptedError("Cancelled by user kill switch")
            if not check_step_budget():
                raise RuntimeError(f"Reached maximum execution step limit ({max_steps}).")

            allowed, reason = validate_tool_call(db, tool_name)
            if not allowed:
                raise PermissionError(reason)

            step_num += 1
            t0 = time.perf_counter()
            try:
                result = await coro
                dur = (time.perf_counter() - t0) * 1000
                out_str = result.get("_summary", "Completed") if isinstance(result, dict) else "Completed"
                _record_log(db, task, step_num, tool_name, "completed", input_desc, out_str, dur)
                trace_logs.append({"step": step_num, "tool": tool_name, "status": "completed", "output": out_str})
                _write_trace(task, trace_logs)
                return result
            except Exception as exc:
                dur = (time.perf_counter() - t0) * 1000
                _record_log(db, task, step_num, tool_name, "failed", input_desc, str(exc), dur)
                trace_logs.append({"step": step_num, "tool": tool_name, "status": "failed", "error": str(exc)})
                _write_trace(task, trace_logs)
                raise

        # Step 1: Plan Workflow
        try:
            plan = await run_step("plan_workflow", task.goal, _plan_goal(task.goal))
        except GeminiNotConfiguredError as exc:
            task.status = "failed"
            task.current_step = "Configuration Required"
            task.error_message = str(exc)
            task.final_report = f"Agent halted before execution: {exc}"
            db.commit()
            return

        plan_steps = plan.get("plan_steps") or _fallback_parse_goal(task.goal)["plan_steps"]
        task.plan_json = json.dumps(plan_steps)
        task.progress = 15
        task.current_step = f"Discovering papers for '{plan['topic']}'"
        db.commit()

        # Step 2: Discover Papers (with 1 bounded retry)
        async def _discover_with_retry():
            last_err = None
            for attempt in range(2):
                try:
                    res = await discover_research(
                        topic=plan["topic"],
                        keywords=plan.get("keywords", ""),
                        max_results=plan["target_count"],
                        source="arxiv",
                    )
                    res["_summary"] = f"Fetched {len(res['papers'])} papers from arXiv ({res['duplicates_removed']} duplicates removed)."
                    return res
                except Exception as exc:
                    last_err = exc
                    await asyncio.sleep(1.0)
            raise RuntimeError(f"Discovery failed after retry: {last_err}")

        disc_res = await run_step("discover_papers", plan["topic"], _discover_with_retry())
        discovered_papers = disc_res.get("papers", [])
        if not discovered_papers:
            task.status = "failed"
            task.current_step = "No Papers Found"
            task.error_message = "Academic search returned 0 matching papers."
            task.final_report = "Task could not complete because 0 papers matched the search query."
            db.commit()
            return

        # Step 3: Deduplicate against DB
        async def _dedup():
            existing_titles = {p.normalized_title for p in db.query(ResearchPaper).all()}
            fresh = []
            already_saved = []
            for p in discovered_papers:
                nt = normalize_title(p["title"])
                if nt in existing_titles:
                    existing_p = db.query(ResearchPaper).filter(ResearchPaper.normalized_title == nt).first()
                    if existing_p:
                        already_saved.append(existing_p)
                else:
                    fresh.append(p)
            return {
                "fresh": fresh,
                "existing": already_saved,
                "_summary": f"{len(fresh)} new papers, {len(already_saved)} already in library.",
            }

        task.progress = 28
        task.current_step = "Checking library for duplicate references"
        db.commit()
        dedup_res = await run_step("deduplicate_papers", f"{len(discovered_papers)} candidates", _dedup())

        saved_papers: List[ResearchPaper] = list(dedup_res["existing"])

        # Step 4: Download PDF, Extract Text, Save to Library
        for p in dedup_res["fresh"]:
            if not check_step_budget():
                break
            ctrl = await _check_controls(db, task_id)
            if ctrl == "cancelled":
                raise InterruptedError("Cancelled by user kill switch")

            pdf_path = ""
            file_hash = ""
            extracted_text = ""

            if p.get("pdf_url") and check_step_budget():
                try:
                    async def _dl_and_extract(url=p["pdf_url"], title=p["title"]):
                        raw_bytes = await download_pdf_from_url(url)
                        path, fhash = save_pdf_to_uploads(raw_bytes, f"{title[:40]}.pdf")
                        ext = extract_text_from_pdf_bytes(raw_bytes)
                        return {
                            "path": path,
                            "hash": fhash,
                            "text": ext["text"],
                            "_summary": f"Downloaded & extracted {len(ext['text'])} chars from PDF.",
                        }

                    dl_res = await run_step("extract_pdf_text", p["pdf_url"], _dl_and_extract())
                    pdf_path = dl_res["path"]
                    file_hash = dl_res["hash"]
                    extracted_text = dl_res["text"]
                except Exception:
                    # Graceful continuation using abstract if PDF download blocked/timed out
                    pass

            if not check_step_budget():
                break

            async def _save_one(item=p, lpath=pdf_path, fhash=file_hash, txt=extracted_text):
                nt = normalize_title(item["title"])
                existing = db.query(ResearchPaper).filter(ResearchPaper.normalized_title == nt).first()
                if existing:
                    return {"paper": existing, "_summary": f"Reused existing paper #{existing.id}"}
                rec = ResearchPaper(
                    title=item["title"],
                    normalized_title=nt,
                    authors=item.get("authors", ""),
                    abstract=item.get("abstract", ""),
                    published_date=item.get("published_date", ""),
                    source=item.get("source", "arXiv"),
                    url=item.get("url", ""),
                    pdf_url=item.get("pdf_url", ""),
                    pdf_local_path=lpath,
                    file_hash=fhash,
                    extracted_text=txt,
                    topic=plan["topic"],
                    tags_json=json.dumps(item.get("tags", [])),
                    analysis_status="pending",
                )
                db.add(rec)
                db.commit()
                db.refresh(rec)
                return {"paper": rec, "_summary": f"Saved paper #{rec.id}: {rec.title[:60]}"}

            save_res = await run_step("save_paper_to_library", p["title"][:80], _save_one())
            saved_papers.append(save_res["paper"])

        task.progress = 55
        task.current_step = f"Analyzing {len(saved_papers)} saved papers"
        db.commit()

        # Step 5: Analyze Papers
        analyzed_count = 0
        failed_analyses = 0
        if plan.get("should_analyze", True):
            for sp in saved_papers:
                if not check_step_budget():
                    break
                async def _analyze_one(paper=sp):
                    res = await analyze_paper_with_ai(db, paper)
                    return {"analysis": res, "_summary": f"Analyzed paper #{paper.id}: {res.short_summary[:90]}"}

                try:
                    await run_step("analyze_paper", f"Paper #{sp.id}", _analyze_one())
                    analyzed_count += 1
                except Exception:
                    failed_analyses += 1

        # Step 6: Compare Papers
        comparison_data = None
        if plan.get("should_compare", True) and len(saved_papers) >= 2 and check_step_budget():
            task.progress = 80
            task.current_step = "Comparing analyzed papers"
            db.commit()

            async def _compare():
                res = await compare_papers_with_ai(db, saved_papers[:5])
                res["_summary"] = f"Compared {len(saved_papers[:5])} papers across 9 research dimensions."
                return res

            comparison_data = await run_step("compare_papers", f"{len(saved_papers[:5])} papers", _compare())

        # Step 7: Generate Report
        report_id = None
        if plan.get("should_generate_report", True) and check_step_budget():
            task.progress = 90
            task.current_step = "Generating final research report"
            db.commit()

            async def _gen_report():
                lines = [
                    f"# Autonomous Agent Research Report",
                    f"**Goal:** {task.goal}",
                    f"**Papers Processed:** {len(saved_papers)} | **Analyzed:** {analyzed_count}",
                    "",
                    "## Papers Included",
                    *[f"- **{p.title}** ({p.published_date}) — {p.url}" for p in saved_papers],
                ]
                if comparison_data:
                    lines.extend(["", "## Comparison Summary", comparison_data.get("summary", "")])
                md = "\n".join(lines)
                fpath = REPORTS_DIR / f"agent_report_{task.id}.md"
                fpath.write_text(md, encoding="utf-8")
                rep = ResearchReport(
                    title=f"Agent Report: {plan['topic'][:80]}",
                    report_type="agent_comparison",
                    trigger_type="autonomous_agent",
                    new_papers_summary=f"{len(saved_papers)} papers processed.",
                    key_findings=comparison_data.get("summary", "") if comparison_data else "",
                    markdown_content=md,
                    file_path=str(fpath),
                )
                db.add(rep)
                db.commit()
                db.refresh(rep)
                return {"report": rep, "_summary": f"Saved Report #{rep.id} to {fpath.name}"}

            rep_res = await run_step("generate_report", "Agent markdown report", _gen_report())
            report_id = rep_res["report"].id

        # Step 8: Verify Completion
        if check_step_budget():
            async def _verify():
                verified_ok = len(saved_papers) > 0 and failed_analyses < len(saved_papers)
                summary = (
                    f"Verified completion: {len(saved_papers)} papers in library, "
                    f"{analyzed_count} analyzed, {failed_analyses} analysis failures"
                    + (f", Report #{report_id} generated." if report_id else ".")
                )
                return {"ok": verified_ok, "_summary": summary}

            ver_res = await run_step("verify_completion", f"Task #{task.id}", _verify())
            task.final_report = ver_res["_summary"] + (
                f"\n\nComparison Summary:\n{comparison_data['summary']}" if comparison_data else ""
            )
            task.status = "completed" if ver_res["ok"] else "failed"
        else:
            task.status = "completed" if saved_papers else "failed"
            task.final_report = (
                f"Reached max step budget ({max_steps}). Processed {len(saved_papers)} papers, analyzed {analyzed_count}."
            )

        task.progress = 100
        task.current_step = "Completed" if task.status == "completed" else "Finished with failures"
        db.commit()

        log_safety_event(
            db,
            event_type="agent_task_finished",
            severity="info",
            description=f"Agent Task #{task.id} finished with status='{task.status}' ({step_num} steps).",
            metadata={"task_id": task.id, "status": task.status},
        )

    except InterruptedError:
        task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
        if task:
            task.status = "cancelled"
            task.current_step = "Cancelled by Kill Switch"
            task.final_report = "Execution halted immediately by Safety Kill Switch."
            db.commit()
        log_safety_event(
            db,
            event_type="agent_cancelled",
            severity="warning",
            description=f"Agent Task #{task_id} stopped via Kill Switch.",
            metadata={"task_id": task_id},
        )
    except Exception as exc:
        task = db.query(AgentTask).filter(AgentTask.id == task_id).first()
        if task:
            task.status = "failed"
            task.current_step = "Execution Failed"
            task.error_message = str(exc)
            task.final_report = f"Task failed honestly without fabricating results: {exc}"
            db.commit()
        log_safety_event(
            db,
            event_type="agent_error",
            severity="warning",
            description=f"Agent Task #{task_id} failed: {exc}",
            metadata={"task_id": task_id},
        )
    finally:
        db.close()
