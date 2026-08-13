const loading = document.querySelector("#loading");
const empty = document.querySelector("#empty");
const dashboard = document.querySelector("#dashboard");

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function renderMetrics(metrics) {
  const root = document.querySelector("#metrics");
  root.replaceChildren(...metrics.map((item) => {
    const card = element("article", "metric");
    card.append(element("span", "", item.label), element("strong", "", item.display));
    return card;
  }));
}

function renderAnomalies(anomalies) {
  const root = document.querySelector("#anomalies");
  if (!anomalies.length) {
    root.append(element("p", "muted", "当前版本未命中预设异常阈值。"));
    return;
  }
  root.replaceChildren(...anomalies.map((item) => {
    const card = element("div", `signal ${item.severity}`);
    card.append(
      element("span", "badge", item.severity === "critical" ? "严重" : "关注"),
      element("strong", "", `${item.metric} · ${item.scope}`),
      element("p", "", item.message),
    );
    return card;
  }));
}

function renderSuggestions(suggestions) {
  const root = document.querySelector("#suggestions");
  if (!suggestions.length) {
    root.append(element("p", "muted", "暂无行动建议。"));
    return;
  }
  root.replaceChildren(...suggestions.map((item) => {
    const card = element("div", "suggestion");
    const priority = element("span", "priority", item.priority);
    const title = element("strong", "", item.title);
    title.appendChild(priority);
    card.append(title, element("p", "", item.reason));
    return card;
  }));
}

function renderReviews(reviews) {
  const root = document.querySelector("#reviews");
  if (!reviews.length) {
    root.append(element("p", "muted", "暂无已完成复盘；建议必须经过人工审核后才会形成行动任务。"));
    return;
  }
  root.replaceChildren(...reviews.map((item) => {
    const card = element("article", "review");
    const deltas = element("div", "deltas");
    Object.entries(item.deltas).forEach(([name, value]) => {
      const formatted = value === null ? "暂无" : `${value >= 0 ? "+" : ""}${Number(value).toFixed(4)}`;
      deltas.append(element("span", "", `${name} ${formatted}`));
    });
    card.append(element("strong", "", item.title), element("p", "", item.note), deltas);
    return card;
  }));
}

async function loadSummary() {
  try {
    const response = await fetch("/api/v1/public/operations/summary", { cache: "no-store" });
    if (!response.ok) throw new Error("运营摘要暂不可用");
    const data = await response.json();
    loading.classList.add("hidden");
    document.querySelector("#data-notice").textContent = data.data_notice;
    if (!data.available) {
      empty.classList.remove("hidden");
      return;
    }
    document.querySelector("#quality-score").textContent = Number(data.quality_score).toFixed(0);
    document.querySelector("#row-count").textContent = data.row_count;
    document.querySelector("#summary").textContent = data.summary || "系统已完成确定性指标计算与规则分析。";
    renderMetrics(data.metrics);
    renderAnomalies(data.anomalies);
    renderSuggestions(data.suggestions);
    renderReviews(data.completed_reviews);
    dashboard.classList.remove("hidden");
  } catch (error) {
    loading.innerHTML = `<strong>页面暂时无法读取数据</strong><span>${error.message}</span>`;
  }
}

loadSummary();
