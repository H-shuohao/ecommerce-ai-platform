from __future__ import annotations

import asyncio
import html
import ipaddress
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from config import settings
from services.hotspot_scoring_service import (
    HotspotScoringService,
    is_official_url,
    topic_similarity,
)


class HotspotCollectorError(RuntimeError):
    pass


class HotspotCollectorService:
    SOURCES = "douyin,weibo,xiaohongshu,bilibili,zhihu,wechat,toutiao,baidu"
    AI_OVERVIEW_TOPICS = {"ai", "ai热点", "ai行业热点", "人工智能", "人工智能热点"}
    AI_EVENT_QUERIES = (
        "AI 大模型 发布 更新",
        "AI 产品 新功能 上线 热议 实测",
        "开源 大模型 GitHub Release",
        "AI 公司 融资 收购 合作",
        "AI 论文 技术 突破 政策",
    )
    MAX_VERIFICATION_QUERIES = 3
    VERIFIABLE_EVENT_ACTIONS = (
        "发布",
        "推出",
        "上线",
        "更新",
        "升级",
        "宣布",
        "融资",
        "收购",
        "合作",
        "投资",
        "获批",
        "出台",
        "通过",
        "监管",
        "突破",
        "发表",
        "release",
        "launch",
        "update",
        "upgrade",
        "announce",
        "funding",
        "acquire",
        "introduce",
    )
    GENERIC_LATIN_TERMS = {
        "ai",
        "app",
        "github",
        "release",
        "saas",
        "model",
        "models",
        "news",
        "tools",
        "report",
    }
    SIGNIFICANT_EVENT_TERMS = (
        "大模型",
        "算力",
        "芯片",
        "融资",
        "收购",
        "投资",
        "政策",
        "监管",
        "论文",
        "openai",
        "anthropic",
        "nvidia",
        "英伟达",
        "meta",
        "google",
        "谷歌",
        "microsoft",
        "微软",
        "deepseek",
        "qwen",
        "kimi",
        "glm",
        "gemini",
        "claude",
        "gpt-",
    )
    UTILITY_QUERY_TERMS = (
        "下载器",
        "排版",
        "教程",
        "怎么用",
        "项目实战",
        "连接看简介",
        "评论区",
    )
    GENERIC_SEED_TERMS = (
        "每日ai资讯",
        "ai日报",
        "前沿资讯",
        "热点动态",
        "热点、动态",
        "排行榜",
        "实时评测",
        "盘点",
        "工具集",
        "什么是ai",
        "招聘",
        "周报",
        "月报",
        "汇总",
    )
    ENTITY_TERMS = (
        "openai",
        "anthropic",
        "nvidia",
        "英伟达",
        "meta",
        "google",
        "谷歌",
        "microsoft",
        "微软",
        "deepseek",
        "qwen",
        "kimi",
        "glm",
        "gemini",
        "claude",
        "gpt-",
    )

    def __init__(
        self,
        *,
        skill_dir: str | Path | None = None,
        data_dir: str | Path | None = None,
        python_executable: str | None = None,
    ) -> None:
        self.skill_dir = Path(skill_dir or settings.HOTSPOT_SKILL_DIR) if (
            skill_dir or settings.HOTSPOT_SKILL_DIR
        ) else None
        self.data_dir = Path(data_dir or settings.HOTSPOT_DATA_DIR)
        self.python_executable = python_executable or settings.HOTSPOT_PYTHON or sys.executable

    def _scripts(self) -> tuple[Path, Path]:
        if self.skill_dir is None:
            raise HotspotCollectorError("HOTSPOT_SKILL_DIR 未配置")
        resolved = self.skill_dir.expanduser().resolve()
        collector = resolved / "scripts" / "last30days.py"
        distiller = resolved / "scripts" / "distill.py"
        if not collector.is_file() or not distiller.is_file():
            raise HotspotCollectorError("热点蒸馏 Skill 缺少 scripts/last30days.py 或 distill.py")
        return collector, distiller

    @classmethod
    def query_topics(cls, topic: str) -> tuple[str, ...]:
        normalized = "".join(topic.casefold().split())
        if normalized in cls.AI_OVERVIEW_TOPICS:
            return cls.AI_EVENT_QUERIES
        return (topic.strip(),)

    @staticmethod
    def _safe_redirect_target(value: str) -> str | None:
        try:
            parsed = urlsplit(value)
            host = (parsed.hostname or "").casefold()
            if parsed.scheme not in {"http", "https"} or not host:
                return None
            if host == "localhost" or host.endswith(".localhost"):
                return None
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                pass
            else:
                if not address.is_global:
                    return None
            return value
        except ValueError:
            return None

    @classmethod
    async def _resolve_baidu_redirects(cls, report_path: Path) -> tuple[int, int]:
        """Replace Baidu redirect URLs with their first public publisher URL."""
        try:
            payload = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0, 0
        rows = payload.get("baidu") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return 0, 0

        candidates: list[dict[str, object]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            url = str(row.get("url") or "").strip()
            try:
                parsed = urlsplit(url)
            except ValueError:
                continue
            host = (parsed.hostname or "").casefold()
            if host.endswith("baidu.com") and parsed.path.rstrip("/") == "/link":
                candidates.append(row)
        if not candidates:
            return 0, 0

        semaphore = asyncio.Semaphore(6)
        resolved = 0
        failed = 0
        headers = {"User-Agent": "Mozilla/5.0 (compatible; HotspotVerifier/1.0)"}
        timeout = httpx.Timeout(10.0, connect=5.0)
        async with httpx.AsyncClient(headers=headers, timeout=timeout) as client:

            async def resolve(row: dict[str, object]) -> None:
                nonlocal resolved, failed
                source = str(row.get("url") or "")
                try:
                    async with semaphore:
                        response = await client.get(source, follow_redirects=False)
                    location = response.headers.get("location")
                    target = cls._safe_redirect_target(urljoin(source, location or ""))
                    if response.is_redirect and target and target != source:
                        row["url"] = target
                        row["source_domain"] = urlsplit(target).hostname or ""
                        row["data_level"] = "index"
                        resolved += 1
                    else:
                        failed += 1
                except httpx.HTTPError:
                    failed += 1

            await asyncio.gather(*(resolve(row) for row in candidates))

        if resolved:
            report_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return resolved, failed

    @staticmethod
    def _clean_verification_query(title: str) -> str:
        text = re.sub(r"#[^\s#]+", " ", title)
        text = re.sub(r"[\[\]【】|]+", " ", text)
        text = text.split("？", 1)[0].split("?", 1)[0]
        text = re.sub(r"^\.{2,}|\.{2,}$", "", text)
        text = re.sub(r"\s+", " ", text).strip(" ·!！,，:：-_")
        return text[:72].strip()

    @classmethod
    def _event_entities(cls, text: str) -> set[str]:
        lowered = text.casefold()
        entities = {
            token.casefold()
            for token in re.findall(r"[a-zA-Z][a-zA-Z0-9._+-]{2,}", text)
            if token.casefold() not in cls.GENERIC_LATIN_TERMS
        }
        entities.update(term for term in cls.ENTITY_TERMS if term in lowered)
        return entities

    @classmethod
    def _build_verification_query(cls, anchor: str, entities: set[str]) -> str:
        distinct_entities = [
            entity
            for entity in sorted(entities, key=lambda value: (-len(value), value))
            if not any(entity in longer for longer in entities if len(longer) > len(entity))
        ][:4]
        numbers = [
            number
            for number in re.findall(
                r"\d+(?:\.\d+)?(?:亿美元|亿元|万美元|万元|亿|万|%)?",
                anchor,
            )
            if not any(number in entity for entity in distinct_entities)
        ][:2]
        lowered = anchor.casefold()
        actions = [
            action
            for action in (*cls.VERIFIABLE_EVENT_ACTIONS, "开源")
            if action in lowered
        ][:2]
        parts = [*distinct_entities, *numbers, *actions, "官方"]
        return " ".join(dict.fromkeys(part for part in parts if part))[:80]

    @classmethod
    def _is_verifiable_event_query(cls, query: str) -> bool:
        lowered = query.casefold()
        if any(term in lowered for term in cls.GENERIC_SEED_TERMS):
            return False
        has_action = any(action in lowered for action in cls.VERIFIABLE_EVENT_ACTIONS)
        specific_open_source = "开源" in lowered and bool(cls._event_entities(query))
        return bool(cls._event_entities(query)) and (has_action or specific_open_source)

    @classmethod
    def verification_seeds(
        cls,
        pack: dict[str, object],
        *,
        max_topics: int | None = None,
        requested_topic: str = "AI行业热点",
    ) -> list[dict[str, object]]:
        raw_items = pack.get("evidence") if isinstance(pack.get("evidence"), list) else []
        ranked: list[tuple[float, dict[str, object]]] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            item = HotspotScoringService.normalize_evidence(raw)
            accepted, _ = HotspotScoringService.is_topic_event(item, requested_topic)
            anchor = cls._clean_verification_query(item.title)
            if not accepted or len(anchor) < 8 or not cls._is_verifiable_event_query(anchor):
                continue
            lowered = anchor.casefold()
            rank = 0.5 * float(
                raw.get("priority_score") or raw.get("quality_score") or 0
            )
            if item.published_at:
                rank += 15
            if item.engagement:
                rank += 5
            # Douyin is the discovery lead. Facts still have to be verified by
            # official pages later; this bonus only decides what gets chased.
            if item.platform == "douyin":
                rank += 35
            if item.data_level == "original":
                rank += 20
            elif item.data_level == "derived":
                rank += 10
            if any(term in lowered for term in cls.SIGNIFICANT_EVENT_TERMS):
                rank += 25
            if any(action in lowered for action in cls.VERIFIABLE_EVENT_ACTIONS):
                rank += 10
            if any(term in lowered for term in cls.UTILITY_QUERY_TERMS):
                rank -= 25
            seed = {
                "title": anchor,
                "query": cls._build_verification_query(
                    anchor, cls._event_entities(anchor)
                ),
                "url": item.url,
                "platform": item.platform,
                "data_level": item.data_level,
                "entities": sorted(cls._event_entities(anchor)),
                "rank": round(rank, 2),
            }
            ranked.append((rank, seed))
        ranked.sort(key=lambda row: row[0], reverse=True)

        selected: list[dict[str, object]] = []
        limit = max_topics if max_topics is not None else cls.MAX_VERIFICATION_QUERIES

        def add_seed(seed: dict[str, object]) -> bool:
            title = str(seed["title"])
            entities = set(seed.get("entities") or [])
            if any(
                topic_similarity(title, str(existing["title"])) >= 0.55
                or bool(entities & set(existing.get("entities") or []))
                for existing in selected
            ):
                return False
            selected.append(seed)
            return True

        douyin_target = min(limit, max(1, round(limit * 0.67)))
        for _, seed in ranked:
            if seed.get("platform") != "douyin":
                continue
            add_seed(seed)
            if len(selected) >= douyin_target:
                break
        for _, seed in ranked:
            if len(selected) >= limit:
                break
            add_seed(seed)
        return selected

    @staticmethod
    def _douyin_export_paths() -> list[Path]:
        configured = settings.HOTSPOT_DOUYIN_EXPORT_DIR
        if not configured:
            return []
        try:
            root = Path(configured).expanduser().resolve()
            if not root.is_dir():
                return []
            entries = list(root.iterdir())
        except OSError:
            return []
        supported = {".json", ".jsonl", ".ndjson", ".csv", ".tsv"}
        files = [
            path
            for path in entries
            if path.is_file() and path.suffix.casefold() in supported
        ]
        try:
            return sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)[:20]
        except OSError:
            return files[:20]

    @classmethod
    def verification_queries(
        cls, pack: dict[str, object], *, max_topics: int | None = None
    ) -> tuple[str, ...]:
        return tuple(
            str(seed["query"])
            for seed in cls.verification_seeds(pack, max_topics=max_topics)
        )

    @classmethod
    def _evidence_matches_seed(
        cls, raw: dict[str, object], seed: dict[str, object]
    ) -> bool:
        item = HotspotScoringService.normalize_evidence(raw)
        if item.url and item.url == str(seed.get("url") or ""):
            return True
        text = f"{item.title} {item.excerpt}"
        seed_title = str(seed.get("title") or "")
        seed_entities = set(seed.get("entities") or [])
        shared_entities = cls._event_entities(text) & seed_entities
        lexical_match = topic_similarity(seed_title, item.title) >= 0.28
        seed_numbers = set(re.findall(r"\d+(?:\.\d+)?", seed_title))
        item_numbers = set(re.findall(r"\d+(?:\.\d+)?", text))
        seed_actions = {
            action
            for action in (*cls.VERIFIABLE_EVENT_ACTIONS, "开源")
            if action in seed_title.casefold()
        }
        item_actions = {
            action
            for action in (*cls.VERIFIABLE_EVENT_ACTIONS, "开源")
            if action in text.casefold()
        }
        signature_match = (
            lexical_match
            or bool(seed_numbers & item_numbers)
            or (len(seed_entities) >= 2 and len(shared_entities) >= 2)
            or (len(seed_entities) == 1 and bool(seed_actions & item_actions))
        )
        if (not shared_entities and not lexical_match) or not signature_match:
            return False
        if item.is_official or is_official_url(item.url):
            return True
        # The entity/action signature above already binds this item to the
        # seed. Do not re-apply the AI-only gate to non-AI collection topics.
        return True

    @classmethod
    def build_event_groups(
        cls, pack: dict[str, object], seeds: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        raw_items = pack.get("evidence") if isinstance(pack.get("evidence"), list) else []
        groups: list[dict[str, object]] = []
        for index, seed in enumerate(seeds, start=1):
            evidence_ids = [
                str(raw.get("evidence_id"))
                for raw in raw_items
                if isinstance(raw, dict)
                and raw.get("evidence_id")
                and cls._evidence_matches_seed(raw, seed)
            ]
            if not evidence_ids:
                continue
            groups.append(
                {
                    "cluster_id": f"V{index:03d}",
                    "representative_title": seed["title"],
                    "evidence_ids": evidence_ids,
                    "group_type": "verified_event",
                    "seed_query": seed["query"],
                    "entities": seed["entities"],
                }
            )
        return groups

    @staticmethod
    def _extract_official_page(html_text: str) -> dict[str, str] | None:
        title_match = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.I | re.S)
        title = html.unescape(re.sub(r"<[^>]+>", " ", title_match.group(1))).strip() if title_match else ""
        description = ""
        for pattern in (
            r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\'](.*?)["\']',
            r'<meta[^>]+content=["\'](.*?)["\'][^>]+(?:name|property)=["\'](?:description|og:description)["\']',
        ):
            match = re.search(pattern, html_text, re.I | re.S)
            if match:
                description = html.unescape(match.group(1)).strip()
                break
        published_at = ""
        for pattern in (
            r'<meta[^>]+(?:property|name)=["\'](?:article:published_time|datePublished)["\'][^>]+content=["\'](.*?)["\']',
            r'<time[^>]+datetime=["\'](.*?)["\']',
        ):
            match = re.search(pattern, html_text, re.I | re.S)
            if match:
                published_at = html.unescape(match.group(1)).strip()
                break
        visible = re.sub(r"<(script|style|svg|noscript)[^>]*>.*?</\1>", " ", html_text, flags=re.I | re.S)
        visible = html.unescape(re.sub(r"<[^>]+>", " ", visible))
        visible = re.sub(r"\s+", " ", visible).strip()
        body = " ".join(part for part in (description, visible[:5000]) if part).strip()
        if len(title) < 2 or len(body) < 80:
            return None
        return {"title": title[:300], "body": body[:6000], "published_at": published_at[:100]}

    @classmethod
    async def _fetch_official_page(cls, url: str) -> dict[str, str] | None:
        if not cls._safe_redirect_target(url) or not is_official_url(url):
            return None
        headers = {"User-Agent": "Mozilla/5.0 (compatible; HotspotVerifier/1.0)"}
        try:
            async with httpx.AsyncClient(
                headers=headers, timeout=httpx.Timeout(12.0, connect=5.0)
            ) as client:
                response = await client.get(url, follow_redirects=False)
        except httpx.HTTPError:
            return None
        content_type = response.headers.get("content-type", "").casefold()
        if response.status_code != 200 or "html" not in content_type:
            return None
        return cls._extract_official_page(response.text[:1_000_000])

    @classmethod
    async def _enrich_official_evidence(
        cls, pack: dict[str, object], groups: list[dict[str, object]]
    ) -> tuple[int, int]:
        raw_items = pack.get("evidence") if isinstance(pack.get("evidence"), list) else []
        by_id = {
            str(raw.get("evidence_id")): raw
            for raw in raw_items
            if isinstance(raw, dict) and raw.get("evidence_id")
        }
        group_by_evidence: dict[str, list[dict[str, object]]] = {}
        for group in groups:
            for evidence_id in group.get("evidence_ids") or []:
                group_by_evidence.setdefault(str(evidence_id), []).append(group)
        candidates = [
            (evidence_id, raw)
            for evidence_id, raw in by_id.items()
            if evidence_id in group_by_evidence
            and is_official_url(str(raw.get("url") or ""))
            and str(raw.get("data_level") or "unknown") not in {"original", "derived"}
        ]
        if not candidates:
            return 0, 0

        semaphore = asyncio.Semaphore(3)
        verified = 0
        failed = 0

        async def enrich(evidence_id: str, raw: dict[str, object]) -> None:
            nonlocal verified, failed
            async with semaphore:
                page = await cls._fetch_official_page(str(raw.get("url") or ""))
            if not page:
                failed += 1
                return
            page_text = f"{page['title']} {page['body']}"
            related = any(
                bool(cls._event_entities(page_text) & set(group.get("entities") or []))
                or topic_similarity(str(group.get("representative_title") or ""), page["title"]) >= 0.2
                for group in group_by_evidence[evidence_id]
            )
            if not related:
                failed += 1
                return
            raw["body"] = page["body"]
            raw["data_level"] = "original"
            if page.get("published_at") and not raw.get("published_at"):
                raw["published_at"] = page["published_at"]
            raw["verified_page_title"] = page["title"]
            verified += 1

        await asyncio.gather(*(enrich(evidence_id, raw) for evidence_id, raw in candidates))
        return verified, failed

    @staticmethod
    async def _run(arguments: list[str], *, timeout: float) -> tuple[str, str]:
        # Uvicorn's Windows reload process uses SelectorEventLoop, which does not
        # implement asyncio subprocess transports. Popen + to_thread remains
        # non-blocking for the server and works with both reload and production.
        try:
            process = subprocess.Popen(
                arguments,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
            )
        except OSError as error:
            raise HotspotCollectorError(
                f"无法启动热点采集命令: {type(error).__name__}: {error}"
            ) from error
        try:
            stdout, stderr = await asyncio.to_thread(process.communicate, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            process.kill()
            await asyncio.to_thread(process.communicate)
            raise HotspotCollectorError("热点采集超时") from error
        except asyncio.CancelledError:
            process.kill()
            await asyncio.to_thread(process.communicate)
            raise
        decoded_stdout = stdout.decode("utf-8", errors="replace")
        decoded_stderr = stderr.decode("utf-8", errors="replace")
        if process.returncode != 0:
            message = decoded_stderr.strip().splitlines()[-1:] or ["未知错误"]
            raise HotspotCollectorError(f"热点采集命令失败: {message[0]}")
        return decoded_stdout, decoded_stderr

    async def collect(self, *, run_id: str, topic: str) -> dict[str, object]:
        collector, distiller = self._scripts()
        run_dir = (self.data_dir / run_id).resolve()
        configured_root = self.data_dir.resolve()
        if configured_root not in run_dir.parents:
            raise HotspotCollectorError("热点运行目录越界")
        run_dir.mkdir(parents=True, exist_ok=True)

        report_paths: list[Path] = []
        collector_logs: list[str] = []
        query_errors: list[str] = []
        redirect_resolved = 0
        redirect_failed = 0
        query_topics = self.query_topics(topic)

        query_semaphore = asyncio.Semaphore(2)

        async def execute_query(
            index: int, query_topic: str, *, directory_prefix: str
        ) -> tuple[Path | None, str, int, int, str | None]:
            query_dir = run_dir / f"{directory_prefix}-{index:02d}"
            try:
                query_dir.mkdir(parents=True, exist_ok=True)
                async with query_semaphore:
                    stdout, collector_log = await self._run(
                        [
                            self.python_executable,
                            str(collector),
                            query_topic,
                            "--days",
                            "7",
                            "--deep",
                            "--refresh",
                            "--search",
                            self.SOURCES,
                            "--output-dir",
                            str(query_dir),
                            "--emit",
                            "json",
                        ],
                        timeout=330,
                    )
                report_path = query_dir / "report.json"
                if not report_path.is_file():
                    report = json.loads(stdout)
                    report_path.write_text(
                        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                resolved, failed = await self._resolve_baidu_redirects(report_path)
                return report_path, collector_log, resolved, failed, None
            except (HotspotCollectorError, json.JSONDecodeError, OSError) as error:
                detail = str(error).strip() or type(error).__name__
                return None, "", 0, 0, f"{query_topic}: {detail}"

        discovery_results = await asyncio.gather(
            *(
                execute_query(index, query_topic, directory_prefix="query")
                for index, query_topic in enumerate(query_topics, start=1)
            )
        )
        for query_topic, result in zip(query_topics, discovery_results):
            report_path, collector_log, resolved, failed, error = result
            redirect_resolved += resolved
            redirect_failed += failed
            if report_path is not None:
                report_paths.append(report_path)
                collector_logs.append(f"[{query_topic}]\n{collector_log[-1600:]}")
            if error:
                query_errors.append(error)
        export_paths = self._douyin_export_paths()
        if not report_paths and not export_paths:
            detail = "; ".join(query_errors) or "所有事件型查询均未生成报告"
            raise HotspotCollectorError(f"热点查询包全部失败: {detail}")

        distill_inputs = [*report_paths, *export_paths]

        discovery_path = run_dir / "discovery-pack.json"
        await self._run(
            [
                self.python_executable,
                str(distiller),
                *(str(path) for path in distill_inputs),
                "--topic",
                topic,
                "--output",
                str(discovery_path),
                "--max-items",
                "300",
                "--cluster-threshold",
                "0.25",
            ],
            timeout=60,
        )
        try:
            discovery_pack = json.loads(discovery_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise HotspotCollectorError("初步热点蒸馏结果不可读") from error
        verification_seeds = self.verification_seeds(
            discovery_pack, requested_topic=topic
        )
        verification_queries = tuple(str(seed["query"]) for seed in verification_seeds)
        verification_errors: list[str] = []
        verification_results = await asyncio.gather(
            *(
                execute_query(index, query_topic, directory_prefix="verify")
                for index, query_topic in enumerate(verification_queries, start=1)
            )
        )
        for query_topic, result in zip(verification_queries, verification_results):
            report_path, collector_log, resolved, failed, error = result
            redirect_resolved += resolved
            redirect_failed += failed
            if report_path is not None:
                report_paths.append(report_path)
                collector_logs.append(f"[追证: {query_topic}]\n{collector_log[-1600:]}")
            if error:
                verification_errors.append(error)

        evidence_path = run_dir / "evidence-pack.json"
        markdown_path = run_dir / "evidence-pack.md"
        _, distiller_log = await self._run(
            [
                self.python_executable,
                str(distiller),
                *(str(path) for path in [*report_paths, *export_paths]),
                "--topic",
                topic,
                "--output",
                str(evidence_path),
                "--markdown",
                str(markdown_path),
                "--max-items",
                "300",
                "--cluster-threshold",
                "0.25",
            ],
            timeout=60,
        )
        try:
            pack = json.loads(evidence_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise HotspotCollectorError("内容蒸馏结果不可读") from error
        if not isinstance(pack, dict):
            raise HotspotCollectorError("内容蒸馏结果格式错误")
        event_groups = self.build_event_groups(pack, verification_seeds)
        official_verified, official_failed = await self._enrich_official_evidence(
            pack, event_groups
        )
        event_groups = self.build_event_groups(pack, verification_seeds)
        pack["event_groups"] = event_groups
        meta = pack.get("meta") if isinstance(pack.get("meta"), dict) else {}
        meta["query_topics"] = list(query_topics)
        meta["query_errors"] = query_errors
        meta["verification_queries"] = list(verification_queries)
        meta["verification_errors"] = verification_errors
        meta["event_seeds"] = verification_seeds
        meta["event_groups"] = len(event_groups)
        meta["official_pages_verified"] = official_verified
        meta["official_pages_failed"] = official_failed
        meta["resolved_search_redirects"] = redirect_resolved
        meta["unresolved_search_redirects"] = redirect_failed
        meta["douyin_export_files"] = [path.name for path in export_paths]
        pack["meta"] = meta
        pack["artifacts"] = {
            "report": str(report_paths[0]) if report_paths else None,
            "reports": [str(path) for path in report_paths],
            "evidence": str(evidence_path),
            "markdown": str(markdown_path),
        }
        pack["logs"] = {
            "collector": "\n".join(collector_logs)[-8000:],
            "distiller": distiller_log[-2000:],
        }
        evidence_path.write_text(
            json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return pack


hotspot_collector_service = HotspotCollectorService()
