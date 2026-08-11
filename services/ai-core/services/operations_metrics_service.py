from __future__ import annotations

from collections import defaultdict
from datetime import date

from app.schemas.operations import (
    OperationsAnomaly,
    OperationsMetricGroup,
    OperationsMetrics,
    OperationsRecord,
)
from config import settings


class OperationsMetricsService:
    @staticmethod
    def _ratio(numerator: float, denominator: float) -> float | None:
        if denominator == 0:
            return None
        return round(numerator / denominator, 4)

    def calculate(self, records: list[OperationsRecord]) -> OperationsMetrics:
        if not records:
            raise ValueError("所选范围内没有运营数据")
        dates = {item.date for item in records}
        latest_by_product: dict[str, OperationsRecord] = {}
        for item in records:
            current = latest_by_product.get(item.product_id)
            if current is None or item.date >= current.date:
                latest_by_product[item.product_id] = item
        impressions = sum(item.impressions for item in records)
        clicks = sum(item.clicks for item in records)
        spend = round(sum(item.spend for item in records), 2)
        orders = sum(item.orders for item in records)
        revenue = round(sum(item.revenue for item in records), 2)
        refunds = sum(item.refunds for item in records)
        inventory = sum(item.ending_inventory for item in latest_by_product.values())
        unavailable: dict[str, str] = {}
        values = {
            "ctr": self._ratio(clicks, impressions),
            "cvr": self._ratio(orders, clicks),
            "cpc": self._ratio(spend, clicks),
            "cpa": self._ratio(spend, orders),
            "roas": self._ratio(revenue, spend),
            "refund_rate": self._ratio(refunds, orders),
        }
        denominators = {
            "ctr": impressions,
            "cvr": clicks,
            "cpc": clicks,
            "cpa": orders,
            "roas": spend,
            "refund_rate": orders,
        }
        for name, denominator in denominators.items():
            if denominator == 0:
                unavailable[name] = "分母为0，无法计算"
        active_days = len(dates)
        daily_orders = orders / active_days if active_days else 0
        inventory_days = self._ratio(inventory, daily_orders)
        if daily_orders == 0:
            unavailable["inventory_days"] = "日均订单量为0，无法计算"
        return OperationsMetrics(
            impressions=impressions,
            clicks=clicks,
            spend=spend,
            orders=orders,
            revenue=revenue,
            refunds=refunds,
            latest_inventory=inventory,
            active_days=active_days,
            inventory_days=inventory_days,
            unavailable_reasons=unavailable,
            **values,
        )

    @staticmethod
    def filter_records(
        records: list[OperationsRecord],
        date_from: date,
        date_to: date,
    ) -> list[OperationsRecord]:
        return [item for item in records if date_from <= item.date <= date_to]

    def group(
        self,
        records: list[OperationsRecord],
        group_by: str,
    ) -> list[OperationsMetricGroup]:
        if group_by == "overall":
            return [OperationsMetricGroup(key="overall", metrics=self.calculate(records))]
        attribute = {
            "platform": "platform",
            "campaign": "campaign_id",
            "product": "product_id",
        }[group_by]
        buckets: dict[str, list[OperationsRecord]] = defaultdict(list)
        for item in records:
            buckets[str(getattr(item, attribute))].append(item)
        return [
            OperationsMetricGroup(key=key, metrics=self.calculate(items))
            for key, items in sorted(buckets.items())
        ]

    @staticmethod
    def _severity(metric: str, actual: float, threshold: float, direction: str) -> str:
        if metric == "inventory_days":
            if (direction == "below" and actual < 1) or (
                direction == "above" and actual > threshold * 2
            ):
                return "critical"
        elif direction == "below" and actual < threshold * 0.5:
            return "critical"
        elif direction == "above" and actual > threshold * 1.5:
            return "critical"
        return "warning"

    def detect_anomalies(
        self,
        groups: list[OperationsMetricGroup],
    ) -> list[OperationsAnomaly]:
        rules = (
            ("ctr", settings.OPS_MIN_CTR, "below", "点击率偏低"),
            ("cvr", settings.OPS_MIN_CVR, "below", "转化率偏低"),
            ("roas", settings.OPS_MIN_ROAS, "below", "投入产出比偏低"),
            ("refund_rate", settings.OPS_MAX_REFUND_RATE, "above", "退款率偏高"),
            ("inventory_days", settings.OPS_MIN_INVENTORY_DAYS, "below", "库存不足"),
            ("inventory_days", settings.OPS_MAX_INVENTORY_DAYS, "above", "库存周转偏慢"),
        )
        anomalies: list[OperationsAnomaly] = []
        for group in groups:
            for metric, threshold, direction, label in rules:
                actual = getattr(group.metrics, metric)
                if actual is None:
                    continue
                triggered = actual < threshold if direction == "below" else actual > threshold
                if not triggered:
                    continue
                anomalies.append(
                    OperationsAnomaly(
                        id=f"{group.key}:{metric}:{direction}",
                        metric=metric,
                        severity=self._severity(metric, actual, threshold, direction),
                        scope_key=group.key,
                        actual=actual,
                        threshold=threshold,
                        direction=direction,
                        message=f"{group.key} {label}：实际值{actual}，阈值{threshold}",
                    )
                )
        return anomalies


operations_metrics_service = OperationsMetricsService()
