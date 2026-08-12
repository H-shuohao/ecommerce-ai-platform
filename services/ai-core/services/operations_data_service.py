from __future__ import annotations

import csv
import io
import math
from datetime import date

from app.schemas.operations import (
    OperationsQualityCheck,
    OperationsQualityReport,
    OperationsRecord,
    OperationsStaging,
)
from services.commerce_service import commerce_service
from services.operations_repository import OperationsRepository, operations_repository


REQUIRED_COLUMNS = (
    "date",
    "platform",
    "campaign_id",
    "product_id",
    "impressions",
    "clicks",
    "spend",
    "orders",
    "revenue",
    "refunds",
    "ending_inventory",
)
INTEGER_COLUMNS = (
    "impressions",
    "clicks",
    "orders",
    "refunds",
    "ending_inventory",
)
NUMBER_COLUMNS = (*INTEGER_COLUMNS, "spend", "revenue")


class OperationsDataService:
    def __init__(self, repository: OperationsRepository = operations_repository) -> None:
        self.repository = repository

    @staticmethod
    def _check(name: str, details: list[str]) -> OperationsQualityCheck:
        return OperationsQualityCheck(
            name=name,
            passed=not details,
            issue_count=len(details),
            details=details[:100],
        )

    def parse_and_validate(
        self,
        content: bytes,
    ) -> tuple[list[OperationsRecord], OperationsQualityReport]:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError("CSV必须使用UTF-8编码") from error
        reader = csv.DictReader(io.StringIO(text))
        headers = tuple(reader.fieldnames or ())
        missing_headers = sorted(set(REQUIRED_COLUMNS) - set(headers))
        extra_headers = sorted(set(headers) - set(REQUIRED_COLUMNS))
        structure_issues: list[str] = []
        if missing_headers:
            structure_issues.append(f"缺少列: {', '.join(missing_headers)}")
        if extra_headers:
            structure_issues.append(f"未知列: {', '.join(extra_headers)}")

        raw_rows = list(reader)
        required_issues: list[str] = []
        parsed_issues: list[str] = list(structure_issues)
        duplicate_issues: list[str] = []
        product_issues: list[str] = []
        negative_issues: list[str] = []
        click_issues: list[str] = []
        order_issues: list[str] = []
        refund_issues: list[str] = []
        issue_rows: set[int] = set()
        records: list[OperationsRecord] = []
        seen_keys: dict[tuple[str, str, str, str], int] = {}
        valid_product_ids = set(commerce_service.products)

        for index, row in enumerate(raw_rows, start=2):
            missing_values = [
                column for column in REQUIRED_COLUMNS if not (row.get(column) or "").strip()
            ]
            if missing_values:
                required_issues.append(
                    f"第{index}行缺少: {', '.join(missing_values)}"
                )
                issue_rows.add(index)
                continue
            try:
                parsed_date = date.fromisoformat(row["date"].strip())
                values: dict[str, int | float] = {}
                for column in INTEGER_COLUMNS:
                    raw = row[column].strip()
                    number = float(raw)
                    if not math.isfinite(number) or not number.is_integer():
                        raise ValueError(f"{column}必须是整数")
                    values[column] = int(number)
                for column in ("spend", "revenue"):
                    number = float(row[column].strip())
                    if not math.isfinite(number):
                        raise ValueError(f"{column}必须是有限数字")
                    values[column] = number
            except (TypeError, ValueError) as error:
                parsed_issues.append(f"第{index}行格式错误: {error}")
                issue_rows.add(index)
                continue

            platform = row["platform"].strip()
            campaign_id = row["campaign_id"].strip()
            product_id = row["product_id"].strip()
            key = (parsed_date.isoformat(), platform, campaign_id, product_id)
            if key in seen_keys:
                duplicate_issues.append(
                    f"第{index}行与第{seen_keys[key]}行重复: {'/'.join(key)}"
                )
                issue_rows.add(index)
                issue_rows.add(seen_keys[key])
            else:
                seen_keys[key] = index
            if product_id not in valid_product_ids:
                product_issues.append(f"第{index}行商品不存在: {product_id}")
                issue_rows.add(index)
            negative = [column for column in NUMBER_COLUMNS if values[column] < 0]
            if negative:
                negative_issues.append(f"第{index}行负数列: {', '.join(negative)}")
                issue_rows.add(index)
            if values["clicks"] > values["impressions"]:
                click_issues.append(f"第{index}行点击量大于曝光量")
                issue_rows.add(index)
            if values["orders"] > values["clicks"]:
                order_issues.append(f"第{index}行订单量大于点击量")
                issue_rows.add(index)
            if values["refunds"] > values["orders"]:
                refund_issues.append(f"第{index}行退款量大于订单量")
                issue_rows.add(index)

            if not negative:
                records.append(
                    OperationsRecord(
                        date=parsed_date,
                        platform=platform,
                        campaign_id=campaign_id,
                        product_id=product_id,
                        **values,
                    )
                )

        if not raw_rows:
            required_issues.append("CSV没有数据行")
        checks = [
            self._check("字段与数据类型", parsed_issues),
            self._check("必填值与日期完整", required_issues),
            self._check("运营记录唯一性", duplicate_issues),
            self._check("商品引用有效", product_issues),
            self._check("数值非负且有限", negative_issues),
            self._check("点击量不超过曝光量", click_issues),
            self._check("订单量不超过点击量", order_issues),
            self._check("退款量不超过订单量", refund_issues),
        ]
        passed = sum(check.passed for check in checks)
        report = OperationsQualityReport(
            quality_score=round(passed / len(checks) * 100, 2),
            total_rows=len(raw_rows),
            valid_rows=max(0, len(raw_rows) - len(issue_rows)),
            passed_checks=passed,
            failed_checks=len(checks) - passed,
            checks=checks,
        )
        return records, report

    def import_csv(self, filename: str, content: bytes) -> OperationsStaging:
        records, report = self.parse_and_validate(content)
        return self.repository.create_staging(
            filename=filename,
            records=records,
            report=report,
        )


operations_data_service = OperationsDataService()
