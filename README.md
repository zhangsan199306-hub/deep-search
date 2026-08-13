# Deep Research Web

多 Agent 深度研究 Web 应用：澄清 → 任务书 → 经理拆题派人 → Tavily 搜索 → 整理笔记 → Markdown 报告。

## 快速开始

1. 复制环境变量并填写：

```bash
copy .env.example .env
```

必填项：
- `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `MODEL_NAME`（默认 DeepSeek：`https://api.deepseek.com/v1` + `deepseek-chat`）
- `TAVILY_API_KEY`

2. 安装并启动（Windows 可用 `start.bat`）：

```bash
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

3. 打开浏览器访问：http://127.0.0.1:8000

前端为静态页面，由 FastAPI 一并托管，无需单独安装 Node。

## 目录

- `backend/app` — FastAPI + 多 Agent 研究流水线（SSE）
- `frontend` — 聊天 Web UI（澄清 / 进度 / Markdown 报告）
- `需求.md` — 产品规格与角色 Prompt

## 配置项

| 变量 | 说明 | 默认 |
|------|------|------|
| `MAX_CONCURRENT_RESEARCH_UNITS` | 同时研究员数 | 5 |
| `MAX_RESEARCHER_ITERATIONS` | 经理最大轮次 | 6 |
| `MAX_RESEARCHER_TOOL_CALLS` | 单研究员工具轮次 | 10 |
| `ENABLE_CLARIFICATION` | 是否启用澄清 | true |
