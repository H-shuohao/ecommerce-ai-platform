# cn-media-content-distiller（抖音重点·全网聚合版）

热点信息采集 + 蒸馏 skill，供 `services/ai-core` 的「热点编辑部」工作流调用
（后端 `hotspot_collector_service.py` 通过子进程调用本目录下的两个脚本）。

## 定位

以 **抖音** 为重点平台、但坚持**全网聚合**的跨平台热点采集器，供「AI 行业热点 →
今日头条图文」主流程使用。采集路线严格遵循 WebSearch / 搜索引擎公开聚合：
**不直爬任何平台官方页面、不接任何付费 / 授权 API**——抖音官方既无免费"全网热点榜"
接口，无授权抓取站内内容又违反平台规则，所以"全网"只能靠搜索引擎聚合实现，
接官方 API 反而做不到"全网"。在此基础上，抖音通过 `site:douyin.com` 加权、评分略加成，
体现"重点放在抖音"。同时修复旧版 skill 的三大质量缺陷。

## 组成

- `scripts/last30days.py` —— 采集器（按平台分桶输出 `report.json`）
- `scripts/distill.py` —— 蒸馏器（去重 / 聚类 / 证据化，输出 `evidence-pack.json`）

## 采集器接口（与后端约定一致）

```
last30days.py <query> --days 7 --deep --refresh \
  --search douyin,baidu,wechat,weibo,zhihu,bilibili,toutiao,xiaohongshu \
  --output-dir <dir> --emit json
```

要点：

1. **抖音为重点（加权而非排他）**：`douyin` 排在第一位优先采集；仅通过百度
   `site:douyin.com` 等搜索引擎公开聚合拿到**真实抖音链接**，**绝不直爬抖音官方
   页面**（旧版的"直爬抖音搜索页"逻辑已删除，因其属于无授权抓取，违反平台规则）。
2. **多搜索引擎兜底**：百度 → Bing → 搜狗，任一被风控自动切换，避免单点失效。
3. **修复旧版三大毛病**：
   - snippet 全空 → 解析搜索结果摘要；
   - date 全 null → 解析发布日期（绝对日期 / 相对时间）；
   - 导航页/广告/SEO 拼接垃圾（"企业推广""反馈""|AI|Meta|html|美国|模型_新浪新闻"）→ 严格过滤。
4. **跳转还原**：搜索引擎跳转链接在采集端还原为真实 URL，后端无需再补。
5. **可观测**：日志写入 stderr。
6. **零第三方依赖**（仅标准库）。

自测（不联网，验证解析/过滤/日期逻辑）：

```
python last30days.py --self-test
```

## 蒸馏器接口（与后端约定一致）

```
distill.py report1.json report2.json ... \
  --topic <t> --output <pack>.json --markdown <out>.md \
  --max-items 300 --cluster-threshold 0.25
```

要点：

- 双重垃圾过滤（导航页/广告/SEO 拼接/未还原的跳转残留）；
- URL 规范化去重（去 utm/spm 等追踪参数，按规范化 URL 合并重复）；
- 跨平台聚类（标题 token 包容度相似度 ≥ 阈值归并）；
- 输出 evidence 列表严格保持后端 `normalize_evidence` 期望字段
  （`evidence_id/url/title/platform/author/published_at/body/metrics/data_level`）；
- 日志写入 stderr（修复旧版日志为空，后端 `evidence-pack.logs.distiller` 可取）。

## 已知限制与合规底线

- **合规底线（重要）**：本 skill 仅做搜索引擎公开聚合（等价于 WebSearch），
  不直爬任何平台官方页面、不接任何付费 / 授权 API。抖音官方无免费"全网热点榜"
  接口，无授权抓取站内内容违反平台规则——因此"全网热点"的正确获取方式就是
  搜索引擎聚合，而非接官方接口（接了反而覆盖不到全网）。
- 当前抖音内容以搜索引擎聚合的 `data_level=index` 为主，并非平台原生 API 数据；
  这是反爬与合规下的务实取舍，不做"升级为原生抓取"的规划。
- 受限出口 IP 环境下，中文搜索引擎可能触发安全验证；请在正常网络环境运行。
