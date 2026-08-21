import { FormEvent, useState } from "react";
import { ArrowRight, LockKeyhole, Sparkles } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { api, jsonOptions } from "../api";
import { authStore } from "../auth";

export function LoginPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError("");
    const form = new FormData(event.currentTarget);
    try {
      const tokens = await api<{ access_token: string; refresh_token: string; role: string }>("/api/v1/auth/login", jsonOptions("POST", { username: form.get("username"), password: form.get("password") }));
      authStore.save(tokens); navigate("/workbench");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "登录失败"); }
    finally { setBusy(false); }
  };
  return <main className="login-page">
    <section className="login-story"><div className="brand-mark"><Sparkles /></div><p>小懒 AI 电商中枢</p><h1>所有智能，<br />都有可信的来路。</h1><span>连接业务 Agent、人工决策和可复核证据。</span><div className="login-rail"><i /><i /><i /><i /></div></section>
    <section className="login-panel"><form onSubmit={submit}><LockKeyhole /><p className="eyebrow">SECURE WORKBENCH</p><h2>进入管理工作台</h2><span>本机关闭认证时可直接返回工作台。</span><label>用户名<input name="username" autoComplete="username" required /></label><label>密码<input name="password" type="password" autoComplete="current-password" required /></label>{error && <p className="form-error">{error}</p>}<button className="button primary" disabled={busy}>{busy ? "正在验证…" : "登录"}<ArrowRight size={17} /></button><button className="text-button" type="button" onClick={() => navigate("/workbench")}>返回本机工作台</button></form></section>
  </main>;
}
