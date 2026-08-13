const SESSION_KEY = "public_presales_session_id";
const messages = document.querySelector("#messages");
const form = document.querySelector("#chat-form");
const input = document.querySelector("#question");
const sendButton = document.querySelector("#send");
const sessionLabel = document.querySelector("#session-label");
const serviceStatus = document.querySelector("#service-status");

let sessionId = sessionStorage.getItem(SESSION_KEY);

function updateSessionLabel() {
  sessionLabel.textContent = sessionId ? `会话 ${sessionId.slice(-8)}` : "新会话";
}

function addMessage(role, content, trace = "") {
  const article = document.createElement("article");
  article.className = `message ${role}`;
  if (role === "assistant") {
    const avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.textContent = "AI";
    article.appendChild(avatar);
  }
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  const paragraph = document.createElement("p");
  paragraph.textContent = content;
  bubble.appendChild(paragraph);
  if (trace) {
    const detail = document.createElement("div");
    detail.className = "trace";
    detail.textContent = trace;
    bubble.appendChild(detail);
  }
  article.appendChild(bubble);
  messages.appendChild(article);
  messages.scrollTop = messages.scrollHeight;
  return article;
}

function resetConversation(message = "新对话已开始。请告诉我你想找什么商品。") {
  sessionStorage.removeItem(SESSION_KEY);
  sessionId = null;
  messages.innerHTML = "";
  addMessage("assistant", message);
  updateSessionLabel();
}

function formatWait(seconds) {
  if (!Number.isFinite(seconds) || seconds < 60) return "稍后";
  const hours = Math.ceil(seconds / 3600);
  return hours >= 24 ? "明天" : `约 ${hours} 小时后`;
}

async function submitQuestion(question) {
  addMessage("user", question);
  const loading = addMessage("assistant", "正在规划并查询业务数据…");
  loading.classList.add("loading");
  sendButton.disabled = true;
  input.disabled = true;

  try {
    const body = { question, session_id: sessionId || null };
    const response = await fetch("/api/v1/public/presales/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) {
      if (response.status === 409) {
        sessionStorage.removeItem(SESSION_KEY);
        sessionId = null;
      }
      if (response.status === 429) {
        throw new Error(`${data.detail}（可在${formatWait(data.retry_after_seconds)}重试）`);
      }
      throw new Error(data.detail || "请求暂时无法完成");
    }

    sessionId = data.session_id;
    sessionStorage.setItem(SESSION_KEY, sessionId);
    updateSessionLabel();
    const tools = data.tool_names.length ? `工具：${data.tool_names.join(" → ")} · ` : "";
    loading.remove();
    addMessage("assistant", data.answer, `${tools}耗时：${data.duration_ms} ms`);
  } catch (error) {
    loading.remove();
    addMessage("assistant", `暂时无法完成请求：${error.message}`);
    updateSessionLabel();
  } finally {
    sendButton.disabled = false;
    input.disabled = false;
    input.focus();
  }
}

async function checkStatus() {
  try {
    const response = await fetch("/api/v1/public/status", { cache: "no-store" });
    if (!response.ok) throw new Error("unavailable");
    serviceStatus.innerHTML = '<i class="dot"></i>AI 服务已连接';
  } catch {
    serviceStatus.innerHTML = '<i class="dot offline"></i>AI 服务暂不可用';
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = input.value.trim();
  if (!question || sendButton.disabled) return;
  input.value = "";
  submitQuestion(question);
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

document.querySelectorAll(".suggestions button").forEach((button) => {
  button.addEventListener("click", () => {
    input.value = button.textContent;
    input.focus();
  });
});

document.querySelector("#new-chat").addEventListener("click", () => resetConversation());

updateSessionLabel();
checkStatus();
