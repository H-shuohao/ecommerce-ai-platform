#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cn-media-content-distiller · 热点采集器（抖音重点·全网聚合版）

用法（与后端 hotspot_collector_service.py 调用约定一致）:
    last30days.py <query> --days 7 --deep --refresh \
        --search douyin,baidu,wechat,weibo,zhihu,bilibili,toutiao,xiaohongshu \
        --output-dir <dir> --emit json

自测（不联网，验证解析/过滤/日期逻辑）:
    last30days.py --self-test

设计要点（针对旧版 skill 的"差"做"优"）:
  1. 抖音为重点平台（加权而非排他）：仅通过搜索引擎 `site:douyin.com` 公开聚合
     拿到真实抖音链接；绝不直爬抖音官方页面、不接任何付费/授权 API。
     （抖音官方无免费"全网热点榜"接口，且无授权抓取站内内容违反平台规则——
      所以热点日报的正确路线是 WebSearch / 搜索引擎公开聚合，而非接官方 API。）
  2. 多搜索引擎兜底：百度 -> Bing -> 搜狗，任一被风控自动切换，避免单点失效；
  3. 修复旧版三大毛病：snippet 全空 -> 解析摘要；date 全 null -> 解析发布日期；
     导航页/广告/SEO 拼接垃圾 -> 严格过滤；
  4. 搜索引擎跳转链接在采集端还原为真实 URL，后端无需再补；
  5. 零第三方依赖（仅标准库），可被独立 Python 解释器直接调用。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import html as html_lib
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree import ElementTree

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

HTTP_TIMEOUT = 12

PLATFORM_LABELS = {
    "douyin": "抖音",
    "baidu": "百度",
    "wechat": "微信公众号",
    "weibo": "微博",
    "zhihu": "知乎",
    "bilibili": "哔哩哔哩",
    "toutiao": "今日头条",
    "xiaohongshu": "小红书",
}

SITE_DOMAINS = {
    "wechat": "mp.weixin.qq.com",
    "weibo": "weibo.com",
    "zhihu": "zhihu.com",
    "bilibili": "bilibili.com",
    "toutiao": "toutiao.com",
    "xiaohongshu": "xiaohongshu.com",
    "douyin": "douyin.com",
}

# HTML search pages are useful when available, but are frequently protected by
# captchas. RSS providers are deliberately part of the normal fallback chain so
# one search-engine challenge cannot turn an entire editorial run into 0/0.
SEARCH_ENGINES = ["baidu", "bing", "google_news_rss", "bing_rss", "sogou"]

# 导航页 / 广告 / 站点自身页 关键词（命中即丢弃）
JUNK_TITLE_TERMS = (
    "企业推广", "关于搜狗", "反馈", "登录", "注册", "首页", "帮助中心",
    "隐私政策", "关于我们", "联系我们", "免责声明", "版权所有", "官方网站",
    "app下载", "下载客户端", "下载app", "sitemap", "robots",
)
# SEO 拼接后缀（标题形如 "xxx_新浪新闻"）
SEO_SUFFIX = (
    "_新浪", "_腾讯", "_网易", "_搜狐", "_凤凰", "_百度", "_新华", "_人民", "_央视",
    "_中财网", "_证券时报", "_澎湃",
)


def log(msg: str) -> None:
    sys.stderr.write(f"[collector] {msg}\n")
    sys.stderr.flush()


def http_get(url: str, *, timeout: int = HTTP_TIMEOUT) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(2_000_000)
    except Exception as exc:  # noqa: BLE001
        log(f"http 失败 {url[:80]!r}: {type(exc).__name__}")
        return None


def resolve_redirect(url: str) -> str | None:
    """HEAD 拿 Location，还原搜索引擎跳转；仍指向同域则放弃。"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            location = resp.headers.get("Location")
    except Exception:  # noqa: BLE001
        return None
    if not location:
        return None
    if location.startswith("/"):
        location = urlsplit(url).scheme + "://" + urlsplit(url).netloc + location
    if urlsplit(location).netloc == urlsplit(url).netloc:
        return None
    return location


_DATE_PATTERNS = (
    r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})日?",
    r"(\d{1,2})天前",
    r"(\d{1,2})小时前",
    r"(\d{1,2})分钟前",
)


def parse_date(text: str | None) -> tuple[str | None, str]:
    if not text:
        return None, "none"
    now = datetime.now(timezone.utc)
    m = re.search(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})", text)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        try:
            return datetime(y, mo, d, tzinfo=timezone.utc).date().isoformat(), "high"
        except ValueError:
            return None, "none"
    m = re.search(r"(\d{1,2})天前", text)
    if m:
        return (now - timedelta(days=int(m.group(1)))).date().isoformat(), "medium"
    m = re.search(r"(\d{1,2})小时前", text)
    if m:
        return (now - timedelta(hours=int(m.group(1)))).date().isoformat(), "medium"
    m = re.search(r"(\d{1,2})分钟前", text)
    if m:
        return now.date().isoformat(), "medium"
    return None, "none"


def clean_text(raw: str) -> str:
    raw = html_lib.unescape(raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def is_junk(title: str, url: str) -> bool:
    t = title.strip()
    if any(k in t for k in JUNK_TITLE_TERMS):
        return True
    if re.search(r"\bhtml\b|\.aspx|\.shtml|%[0-9a-fA-F]{2}", t):
        return True
    if any(t.endswith(suf) or suf in t for suf in SEO_SUFFIX):
        return True
    parsed = urlsplit(url)
    if parsed.path.rstrip("/") in ("", "/index.html", "/index.php", "/index") and not parsed.query:
        return True
    return False


def matches_platform_url(platform: str, url: str) -> bool:
    """Keep site-search results on the platform that was actually requested."""
    expected = SITE_DOMAINS.get(platform)
    if not expected:
        return True
    try:
        host = (urlsplit(url).hostname or "").casefold()
    except ValueError:
        return False
    return host == expected or host.endswith("." + expected)


def infer_source_name(platform: str, title: str) -> str:
    """Recover a public account name when the search title exposes one."""
    if platform == "douyin":
        cleaned = re.sub(r"\s*[-–—]\s*抖音\s*$", "", title).strip()
        match = re.match(r"^(.{2,60}?)的抖音$", cleaned)
        if match:
            candidate = match.group(1).strip(" ·|｜-_—")
            if candidate and candidate not in {"抖音", "官方"}:
                return candidate
    return PLATFORM_LABELS.get(platform, platform)


def within_window(date_value: str | None, *, from_date, to_date) -> bool:
    """Reject known out-of-window dates; keep unknown dates as C-level leads."""
    if not date_value:
        return True
    try:
        parsed = datetime.fromisoformat(date_value).date()
    except ValueError:
        return True
    return from_date <= parsed <= to_date


def extract_tag(seg: str, tag: str) -> str | None:
    m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", seg, re.S | re.I)
    return clean_text(m.group(1)) if m else None


def extract_abstract(seg: str) -> str:
    for cls in ("c-abstract", "content-right", "c-span", "text-layout"):
        m = re.search(rf'class="[^"]*{cls}[^"]*"[^>]*>(.*?)</(?:div|span)>', seg, re.S)
        if m:
            text = clean_text(m.group(1))
            if text:
                return text
    return ""


def extract_date_seg(seg: str) -> tuple[str | None, str]:
    for pat in _DATE_PATTERNS:
        m = re.search(pat, seg)
        if m:
            return parse_date(m.group(0))
    return None, "none"


def _build_result(seen: set, url: str, seg: str, platform: str) -> dict | None:
    if not url or url in seen:
        return None
    if not matches_platform_url(platform, url):
        return None
    title = extract_tag(seg, "h3") or extract_tag(seg, "h2") or ""
    if not title or len(title) < 4:
        return None
    if is_junk(title, url):
        return None
    snippet = extract_abstract(seg)
    date, conf = extract_date_seg(seg)
    seen.add(url)
    return {
        "title": title[:300],
        "snippet": snippet[:600],
        "url": url,
        "date": date,
        "date_confidence": conf,
    }


def parse_baidu_results(html_text: str, platform: str) -> list[dict]:
    results: list[dict] = []
    seen: set[str] = set()
    segments = list(re.finditer(r'mu="(https?://[^"]+)"', html_text))
    if segments:
        for m in segments:
            url = html_lib.unescape(m.group(1))
            seg = html_text[m.start(): m.start() + 5000]
            r = _build_result(seen, url, seg, platform)
            if r:
                results.append(r)
    else:
        links = re.findall(r'href="(/link\?url=[^"]+)"', html_text)
        resolved = [None] * len(links)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(resolve_redirect, "https://www.baidu.com" + l): i for i, l in enumerate(links)}
            for fut in concurrent.futures.as_completed(futs):
                try:
                    resolved[futs[fut]] = fut.result()
                except Exception:  # noqa: BLE001
                    resolved[futs[fut]] = None
        for i, link in enumerate(links):
            url = resolved[i]
            if not url:
                continue
            pos = html_text.find(link)
            seg = html_text[pos: pos + 5000] if pos >= 0 else ""
            r = _build_result(seen, url, seg, platform)
            if r:
                results.append(r)
    return results


def parse_bing_results(html_text: str, platform: str) -> list[dict]:
    results: list[dict] = []
    seen: set[str] = set()
    for block in re.findall(r'<li class="b_algo"[^>]*>.*?</li>', html_text, re.S):
        m = re.search(r'<h2>\s*<a[^>]+href="(https?://[^"]+)"', block)
        if not m:
            continue
        url = html_lib.unescape(m.group(1))
        seg = block
        r = _build_result(seen, url, seg, platform)
        if r:
            results.append(r)
    return results


def parse_sogou_results(html_text: str, platform: str) -> list[dict]:
    results: list[dict] = []
    seen: set[str] = set()
    # 搜狗外链常经 /link 跳转；优先抓真实外链，跳转链接尝试还原
    for m in re.finditer(r'<a[^>]+href="(https?://(?![^"]*sogou\.com)[^"]+)"', html_text):
        url = html_lib.unescape(m.group(1))
        pos = m.start()
        seg = html_text[pos: pos + 5000]
        r = _build_result(seen, url, seg, platform)
        if r:
            results.append(r)
    return results


def parse_rss_results(xml_text: str, platform: str) -> list[dict]:
    """Parse RSS discovery leads without upgrading them beyond index level."""
    results: list[dict] = []
    seen: set[str] = set()
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        return results
    for node in root.findall(".//item"):
        title = clean_text(node.findtext("title") or "")
        url = clean_text(node.findtext("link") or "")
        if not title or not url or url in seen:
            continue
        if not matches_platform_url(platform, url) or is_junk(title, url):
            continue
        description = clean_text(node.findtext("description") or "")
        published_at = node.findtext("pubDate") or ""
        date = None
        confidence = "none"
        if published_at:
            try:
                parsed = parsedate_to_datetime(published_at)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                date, confidence = parsed.astimezone(timezone.utc).date().isoformat(), "high"
            except (TypeError, ValueError, OverflowError):
                date, confidence = parse_date(published_at)
        source = node.find("source")
        source_name = clean_text(source.text or "") if source is not None else ""
        if not source_name:
            source_name = (urlsplit(url).hostname or "").removeprefix("www.")
        seen.add(url)
        results.append(
            {
                "title": title[:300],
                "snippet": description[:600],
                "url": url,
                "date": date,
                "date_confidence": confidence,
                "source_name": source_name[:120],
            }
        )
    return results


_PARSERS = {
    "baidu": parse_baidu_results,
    "bing": parse_bing_results,
    "bing_rss": parse_rss_results,
    "google_news_rss": parse_rss_results,
    "sogou": parse_sogou_results,
}


def detect_block(html_text: str, engine: str) -> bool:
    if engine == "baidu":
        return ("百度安全验证" in html_text) or ("wappass" in html_text)
    if engine == "bing":
        return ("我们检测到" in html_text) or ("unusual traffic" in html_text.lower())
    if engine == "sogou":
        return ("验证码" in html_text) or ("antispider" in html_text.lower())
    return False


def fetch_engine(engine: str, query: str, platform: str) -> tuple[list[dict], str | None]:
    site = SITE_DOMAINS.get(platform)
    q = f"site:{site} {query}" if site else query
    if engine == "baidu":
        url = "https://www.baidu.com/s?wd=" + urllib.parse.quote(q) + "&rn=20"
    elif engine == "bing":
        url = "https://www.bing.com/search?q=" + urllib.parse.quote(q) + "&count=20"
    elif engine == "bing_rss":
        url = "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote(q)
    elif engine == "google_news_rss":
        # Google News RSS is a general-news fallback. Site-specific buckets keep
        # their domain gate and therefore do not accept Google redirect URLs.
        if platform != "baidu":
            return [], None
        url = (
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote(query)
            + "&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
        )
    else:
        url = "https://www.sogou.com/web?query=" + urllib.parse.quote(q)
    raw = http_get(url)
    if not raw:
        return [], "请求失败"
    try:
        text = raw.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return [], "解码失败"
    if detect_block(text, engine):
        return [], f"{engine} 触发安全验证"
    items = _PARSERS[engine](text, platform)
    return items, None


def fetch_search(query: str, platform: str) -> tuple[list[dict], list[str]]:
    """按顺序尝试多搜索引擎，第一个成功即采用。"""
    items: list[dict] = []
    errors: list[str] = []
    for engine in SEARCH_ENGINES:
        try:
            got, err = fetch_engine(engine, query, platform)
        except Exception as exc:  # noqa: BLE001
            got, err = [], f"{type(exc).__name__}: {exc}"
        if got:
            log(f"  [{platform}] 使用引擎 {engine} 采到 {len(got)} 条")
            items = got
            break
        if err:
            errors.append(f"{engine}: {err}")
    return items, errors


def collect_platform(platform: str, query: str) -> tuple[list[dict], list[str]]:
    # 所有平台统一走搜索引擎公开聚合（WebSearch 路线）：
    # 抖音仅通过 site:douyin.com 加权，绝不直爬官方页面、不接付费/授权 API。
    return fetch_search(query, platform)


def to_result(platform: str, idx: int, item: dict, query: str) -> dict:
    title = item.get("title", "").strip()
    url = item.get("url", "").strip()
    date, conf = item.get("date"), item.get("date_confidence", "none")
    snippet = item.get("snippet", "").strip()
    relevance = 0.85 if query and query[:2] in title else 0.6
    fresh_bonus = 20 if date and conf in ("high", "medium") else 0
    # 抖音为重点平台：轻微加权体现"重点放在抖音"，但不排他（仍为全网聚合）
    platform_bonus = 5 if platform == "douyin" else 0
    score = min(100, int(40 + 40 * relevance) + fresh_bonus + platform_bonus)
    return {
        "id": f"{platform[:2].upper()}{idx:03d}",
        "title": title,
        "snippet": snippet,
        "url": url,
        "source_name": item.get("source_name") or infer_source_name(platform, title),
        "date": date,
        "date_confidence": conf,
        "relevance": round(relevance, 2),
        "score": score,
        "data_level": "index",
        "platform": platform,
    }


def reorder_platforms(platforms: list[str]) -> list[str]:
    # 抖音作为重点平台优先采集；其余平台全部保留，保证"全网聚合"不丢覆盖
    return [p for p in platforms if p == "douyin"] + [p for p in platforms if p != "douyin"]


def self_test() -> int:
    """内置 fixture 验证解析/过滤/日期逻辑（不联网）。"""
    baidu_fixture = """
    <div class="c-container" mu="https://www.douyin.com/video/abc123/">
      <h3><a>2026年AI大模型最新进展 抖音热点解读</a></h3>
      <div class="c-abstract">这是关于AI大模型的热点内容摘要，包含技术细节。</div>
      <span>2026-08-15</span>
    </div>
    <div class="c-container" mu="http://fuwu.sogou.com/">
      <h3><a>企业推广</a></h3>
      <div class="c-abstract">导航页面</div>
    </div>
    <div class="c-container" mu="https://k.sina.com.cn/article_xxx.html">
      <h3><a>今日实时人工智能热点速递|AI|Meta|html|美国|模型_新浪新闻</a></h3>
      <div class="c-abstract">SEO拼接垃圾</div>
    </div>
    """
    bing_fixture = """
    <li class="b_algo"><h2><a href="https://v.douyin.com/xyz789/">抖音AI绘画爆火教程</a></h2>
    <p>抖音上AI绘画相关视频近期热度攀升。</p><span>3天前</span></li>
    """
    rss_fixture = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><item>
      <title>OpenAI 发布新模型并开放实测</title>
      <link>https://news.google.com/rss/articles/example</link>
      <description>这是一条 AI 行业新闻索引线索。</description>
      <pubDate>Mon, 17 Aug 2026 10:14:00 GMT</pubDate>
      <source url="https://example.com">科技媒体</source>
    </item></channel></rss>"""
    fails = 0

    dy = parse_baidu_results(baidu_fixture, "douyin")
    # 期望：过滤掉"企业推广"和 SEO 拼接，仅剩 1 条抖音真实链接
    if len(dy) != 1:
        log(f"[SELFTEST] FAIL baidu 过滤: 期望1条, 实际{len(dy)}条"); fails += 1
    elif dy[0]["url"] != "https://www.douyin.com/video/abc123/":
        log(f"[SELFTEST] FAIL baidu url: {dy[0]['url']}"); fails += 1
    elif dy[0]["date"] != "2026-08-15" or dy[0]["date_confidence"] != "high":
        log(f"[SELFTEST] FAIL baidu date: {dy[0]['date']}/{dy[0]['date_confidence']}"); fails += 1
    else:
        log("[SELFTEST] PASS baidu 解析+过滤+日期")

    bg = parse_bing_results(bing_fixture, "douyin")
    if len(bg) != 1 or bg[0]["url"] != "https://v.douyin.com/xyz789/":
        log(f"[SELFTEST] FAIL bing 解析: {bg}"); fails += 1
    else:
        log("[SELFTEST] PASS bing 解析")

    rss = parse_rss_results(rss_fixture, "baidu")
    if len(rss) != 1 or rss[0]["source_name"] != "科技媒体" or rss[0]["date"] != "2026-08-17":
        log(f"[SELFTEST] FAIL rss 解析: {rss}"); fails += 1
    else:
        log("[SELFTEST] PASS rss 解析+来源+日期")

    d_none = parse_date("无日期")
    d_abs = parse_date("2026-08-10")
    d_rel = parse_date("3天前")
    if d_none[0] is not None or d_abs[0] != "2026-08-10" or d_abs[1] != "high" or d_rel[1] != "medium":
        log(f"[SELFTEST] FAIL parse_date: {d_none} {d_abs} {d_rel}"); fails += 1
    else:
        log("[SELFTEST] PASS parse_date")

    if infer_source_name("douyin", "大模型观察员的抖音 - 抖音") != "大模型观察员":
        log("[SELFTEST] FAIL douyin author"); fails += 1
    elif matches_platform_url("douyin", "https://yuanbao.tencent.com/evt/dl"):
        log("[SELFTEST] FAIL douyin offsite url"); fails += 1
    elif not within_window("2026-08-15", from_date=datetime(2026, 8, 10).date(), to_date=datetime(2026, 8, 17).date()):
        log("[SELFTEST] FAIL date window"); fails += 1
    elif within_window("2026-05-08", from_date=datetime(2026, 8, 10).date(), to_date=datetime(2026, 8, 17).date()):
        log("[SELFTEST] FAIL stale date window"); fails += 1
    else:
        log("[SELFTEST] PASS douyin author+domain+window")

    if is_junk("企业推广", "http://fuwu.sogou.com/"):
        log("[SELFTEST] PASS is_junk(导航页)")
    else:
        log("[SELFTEST] FAIL is_junk(导航页)"); fails += 1

    if fails == 0:
        log("[SELFTEST] 全部通过 ✓")
        return 0
    log(f"[SELFTEST] 失败 {fails} 项 ✗")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="热点采集器（抖音重点·全网聚合）")
    parser.add_argument("query", nargs="?")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--deep", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument(
        "--search",
        default="douyin,baidu,wechat,weibo,zhihu,bilibili,toutiao,xiaohongshu",
    )
    parser.add_argument("--output-dir", dest="output_dir", default=".")
    parser.add_argument("--emit", default="json")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--diagnose", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        return self_test()

    if args.diagnose:
        print(json.dumps({
            "ok": True,
            "douyin_mode": "public_search_index",
            "search_engines": SEARCH_ENGINES,
            "direct_douyin_crawl": False,
            "fabricate_metrics": False,
            "supported_export_formats": ["json", "jsonl", "ndjson", "csv", "tsv"],
        }, ensure_ascii=False, indent=2))
        return 0

    if not args.query:
        log("缺少 query 参数")
        return 2

    platforms = reorder_platforms([p.strip() for p in args.search.split(",") if p.strip()])
    today = datetime.now(timezone.utc).date()
    from_date = today - timedelta(days=args.days)

    report: dict = {
        "topic": args.query,
        "range": {"from": from_date.isoformat(), "to": today.isoformat()},
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "deep" if args.deep else "all",
    }

    # Platform buckets are independent. A small bounded pool avoids waiting for
    # eight captcha-prone HTML searches one after another while remaining polite
    # to public RSS/search providers.
    collected: dict[str, tuple[list[dict], list[str]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(platforms))) as executor:
        futures = {
            executor.submit(collect_platform, platform, args.query): platform
            for platform in platforms
        }
        for future in concurrent.futures.as_completed(futures):
            platform = futures[future]
            try:
                collected[platform] = future.result()
            except Exception as exc:  # noqa: BLE001
                collected[platform] = ([], [f"{type(exc).__name__}: {exc}"])

    total = 0
    for platform in platforms:
        log(f"采集平台 {platform} (label={PLATFORM_LABELS.get(platform, platform)})")
        items, errs = collected.get(platform, ([], ["采集任务未返回"]))
        results = [
            to_result(platform, i + 1, it, args.query)
            for i, it in enumerate(items)
            if within_window(it.get("date"), from_date=from_date, to_date=today)
        ]
        report[platform] = results
        for e in errs:
            report[f"{platform}_error"] = e
            log(f"  {platform} 警告: {e}")
        log(f"  {platform} 采集到 {len(results)} 条（过滤后）")
        total += len(results)

    lines = [f"# 上下文: {args.query}（近 {args.days} 天）", "",
             f"*生成时间: {report['generated_at']} | 模式: {report['mode']}*", "",
             "## 主要来源"]
    for platform in platforms:
        for r in report.get(platform, []):
            lines.append(f"- [{PLATFORM_LABELS.get(platform, platform)}] {r['title']}")
    report["context_snippet_md"] = "\n".join(lines)
    report["total_collected"] = total

    if args.output_dir:
        import os

        os.makedirs(args.output_dir, exist_ok=True)
        out_path = os.path.join(args.output_dir, "report.json")
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    log(f"采集完成，共 {total} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
