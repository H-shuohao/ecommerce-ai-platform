# AI 热点图文生产与头条发布工作流

## 边界

热点编辑部是现有 AI Core 的独立编辑内容域，不复用或修改商品营销文案的
`content_drafts`。它复用 SQLite、API 角色、素材中心、异步任务与人工审核机制。

社交平台只负责发现热度。候选进入写作前必须满足：总分不低于 70、至少两个独立
来源、事实置信度不低于 70，并至少包含一条企业官网、官方文档、GitHub Release
或论文原文。近 14 天相似主题会被阻断；没有合格候选时运行以 `no_candidate` 结束。

抖音是首要发现平台，但不会被当作事实核验来源。三个候选位中默认优先保留两个
“抖音主导”线索；如果没有足够的合格抖音线索，则由其他平台补位，不强行塞入低质
内容。抖音同主题至少出现三条公开线索、且能识别出两个不同账号时，可按“热点观察稿”
生成，标题、摘要与正文必须明确写出“尚未获得官方确认”。搜索引擎摘要属于 `index`
级线索，不能冒充原帖全文或真实播放、点赞数据。

## 工作流

```text
工作日 09:30 / 15:30（Asia/Shanghai）
  → cn-media-content-distiller 检索最近 7 天，最近 48 小时优先
  → URL / 文本去重与跨平台聚类
  → 六维评分并保留 3 个候选
  → 官方或原始来源核验
  → 生成 3 个标题、摘要、1500–2200 字正文和证据卡
  → 生成或上传 1 张封面与 3 张正文图
  → 合规、正文和逐图人工审核
  → 生成今日头条浏览器填充清单
  → Codex 使用已登录 Chrome 填充并停在最终发布按钮前
  → 人工发布、登记 URL
  → 24 / 48 / 72 小时数据回流
```

文章状态为：

```text
generating → pending_review → changes_requested / approved
           → ready_to_fill → filled → published
```

任何正文编辑都会增加版本号、删除旧发布包并重新进入 `pending_review`。替换图片会
令已经生成的发布包失效。只有正文合规与人工审核通过，且四张带 SHA-256 的图片均
通过审核，才能生成发布包。

## 配置

在 `services/ai-core/.env` 中配置：

```dotenv
HOTSPOT_SKILL_DIR=C:/Users/your-name/.codex/skills/cn-media-content-distiller
HOTSPOT_DATA_DIR=./data/editorial-runs
HOTSPOT_SCHEDULE_ENABLED=false
HOTSPOT_TIMEZONE=Asia/Shanghai
HOTSPOT_SCHEDULE_SLOTS=09:30,15:30
HOTSPOT_MAX_ARTICLES_PER_WORKDAY=2
HOTSPOT_MIN_SCORE=70
HOTSPOT_MIN_CONFIDENCE=70
HOTSPOT_OBSERVATION_MIN_SCORE=60
HOTSPOT_OBSERVATION_MIN_ITEMS=3
HOTSPOT_DOUYIN_CANDIDATE_SHARE=0.67
HOTSPOT_DOUYIN_TREND_MIN_ITEMS=3
HOTSPOT_DOUYIN_EXPORT_DIR=

IMAGE_API_ENDPOINT=
IMAGE_API_KEY=
IMAGE_MODEL_ID=
IMAGE_API_TIMEOUT_SECONDS=90
```

`IMAGE_MODEL_ID` 不写死在代码中。未配置图像 API 时，系统仍建立四个待生成图位与
提示词，但不会把占位图视为已完成素材。图片被驳回后，可从工作台复制 Codex 重绘
任务包，重绘图片上传后必须重新审核。

定时器默认关闭，用于先完成五个工作日的“只生成不发布”观察。确认来源质量、主题
重复率、图片通过率和审核耗时后，再显式设置 `HOTSPOT_SCHEDULE_ENABLED=true`。

### 抖音数据层级

- 未配置导出目录时，抖音通过公开搜索索引发现，数据级别为 `index`；系统用线索数、
  可识别账号数和时效生成有上限的热度估算，不伪造播放量。
- 需要真实互动量时，由账号使用者从有权访问的后台导出 JSON、JSONL、CSV 或 TSV，
  放入 `HOTSPOT_DOUYIN_EXPORT_DIR` 指向的目录。系统最多读取最近 20 个、单个不超过
  20MB 的文件，并识别 `play_count/view_count`、`digg_count/like_count`、
  `comment_count`、`share_count` 与 `collect_count` 等常用字段。
- 导出目录只读取文件，不保存 Cookie、Token 或浏览器 storage state；需要登录时由用户
  在可见浏览器中完成，系统不绕过验证码或风控。

## 权限与发布安全

- service / admin：触发采集，读取运行、候选、文章、图片和发布包；
- admin：编辑与审核文章、上传和审核图片、标记 Chrome 已填充、登记发布 URL、
  导入效果数据；标记 `filled` 前必须上传 Chrome 填表预览截图；
- 服务端不保存今日头条 Cookie、密码或浏览器存储；
- 发布清单固定包含 `click_final_publish=false` 与
  `stop_before_final_publish=true`；
- 首版只完整适配今日头条，其他平台只能继续扩展平台化文案，不自动填表。

微信公众号和百家号候选稿可通过
`POST /api/v1/editorial/articles/{id}/adaptations` 生成，它们同样进入独立人工审核，
但首版不会为这些平台生成浏览器自动填表清单。

## 效果 CSV

`POST /api/v1/editorial/analytics/import` 接受 UTF-8 CSV，必填字段：

```text
publication_id,checkpoint_hours,impressions,reads,likes,comments,favorites,shares
```

可选字段为 `completion_rate`（0–1）和 `recorded_at`。同一发布记录与同一检查点
重复导入时更新原记录。已发布文章不足 10 篇时，工作台只显示描述性结果，不输出
确定性规律。达到 10 篇后，系统按标题结构、主题、发布时间和图片生成方式比较阅读率、
互动率与完成度，只输出方向性观察并明确不代表因果。
