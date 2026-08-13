from __future__ import annotations

from langchain_core.tools import tool
from tavily import TavilyClient

from app.config import settings


@tool
def think_tool(reflection: str) -> str:
    """Record reflection on progress, gaps, and next steps. Does not search the web."""
    return f"Reflection recorded: {reflection}"


@tool
def ResearchComplete() -> str:
    """Signal that enough information has been gathered and research can stop."""
    return "Research marked complete."


@tool
def tavily_search(query: str, max_results: int = 5) -> str:
    """Search the web via Tavily and return titles, URLs, and content snippets."""
    if not settings.tavily_api_key:
        return (
            "Search failed: TAVILY_API_KEY is not configured. "
            "Please set it in .env and retry."
        )
    try:
        client = TavilyClient(api_key=settings.tavily_api_key)
        response = client.search(
            query=query,
            max_results=max_results,
            include_answer=False,
            include_raw_content=False,
        )
        results = response.get("results") or []
        if not results:
            return f"No results found for query: {query}"
        lines: list[str] = []
        for i, item in enumerate(results, start=1):
            title = item.get("title") or "Untitled"
            url = item.get("url") or ""
            content = (item.get("content") or "").strip()
            lines.append(f"[{i}] {title}\nURL: {url}\nSnippet: {content}")
        return "\n\n".join(lines)
    except Exception as exc:  # noqa: BLE001 - degrade gracefully for the agent loop
        return f"Search failed for '{query}': {exc}. Continue with other queries if possible."
