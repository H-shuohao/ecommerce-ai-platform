"""Run the engineering half of the project self-check outside the web process."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.schemas.self_check import SelfCheckItem, SelfCheckReport, SelfCheckSummary
from services.self_check_service import self_check_service


def command_item(item_id: str, title: str, command: list[str], cwd: Path, category: str = "engineering") -> SelfCheckItem:
    started = time.perf_counter()
    executable = shutil.which(command[0])
    if executable is None:
        return SelfCheckItem(id=item_id, category=category, status="skipped", title=title, detail=f"未找到命令：{command[0]}", suggestion="安装对应开发工具后重新执行工程自检。")
    try:
        result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, check=False)
        output = (result.stdout + "\n" + result.stderr).strip()
        status = "passed" if result.returncode == 0 else "failed"
        return SelfCheckItem(
            id=item_id, category=category, status=status, title=title,
            detail=f"退出码 {result.returncode}，耗时 {time.perf_counter() - started:.1f}s。",
            evidence={"command": command, "output_tail": output[-4000:]},
            suggestion=None if status == "passed" else "查看输出末尾，修复失败项后重新运行。",
        )
    except subprocess.TimeoutExpired:
        return SelfCheckItem(id=item_id, category=category, status="failed", title=title, detail="执行超过 15 分钟，已停止等待。", suggestion="定位卡住的测试或构建步骤。")


def bundle_budget() -> SelfCheckItem:
    root = PROJECT_ROOT / "web" / "workbench-dist"
    files = [path for path in root.rglob("*") if path.is_file()] if root.exists() else []
    total = sum(path.stat().st_size for path in files)
    passed = bool(files) and total <= 15 * 1024 * 1024 and len(files) <= 500
    return SelfCheckItem(
        id="engineering.frontend_budget", category="frontend", status="passed" if passed else "warning",
        title="前端构建预算", detail=f"{len(files)} 个文件，共 {total / 1024 / 1024:.1f} MB；预算为 500 个文件 / 15 MB。",
        evidence={"files": len(files), "bytes": total, "budget_files": 500, "budget_bytes": 15 * 1024 * 1024},
        suggestion=None if passed else "继续减少中文字体字重/字符集，并按页面拆分代码。",
        action_route="/workbench/admin/self-check",
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行测试、构建、依赖和可选 Docker 工程自检")
    parser.add_argument("--include-live", action="store_true", help="运行需要本机 8000 端口服务的架构快速验收")
    parser.add_argument("--include-docker", action="store_true", help="构建 Docker 镜像（耗时较长）")
    return parser.parse_args()


def main() -> int:
    args = parse_args(); started = time.perf_counter()
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    uv = "uv.exe" if sys.platform == "win32" else "uv"
    checks = [
        command_item("engineering.python_tests", "Python 全量测试", [sys.executable, "-m", "unittest", "discover", "-s", "tests"], PROJECT_ROOT),
        command_item("engineering.frontend_tests", "前端组件与协议测试", [npm, "test", "--", "--run"], FRONTEND_ROOT),
        command_item("engineering.frontend_build", "TypeScript 与前端构建", [npm, "run", "build"], FRONTEND_ROOT),
        bundle_budget(),
        command_item("engineering.uv_lock", "uv 锁文件一致性", [uv, "lock", "--check"], PROJECT_ROOT),
        command_item("engineering.uv_pip", "Python 依赖一致性", [uv, "pip", "check", "--python", sys.executable], PROJECT_ROOT),
        command_item("engineering.npm_audit", "npm 生产依赖审计", [npm, "audit", "--omit=dev", "--audit-level=high"], FRONTEND_ROOT),
        command_item("engineering.deployment", "部署配置检查", [sys.executable, "scripts/check_deployment_config.py"], PROJECT_ROOT),
    ]
    if args.include_live:
        checks.append(command_item("engineering.acceptance", "八模块架构快速验收", [sys.executable, "scripts/run_architecture_acceptance.py", "--mode", "quick"], PROJECT_ROOT))
    else:
        checks.append(SelfCheckItem(id="engineering.acceptance", category="engineering", status="skipped", title="八模块架构快速验收", detail="未传入 --include-live；不会从工程脚本自动启动 Web 服务。"))
    if args.include_docker:
        checks.append(command_item("engineering.docker", "Docker 构建冒烟", ["docker", "build", "-t", "xiaolan-ai-core:audit", "."], PROJECT_ROOT))
    else:
        checks.append(SelfCheckItem(id="engineering.docker", category="engineering", status="skipped", title="Docker 构建冒烟", detail="未传入 --include-docker。"))

    summary = SelfCheckSummary(
        passed=sum(item.status == "passed" for item in checks), warnings=sum(item.status == "warning" for item in checks),
        failed=sum(item.status == "failed" for item in checks), skipped=sum(item.status == "skipped" for item in checks),
    )
    report = SelfCheckReport(
        id=str(uuid.uuid4()), mode="engineering", status="failed" if summary.failed else ("warning" if summary.warnings else "passed"),
        generated_at=datetime.now(timezone.utc).isoformat(), duration_ms=round((time.perf_counter() - started) * 1000), summary=summary, checks=checks,
    )
    reports = PROJECT_ROOT / "data" / "self-check-reports"; reports.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    output = reports / f"engineering-{stamp}-{report.id[:8]}.json"
    output.write_text(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")
    self_check_service.save(report)
    print(f"工程自检：{report.status}，通过 {summary.passed} / 警告 {summary.warnings} / 失败 {summary.failed} / 跳过 {summary.skipped}")
    print(output)
    return 1 if summary.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
