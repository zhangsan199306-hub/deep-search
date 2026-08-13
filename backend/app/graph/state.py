from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage


def merge_notes(left: list[str] | None, right: list[str] | None) -> list[str]:
    return (left or []) + (right or [])


class ResearchState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    research_brief: str
    notes: Annotated[list[str], merge_notes]
    final_report: str
    clarification_question: str
    clarification_verification: str
    need_clarification: bool
    manager_iteration: int
    status: str
    event_log: list[dict[str, Any]]


class ClarificationResult(TypedDict):
    need_clarification: bool
    question: str
    verification: str


class ManagerDecision(TypedDict):
    action: Literal["think", "research", "complete"]
    reflection: str
    topics: list[str]
