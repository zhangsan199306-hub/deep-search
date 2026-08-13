const messagesEl = document.getElementById("messages");
const form = document.getElementById("chatForm");
const input = document.getElementById("input");
const sendBtn = document.getElementById("sendBtn");
const newSessionBtn = document.getElementById("newSessionBtn");
const healthStatus = document.getElementById("healthStatus");
const reportPanel = document.getElementById("reportPanel");
const reportContent = document.getElementById("reportContent");
const copyBtn = document.getElementById("copyBtn");
const downloadBtn = document.getElementById("downloadBtn");
const stageList = document.getElementById("stageList");

let sessionId = null;
let awaitingClarification = false;
let running = false;
let latestReport = "";

function setStage(stage) {
  const order = ["clarify", "brief", "research", "write"];
  const idx = order.indexOf(stage);
  stageList.querySelectorAll("li").forEach((li) => {
    const s = li.dataset.stage;
    const si = order.indexOf(s);
    li.classList.remove("active", "done");
    if (si < idx) li.classList.add("done");
    if (si === idx) li.classList.add("active");
  });
}

function clearMessages() {
  messagesEl.innerHTML = "";
  const hint = document.createElement("div");
  hint.className = "empty-hint";
  hint.innerHTML = `
    <h2>从问题开始一次深度研究</h2>
    <p>系统会按需澄清、拆题、并行搜索，并生成带来源的 Markdown 报告。</p>
  `;
  messagesEl.appendChild(hint);
}

function appendMessage(role, text) {
  const empty = messagesEl.querySelector(".empty-hint");
  if (empty) empty.remove();
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.textContent = text;
  messagesEl.appendChild(el);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return el;
}

function setRunning(value) {
  running = value;
  sendBtn.disabled = value;
  input.disabled = value;
  sendBtn.textContent = value ? "研究中…" : awaitingClarification ? "继续" : "开始研究";
}

async function ensureSession() {
  if (sessionId) return sessionId;
  const res = await fetch("/api/sessions", { method: "POST" });
  if (!res.ok) throw new Error("无法创建会话");
  const data = await res.json();
  sessionId = data.session_id;
  return sessionId;
}

async function refreshHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    const missing = [];
    if (!data.has_openai_key) missing.push("模型 Key");
    if (!data.has_tavily_key) missing.push("Tavily Key");
    if (missing.length) {
      healthStatus.className = "pill warn";
      healthStatus.textContent = `缺少配置：${missing.join("、")}`;
    } else {
      healthStatus.className = "pill ok";
      healthStatus.textContent = `就绪 · ${data.model}`;
    }
  } catch {
    healthStatus.className = "pill warn";
    healthStatus.textContent = "后端未连接";
  }
}

async function streamChat(message) {
  await ensureSession();
  setRunning(true);
  appendMessage("user", message);

  const res = await fetch(`/api/sessions/${sessionId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message,
      continue_clarification: awaitingClarification,
    }),
  });

  if (!res.ok) {
    appendMessage("error", `请求失败：${res.status}`);
    setRunning(false);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() || "";

    for (const chunk of chunks) {
      const lines = chunk.split("\n");
      let eventName = "message";
      let dataLine = "";
      for (const line of lines) {
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        if (line.startsWith("data:")) dataLine += line.slice(5).trim();
      }
      if (!dataLine) continue;
      let payload;
      try {
        payload = JSON.parse(dataLine);
      } catch {
        continue;
      }
      handleEvent(eventName, payload);
    }
  }

  setRunning(false);
}

function handleEvent(eventName, payload) {
  const type = payload.type || eventName;
  const message = payload.message || "";

  switch (type) {
    case "status":
      appendMessage("status", message);
      if (message.includes("澄清")) setStage("clarify");
      if (message.includes("任务书")) setStage("brief");
      if (message.includes("主笔") || message.includes("报告")) setStage("write");
      break;
    case "clarification":
      setStage("clarify");
      awaitingClarification = true;
      appendMessage("assistant", message);
      sendBtn.textContent = "继续";
      break;
    case "verification":
      awaitingClarification = false;
      appendMessage("assistant", message);
      setStage("brief");
      break;
    case "brief":
      setStage("brief");
      appendMessage("status", "任务书已生成");
      if (payload.brief) {
        appendMessage("assistant", `研究任务书：\n${payload.brief}`);
      }
      break;
    case "manager":
      setStage("research");
      appendMessage("status", message);
      break;
    case "research":
      setStage("research");
      appendMessage("status", message);
      break;
    case "note":
      appendMessage("status", message);
      break;
    case "report":
      setStage("write");
      latestReport = payload.report || "";
      reportPanel.classList.remove("hidden");
      reportContent.innerHTML = marked.parse(latestReport || "");
      appendMessage("assistant", "研究报告已完成，可在下方查看、复制或下载。");
      awaitingClarification = false;
      break;
    case "error":
      appendMessage("error", message || "未知错误");
      break;
    case "done":
      if (payload.waiting_for_user) {
        awaitingClarification = true;
        sendBtn.textContent = "继续";
      } else {
        awaitingClarification = false;
      }
      break;
    default:
      if (message) appendMessage("status", message);
  }
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  if (running) return;
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  try {
    await streamChat(text);
  } catch (err) {
    appendMessage("error", err.message || String(err));
    setRunning(false);
  }
});

newSessionBtn.addEventListener("click", async () => {
  sessionId = null;
  awaitingClarification = false;
  latestReport = "";
  reportPanel.classList.add("hidden");
  reportContent.innerHTML = "";
  clearMessages();
  setStage("");
  sendBtn.textContent = "开始研究";
  await ensureSession();
});

copyBtn.addEventListener("click", async () => {
  if (!latestReport) return;
  await navigator.clipboard.writeText(latestReport);
  copyBtn.textContent = "已复制";
  setTimeout(() => (copyBtn.textContent = "复制"), 1200);
});

downloadBtn.addEventListener("click", () => {
  if (!latestReport) return;
  const blob = new Blob([latestReport], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `deep-research-${Date.now()}.md`;
  a.click();
  URL.revokeObjectURL(url);
});

input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    form.requestSubmit();
  }
});

clearMessages();
refreshHealth();
ensureSession().catch(() => {});
