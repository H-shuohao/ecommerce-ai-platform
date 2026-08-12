# 运营数据分析与人工行动闭环

## 定位

该能力不是第九个独立项目，而是三项现有能力的协作增强：

- 项目3数据中台：管理CSV候选数据、质量门禁、发布版本、激活与回滚；
- 项目5内容运营Agent：解释确定性指标和异常，生成待人工审核的行动建议；
- 项目8评测与可观测：记录模型是否实际使用、降级原因、任务状态和复盘差异。

所有样例均为脱敏模拟数据，不代表真实公司经营情况或商业收益。

## 数据流

```text
CSV上传
  → Staging候选区
  → 8项质量检查
  → 发布为不可用的新版本
  → 管理员人工激活
  → Python确定性计算指标与异常
  → 大模型解释并生成结构化建议
  → 人工批准或驳回
  → 建立行动任务
  → 导入后续版本并保存效果差异
```

“发布”和“激活”是两个独立动作。发布成功只说明数据满足质量规则；只有人工激活的版本才会成为默认分析数据。激活历史版本即可完成回滚。

## CSV字段与质量门禁

必填字段：

```text
date, platform, campaign_id, product_id,
impressions, clicks, spend, orders, revenue,
refunds, ending_inventory
```

系统依次检查：字段和类型、必填值和日期、组合键唯一、商品引用存在、数值非负且有限、点击不超过曝光、订单不超过点击、退款不超过订单。任一规则失败时，数据只能留在Staging区，不能成为可激活版本。

## 确定性指标与模型边界

CTR、CVR、CPC、CPA、ROAS、退款率和库存可售天数均由Python计算。分母为零时返回`null`和`unavailable_reasons`，不会伪造为0%。阈值来自环境配置。

大模型只能接收系统已经计算好的指标与异常，负责解释、排序和建议；结构化JSON还要经过Pydantic校验。如果模型不可用、超时或格式错误，系统会返回规则模板建议，并记录`model_used=false`及`model_error`，整个业务流程不会因此失败。

## 人工控制与权限

- viewer：读取分析和任务；
- service：运行运营分析；
- admin：导入、发布、激活、审核和管理任务。

建议不会自动调整库存、预算或对外发布。报告初始状态为待审核，只有管理员批准后才可按选中建议建立任务。任务完成时选择后续运营版本，系统对相同业务维度重新计算指标并保存差异及人工备注。

任务状态在接口中保持稳定枚举，在页面中显示中文：

```text
todo → in_progress / cancelled
in_progress → cancelled
completed、cancelled → 终态
```

完成动作只能调用任务`/complete`接口。系统会拒绝空复盘备注、未激活版本、任务自身基线版本、重复完成和终态回退；页面没有可用的新激活版本时也会禁用“完成并复盘”。

## 演示数据维护

管理员可以在运营看板底部通过二次确认清空运营闭环演示数据，对应接口为：

```text
POST /api/v1/agents/operations/demo/reset
{"confirmation":"RESET_OPERATIONS_DEMO"}
```

清理在同一SQLite事务内按“任务→分析→发布版本→候选数据”执行，失败时全部回滚。它不会删除商品、库存、订单、会话、评测、素材、ASR数据或样例CSV，也不会在打开页面时自动运行。

## 演示入口

- 运营看板：`http://127.0.0.1:8000/operations`
- Swagger：`http://127.0.0.1:8000/docs`
- 基线样例：`services/ai-core/data/samples/operations-demo.csv`
- 改进后样例：`services/ai-core/data/samples/operations-demo-after.csv`

也可以在`services/ai-core`目录执行：

```powershell
.\.venv\Scripts\python.exe scripts\run_operations_demo.py
```

脚本使用模拟CSV运行完整闭环，只输出版本号、数据行数、异常数、是否使用真实模型以及复盘差异等脱敏证据。
