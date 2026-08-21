from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from services.editorial_repository import EditorialRepository, editorial_repository


class EditorialAnalyticsService:
    def __init__(self, repository: EditorialRepository = editorial_repository) -> None:
        self.repository = repository

    @staticmethod
    def _title_structure(title: str) -> str:
        if "?" in title or "？" in title:
            return "提问式"
        if any(character.isdigit() for character in title):
            return "数字式"
        if "：" in title or ":" in title:
            return "结论式"
        return "直述式"

    @staticmethod
    def _time_bucket(published_at: str) -> str:
        try:
            hour = datetime.fromisoformat(published_at.replace("Z", "+00:00")).hour
        except ValueError:
            return "未知"
        if 6 <= hour < 12:
            return "上午"
        if 12 <= hour < 18:
            return "下午"
        if 18 <= hour <= 23:
            return "晚间"
        return "凌晨"

    @staticmethod
    def _summarize(groups: dict[str, list[dict[str, float]]]) -> list[dict[str, object]]:
        output: list[dict[str, object]] = []
        for key, values in groups.items():
            if not values:
                continue
            output.append(
                {
                    "key": key,
                    "articles": len(values),
                    "average_read_rate": round(
                        sum(item["read_rate"] for item in values) / len(values), 4
                    ),
                    "average_interaction_rate": round(
                        sum(item["interaction_rate"] for item in values) / len(values), 4
                    ),
                    "average_completion_rate": (
                        round(
                            sum(item["completion_rate"] for item in values if item["completion_rate"] >= 0)
                            / sum(item["completion_rate"] >= 0 for item in values),
                            4,
                        )
                        if any(item["completion_rate"] >= 0 for item in values)
                        else None
                    ),
                }
            )
        return sorted(output, key=lambda item: (-item["average_interaction_rate"], item["key"]))

    def build_review(self) -> dict[str, object]:
        with self.repository.db.lock:
            rows = self.repository.db.connection.execute(
                """
                SELECT pr.id AS publication_id, pr.published_at,
                       ea.selected_title, hc.topic,
                       ps.impressions, ps.reads, ps.likes, ps.comments,
                       ps.favorites, ps.shares, ps.completion_rate,
                       ps.checkpoint_hours
                FROM publication_records pr
                JOIN editorial_articles ea ON ea.id = pr.article_id
                JOIN hotspot_candidates hc ON hc.id = ea.candidate_id
                JOIN performance_snapshots ps ON ps.publication_id = pr.id
                WHERE ps.checkpoint_hours = (
                    SELECT MAX(latest.checkpoint_hours)
                    FROM performance_snapshots latest
                    WHERE latest.publication_id = pr.id
                )
                ORDER BY pr.published_at DESC
                """
            ).fetchall()
            image_rows = self.repository.db.connection.execute(
                """
                SELECT pr.id AS publication_id, ai.generation_method
                FROM publication_records pr
                JOIN article_images ai ON ai.article_id = pr.article_id
                WHERE ai.review_status = 'approved'
                """
            ).fetchall()
        styles_by_publication: dict[str, set[str]] = defaultdict(set)
        for row in image_rows:
            styles_by_publication[row["publication_id"]].add(row["generation_method"])

        group_values: dict[str, dict[str, list[dict[str, float]]]] = {
            "title_structure": defaultdict(list),
            "topic": defaultdict(list),
            "publish_time": defaultdict(list),
            "image_style": defaultdict(list),
        }
        overall: list[dict[str, float]] = []
        for row in rows:
            reads = int(row["reads"])
            impressions = int(row["impressions"])
            metrics = {
                "read_rate": reads / impressions if impressions else 0.0,
                "interaction_rate": (
                    (int(row["likes"]) + int(row["comments"]) + int(row["favorites"]) + int(row["shares"]))
                    / reads
                    if reads
                    else 0.0
                ),
                "completion_rate": (
                    float(row["completion_rate"])
                    if row["completion_rate"] is not None
                    else -1.0
                ),
            }
            overall.append(metrics)
            group_values["title_structure"][self._title_structure(row["selected_title"])].append(metrics)
            group_values["topic"][row["topic"]].append(metrics)
            group_values["publish_time"][self._time_bucket(row["published_at"])].append(metrics)
            styles = styles_by_publication.get(row["publication_id"]) or {"未记录"}
            group_values["image_style"][" + ".join(sorted(styles))].append(metrics)

        sample_size = len(rows)
        mode = "pattern" if sample_size >= 10 else "descriptive"
        groups = {name: self._summarize(values) for name, values in group_values.items()}
        observations: list[str] = []
        if sample_size:
            observations.append(
                f"当前有 {sample_size} 篇文章具备效果快照；"
                + ("可以展示方向性规律，但不代表因果。" if mode == "pattern" else "不足10篇，仅展示描述性结果。")
            )
        if mode == "pattern":
            for name, label in (("title_structure", "标题结构"), ("publish_time", "发布时间"), ("image_style", "图片风格")):
                eligible = [item for item in groups[name] if item["articles"] >= 2]
                if eligible:
                    observations.append(
                        f"{label}中，{eligible[0]['key']}的平均互动率当前最高；需继续扩大样本验证。"
                    )
        return {
            "sample_size": sample_size,
            "mode": mode,
            "overall": (
                self._summarize({"全部文章": overall})[0] if overall else None
            ),
            "groups": groups,
            "observations": observations,
        }


editorial_analytics_service = EditorialAnalyticsService()
