# AI-Native 全定制企业 ERP — v1.0 范围与完成标准（Definition of Done）

> **立项版本**：v1.0（路线 A：全新自研 AI-Native 工作台与独立 Agent 编排层 + ERPNext v16 无头账务/库存内核）  
> **生效日期**：2026-12-15  
> **状态规则**：本文件是 v1.0 唯一范围基线；开发期任何超出本文件的想法必须先提醒并默认记入 [BACKLOG.md](BACKLOG.md)，不得擅自扩 scope。

---

## 一、v1.0 完成标准（Definition of Done）

全部满足以下 **5 条客观可验证硬指标**，v1.0 即可正式封板并打 `v1.0` tag：

- [ ] **DoD-1 · 一键启停与 BYOK 模型中心**  
  执行单条脚本（`./scripts/agent-erp-start.sh`）可拉起 Agent 后端与新工作台前端（自动对接运行中的本地 ERPNext v16 或无 Docker 合成适配器）；在设置页可自主添加 **DeepSeek API**（OpenAI 兼容）和 **MiniMax Coding Plan**（Anthropic 兼容协议，`https://api.minimaxi.com/anthropic`）的 API Key 并测通，密钥加密落库、界面脱敏。
- [ ] **DoD-2 · 报价与采销核心闭环 + 三模式人机协同审批**  
  在聊天框发送客户 A 询价或上传多格式/纯英文客户采购单，能按客户等级自动取价（复用 1A 规则）、匹配库存标准 SKU（含别名自学习回写、多单位换算防错、行内快捷建品），完整走通 **3 种审批方式**（1 纯人工确认 / 2 Agent 给出建议+人工确认 / 3 Agent 辅助决策多方案+人工确认），生成 ERP 草稿并导出**固定模板报价单 / 中英对照销售单（Excel/PDF）**；同构支持采购订单与客户改单 Diff（锁定已发数量）。
- [ ] **DoD-3 · 分批发货、欠货补发池、一单多快递与对话精准问答**  
  缺货销售单支持一键拆批先发现货并输出随箱分批装箱单，欠货行自动进入欠货补发池（含欠发数/取消数/原因/预计补发日）；系统内支持单笔销售单关联并双向秒查**多个快递公司与快递单号**（绝不打印在销售单模板上）；在聊天框提问“几月几号哪一笔有什么物品没发、准备后续再发”能基于结构化台账零幻觉精准作答；支持轻量退换/0元补损件关联原单。
- [ ] **DoD-4 · 淘宝等采购截图转入库 + 主动预警闭环**  
  发送淘宝/1688 采购截图（本地 OCR + DeepSeek/MiniMax 双轨解析、平台订单号防重、算术平账自检、原图挂账）能生成采购单/入库单草稿并审批入库，入库过账自动唤醒匹配欠货订单；系统检出「常用/高销售（ABC）低库存」与「加急/超时未处理订单」，在网页提醒中心一键唤起 Agent 处理。
- [ ] **DoD-5 · 全门禁通过与可复现交付**  
  `Batch 1 ~ Batch 6` 全部门禁脚本（`python3 scripts/validate-v1-batch.py --all`）及既有 `hardware_erp` 离线测试全绿；[README.md](README.md) 含从零一键启动、填写 API Key 与跑通核心用例的复现步骤；敏感信息扫描确认零真实凭据/密钥入库。每个 Batch 验收通过后均按「仅代码与文档、零数据库与密钥」检查后本地 commit 并推送至 GitHub。

---

## 二、垂直切片 Batch 门禁追踪

| Batch | 目标 | 验收命令 | 当前状态 |
|---|---|---|---|
| **Batch 1** | Walking Skeleton + 收尾前置：契约文档、一键脚本、BYOK 双协议网关（DeepSeek + MiniMax Anthropic）、全新可重构前端骨架、客户 A 报价端到端最简闭环（模式 1 确认 + 固定报价单 `.xlsx` 导出） | `.venv-agent/bin/python scripts/validate-v1-batch.py --batch 1` | `DONE` |
| **Batch 2** | 报价完整闭环 + 三模式审批（文件解析、SKU 三层匹配与别名回写、多单位换算防错、行内快捷建品、**草稿全字段人工编辑与 Diff 留痕**、**可配置两阶段确认流：默认经办修改提交→经理复核/退回，支持后续一键切单人自确认**、模式 1/2/3 审批与审计、完整固定报价单 Excel/PDF） | `.venv-agent/bin/python scripts/validate-v1-batch.py --batch 2` | `DONE` |
| **Batch 3** | 多格式/纯英文客户来单 → 固定中英对照销售单 + 采购单同构 + 客户改单 Diff（锁定已发量） | `.venv-agent/bin/python scripts/validate-v1-batch.py --batch 3` | `PENDING` |
| **Batch 4** | 分批发货、欠货补发池、一单多快递（不印订单上）、历史欠货对话精准问答、随箱装箱单与轻量售后补损 | `.venv-agent/bin/python scripts/validate-v1-batch.py --batch 4` | `PENDING` |
| **Batch 5** | 淘宝等采购截图转采购入库（本地 OCR + LLM 双轨、防重、算术平账、原图挂账）+ 到货自动唤醒欠货补发 | `.venv-agent/bin/python scripts/validate-v1-batch.py --batch 5` | `PENDING` |
| **Batch 6** | 主动预警提醒引擎（热销 ABC 低库存 + 加急/超时 SLA）+ v1.0 全量端到端回归与收尾封板 | `.venv-agent/bin/python scripts/validate-v1-batch.py --all` | `PENDING` |
