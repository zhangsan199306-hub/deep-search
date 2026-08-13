"""End-to-end smoke test against local Deep Research API."""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
QUERY = "用一两句话说明什么是搜索引擎。研究范围尽量小，尽快结束。"


def http_json(method: str, path: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def stream_chat(session_id: str, message: str, continue_clarification: bool = False) -> list[dict]:
    body = json.dumps(
        {"message": message, "continue_clarification": continue_clarification}
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE}/api/sessions/{session_id}/chat",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
    )
    events: list[dict] = []
    started = time.time()
    with urllib.request.urlopen(req, timeout=600) as resp:
        buffer = ""
        while True:
            chunk = resp.read(256)
            if not chunk:
                break
            buffer += chunk.decode("utf-8", errors="replace").replace("\r\n", "\n")
            while "\n\n" in buffer:
                block, buffer = buffer.split("\n\n", 1)
                data_line = ""
                event_name = "message"
                for line in block.split("\n"):
                    if line.startswith("event:"):
                        event_name = line[6:].strip()
                    if line.startswith("data:"):
                        data_line += line[5:].strip()
                if not data_line:
                    continue
                try:
                    payload = json.loads(data_line)
                except json.JSONDecodeError:
                    print("BAD_JSON", data_line[:200])
                    continue
                payload["_event"] = event_name
                events.append(payload)
                t = payload.get("type", event_name)
                msg = (payload.get("message") or "")[:120]
                print(f"[{time.time()-started:6.1f}s] {t}: {msg}")
                if t == "error":
                    print("ERROR_DETAIL:", payload)
                if t == "done":
                    return events
        # flush trailing block without final blank line
        if buffer.strip():
            data_line = ""
            event_name = "message"
            for line in buffer.split("\n"):
                if line.startswith("event:"):
                    event_name = line[6:].strip()
                if line.startswith("data:"):
                    data_line += line[5:].strip()
            if data_line:
                try:
                    payload = json.loads(data_line)
                    payload["_event"] = event_name
                    events.append(payload)
                    print(f"[{time.time()-started:6.1f}s] flush:{payload.get('type')}")
                except json.JSONDecodeError:
                    pass
    return events


def main() -> int:
    print("=== health ===")
    health = http_json("GET", "/api/health")
    print(health)
    if not health.get("has_openai_key") or not health.get("has_tavily_key"):
        print("FAIL: missing keys")
        return 1

    print("=== create session ===")
    session = http_json("POST", "/api/sessions")
    sid = session["session_id"]
    print("session:", sid)

    print("=== chat ===")
    try:
        events = stream_chat(sid, QUERY)
    except urllib.error.HTTPError as exc:
        print("HTTPError", exc.code, exc.read().decode("utf-8", errors="replace")[:1000])
        return 1
    except Exception as exc:  # noqa: BLE001
        print("EXCEPTION", type(exc).__name__, exc)
        return 1

    types = [e.get("type") for e in events]
    print("=== event types ===")
    print(types)

    if "clarification" in types:
        print("=== answering clarification ===")
        answer = "不需要特别限定来源，用中文写一份简短说明即可。"
        try:
            events2 = stream_chat(sid, answer, continue_clarification=True)
        except Exception as exc:  # noqa: BLE001
            print("EXCEPTION after clarification", type(exc).__name__, exc)
            return 1
        types2 = [e.get("type") for e in events2]
        print("=== event types after clarification ===")
        print(types2)
        events = events2

    report_events = [e for e in events if e.get("type") == "report"]
    error_events = [e for e in events if e.get("type") == "error"]
    if error_events:
        print("FAIL: got error events")
        return 2
    if not report_events:
        print("FAIL: no report")
        return 3
    report = report_events[-1].get("report") or ""
    print("=== report preview ===")
    print(report[:800])
    print("=== PASS report_len=", len(report), "===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
