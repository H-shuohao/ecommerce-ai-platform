from app.schemas.public import (
    PublicAnomaly,
    PublicMetricValue,
    PublicOperationsSummary,
    PublicReviewResult,
    PublicSuggestion,
)
from services.operations_repository import operations_repository


class PublicOperationsService:
    metric_labels = {
        "impressions": "曝光量",
        "clicks": "点击量",
        "spend": "广告消耗",
        "orders": "订单量",
        "revenue": "销售收入",
        "ctr": "点击率",
        "cvr": "转化率",
        "cpc": "单次点击成本",
        "cpa": "单次转化成本",
        "roas": "投入产出比",
        "refund_rate": "退款率",
        "inventory_days": "库存可售天数",
    }

    @staticmethod
    def _display(name: str, value: float | int | None) -> str:
        if value is None:
            return "暂无"
        if name in {"ctr", "cvr", "refund_rate"}:
            return f"{value * 100:.2f}%"
        if name in {"spend", "revenue", "cpc", "cpa"}:
            return f"¥{value:.2f}"
        if name in {"impressions", "clicks", "orders"}:
            return f"{int(value):,}"
        if name == "inventory_days":
            return f"{value:.1f} 天"
        return f"{value:.2f}"

    def get_summary(self) -> PublicOperationsSummary:
        active = operations_repository.get_release(active=True)
        if active is None:
            return PublicOperationsSummary(available=False)
        release, _ = active
        analyses = operations_repository.list_analyses(limit=20)
        analysis = next(
            (
                item
                for item in analyses
                if item.release_id == release.id and item.status == "approved"
            ),
            next(
                (item for item in analyses if item.release_id == release.id),
                None,
            ),
        )
        if analysis is None:
            return PublicOperationsSummary(available=False)
        metric_values = [
            PublicMetricValue(
                label=label,
                value=getattr(analysis.metrics, name),
                display=self._display(name, getattr(analysis.metrics, name)),
            )
            for name, label in self.metric_labels.items()
        ]
        completed_reviews: list[PublicReviewResult] = []
        review_signatures: set[tuple[str, str]] = set()
        for task in operations_repository.list_tasks(status="completed", limit=20):
            deltas = {
                self.metric_labels.get(name, name): value
                for name, value in (task.result_delta or {}).items()
            }
            signature = (task.title, repr(sorted(deltas.items())))
            if signature in review_signatures:
                continue
            review_signatures.add(signature)
            completed_reviews.append(
                PublicReviewResult(
                    title=task.title,
                    note=task.result_note or "已完成效果复盘",
                    deltas=deltas,
                )
            )
            if len(completed_reviews) >= 5:
                break
        return PublicOperationsSummary(
            available=True,
            quality_score=release.quality_score,
            row_count=release.row_count,
            metrics=metric_values,
            anomalies=[
                PublicAnomaly(
                    metric=self.metric_labels.get(item.metric, item.metric),
                    severity=item.severity,
                    scope=item.scope_key,
                    message=item.message,
                )
                for item in analysis.anomalies[:8]
            ],
            summary=analysis.summary,
            suggestions=[
                PublicSuggestion(
                    title=item.title,
                    priority=item.priority,
                    reason=item.reason,
                )
                for item in analysis.suggestions[:6]
            ],
            completed_reviews=completed_reviews,
        )


public_operations_service = PublicOperationsService()
