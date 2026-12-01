"""StudyPilot AI — Streamlit Community Cloud Entry Point."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
for _p in (str(ROOT_DIR), str(BACKEND_DIR)):
    while _p in sys.path:
        sys.path.remove(_p)
# Put BACKEND_DIR first so `app.*` resolves to backend/app/ package rather than root app.py
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(BACKEND_DIR))

import streamlit as st

st.set_page_config(
    page_title="StudyPilot AI — Autonomous Research & Study Assistant",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

from app.config import is_gemini_configured
from app.services import app_service as svc
from ui.styles import inject_custom_css
from ui.pages_research import (
    render_analysis_page,
    render_discovery_page,
    render_library_page,
    render_overview_page,
)
from ui.pages_workspace import (
    render_assistant_page,
    render_comparison_page,
    render_gaps_page,
    render_planner_page,
    render_weekly_brief_page,
)
from ui.pages_agent_safety import (
    render_agent_safety_page,
    render_settings_page,
)

svc.ensure_initialized()
inject_custom_css()

PAGES = {
    "Overview Dashboard": render_overview_page,
    "Research Discovery": render_discovery_page,
    "Reference Library": render_library_page,
    "Paper Analysis": render_analysis_page,
    "Paper Comparison": render_comparison_page,
    "Research Gap Finder": render_gaps_page,
    "AI Research Assistant": render_assistant_page,
    "Academic Task Manager": render_planner_page,
    "Weekly Research Brief": render_weekly_brief_page,
    "Agent Activity & Safety": render_agent_safety_page,
    "Settings & API Setup": render_settings_page,
}

with st.sidebar:
    st.markdown("## 🧠 StudyPilot AI")
    st.caption("Autonomous Research & Study OS")

    workspace = st.selectbox(
        "Workspace",
        [
            "Embedded AI & Systems Lab",
            "LLM Safety & Alignment",
            "Computer Vision Thesis",
            "General Academic Workspace",
        ],
    )

    page_choice = st.radio("Navigation", list(PAGES.keys()), label_visibility="collapsed")

    st.divider()
    if is_gemini_configured():
        st.success("Gemini AI: Configured")
    else:
        st.warning("Gemini AI: Key Not Set")

    if st.button("🛑 Emergency Stop Agent", width="stretch"):
        stopped = svc.kill_all_active_agents()
        st.toast(f"Kill switch activated ({stopped} active tasks stopped).")

PAGES[page_choice]()
