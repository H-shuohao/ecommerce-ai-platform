from __future__ import annotations

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfoNotFoundError

from fastapi.testclient import TestClient
import httpx

from app.schemas.editorial import (
    ArticleImagePlanItem,
    CandidateScores,
    EditorialArticleUpdate,
    EditorialComplianceResult,
    EvidenceItem,
)
from app.schemas.media_assets import MediaAssetCreate
from config import settings
from database import Database
from main import app
from services.editorial_content_service import (
    EditorialArticleService,
    EditorialComplianceService,
    PublicationPackageService,
)
from services.editorial_analytics_service import EditorialAnalyticsService
from services.editorial_pipeline_service import EditorialPipelineService, EditorialScheduler
from services.editorial_image_service import EditorialImageService, VolcanoImageProvider
from services.editorial_repository import EditorialRepository
from services.hotspot_scoring_service import (
    HotspotScoringService,
    douyin_trend_consensus,
    public_index_consensus,
    topic_fingerprint,
    topic_similarity,
)
from services.media_asset_repository import MediaAssetRepository


def evidence(
    evidence_id: str,
    platform: str,
    url: str,
    *,
    engagement: int = 100_000,
) -> EvidenceItem:
    return EvidenceItem(
        id=evidence_id,
        title="AI 新工具发布并提供普通用户实操教程",
        url=url,
        platform=platform,
        source_name="测试来源",
        published_at=datetime.now(timezone.utc).isoformat(),
        excerpt="这是一项面向普通用户的 AI 工具更新，包含功能、教程、步骤、体验和实测清单。",
        engagement=engagement,
        is_official="openai.com" in url,
        evidence_type="official" if "openai.com" in url else "social_discovery",
    )


class EditorialTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.repository = EditorialRepository(self.db)
        self.run = self.repository.create_run(
            idempotency_key="2026-08-15:morning:ai",
            slot="morning",
            topic="AI",
            window_start="2026-08-08T01:30:00+00:00",
            window_end="2026-08-15T01:30:00+00:00",
            scheduled_for="2026-08-15T09:30:00+08:00",
        )
        self.evidence = [
            evidence("E0001", "baidu", "https://openai.com/news/example"),
            evidence("E0002", "bilibili", "https://www.bilibili.com/video/BV1TEST"),
            evidence("E0003", "zhihu", "https://www.zhihu.com/question/123"),
        ]
        scores = CandidateScores(
            heat=30,
            freshness=20,
            cross_platform=15,
            audience_fit=15,
            practical_value=10,
            novelty=10,
        )
        self.candidate = self.repository.create_candidate(
            run_id=self.run.id,
            topic="AI 新工具发布与普通用户实操",
            summary="一项可核验的 AI 工具更新正在多平台受到关注。",
            evidence=self.evidence,
            scores=scores,
            fact_confidence=100,
            fingerprint=topic_fingerprint("AI 新工具发布与普通用户实操"),
        )

    def tearDown(self) -> None:
        self.db.connection.close()

    def test_run_result_returns_only_candidates_from_requested_run(self) -> None:
        other = self.repository.create_run(
            idempotency_key="2026-08-15:afternoon:ai", slot="afternoon", topic="其他热点",
            window_start="2026-08-08T06:00:00+00:00", window_end="2026-08-15T06:00:00+00:00",
            scheduled_for="2026-08-15T14:00:00+08:00",
        )
        self.repository.create_candidate(
            run_id=other.id, topic="其他热点候选", summary="不应混入本次结果", evidence=self.evidence,
            scores=self.candidate.scores, fact_confidence=90, fingerprint="other-fingerprint",
        )
        with patch("app.api.editorial.editorial_repository", self.repository):
            response = TestClient(app).get(f"/api/v1/editorial/runs/{self.run.id}/result")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["run"]["id"], self.run.id)
        self.assertEqual([item["run_id"] for item in response.json()["candidates"]], [self.run.id])

    def create_article(self):
        compliance = EditorialComplianceResult(
            passed=True,
            issues=[],
            checked_at=datetime.now(timezone.utc).isoformat(),
        )
        return self.repository.create_article(
            candidate_id=self.candidate.id,
            platform="toutiao",
            title_candidates=["标题一", "标题二", "标题三"],
            selected_title="标题一",
            summary="这是经过证据核验的测试摘要。",
            body="## 事实\n已核验事实 [E0001] [E0002]\n\n## 影响\n影响说明\n\n## 方法\n方法说明\n\n## 实操清单\n- 第一步",
            citations=self.evidence,
            tags=["AI", "科技", "教程"],
            compliance=compliance,
        )

    def approve_image_plan(self, article, body_headings=("影响", "实操清单")):
        items = [
            ArticleImagePlanItem(
                role="cover", position=0, label="封面图",
                rationale="概括全文", prompt="依据全文总结生成可信封面",
                recommended_method="ai_generated", confidence=0.95,
            )
        ]
        for position, heading in enumerate(body_headings, start=1):
            items.append(
                ArticleImagePlanItem(
                    role="body", position=position, label=f"正文配图 {position}",
                    section_heading=heading, article_excerpt=f"{heading}说明",
                    rationale="帮助理解本节", prompt=f"为{heading}生成解释性插图",
                    recommended_method="ai_generated", confidence=0.9,
                )
            )
        self.repository.save_image_plan(
            article_id=article.id,
            article_version=article.version,
            content_summary="文章讨论已核验事实、影响和普通用户可执行的方法。",
            items=items,
            needs_review=False,
            review_reason=None,
            model_id="test-model",
        )
        return self.repository.approve_image_plan(article.id)


class EditorialRepositoryTests(EditorialTestCase):
    def test_copy_ready_preview_formats_sections_and_removes_internal_citation_ids(self) -> None:
        article = self.create_article()
        preview = PublicationPackageService(self.repository).preview(article.id)
        self.assertEqual(preview.title, "标题一")
        self.assertEqual(preview.section_count, 4)
        self.assertEqual(preview.source_count, 3)
        self.assertIn("<h2", preview.body_html)
        self.assertIn("信息来源与核验说明", preview.body_html)
        self.assertIn("https://openai.com/news/example", preview.body_html)
        self.assertNotIn("[E0001]", preview.body_html)
        self.assertNotIn("[E0001]", preview.body_text)

    def test_manual_delivery_contains_copy_text_image_markers_and_download_order(self) -> None:
        article = self.create_article()
        package_service = PublicationPackageService(self.repository)
        pending = package_service.delivery(article.id)
        self.assertFalse(pending.ready)
        self.assertIn("正文尚未通过人工审核", pending.blockers)
        self.assertEqual(len(pending.images), 0)

        self.repository.review_article(article.id, action="approved", comment=None)
        self.approve_image_plan(article)
        assets = MediaAssetRepository(self.db)
        for role, position in (("cover", 0), ("body", 1), ("body", 2)):
            asset = assets.create(
                MediaAssetCreate(
                    asset_type="image",
                    title=f"{role}-{position}",
                    uri=f"https://assets.example/{role}-{position}.png",
                    source="test",
                    sha256=(f"{position + 1:x}" * 64)[:64],
                )
            )
            image = self.repository.upsert_image(
                article_id=article.id,
                role=role,
                position=position,
                asset_id=asset.id,
                generation_method="official",
                source_url=asset.uri,
                attribution="官方测试素材",
                prompt=None,
                sha256=asset.sha256,
            )
            self.repository.review_image(image.id, action="approved", reason=None)

        delivery = package_service.delivery(article.id)
        self.assertTrue(delivery.ready)
        self.assertEqual([item.label for item in delivery.images], [
            "封面图", "正文配图 1", "正文配图 2"
        ])
        self.assertIn("【正文配图 1｜下载后插入此处】", delivery.body_text)
        self.assertIn("【正文配图 2｜下载后插入此处】", delivery.body_html)
        self.assertNotIn("【正文配图 3｜下载后插入此处】", delivery.body_html)
        self.assertTrue(delivery.copy_text.startswith("标题一"))
        self.assertIn("#AI", delivery.copy_text)

    def test_volcano_image_request_uses_supported_2k_single_image_shape(self) -> None:
        with patch.object(settings, "IMAGE_API_ENDPOINT", "https://ark.example/images/generations"), patch.object(
            settings, "IMAGE_API_KEY", "secret"
        ), patch.object(settings, "IMAGE_MODEL_ID", "model-123"):
            provider = VolcanoImageProvider()
        body = provider.request_body("测试提示词")
        self.assertEqual(body["size"], "2K")
        self.assertEqual(body["sequential_image_generation"], "disabled")
        self.assertFalse(body["stream"])
        self.assertFalse(body["watermark"])
        self.assertNotIn("1792x1024", body.values())

    def test_volcano_image_prompt_never_exposes_ratio_as_visible_text(self) -> None:
        with patch.object(settings, "IMAGE_API_ENDPOINT", "https://ark.example/images/generations"), patch.object(
            settings, "IMAGE_API_KEY", "secret"
        ), patch.object(settings, "IMAGE_MODEL_ID", "model-123"):
            provider = VolcanoImageProvider()
        prompt = provider.request_body("16:9 横版科技封面")["prompt"]
        self.assertNotIn("16:9", prompt)
        self.assertIn("宽幅横版构图", prompt)
        self.assertIn("不得把比例数字或尺寸说明画进画面", prompt)
        self.assertNotIn("不出现任何文字", prompt)

    def test_cover_prompt_is_driven_by_content_summary(self) -> None:
        article = SimpleNamespace(
            selected_title="AI 热点观察",
            summary="只作为语义参考的文章摘要",
        )
        item = EditorialImageService._cover_item(article, "这是模型阅读全文后形成的内容总结")
        self.assertEqual(item.role, "cover")
        self.assertEqual(item.position, 0)
        self.assertIn("这是模型阅读全文后形成的内容总结", item.prompt)
        self.assertNotIn("16:9", item.prompt)
        self.assertIn("不得出现水印", item.prompt)
        self.assertNotIn("不出现任何文字", item.prompt)

    def test_compliance_accepts_non_e_prefix_evidence_ids(self) -> None:
        citations = [
            self.evidence[0].model_copy(update={"id": "BA00027"}),
            self.evidence[1].model_copy(update={"id": "BA00029"}),
        ]
        result = EditorialComplianceService().check(
            title="平台热议：哪些信息仍待核验？",
            summary="相关说法尚未获得官方确认，本文仅观察讨论信号。",
            body="相关说法尚未获得官方确认，多个来源正在讨论这一主题。[BA00027] [BA00029]",
            citations=citations,
            verification_mode="observation",
        )
        self.assertTrue(result.passed)
        self.assertNotIn("missing_inline_citation", {item.code for item in result.issues})

    def test_llm_image_plan_can_choose_one_body_image_instead_of_three(self) -> None:
        article = self.create_article()
        model = SimpleNamespace(
            client=object(),
            complete=lambda *_args, **_kwargs: """{
                "content_summary": "文章围绕一项已经核验的人工智能工具更新展开，重点解释它对普通用户的影响，并提供核验信息和采取行动的方法。",
                "body_images": [{
                    "section_heading": "影响",
                    "article_excerpt": "影响说明",
                    "rationale": "把影响关系视觉化后更容易理解",
                    "recommended_method": "ai_generated",
                    "visual_prompt": "以真实办公场景和清晰的前后关系表现人工智能工具对普通用户工作的影响",
                    "confidence": 0.91
                }],
                "uncertainty": ""
            }""",
        )
        service = EditorialImageService(repository=self.repository, model=model)
        plan = asyncio.run(service.create_plan(article.id))
        self.assertEqual(len(plan.items), 2)
        self.assertEqual(plan.items[1].section_heading, "影响")
        self.assertEqual(plan.status, "pending_review")
        self.assertFalse(plan.needs_review)
        approved = service.approve_plan(article.id)
        self.assertEqual(approved.status, "approved")

    def test_volcano_error_message_keeps_provider_reason_without_credentials(self) -> None:
        response = httpx.Response(
            400,
            json={"error": {"code": "InvalidParameter", "message": "size is invalid"}},
            headers={"x-request-id": "req-test"},
        )
        message = VolcanoImageProvider._provider_error(response)
        self.assertIn("InvalidParameter", message)
        self.assertIn("req-test", message)
        self.assertNotIn("Bearer", message)

    def test_run_idempotency_and_restart_recovery(self) -> None:
        duplicate = self.repository.create_run(
            idempotency_key="2026-08-15:morning:ai",
            slot="morning",
            topic="AI",
            window_start="x",
            window_end="y",
            scheduled_for="z",
        )
        self.assertEqual(self.run.id, duplicate.id)
        self.repository.mark_run_running(self.run.id)
        self.assertEqual(self.repository.requeue_interrupted(), 1)
        self.assertEqual(self.repository.get_run(self.run.id).status, "queued")

    def test_manual_collection_is_unlimited_but_explicit_retry_key_is_idempotent(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        scheduled = datetime.fromisoformat("2026-08-18T10:00:00+08:00")
        with patch.object(pipeline, "_schedule"):
            first = pipeline.submit(
                topic="科技数码", slot="manual", scheduled_for=scheduled
            )
            second = pipeline.submit(
                topic="科技数码", slot="manual", scheduled_for=scheduled
            )
            retry_a = pipeline.submit(
                topic="科技数码",
                slot="manual",
                scheduled_for=scheduled,
                idempotency_key="manual-request-123",
            )
            retry_b = pipeline.submit(
                topic="科技数码",
                slot="manual",
                scheduled_for=scheduled,
                idempotency_key="manual-request-123",
            )
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(retry_a.id, retry_b.id)

    def test_manual_article_retry_recovers_failed_run_status(self) -> None:
        self.repository.mark_run_running(self.run.id)
        self.repository.finish_run(
            self.run.id,
            status="failed",
            error="文章摘要必须为 80–120 字",
        )
        recovered = self.repository.mark_candidate_run_recovered(
            self.candidate.id, production_mode="observation"
        )
        self.assertEqual(recovered.status, "succeeded")
        self.assertIsNone(recovered.error)
        self.assertEqual(recovered.source_summary["production_mode"], "observation")

    def test_publication_package_requires_article_and_all_images_approved(self) -> None:
        article = self.create_article()
        package_service = PublicationPackageService(self.repository)
        with self.assertRaisesRegex(ValueError, "人工审核"):
            package_service.get_or_create(article.id)
        self.repository.review_article(article.id, action="approved", comment=None)
        with self.assertRaisesRegex(ValueError, "配图方案"):
            package_service.get_or_create(article.id)

        self.approve_image_plan(article, body_headings=("影响",))
        with self.assertRaisesRegex(ValueError, "必须全部"):
            package_service.get_or_create(article.id)

        assets = MediaAssetRepository(self.db)
        preview_asset_id = None
        for role, position in (("cover", 0), ("body", 1)):
            asset = assets.create(
                MediaAssetCreate(
                    asset_type="image",
                    title=f"{role}-{position}",
                    uri=f"https://assets.example/{role}-{position}.png",
                    source="test",
                    sha256=(f"{position + 1:x}" * 64)[:64],
                )
            )
            preview_asset_id = preview_asset_id or asset.id
            image = self.repository.upsert_image(
                article_id=article.id,
                role=role,
                position=position,
                asset_id=asset.id,
                generation_method="official",
                source_url=asset.uri,
                attribution="官方测试素材",
                prompt=None,
                sha256=asset.sha256,
            )
            self.repository.review_image(image.id, action="approved", reason=None)

        package = package_service.get_or_create(article.id)
        self.assertTrue(package.browser_fill_manifest["safety"]["stop_before_final_publish"])
        self.assertFalse(package.browser_fill_manifest["safety"]["click_final_publish"])
        self.assertEqual(self.repository.get_article(article.id).status, "ready_to_fill")
        with self.assertRaisesRegex(ValueError, "预览截图"):
            package_service.mark_filled(article.id)
        self.repository.attach_package_preview(article.id, preview_asset_id)
        filled = package_service.mark_filled(article.id)
        self.assertEqual(filled.status, "filled")
        publication = self.repository.create_publication(
            article_id=article.id,
            article_url="https://www.toutiao.com/article/123",
            operator="tester",
            notes=None,
            published_at=None,
        )
        self.repository.upsert_snapshot(
            publication_id=publication.id,
            checkpoint_hours=24,
            impressions=1000,
            reads=400,
            likes=20,
            comments=5,
            favorites=10,
            shares=5,
            completion_rate=0.5,
        )
        review = EditorialAnalyticsService(self.repository).build_review()
        self.assertEqual(review["sample_size"], 1)
        self.assertEqual(review["mode"], "descriptive")
        self.assertEqual(review["overall"]["average_read_rate"], 0.4)

    def test_edit_after_approval_invalidates_package_and_requires_review(self) -> None:
        article = self.create_article()
        self.repository.review_article(article.id, action="approved", comment=None)
        compliance = EditorialComplianceService().check(
            title=article.selected_title,
            summary=article.summary,
            body=article.body,
            citations=article.citations,
        )
        updated = self.repository.update_article(
            article.id,
            expected_version=article.version,
            selected_title="新标题",
            compliance=compliance,
        )
        self.assertEqual(updated.status, "pending_review")
        self.assertEqual(updated.version, 2)
        with self.assertRaisesRegex(ValueError, "刷新"):
            self.repository.update_article(
                article.id,
                expected_version=1,
                selected_title="冲突标题",
                compliance=compliance,
            )

    def test_observation_compliance_accepts_multiple_creators_but_keeps_warnings(self) -> None:
        items = []
        for index, creator in enumerate(("创作者甲", "创作者乙", "创作者丙"), start=1):
            item = evidence(
                f"E000{index}",
                "bilibili",
                f"https://www.bilibili.com/video/BV{index}",
            )
            item.source_name = creator
            item.is_official = False
            item.evidence_type = "social_discovery"
            item.data_level = "original"
            items.append(item)
        result = EditorialComplianceService().check(
            title="平台热议：一项 AI 行业消息为何引发讨论",
            summary="尚未获得官方确认。本文只观察多个创作者对同一项 AI 行业消息的讨论与分歧，不把平台热度当成事实证明，并提供读者自行核验的方向。",
            body="## 讨论现象\n尚未获得官方确认，多位创作者正在讨论这一消息 [E0001] [E0002]\n\n## 分歧\n不同观点仍需核验 [E0003]\n\n## 影响\n仅作讨论观察\n\n## 实操清单\n- 查看公司官网",
            citations=items,
            verification_mode="observation",
        )
        self.assertTrue(result.passed)
        self.assertIn("single_platform_observation", {item.code for item in result.issues})
        self.assertIn("official_confirmation_missing", {item.code for item in result.issues})

    def test_low_threshold_single_source_observation_is_allowed_with_warnings(self) -> None:
        item = evidence("E0001", "baidu", "https://example.com/lead")
        item.is_official = False
        result = EditorialComplianceService().check(
            title="平台热议：这条消息仍待核验",
            summary="这是一条单一来源线索，相关说法尚未获得官方确认。本文只用于梳理讨论方向、信息缺口与后续核验办法，不把搜索摘要、平台热度或作者观点写成已经证实的事实结论。",
            body="## 线索边界\n这是一条单一来源线索，尚未获得官方确认 [E0001]\n\n## 讨论\n只观察公开说法\n\n## 影响\n不作事实结论\n\n## 实操清单\n- 继续寻找官方来源",
            citations=[item],
            verification_mode="observation",
        )
        self.assertTrue(result.passed)
        codes = {issue.code for issue in result.issues}
        self.assertIn("insufficient_evidence", codes)
        self.assertIn("single_platform_observation", codes)

    def test_observation_compliance_blocks_removed_disclaimer(self) -> None:
        items = [
            evidence("E0001", "bilibili", "https://www.bilibili.com/video/BV1"),
            evidence("E0002", "bilibili", "https://www.bilibili.com/video/BV2"),
        ]
        items[0].source_name = "创作者甲"
        items[1].source_name = "创作者乙"
        result = EditorialComplianceService().check(
            title="平台热议：AI 行业消息",
            summary="多个账号正在讨论同一消息。",
            body="## 讨论\n平台出现讨论 [E0001] [E0002]",
            citations=items,
            verification_mode="observation",
        )
        self.assertFalse(result.passed)
        self.assertIn("observation_disclaimer_missing", {item.code for item in result.issues})


class HotspotScoringTests(unittest.TestCase):
    def test_non_ai_topic_uses_requested_topic_gate(self) -> None:
        item = EvidenceItem(
            id="T1",
            title="新款手机发布后引发数码圈热议",
            url="https://example.com/phone",
            platform="toutiao",
            excerpt="手机厂商宣布产品更新，用户正在讨论体验变化。",
            engagement=100,
            is_official=False,
            evidence_type="news",
        )
        accepted, reason = HotspotScoringService.is_topic_event(item, "科技数码")
        self.assertTrue(accepted, reason)
        rejected, _ = HotspotScoringService.is_topic_event(item, "职场教育")
        self.assertFalse(rejected)

    def test_search_snippet_is_not_official_until_original_page_is_read(self) -> None:
        scorer = HotspotScoringService()
        raw = {
            "evidence_id": "E1",
            "title": "OpenAI 发布新模型",
            "body": "search snippet",
            "url": "https://openai.com/news/model",
            "platform": "baidu",
            "data_level": "index",
        }
        self.assertFalse(scorer.normalize_evidence(raw).is_official)
        raw["data_level"] = "original"
        self.assertTrue(scorer.normalize_evidence(raw).is_official)
        raw["url"] = "https://cloud.tencent.com/developer/article/123"
        self.assertFalse(scorer.normalize_evidence(raw).is_official)

    def test_scoring_weights_and_evidence_confidence(self) -> None:
        scorer = HotspotScoringService()
        items = [
            evidence("E0001", "baidu", "https://openai.com/news/example"),
            evidence("E0002", "bilibili", "https://www.bilibili.com/video/BV1TEST"),
            evidence("E0003", "zhihu", "https://www.zhihu.com/question/123"),
        ]
        scores = scorer.score(
            topic="AI 工具普通用户教程与实测清单",
            evidence=items,
            recent_topics=[],
        )
        self.assertGreaterEqual(scores.total, 70)
        self.assertEqual(scorer.fact_confidence(items), 100)
        self.assertEqual(scores.cross_platform, 15)

    def test_similar_topic_is_blocked_for_fourteen_days(self) -> None:
        self.assertGreaterEqual(
            topic_similarity("OpenAI 新模型发布实测", "OpenAI 新模型发布与普通人实测"),
            0.58,
        )
        self.assertTrue(
            HotspotScoringService.is_recent_duplicate(
                "OpenAI 新模型发布实测", ["OpenAI 新模型发布与普通人实测"]
            )
        )

    def test_douyin_index_leads_use_bounded_heat_estimate(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        items = [
            EvidenceItem(
                id=f"D{index}",
                title="AI 工具新功能在抖音热议并被多账号实测",
                url=f"https://www.douyin.com/user/account-{index}",
                platform="douyin",
                source_name=f"创作者{index}",
                published_at=now,
                excerpt="普通用户免费体验AI工具，包含教程、步骤、功能、实测和清单。",
                engagement=0,
                is_official=False,
                evidence_type="social_discovery",
                data_level="index",
            )
            for index in range(1, 4)
        ]
        scores = HotspotScoringService().score(
            topic="AI 工具热议实测",
            evidence=items,
            recent_topics=[],
        )
        self.assertTrue(douyin_trend_consensus(items, min_items=3))
        self.assertGreaterEqual(scores.heat, 20)
        self.assertLessEqual(scores.heat, 22)
        self.assertGreaterEqual(scores.total, 60)


class ArticleGenerationValidationTests(EditorialTestCase):
    def test_short_observation_summary_is_safely_normalized(self) -> None:
        service = EditorialArticleService(repository=self.repository)
        summary = service._normalize_summary("摘要过短", "observation")
        self.assertGreaterEqual(service._content_length(summary), 80)
        self.assertLessEqual(service._content_length(summary), 120)
        self.assertIn("尚未获得官方确认", summary)

    def test_deterministic_fallback_meets_full_article_contract(self) -> None:
        service = EditorialArticleService(repository=self.repository)
        payload = service._fallback_payload(self.candidate, "observation")
        titles, summary, body, tags, citations = service.validate_generated(
            payload, self.candidate, verification_mode="observation"
        )
        self.assertEqual(len(titles), 3)
        self.assertGreaterEqual(service._content_length(summary), 80)
        self.assertLessEqual(service._content_length(summary), 120)
        self.assertTrue(body.strip())
        self.assertEqual(len(tags), 4)
        self.assertGreaterEqual(len(citations), 2)
        self.assertIn("尚未获得官方确认", body)

    def test_article_contract_does_not_enforce_a_fixed_body_length(self) -> None:
        service = EditorialArticleService(repository=self.repository)
        summary = "这是一段面向普通用户的人工智能热点摘要，说明事情为什么重要、哪些事实已经核验，以及读者接下来可以采取什么行动和如何避免误读。" * 2
        summary = summary[:90]
        paragraph = "围绕当前热点，读者应先核验来源，再根据实际需求判断是否尝试。[E0001][E0002]"
        value = {
            "title_candidates": ["标题一", "标题二", "标题三"],
            "summary": summary,
            "body": "\n\n".join(
                [
                    "## 为什么值得关注\n" + paragraph,
                    "## 已核验的信息\n" + paragraph,
                    "## 对普通人的影响\n" + paragraph,
                    "## 仍需确认的边界\n" + paragraph,
                    "## 实操清单\n- 核验来源\n- 小范围尝试\n" + paragraph,
                ]
            ),
            "tags": ["AI", "热点", "实操"],
            "citation_ids": ["E0001", "E0002"],
        }

        _, _, body, _, _ = service.validate_generated(value, self.candidate)

        self.assertLess(service._content_length(body), 1500)

    def test_invalid_first_draft_is_repaired_before_using_generic_fallback(self) -> None:
        body = "\n\n".join(
            [
                "## 热点背景\n这次更新来自当前热点证据，而不是通用模板。[E0001][E0002]",
                "## 已确认事实\n现有官方页面与独立来源可供读者交叉核验。[E0001][E0002]",
                "## 对读者的影响\n普通用户可结合自己的场景判断是否尝试。[E0001]",
                "## 使用边界\n体验结果不能替代官方说明，也不能外推到所有场景。[E0002]",
                "## 实操清单\n- 查看原始页面\n- 记录版本与条件\n- 小范围测试[E0001]",
            ]
        )
        repaired = json.dumps(
            {
                "title_candidates": ["新工具更新怎么看", "普通人如何判断新工具", "新工具实操前先核验什么"],
                "summary": "摘要过短，会由服务安全补齐",
                "body": body,
                "tags": ["AI", "热点", "实操"],
                "citation_ids": ["E0001", "E0002"],
            },
            ensure_ascii=False,
        )
        responses = iter(["不是有效的文章 JSON", repaired])
        model = SimpleNamespace(complete=lambda *args, **kwargs: next(responses))
        service = EditorialArticleService(repository=self.repository, model=model)

        article = asyncio.run(service.generate(self.candidate))

        self.assertEqual(article.body, body)
        self.assertFalse(
            any(issue.code == "deterministic_fallback" for issue in article.compliance.issues)
        )

    def test_article_contract_accepts_only_required_structure_and_known_citations(self) -> None:
        service = EditorialArticleService(repository=self.repository)
        summary = "这是一段面向普通用户的人工智能热点摘要，说明事情为什么重要、哪些事实已经核验，以及读者接下来可以采取什么行动和如何避免误读。" * 2
        summary = summary[:90]
        paragraph = "普通用户可以先核验官方说明，再结合自己的实际需求判断是否尝试这项工具。这个过程不需要追逐所有热度，而是关注事实、限制与可执行步骤。[E0001][E0002]"
        body = "\n\n".join(
            [
                "## 热点与普通人的关系\n" + paragraph * 5,
                "## 已核验的事实\n" + paragraph * 5,
                "## 可能带来的影响\n" + paragraph * 5,
                "## 使用边界与风险\n" + paragraph * 5,
                "## 实操清单\n- 核验官方来源\n- 从小任务开始\n" + paragraph * 4,
            ]
        )
        value = {
            "title_candidates": ["标题一", "标题二", "标题三"],
            "summary": summary,
            "body": body,
            "tags": ["AI", "工具", "实操"],
            "citation_ids": ["E0001", "E0002"],
        }
        titles, _, _, _, citations = service.validate_generated(value, self.candidate)
        self.assertEqual(len(titles), 3)
        self.assertEqual([item.id for item in citations], ["E0001", "E0002"])
        value["citation_ids"] = ["E9999"]
        with self.assertRaisesRegex(ValueError, "证据包之外"):
            service.validate_generated(value, self.candidate)

    def test_all_generated_titles_are_normalized_to_toutiao_limit(self) -> None:
        service = EditorialArticleService(repository=self.repository)
        payload = service._fallback_payload(self.candidate, "observation")
        payload["title_candidates"] = [
            "平台热议：这是一个明显超过今日头条三十个字限制的热点标题候选需要自动缩短",
            "尚未官宣：这是另一个明显超过今日头条三十个字限制的标题候选需要自动缩短",
            "讨论升温：第三个明显超过今日头条三十个字限制的标题候选同样需要自动缩短",
        ]
        titles, *_ = service.validate_generated(
            payload, self.candidate, verification_mode="observation"
        )
        self.assertEqual(len(titles), 3)
        self.assertTrue(all(len(title) <= 30 for title in titles))

    def test_manual_title_edit_rejects_more_than_thirty_characters(self) -> None:
        with self.assertRaises(ValueError):
            EditorialArticleUpdate(
                selected_title="超" * 31,
                expected_version=1,
            )


class PipelineCandidateTests(EditorialTestCase):
    def test_beijing_time_falls_back_when_windows_tzdata_is_missing(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        with patch(
            "services.editorial_pipeline_service.ZoneInfo",
            side_effect=ZoneInfoNotFoundError("missing tzdata"),
        ), patch.object(settings, "HOTSPOT_TIMEZONE", "Asia/Shanghai"):
            current = pipeline._beijing_now()
        self.assertEqual(current.utcoffset(), timedelta(hours=8))

    def test_pack_is_normalized_scored_and_selects_at_most_three_candidates(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        pack = {
            "evidence": [
                {
                    "evidence_id": item.id,
                    "title": item.title,
                    "body": item.excerpt,
                    "url": item.url,
                    "platform": item.platform,
                    "author": item.source_name,
                    "published_at": item.published_at,
                    "data_level": "original",
                    "metrics": {"likes": item.engagement},
                }
                for item in self.evidence
            ],
            "clusters": [
                {
                    "representative_title": "AI 工具教程体验实测清单",
                    "evidence_ids": ["E0001", "E0002", "E0003"],
                }
            ],
        }
        with patch.object(settings, "HOTSPOT_MIN_SCORE", 70), patch.object(
            settings, "HOTSPOT_MIN_CONFIDENCE", 70
        ):
            candidates = pipeline.build_candidates(self.run.id, pack)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].status, "candidate")
        self.assertGreaterEqual(candidates[0].total_score, 70)

    def test_no_cross_platform_cluster_does_not_fall_back_to_singletons(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        pack = {
            "evidence": [
                {
                    "evidence_id": "E1001",
                    "title": "AI 美女热舞【AI全民制作人】",
                    "body": "泛娱乐内容",
                    "url": "https://www.bilibili.com/video/noise",
                    "platform": "bilibili",
                    "published_at": datetime.now(timezone.utc).isoformat(),
                    "metrics": {"views": 900000},
                },
                {
                    "evidence_id": "E1002",
                    "title": "OpenAI 发布新模型",
                    "body": "OpenAI 宣布发布新的人工智能大模型。",
                    "url": "https://openai.com/news/model",
                    "platform": "baidu",
                    "published_at": datetime.now(timezone.utc).isoformat(),
                    "metrics": {},
                },
            ],
            "clusters": [],
            "meta": {},
        }
        candidates = pipeline.build_candidates(self.run.id, pack)
        self.assertEqual(candidates, [])
        self.assertEqual(pack["meta"]["raw_unique_records"], 2)
        self.assertEqual(pack["meta"]["relevant_records"], 1)
        self.assertEqual(pack["meta"]["filtered_out_records"], 1)

    def test_independent_index_leads_create_labelled_daily_roundup(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        now = datetime.now(timezone.utc).isoformat()
        pack = {
            "evidence": [
                {
                    "evidence_id": f"R{index}",
                    "title": title,
                    "body": "公开新闻索引中的 AI 行业动向线索。",
                    "url": f"https://news.google.com/rss/articles/{index}",
                    "platform": "baidu",
                    "author": author,
                    "published_at": now,
                    "data_level": "index",
                    "metrics": {},
                }
                for index, (title, author) in enumerate(
                    (
                        ("OpenAI 发布新模型并开放体验", "科技日报"),
                        ("国产 AI 大模型宣布开源", "产业观察"),
                        ("AI 智能体工具上线并引发讨论", "开源资讯"),
                    ),
                    start=1,
                )
            ],
            "clusters": [],
            "meta": {},
        }
        candidates = pipeline.build_candidates(self.run.id, pack)
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate.status, "blocked")
        self.assertIn("尚待逐条官方核验", candidate.blocked_reason)
        self.assertTrue(public_index_consensus(candidate.evidence, min_items=3))
        self.assertTrue(EditorialArticleService.observation_eligibility(candidate)[0])
        self.assertTrue(pack["meta"]["observation_roundup_created"])

    def test_event_lead_is_visible_but_blocked_until_second_evidence_arrives(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        pack = {
            "evidence": [
                {
                    "evidence_id": "E3001",
                    "title": "OpenAI 发布 GPT-6 大模型",
                    "body": "OpenAI 宣布模型更新",
                    "url": "https://www.bilibili.com/video/lead",
                    "platform": "bilibili",
                    "published_at": datetime.now(timezone.utc).isoformat(),
                    "data_level": "original",
                    "metrics": {"views": 500000},
                }
            ],
            "event_groups": [
                {
                    "group_type": "verified_event",
                    "representative_title": "OpenAI 发布 GPT-6 大模型",
                    "evidence_ids": ["E3001"],
                }
            ],
            "clusters": [],
            "meta": {},
        }
        candidates = pipeline.build_candidates(self.run.id, pack)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].status, "blocked")
        self.assertEqual(candidates[0].blocked_reason, "独立证据不足2条")

    def test_verified_event_can_use_independent_hosts_without_two_social_platforms(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        now = datetime.now(timezone.utc).isoformat()
        pack = {
            "evidence": [
                {
                    "evidence_id": "E4001",
                    "title": "OpenAI 发布 GPT-6 大模型",
                    "body": "新模型提供普通用户工具、教程、步骤和实测清单。",
                    "url": "https://tech.example.com/gpt-6",
                    "platform": "baidu",
                    "published_at": now,
                    "data_level": "original",
                    "metrics": {"views": 1000000, "likes": 100000},
                },
                {
                    "evidence_id": "E4002",
                    "title": "Introducing GPT-6",
                    "body": "OpenAI 官方发布说明与安全报告。",
                    "url": "https://openai.com/news/gpt-6",
                    "platform": "baidu",
                    "published_at": now,
                    "data_level": "original",
                    "metrics": {},
                },
            ],
            "event_groups": [
                {
                    "group_type": "verified_event",
                    "representative_title": "OpenAI 发布 GPT-6 大模型",
                    "evidence_ids": ["E4001", "E4002"],
                }
            ],
            "clusters": [],
            "meta": {},
        }
        with patch.object(settings, "HOTSPOT_MIN_SCORE", 70), patch.object(
            settings, "HOTSPOT_MIN_CONFIDENCE", 70
        ):
            candidates = pipeline.build_candidates(self.run.id, pack)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].status, "candidate")
        self.assertEqual(candidates[0].scores.cross_platform, 5)

    def test_noise_inside_cluster_is_removed_before_candidate_scoring(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        pack = {
            "evidence": [
                {
                    "evidence_id": "E2001",
                    "title": "AI 漫剧训练营扫码领福利",
                    "body": "课程报名",
                    "url": "https://www.bilibili.com/video/ad",
                    "platform": "bilibili",
                    "published_at": datetime.now(timezone.utc).isoformat(),
                    "metrics": {"views": 1000000},
                },
                {
                    "evidence_id": "E2002",
                    "title": "OpenAI 发布新模型",
                    "body": "OpenAI 宣布发布新的人工智能大模型。",
                    "url": "https://openai.com/news/model-2",
                    "platform": "baidu",
                    "published_at": datetime.now(timezone.utc).isoformat(),
                    "metrics": {},
                },
            ],
            "clusters": [
                {
                    "representative_title": "AI 漫剧训练营扫码领福利",
                    "evidence_ids": ["E2001", "E2002"],
                }
            ],
            "meta": {},
        }
        self.assertEqual(pipeline.build_candidates(self.run.id, pack), [])
        self.assertEqual(
            pack["meta"]["relevance_rejections"]["泛娱乐或课程广告"], 1
        )

    def test_two_of_three_candidate_slots_prefer_douyin_consensus(self) -> None:
        pipeline = EditorialPipelineService(repository=self.repository)
        now = datetime.now(timezone.utc).isoformat()
        rows = []
        clusters = []
        for group, title in (
            ("A", "AI 工具新功能在抖音热议并被多账号实测"),
            ("B", "AI 大模型新玩法在抖音刷屏并引发讨论"),
        ):
            ids = []
            for index in range(1, 4):
                evidence_id = f"D{group}{index}"
                ids.append(evidence_id)
                rows.append(
                    {
                        "evidence_id": evidence_id,
                        "title": title,
                        "body": "普通用户免费体验AI工具，包含教程、步骤、功能、实测和清单。",
                        "url": f"https://www.douyin.com/user/{group}-{index}",
                        "platform": "douyin",
                        "author": f"创作者{group}{index}",
                        "published_at": now,
                        "data_level": "index",
                        "metrics": {},
                    }
                )
            clusters.append(
                {"representative_title": title, "evidence_ids": ids}
            )
        rows.extend(
            [
                {
                    "evidence_id": "N1",
                    "title": "OpenAI 发布新模型并提供实操教程",
                    "body": "普通用户工具、教程、步骤、功能、实测和清单。",
                    "url": "https://openai.com/news/model",
                    "platform": "baidu",
                    "author": "OpenAI",
                    "published_at": now,
                    "data_level": "original",
                    "metrics": {"likes": 100000},
                },
                {
                    "evidence_id": "N2",
                    "title": "OpenAI 新模型发布实测",
                    "body": "普通用户工具、教程、步骤、功能、实测和清单。",
                    "url": "https://example.com/openai-model",
                    "platform": "bilibili",
                    "author": "科技媒体",
                    "published_at": now,
                    "data_level": "original",
                    "metrics": {"likes": 100000},
                },
            ]
        )
        clusters.append(
            {
                "representative_title": "OpenAI 发布新模型并提供实操教程",
                "evidence_ids": ["N1", "N2"],
            }
        )
        pack = {"evidence": rows, "clusters": clusters, "meta": {}}
        candidates = pipeline.build_candidates(self.run.id, pack)
        self.assertEqual(len(candidates), 3)
        douyin_candidates = [
            item for item in candidates if any(ev.platform == "douyin" for ev in item.evidence)
        ]
        self.assertEqual(len(douyin_candidates), 2)
        self.assertEqual(pack["meta"]["douyin_candidate_count"], 2)
        for item in douyin_candidates:
            self.assertTrue(EditorialArticleService.observation_eligibility(item)[0])


class FakeCollector:
    def __init__(self, pack=None, error: Exception | None = None) -> None:
        self.pack = pack
        self.error = error
        self.calls = 0

    async def collect(self, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return self.pack


class FakeArticleService:
    def __init__(self) -> None:
        self.candidate = None
        self.verification_mode = None

    async def generate(self, candidate, *, verification_mode="verified"):
        self.candidate = candidate
        self.verification_mode = verification_mode
        return SimpleNamespace(id="generated-article")

    @staticmethod
    def observation_eligibility(candidate):
        return EditorialArticleService.observation_eligibility(candidate)


class FakeImageService:
    def __init__(self) -> None:
        self.article_id = None

    async def create_plan(self, article_id):
        self.article_id = article_id
        return SimpleNamespace(article_id=article_id, status="pending_review")


class EditorialPipelineExecutionTests(EditorialTestCase, unittest.IsolatedAsyncioTestCase):
    def pack(self):
        return {
            "meta": {"platform_counts": {"baidu": 1, "bilibili": 1, "zhihu": 1}},
            "evidence": [
                {
                    "evidence_id": item.id,
                    "title": item.title,
                    "body": item.excerpt,
                    "url": item.url,
                    "platform": item.platform,
                    "author": item.source_name,
                    "published_at": item.published_at,
                    "data_level": "original",
                    "metrics": {"likes": item.engagement},
                }
                for item in self.evidence
            ],
            "clusters": [
                {
                    "representative_title": "AI 普通用户工具教程与实测",
                    "evidence_ids": ["E0001", "E0002", "E0003"],
                }
            ],
        }

    async def test_collection_stops_at_shortlist_without_article_or_image_plan(self) -> None:
        collector = FakeCollector(self.pack())
        articles = FakeArticleService()
        images = FakeImageService()
        pipeline = EditorialPipelineService(
            repository=self.repository,
            collector=collector,
            article_service=articles,
            image_service=images,
        )
        with patch.object(settings, "HOTSPOT_MIN_SCORE", 70), patch.object(
            settings, "HOTSPOT_MIN_CONFIDENCE", 70
        ):
            await pipeline.run(self.run.id)
        completed = self.repository.get_run(self.run.id)
        self.assertEqual(completed.status, "succeeded")
        self.assertEqual(collector.calls, 1)
        self.assertIsNone(articles.candidate)
        self.assertIsNone(images.article_id)
        self.assertEqual(completed.source_summary["workflow_stage"], "awaiting_manual_selection")
        self.assertIsNone(completed.source_summary["production_mode"])

    async def test_collection_failure_retries_three_times_and_is_persisted(self) -> None:
        collector = FakeCollector(error=RuntimeError("source unavailable"))
        pipeline = EditorialPipelineService(repository=self.repository, collector=collector)
        with patch("services.editorial_pipeline_service.asyncio.sleep", return_value=None):
            await pipeline.run(self.run.id)
        failed = self.repository.get_run(self.run.id)
        self.assertEqual(collector.calls, 3)
        self.assertEqual(failed.status, "failed")
        self.assertIn("source unavailable", failed.error)

    async def test_strong_single_platform_signal_waits_for_manual_selection(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        pack = {
            "meta": {"platform_counts": {"bilibili": 3}},
            "evidence": [
                {
                    "evidence_id": f"E000{index}",
                    "title": "AI 公司发布行业新合作并引发多方讨论",
                    "body": "多位创作者讨论 AI 公司合作、产品影响和普通用户核验方法。",
                    "url": f"https://www.bilibili.com/video/BV{index}",
                    "platform": "bilibili",
                    "author": f"创作者{index}",
                    "published_at": now,
                    "data_level": "original",
                    "metrics": {"views": 200000},
                }
                for index in range(1, 4)
            ],
            "event_groups": [
                {
                    "group_type": "verified_event",
                    "representative_title": "AI 公司新合作引发平台讨论",
                    "evidence_ids": ["E0001", "E0002", "E0003"],
                }
            ],
            "clusters": [],
        }
        articles = FakeArticleService()
        images = FakeImageService()
        pipeline = EditorialPipelineService(
            repository=self.repository,
            collector=FakeCollector(pack),
            article_service=articles,
            image_service=images,
        )
        with patch.object(settings, "HOTSPOT_OBSERVATION_MIN_SCORE", 60):
            await pipeline.run(self.run.id)
        completed = self.repository.get_run(self.run.id)
        self.assertEqual(completed.status, "succeeded")
        self.assertIsNone(completed.source_summary["production_mode"])
        self.assertEqual(completed.source_summary["workflow_stage"], "awaiting_manual_selection")
        self.assertIsNone(articles.verification_mode)


class SchedulerTests(unittest.TestCase):
    def test_workday_slots_are_idempotent_and_all_due_slots_are_collected(self) -> None:
        db = Database(":memory:")
        self.addCleanup(db.connection.close)
        repository = EditorialRepository(db)

        class Pipeline:
            def __init__(self):
                self.repository = repository
                self.scheduled = []

            def _schedule(self, run_id):
                if run_id not in self.scheduled:
                    self.scheduled.append(run_id)

        pipeline = Pipeline()
        scheduler = EditorialScheduler(pipeline)
        current = datetime.fromisoformat("2026-08-14T20:00:00+08:00")
        with patch.object(settings, "HOTSPOT_SCHEDULE_SLOTS", ("09:30", "15:30", "18:30")), patch.object(
            settings, "HOTSPOT_SCHEDULE_TOPIC", "科技数码"
        ):
            scheduler.dispatch_due(current)
            scheduler.dispatch_due(current)
        runs = repository.list_runs(limit=10)
        self.assertEqual(len(runs), 3)
        self.assertEqual({run.slot for run in runs}, {"morning", "afternoon", "slot-3"})
        self.assertTrue(all(run.topic == "科技数码" for run in runs))
        self.assertEqual(len(pipeline.scheduled), 3)


class EditorialApiTests(unittest.TestCase):
    def test_editorial_page_and_role_boundaries(self) -> None:
        client = TestClient(app)
        with patch.object(settings, "API_AUTH_ENABLED", True), patch.object(
            settings, "API_SERVICE_KEY", "service-test-key"
        ), patch.object(settings, "API_ADMIN_KEY", "admin-test-key"):
            page = client.get("/editorial", follow_redirects=False)
            script = client.get("/static/editorial.js")
            workspace = client.get(
                "/api/v1/editorial/workspace",
                headers={"X-API-Key": "service-test-key"},
            )
            provider_status = client.get(
                "/api/v1/editorial/images/provider-status",
                headers={"X-API-Key": "service-test-key"},
            )
            forbidden = client.post(
                "/api/v1/editorial/articles/not-found/review",
                headers={"X-API-Key": "service-test-key"},
                json={"action": "approved"},
            )
            admin = client.post(
                "/api/v1/editorial/articles/not-found/review",
                headers={"X-API-Key": "admin-test-key"},
                json={"action": "approved"},
            )
        self.assertEqual(page.status_code, 307)
        self.assertEqual(page.headers["location"], "/workbench/analytics/content")
        self.assertEqual(script.status_code, 200)
        self.assertIn("activeManualRun", script.text)
        self.assertIn("系统不会自动生成文章", script.text)
        self.assertIn("generateSelectedArticle", script.text)
        self.assertNotIn("latestManualRunToday", script.text)
        self.assertEqual(workspace.status_code, 200)
        self.assertEqual(provider_status.status_code, 200)
        self.assertIn("configured", provider_status.json())
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(admin.status_code, 404)

    def test_csv_import_rejects_missing_fields(self) -> None:
        client = TestClient(app)
        response = client.post(
            "/api/v1/editorial/analytics/import",
            files={"file": ("bad.csv", "publication_id,reads\nx,1\n", "text/csv")},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("缺少字段", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
