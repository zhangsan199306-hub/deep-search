from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT = Path(__file__).resolve().parents[2]
_ENV_CANDIDATES = (_ROOT / ".env", Path.cwd() / ".env", Path.cwd().parent / ".env")
_ENV_FILE = next((p for p in _ENV_CANDIDATES if p.exists()), _ROOT / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 以下为兜底默认值；实际以项目根目录 .env 为准
    openai_base_url: str = "https://api.deepseek.com/v1"
    openai_api_key: str = ""
    model_name: str = "deepseek-v4-pro"

    tavily_api_key: str = ""

    max_concurrent_research_units: int = 5
    max_researcher_iterations: int = 6
    max_researcher_tool_calls: int = 10
    enable_clarification: bool = True

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
