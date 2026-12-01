# StudyPilot AI — Autonomous Research & Study Assistant (Streamlit Edition)

**StudyPilot AI** is an autonomous academic research assistant built with **Python + Streamlit** on top of **SQLite / SQLAlchemy**, **PyMuPDF / pypdf**, **arXiv & RSS discovery**, and **Google Gemini AI**.

It runs directly as a unified Python application via `streamlit run app.py` — no separate Node/React frontend or FastAPI server required.

---

## Features
- **Overview Dashboard** — Live SQLite KPIs, 7-day activity line chart, topic breakdown chart, deadlines, recent papers, and an Autonomous Goal Launcher.
- **Research Discovery** — Agent-planned search across live **arXiv Atom API** and **academic RSS feeds** with deduplication, relevance scoring, and topic monitoring.
- **Reference Library** — PDF upload with text extraction, SHA-256 & normalized-title deduplication, collections, tags, personal notes, and user-confirmed deletion.
- **AI Paper Analysis** — Grounded 14-point structured extraction (Problem, Objectives, Methodology, Technologies, Dataset, Results, Advantages, Limitations, Research Gaps, Future Scope, Conclusion) + downloadable Markdown reports.
- **Paper Comparison** — Multi-paper comparison matrix across 9 dimensions with downloadable comparison reports.
- **Research Gap Finder** — Cross-paper synthesis with supporting evidence, limitations, candidate project ideas, and scope disclaimers.
- **AI Research Assistant** — Grounded multi-turn research chat citing selected saved papers.
- **Academic Task Manager** — Assignments, deadlines, overdue alerts, and suggested reading tasks.
- **Weekly Research Brief** — On-demand synthesis of monitored topics, discoveries, and upcoming deadlines.
- **Agent Activity & Safety Center** — Multi-step autonomous agent runner, prompt-injection neutralization, tool allowlist, emergency Kill Switch, and persistent audit trail.

---

## Local Setup & Run

```powershell
# 1. Create / activate Python virtual environment (or use backend\.venv)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment variables
copy .env.example .env
# Edit .env and set GEMINI_API_KEY=your-google-gemini-api-key

# 4. Run Streamlit app
streamlit run app.py
```

---

## Deploy on Streamlit Community Cloud

1. Push this repository to GitHub (`.env`, `.streamlit/secrets.toml`, and `*.db` are excluded via `.gitignore`).
2. Visit [share.streamlit.io](https://share.streamlit.io/) and click **New app**.
3. Select your GitHub repository, branch, and set **Main file path** to `app.py`.
4. Open **Advanced settings → Secrets** (or *App settings → Secrets* after deploy) and add:
   ```toml
   GEMINI_API_KEY = "your-google-gemini-api-key"
   GEMINI_MODEL = "gemini-2.5-flash"
   ```
5. Click **Deploy!**
