# 电商生态 AI Agent 平台

[![AI Core Tests](https://github.com/H-shuohao/ecommerce-ai-platform/actions/workflows/ai-core-tests.yml/badge.svg)](https://github.com/H-shuohao/ecommerce-ai-platform/actions/workflows/ai-core-tests.yml)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](services/ai-core/pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-Agent%20API-009688?logo=fastapi&logoColor=white)](services/ai-core/main.py)
[![MCP](https://img.shields.io/badge/MCP-Streamable%20HTTP-416E9E)](services/ai-core/app/mcp/server.py)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)

面向应届生求职展示的个人 AI 工程项目。项目以模拟电商商品、库存和订单数据为业务基础，将大模型、RAG、Agent Loop、MCP、数据治理、评测与可观测能力组合成一套可以真实运行和验证的轻量平台。

> 项目定位：个人作品集与工程实践，不宣称为真实企业生产系统。

## 公网求职 Demo 与生产部署

项目提供两张不需要密钥、只暴露脱敏模拟数据的公开页面：

- `/demo`：售前 Agent 多轮对话，公共响应仅包含回答、会话号、工具名称和耗时；
- `/operations-showcase`：运营数据质量、确定性指标、异常、Agent 建议和已完成复盘的只读展示。

公网部署使用 `docker-compose.production.yml` 与 Nginx 路由白名单。公网只放行上述页面、
`/api/v1/public/*` 和 `/health`；AI Core、Grafana、Prometheus、Alertmanager 与告警 Webhook
均绑定 `127.0.0.1`，通过 SSH 隧道维护。生产密钥放在服务器
`/etc/ecommerce-ai-platform/ai-core.env`（权限 `600`），不会进入 Git 或镜像。

```bash
cp deploy/production/ai-core.env.example /etc/ecommerce-ai-platform/ai-core.env
chmod 600 /etc/ecommerce-ai-platform/ai-core.env
AI_CORE_ENV_FILE=/etc/ecommerce-ai-platform/ai-core.env \
GF_SECURITY_ADMIN_PASSWORD='replace-with-strong-secret' \
docker compose -f docker-compose.production.yml up -d --build
```

公开对话使用 SQLite 持久化每日额度：单 IP 10 轮、全局 100 轮、模型并发 2，
会话有效期 24 小时且最多保存 20 条消息。Nginx 覆盖真实来源 IP 头，客户端自行伪造
`X-Forwarded-For` 不会参与额度判断。SQLite 每日 03:30 使用在线备份 API 生成一致性
备份并执行 `quick_check`，默认保留最近 7 份。

**快速导航：**
[在线仓库](https://github.com/H-shuohao/ecommerce-ai-platform) ·
[系统架构](docs/architecture/current-system.md) ·
[八模块完成度](docs/architecture/eight-project-roadmap.md) ·
[部署与排障手册](docs/deployment/runbook.md) ·
[五分钟演示](docs/demo/five-minute-walkthrough.md) ·
[真实评测记录](docs/evaluation/2026-07-24-presales-v2.md) ·
[基础接口压测](docs/performance/2026-07-25-local-commerce.md) ·
[真实 Agent 并发测试](docs/performance/2026-07-25-local-agent-c2.md) ·
[八项目一键验收](docs/architecture/architecture-acceptance.md)
[运营分析闭环](docs/architecture/operations-analytics-loop.md) ·
[AI 热点图文工作流](docs/architecture/editorial-hotspot-workflow.md) ·
[运营闭环真实模型验收](docs/evaluation/2026-08-12-operations-analytics-e2e.md)

## 30秒看懂项目

普通大模型不知道实时库存和订单，直接回答容易产生幻觉。本项目采用明确分工：

```text
LLM：理解问题、规划工具、组织回答
Tools：查询商品、库存、订单等动态事实
RAG：检索商品说明、规则和文档知识
Backend：校验模型输出、控制循环、保存状态、记录轨迹
Evaluation：使用固定题目检查工具选择、答案与耗时
```

项目不是只有一个聊天页面：每次回答都可以追踪到具体工具、参数、结果和耗时，并通过数据质量门禁、内容审核、自动评测、Docker与CI补齐AI应用工程闭环。

## 运行效果

![售前 Agent 调用库存工具并展示运行详情](docs/assets/inventory-demo.png)

图中问题通过 `check_inventory` 查询实时库存；右下角“运行详情”可继续查看工具参数、工具结果和本次运行耗时。

## 架构概览

![电商生态AI八模块协同架构](docs/assets/architecture-overview.png)

这八项是同一平台中的协同模块，不是八套彼此独立的商业系统。项目1和项目6提供公共底座；项目2、4、5承载业务场景；项目3和项目7管理可信数据与内容资产；项目8形成评测反馈闭环。

更详细的请求链路和 Mermaid 图见[当前已实现系统架构](docs/architecture/current-system.md)。

## 八模块完成度

| 模块 | 当前状态 | 可验证能力 |
|---|---|---|
| 项目1 Agent Runtime | 核心功能完成 | Agent Loop、ToolRegistry、会话记忆、终止协议、运行追踪 |
| 项目2 售前咨询 Agent | 核心功能完成 | 商品/库存/订单/RAG、多轮指代追问、Web Demo |
| 项目3 轻量数据中台 | 增强版完成 | 数据目录、商品与运营数据8项质量规则、Staging、发布门禁、人工激活与回滚 |
| 项目4 直播切片 Agent | 可运行版 | 自动音轨提取、可插拔批量ASR、时间戳落库、高光规划、持久化异步任务、断点续跑、FFmpeg物理裁剪与素材登记 |
| 项目5 内容运营 Agent | 增强版完成 | 多平台文案与审核；运营确定性指标解释、异常优先级、结构化建议、人工批准与行动任务 |
| 项目6 MCP共享能力层 | 核心功能完成 | Streamable HTTP、5 Tools、1 Resource、1 Prompt |
| 项目7 多模态素材中心 | 增强基础版 | image/video/text元数据、真实文件上传、类型/大小校验、SHA-256去重、本地持久化与下载 |
| 项目8 评测与可观测 | 增强版完成 | Run轨迹、固定评测集、工具准确率、HTTP指标、运营模型降级证据与优化前后复盘 |

## 技术栈

- **AI应用**：LLM、RAG、Agent Loop、结构化工具调用、Prompt约束、MCP
- **后端**：Python 3.13、FastAPI、Pydantic、SQLite、REST API
- **工程化**：Docker、Docker Compose、GitHub Actions、unittest
- **外部能力**：火山方舟模型、火山知识库、RTC / ASR / TTS

## 主要工程能力

- **售前咨询 Agent**：大模型规划工具调用，支持商品搜索、商品详情、实时库存和订单查询。
- **真实流式对话**：Agent 执行状态、工具调用和模型 Token 通过 NDJSON 持续返回，Web Demo 边生成边展示；明确商品库存问题使用确定性路由，降低选错工具和额外模型调用。
- **多轮会话记忆**：使用 SQLite 保存会话，前端自动管理 `session_id`，动态库存问题强制刷新。
- **RAG 与大模型**：接入火山引擎知识库和模型服务，支持相关性过滤与调试接口。
- **内容运营 Agent**：生成多平台商品文案，支持草稿、编辑、人工审核和高风险内容拦截。
- **持久化异步内容任务**：耗时的模型生成请求可先返回 `202 Accepted`，任务状态写入 SQLite；支持 `X-Idempotency-Key` 防止重复提交、失败任务有限重试，以及服务重启后的中断任务恢复。
- **多模态素材中心（增强基础版）**：统一登记图片、视频和文本素材元数据，支持真实文件上传、商品/类型/标签检索、文件签名与大小校验、SHA-256内容寻址去重、本地持久化和受控下载。
- **直播切片 Agent（可运行版）**：支持手工字幕或“FFmpeg提取音轨→可插拔批量ASR→时间戳落库”；通过持久化异步任务编排LLM选段和多个FFmpeg裁剪，支持202接单、幂等冲突检测、ASR结果复用、逐片保存进度、失败续跑和服务重启恢复；生成的MP4重新登记到素材中心等待人工审核。
- **轻量数据中台**：数据资产目录、8项质量规则、候选数据校验、发布门禁、版本激活和回滚。
- **运营分析人工闭环**：运营CSV进入Staging后执行8项质量规则；发布与人工激活分离；7项指标由Python确定性计算，Agent只解释异常并输出经Pydantic校验的建议；模型失败时规则降级，建议经人工审核后才能建立任务并使用新激活版本复盘效果；状态机阻止回退、重复完成及基线版本误用，管理员可通过二次确认只重置运营演示数据。
- **Agent 评测系统**：30条固定测试用例、工具选择准确率、P50/P95耗时、结构化失败分类、历史版本与基线对比。
- **运行可观测性**：记录 Agent 运行、工具调用、成功率、耗时和 RAG 使用情况。
- **请求级可观测性**：为每次 HTTP 请求生成 `request_id`，输出 JSON 访问日志，并在统一错误响应中返回追踪编号。
- **缓存与一致性**：商品搜索使用有界 TTL 缓存并统计命中率，数据版本发布或回滚时自动失效；实时库存和订单不缓存。
- **模型调用韧性**：模型请求支持可配置超时、有限次数重试与指数退避；流式请求仅在尚未输出内容前重试，避免重复文本。
- **接口限流**：按客户端或脱敏后的 API Key 统计固定时间窗口配额，超限返回429、剩余额度和重试时间，健康检查不受影响。
- **可重复压测**：异步压测脚本支持商品接口与真实Agent两种档位，统计成功率、吞吐量、平均耗时和P50/P95/P99；Agent 档位还会校验回答非空且调用了场景预期工具，避免只看 HTTP 200。
- **HTTP 指标监控**：进程内汇总请求量、并发处理中请求、状态码、成功/失败数及 P50/P95/P99 延迟；Prometheus 定时采集并保存时间序列，Grafana 自动加载预置仪表盘。
- **告警闭环**：Prometheus 针对服务不可用、5xx 错误率过高和 P95 延迟过高进行判定；Alertmanager 完成分组、去重、静默与路由，并把 `firing/resolved` 通知发送到可持久化的本地 Webhook 收件箱。
- **可配置告警判定**：达到最小样本量后，依据 P95 延迟、5xx 错误率和在途请求数返回 healthy/warning/critical，并列出触发规则；当前未接外部消息通知。
- **标准 MCP Server**：通过 Streamable HTTP 暴露5个 Tools、1个 Resource和1个 Prompt。
- **RTC 语音链路**：保留原项目 RTC、ASR、LLM/RAG、TTS 回调能力。
- **容器化交付**：Dockerfile、Docker Compose、健康检查、端口映射和 SQLite 数据持久化；MCP与火山SDK使用锁定版本，Dockerfile通过BuildKit pip缓存复用依赖下载。
- **持续集成**：GitHub Actions 在独立 Python 3.13 环境中自动运行测试。
- **双通道认证与RBAC**：程序间调用使用 API Key，网页登录使用 Access/Refresh JWT；数据库账号只保存PBKDF2密码哈希，并支持登录审计、账号停用和密码修改，令牌版本机制确保停用或改密后旧Token立即失效；viewer、service、admin三种角色隔离查询、Agent执行和平台管理权限。

## 真实验证结果

- 自动化测试：AI Core `178/178` 通过，告警 Webhook `2/2` 通过。
- 运营闭环真实模型验收：14行脱敏模拟CSV质量分`100`，识别3项异常并生成3项结构化建议，完成“人工批准→任务→新版本复盘”；模型实际使用且未降级，详见[验收记录](docs/evaluation/2026-08-12-operations-analytics-e2e.md)。
- 售前 Agent v3真实评测：`30/30` 通过。
- 工具选择准确率：`100%`。
- 平均耗时：`2490.6 ms`；P50：`2082 ms`；P95：`4334 ms`（真实模型调用环境，结果会随网络与模型状态变化）。
- 本机基础接口压测：2000请求、20并发、成功率`100%`、吞吐量`379.92 req/s`、P95 `122.3 ms`（本机回环商品查询，不代表Agent或生产环境容量）。
- 小规模真实 Agent 并发测试：8请求、并发2、业务校验通过率`100%`、平均耗时`1970.73 ms`、P95 `3244.35 ms`（四类固定场景，本机调用真实模型，不代表生产容量）。
- Docker 容器健康状态：`healthy`，`/health` 与 `/docs` 均返回 HTTP 200。
- 八项目完整验收：21项中20项通过、0项失败、0项警告、1项主动跳过，已执行用例通过率`100%`，总耗时`21607 ms`；详见[最新脱敏验收记录](docs/evaluation/2026-08-12-architecture-acceptance.md)。

> 评测中的100%仅代表当前30个固定案例，不代表所有自然语言问题都能达到100%准确率。耗时受外部模型和网络状态影响。

## 目录结构

```text
ecommerce-ai-platform/
├─ .cursor/                 # Cursor 项目级 MCP 配置
├─ docs/
│  ├─ architecture/         # 架构与技术决策
│  ├─ evaluation/           # 真实评测记录
│  └─ demo/                 # 稳定演示路线
├─ services/
│  └─ ai-core/
│     ├─ app/               # API、Schema、Repository、Tools、MCP
│     ├─ services/          # Agent、RAG、数据中台、评测等业务服务
│     ├─ data/              # 演示业务数据与 SQLite 数据
│     ├─ tests/             # 自动化测试
│     ├─ web/               # 售前对话演示页面
│     └─ Dockerfile
├─ docker-compose.yml
└─ README.md
```

## 本地开发启动

### 1. 准备环境变量

```powershell
Copy-Item services\ai-core\.env.example services\ai-core\.env
```

在本地`.env`中填写需要使用的外部服务配置；不要提交真实密钥。

启动前可以运行不会打印密钥值的配置检查：

```powershell
cd services\ai-core
.\.venv\Scripts\python.exe scripts\check_deployment_config.py
```

部署到公网环境时增加 `--production`，强制检查认证开关、分角色密钥和 HTTPS：

```powershell
.\.venv\Scripts\python.exe scripts\check_deployment_config.py --production
```

### 2. 安装依赖并启动

```powershell
cd services\ai-core
uv sync --locked
uv run uvicorn main:app --reload --port 8000
```

也可以使用项目现有虚拟环境：

```powershell
cd services\ai-core
.\.venv\Scripts\python.exe main.py
```

## Docker 启动

在仓库根目录执行：

```powershell
docker compose up --build -d
docker compose ps
```

查看日志和停止服务：

```powershell
docker compose logs -f ai-core
docker compose down
```

开发模式与 Docker 模式不要同时启动，否则都会占用8000端口。

Docker Compose 还会启动 Prometheus 和 Grafana：

- Prometheus：<http://127.0.0.1:9090>
- Alertmanager：<http://127.0.0.1:9093>
- 告警收件箱：<http://127.0.0.1:9087>
- Grafana：<http://127.0.0.1:3000>（本地默认账号/密码：`admin` / `admin`）
- 预置仪表盘：**Dashboards → AI Platform → AI Core HTTP Overview**

监控链路、指标含义、安全边界与排障方式见
[Prometheus 与 Grafana 监控说明](docs/observability/prometheus-grafana.md)。

## 访问入口

- 统一管理工作台：<http://127.0.0.1:8000/workbench>
- 对话演示：<http://127.0.0.1:8000/demo>
- 运营看板：<http://127.0.0.1:8000/operations>
- 热点编辑部：<http://127.0.0.1:8000/editorial>
- Swagger：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/health>
- 业务就绪检查：<http://127.0.0.1:8000/ready>
- MCP Streamable HTTP：`http://127.0.0.1:8000/mcp/`

完整的启动、配置检查和故障排查步骤见
[部署与故障排查手册](docs/deployment/runbook.md)。

## 统一工作台前端

“小懒 AI 电商中枢”使用 React、TypeScript 与 Vite 构建，源码位于
`services/ai-core/frontend`。Docker 镜像会在 Node 构建阶段自动生成前端产物；
本地直接运行 Python 服务前，首次需要手工构建一次：

```powershell
cd services\ai-core\frontend
npm install
npm run build
```

需要独立调试前端时运行 `npm run dev`，Vite 会把 `/api`、`/health` 和
`/ready` 代理到本机 8000 端口。前端测试使用 `npm test`。

工作台是本机管理入口，聚合接口为 `GET /api/v1/workbench/summary`；
启用 API 认证后要求管理员身份。公开 `/demo` 和 `/operations-showcase`
继续保持为脱敏、受限的作品集页面，不会暴露工作台内部信息。

## MCP 本地验证

保持后端运行，在第二个终端执行：

```powershell
cd services\ai-core
.\.venv\Scripts\python.exe scripts\test_mcp_client.py
```

客户端将完成 MCP 初始化、5个工具发现、数据目录资源读取、售前 Prompt 获取和库存工具调用。

## API 认证与权限

本地演示默认设置 `API_AUTH_ENABLED=false`，因此原有 Demo、Swagger 和测试命令不受影响。部署环境建议在 `.env` 中配置：

```dotenv
API_AUTH_ENABLED=true
API_VIEWER_KEY=请替换为随机长密钥
API_SERVICE_KEY=请替换为另一条随机长密钥
API_ADMIN_KEY=请替换为第三条随机长密钥
```

启用后，请求需要携带 `X-API-Key`。Swagger 页面可点击右上角 **Authorize** 统一填写，无需在每个接口中重复输入。

- `viewer`：读取商品、库存、订单和工具定义。
- `service`：执行 Agent、RAG、RTC、内容任务、素材任务和 MCP 工具。
- `admin`：访问数据中台和评测管理接口。

真实密钥只能保存在本地或部署平台的 Secret 中，不能提交到 Git。

## 请求追踪与错误响应

每个 HTTP 响应都包含 `X-Request-ID`。客户端也可以主动传入合法的 `X-Request-ID`，便于把前端报错与后端 JSON 日志关联起来。

错误响应在保留原有 `detail` 字段的同时，增加统一结构：

```json
{
  "detail": "商品不存在",
  "error": {
    "code": "RESOURCE_NOT_FOUND",
    "message": "商品不存在",
    "request_id": "missing-product-001"
  }
}
```

访问日志包含请求方法、路径、状态码、耗时、客户端和 `request_id`，便于后续接入 Loki、ELK 或云日志平台。

## 商品查询缓存

商品搜索使用进程内 TTL 缓存，默认最多保存256组查询条件，每组结果保留60秒：

```dotenv
CACHE_TTL_SECONDS=60
CACHE_MAX_ENTRIES=256
```

连续使用完全相同的参数请求 `GET /api/v1/products` 时，可以在响应头看到第一次为 `X-Cache: MISS`，第二次为 `X-Cache: HIT`。管理员可以通过数据中台接口查看命中率或手动清空：

- `GET /api/v1/data-platform/cache/commerce`
- `DELETE /api/v1/data-platform/cache/commerce`

当数据中台发布或激活另一个商品数据版本时，旧商品缓存会自动清空。库存与订单属于动态数据，不进入该缓存，避免 Agent 使用过期库存。

## Agent 流式响应

Web Demo 默认调用：

```text
POST /api/v1/agents/presales/chat/stream
```

接口使用 `application/x-ndjson` 按行返回事件，典型顺序如下：

```text
session → status → tool → delta... → done
```

- `session`：返回由后端创建或复用的会话编号；
- `status`：表示 Agent 正在规划和执行；
- `tool`：返回本轮实际调用的工具和参数；
- `delta`：大模型生成的单段文本，前端收到后立即追加；
- `done`：返回完整回答、工具轨迹、运行编号和总耗时；
- `error`：流式执行中发生错误时返回可追踪的错误事件。

旧版 `POST /api/v1/agents/presales/chat` JSON 接口继续保留，便于 Swagger 调试和兼容不支持流式读取的客户端。对于“P1002现在有库存吗”这类已经包含商品编号的动态库存问题，系统直接调用 `check_inventory`；需要理解模糊需求或组合多个工具时，仍由大模型进行规划。这属于“确定性规则兜底 + 模型推理”的混合 Agent 设计。

## 八项目一键验收

Docker 服务启动后，可快速检查八个项目的只读能力：

```powershell
docker exec ecommerce-ai-core python scripts/run_architecture_acceptance.py --mode quick
```

面试演示或版本发布前，可执行包含真实多轮 Agent、异步内容任务、MCP 和 FFmpeg 切片的完整验收：

```powershell
docker exec ecommerce-ai-core python scripts/run_architecture_acceptance.py --mode full
```

验收会生成 JSON 和 Markdown 证据报告。完整用例矩阵、认证方式和边界说明见[八项目一键验收文档](docs/architecture/architecture-acceptance.md)。

## 自动化测试

测试必须从 `services/ai-core` 目录运行：

```powershell
cd services\ai-core
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

同一测试命令已配置在 `.github/workflows/ai-core-tests.yml`。推送到 GitHub 后，会在 `main` 分支的 push 和 pull request 上自动运行。

## 环境变量与安全

1. 复制 `services/ai-core/.env.example` 为 `.env`。
2. 只在本地 `.env` 中填写真实密钥。
3. `.env` 已被 Git 和 Docker 构建上下文排除。
4. Docker Compose 在容器启动时注入环境变量，不把密钥写入镜像。

未配置外部模型、知识库或 RTC 凭据时，部分真实外部能力不可用，但本地商品、库存、订单、数据中台、评测和基础 API 仍可运行。

## 当前边界与后续路线

当前重点完成了 AI Core、售前 Agent、带持久化异步任务的内容 Agent、轻量数据中台、评测、MCP、支持真实文件接入的素材中心、包含自动音轨提取、火山引擎录音文件ASR、持久化异步编排与FFmpeg物理裁剪的直播切片可运行版和容器化闭环。真实ASR已经使用个人测试录音完成一次端到端验收；云对象存储、生成式图片/视频、商业语料准确率基线和模型微调仍属于后续路线，不在当前简历中描述为已完成能力。

下一阶段优先级：

1. 对当前30条固定Agent评测集运行真实模型基线，针对失败案例优化提示词、确定性路由和工具参数；
2. 在现有 API Key、Access/Refresh JWT、数据库账号和角色权限基础上增加Refresh Token轮换、服务端撤销记录和密码找回；
3. 在已完成结构化日志、模型超时/重试、单机限流、真实 Agent 并发测试和 Prometheus/Grafana 仪表盘的基础上，补充告警规则与外部通知通道；
4. 在已完成真实ASR端到端验收的基础上，补充商业语料准确率、热词与商品实体纠错评测，随后补齐云对象存储。

所有简历指标必须来自真实测试或运行记录，不虚构并发量、准确率、用户规模和商业收益。
