from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage

from app.agents.roles import (
    run_brief_writer,
    run_clarifier,
    run_compressor,
    run_manager_turn,
    run_researcher,
    run_writer,
    serialize_researcher_trace,
)
from app.config import settings


EventType = Literal[
    "status",
    "clarification",
    "verification",
    "brief",
    "manager",
    "research",
    "note",
    "report",
    "error",
    "done",
]


@dataclass
class Session:
    id: str
    messages: list = field(default_factory=list)
    research_brief: str = ""
    notes: list[str] = field(default_factory=list)
    final_report: str = ""
    manager_history: list = field(default_factory=list)
    manager_iteration: int = 0
    phase: str = "idle"  # idle | clarifying | awaiting_user | researching | writing | done
    pending_queue: asyncio.Queue | None = None


class ResearchOrchestrator:
    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}

    def create_session(self) -> Session:
        session = Session(id=str(uuid4()))
        self.sessions[session.id] = session
        return session

    def get(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            raise KeyError(session_id)
        return self.sessions[session_id]

    async def start(self, session_id: str, user_message: str) -> AsyncIterator[dict[str, Any]]:
        session = self.get(session_id)
        session.messages.append(HumanMessage(content=user_message))
        async for event in self._run_from_clarify(session):
            yield event

    async def continue_with_answer(
        self, session_id: str, user_message: str
    ) -> AsyncIterator[dict[str, Any]]:
        session = self.get(session_id)
        session.messages.append(HumanMessage(content=user_message))
        session.phase = "clarifying"
        async for event in self._run_from_clarify(session):
            yield event

    async def _emit(self, type_: EventType, message: str, **data: Any) -> dict[str, Any]:
        return {"type": type_, "message": message, **data}

    async def _run_from_clarify(self, session: Session) -> AsyncIterator[dict[str, Any]]:
        try:
            session.phase = "clarifying"
            yield await self._emit("status", "正在分析是否需要澄清…")

            clarification = await run_clarifier(session.messages)
            if clarification["need_clarification"] and clarification["question"]:
                session.phase = "awaiting_user"
                question = clarification["question"]
                session.messages.append(AIMessage(content=question))
                yield await self._emit(
                    "clarification",
                    question,
                    question=question,
                )
                yield await self._emit("done", "等待用户澄清", waiting_for_user=True)
                return

            verification = clarification.get("verification") or "已确认，开始研究。"
            session.messages.append(AIMessage(content=verification))
            yield await self._emit("verification", verification)

            # Brief
            yield await self._emit("status", "正在生成研究任务书…")
            session.research_brief = await run_brief_writer(session.messages)
            yield await self._emit("brief", "任务书已生成", brief=session.research_brief)

            # Manager loop
            session.phase = "researching"
            session.manager_history = []
            session.manager_iteration = 0
            session.notes = []

            while True:
                session.manager_iteration += 1
                yield await self._emit(
                    "manager",
                    f"经理规划中（第 {session.manager_iteration}/{settings.max_researcher_iterations} 轮）…",
                    iteration=session.manager_iteration,
                )

                history, decision = await run_manager_turn(
                    research_brief=session.research_brief,
                    notes=session.notes,
                    manager_iteration=session.manager_iteration,
                    prior_messages=session.manager_history or None,
                )
                session.manager_history = history

                action = decision["action"]
                if action == "think":
                    yield await self._emit(
                        "manager",
                        "经理正在思考…",
                        reflection=decision.get("reflection") or "",
                    )
                    # Immediately take another turn after think (counts toward iterations)
                    if session.manager_iteration >= settings.max_researcher_iterations:
                        yield await self._emit("manager", "已达经理轮次上限，进入写报告阶段")
                        break
                    continue

                if action == "complete":
                    yield await self._emit("manager", "研究阶段结束，准备写报告")
                    break

                topics = decision.get("topics") or []
                if not topics:
                    yield await self._emit("manager", "未获得有效子课题，结束研究阶段")
                    break

                topics = topics[: settings.max_concurrent_research_units]
                yield await self._emit(
                    "research",
                    f"派发 {len(topics)} 名研究员并行调研…",
                    topics=topics,
                )

                notes = await self._run_researchers_parallel(topics)
                for i, note in enumerate(notes, start=1):
                    session.notes.append(note)
                    yield await self._emit(
                        "note",
                        f"已整理第 {len(session.notes)} 份笔记",
                        index=i,
                        note_preview=note[:500],
                    )

                if session.manager_iteration >= settings.max_researcher_iterations:
                    yield await self._emit("manager", "已达经理轮次上限，进入写报告阶段")
                    break

            # Writer
            session.phase = "writing"
            yield await self._emit("status", "主笔正在撰写最终报告…")
            report = await run_writer(
                research_brief=session.research_brief,
                messages=session.messages,
                findings=session.notes,
            )
            session.final_report = report
            session.phase = "done"
            yield await self._emit("report", "报告已完成", report=report)
            yield await self._emit("done", "完成", waiting_for_user=False)
        except Exception as exc:  # noqa: BLE001
            session.phase = "idle"
            yield await self._emit("error", str(exc))
            yield await self._emit("done", "出错结束", waiting_for_user=False)

    async def _run_researchers_parallel(self, topics: list[str]) -> list[str]:
        async def one(topic: str) -> str:
            try:
                trace_msgs = await run_researcher(topic)
                trace = serialize_researcher_trace(trace_msgs)
                return await run_compressor(trace)
            except Exception as exc:  # noqa: BLE001
                return (
                    f"## 研究失败笔记\n\n子课题：{topic}\n\n"
                    f"错误：{exc}\n\nSources:\n（无）"
                )

        results = await asyncio.gather(*(one(t) for t in topics))
        return list(results)


orchestrator = ResearchOrchestrator()
