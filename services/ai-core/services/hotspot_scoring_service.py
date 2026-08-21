from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from app.schemas.editorial import CandidateScores, EvidenceItem


OFFICIAL_HOST_SUFFIXES = (
    "openai.com",
    "anthropic.com",
    "ai.google",
    "deepmind.google",
    "blog.google",
    "microsoft.com",
    "github.com",
    "arxiv.org",
    "huggingface.co",
    "meta.com",
    "about.fb.com",
    "nvidia.com",
    "baidu.com",
    "alibabacloud.com",
    "alibaba.com",
    "bytedance.com",
    "volcengine.com",
    "tencent.com",
    "zhipuai.cn",
    "moonshot.cn",
    "minimax.io",
    "deepseek.com",
    "mistral.ai",
    "cohere.com",
    "stability.ai",
    "x.ai",
    "harvey.ai",
    "decart.ai",
    "perplexity.ai",
)

AI_INDUSTRY_TERMS = (
    "人工智能",
    "大模型",
    "生成式",
    "智能体",
    "多模态",
    "机器学习",
    "深度学习",
    "模型推理",
    "算力",
    "ai芯片",
    "开源模型",
    "github release",
    "arxiv",
    "openai",
    "anthropic",
    "claude",
    "chatgpt",
    "gpt-",
    "gemini",
    "deepseek",
    "qwen",
    "通义千问",
    "文心一言",
    "豆包",
    "kimi",
    "智谱",
    "minimax",
    "hugging face",
    "huggingface",
)

AI_EVENT_ACTIONS = (
    "发布",
    "推出",
    "上线",
    "更新",
    "升级",
    "开源",
    "宣布",
    "开放",
    "融资",
    "收购",
    "合作",
    "投资",
    "获批",
    "出台",
    "通过",
    "监管",
    "突破",
    "提出",
    "发表",
    "release",
    "launch",
    "update",
    "upgrade",
    "open source",
    "announce",
    "funding",
    "acquire",
    "introduce",
)

AI_TREND_ACTIONS = (
    "热议",
    "爆火",
    "走红",
    "刷屏",
    "实测",
    "体验",
    "讨论",
    "争议",
    "教程",
    "玩法",
)

GENERIC_SOURCE_NAMES = {
    "",
    "抖音",
    "小红书",
    "微博",
    "哔哩哔哩",
    "bilibili",
    "知乎",
    "微信公众号",
    "今日头条",
    "百度",
}

AI_NOISE_TERMS = (
    "ai美女",
    "ai热舞",
    "ai漫剧",
    "ai短剧",
    "ai换脸",
    "ai写真",
    "全民制作人",
    "specialforaaiff",
    "扫码领",
    "咨询领",
    "就业班",
    "训练营",
    "课程报名",
    "加微信",
    "私信领取",
    "项目接单",
    "官方课",
    "一对一培训",
    "1对1",
)

GENERIC_TOPIC_TERMS = {
    "科技数码": ("科技", "数码", "手机", "电脑", "芯片", "软件", "硬件", "互联网"),
    "商业财经": ("商业", "财经", "公司", "融资", "收购", "财报", "市场", "消费"),
    "消费生活": ("消费", "生活", "品牌", "零售", "餐饮", "旅游", "家居", "汽车"),
    "职场教育": ("职场", "教育", "招聘", "就业", "学校", "考试", "课程", "办公"),
    "社会民生": ("社会", "民生", "政策", "公共", "交通", "医疗", "住房", "养老"),
}

GENERIC_OVERVIEW_TOPICS = {"热点", "全网热点", "今日热点", "热门资讯", "新闻热点"}


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def is_official_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if host.endswith("baidu.com") and parts.path.rstrip("/") in {"/link", "/s"}:
        return False
    if host == "cloud.tencent.com" and parts.path.startswith("/developer/article/"):
        return False
    if host == "cloud.baidu.com" and parts.path.startswith("/article/"):
        return False
    return any(host == suffix or host.endswith("." + suffix) for suffix in OFFICIAL_HOST_SUFFIXES)


def topic_tokens(text: str) -> set[str]:
    lowered = text.casefold()
    ascii_tokens = set(re.findall(r"[a-z0-9][a-z0-9._+-]{1,}", lowered))
    cjk_runs = re.findall(r"[\u3400-\u9fff]+", lowered)
    cjk_tokens: set[str] = set()
    for run in cjk_runs:
        if len(run) <= 4:
            cjk_tokens.add(run)
        else:
            cjk_tokens.update(run[index : index + 2] for index in range(len(run) - 1))
    return ascii_tokens | cjk_tokens


def topic_similarity(left: str, right: str) -> float:
    a, b = topic_tokens(left), topic_tokens(right)
    if not a or not b:
        return 0.0
    # Containment is intentional here: a later headline often adds audience or
    # angle words around the same underlying event. Jaccard alone undercounts
    # that case and would allow a near-identical topic through the 14-day gate.
    return len(a & b) / min(len(a), len(b))


def topic_fingerprint(topic: str) -> str:
    canonical = "|".join(sorted(topic_tokens(topic)))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def source_identity(item: EvidenceItem) -> str | None:
    """Return an independent public source identity without inventing authors."""
    source_name = (item.source_name or "").strip().casefold()
    if source_name not in GENERIC_SOURCE_NAMES:
        return f"{item.platform}:author:{source_name}"
    try:
        parts = urlsplit(item.url)
    except ValueError:
        return None
    path = parts.path.rstrip("/")
    if item.platform == "douyin" and path.startswith("/user/"):
        return f"douyin:account:{path.split('/')[-1]}"
    if item.is_official:
        return f"official:{parts.hostname or ''}"
    return None


def douyin_trend_consensus(
    evidence: list[EvidenceItem], *, min_items: int = 3
) -> bool:
    douyin_items = [item for item in evidence if item.platform == "douyin"]
    identities = {
        identity for item in douyin_items if (identity := source_identity(item))
    }
    return len(douyin_items) >= min_items and len(identities) >= 2


def public_index_consensus(
    evidence: list[EvidenceItem], *, min_items: int = 3
) -> bool:
    """Allow a labelled observation draft from several independent index leads.

    This is intentionally weaker than fact verification: it only opens the
    observation-writing lane and never marks an event as officially verified.
    """
    index_items = [item for item in evidence if item.data_level == "index"]
    identities = {
        identity for item in index_items if (identity := source_identity(item))
    }
    return len(index_items) >= min_items and len(identities) >= 2


class HotspotScoringService:
    @staticmethod
    def is_ai_industry_event(item: EvidenceItem) -> tuple[bool, str | None]:
        text = f"{item.title} {item.excerpt}".casefold()
        if any(term in text for term in AI_NOISE_TERMS):
            return False, "泛娱乐或课程广告"
        has_ai_token = bool(re.search(r"(?<![a-z0-9])ai(?![a-z0-9])", text))
        if not has_ai_token and not any(term in text for term in AI_INDUSTRY_TERMS):
            return False, "缺少AI行业主体"
        if not any(action in text for action in (*AI_EVENT_ACTIONS, *AI_TREND_ACTIONS)):
            return False, "缺少发布、更新、融资、论文、政策或平台热议等事件动作"
        return True, None

    @classmethod
    def is_topic_event(
        cls, item: EvidenceItem, requested_topic: str
    ) -> tuple[bool, str | None]:
        """Apply the strict AI gate only to AI runs; support arbitrary topics."""
        normalized = "".join(requested_topic.casefold().split())
        if (
            normalized in {"ai", "ai热点", "ai行业热点", "人工智能", "人工智能热点"}
            or "人工智能" in normalized
            or re.search(r"(^|[^a-z0-9])ai([^a-z0-9]|$)", requested_topic.casefold())
        ):
            return cls.is_ai_industry_event(item)

        text = f"{item.title} {item.excerpt}".casefold()
        if any(term in text for term in AI_NOISE_TERMS):
            return False, "广告、课程推广或低质量娱乐内容"
        has_event = any(action in text for action in (*AI_EVENT_ACTIONS, *AI_TREND_ACTIONS))
        if not has_event:
            return False, "缺少发布、更新、政策、讨论或热议等事件动作"
        if normalized in GENERIC_OVERVIEW_TOPICS:
            return True, None

        expanded = list(GENERIC_TOPIC_TERMS.get(normalized, ()))
        cleaned = re.sub(r"热点|行业|资讯|新闻|方向|领域", " ", requested_topic.casefold())
        expanded.extend(token for token in re.split(r"[\s,，、/]+", cleaned) if len(token) >= 2)
        if expanded and not any(term in text for term in expanded):
            return False, "内容与本轮采集主题相关度不足"
        return True, None

    @staticmethod
    def normalize_evidence(raw: dict[str, object]) -> EvidenceItem:
        url = str(raw.get("url") or "").strip()
        data_level = str(raw.get("data_level") or "unknown").strip().lower()
        if data_level not in {"original", "derived", "index", "unknown"}:
            data_level = "unknown"
        metrics = raw.get("metrics") if isinstance(raw.get("metrics"), dict) else {}
        engagement = int(
            sum(
                float(metrics.get(key, 0) or 0) * weight
                for key, weight in {
                    "views": 0.01,
                    "likes": 1,
                    "comments": 2,
                    "shares": 3,
                    "favorites": 2,
                    "coins": 2,
                    "danmaku": 1.5,
                }.items()
            )
        )
        official = is_official_url(url) and data_level in {"original", "derived"}
        if "github.com" in _host(url):
            evidence_type = "github_release"
        elif "arxiv.org" in _host(url):
            evidence_type = "paper"
        elif official:
            evidence_type = "official"
        elif str(raw.get("platform") or "") in {
            "douyin", "xiaohongshu", "bilibili", "weibo", "zhihu", "wechat", "toutiao"
        }:
            evidence_type = "social_discovery"
        else:
            evidence_type = "news"
        return EvidenceItem(
            id=str(raw.get("evidence_id") or raw.get("id") or ""),
            title=str(raw.get("title") or "无标题")[:300],
            url=url,
            platform=str(raw.get("platform") or "unknown"),
            source_name=str(raw.get("author") or "").strip() or None,
            published_at=str(raw.get("published_at") or "").strip() or None,
            excerpt=str(raw.get("body") or raw.get("excerpt") or "")[:1200],
            engagement=max(0, engagement),
            is_official=official,
            evidence_type=evidence_type,
            data_level=data_level,
        )

    @staticmethod
    def fact_confidence(evidence: list[EvidenceItem]) -> float:
        hosts = {_host(item.url) for item in evidence if _host(item.url)}
        source_score = min(40.0, len(hosts) * 20.0)
        official_score = 30.0 if any(item.is_official for item in evidence) else 0.0
        complete_score = min(
            30.0,
            sum(1 for item in evidence if item.url and item.title and item.published_at) * 10.0,
        )
        return round(source_score + official_score + complete_score, 2)

    @staticmethod
    def _freshness(evidence: list[EvidenceItem], now: datetime) -> float:
        ages: list[float] = []
        for item in evidence:
            if not item.published_at:
                continue
            try:
                published = datetime.fromisoformat(item.published_at.replace("Z", "+00:00"))
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
                ages.append(max(0.0, (now - published).total_seconds() / 3600))
            except ValueError:
                continue
        if not ages:
            return 0.0
        age = min(ages)
        if age <= 48:
            return 20.0
        return round(max(0.0, 20.0 * (168.0 - age) / 120.0), 2)

    def score(
        self,
        *,
        topic: str,
        evidence: list[EvidenceItem],
        recent_topics: list[str],
        now: datetime | None = None,
    ) -> CandidateScores:
        current = now or datetime.now(timezone.utc)
        engagement = sum(item.engagement for item in evidence)
        if engagement:
            heat = min(30.0, 6.0 * math.log10(engagement + 1))
        else:
            # Search-index evidence normally has no views/likes. Estimate only
            # a bounded discovery heat signal from lead count and independent
            # public accounts; never fabricate platform metrics.
            identities = {
                identity for item in evidence if (identity := source_identity(item))
            }
            estimate = 7.0 + 4.0 * math.log2(len(evidence) + 1)
            estimate += min(6.0, max(0, len(identities) - 1) * 3.0)
            cap = 22.0 if douyin_trend_consensus(evidence) else 18.0
            heat = min(cap, estimate)
        platforms = {item.platform for item in evidence if item.platform != "unknown"}
        breadth = min(15.0, len(platforms) * 5.0)
        text = f"{topic} {' '.join(item.excerpt for item in evidence)}".casefold()
        audience_terms = ("普通用户", "免费", "手机", "工作", "效率", "应用", "教程", "怎么用")
        practical_terms = ("教程", "步骤", "开源", "下载", "体验", "工具", "功能", "实测", "清单")
        audience = min(15.0, 8.0 + 1.75 * sum(term in text for term in audience_terms))
        practical = min(10.0, 4.0 + 1.5 * sum(term in text for term in practical_terms))
        max_similarity = max((topic_similarity(topic, item) for item in recent_topics), default=0.0)
        novelty = 0.0 if max_similarity >= 0.58 else round(10.0 * (1.0 - max_similarity), 2)
        return CandidateScores(
            heat=round(heat, 2),
            freshness=self._freshness(evidence, current),
            cross_platform=round(breadth, 2),
            audience_fit=round(audience, 2),
            practical_value=round(practical, 2),
            novelty=novelty,
        )

    @staticmethod
    def is_recent_duplicate(topic: str, recent_topics: list[str]) -> bool:
        return any(topic_similarity(topic, item) >= 0.58 for item in recent_topics)


hotspot_scoring_service = HotspotScoringService()
