#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cn-media-content-distiller · 蒸馏器（去重 / 聚类 / 证据化）

用法（与后端 hotspot_collector_service.py 调用约定一致）:
    distill.py report1.json report2.json ... \
        --topic <t> --output <discovery-or-evidence>.json \
        --markdown <out>.md --max-items 300 --cluster-threshold 0.25

输入: 多个采集器产出的 report.json（按平台分桶：douyin/baidu/wechat/...）
输出:
    - --output 指向的 JSON：{topic, meta, evidence[], clusters[]}
      （后端读取 evidence 做评分、验证种子、事件分组）
    - --markdown 指向的可读证据包（可选，第二次调用才传）

相对旧版的关键改进:
    1. 双重垃圾过滤（导航页/广告/SEO 拼接/无效跳转残留）；
    2. URL 规范化去重（去掉 utm/spm 等追踪参数，按规范化 URL 合并）；
    3. 跨平台聚类（标题 token 包容度相似度 >= 阈值归并）；
    4. 日志写入 stderr（旧版 distill 日志为空，后端 evidence-pack.logs.distiller 拿不到）；
    5. 严格保持后端 normalize_evidence 期望的字段契约。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

PLATFORM_LABELS = {
    "douyin": "抖音", "baidu": "百度", "wechat": "微信公众号", "weibo": "微博",
    "zhihu": "知乎", "bilibili": "哔哩哔哩", "toutiao": "今日头条", "xiaohongshu": "小红书",
}

JUNK_TITLE_TERMS = (
    "企业推广", "关于搜狗", "反馈", "登录", "注册", "首页", "帮助中心",
    "隐私政策", "关于我们", "联系我们", "免责声明", "版权所有", "官方网站",
    "app下载", "下载客户端", "下载app", "sitemap", "robots",
)
SEO_SUFFIX = (
    "_新浪", "_腾讯", "_网易", "_搜狐", "_凤凰", "_百度", "_新华", "_人民", "_央视",
    "_中财网", "_证券时报", "_澎湃",
)

# 仍属"未还原干净的搜索引擎跳转"的域名/路径，直接丢弃
BAD_URL_HINTS = ("baidu.com/link", "sogou.com/link", "/link?url=")


def log(msg: str) -> None:
    sys.stderr.write(f"[distiller] {msg}\n")
    sys.stderr.flush()


def is_junk(title: str, url: str) -> bool:
    t = title.strip()
    if any(k in t for k in JUNK_TITLE_TERMS):
        return True
    if re.search(r"\bhtml\b|\.aspx|\.shtml|%[0-9a-fA-F]{2}", t):
        return True
    if any(suf in t for suf in SEO_SUFFIX):
        return True
    parsed = urlsplit(url)
    if parsed.path.rstrip("/") in ("", "/index.html", "/index.php", "/index") and not parsed.query:
        return True
    return False


def normalize_url(u: str) -> str:
    try:
        p = urlsplit(u)
    except ValueError:
        return ""
    if p.scheme not in ("http", "https"):
        return ""
    host = p.netloc.lower()
    path = p.path.rstrip("/")
    # 去掉常见追踪参数
    q = re.sub(r"(?<=[?&])(utm_[^=&]*|spm[^=&]*|from[^=&]*|isFrom[^=&]*|baijiahao|wfr)=[^&]*&?", "", p.query)
    q = q.rstrip("&")
    return f"{host}{path}?{q}" if q else f"{host}{path}"


def topic_tokens(text: str) -> set:
    lowered = text.casefold()
    ascii_tokens = set(re.findall(r"[a-z0-9][a-z0-9._+-]{1,}", lowered))
    cjk_runs = re.findall(r"[一-鿿]+", lowered)
    cjk: set[str] = set()
    for run in cjk_runs:
        if len(run) <= 4:
            cjk.add(run)
        else:
            cjk.update(run[i:i + 2] for i in range(len(run) - 1))
    return ascii_tokens | cjk


def topic_similarity(left: str, right: str) -> float:
    a, b = topic_tokens(left), topic_tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _first(item: dict, *keys: str):
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return value
    return None


def _published_at(item: dict) -> str:
    value = _first(item, "date", "published_at", "publish_time", "create_time")
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)) or str(value).isdigit():
        number = float(value)
        if number > 10_000_000_000:
            number /= 1000
        try:
            return datetime.fromtimestamp(number, tz=timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            return ""
    return str(value).strip()


def _metrics(item: dict) -> dict:
    existing = item.get("metrics") if isinstance(item.get("metrics"), dict) else {}
    aliases = {
        "views": ("views", "play_count", "view_count"),
        "likes": ("likes", "digg_count", "like_count"),
        "comments": ("comments", "comment_count"),
        "shares": ("shares", "share_count"),
        "favorites": ("favorites", "collect_count"),
    }
    output = dict(existing)
    for target, keys in aliases.items():
        if target in output:
            continue
        value = _first(item, *keys)
        if value not in (None, ""):
            try:
                output[target] = float(value)
            except (TypeError, ValueError):
                continue
    return output


def to_evidence(item: dict, platform: str, idx: int) -> dict:
    url = str(_first(item, "url", "share_url", "aweme_url", "link") or "").strip()
    title = str(_first(item, "title", "desc", "content", "text") or "无标题").strip()[:300]
    snippet = str(_first(item, "snippet", "body", "desc", "content", "text") or "").strip()[:1200]
    author = _first(item, "source_name", "author", "nickname", "account_name")
    return {
        # Reports are produced once per query, so their local ids repeat. Use a
        # pack-wide id and retain the source id separately for traceability.
        "evidence_id": f"{platform[:2].upper()}{idx:05d}",
        "source_record_id": str(_first(item, "id", "aweme_id", "item_id") or ""),
        "url": url,
        "title": title,
        "platform": str(item.get("platform") or platform),
        "author": str(author or "").strip(),
        "published_at": _published_at(item),
        "body": snippet,
        "excerpt": snippet,
        "metrics": _metrics(item),
        "data_level": str(item.get("data_level") or "index").strip().lower(),
        "relevance": float(item.get("relevance") or 0),
        "score": int(item.get("score") or 0),
    }


def _flat_rows(payload) -> list[dict]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("items", "records", "data", "list"):
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
    return []


def read_input(path_text: str) -> tuple[list[tuple[str, dict]], list[str]]:
    path = Path(path_text)
    if not path.is_file():
        return [], [f"文件不存在: {path}"]
    if path.stat().st_size > 20 * 1024 * 1024:
        return [], [f"文件超过20MB，已跳过: {path.name}"]
    suffix = path.suffix.casefold()
    try:
        if suffix in {".csv", ".tsv"}:
            delimiter = "\t" if suffix == ".tsv" else ","
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle, delimiter=delimiter))
            return [(str(row.get("platform") or "douyin"), row) for row in rows], []
        if suffix in {".jsonl", ".ndjson"}:
            rows = [
                json.loads(line)
                for line in path.read_text(encoding="utf-8-sig").splitlines()
                if line.strip()
            ]
            return [
                (str(row.get("platform") or "douyin"), row)
                for row in rows
                if isinstance(row, dict)
            ], []
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, csv.Error, json.JSONDecodeError) as exc:
        return [], [f"无法读取 {path.name}: {exc}"]

    flat = _flat_rows(payload)
    if flat:
        return [
            (str(row.get("platform") or "douyin"), row)
            for row in flat
        ], []
    if not isinstance(payload, dict):
        return [], [f"不支持的数据结构: {path.name}"]
    rows: list[tuple[str, dict]] = []
    warnings: list[str] = []
    ignored = {"topic", "range", "generated_at", "mode", "context_snippet_md", "total_collected"}
    for platform, items in payload.items():
        if platform.endswith("_error"):
            warnings.append(f"{path.name} · {platform[:-6]}: {items}")
            continue
        if platform in ignored or not isinstance(items, list):
            continue
        rows.extend((platform, item) for item in items if isinstance(item, dict))
    return rows, warnings


def cluster(evidence: list[dict], threshold: float) -> list[dict]:
    """贪心跨平台聚类：与已有簇中任意成员相似度 >= 阈值则并入。"""
    clusters: list[dict] = []
    for ev in evidence:
        placed = False
        for cl in clusters:
            if any(topic_similarity(ev["title"], member["title"]) >= threshold
                   for member in cl["members"]):
                cl["members"].append(ev)
                placed = True
                break
        if not placed:
            clusters.append({"members": [ev]})
    out: list[dict] = []
    for i, cl in enumerate(clusters, start=1):
        members = cl["members"]
        rep = max(members, key=lambda m: len(m["title"]))
        out.append({
            "cluster_id": f"C{i:03d}",
            "representative_title": rep["title"],
            "evidence_ids": [m["evidence_id"] for m in members],
            "platforms": sorted({m["platform"] for m in members}),
            "group_type": "topic",
        })
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="热点蒸馏器")
    parser.add_argument("reports", nargs="+")
    parser.add_argument("--topic", default="")
    parser.add_argument("--output", required=True)
    parser.add_argument("--markdown", default=None)
    parser.add_argument("--max-items", type=int, default=300)
    parser.add_argument("--cluster-threshold", type=float, default=0.25)
    args = parser.parse_args()

    raw_items: list[tuple[str, dict]] = []
    platform_raw_count: dict[str, int] = {}
    input_warnings: list[str] = []
    for path in args.reports:
        rows, warnings = read_input(path)
        input_warnings.extend(warnings)
        for platform, item in rows:
            platform_raw_count[platform] = platform_raw_count.get(platform, 0) + 1
            raw_items.append((platform, item))

    log(f"读取原始记录 {len(raw_items)} 条，平台分布: {platform_raw_count}")

    # 1) 归一化 + 双重垃圾过滤 + 无效 URL 过滤
    normalized: list[dict] = []
    filtered_junk = 0
    filtered_badurl = 0
    for idx, (platform, it) in enumerate(raw_items, start=1):
        url = str(it.get("url") or "").strip()
        title = str(it.get("title") or "").strip()
        if not url or any(h in url for h in BAD_URL_HINTS):
            filtered_badurl += 1
            continue
        if is_junk(title, url):
            filtered_junk += 1
            continue
        normalized.append(to_evidence(it, platform, idx))
    log(f"过滤: 垃圾 {filtered_junk} 条, 无效URL {filtered_badurl} 条; 剩余 {len(normalized)} 条")

    # 2) URL 规范化去重（保留首次出现）
    seen: set[str] = set()
    deduped: list[dict] = []
    dup = 0
    for ev in normalized:
        key = normalize_url(ev["url"])
        if not key or key in seen:
            dup += 1
            continue
        seen.add(key)
        deduped.append(ev)
    log(f"去重: 合并 {dup} 条; 剩余 {len(deduped)} 条")

    # 3) 按分数排序 + 截断
    deduped.sort(key=lambda e: e["score"], reverse=True)
    if len(deduped) > args.max_items:
        log(f"截断至 max-items={args.max_items}")
        deduped = deduped[: args.max_items]

    # 4) 跨平台聚类
    clusters = cluster(deduped, args.cluster_threshold)
    log(f"聚类: 形成 {len(clusters)} 个簇")

    pack = {
        "topic": args.topic,
        "meta": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_platforms": platform_raw_count,
            "platform_counts": platform_raw_count,
            "total_raw": len(raw_items),
            "filtered_junk": filtered_junk,
            "filtered_bad_url": filtered_badurl,
            "dedup_removed": dup,
            "clusters_count": len(clusters),
            "evidence_count": len(deduped),
            "unique_records": len(deduped),
            "warnings": input_warnings,
        },
        "evidence": deduped,
        "clusters": clusters,
    }

    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(pack, fh, ensure_ascii=False, indent=2)
    log(f"已写出 {args.output}（evidence {len(deduped)} 条）")

    if args.markdown:
        write_markdown(args.markdown, args.topic, pack)
        log(f"已写出 {args.markdown}")

    return 0


def write_markdown(path: str, topic: str, pack: dict) -> None:
    meta = pack.get("meta", {})
    lines = [
        f"# 内容蒸馏证据包：{topic or '(未指定主题)'}",
        "",
        f"- 生成时间：{meta.get('generated_at', '')}",
        f"- 原始记录：{meta.get('total_raw', 0)}",
        f"- 过滤(垃圾/无效URL)：{meta.get('filtered_junk', 0)}/{meta.get('filtered_bad_url', 0)}",
        f"- 去重后：{meta.get('evidence_count', 0)}",
        f"- 聚类数：{meta.get('clusters_count', 0)}",
        f"- 平台：{meta.get('source_platforms', {})}",
        "",
    ]
    junk_warn = []
    if meta.get("filtered_junk") or meta.get("filtered_bad_url"):
        junk_warn.append(f"- 已过滤垃圾 {meta.get('filtered_junk',0)} 条、无效URL {meta.get('filtered_bad_url',0)} 条")
    if junk_warn:
        lines.append("## 警告")
        lines.extend(junk_warn)
        lines.append("")
    lines.append("## 证据卡")
    for i, ev in enumerate(pack.get("evidence", []), start=1):
        lines.append(f"### E{i:04d} · {PLATFORM_LABELS.get(ev['platform'], ev['platform'])} · 优先级 {ev['score']}")
        lines.append(f"- 标题：{ev['title']}")
        lines.append(f"- 作者：{ev.get('author') or '未知'}")
        lines.append(f"- 日期：{ev.get('published_at') or '未知'}")
        lines.append(f"- 数据级别：{ev.get('data_level')}")
        lines.append(f"- 来源：{ev['url']}")
        body = ev.get("body") or ""
        if body:
            lines.append(f"- 证据摘要：{body[:300]}")
        lines.append("")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
