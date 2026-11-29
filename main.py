"""FastAPI application entry point for StudyPilot AI."""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import CORS_ORIGINS
from app.database.db import init_db
from app.routes import agent, analysis, assistant, discovery, library, overview, planner
from app.services.scheduler_service import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(
    title="StudyPilot AI API",
    description="Autonomous Research & Study Assistant Backend",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(overview.router)
app.include_router(discovery.router)
app.include_router(library.router)
app.include_router(analysis.router)
app.include_router(assistant.router)
app.include_router(planner.router)
app.include_router(agent.router)


@app.get("/")
def root():
    return {
        "app": "StudyPilot AI",
        "docs": "/docs",
        "health": "/api/health",
    }
