# AI-Native 企业 ERP — v2.0 范围契约与垂直切片门禁

> **立项版本**：v2.0（单一统一现代 UI + 原生 ERP 左侧下栏直嵌 AI 对话中枢 + 独立虚拟鼠标可视化执行 + 全站单号超链接内置离线 Word/PDF/Excel/图片预览 + 每周周日高阈值自总结自进化工作流）  
> **开发分支**：`feat/agent-erp-v2`（基于已封板的 `feat/agent-erp-v1`）  
> **生效日期**：2026-12-15

---

## 一、v2.0 完成标准（Definition of Done）

- [x] **V2-DoD-1 · 单入口对话中枢与全站离线文档预览**：原 7 个独立板块收敛为「左持续对话 + 右动态画布」单入口；全站订单号超链接化，点击弹窗 100% 内网离线查看 PDF / Excel（多 Sheet）/ Word（`.docx`）/ 装箱单 / 采购截图，且强制单据读权限校验。
- [ ] **V2-DoD-2 · 单一系统统一现代 UI 与左侧下栏融合**：共享 Design Tokens 对 ERPNext Desk 全面无侵入换肤对齐新设计风格；左侧栏下方新开「智能助手」区直嵌 AI 中枢（零跳转），其他 ERP 页常驻悬浮助手聊天框共享会话记忆。
- [ ] **V2-DoD-3 · 独立虚拟鼠标（Ghost Cursor）可视化执行**：悬浮窗与背后 ERP 页面实时联动，系统内置独立虚拟鼠标（`pointer-events: none`，绝不影响用户真实鼠标）每步指示定位、高亮并呈现输入内容，提交前强制停顿等人工确认，支持倍速/暂停/接管。
- [ ] **V2-DoD-4 · 未命中动态规划 + 个人快捷指令 + 每周周日高阈值自进化**：未命中内置工作流时写意图记忆并生成动态 Plan 卡（支持澄清与“不对重分析”）；个人随时可存快捷指令；每周周日高阈值复盘（空周静默不打扰），达标才生成提案送老板审批转正。
- [ ] **V2-DoD-5 · 受控 Computer Use 兜底与全门禁绿灯**：无接口/外部网页走白名单沙盒 + 敏感点击前截图确认；`validate-v2-batch.py --all` 与 v1.0 全量回归全绿，零敏感信息/数据库入库。

---

## 二、v2.0 范围红线（Non-Goals）

- ❌ 虚拟鼠标绝不劫持、锁定或影响用户本机真实物理鼠标与键盘；
- ❌ 严禁 Agent 绕过人工确认静默提交财务凭证、付款、库存过账或删除历史单据；
- ❌ 严禁未达高阈值或未经老板批准的候选工作流自动上线为公司级内置工作流；
- ❌ 严禁将企业 Word/PDF/Excel 单据上传任何第三方云预览服务（必须 100% 内网离线渲染）；
- ❌ 不改 ERPNext 核心源码与原生表结构，不直连 MariaDB。

---

## 三、v2.0 垂直切片 Batch 门禁追踪

| Batch | 目标 | 验收命令 | 状态 |
|---|---|---|---|
| **v2-Batch 1** | 单入口对话中枢 + 动态画布 + L1 语义路由 + 全站订单号超链接内置 Word/PDF/Excel/图片离线预览弹窗（含权限校验） | `.venv-agent/bin/python scripts/validate-v2-batch.py --batch 1` | `DONE` |
| **v2-Batch 2** | 全站统一现代 UI 换肤 + ERPNext 左侧下栏直嵌 AI 中枢 + 常驻悬浮助手与真实 Session 鉴权 | `.venv-agent/bin/python scripts/validate-v2-batch.py --batch 2` | `PENDING` |
| **v2-Batch 3** | 系统内置独立虚拟鼠标（Ghost Cursor）+ 背后 ERP 实时联动执行（SPA 跳转/筛选/表单逐字填值/暂停接管） | `.venv-agent/bin/python scripts/validate-v2-batch.py --batch 3` | `PENDING` |
| **v2-Batch 4** | L2 未命中动态规划器（意图记忆 + 澄清追问 + “不对重分析”）+ 个人随时存快捷指令 | `.venv-agent/bin/python scripts/validate-v2-batch.py --batch 4` | `PENDING` |
| **v2-Batch 5** | L3 每周周日高阈值自总结自进化工作流引擎（空周静默）+ 老板审批工坊（批准上线/驳回/回滚） | `.venv-agent/bin/python scripts/validate-v2-batch.py --batch 5` | `PENDING` |
| **v2-Batch 6** | Tier 3 受控 Computer Use 兜底执行器（白名单沙盒 + 敏感点击截图确认）+ v2.0 全量实站验收封板 | `.venv-agent/bin/python scripts/validate-v2-batch.py --all` | `PENDING` |
