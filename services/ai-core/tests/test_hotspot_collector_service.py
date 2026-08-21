from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.hotspot_collector_service import (
    HotspotCollectorError,
    HotspotCollectorService,
)
from services.hotspot_scoring_service import is_official_url


class HotspotCollectorProcessTests(unittest.TestCase):
    def test_ai_overview_expands_to_event_queries(self) -> None:
        queries = HotspotCollectorService.query_topics("AI行业热点")
        self.assertEqual(len(queries), 5)
        self.assertTrue(any("发布" in item for item in queries))
        self.assertTrue(any("GitHub Release" in item for item in queries))

    def test_custom_topic_stays_focused(self) -> None:
        self.assertEqual(
            HotspotCollectorService.query_topics("AI医疗产品更新"),
            ("AI医疗产品更新",),
        )

    def test_douyin_leads_receive_verification_quota(self) -> None:
        now = "2026-08-17T01:00:00+00:00"
        pack = {
            "evidence": [
                {
                    "evidence_id": "D1",
                    "title": "OpenAI 发布 GPT-6 并引发热议",
                    "body": "普通用户讨论新模型发布",
                    "platform": "douyin",
                    "url": "https://www.douyin.com/video/1",
                    "author": "模型观察员",
                    "published_at": now,
                    "data_level": "index",
                },
                {
                    "evidence_id": "D2",
                    "title": "Anthropic 推出 Claude 5 新功能",
                    "body": "创作者实测产品更新",
                    "platform": "douyin",
                    "url": "https://www.douyin.com/video/2",
                    "author": "AI实测站",
                    "published_at": now,
                    "data_level": "index",
                },
                {
                    "evidence_id": "B1",
                    "title": "Meta 发布 Llama 5 开源模型",
                    "body": "开源模型发布",
                    "platform": "bilibili",
                    "url": "https://www.bilibili.com/video/3",
                    "author": "科技频道",
                    "published_at": now,
                    "data_level": "original",
                },
            ]
        }
        seeds = HotspotCollectorService.verification_seeds(pack, max_topics=3)
        self.assertEqual([item["platform"] for item in seeds[:2]], ["douyin", "douyin"])


class HotspotSkillScriptTests(unittest.TestCase):
    def test_distiller_accepts_user_douyin_csv_export(self) -> None:
        root = Path(__file__).resolve().parents[1]
        script = root / "skills" / "cn-media-content-distiller" / "scripts" / "distill.py"
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            source = temp / "douyin-export.csv"
            output = temp / "evidence.json"
            source.write_text(
                "id,title,url,nickname,publish_time,play_count,digg_count,platform\n"
                "same,AI工具发布后引发热议,https://www.douyin.com/video/101,账号甲,2026-08-16,10000,800,douyin\n"
                "same,AI工具发布实测教程,https://www.douyin.com/video/102,账号乙,2026-08-16,12000,900,douyin\n",
                encoding="utf-8-sig",
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    str(source),
                    "--topic",
                    "AI热点",
                    "--output",
                    str(output),
                ],
                check=False,
                capture_output=True,
            )
            self.assertEqual(
                completed.returncode,
                0,
                completed.stderr.decode("utf-8", errors="replace"),
            )
            pack = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(pack["meta"]["platform_counts"]["douyin"], 2)
        self.assertEqual(pack["meta"]["unique_records"], 2)
        self.assertEqual(len({item["evidence_id"] for item in pack["evidence"]}), 2)
        self.assertEqual({item["author"] for item in pack["evidence"]}, {"账号甲", "账号乙"})
        self.assertTrue(all(item["metrics"]["views"] > 0 for item in pack["evidence"]))

    def test_verification_queries_keep_distinct_industry_events(self) -> None:
        pack = {
            "evidence": [
                {
                    "evidence_id": "E1",
                    "title": "英伟达宣布投资5000亿美元押注AI算力？ #AI",
                    "body": "英伟达投资AI数据中心",
                    "platform": "bilibili",
                    "url": "https://www.bilibili.com/video/1",
                    "published_at": "2026-08-16T01:00:00+00:00",
                    "priority_score": 90,
                },
                {
                    "evidence_id": "E2",
                    "title": "英伟达宣布AI算力投资5000亿美元",
                    "body": "",
                    "platform": "baidu",
                    "url": "https://example.com/nvidia",
                    "priority_score": 89,
                },
                {
                    "evidence_id": "E3",
                    "title": "OpenAI 发布 GPT-6 模型更新",
                    "body": "OpenAI launch update",
                    "platform": "wechat",
                    "url": "https://example.com/gpt",
                    "priority_score": 88,
                },
                {
                    "evidence_id": "E4",
                    "title": "AI美女热舞全民制作人",
                    "body": "",
                    "platform": "bilibili",
                    "url": "https://www.bilibili.com/video/2",
                    "priority_score": 100,
                },
                {
                    "evidence_id": "E5",
                    "title": "英伟达、开源模型、AI应用们的新战争",
                    "body": "",
                    "platform": "bilibili",
                    "url": "https://www.bilibili.com/video/3",
                    "priority_score": 110,
                },
                {
                    "evidence_id": "E6",
                    "title": "每日AI资讯、热点动态、融资与产品发布 AI工具集",
                    "body": "聚合页",
                    "platform": "baidu",
                    "url": "https://example.com/daily",
                    "priority_score": 120,
                },
            ]
        }
        queries = HotspotCollectorService.verification_queries(pack, max_topics=3)
        self.assertEqual(len(queries), 2)
        self.assertTrue(any("英伟达" in item for item in queries))
        self.assertTrue(any("openai" in item.casefold() for item in queries))
        self.assertFalse(any("#AI" in item for item in queries))
        self.assertFalse(any("新战争" in item for item in queries))
        self.assertFalse(any("每日AI资讯" in item for item in queries))

    def test_event_group_joins_social_seed_and_matching_official_lead(self) -> None:
        pack = {
            "evidence": [
                {
                    "evidence_id": "E1",
                    "title": "OpenAI 宣布发布 GPT-6 大模型",
                    "body": "新模型已发布",
                    "platform": "bilibili",
                    "url": "https://www.bilibili.com/video/1",
                    "data_level": "original",
                },
                {
                    "evidence_id": "E2",
                    "title": "Introducing GPT-6",
                    "body": "OpenAI model launch",
                    "platform": "baidu",
                    "url": "https://openai.com/news/gpt-6",
                    "data_level": "index",
                },
            ]
        }
        seed = {
            "title": "OpenAI 宣布发布 GPT-6 大模型",
            "query": "OpenAI GPT-6 发布 官方",
            "url": "https://www.bilibili.com/video/1",
            "entities": ["openai", "gpt-6"],
        }
        groups = HotspotCollectorService.build_event_groups(pack, [seed])
        self.assertEqual(groups[0]["evidence_ids"], ["E1", "E2"])

    def test_official_index_is_upgraded_only_after_page_verification(self) -> None:
        pack = {
            "evidence": [
                {
                    "evidence_id": "E2",
                    "title": "Introducing GPT-6",
                    "body": "search snippet",
                    "platform": "baidu",
                    "url": "https://openai.com/news/gpt-6",
                    "data_level": "index",
                }
            ]
        }
        groups = [
            {
                "representative_title": "OpenAI 发布 GPT-6",
                "evidence_ids": ["E2"],
                "entities": ["openai", "gpt-6"],
            }
        ]

        async def fake_fetch(url: str):
            return {
                "title": "Introducing GPT-6 | OpenAI",
                "body": "OpenAI announces GPT-6 with a detailed model release and safety report. " * 3,
                "published_at": "2026-08-16T01:00:00+00:00",
            }

        with patch.object(
            HotspotCollectorService, "_fetch_official_page", side_effect=fake_fetch
        ):
            verified, failed = asyncio.run(
                HotspotCollectorService._enrich_official_evidence(pack, groups)
            )
        self.assertEqual((verified, failed), (1, 0))
        self.assertEqual(pack["evidence"][0]["data_level"], "original")
        self.assertEqual(
            pack["evidence"][0]["published_at"], "2026-08-16T01:00:00+00:00"
        )

    def test_baidu_search_redirect_is_not_an_official_source(self) -> None:
        self.assertFalse(is_official_url("https://www.baidu.com/link?url=opaque"))
        self.assertTrue(is_official_url("https://cloud.baidu.com/product/wenxinworkshop"))

    def test_redirect_target_rejects_local_addresses(self) -> None:
        self.assertIsNone(HotspotCollectorService._safe_redirect_target("http://127.0.0.1/a"))
        self.assertIsNone(HotspotCollectorService._safe_redirect_target("file:///etc/passwd"))
        self.assertEqual(
            HotspotCollectorService._safe_redirect_target("https://openai.com/news"),
            "https://openai.com/news",
        )

    def test_command_runs_on_selector_event_loop(self) -> None:
        loop = asyncio.SelectorEventLoop()
        self.addCleanup(loop.close)
        stdout, stderr = loop.run_until_complete(
            HotspotCollectorService._run(
                [sys.executable, "-c", "print('collector-ok')"], timeout=10
            )
        )
        self.assertEqual(stdout.strip(), "collector-ok")
        self.assertEqual(stderr, "")

    def test_command_failure_keeps_actionable_stderr(self) -> None:
        loop = asyncio.SelectorEventLoop()
        self.addCleanup(loop.close)
        with self.assertRaisesRegex(HotspotCollectorError, "collector-boom"):
            loop.run_until_complete(
                HotspotCollectorService._run(
                    [
                        sys.executable,
                        "-c",
                        "import sys; print('collector-boom', file=sys.stderr); raise SystemExit(7)",
                    ],
                    timeout=10,
                )
            )


class HotspotCollectorBundleTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_is_followed_by_event_specific_verification(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            skill_dir = root_path / "skill"
            scripts_dir = skill_dir / "scripts"
            scripts_dir.mkdir(parents=True)
            (scripts_dir / "last30days.py").touch()
            (scripts_dir / "distill.py").touch()
            service = HotspotCollectorService(
                skill_dir=skill_dir,
                data_dir=root_path / "runs",
                python_executable=sys.executable,
            )
            collected_topics: list[str] = []

            async def fake_run(arguments: list[str], *, timeout: float):
                if arguments[1].endswith("last30days.py"):
                    collected_topics.append(arguments[2])
                    output_dir = Path(arguments[arguments.index("--output-dir") + 1])
                    (output_dir / "report.json").write_text(
                        json.dumps({"topic": arguments[2]}), encoding="utf-8"
                    )
                    return "", "collector log"
                output_path = Path(arguments[arguments.index("--output") + 1])
                evidence = []
                if output_path.name == "discovery-pack.json":
                    evidence = [
                        {
                            "evidence_id": "E1",
                            "title": "OpenAI 宣布发布 GPT-6 大模型",
                            "body": "OpenAI model launch",
                            "platform": "bilibili",
                            "url": "https://www.bilibili.com/video/1",
                            "published_at": "2026-08-16T01:00:00+00:00",
                            "priority_score": 90,
                        }
                    ]
                output_path.write_text(
                    json.dumps({"meta": {}, "evidence": evidence, "clusters": []}),
                    encoding="utf-8",
                )
                return "", "distiller log"

            service._run = fake_run
            pack = await service.collect(run_id="verification-test", topic="AI行业热点")
            self.assertEqual(len(collected_topics), 6)
            self.assertIn("openai", collected_topics[-1].casefold())
            self.assertEqual(pack["meta"]["verification_queries"], [collected_topics[-1]])
            self.assertEqual(len(pack["artifacts"]["reports"]), 6)

    async def test_partial_query_failure_keeps_successful_reports(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            skill_dir = root_path / "skill"
            scripts_dir = skill_dir / "scripts"
            scripts_dir.mkdir(parents=True)
            (scripts_dir / "last30days.py").touch()
            (scripts_dir / "distill.py").touch()
            service = HotspotCollectorService(
                skill_dir=skill_dir,
                data_dir=root_path / "runs",
                python_executable=sys.executable,
            )
            collector_calls = 0

            async def fake_run(arguments: list[str], *, timeout: float):
                nonlocal collector_calls
                if arguments[1].endswith("last30days.py"):
                    collector_calls += 1
                    if collector_calls == 1:
                        raise HotspotCollectorError("temporary source error")
                    output_dir = Path(arguments[arguments.index("--output-dir") + 1])
                    (output_dir / "report.json").write_text(
                        json.dumps({"topic": arguments[2]}), encoding="utf-8"
                    )
                    return "", "collector log"
                output_path = Path(arguments[arguments.index("--output") + 1])
                output_path.write_text(
                    json.dumps({"meta": {}, "evidence": [], "clusters": []}),
                    encoding="utf-8",
                )
                return "", "distiller log"

            service._run = fake_run
            pack = await service.collect(run_id="bundle-test", topic="AI行业热点")
            self.assertEqual(collector_calls, 5)
            self.assertEqual(len(pack["artifacts"]["reports"]), 4)
            self.assertEqual(len(pack["meta"]["query_errors"]), 1)
            self.assertIn("temporary source error", pack["meta"]["query_errors"][0])


if __name__ == "__main__":
    unittest.main()
