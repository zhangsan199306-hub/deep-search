from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from app.config import settings
from app.graph.orchestrator import orchestrator

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend"


app = FastAPI(title="Deep Research", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateSessionResponse(BaseModel):
    session_id: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    continue_clarification: bool = False


@app.get("/api/health")
async def health() -> dict:
    return {
        "ok": True,
        "model": settings.model_name,
        "clarification": settings.enable_clarification,
        "has_openai_key": bool(settings.openai_api_key),
        "has_tavily_key": bool(settings.tavily_api_key),
    }


@app.post("/api/sessions", response_model=CreateSessionResponse)
async def create_session() -> CreateSessionResponse:
    session = orchestrator.create_session()
    return CreateSessionResponse(session_id=session.id)


@app.post("/api/sessions/{session_id}/chat")
async def chat(session_id: str, body: ChatRequest) -> EventSourceResponse:
    try:
        session = orchestrator.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found") from exc

    if session.phase == "awaiting_user" or body.continue_clarification:
        stream = orchestrator.continue_with_answer(session_id, body.message)
    else:
        # Fresh research on existing session: reset research fields
        if session.phase in {"done", "idle"} and session.messages:
            session.research_brief = ""
            session.notes = []
            session.final_report = ""
            session.manager_history = []
            session.manager_iteration = 0
        stream = orchestrator.start(session_id, body.message)

    async def event_generator():
        async for event in stream:
            yield {
                "event": event.get("type", "message"),
                "data": json.dumps(event, ensure_ascii=False),
            }

    return EventSourceResponse(event_generator())


@app.get("/api/sessions/{session_id}/report")
async def get_report(session_id: str) -> dict:
    try:
        session = orchestrator.get(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found") from exc
    return {
        "session_id": session_id,
        "phase": session.phase,
        "brief": session.research_brief,
        "report": session.final_report,
        "notes_count": len(session.notes),
    }


if FRONTEND_DIR.exists():
    assets = FRONTEND_DIR / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")


def run() -> None:
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=False,
    )


if __name__ == "__main__":
    run()
