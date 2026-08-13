from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool

from app.config import settings
from app.llm import get_llm
from app.prompts import (
    BRIEF_PROMPT,
    CLARIFIER_PROMPT,
    COMPRESSOR_HUMAN_PROMPT,
    COMPRESSOR_SYSTEM_PROMPT,
    MANAGER_PROMPT,
    RESEARCHER_PROMPT,
    WRITER_PROMPT,
    today,
)
from app.tools.search import ResearchComplete, tavily_search, think_tool


@tool("ConductResearch")
def ConductResearchTool(research_topic: str) -> str:
    """Dispatch a researcher to investigate a detailed sub-topic. Provide a full paragraph."""
    return f"Research dispatched: {research_topic}"


def format_messages(messages: list[BaseMessage]) -> str:
    lines: list[str] = []
    for msg in messages:
        role = getattr(msg, "type", "unknown")
        content = msg.content if isinstance(msg.content, str) else str(msg.content)
        if role == "human":
            lines.append(f"User: {content}")
        elif role == "ai":
            lines.append(f"Assistant: {content}")
        else:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


def extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            raise
        return json.loads(match.group(0))


def _ack_tool_calls(history: list[BaseMessage], tool_calls: list[dict], content_for: dict[str, str]) -> None:
    """Append a ToolMessage for every tool call so the chat history stays valid."""
    for call in tool_calls:
        name = call.get("name") or ""
        history.append(
            ToolMessage(
                content=content_for.get(name, f"{name} acknowledged."),
                tool_call_id=call["id"],
            )
        )


async def run_clarifier(messages: list[BaseMessage]) -> dict[str, Any]:
    if not settings.enable_clarification:
        return {
            "need_clarification": False,
            "question": "",
            "verification": "Clarification disabled. Starting research now.",
        }

    prompt = CLARIFIER_PROMPT.format(date=today(), messages=format_messages(messages))
    llm = get_llm(temperature=0)
    response = await llm.ainvoke([HumanMessage(content=prompt)])
    content = response.content if isinstance(response.content, str) else str(response.content)
    try:
        data = extract_json(content)
    except Exception:  # noqa: BLE001
        return {
            "need_clarification": False,
            "question": "",
            "verification": "Understood. Starting research now.",
        }
    return {
        "need_clarification": bool(data.get("need_clarification")),
        "question": str(data.get("question") or ""),
        "verification": str(data.get("verification") or ""),
    }


async def run_brief_writer(messages: list[BaseMessage]) -> str:
    prompt = BRIEF_PROMPT.format(date=today(), messages=format_messages(messages))
    llm = get_llm(temperature=0.2)
    response = await llm.ainvoke([HumanMessage(content=prompt)])
    return response.content if isinstance(response.content, str) else str(response.content)


async def run_manager_turn(
    research_brief: str,
    notes: list[str],
    manager_iteration: int,
    prior_messages: list[BaseMessage] | None = None,
) -> tuple[list[BaseMessage], dict[str, Any]]:
    """One manager decision cycle: think / dispatch / complete."""
    llm = get_llm(temperature=0.2).bind_tools(
        [think_tool, ConductResearchTool, ResearchComplete]
    )
    system = MANAGER_PROMPT.format(
        date=today(),
        max_concurrent_research_units=settings.max_concurrent_research_units,
        max_researcher_iterations=settings.max_researcher_iterations,
    )
    history = list(prior_messages or [])
    if not history:
        user_content = (
            f"研究任务书：\n{research_brief}\n\n"
            f"当前已收集笔记数：{len(notes)}\n"
            f"当前轮次：{manager_iteration}/{settings.max_researcher_iterations}\n"
        )
        if notes:
            preview = "\n\n---\n\n".join(notes[-3:])
            user_content += f"\n最近笔记预览：\n{preview}"
        history = [
            SystemMessage(content=system),
            HumanMessage(content=user_content),
        ]
    else:
        history.append(
            HumanMessage(
                content=(
                    f"当前轮次：{manager_iteration}/{settings.max_researcher_iterations}。"
                    f"已有笔记 {len(notes)} 份。"
                    "请继续：先 think_tool，再派人，或 ResearchComplete。"
                )
            )
        )

    if manager_iteration >= settings.max_researcher_iterations:
        return history, {
            "action": "complete",
            "reflection": "Reached manager iteration limit; finishing with available notes.",
            "topics": [],
        }

    ai: AIMessage = await llm.ainvoke(history)
    history.append(ai)

    tool_calls = getattr(ai, "tool_calls", None) or []
    if not tool_calls:
        if notes:
            return history, {"action": "complete", "reflection": str(ai.content or ""), "topics": []}
        return history, {
            "action": "think",
            "reflection": str(ai.content or "Need to plan next steps."),
            "topics": [],
        }

    if any(c.get("name") == "ResearchComplete" for c in tool_calls):
        _ack_tool_calls(
            history,
            tool_calls,
            {
                "ResearchComplete": ResearchComplete.invoke({}),
                "think_tool": "Skipped because ResearchComplete was chosen.",
                "ConductResearch": "Skipped because ResearchComplete was chosen.",
            },
        )
        return history, {"action": "complete", "reflection": "", "topics": []}

    think_calls = [c for c in tool_calls if c.get("name") == "think_tool"]
    research_calls = [c for c in tool_calls if c.get("name") == "ConductResearch"]

    # Rule: think_tool must not mix with other tools — honor think only this turn
    if think_calls and research_calls:
        reflection = think_calls[0].get("args", {}).get("reflection", "")
        contents = {
            "think_tool": think_tool.invoke({"reflection": reflection}),
            "ConductResearch": "Deferred: think_tool must run alone. Will dispatch next turn.",
        }
        _ack_tool_calls(history, tool_calls, contents)
        return history, {"action": "think", "reflection": reflection, "topics": []}

    if think_calls and not research_calls:
        reflection = think_calls[0].get("args", {}).get("reflection", "")
        _ack_tool_calls(
            history,
            tool_calls,
            {"think_tool": think_tool.invoke({"reflection": reflection})},
        )
        return history, {"action": "think", "reflection": reflection, "topics": []}

    topics: list[str] = []
    research_index = 0
    for call in tool_calls:
        name = call.get("name")
        if name == "ConductResearch":
            topic = call.get("args", {}).get("research_topic") or ""
            if research_index < settings.max_concurrent_research_units and topic:
                topics.append(topic)
                history.append(
                    ToolMessage(
                        content=f"Dispatched researcher for: {topic[:200]}",
                        tool_call_id=call["id"],
                    )
                )
            else:
                history.append(
                    ToolMessage(
                        content="Dropped: concurrency limit reached.",
                        tool_call_id=call["id"],
                    )
                )
            research_index += 1
        else:
            history.append(
                ToolMessage(content="Acknowledged.", tool_call_id=call["id"])
            )
    return history, {"action": "research", "reflection": "", "topics": topics}


async def run_researcher(research_topic: str) -> list[BaseMessage]:
    """Run a researcher agent loop with tavily_search + think_tool."""
    tools = [tavily_search, think_tool, ResearchComplete]
    llm = get_llm(temperature=0.2).bind_tools(tools)

    messages: list[BaseMessage] = [
        SystemMessage(content=RESEARCHER_PROMPT.format(date=today())),
        HumanMessage(content=research_topic),
    ]

    search_count = 0
    for _ in range(settings.max_researcher_tool_calls):
        ai: AIMessage = await llm.ainvoke(messages)
        messages.append(ai)
        tool_calls = getattr(ai, "tool_calls", None) or []
        if not tool_calls:
            break

        if any(c.get("name") == "ResearchComplete" for c in tool_calls):
            for call in tool_calls:
                name = call.get("name")
                if name == "ResearchComplete":
                    content = ResearchComplete.invoke({})
                elif name == "think_tool":
                    content = "Skipped: research complete."
                elif name == "tavily_search":
                    content = "Skipped: research complete."
                else:
                    content = "Skipped."
                messages.append(ToolMessage(content=content, tool_call_id=call["id"]))
            break

        search_calls = [c for c in tool_calls if c.get("name") == "tavily_search"]
        think_calls = [c for c in tool_calls if c.get("name") == "think_tool"]

        if search_calls and think_calls:
            for call in tool_calls:
                if call.get("name") == "tavily_search" and call is search_calls[0]:
                    result = tavily_search.invoke(call.get("args") or {})
                    messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))
                    search_count += 1
                elif call.get("name") == "tavily_search":
                    messages.append(
                        ToolMessage(
                            content="Deferred: one search at a time.",
                            tool_call_id=call["id"],
                        )
                    )
                else:
                    messages.append(
                        ToolMessage(
                            content="Deferred: think after search returns.",
                            tool_call_id=call["id"],
                        )
                    )
            continue

        if search_calls:
            for i, call in enumerate(search_calls):
                if i == 0:
                    result = tavily_search.invoke(call.get("args") or {})
                    messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))
                    search_count += 1
                else:
                    messages.append(
                        ToolMessage(
                            content="Deferred: one search at a time.",
                            tool_call_id=call["id"],
                        )
                    )
            for call in tool_calls:
                if call.get("name") != "tavily_search":
                    messages.append(
                        ToolMessage(content="Acknowledged.", tool_call_id=call["id"])
                    )
            if search_count >= 5:
                messages.append(
                    HumanMessage(
                        content="You have reached the search limit for this topic. Call ResearchComplete now."
                    )
                )
            continue

        if think_calls:
            for call in tool_calls:
                if call.get("name") == "think_tool":
                    result = think_tool.invoke(call.get("args") or {})
                    messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))
                else:
                    messages.append(
                        ToolMessage(content="Acknowledged.", tool_call_id=call["id"])
                    )
            continue

        for call in tool_calls:
            messages.append(ToolMessage(content="Unknown tool.", tool_call_id=call["id"]))

    return messages


def serialize_researcher_trace(messages: list[BaseMessage]) -> str:
    parts: list[str] = []
    for msg in messages:
        if isinstance(msg, SystemMessage):
            continue
        if isinstance(msg, HumanMessage):
            parts.append(f"[User]\n{msg.content}")
        elif isinstance(msg, AIMessage):
            content = msg.content if isinstance(msg.content, str) else str(msg.content)
            if content:
                parts.append(f"[Assistant]\n{content}")
            for call in getattr(msg, "tool_calls", None) or []:
                parts.append(
                    f"[ToolCall] {call.get('name')} args={json.dumps(call.get('args') or {}, ensure_ascii=False)}"
                )
        elif isinstance(msg, ToolMessage):
            parts.append(f"[ToolResult]\n{msg.content}")
    return "\n\n".join(parts)


async def run_compressor(researcher_trace: str) -> str:
    llm = get_llm(temperature=0.1)
    response = await llm.ainvoke(
        [
            SystemMessage(content=COMPRESSOR_SYSTEM_PROMPT.format(date=today())),
            HumanMessage(content=researcher_trace),
            HumanMessage(content=COMPRESSOR_HUMAN_PROMPT),
        ]
    )
    return response.content if isinstance(response.content, str) else str(response.content)


async def run_writer(
    research_brief: str,
    messages: list[BaseMessage],
    findings: list[str],
) -> str:
    llm = get_llm(temperature=0.3)
    prompt = WRITER_PROMPT.format(
        date=today(),
        research_brief=research_brief,
        messages=format_messages(messages),
        findings="\n\n=====\n\n".join(findings) if findings else "(暂无笔记)",
    )
    response = await llm.ainvoke([HumanMessage(content=prompt)])
    return response.content if isinstance(response.content, str) else str(response.content)
