# StudyPilot AI — Autonomous Agent Architecture (`AGENT.md`)

## Agent Pipeline
StudyPilot AI implements a deterministic, bounded multi-step research orchestrator (`backend/app/agent/orchestrator.py`):

```
User Research Goal
  → Prompt-Injection Screening (guardrails.detect_prompt_injection)
  → Task Planner (Gemini structured JSON plan)
  → Tool Execution Loop (bounded by max_steps & kill switch checks)
      1. plan_workflow
      2. discover_papers (arXiv / RSS with bounded retry)
      3. deduplicate_papers (normalized title & canonical URL)
      4. extract_pdf_text (PyMuPDF extraction from downloaded PDFs)
      5. save_paper_to_library (SQLite persistence)
      6. analyze_paper (14-field grounded AI analysis)
      7. compare_papers (multi-paper matrix synthesis)
      8. generate_report (saved to reports/ & ResearchReport table)
      9. verify_completion (honest verification of succeeded vs failed items)
  → Final Verified Output + Execution Trace (traces/agent_task_<id>.json)
```

## Reliability & Honesty Guarantees
- **Bounded Execution:** Every task enforces `max_steps` (configurable up to 30) to prevent infinite loops.
- **Honest Failure Reporting:** If `GEMINI_API_KEY` is missing, external APIs fail, or 0 papers match, the agent halts or marks the task `failed` with exact error context — never fabricating completion.
- **Bounded Retries:** Transient discovery failures retry once before failing cleanly.
- **Live Observability:** Every tool invocation writes duration, input/output summary, and status to `agent_execution_logs` and `traces/`.
