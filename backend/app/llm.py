from __future__ import annotations

from langchain_openai import ChatOpenAI

from app.config import settings


def get_llm(temperature: float = 0.2) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.model_name,
        api_key=settings.openai_api_key or "missing-key",
        base_url=settings.openai_base_url,
        temperature=temperature,
    )
