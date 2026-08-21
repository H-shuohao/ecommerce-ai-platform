import asyncio
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.schemas.self_check import SelfCheckItem, SelfCheckReport, SelfCheckSummary
from config import settings
from database import Database, database


class SelfCheckService:
    def __init__(self, db: Database = database) -> None:
        self.db = db

    @staticmethod
    def _item(id: str, category: str, status: str, title: str, detail: str, evidence: dict | None = None, action_route: str | None = None, suggestion: str | None = None) -> SelfCheckItem:
        return SelfCheckItem(id=id, category=category, status=status, title=title, detail=detail, evidence=evidence or {}, action_route=action_route, suggestion=suggestion)

    def run_runtime(self) -> SelfCheckReport:
        started = time.perf_counter(); checks: list[SelfCheckItem] = []
        checks.append(self._safe_check("configuration.core", "configuration", "部署与依赖配置", self._configuration_check))
        try:
            checks.extend(self._database_checks())
        except Exception as error:
            checks.append(self._failure("database.integrity", "database", "SQLite 检查", error))
        checks.append(self._safe_check("database.active_releases", "database", "可信数据版本", self._release_check))
        checks.append(self._safe_check("jobs.stale", "jobs", "卡死任务", self._job_check))
        checks.append(self._safe_check("database.assets", "database", "本地素材文件", self._asset_check))
        checks.append(self._safe_check("database.hotspot_duplicates", "database", "重复热点信号", self._duplicate_hotspot_check))
        checks.append(self._safe_check("ai.recent_runs", "ai", "近期 Agent 运行", self._agent_check))
        checks.append(self._safe_check("ai.evaluation", "ai", "固定评测", self._evaluation_check))
        checks.append(self._safe_check("frontend.bundle", "frontend", "工作台构建产物", self._frontend_check))
        summary = SelfCheckSummary(
            passed=sum(item.status == "passed" for item in checks),
            warnings=sum(item.status == "warning" for item in checks),
            failed=sum(item.status == "failed" for item in checks),
            skipped=sum(item.status == "skipped" for item in checks),
        )
        status = "failed" if summary.failed else ("warning" if summary.warnings else "passed")
        report = SelfCheckReport(id=str(uuid.uuid4()), mode="runtime", status=status, generated_at=datetime.now(timezone.utc).isoformat(), duration_ms=round((time.perf_counter() - started) * 1000), summary=summary, checks=checks)
        self.save(report)
        return report

    def _failure(self, item_id: str, category: str, title: str, error: Exception) -> SelfCheckItem:
        return self._item(item_id, category, "failed", title, f"检查执行失败：{type(error).__name__}", {"error": str(error)[:500]}, suggestion="根据证据定位异常；其他检查结果仍然有效。")

    def _safe_check(self, item_id: str, category: str, title: str, operation) -> SelfCheckItem:
        try:
            return operation()
        except Exception as error:
            return self._failure(item_id, category, title, error)

    def _configuration_check(self) -> SelfCheckItem:
        required = {"llm": bool(settings.ARK_API_KEY and settings.ARK_ENDPOINT_ID), "rag": bool(settings.VOLC_AK and settings.VOLC_SK and settings.VOLC_ACCOUNT_ID and settings.KB_COLLECTION_NAME)}
        missing = [name for name, ready in required.items() if not ready]
        if missing: return self._item("configuration.core", "configuration", "warning", "外部 AI 依赖未全部就绪", "本地业务功能可用，但部分 Agent 能力会降级。", {"missing": missing}, "/workbench/admin/self-check")
        auth_warning = settings.APP_ENV == "production" and not settings.API_AUTH_ENABLED
        return self._item("configuration.core", "configuration", "failed" if auth_warning else "passed", "部署与依赖配置", "生产环境认证未启用。" if auth_warning else "核心 AI 依赖和当前环境配置可用。", {"environment": settings.APP_ENV, "auth_enabled": settings.API_AUTH_ENABLED})

    def _database_checks(self) -> list[SelfCheckItem]:
        try:
            with self.db.lock:
                integrity = self.db.connection.execute("PRAGMA quick_check").fetchone()[0]
                foreign = self.db.connection.execute("PRAGMA foreign_key_check").fetchall()
            return [
                self._item("database.integrity", "database", "passed" if integrity == "ok" else "failed", "SQLite 完整性", str(integrity), {"result": integrity}, "/workbench/admin/self-check"),
                self._item("database.foreign_keys", "database", "passed" if not foreign else "failed", "数据关联完整性", "没有外键孤儿记录。" if not foreign else f"发现 {len(foreign)} 条外键异常。", {"violations": len(foreign)}),
            ]
        except Exception as error:
            return [self._item("database.integrity", "database", "failed", "SQLite 检查失败", str(error))]

    def _release_check(self) -> SelfCheckItem:
        with self.db.lock: rows=self.db.connection.execute("SELECT dataset,COUNT(*) AS count FROM data_releases WHERE is_active=1 AND status='published' GROUP BY dataset").fetchall()
        datasets={row["dataset"]:row["count"] for row in rows}; ok=all(count == 1 for count in datasets.values()) and "commerce" in datasets
        return self._item("database.active_releases", "database", "passed" if ok else "warning", "可信数据版本", "商品数据存在唯一激活版本。" if ok else "缺少商品激活版本或同一数据集存在多个激活版本。", {"active": datasets}, "/workbench/admin/data-assets")

    def _job_check(self) -> SelfCheckItem:
        cutoff=(datetime.now(timezone.utc)-timedelta(minutes=30)).isoformat()
        with self.db.lock:
            content=self.db.connection.execute("SELECT COUNT(*) FROM content_generation_jobs WHERE status IN ('queued','running') AND updated_at < ?", (cutoff,)).fetchone()[0]
            hotspots=self.db.connection.execute("SELECT COUNT(*) FROM hotspot_runs WHERE status IN ('queued','running') AND updated_at < ?", (cutoff,)).fetchone()[0]
            clips=self.db.connection.execute("SELECT COUNT(*) FROM live_clip_pipeline_jobs WHERE status IN ('queued','running') AND updated_at < ?", (cutoff,)).fetchone()[0]
        total=content+hotspots+clips
        return self._item("jobs.stale", "jobs", "warning" if total else "passed", "卡死任务", f"发现 {total} 个超过 30 分钟未更新的任务。" if total else "没有发现卡死的异步任务。", {"content":content,"hotspots":hotspots,"live_clips":clips}, "/workbench/admin/tasks")

    def _asset_check(self) -> SelfCheckItem:
        with self.db.lock: rows=self.db.connection.execute("SELECT id,uri FROM media_assets WHERE storage_provider='local' AND status='active'").fetchall()
        root=Path(settings.ASSET_STORAGE_DIR); missing=[row["id"] for row in rows if not (root / str(row["uri"]).removeprefix("local-asset://")).is_file()]
        return self._item("database.assets", "database", "warning" if missing else "passed", "本地素材文件", f"{len(missing)} 条素材记录缺少物理文件。" if missing else "本地素材记录与文件一致。", {"checked":len(rows),"missing":missing[:20]}, "/workbench/admin/data-assets")

    def _duplicate_hotspot_check(self) -> SelfCheckItem:
        with self.db.lock: rows=self.db.connection.execute("SELECT fingerprint,COUNT(*) AS count FROM hotspot_candidates GROUP BY fingerprint HAVING COUNT(*)>1").fetchall()
        return self._item("database.hotspot_duplicates", "database", "warning" if rows else "passed", "重复热点信号", f"历史库中有 {len(rows)} 组跨班次重复热点，界面会聚合显示。" if rows else "没有跨班次重复热点。", {"groups":len(rows)}, "/workbench/analytics/content")

    def _agent_check(self) -> SelfCheckItem:
        with self.db.lock: rows=self.db.connection.execute("SELECT status FROM agent_runs ORDER BY created_at DESC LIMIT 20").fetchall()
        failed=sum(row["status"] != "success" for row in rows); rate=(failed/len(rows)*100) if rows else 0
        return self._item("ai.recent_runs", "ai", "warning" if rate >= 20 else "passed", "近期 Agent 运行", f"最近 {len(rows)} 次运行失败率 {rate:.1f}%", {"runs":len(rows),"failed":failed,"failure_rate":rate}, "/workbench/admin/ai-governance")

    def _evaluation_check(self) -> SelfCheckItem:
        with self.db.lock: row=self.db.connection.execute("SELECT pass_rate,created_at FROM evaluation_runs ORDER BY created_at DESC LIMIT 1").fetchone()
        if not row: return self._item("ai.evaluation", "ai", "warning", "固定评测", "还没有固定评测记录。", action_route="/workbench/admin/ai-governance")
        return self._item("ai.evaluation", "ai", "passed" if row["pass_rate"] >= 90 else "warning", "固定评测", f"最近评测通过率 {row['pass_rate']:.1f}%", {"pass_rate":row["pass_rate"],"created_at":row["created_at"]}, "/workbench/admin/ai-governance")

    def _frontend_check(self) -> SelfCheckItem:
        root=Path(__file__).resolve().parent.parent / "web" / "workbench-dist"
        files=[path for path in root.rglob("*") if path.is_file()] if root.exists() else []
        total=sum(path.stat().st_size for path in files)
        if not (root / "index.html").is_file(): return self._item("frontend.bundle", "frontend", "failed", "工作台构建产物", "缺少 index.html，请运行 npm run build。")
        warning=total > 15*1024*1024 or len(files)>500
        return self._item("frontend.bundle", "frontend", "warning" if warning else "passed", "工作台构建体积", f"{len(files)} 个文件，共 {total/1024/1024:.1f} MB。", {"files":len(files),"bytes":total}, "/workbench/admin/self-check")

    def save(self, report: SelfCheckReport) -> None:
        with self.db.lock, self.db.connection:
            self.db.connection.execute("INSERT OR REPLACE INTO self_check_reports (id,mode,status,report_json,generated_at,duration_ms) VALUES (?,?,?,?,?,?)", (report.id,report.mode,report.status,report.model_dump_json(),report.generated_at,report.duration_ms))
            stale=self.db.connection.execute("SELECT id FROM self_check_reports WHERE mode=? ORDER BY generated_at DESC LIMIT -1 OFFSET 20", (report.mode,)).fetchall()
            if stale: self.db.connection.executemany("DELETE FROM self_check_reports WHERE id=?", [(row["id"],) for row in stale])

    def list_reports(self, mode: str | None = None, limit: int = 20) -> list[SelfCheckReport]:
        sql="SELECT report_json FROM self_check_reports"; values=[]
        if mode: sql += " WHERE mode=?"; values.append(mode)
        sql += " ORDER BY generated_at DESC LIMIT ?"; values.append(limit)
        with self.db.lock: rows=self.db.connection.execute(sql, values).fetchall()
        return [SelfCheckReport.model_validate_json(row["report_json"]) for row in rows]

    def get_report(self, report_id: str) -> SelfCheckReport | None:
        with self.db.lock: row=self.db.connection.execute("SELECT report_json FROM self_check_reports WHERE id=?", (report_id,)).fetchone()
        return SelfCheckReport.model_validate_json(row["report_json"]) if row else None


class SelfCheckScheduler:
    def __init__(self, service: SelfCheckService) -> None:
        self.service=service; self.task: asyncio.Task | None=None
    def start(self) -> None:
        if self.task is None or self.task.done(): self.task=asyncio.create_task(self._loop())
    async def _loop(self) -> None:
        while True:
            await asyncio.to_thread(self.service.run_runtime)
            await asyncio.sleep(1800)
    async def shutdown(self) -> None:
        if self.task:
            self.task.cancel()
            try: await self.task
            except asyncio.CancelledError: pass


self_check_service=SelfCheckService()
self_check_scheduler=SelfCheckScheduler(self_check_service)
