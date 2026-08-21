import { FormEvent, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bot, Box, ChevronDown, Clock3, Plus, Send, Sparkles, User, Wrench } from "lucide-react";
import { api, formatTime, streamNdjson } from "../api";
import { EmptyState, ErrorState } from "../components/PageState";
import { StatusBadge } from "../components/StatusBadge";
import type { AgentRun } from "../types";

type Message = { id: string; role: "user" | "assistant"; text: string; status?: string; tools?: Array<{ tool: string; arguments?: unknown; result?: unknown }> };
type StreamEvent = { event: string; session_id?: string; message?: string; content?: string; delta?: string; answer?: string; tool?: string; name?: string; arguments?: unknown; result?: unknown; duration_ms?: number; [key: string]: unknown };
type ConversationSession = { id: string; messages: Array<{ role: "user" | "assistant"; content: string; created_at: string }> };

const suggestions = ["推荐一款适合油皮的商品", "P1002 现在有库存吗？", "查询订单 O20260720001"];

export function PresalesPage() {
  const [messages, setMessages] = useState<Message[]>([{ id: "welcome", role: "assistant", text: "你好，我是售前 Agent。每个动态库存和订单答案都会查询业务工具，并留下可追踪的运行证据。" }]);
  const [sessionId, setSessionId] = useState<string | null>(() => sessionStorage.getItem("workbench_presales_session"));
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState("");
  const [selectedRun, setSelectedRun] = useState<AgentRun | null>(null);
  const messagesRef = useRef<HTMLDivElement>(null);
  const requestRef = useRef<AbortController | null>(null);
  const runs = useQuery({ queryKey: ["agent-runs"], queryFn: () => api<AgentRun[]>("/api/v1/agents/runs?limit=20") });
  const session = useQuery({ queryKey: ["presales-session", sessionId], queryFn: () => api<ConversationSession>(`/api/v1/agents/sessions/${sessionId}`), enabled: Boolean(sessionId), retry: false });
  useEffect(() => {
    const node = messagesRef.current;
    if (node) node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
  }, [messages]);
  useEffect(() => {
    if (!session.data || busy || session.data.messages.length === 0) return;
    setMessages(session.data.messages.map((item, index) => ({ id: `history-${item.created_at}-${index}`, role: item.role, text: item.content, status: "历史消息" })));
  }, [session.data]);
  useEffect(() => () => requestRef.current?.abort("unmount"), []);

  const send = async (value: string) => {
    const trimmed = value.trim(); if (!trimmed || busy) return;
    setQuestion(""); setBusy(true);
    requestRef.current?.abort("replaced");
    const controller = new AbortController(); requestRef.current = controller;
    const assistantId = crypto.randomUUID();
    setMessages(items => [...items, { id: crypto.randomUUID(), role: "user", text: trimmed }, { id: assistantId, role: "assistant", text: "", status: "正在分析问题…", tools: [] }]);
    try {
      await streamNdjson<StreamEvent>("/api/v1/agents/presales/chat/stream", { question: trimmed, session_id: sessionId }, event => applyEvent(event, assistantId), { signal: controller.signal, timeoutMs: 60_000 });
      runs.refetch();
    } catch (error) {
      setMessages(items => items.map(item => item.id === assistantId ? { ...item, text: error instanceof Error ? error.message : "Agent 执行失败", status: "失败" } : item));
    } finally { if (requestRef.current === controller) requestRef.current = null; setBusy(false); }
  };
  const applyEvent = (event: StreamEvent, id: string) => {
    if (event.event === "session" && event.session_id) { setSessionId(event.session_id); sessionStorage.setItem("workbench_presales_session", event.session_id); }
    setMessages(items => items.map(item => {
      if (item.id !== id) return item;
      if (event.event === "status") return { ...item, status: String(event.message || "正在执行…") };
      if (event.event === "delta") return { ...item, text: item.text + String(event.content || event.delta || ""), status: "正在生成回答…" };
      if (event.event === "tool") return { ...item, status: `正在调用 ${String(event.tool || event.name || "业务工具")}`, tools: [...(item.tools || []), { tool: String(event.tool || event.name || "tool"), arguments: event.arguments, result: event.result }] };
      if (event.event === "done") return { ...item, text: String(event.answer || item.text), status: event.duration_ms ? `完成 · ${event.duration_ms}ms` : "完成" };
      if (event.event === "error") return { ...item, text: String(event.message || "Agent 执行失败"), status: "失败" };
      return item;
    }));
  };
  const newChat = () => { sessionStorage.removeItem("workbench_presales_session"); setSessionId(null); setMessages([{ id: "welcome", role: "assistant", text: "新会话已建立。你可以继续查询商品、库存或订单。" }]); };
  const submit = (event: FormEvent) => { event.preventDefault(); send(question); };

  return <div className="presales-layout">
    <section className="chat-panel panel">
      <header className="chat-header"><div><span className="agent-avatar"><Bot /></span><span><strong>售前咨询 Agent</strong><small><i />工具与 RAG 可用</small></span></div><button className="button secondary small" onClick={newChat}><Plus size={15} />新会话</button></header>
      <div className="chat-messages" ref={messagesRef}>{messages.map(message => <article className={`chat-message ${message.role}`} key={message.id}>
        <span className="message-avatar">{message.role === "assistant" ? <Sparkles /> : <User />}</span><div><div className="message-bubble">{message.text || <span className="typing"><i /><i /><i /></span>}</div>{message.tools?.map((tool, index) => <details className="tool-call" key={`${tool.tool}-${index}`}><summary><Wrench size={14} />已调用 {tool.tool}<ChevronDown size={14} /></summary><pre>{JSON.stringify({ arguments: tool.arguments, result: tool.result }, null, 2)}</pre></details>)}{message.status && <small className="message-status">{message.status}</small>}</div>
      </article>)}</div>
      <div className="prompt-suggestions">{suggestions.map(item => <button key={item} onClick={() => send(item)} disabled={busy}>{item}</button>)}</div>
      <form className="chat-composer" onSubmit={submit}><textarea value={question} onChange={event => setQuestion(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); send(question); } }} placeholder="输入商品、库存或订单问题…" rows={2} maxLength={500} disabled={busy} />{busy ? <button type="button" className="cancel-send" onClick={() => requestRef.current?.abort("cancelled")}>取消</button> : <button type="submit" aria-label="发送" disabled={!question.trim()}><Send /></button>}</form>
    </section>
    <aside className="runs-panel panel"><header className="section-heading compact"><div><p className="eyebrow">RUN EVIDENCE</p><h2>最近运行</h2></div></header>{runs.error ? <ErrorState error={runs.error} retry={() => runs.refetch()} /> : runs.data?.length ? <div className="run-list">{runs.data.map(run => <button className={selectedRun?.id === run.id ? "active" : ""} key={run.id} onClick={async () => setSelectedRun(await api<AgentRun>(`/api/v1/agents/runs/${run.id}`))}><span><StatusBadge state={run.status === "success" ? "healthy" : "critical"} /><time>{formatTime(run.created_at)}</time></span><strong>{run.question}</strong><small><Clock3 />{run.duration_ms}ms · {run.rag_used ? "使用 RAG" : "工具链路"}</small></button>)}</div> : <EmptyState title="还没有运行证据" description="发送一次内部对话后，Run 会出现在这里。" />}{selectedRun && <div className="run-detail"><h3>运行详情</h3><p>{selectedRun.answer || selectedRun.error}</p>{selectedRun.tool_calls?.map(call => <details key={call.sequence}><summary><Box size={14} />{call.tool}</summary><pre>{JSON.stringify(call, null, 2)}</pre></details>)}</div>}</aside>
  </div>;
}
