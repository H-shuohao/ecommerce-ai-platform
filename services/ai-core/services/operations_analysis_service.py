from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any

from app.schemas.operations import (
    OperationsAnalysis,
    OperationsAnalysisRequest,
    OperationsAnomaly,
    OperationsMetrics,
    OperationsReviewResponse,
    OperationsSuggestion,
    OperationsTask,
)
from services.llm_service import llm_service
from services.operations_metrics_service import (
    OperationsMetricsService,
    operations_metrics_service,
)
from services.operations_repository import OperationsRepository, operations_repository


OPERATIONS_PROMPT = """
你是电商运营分析Agent。系统已经用确定性代码计算了指标并识别异常。
你只能解释输入事实、排列优先级并给出可人工审核的行动建议，禁止修改或重新计算指标。
输出一个JSON对象，不要输出Markdown：
{
  "summary":"不超过200字的分析摘要",
  "suggestions":[
    {
      "title":"行动标题",
      "action_type":"允许的行动类型",
      "priority":"high|medium|low",
      "reason":"依据哪个异常提出建议",
      "scope_key":"输入中存在的范围"
    }
  ]
}
action_type只能是creative_optimization、landing_page_optimization、
budget_optimization、refund_investigation、inventory_replenishment、
inventory_clearance或general_review。不得承诺业务收益，所有建议都需人工审核。
""".strip()


class OperationsAnalysisService:
    def __init__(
        self,
        repository: OperationsRepository = operations_repository,
        metrics_service: OperationsMetricsService = operations_metrics_service,
    ) -> None:
        self.repository = repository
        self.metrics_service = metrics_service

    @staticmethod
    def _fallback(
        anomalies: list[OperationsAnomaly],
    ) -> tuple[str, list[OperationsSuggestion]]:
        if not anomalies:
            return (
                "当前范围内核心指标未触发预设阈值，建议继续观察并结合业务目标人工复核。",
                [
                    OperationsSuggestion(
                        id="general:review",
                        title="人工复核本期运营表现",
                        action_type="general_review",
                        priority="low",
                        reason="当前规则未发现明显异常，仍需结合活动目标和素材变化进行复核。",
                        scope_key="overall",
                    )
                ],
            )
        mapping = {
            "ctr": ("优化素材首屏与标题", "creative_optimization"),
            "cvr": ("检查落地页与商品承接", "landing_page_optimization"),
            "roas": ("复核低回报投放预算", "budget_optimization"),
            "refund_rate": ("排查退款原因与商品描述", "refund_investigation"),
        }
        suggestions: list[OperationsSuggestion] = []
        for anomaly in anomalies:
            if anomaly.metric == "inventory_days":
                if anomaly.direction == "below":
                    title, action = "制定补货或降投计划", "inventory_replenishment"
                else:
                    title, action = "制定库存去化计划", "inventory_clearance"
            else:
                title, action = mapping[anomaly.metric]
            suggestions.append(
                OperationsSuggestion(
                    id=f"suggestion:{anomaly.id}",
                    title=f"{title}（{anomaly.scope_key}）",
                    action_type=action,
                    priority="high" if anomaly.severity == "critical" else "medium",
                    reason=anomaly.message,
                    scope_key=anomaly.scope_key,
                )
            )
        critical = sum(item.severity == "critical" for item in anomalies)
        return (
            f"系统发现{len(anomalies)}项阈值异常，其中{critical}项为严重异常。"
            "建议先处理高优先级问题，并在执行后导入新版本数据复盘效果。",
            suggestions,
        )

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any]:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end < start:
            raise ValueError("模型未返回JSON对象")
        value = json.loads(text[start : end + 1])
        if not isinstance(value, dict):
            raise ValueError("模型结果必须是JSON对象")
        return value

    async def _explain(
        self,
        metrics: OperationsMetrics,
        anomalies: list[OperationsAnomaly],
        valid_scopes: set[str],
    ) -> tuple[str, list[OperationsSuggestion], bool, str | None]:
        fallback_summary, fallback_suggestions = self._fallback(anomalies)
        context = {
            "metrics": metrics.model_dump(mode="json"),
            "anomalies": [item.model_dump(mode="json") for item in anomalies],
            "valid_scope_keys": sorted(valid_scopes),
        }
        try:
            text = await asyncio.to_thread(
                llm_service.complete,
                [
                    {"role": "system", "content": OPERATIONS_PROMPT},
                    {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
                ],
                max_tokens=900,
                temperature=0.2,
            )
            payload = self._extract_json(text)
            summary = payload.get("summary")
            raw_suggestions = payload.get("suggestions")
            if not isinstance(summary, str) or not summary.strip():
                raise ValueError("模型摘要为空")
            if not isinstance(raw_suggestions, list):
                raise ValueError("模型建议不是数组")
            suggestions: list[OperationsSuggestion] = []
            for index, raw in enumerate(raw_suggestions[:12], start=1):
                if not isinstance(raw, dict):
                    raise ValueError("模型建议格式错误")
                scope_key = str(raw.get("scope_key", "overall"))
                if scope_key not in valid_scopes:
                    raise ValueError(f"模型返回未知范围: {scope_key}")
                suggestions.append(
                    OperationsSuggestion.model_validate(
                        {
                            **raw,
                            "id": f"model:{index}:{scope_key}",
                            "scope_key": scope_key,
                        }
                    )
                )
            if not suggestions:
                suggestions = fallback_suggestions
            return summary.strip(), suggestions, True, None
        except Exception as error:
            return (
                fallback_summary,
                fallback_suggestions,
                False,
                f"{type(error).__name__}: {error}",
            )

    async def create(self, request: OperationsAnalysisRequest) -> OperationsAnalysis:
        loaded = self.repository.get_release(
            request.release_id,
            active=request.release_id is None,
        )
        if loaded is None:
            raise KeyError("未找到可用于分析的运营数据版本")
        release, records = loaded
        if release.status != "published":
            raise ValueError("被阻断的运营数据版本不能用于分析")
        if not release.is_active:
            raise ValueError("运营数据版本尚未经过管理员激活")
        available_from = min(item.date for item in records)
        available_to = max(item.date for item in records)
        date_from = request.date_from or available_from
        date_to = request.date_to or available_to
        filtered = self.metrics_service.filter_records(records, date_from, date_to)
        metrics = self.metrics_service.calculate(filtered)
        groups = self.metrics_service.group(filtered, request.group_by)
        anomalies = self.metrics_service.detect_anomalies(groups)
        valid_scopes = {item.key for item in groups} | {"overall"}
        summary, suggestions, model_used, model_error = await self._explain(
            metrics,
            anomalies,
            valid_scopes,
        )
        return self.repository.create_analysis(
            release_id=release.id,
            date_from=date_from,
            date_to=date_to,
            group_by=request.group_by,
            metrics=metrics,
            groups=groups,
            anomalies=anomalies,
            summary=summary,
            suggestions=suggestions,
            model_used=model_used,
            model_error=model_error,
        )

    def review(
        self,
        analysis_id: str,
        *,
        action: str,
        selected_suggestion_ids: list[str],
        comment: str | None,
    ) -> OperationsReviewResponse:
        existing = self.repository.get_analysis(analysis_id)
        if existing is None:
            raise KeyError("运营分析报告不存在")
        if existing.status != "pending":
            raise ValueError("该报告已经完成审核")
        available = {item.id: item for item in existing.suggestions}
        unknown = sorted(set(selected_suggestion_ids) - set(available))
        if unknown:
            raise ValueError(f"包含未知建议: {', '.join(unknown)}")
        if action == "rejected" and selected_suggestion_ids:
            raise ValueError("驳回报告时不能创建行动任务")
        reviewed = self.repository.review_analysis(analysis_id, action, comment)
        if reviewed is None:
            raise ValueError("报告状态已发生变化，请刷新后重试")
        tasks = []
        if action == "approved":
            tasks = self.repository.create_tasks(
                reviewed,
                [available[item] for item in selected_suggestion_ids],
            )
        return OperationsReviewResponse(analysis=reviewed, created_tasks=tasks)

    def complete_task(
        self,
        task_id: str,
        *,
        measurement_release_id: str,
        result_note: str,
    ) -> OperationsTask:
        task = self.repository.get_task(task_id)
        if task is None:
            raise KeyError("运营任务不存在")
        if task.status in {"completed", "cancelled"}:
            raise ValueError("已完成或已取消的任务不能再次完成")
        analysis = self.repository.get_analysis(task.analysis_id)
        if measurement_release_id == task.baseline_release_id:
            raise ValueError("不能使用任务的基线数据版本进行效果复盘，请先激活新的运营数据版本")
        loaded = self.repository.get_release(measurement_release_id)
        if analysis is None or loaded is None:
            raise KeyError("复盘所需的报告或数据版本不存在")
        release, records = loaded
        if release.status != "published":
            raise ValueError("被阻断的数据版本不能用于效果复盘")
        if not release.is_active:
            raise ValueError("效果复盘只能使用当前人工激活的数据版本")
        # The measurement version normally represents a later observation
        # window. Reuse the same business scope (platform/campaign/product),
        # but calculate over the new version's own date window.
        filtered = records
        if analysis.group_by != "overall" and task.scope_key != "overall":
            attribute = {
                "platform": "platform",
                "campaign": "campaign_id",
                "product": "product_id",
            }[analysis.group_by]
            filtered = [
                item for item in filtered
                if str(getattr(item, attribute)) == task.scope_key
            ]
        result = self.metrics_service.calculate(filtered)
        fields = ("ctr", "cvr", "cpc", "cpa", "roas", "refund_rate", "inventory_days")
        delta: dict[str, float | None] = {}
        for field in fields:
            baseline_value = getattr(task.baseline_metrics, field)
            result_value = getattr(result, field)
            delta[field] = (
                round(result_value - baseline_value, 4)
                if result_value is not None and baseline_value is not None
                else None
            )
        completed = self.repository.complete_task(
            task_id,
            measurement_release_id=measurement_release_id,
            result_metrics=result,
            result_delta=delta,
            result_note=result_note,
        )
        if completed is None:
            raise ValueError("任务状态已发生变化，请刷新后重试")
        return completed


operations_analysis_service = OperationsAnalysisService()
