import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { BarChart3, Bot, Boxes, ClipboardCheck, Database, LayoutDashboard, LogOut, Menu, Package, Search, ShieldCheck, ShoppingBag, Sparkles, Stethoscope, X } from "lucide-react";
import { authStore } from "../auth";
import type { BusinessRole } from "../types";

type NavItem = { to: string; label: string; icon: typeof LayoutDashboard; end?: boolean; roles?: BusinessRole[] };
const allBusiness: BusinessRole[] = ["manager", "operator", "system_admin", "admin"];
const primary: NavItem[] = [
  { to: "/workbench", label: "经营总览", icon: LayoutDashboard, end: true },
  { to: "/workbench/products", label: "商品中心", icon: Package, roles: allBusiness },
  { to: "/workbench/orders", label: "订单中心", icon: ShoppingBag, roles: [...allBusiness, "customer_service", "service"] },
  { to: "/workbench/inventory", label: "库存中心", icon: Boxes, roles: allBusiness },
  { to: "/workbench/service", label: "客服中心", icon: Bot, roles: ["manager", "customer_service", "system_admin", "admin", "service"] },
  { to: "/workbench/analytics", label: "经营分析", icon: BarChart3, roles: ["manager", "operator", "system_admin", "admin"] },
];
const platform: NavItem[] = [
  { to: "/workbench/admin/tasks", label: "任务与审核", icon: ClipboardCheck, roles: ["manager", "operator", "system_admin", "admin"] },
  { to: "/workbench/admin/data-assets", label: "数据与素材", icon: Database, roles: ["operator", "system_admin", "admin"] },
  { to: "/workbench/admin/ai-governance", label: "AI 治理", icon: ShieldCheck, roles: ["system_admin", "admin"] },
  { to: "/workbench/admin/self-check", label: "项目自检", icon: Stethoscope, roles: ["system_admin", "admin"] },
];
const titles: Array<[string, string, string]> = [
  ["/admin/data-assets", "数据与素材", "维护进入业务与 AI 链路前的可信数据和内容资产。"],
  ["/admin/ai-governance", "AI 治理", "查看固定评测、Agent Run 与版本证据。"],
  ["/admin/self-check", "项目自检", "用运行与工程证据发现配置、数据和交付风险。"],
  ["/admin/tasks", "任务与审核", "集中处理跨业务任务、失败重试和人工审核。"],
  ["/analytics/content", "营销内容工具", "分开查看本次采集结果与历史热点证据。"],
  ["/analytics", "经营分析", "数据质检、运营建议审核与结果复盘。"],
  ["/products", "商品中心", "管理商品主数据、价格和销售状态。"],
  ["/orders", "订单中心", "查询订单并完成可审计的履约流转。"],
  ["/inventory", "库存中心", "监控库存预警、人工调整和变动流水。"],
  ["/service", "客服中心", "AI 客服助手基于当前商品、订单与库存回答。"],
  ["/workbench", "经营总览", "先处理影响交易与履约的事项。"],
];

export function Shell() {
  const [open, setOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const role = authStore.role() as BusinessRole;
  const allowed = (item: NavItem) => !item.roles || item.roles.includes(role);
  const visiblePrimary = primary.filter(allowed);
  const visiblePlatform = platform.filter(allowed);
  const [, title, subtitle] = titles.find(([path]) => path === "/workbench" ? location.pathname === path : location.pathname.includes(path)) || titles.at(-1)!;
  useEffect(() => { setSearchOpen(false); }, [location.pathname]);
  const nav = (items: NavItem[]) => items.map(({ to, label, icon: Icon, end }) => <NavLink key={to} to={to} end={end} onClick={() => setOpen(false)} className={({ isActive }) => isActive ? "active" : ""}><Icon size={18} /><span>{label}</span></NavLink>);
  const logout = () => { authStore.clear(); navigate("/workbench/login"); };
  return <div className="app-shell">
    <button className="mobile-menu" aria-label="打开导航" onClick={() => setOpen(true)}><Menu /></button>
    {open && <button className="nav-scrim" aria-label="关闭导航" onClick={() => setOpen(false)} />}
    <aside className={`sidebar ${open ? "open" : ""}`}>
      <header className="brand"><div className="brand-mark"><Sparkles size={20} /></div><div><strong>小懒电商</strong><span>B 端经营工作台</span></div><button className="close-nav" aria-label="关闭导航" onClick={() => setOpen(false)}><X /></button></header>
      <nav aria-label="工作台导航"><p>经营工作台</p>{nav(visiblePrimary)}{visiblePlatform.length > 0 && <><p>平台管理</p>{nav(visiblePlatform)}</>}</nav>
      <footer className="sidebar-footer"><div className="local-badge"><i /><span><strong>{role === "system_admin" ? "本机系统管理员" : role}</strong><small>模拟数据 · 单品牌</small></span></div>{authStore.accessToken() && <button onClick={logout}><LogOut size={16} />退出登录</button>}</footer>
    </aside>
    <main className="main-stage"><header className="topbar"><div><p className="context-label">ECOMMERCE BACKOFFICE</p><h1>{title}</h1><span>{subtitle}</span></div><div className="topbar-actions"><button className="search-trigger" onClick={() => setSearchOpen(!searchOpen)}><Search size={17} /><span>查找业务模块</span><kbd>⌘ K</kbd></button></div></header>{searchOpen && <QuickSearch items={[...visiblePrimary, ...visiblePlatform]} close={() => setSearchOpen(false)} />}<div className="page-content"><Outlet /></div></main>
  </div>;
}

function QuickSearch({ items, close }: { items: NavItem[]; close: () => void }) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const matches = items.filter(item => item.label.includes(query));
  return <div className="quick-search"><label><Search size={18} /><input autoFocus placeholder="输入页面名称…" value={query} onChange={event => setQuery(event.target.value)} /></label><div>{matches.map(item => <button key={item.to} onClick={() => { navigate(item.to); close(); }}><item.icon size={17} />{item.label}</button>)}</div></div>;
}
