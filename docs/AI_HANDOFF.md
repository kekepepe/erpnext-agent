---
project: ERPNext-agent
status: active
current_phase: v2.2 Batch 2 (V22-REQ-04 to V22-REQ-07)
current_task: Batch 1 committed locally at 9b733a8; Batch 2 (V22-REQ-04–07) local integration, dual-model audit, and 4-role browser verification COMPLETE and committed locally on feat/agent-erp-v2 — awaiting explicit owner confirmation for remote git push.
last_updated: 2026-12-26
updated_by: Codex
---

# AI Project Handoff

## Current Objective

### 2026-12-26 v2.2 Batch 2 本地集成与验收（V22-REQ-04～07）

- **基线与分工**　`feat/agent-erp-v2`，HEAD `9b733a8`。按 [v2.2 PRD §4.2](01-需求与设计/v2.2-产品需求规格说明书.md) 续接。上轮回执记录了前端 Neon High `task_24d52dfb2727`、后端二审修复 Astra High `task_d63f339ec06b`、独立复审 Neon High `task_e99f5276dbf0`。本轮没有恢复旧会话，集成验收由 Codex 完成。Batch 2 尚未提交或推送，暂存时注意包括新增的 `executive_dashboard.py`、`workbench_dashboard.js` 和 `test_executive_dashboard.py`，排除 output 样本清单。
- **配置与真实入口**　首次运行 `validate-enterprise-site.py` 在 `Workflow State/Returned` 返回 404。通过本机 `hardware_erp.enterprise_roles.apply_enterprise_configuration` 执行不带人员清单的配置差异检查、应用、复查。仅 9 条工作流需更新，复查所有变更计数均为 0。验证主档 Warning、9 条审批流、4 岗位、8 个账号和 12.25 合成用例。8080 Desk 内嵌页和 8096 独立页均已加载，后者健康检查显示 ERPNext 已连接。未请求外部模型。
- **库存**　`inventory_control.py`、`business_api.py`、库存台账及报表拆分出入库草稿和待发、在途。实站 12 行 × 5 项核对，列表、接口汇总和钻取合计 60/60 相符。实际下载的 Excel 回读为 24 列、12 行数据，含税库存金额与看板同为 55,370 元。仓管浏览器抽查 610101 锁仓 15、610312 出库草稿 8、610418 入库草稿 20 和采购在途 10（`PUR-ORD-2026-00050`）。`SAL-ORD-2026-00012` 对应行自有锁仓 15、缺口 0、自由量仍为 45。Frappe 站内调用库存服务在同一测试事务验证 10→7 后改名仍为 7、资料与调库冲突 409、未确认清零 422、确认后为 0。末尾主动抛出测试异常阻止提交，REST 复查临时商品及 3 张库存单均不存在。
- **审批与报价**　`enterprise_roles.py`、`trade_fields.py`、配置/校验脚本和表单列表已接入退回重提。业务员经 ERP API 建临时采购、销售订单，财务采购负责人和主管分别在 Orca 表单填原因退回。两单列表和桌面表单橙标、原因横幅及每单一条原因评论均已核对。业务员改数量 1→2 并保存、重提，两位审批人分别批准，服务端均为 Approved / 1。原生撤销后经站点维护入口 `frappe.client.delete` 清理，未增授岗位删除权。临时报价提交再撤销，详情为 cancelled、isCancelled=true、isEffective=false，默认列表排除，includeCancelled=true 可见。三类临时草稿另行实站回读，行号和行 ID 齐全。Agent 审批分析均为 PENDING_VERIFICATION，注入分析异常后保存成功与分析失败分开返回。另用真实 ERP 会话调用 Agent 适配器，确认已撤销报价附不可引用警告。各轮临时业务单均已清理并验证不存在。
- **看板**　`executive_dashboard.py`、`workbench.py`、`workbench_dashboard.js` 及挂载、样式文件提供 15 项指标。Orca 四个独立浏览器会话与接口均验证主管和财务各 15 项、仓管仅库存 5 项、业务员 0 项。仓管跨域、业务员全局明细共 4 次直接访问均为 403。主管逐项打开 15 个弹窗，待发货明细成功跳转至 `SAL-ORD-2026-00012`。样本站部分指标无发票或收付款，仅验证空态与待核实提示。未做生产规模性能测试、真实经营数据或财务口径签收。
- **回归**　PRD §4 全量命令中 `unittest` 186、`pytest` 212、Node 42 项通过。前端语法及生产构建通过，保留 Starlette 弃用和 Vite 大分块提示。隐私检查覆盖 Git 跟踪文件和 3 个新增源文件，按本地员工姓名、邮箱、公司、口令及常见密钥模式比对。仅命中已有测试假密钥和示例占位口令，不含忽略的本地数据、未跟踪样本或 Git 历史。
- **布局复验**　1440 像素视口发现三个经营区上下堆叠，Neon High `task_418a1fbdcfc9` 仅修正 `workbench.css`。执行 `./scripts/phase0-workbench-start.sh` 重建迁移后，`./scripts/phase0-check.sh` 和 `scripts/validate-enterprise-site.py` 均通过，配置差异仍全为 0。浏览器 CSS 版本 `8fc09e624b4bf482` 与工作区及 HTTP 内容一致。1280 / 1366 / 1440 像素均呈等宽三列，1024 / 480 像素按域换行，均无横向溢出。最终版本 15 个明细弹窗和销售订单跳转复测通过，四岗位和独立入口控制台 0 错误。测试用独立浏览器配置已移除。

### 2026-12-26 v2.2（三大 P0 可靠性与诚实性加固：库存调库物理分离与乐观锁、AI 订单自有锁仓缺口精准核算、AI 建单回执与诚实审批分析解耦）完成全链路验收

- **独立版本立项**：按所有者指示新开独立需求文档 [v2.2-产品需求规格说明书.md](./01-需求与设计/v2.2-产品需求规格说明书.md)（完整沿用治理框架与安全红线，不继承 v2.1 历史计划）。
- **并行分工回执（零模型静默替换）**：
  - **前端独立 Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（`task_42ad1f51dec5` / `ctx_81cd4656c0e0` / `structworker_a0336f9b-4cf6-42cc-af82-1e7d0aa7640d`），严格在授权 9 个文件内完成：[hardware_inventory.js](../apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js)、[workbench.css](../apps/erpnext_zh/erpnext_zh/public/css/workbench.css)、[api.ts](../agent_web/src/types/api.ts)、[zhLabels.ts](../agent_web/src/utils/zhLabels.ts)、[timelineModel.ts](../agent_web/src/components/agent/timelineModel.ts)、[QuotationArtifactCard.tsx](../agent_web/src/components/QuotationArtifactCard.tsx)、[OrdersWorkbenchPanel.tsx](../agent_web/src/components/OrdersWorkbenchPanel.tsx)、[test_ui_i18n.js](../scripts/test_ui_i18n.js)、[test_agent_timeline.js](../scripts/test_agent_timeline.js)。
  - **后端独立 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（`task_c9ce9c119c8e` / `ctx_b5b1f259a1ff` / `structworker_760b23db-95ab-4c1a-b11e-2100597c989f`），在授权 14 个文件内完成全部后端代码与 23 项新单测后，在最终汇报收尾瞬间触达 Codex 平台周额度上限（`usageLimitReached`），已干净停止调度并由总负责人接管验证收口（零模型替换）：[inventory_control.py](../apps/hardware_erp/hardware_erp/inventory_control.py)、[business_api.py](../apps/hardware_erp/hardware_erp/business_api.py)、[erpnext.py](../agent_service/app/erp/erpnext.py)、[synthetic.py](../agent_service/app/erp/synthetic.py)、[tools_b.py](../agent_service/app/agent/tools_b.py)、[approval_engine.py](../agent_service/app/workflows/approval_engine.py)、[quotation_flow.py](../agent_service/app/workflows/quotation_flow.py)、[order_flow.py](../agent_service/app/workflows/order_flow.py)、[alert_engine.py](../agent_service/app/workflows/alert_engine.py)、[test_inventory_control.py](../scripts/test_inventory_control.py)、[test_enterprise_roles.py](../scripts/test_enterprise_roles.py)、[test_business_api.py](../scripts/test_business_api.py)、[test_agent_batchB.py](../agent_service/tests/test_agent_batchB.py)、[test_v22_reliability.py](../agent_service/tests/test_v22_reliability.py)（新增）。
  - **集成验收中捕获并现场修正的 1 处交互细节（总负责人）**：Orca 浏览器实测「调库」弹窗首次打开时因 `updateDeltaPreview()` 早于 `dialog.show()` 调用导致默认原数量下误闪红字「不允许留空」；已将 [hardware_inventory.js](../apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js) 调整为 `dialog.show()` 后同步基线值再刷新预览，重建后实测初开精准显示「目标数量与当前实时现存一致，无需调整」。
- **三项 P0 缺陷核心交付**：
  1. **V22-REQ-01（商品资料编辑与库存调库物理分离 + 并发冲突锁 + 清零确认）**：行内编辑「数量」列只读（仅提交基础资料与分档价 + `expected_item_modified` 乐观锁），后端 `save_inventory_row` 编辑态拒绝任何 `qty` 字段（`422 STOCK_ADJUSTMENT_SEPARATED`）并校验 `409 ITEM_CONFLICT`；新增专用 `adjust_inventory_stock` 接口与前端独立「调库」弹窗（实时快照基线、事务级 `FOR UPDATE` 校验 `expected_qty`/`expected_bin_modified` 返 `409 STOCK_CONFLICT`、禁止留空或非法值 `422 INVALID_TARGET_QTY`、必填调整原因、清零高危二次确认 `422 ZERO_STOCK_CONFIRM_REQUIRED`、只读岗位继续锁死 `🔒 编辑 / 🔒 调库` + 后端 `403 INVENTORY_EDIT_FORBIDDEN`）。
  2. **V22-REQ-02（AI 订单自有锁仓归属识别与真实缺口核算）**：`business_api.py` 欠货明细查询基于有效 `Stock Reservation Entry` 返回 `ownLockedQty`、`unreservedDemandQty` 与 `salesOrderLineId`，库存口径对齐 `actualAvailableQty` / `freeAvailableQty`；`tools_b.py` `calculate_shortage` 改为两阶段履约（先扣本单自有锁仓 `ownLockedQty`，仅对未锁余量扣减仓内公共自由库存 `freeAvailableQty`），彻底根治将本单已锁库存误判为缺货的缺陷；前端 `zhLabels.ts` / `timelineModel.ts` 补齐纯中文锁仓与缺口标签。
  3. **V22-REQ-03（三类单据补齐 `lineNo` + 缺失依据诚实「待核实」 + 建单与 AI 分析解耦）**：`business_api.py` 报价/销售单/采购单序列化统一输出 1-based `lineNo` 与 `lineId`；`approval_engine.py` 补全空安全规范化与三态校验，缺失成本/底价/库存或采购参考价时统一输出 `PENDING_VERIFICATION`、`estimatedMarginPct=None`（前端显示「待核实」且禁用绿标），采购订单不再误套销售 95 折方案或底价话术；`quotation_flow.py` / `order_flow.py` / `alert_engine.py` 先落库 ERP 草稿与审计再在独立异常隔离块运行 AI 分析，解耦返回 `draftSaveResult` 与 `aiAnalysisResult`（分析异常也不崩 500 且明确提示「ERP 草稿已保存，请勿重复创建」）；前端 `QuotationArtifactCard.tsx` 与 `OrdersWorkbenchPanel.tsx` 分栏展示草稿保存状态与 AI 分析状态。
- **全量实测结果（全部退出 0，零 PII / 密钥泄露）**：
  - **离线自动化与构建门禁**：
    - `.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`：**137 passed**
    - `.venv-agent/bin/python -m pytest -q agent_service/tests`：**202 passed**（含新增 23 项 `test_v22_reliability.py`，仅 1 条 Starlette 弃用警告）
    - `node --check apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js`：**0 报错**
    - `node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`：**38/38 passed**
    - `npm --prefix agent_web run build`：**55 modules，0 报错**
    - `git diff --check` 退出 0；全仓隐私与密钥扫描 **CLEAN**。
  - **本地 12.25 实站端到端复测（Phase 0 `http://localhost:8080` 已重建 + `8096` 在线且保留用户 `MiniMax-M4`）**：
    - **P0 #1 实测**：临时商品初始库存 `10` → 专口调库 `10 → 7` → 仅改商品名保存（带最新 `item_modified`）库存仍为 `7` 且零 `Stock Entry` 产生；实测命中 `422 STOCK_ADJUSTMENT_SEPARATED`、`409 ITEM_CONFLICT`、`409 STOCK_CONFLICT`、`422 INVALID_TARGET_QTY`（空值）、`422 ZERO_STOCK_CONFIRM_REQUIRED`、`403 INVENTORY_EDIT_FORBIDDEN`（业务员与财务采购负责人）及带二次确认清零成功（临时商品与流水已清理归零）。
    - **P0 #2 实测**：12.25 锁仓订单 `SAL-ORD-2026-00012`（`1225-IMPA-610101` 需求 `15`、已锁仓 `15`、剩余自由库存 `45`）经实站 `backorders` + `stock` + `calculate_shortage` 实返 `ownLockedQty=15, unreservedDemandQty=0, fulfillableQty=15, shortageQty=0, remainingFreeAfterFill=45`。
    - **P0 #4 实测**：实站创建报价单、销售订单、采购订单三类草稿均实返 `lineNo=1` 与 `lineId`，经 `build_approval_analysis` 零 `KeyError` 且三者全部如实输出 `PENDING_VERIFICATION`、`estimatedMarginPct=None`，采购单零销售 95 折方案；模拟分析内部异常时 `draftSaveResult.saved=True` 与 `aiAnalysisResult.status="failed"` 完整解耦且带防重提示（3 张临时演练草稿已清理）。
    - **[validate-enterprise-site.py](../scripts/validate-enterprise-site.py)** 复查：`ok=true`（1 公司 / 4 自定义企业岗位 / 8 账号 / 9 审批流 / 12.25 全部用例完整无污损）。
  - **Orca 真实浏览器验收（`http://localhost:8080/desk/hardware-inventory`，应用控制台 0 报错）**：
    - 管理员态：行内「编辑」数量列只读提示「调库请点右侧“调库”」（无 `input[data-field="qty"]`）；点击「调库」弹窗实时展示 `现存 60 / 锁仓 15 / 出库未核算 0 / 可用 45` 及初开中性预览「目标数量与当前实时现存一致，无需调整」，留空拦截、输入 `0` 显示高危清零提醒并弹出二次确认框（测试后取消未改库）；
    - 只读业务员态：顶部显示「当前岗位仅查看库存」，全部 50 行「🔒 编辑」「🔒 调库」与顶部新增/建仓按钮合计 `102/102` 均为 `disabled` 锁定态。
  - **后续状态**：Batch 1 已本地提交为 `9b733a8`。Batch 2 已获批准，见上方集成记录。

### 2026-12-26 CR-012 方案 A（采销红字账务合并进「采购发票 / 销售发票」，保留实物退货入口）完成全链路验收

- **分工回执**：
  - **后端核查与回归测试 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（`task_fbd2ab74eecd` / `ctx_bf0566a13716` / `structworker_ee290fe5-3806-4e63-8653-26aa663afd06`）。全面审计 [workbench.py](../apps/erpnext_zh/erpnext_zh/workbench.py)、[printing.py](../apps/erpnext_zh/erpnext_zh/printing.py)、[enterprise_roles.py](../apps/hardware_erp/hardware_erp/enterprise_roles.py)、[approval.py](../apps/hardware_erp/hardware_erp/approval.py)、[business_api.py](../apps/hardware_erp/hardware_erp/business_api.py) 与 `agent_service`，确认生产 Python 代码对红字发票（`is_return=1`）权限、审批、打印与查询零缺口，并在 [test_workbench.py](../scripts/test_workbench.py)、[test_enterprise_roles.py](../scripts/test_enterprise_roles.py)、[test_business_api.py](../scripts/test_business_api.py)、[test_agent_batchB.py](../agent_service/tests/test_agent_batchB.py) 补齐四套后端回归单测。
  - **导航配置与全链路集成验收（协调者）**：完成 [workbench_catalog.json](../apps/erpnext_zh/erpnext_zh/workbench_catalog.json) 移除 `purchase-credit`（「采购退货账务」）与 `sales-credit`（「销售贷项」）并放开 `purchase-invoice` / `sales-invoice` 默认筛选（`filters: {}`），保留 `purchase-return` / `sales-return`；重建 Phase 0 镜像并完成实站红字发票闭环演练与 Orca 浏览器实测。
- **实站演练同步顺手根治的关联缺陷**：实测从默认业务公司新建 `Purchase Invoice` 时，捕获 CR-011 停用英文演示仓 `Stores` 后 `Stock Settings.default_warehouse` 与 2,525 条 `Item Default.default_warehouse` 仍指向已停用 `Stores` 导致默认带仓报错；已在实站及 [cleanup-and-seed-1225.py](../scripts/cleanup-and-seed-1225.py) 同步全部切换至启用的 `主仓库`。
- **实测结果（全部退出 0，隐私扫描 CLEAN）**：
  - **离线全量门禁**：`unittest` **134 passed**、`pytest` **179 passed**（1 条 Starlette 弃用警告）、`node --test` **35/35 passed**、`git diff --check` 0 告警。
  - **本地实站红字发票闭环演练（演练单据已自动清理归零）**：`finance_purchase_lead` 创建正常采购发票并批准 → 由原单创建红字借项通知单（`is_return=1`, `update_stock=0`）并批准 → 统一采购发票列表同时返回正常单与红字单，且 `finance_purchase_lead` 提交 `update_stock=1` 仍被硬拒；`director` 创建正常销售发票与红字贷项通知单并批准，统一销售发票列表同时返回两张单据；随后重跑 [validate-enterprise-site.py](../scripts/validate-enterprise-site.py) 确认 12.25 站点状态 100% 完好。
  - **Orca 真实浏览器实测（`http://localhost:8080`，控制台 0 报错）**：左侧「采购管理」为 4 项（`采购订单 / 采购入库 / 采购发票 / 采购退货`），「销售管理」为 5 项（`销售报价 / 销售订单 / 销售出库 / 销售发票 / 销售退货`）；点击「采购发票 / 销售发票」均无隐藏筛选（`filters: []`），点击「采购退货 / 销售退货」仍正确带出 `is_return = 1` 与「从原单办理退货」引导。

### 2026-12-25 v2.1 CR-011（本地业务站清理旧测试数据、修复「用户」列表渲染崩溃根因、净化角色/用户/权限页、新增本地独立管理员账号与重建 12.25 全链路测试用例）完成验收

- **关键根因修复与核心交付（公仓零 PII / 零明文口令入库）**：
  1. **根治「基础信息 → 用户」空白看不到员工账号的真实缺陷**：在实站浏览器逐页核查中捕获，早期 [phase0-localize.py](../scripts/phase0-localize.py) 生成的 21 条 `简体中文列表名称-*` 客户端脚本对非标题列（如 `User.name` 邮箱地址）返回未包裹 HTML 标签的纯文本，触发 Frappe v16 `list_view.js` 列宽计算将邮箱当成 jQuery 选择器抛出 `Syntax error, unrecognized expression` 并中断整页行渲染。已精准修复为「标题列返回纯文本、非标题字段列返回 `<span class="ellipsis">...</span>`」，并通过原生 `Property Setter`（`User-username-in_list_view=1`）在「用户」列表直接展示登录用户名。
  2. **先备份后清理旧测试数据**：清理前已在容器本地完成完整站点快照备份（`20261225_235745-frontend-database.sql.gz` 等 4 份文件）。随后通过新增幂等脚本 [cleanup-and-seed-1225.py](../scripts/cleanup-and-seed-1225.py) 调用 ERPNext v16 原生 `Transaction Deletion Record`（`process_in_single_transaction=1`）物理清理 2 家旧测试公司（`Phase Zero Hardware Trading Demo`、`R1合成发布验证公司`）、7 家旧测试客户、5 家旧测试供应商、26 个旧测试商品、2 套旧 R1 价目表、旧 `R1合成客户组`、9 个旧 `R1*` 角色、14 个旧 `p0.*`/`r1.*` 测试用户及所有者批准移除的早期历史个人测试账号；将 9 条活跃审批流升级净化为纯中文企业审批流（`企业采购订单审批` 等 9 条），**完整保留 2,519 条正式五金商品主档、32 条正式期初盘点草稿及底层 48 个 ERPNext/Frappe 内置系统角色**。
  3. **独立本地管理员与 7 位员工共 8 账号全量同步**：扩展 [enterprise_roles.py](../apps/hardware_erp/hardware_erp/enterprise_roles.py) 支持 `system_admin`（授予全业务与系统管理权限、免审直改商品库存与 Agent/MCP 治理权），经 `.gitignore` 忽略的本机私有清单同步本地管理员与全部 7 名员工账号（共 8 个可见系统用户）；[workbench_catalog.json](../apps/erpnext_zh/erpnext_zh/workbench_catalog.json) 为「角色」附带 `is_custom=1`、「用户」附带 `enabled=1, user_type=System User` 默认聚焦筛选；[workbench_list.js](../apps/erpnext_zh/erpnext_zh/public/js/workbench_list.js) 同步纳入 `User`/`Role`；[AgentPermissionsPanel.tsx](../agent_web/src/components/agent/AgentPermissionsPanel.tsx) 默认聚焦展示 4 个企业岗位与系统管理员。
  4. **新建 12.25 全链路测试用例集（全部挂在默认主业务公司下）**：3 家 `1225测试客户`（分别绑定一档价/二档价/零售价，客户组为标准 `Commercial`/`Individual`）、2 家 `1225测试供应商`（`Hardware`）、6 个含完整 IMPA 码/中英文名/简名/规格/型号/品牌/计数单位/13% 含税价/金额与多级分档价的 `1225-IMPA-*` 商品（双仓 `主仓库`/`电商仓库` 合规原生过账入库，停用 4 个零库存英文演示仓），外加 6 组开箱即测单据（报价草稿 `SAL-QTN-2026-00017`、已批销售单+锁仓 `SAL-ORD-2026-00012`、已批销售单+出库草稿 `SAL-ORD-2026-00013` / `MAT-DN-2026-00010`、已批采购单+入库草稿 `PUR-ORD-2026-00050` / `MAT-PRE-2026-00012`、待财务采购负责人审批采购单 `PUR-ORD-2026-00051`、待主管审批销售单 `SAL-ORD-2026-00014`）。
- **变更文件清单**：[enterprise_roles.py](../apps/hardware_erp/hardware_erp/enterprise_roles.py)、[enterprise-staff.example.json](../phase0/enterprise-staff.example.json)、[workbench_catalog.json](../apps/erpnext_zh/erpnext_zh/workbench_catalog.json)、[workbench_list.js](../apps/erpnext_zh/erpnext_zh/public/js/workbench_list.js)、[AgentPermissionsPanel.tsx](../agent_web/src/components/agent/AgentPermissionsPanel.tsx)、[phase0-localize.py](../scripts/phase0-localize.py)、[cleanup-and-seed-1225.py](../scripts/cleanup-and-seed-1225.py)（新增）、[validate-enterprise-site.py](../scripts/validate-enterprise-site.py)（新增）、[test_enterprise_roles.py](../scripts/test_enterprise_roles.py)、[test_workbench.py](../scripts/test_workbench.py)、[test_agent_timeline.js](../scripts/test_agent_timeline.js)、[v1-v2-产品需求规格说明书.md](./01-需求与设计/v1-v2-产品需求规格说明书.md)。
- **实测结果（全部退出 0，隐私扫描 CLEAN）**：
  - **离线自动化与构建门禁**：`unittest discover -s scripts`（**129 passed**）、`pytest -q agent_service/tests`（**177 passed**，1 条 Starlette 弃用提示）、`node --check workbench_list.js`、`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**33/33 passed**）、`npm --prefix agent_web run build`（55 modules，0 报错）、`git diff --check`（0 告警）；全仓及新增脚本 PII/密码扫描 **0 命中**。
  - **本地实站 API 全链路验收（[validate-enterprise-site.py](../scripts/validate-enterprise-site.py)）**：`ok=true`，实测确认 **1 家业务公司**、**4 个自定义企业岗位**、**0 个残留 R1 角色**、**8 个可见系统账号全部 `username+password` 登录与 CR-010 权限/锁控校验通过**（`sales_purchase_clerk × 4`、`warehouse_manager × 1`、`finance_purchase_lead × 1`、`director × 1`、`system_admin × 1`）、**3 家 1225 客户 / 2 家 1225 供应商 / 6 个 1225 商品 / 9 条纯企业审批流**，`1225-IMPA-610101` 锁仓 `15.0`（可用 `45.0`）、`1225-IMPA-610312` 已出库未核算 `8.0`、`1225-IMPA-610418` 已入库未核算 `30.0`（去重精确），待审采销单各就绪；`agent_service`（`8096`）在线且保留既有模型配置。
  - **Orca 真实浏览器实测（直接使用独立本地管理员账号登录，控制台 0 报错）**：依次核实 `基础信息 → 用户`（首页完整渲染全部 8 个账号且直接展示 `username`、零裸露 HTML 标签）、`基础信息 → 角色`（默认仅展示 4 个企业岗位）、`基础信息 → 公司`（仅 1 家）、`基础信息 → 审批流程`（9 条纯中文企业流程）、`基础资料 → 客户/供应商`（仅 1225 最新数据、客户组无 `R1` 残留）、`库存管理 → 商品库存`（1225 商品 22 列含税价/金额/锁仓/未核算精确呈现且管理员可直改）。
  - **待所有者确认**：CR-011 已全部完成本地实施与实测（未执行 `git commit` / `git push`），待您使用新配置的本地管理员与 7 位员工账号实机试用 12.25 用例后决定是否执行本地提交（注：默认业务站已清除 P0/R1 夹具，后续如需复跑 P0/R1 生命周期回归仍在独立 `18081` 站执行；公网部署前必须强制更换初始弱口令）。

### 2026-12-25 v2.1 CR-010（移除「基础资料 → 商品分类」与「库存管理 → 库存状况表－商品库存」冗余菜单 + 「商品库存」台账全量双态权限锁控）完成验收

- **分工回执（Orca Orchestration Run `run_64f5dd2caf04`）**：
  - **指定全栈 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（`task_facacb1f9203` / `ctx_0366cf1f82cd` / `structworker_1367bbc0-14b1-4f0f-a93a-f59efdc40519`），严格在授权 9 个文件内完成：[inventory_control.py](../apps/hardware_erp/hardware_erp/inventory_control.py)、[workbench_catalog.json](../apps/erpnext_zh/erpnext_zh/workbench_catalog.json)、[hardware_inventory.js](../apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js)、[workbench.css](../apps/erpnext_zh/erpnext_zh/public/css/workbench.css)、[test_inventory_control.py](../scripts/test_inventory_control.py)、[test_enterprise_roles.py](../scripts/test_enterprise_roles.py)、[test_ui_i18n.js](../scripts/test_ui_i18n.js)、[test_agent_timeline.js](../scripts/test_agent_timeline.js)、[test_workbench.py](../scripts/test_workbench.py)。
  - **实站验证中发现并现场修复的缺陷（总负责人完成）**：实测非 `Administrator` 的 4 个企业岗位调用「下载 Excel」时被旧 `Product Inventory` 报表角色名单拦截 `403`；已修复 [product_inventory.py](../apps/erpnext_zh/erpnext_zh/hardware_workbench/report/product_inventory/product_inventory.py) 直接按原生 `Stock Ledger Entry` `export` 权限校验并导出 22 列 Excel，同时在 [enterprise_roles.py](../apps/hardware_erp/hardware_erp/enterprise_roles.py) 为 `仓库负责人` 补齐 `Stock Ledger Entry.export=1` 并重跑 `configure-enterprise-roles.py --apply`。
- **核心交付**：
  1. **菜单精简（底层数据与 Excel 导出零破坏）**：从左侧导航栏与工作台卡片移除 `基础资料 → 商品分类` 与 `库存管理 → 库存状况表－商品库存`（「库存管理」首位唯一保留 `商品库存`）；「＋ 新增商品」弹窗去除「商品分类」下拉，后端自动回退默认叶子分类；保留底层 `Item Group` 与 `download_inventory` 22 列 Excel 导出接口。
  2. **「商品库存」台账全量双态权限锁控（前后端双重强执）**：仅 **管理员（`Administrator`）、主管（`企业主管`）、仓库负责人（`仓库负责人` / 兼容库存角色）** 处于可编辑态；其他所有员工（明确含 `业务员` 及 `财务与采购负责人`）打开「商品库存」可正常搜索、筛选、翻页、查看明细，但 **「🔒 ＋ 新增商品」「🔒 ＋ 新建仓库」与每行「🔒 编辑」按钮显式渲染为锁定禁用态（`disabled` + `.hw-inv-btn-locked`）**、双击行无反应、钻取弹窗不开放释放锁仓，且后端 `save_inventory_row`（无论是否改数量）与 `create_warehouse` 统一硬拒 `403 INVENTORY_EDIT_FORBIDDEN`。
- **实测结果**：
  - **自动化回归（全部退出 0）**：`unittest discover -s scripts`（**127 passed**）、`pytest -q agent_service/tests`（**177 passed**，1 条 Starlette 弃用警告）、`node --check hardware_inventory.js`、`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**32/32 passed**）、`phase0-validate-workbench.py`（9 角色 PASS）、`git diff --check`（0 告警）；全仓 PII/密钥扫描 **CLEAN**。
  - **本地隔离实站 API 与 Orca 浏览器四岗位实测（`http://localhost:8080`，控制台 0 报错）**：
    - 菜单核实：`基础资料` 已无 `商品分类`、`库存管理` 首位唯一 `商品库存`（已无 `库存状况表－商品库存`）；
    - Excel 22 列实测：`director` / `finance_purchase_lead` / `warehouse_manager` 均返回 `HTTP 200`（22 列精确表头），`sales_purchase_clerk` 正确拦截 `403`；
    - 四岗位界面与接口实测：`sales_purchase_clerk` 与 `finance_purchase_lead` 均显示「当前岗位仅查看库存」、搜索「扳手」秒出 3339 行、「🔒 ＋ 新增商品」「🔒 ＋ 新建仓库」「🔒 编辑」全部 `disabled` 锁定且双击无触发，直调 `save_inventory_row`（不改数量仅改简名）与 `create_warehouse` 均返 `403`；`director` 与 `warehouse_manager` 全部解锁，主管无分类新建商品自动归入默认叶子分类并直接过账 `Stock Entry(docstatus=1)`（临时演练品已清理停用），「＋ 新增商品」弹窗核实无「商品分类」字段且控制台 0 报错。
  - **待所有者决策**：CR-009 与 CR-010 目前均已完成本地实测，待您实机体验后决定是否统一或分批执行本地 `git commit`（未推送）。

### 2026-12-25 v2.1 CR-009（企业四岗位权限体系、采销分工审批流、主管免审直改与本地脱敏人员账号初始化）完成验收；CR-008 已本地提交（`ee932e9`）

- **CR-008 本地提交**：已完成提交 `ee932e9`（33 个文件，未推送；保留未追踪 `output/` 样本清单不动）。
- **CR-009 并行分工回执（Orca Orchestration Run `run_64f5dd2caf04`）**：
  - **后端 + 四岗位审批守卫 + Agent 权限 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（`task_64df0a18f625` / `ctx_ad632818e7f8` / `structworker_eeaeecd6-e7d0-4610-a155-cccae4c0e5f8`），严格在授权 11 个文件内完成：[enterprise-staff.example.json](../phase0/enterprise-staff.example.json)、[enterprise_roles.py](../apps/hardware_erp/hardware_erp/enterprise_roles.py)、[approval.py](../apps/hardware_erp/hardware_erp/approval.py)、[inventory_control.py](../apps/hardware_erp/hardware_erp/inventory_control.py)、[configure-enterprise-roles.py](../scripts/configure-enterprise-roles.py)、[auth.py](../agent_service/app/auth.py)、[registry.py](../agent_service/app/agent/registry.py)、[permissions.py](../agent_service/app/agent/permissions.py)、[test_enterprise_roles.py](../scripts/test_enterprise_roles.py)、[test_inventory_control.py](../scripts/test_inventory_control.py)、[test_agent_batch0.py](../agent_service/tests/test_agent_batch0.py)。
  - **前端工作台与权限治理页适配 Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（`task_249a9c6459f1` / `ctx_ed0573aead42` / `structworker_9e74a617-1708-4f4d-b21e-2398872f1bfd`），严格在授权 7 个文件内完成：[workbench.py](../apps/erpnext_zh/erpnext_zh/workbench.py)、[hardware_inventory.js](../apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js)、[AgentPermissionsPanel.tsx](../agent_web/src/components/agent/AgentPermissionsPanel.tsx)、[zhLabels.ts](../agent_web/src/utils/zhLabels.ts)、[test_workbench.py](../scripts/test_workbench.py)、[test_ui_i18n.js](../scripts/test_ui_i18n.js)、[test_agent_timeline.js](../scripts/test_agent_timeline.js)。
  - **集成协调、R1 预检兼容、私有清单落盘与四岗位实测**：总负责人 `Antigravity Gemini Neon XHigh` 完成 [.gitignore](../.gitignore) 屏蔽 `phase0/*.local.json`、`phase0/local-*.json`、[phase0-configure-access.py](../scripts/phase0-configure-access.py) 企业过渡规则分离保留（对 P0/R1 保持 100% 严格等长比对）、本机受忽略的 7 账号私有清单落盘与初始化、Phase 0 重建、热重启 `8096` 及四岗位实站/浏览器全链路交叉验收。
- **核心交付（DEC-028，零公仓 PII 泄露）**：
  1. **企业四岗位权限与分工审批闭环**：在真实业务公司落盘 **`业务员`**（4 人，采销草稿处理、无审批权、禁改库存）、**`仓库负责人`**（1 人，仓储入出库确认、锁仓与库存调整）、**`财务与采购负责人`**（1 人，全系统权限 + 全部采购/财务审批归口、库存数量严格只读防改）与 **`企业主管`**（1 人，全系统权限 + 全部销售审批归口 + 库存台账免审直改即时过账特权），增量同步 9 张活跃 Workflow 并开启 `allow_login_using_user_name=1` 拼音用户名登录；
  2. **服务端多重防越权守卫**：`approval.py` + `enterprise_roles.py` + `inventory_control.py` 协同拦截业务员越权审批/改库存、财务采购负责人审批销售或通过库存单据/带库存发票改库存、主管审批采购单；`P0` 与 `R1合成发布验证公司` 既有 9 角色审批守卫零破坏；
  3. **工作台与 Agent 四维权限同步**：`workbench.py` 与 `hardware_inventory.js` 精确渲染三态权限徽标与菜单可见性；`agent_service` 注册 4 个企业新岗位（共 11 岗位）并在 `AgentPermissionsPanel.tsx` 将 4 企业岗位置顶纯中文展示。
- **实测结果**：
  - **全量离线自动化回归（全部退出 0）**：`unittest discover -s scripts`（**123 passed**）、`pytest -q agent_service/tests`（**177 passed**，1 条 Starlette 弃用警告）、`node --check` 语法零错、`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**30/30 passed**）、`npm --prefix agent_web run build`（55 modules，0 报错）、`validate-v1-batch.py --all`（Batch 1–6 PASS）、`validate-v2-batch.py --all`（Batch 1–6 PASS）、`git diff --check`（0 告警）；全仓 diff 隐私/密钥扫描 **CLEAN**（0 员工姓名/账号/密码入库）。
  - **本地隔离实站与四岗位交叉验证（Phase 0 `http://localhost:8080` + 热重启 `8096`）**：
    - `configure-enterprise-roles.py` 审计 → `--apply`（`roles=4, pages=3, workflows=9, users=7, username_login=1, permissions=168`）→ 二次只读幂等复核全部 `changes=0`；
    - `phase0-configure-access.py` 只读审计 `changed=[]`；`phase0-validate-release-access.py --exercise`：**24 cases / 54 checks PASS**（R1 零回归）；
    - **9/9 项四岗位实站交叉验收全绿**（演练单据与商品已清理停用）：7 个拼音账号全部直接登录成功 → 4 岗位工作台上下文与 `settings` 边界正确 → 4 岗位库存模式精准匹配 → 主管免审直改新建商品并直接过账 `Stock Entry(docstatus=1)` → 财务采购负责人（虽含 `System Manager`）改库存返 `403` 且建 `Stock Entry` 被拒、业务员改库存返 `403` → 仓库负责人确认入库单批准与撤销通过 → 采购订单仅财务采购负责人可批撤（业务员/仓管/主管均被拒）→ 销售订单仅主管可批撤（业务员/仓管/财务采购负责人均被拒）→ `/agent-api` 四岗位同源鉴权实测通过（主管 36/36 admin、财务采购负责人 36/36 admin、仓库负责人 25/36 非 admin `policy=403`、业务员 35/36 非 admin `sandbox=False` `policy=403`）。
  - **真实浏览器实测（Orca 内置浏览器 `1440×900`，控制台 0 报错）**：
    - 依次用 4 个岗位真实拼音账号登录打开 `/desk/hardware-inventory`：业务员显示「当前岗位仅查看库存」（无新增/新建仓/编辑/基础信息）；仓库负责人显示「仓库负责人 · 可管理库存」（可编辑/新增/建仓、无基础信息）；财务与采购负责人显示「当前岗位仅查看库存」（有基础信息菜单但库存数锁定只读）；主管显示「主管免审直改库存」（全按钮与基础信息齐全）；
    - 打开「智能助手权限与自动化」页实测 4 个企业岗位（`企业主管` → `财务与采购负责人` → `仓库负责人` → `业务员`）置顶按序渲染且 4 条中文职责副标题齐全，控制台 0 报错。
  - **待所有者确认**：请用 4 类拼音账号在本机实测登录与业务审批流转，验收满意后决定是否将 **CR-009** 做本地 `git commit`（公网部署 Phase 1 前务必强制修改初始弱密码）。

### 2026-12-25 v2.1 CR-008（库存商品台账可编辑重构 + 双仓/IMPA码/13%含税价/计数单位/多级价格置末 + 销售订单锁仓与已出入库未核算控制）完成验收；CR-009（企业四岗位权限与审批体系）已入 PRD 待批

- **架构决策（DEC-027）与所有者边界确认**：
  - 严格落地 2026-12-25 所有者拍板边界：**库存表修改数量仅限「主管（免审直改，后台走原生 `Stock Entry` 即时提交留痕 SLE）」与「仓库负责人（仓储合规管理）」；其他所有岗位（明确含拥有全系统权限的财务与采购负责人及业务员）一律禁止修改库存数量（后端 `403 INVENTORY_EDIT_FORBIDDEN`）**；
  - 岗位与审批体系改造已按公仓脱敏红线（`DEC-007`，零真实姓名/账号/密码入库）完整写入 PRD **CR-009**，排期为下一步开发。
- **并行分工回执（Orca Orchestration Run `run_64f5dd2caf04`）**：
  - **后端 + 锁仓守卫 + 报表与接口 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（`task_223afc71dcf6` / `ctx_9009974c558e` / `structworker_eb962b41-c97d-4e01-8e7e-3ee088b0243f`），严格在授权 15 个后端文件内完成：[trade_fields.py](../apps/hardware_erp/hardware_erp/trade_fields.py)、[inventory_control.py](../apps/hardware_erp/hardware_erp/inventory_control.py)、[configure_inventory_control.py](../apps/hardware_erp/hardware_erp/patches/configure_inventory_control.py)、[patches.txt](../apps/hardware_erp/hardware_erp/patches.txt)、[hooks.py](../apps/hardware_erp/hardware_erp/hooks.py)、[approval.py](../apps/hardware_erp/hardware_erp/approval.py)、[business_api.py](../apps/hardware_erp/hardware_erp/business_api.py)、[product_inventory.py](../apps/erpnext_zh/erpnext_zh/hardware_workbench/report/product_inventory/product_inventory.py)、[phase0-configure-inventory-control.py](../scripts/phase0-configure-inventory-control.py)、[tools_b.py](../agent_service/app/agent/tools_b.py)、[erpnext.py](../agent_service/app/erp/erpnext.py)、[synthetic.py](../agent_service/app/erp/synthetic.py)、[test_inventory_control.py](../scripts/test_inventory_control.py)、[test_business_api.py](../scripts/test_business_api.py)、[test_agent_batchB.py](../agent_service/tests/test_agent_batchB.py)。
  - **前端可编辑台账 + 锁仓 UI Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（`task_01483a45ade1` / `ctx_18ac309e9fad` / `structworker_7c0a9df8-c9a7-476f-aeab-7d8fc1b9bbf2`），严格在授权 13 个前端文件内完成：[hardware_inventory/](../apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/)（`__init__.py`、`hardware_inventory.json`、`hardware_inventory.js`）、[workbench_catalog.json](../apps/erpnext_zh/erpnext_zh/workbench_catalog.json)、[product_inventory.js](../apps/erpnext_zh/erpnext_zh/hardware_workbench/report/product_inventory/product_inventory.js)、[trade_forms.js](../apps/erpnext_zh/erpnext_zh/public/js/trade_forms.js)、[workbench.js](../apps/erpnext_zh/erpnext_zh/public/js/workbench.js)、[workbench.css](../apps/erpnext_zh/erpnext_zh/public/css/workbench.css)、[erp_v2_theme.css](../apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css)、[zhLabels.ts](../agent_web/src/utils/zhLabels.ts)、[test_ui_i18n.js](../scripts/test_ui_i18n.js)、[test_phase0_form_display.js](../scripts/test_phase0_form_display.js)、[test_agent_timeline.js](../scripts/test_agent_timeline.js)。
  - **集成协调、共享桥接修复、重建镜像与全链路实测**：总负责人 `Antigravity Gemini Neon XHigh` 完成 [workbench.py](../apps/erpnext_zh/erpnext_zh/workbench.py)（新增 `page` 菜单项 `Item`+`Warehouse` 读权限校验）、[workbench_data_tools.js](../apps/erpnext_zh/erpnext_zh/public/js/workbench_data_tools.js)（`page` 项「打开工作台」适配）、Phase 0 镜像重建与迁移、双仓/单位/锁仓幂等落盘、15 项实站端到端验证及 Orca 浏览器实测。
- **核心交付**：
  1. **可编辑「商品库存」主工作台与报表/Excel 统一表头**：表头严格为 `仓库 / IMPA码 / 商品名称 / 简名 / 英文名称 / 规格 / 型号 / 品牌 / 数量 / 单位 / 含税单价 / 金额 / 锁仓数量 / 已出库未核算 / 已入库未核算 / 可用数量 / 零售价 / 预设售价1..5(+)`（多级价格置于表尾），支持全字段行内编辑与「＋ 新增商品」/「＋ 新建仓库」弹窗；默认业务公司幂等落盘 **`主仓库`** 与 **`电商仓库`**，补齐并置顶计数单位 `只/件/套/副/对/把/支/根/片/块/张` 等，13% 含税单价与 `金额 = Decimal(数量) × Decimal(含税单价)` 实时联动，IMPA 码支持检索与启用商品唯一性校验。
  2. **销售订单硬锁仓 + 已出入库未核算去重防双扣控制**：启用 ERPNext v16 原生 `Stock Reservation Entry`（支持自动锁仓、部分锁仓、取消锁仓与采购到货补锁）并叠加 `hardware_erp.inventory_control` 服务端防抢仓守卫；草稿出库单绑定已锁仓销售单行时不与 `锁仓数量` 双扣，非绑定草稿出库单立即计入 `已出库未核算` 并扣减 `可用数量` 阻断后续抢发；采购订单未到货与绑定草稿入库单去重归入 `已入库未核算`；`Sales Order` 表单新增行级锁仓状态表与中文「锁仓 / 部分锁仓 / 取消锁仓」按钮；库存台账点击锁仓/未核算数字弹窗钻取全部关联单据并支持一键释放；同步透出到 `/api/business/v1/stock` 与 Agent/MCP `get_stock`。
- **实测结果（区分离线自动化、隔离实站与真实浏览器）**：
  - **全量离线自动化回归（全部退出 0）**：`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（**107 passed**）、`.venv-agent/bin/python -m pytest -q agent_service/tests`（**172 passed**，1 条 Starlette 弃用警告）、6 份前端 JS `node --check`（0 语法错）、`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**28/28 passed**）、`npm --prefix agent_web run build`（55 modules，0 报错）、`validate-v1-batch.py --all`（Batch 1–6 PASS）、`validate-v2-batch.py --all`（Batch 1–6 PASS）、`git diff --check`（0 告警）。
  - **本地隔离 Phase 0 ERPNext v16 实站全链路验证（`http://localhost:8080` + 热重启 `8096`）**：
    - `./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh` 退出 0；`phase0-configure-inventory-control.py --apply` 与只读复查全部通过（默认双仓/计数单位/自定义字段/锁仓设置）。
    - 既有实站门禁零回归：`phase0-validate-workbench.py`（9 角色 PASS）、`phase0-validate-stock.py`（PASS）、`phase0-validate-sales.py`（PASS）、`phase0-validate-w6-adapter.py`（10/10 PASS）、`phase0-validate-release-access.py`（24 cases PASS）。
    - **CR-008 15 项实站端到端校验全通过**（演练测试品与单据均已清理/停用归零）：默认公司双仓「主仓库 / 电商仓库」与 11 项核心计数单位就绪 → 新建临时仓通过 → 主管免审直改新建商品（IMPA `998877`, 数量 `10`, 13% 含税价 `113.00`, 3 档售价）直接过账 `MAT-STE-2026-00004`（`docstatus=1`, `amount=1130.00`, 原生 `SLE valuation_rate=100.0`）→ 重复 IMPA 码拦截 → 行内编辑改价改量（`12 × 226 = 2712.00`）直接过账 → `r1.sales` 改库存被硬拒 `403`、`r1.stock` 为 `warehouse_manager` 非直改 → `SO-A` 锁仓 `7/10` 剩可用 `3` → 绑定 `SO-A` 的草稿 `DN-A(7)` 去重不双扣（可用仍为 `3`）→ 非绑定 `DN(5)` 抢仓硬拦截 → 非绑定草稿 `DN-C(2)` 计入 `已出库未核算=2` 且可用降至 `1` → 第二张草稿 `DN(2)` 超可用 `1` 被硬拦截 → `PO-D(20)` + 绑定草稿 `PR-D(8)` 精准计 `已入库未核算=20`（`draft_in=8 + pending_po=12` 无叠加）→ 钻取明细接口齐全 → `/api/business/v1/stock` 返回全部新字段 → `download_inventory` Excel 第 1 行 22 列顺序精确且多级价格在表尾 → 部分锁仓（`4/6`）与取消锁仓（释放后可用恢复）均通过。
  - **真实浏览器实测（Orca 内置浏览器 `1440×900`，控制台 0 报错）**：
    - 打开 `/desk/hardware-inventory`：左侧「库存管理 → 商品库存」高亮；表头 23 列（22 业务列 + 粘性操作列）顺序 100% 精确，表头与首行 `maxLeftDiff=0`、`maxWidthDiff=0`，仓库下拉置顶「主仓库」「电商仓库」，绿标显示「主管免审直改库存」，`orbs=0`；
    - 实点行内「编辑」：10 个可编辑主字段 + 6 个多级价格输入框正常展开，单位第一分组「常用计数单位」置顶 `只/件/套/副/对/把/支/根/片/块/张` 等，实测改数量 `5` × 含税单价 `113` 实时联动显示 `565.00`；实点「＋ 新增商品」弹窗 18 个标签齐全；
    - 打开 `/desk/sales-order/SAL-ORD-2026-00003`：实测「行级锁仓与可用库存状态」12 列表格及「锁仓（预留库存）」「部分锁仓」「取消锁仓」操作按钮完整渲染。
  - **待所有者确认与下一步**：
    1. 请在 `http://localhost:8080/desk/hardware-inventory` 上手体验「商品库存」可编辑台账与销售订单锁仓闭环；
    2. 确认后决定是否将 **CR-008** 做本地 `git commit`，以及是否批准启动下一步 **CR-009**（企业 4 岗位体系、采销分工审批流与基于 `.gitignore` 本地私有清单的 7 名成员账号初始化）。

### 2026-12-23 v2.1 CR-007（全站订单/单据列表固定列宽与超长省略号截断 + 前后端彻底移除悬浮对话抽屉与悬浮窗/悬浮球）完成验收与分批本地提交

- **分工回执（Orca Orchestration Run `run_6fede73b6c01`）**：
  - **前端与 ERPNext 展示层 Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（首轮 `task_e9553c1eb7b4` / `ctx_f46873adc204` + 实站浏览器验收 4 项边界收尾 `task_42637fe2ee5c` / `ctx_9e308ae5d004` / `structworker_137793e0-39bb-4b47-859d-872dc8e30859`），严格在授权 12 个文件内完成：[erp_v2_theme.css](../apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css)、[copilot_embed.js](../apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js)、[agent_ghost_cursor.js](../apps/erpnext_zh/erpnext_zh/public/js/agent_ghost_cursor.js)、物理删除 `FloatingDrawerView.tsx` 与 `FloatingOrb.tsx`、改造 [App.tsx](../agent_web/src/App.tsx)、[TopStatusBar.tsx](../agent_web/src/components/TopStatusBar.tsx)、[UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx)、[AgentChatWorkspace.tsx](../agent_web/src/components/agent/AgentChatWorkspace.tsx)、[tokens.css](../agent_web/src/styles/tokens.css)、[session.tsx](../agent_web/src/state/session.tsx)、[test_agent_timeline.js](../scripts/test_agent_timeline.js)。
  - **后端 `410` 拦截、Phase 0 重建、全量回归、9 页浏览器逐页实测与分批提交**：总负责人 `Antigravity Gemini Neon XHigh` 完成：[main.py](../agent_service/app/main.py)（对任意 `?embed=drawer` 返回 `410 FLOATING_DRAWER_REMOVED`）、[test_v2_batch2.py](../agent_service/tests/test_v2_batch2.py)、[test_v2_batch3.py](../agent_service/tests/test_v2_batch3.py)、[validate-v2-batch.py](../scripts/validate-v2-batch.py)。
- **核心交付**：
  1. **全站列表固定列宽 + 超长单行省略号截断（0px 错位）**：覆写 Frappe v16 高优先级 `.list-row-container` 的 `width: fit-content` 与数据行 `7px` 左右 padding，全表共享确定性 `--hw-list-min-width` 与列宽规则；对客户名称/供应商名称/往来单位与仓库名称（`customer_name`/`supplier_name`/`party_name`/`from_warehouse`/`to_warehouse`/`set_warehouse`/`warehouse` 等）分配优先宽列权重（`flex: 2 1 0px; width: 0; min-width: 168px`），首列 `.list-subject` 恒为 `208px`，右侧统计列 `.level-right` 为 `118px`，所有单元格内文字强制 `min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap` 并补齐悬停 `title` 全称；`copilot_embed.js` 加入冷加载即刻补丁、去重重试与首次 `cur_list` 补同步，工作台首页 `.hw-recent table` 同步设为 `table-layout: fixed`。
  2. **前后端彻底移除悬浮对话抽屉与悬浮窗/悬浮球**：物理删除 `FloatingDrawerView.tsx` 与 `FloatingOrb.tsx`，彻底移除 ERPNext 左侧栏「✦ 悬浮对话抽屉」按钮、贴边悬浮球、右侧滑出悬浮窗及全部 CSS/JS/postMessage 残留（仅保留唯一入口「★ 智能对话中枢」及 CR-006 固定左会话栏与右侧结果画布覆盖层）；后端 `main.py` 显式拦截 `?embed=drawer` 返回 `410 Gone`。
- **实测结果**：
  - **全量自动化回归（全部退出 0）**：`pytest -q agent_service/tests`（**171 passed**）、`unittest discover -s scripts`（**89 passed**）、`node --check copilot_embed.js` + `agent_ghost_cursor.js`、`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**26/26 passed**）、`npm --prefix agent_web run build`（55 modules，0 报错）、`validate-v1-batch.py --all`（Batch 1–6 PASS）、`validate-v2-batch.py --all`（Batch 1–6 PASS）、`git diff --check`（0 告警）；全仓扫描确认前后端零悬浮抽屉/悬浮球残留、零密钥/直连库泄露。
  - **实站与真实浏览器逐页验收（Orca 内置浏览器，Phase 0 `http://localhost:8080` + 热重启 `8096`）**：
    - HTTP 实测：`http://127.0.0.1:8096/?embed=drawer` 与 `http://localhost:8080/agent-app/?embed=drawer` 均返回 **`HTTP 410`**（`FLOATING_DRAWER_REMOVED`），`/agent-app/?embed=main` 返回 `HTTP 200`；
    - 9 类订单与业务单据列表页（`sales-order`、`purchase-order`、`quotation`、`delivery-note`、`purchase-receipt`、`sales-invoice`、`purchase-invoice`、`stock-entry`、`payment-entry`）实测：**9/9 页表头与所有数据行 `maxLeftDiff = 0`、`maxWidthDiff = 0`、`rowRowWidthDiff = 0`、`rightClipped = false`**，销售订单截图目测验证竖线零错位、`P0 Standard Retail Cu...` 等超长客户名与仓库名干净省略号截断；
    - 实站侧栏与独立 `8096` 验证：`orbCount = 0`、`drawerCount = 0`、左侧栏底部仅显示 `★ 智能对话中枢` 且点击打开主对话中枢正常。
  - **本地分批提交说明**：按所有者指示将本地未提交的工程与文档变更按逻辑拆分为多批本地 `git commit`（不执行 `git push`）；`output/ERP项目-源文件与业务样本清单.xlsx` 属私密业务样本清单，严格遵守 `DEC-007` 与 `AGENTS.md` 公仓脱敏红线，保留在本地工作区未纳入 Git。

### 2026-12-23 v2.1 CR-006（路线 2 先稳后切：一阶段内置多轮上下文/护栏/左侧栏永久锁定 + 二阶段标准 MCP + OpenAPI 外部智能体受控连接器与个人 PAT 治理）完成验收

- **架构决策（DEC-026）与所有者边界确认**：
  - 采纳**路线 2（先稳后切）**：先以最小代价根治内置版多轮失忆、护栏误杀和左侧「对话会话」栏跳顶三个缺陷并冻结内置大模型循环重度投入，同时交付标准 **MCP Streamable HTTP（`POST /mcp`）+ REST OpenAPI（`/api/connector/v1/*`）受控连接器**，支持 Antigravity、Codex、MiniMax Code、WorkBuddy 等外部专业智能体安全接入 ERP。
  - 按所有者 2026-12-23 明确意见：**Agent 与外部连接器调用不默认额外剥离成本底价、联系方式等业务字段**，按登录人实时 ERP 岗位权限正常返回；仅始终屏蔽系统凭据/密钥（`api_key`/`api_secret`/`erp_pat_*`/`Cookie`/`CSRF`/`Authorization`/`password`）以及管理员在权限页显式配置的岗位 `blockedFields`。
- **并行分工回执（Orca Orchestration Run `run_0722d60063ae`）**：
  - **后端 + ERPNext 接口 + 接入文档 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（`task_fa02b8acb725` / `ctx_3a90482a9e57` / `structworker_6405dde3-bd66-4315-bf4b-2692ad26cf5a`），完成授权范围内 12 个文件：[business_api.py](../apps/hardware_erp/hardware_erp/business_api.py)、[test_business_api.py](../scripts/test_business_api.py)、[runtime.py](../agent_service/app/agent/runtime.py)、[storage.py](../agent_service/app/storage.py)、[auth.py](../agent_service/app/auth.py)、[erpnext.py](../agent_service/app/erp/erpnext.py)、[connector_tokens.py](../agent_service/app/agent/connector_tokens.py)、[mcp_connector.py](../agent_service/app/agent/mcp_connector.py)、[main.py](../agent_service/app/main.py)、[test_agent_batchA.py](../agent_service/tests/test_agent_batchA.py)、[test_agent_connector.py](../agent_service/tests/test_agent_connector.py)、[外部智能体连接器接入指南.md](../docs/03-运维与集成/外部智能体连接器接入指南.md)。
  - **前端布局锁定与连接器治理页 Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（`task_09146e9a26b2` / `ctx_ad90319402b5` / `structworker_37f149f9-001e-4175-8ad3-5a54fe3b284e`），完成授权范围内 7 个文件：[tokens.css](../agent_web/src/styles/tokens.css)、[AgentChatWorkspace.tsx](../agent_web/src/components/agent/AgentChatWorkspace.tsx)、[api.ts](../agent_web/src/types/api.ts)、[client.ts](../agent_web/src/api/client.ts)、[AgentPermissionsPanel.tsx](../agent_web/src/components/agent/AgentPermissionsPanel.tsx)、[zhLabels.ts](../agent_web/src/utils/zhLabels.ts)、[test_agent_timeline.js](../scripts/test_agent_timeline.js)。
- **核心交付**：
  1. **一阶段 · 内置对话止血**：
     - [runtime.py](../agent_service/app/agent/runtime.py) 在 `model_loop()` 注入同会话滑动窗口历史对话（超长自动压缩 `conversationSummary`）及持久化 `sessionMemory`（`parentRun`、`availablePartners`、`knownEntities`、活跃工作稿/结果摘要），支持“问客户 A 本月销售额 → 直接回复 R1 合成客户”连续衔接；重写 `_apply_reply_guardrails()` 排除否定句与只读状态词误杀，保留无 `write_verified` 禁止虚假宣称已落单红线。
     - [tokens.css](../agent_web/src/styles/tokens.css) 与 [AgentChatWorkspace.tsx](../agent_web/src/components/agent/AgentChatWorkspace.tsx) 移除 `<= 1180px` 单列堆叠规则，永久锁定左侧 `.agent-session-rail`；`>= 1280px` 保持三列并排，`< 1280px` 保持两列左栏固定 + 右侧覆盖抽屉画布与点击遮罩收起。
  2. **二阶段 · 标准外部智能体连接器（MCP + OpenAPI + 个人 PAT 治理）**：
     - [business_api.py](../apps/hardware_erp/hardware_erp/business_api.py) 新增仅限本人真实浏览器会话（Cookie + CSRF）调用的 `POST/DELETE /api/business/v1/connector-credentials`（为当前登录人托管个人 Frappe API 凭据），并兼容 Frappe 原生 `Authorization: token` 非 Cookie 鉴权。
     - [connector_tokens.py](../agent_service/app/agent/connector_tokens.py) 与 [storage.py](../agent_service/app/storage.py) 实现不透明个人访问令牌 `erp_pat_*`（仅存 SHA-256 哈希、明文只显示一次、实站凭据经 `SecretVault` 加密托管绝不返给浏览器/外部客户端、每次外联实时走 `whoami` 核验 ERP 角色与启用态、滑动窗口限流 `429`、全量 `agent_connector_audit_logs`、一键吊销）。
     - [mcp_connector.py](../agent_service/app/agent/mcp_connector.py) 与 [main.py](../agent_service/app/main.py) 提供标准 MCP Streamable HTTP（`POST /mcp`，`2025-06-18` / `2025-03-26`，支持 `initialize`/`notifications/initialized`/`ping`/`tools/list`/`tools/call`/`resources/list`/`resources/read`）与 REST OpenAPI（`/api/connector/v1/{whoami,tools,tools/{id}/call,confirmations/{id}}`），复用 36 项受控工具 + `get_confirmation_status`；L3 写入强制两阶段门禁（返回 `awaiting_human_confirmation`，须本人在 ERP 确认并经原生回读 `write_verified` 才返真实单号）；L4 永不暴露；外部 PAT 严禁访问策略、令牌管理与人工确认决策接口（`403`）。
     - [AgentPermissionsPanel.tsx](../agent_web/src/components/agent/AgentPermissionsPanel.tsx) 新增纯中文「外部智能体连接器」标签页（MCP 地址与配置复制、个人令牌签发/吊销、外部待确认草稿核验队列、外联审计日志），并配套输出 [外部智能体连接器接入指南.md](../docs/03-运维与集成/外部智能体连接器接入指南.md)。
- **实测结果（严格区分离线自动化、本地隔离实站、真实浏览器与待验收项）**：
  - **全量自动化回归（全部退出 0）**：
    - `.venv-agent/bin/python -m pytest -q agent_service/tests`：**170 passed**（含 `test_agent_batchA.py` 与 `test_agent_connector.py` 57 项专项，仅 1 条 Starlette 弃用警告）；
    - `.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`：**89 passed**；
    - `node --check apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js` + `node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`：**25/25 passed**；
    - `npm --prefix agent_web run build`：**0 报错**（57 modules）；
    - `.venv-agent/bin/python scripts/validate-v1-batch.py --all`：**v1 Batch 1–6 PASS**；`.venv-agent/bin/python scripts/validate-v2-batch.py --all`：**v2 Batch 1–6 PASS**；
    - `git diff --check`：**0 告警**；原有 4 项无关本地未提交改动严格保留，未提交或推送。
  - **本地隔离实站端到端验证（Phase 0 ERPNext v16 `http://localhost:8080` + 热重启 `8096` `agent_service`）**：
    - `./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh` 退出 0（`erpnext 16.33.0`、`hardware_erp 0.1.0`、`erpnext_zh 0.1.1` 健康）。
    - **40/40 项实站 MCP / OpenAPI / 两阶段确认 / 吊销端到端校验全通过**：实站 Cookie+CSRF 签发只读与草稿 PAT（零 Frappe 原始密钥泄露）→ 直连 `http://127.0.0.1:8096/mcp` 与 Nginx 同源 `http://localhost:8080/agent-api/mcp` 均通过 `initialize (2025-06-18)` / `202` / `ping` → `tools/list`（只读态 35 项、零 L3 写工具、零 L4）→ `resources/read erp://whoami` → `find_partner(R1合成客户)` 与 `query_erp_report(Sales Order, submitted)` 返回真实 `source="erpnext"` 3 行 → REST OpenAPI 读通 → 外部 PAT 访问治理/决策接口全部 `403` → 两阶段草稿：`prepare_draft` → `validate_draft` → `create_draft` 返回 `awaiting_human_confirmation`（零直接写入）→ 浏览器登录态确认落盘 `SAL-QTN-2026-00017` 并经原生回读 `verified=True` → `get_confirmation_status` 拿回真实单号与 `/app/quotation/SAL-QTN-2026-00017`（测试草稿随后已清理 `HTTP 202`）→ 外联审计落库 → 吊销 PAT 后立即返回 `401`。
  - **真实浏览器双视口与治理页验证（Orca 内置浏览器）**：
    - 在实站 `/agent-app/?embed=main&apiBase=/agent-api` 选中含结果画布的旧会话实测：`1080×800` 窄屏（ERP 嵌入 iframe 典型宽度）打开 `.with-canvas` 前后 `.agent-session-rail` 始终锁定左上 `(x=16, y=12, h=776)` **纹丝不动**，右侧画布以 `position: absolute` 覆盖抽屉（`w=520`）展开；`1440×900` 宽屏自动恢复三列并排（`canvasPos=static`）。
    - 在实站「设置 → 智能助手权限与自动化 → 外部智能体连接器」实测纯中文地址卡、令牌创建表单、令牌状态与吊销列、待确认草稿区及外联审计表，浏览器控制台 **0 报错**。
  - **待所有者验收项**：
    1. 实机使用您已配置的真实 `MiniMax-M4` 验证多轮续聊体验（如新建会话先问“我想要客户 A 这个月的销售总金额”，再追问“R1 合成客户”）；
    2. 按 [外部智能体连接器接入指南.md](../docs/03-运维与集成/外部智能体连接器接入指南.md) 在本机 Antigravity / Codex / MiniMax Code / WorkBuddy 中填一枚个人 PAT 实连 `http://localhost:8096/mcp` 体验；
    3. 验收满意后再决定是否提交（`git commit`）或推进线上 HTTPS 部署（Phase 1）。

### 2026-12-23 v2.1 CR-005（一阶段自主 Tool-Use Agent 运行时重构 + 二阶段受控业务报表与内存计算沙盒，受控工具 34 → 36 项）完成验收

- **并行分工回执（Run `run_0722d60063ae`）**：
  - **后端独立 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（`task_5d3d970ab624` / `ctx_1b056f7bcdec` / `structworker_50746688-752a-4697-8315-1395325cd826`），完成 15 个后端与单测文件改造。
  - **前端独立 Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（`task_fd5e88c1168d` / `ctx_f15402f44190` / `structworker_c41ca94a-ae57-4580-bace-3ae3e7b48b23`），完成 4 个前端标签、画布与 36 工具契约测试文件。
  - **协调者联调修复**：实站验收中发现多角色账号（如 ERPNext 实站 `Administrator` 同时持有 `System Manager` 与 `R1销售经办`）会被经办默认关闭规则误拦 `run_analysis_sandbox`，已在 [permissions.py](../agent_service/app/agent/permissions.py) 区分「内置分级默认」与「管理员显式撤权」（显式撤权仍全局优先生效）。
- **核心交付**：
  1. **一阶段 · 真正自主的 Tool-Use Agent 运行时（[runtime.py](../agent_service/app/agent/runtime.py)、[tools_a.py](../agent_service/app/agent/tools_a.py)、[tools_b.py](../agent_service/app/agent/tools_b.py)）**：解除模型模式下前置正则锁死，按四维权限交集暴露当前账号全部有权使用的 `L0/L1/L2` 工具并注入 `today` 日期；采纳模型最终自然语言答复并叠加服务端真实性护栏（无 `write_verified` 严禁声称已保存、数据缺失自动保留范围警示）；补全脱敏结构化 Observation（含 `find_partner` 零命中附带前 10 个可见往来单位 `availablePartners`、单据/报表/沙盒明细摘要、`read_knowledge` 授权正文）与连续空查防死循环收敛。
  2. **二阶段 · 新增第 35/36 项受控分析工具（[business_api.py](../apps/hardware_erp/hardware_erp/business_api.py)、[sandbox_calc.py](../agent_service/app/agent/sandbox_calc.py)、[registry.py](../agent_service/app/agent/registry.py)、[permissions.py](../agent_service/app/agent/permissions.py)、[zhLabels.ts](../agent_web/src/utils/zhLabels.ts)、[timelineModel.ts](../agent_web/src/components/agent/timelineModel.ts)、[AgentResultTableCard.tsx](../agent_web/src/components/agent/AgentResultTableCard.tsx)）**：
     - `query_erp_report`（查询受控业务报表，L1）：通过实站 `POST /api/business/v1/analytics-query` 以当前登录人 Frappe 会话查询 12 类白名单业务 DocType 与 8 张 ERPNext 原生报表，拒绝系统/凭据表（`User`/`Sessions`/`Has Role`/`File` 返 `403`），严格区分 `docstatus` 与 `is_return`，零直连数据库。
     - `run_analysis_sandbox`（受控内存数据分析，L2）：无数据库、无网络、无文件系统、无子进程的隔离 AST 白名单 Python 计算沙盒（3 秒硬超时、≤ 500 行），仅处理已过四维权限过滤的内存 `resultRefs`；默认仅对经理、业务负责人、系统管理员开启，普通经办默认关闭且可在「设置 → Agent 权限与自动化」按岗位独立启停。
- **实测结果**：
  - 全量自动化回归全部退出 0：`.venv-agent/bin/python -m pytest -q agent_service/tests`（**143 passed**）、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（**86 passed**）、`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**23/23 passed**）、`npm --prefix agent_web run build`（0 报错）、`validate-v1-batch.py --all` 与 `validate-v2-batch.py --all` 全绿、`git diff --check` 0 告警、密钥与直连库扫描 CLEAN。
  - 本地隔离 ERPNext v16 实站验证通过：重建 Phase 0 站点并热重启 `8096`；实测 `Administrator` 36/36 权限、`r1.sales` `query_erp_report=True` 且 `run_analysis_sandbox=False`、`r1.finance` 0/36；实测系统表 `403`、`r1.sales` 查 `Purchase Order` `403` 且查 `Sales Order` 严限 `R1合成发布验证公司`；实测 5 类白名单单据与 `Stock Balance` / `Sales Analytics` / `Purchase Analytics` / `Accounts Receivable` 均返回真实 `source="erpnext"` 数据；Orca 浏览器实测「设置 → 智能助手权限与自动化」清晰展示 `36 项可用 / 共 36 项`、`查询受控业务报表`、`受控内存数据分析`（控制台 0 报错）。

### 2026-12-23 v2.1 CR-004（聊天历史会话右侧删除按钮与本人会话安全清理）及中文输入法选词防误发修复

- **中文输入法选词防误发修复**：在 [AgentChatWorkspace.tsx](../agent_web/src/components/agent/AgentChatWorkspace.tsx)、[AgentRunTimeline.tsx](../agent_web/src/components/agent/AgentRunTimeline.tsx) 与 [ChatPane.tsx](../agent_web/src/components/ChatPane.tsx) 组合 `isComposing`、`keyCode===229`、`Process`、`onCompositionStart/End` 与 250ms 选词上屏防抖冷却期，彻底消除 macOS 中文输入法选词回车直接发出消息的问题。
- **CR-004 历史会话右侧删除按钮与安全清理接口**：
  - 后端在 [sessions.py](../agent_service/app/agent/sessions.py) 与 [main.py](../agent_service/app/main.py) 新增 `DELETE /api/v2/agent/sessions/{session_id}`：严格校验 `site_id` + `owner_operator` 本人归属（跨账号 `403`）、拦截运行中任务（`409 SESSION_BUSY`），仅清理会话级本地数据与临时导出文件并记入 `agent_session_deleted` 审计日志，绝不删除任何 ERP 单据、审计日志或已保存操作记忆。
  - 前端在 [AgentSessionSidebar.tsx](../agent_web/src/components/agent/AgentSessionSidebar.tsx)、[AgentChatWorkspace.tsx](../agent_web/src/components/agent/AgentChatWorkspace.tsx)、[client.ts](../agent_web/src/api/client.ts) 与 [tokens.css](../agent_web/src/styles/tokens.css) 为每条历史会话框右侧新增「删除」按钮与框内轻量「确认 / 取消」防误触交互（不冒泡误切会话，删当前会话自动清流回空态并同步悬浮抽屉）。
- **验证结果**：`.venv-agent/bin/python -m pytest -q agent_service/tests`（**107 passed**）、`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**22/22 passed**）、`npm --prefix agent_web run build`（0 报错）、`git diff --check` 0 告警；已热更新本地 `8096` 服务并通过 Orca 浏览器实测右侧删除按钮、不误切会话、框内确认删除与清空后无报错（控制台 0 报错）。未提交或推送。

### 2026-12-23 v2.1 CR-003（删除旧版固定工作流视图并内化为 Agent 操作记忆 + 顶栏极简收纳至「设置 ⚙️」 + MiniMax-M4 实测引用兼容修复）完成验收

- **分工与回执（Run `run_0722d60063ae`）**：
  - **前端与 ERPNext 桥接独立 Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（`task_e41a66cd4e0f` / `ctx_fb8b39b4c7a4` / `structworker_5a5ad424-ad22-45a1-9e29-8be0d4148388`），修改授权范围内 13 个前端与桥接测试文件。
  - **后端操作记忆引擎与模型修复**：总负责人 `Antigravity Gemini Neon XHigh` 同步完成（Codex 配额未恢复，零静默替模型）。
- **核心交付**：
  1. **删除旧版固定工作流显性视图，工作流内化为 Agent 操作记忆**：
     - 前端移除 [AgentSessionSidebar.tsx](../agent_web/src/components/agent/AgentSessionSidebar.tsx)「切换到旧版固定工作流视图」按钮及 [UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx) `legacyMode` 双栏旧视图，收敛为唯一连续对话工作台；在 [AgentRunTimeline.tsx](../agent_web/src/components/agent/AgentRunTimeline.tsx) 与 [AgentChatWorkspace.tsx](../agent_web/src/components/agent/AgentChatWorkspace.tsx) 接入「★ 存为操作记忆」与「示例 ▾ → 我的操作记忆」复用。
     - 后端在 [knowledge.py](../agent_service/app/agent/knowledge.py) 内置 6 套原固定工作流结构化操作指引，在 [tools_d.py](../agent_service/app/agent/tools_d.py) 与 [main.py](../agent_service/app/main.py) 新增 `POST /api/v2/agent/sessions/{session_id}/save-memory`、`GET /api/v2/agent/memories` 及 `match_memories_for_run`，在 [runtime.py](../agent_service/app/agent/runtime.py) 每轮模型循环自动匹配有权使用的个人操作记忆/企业模板/内置指引直接提效串联执行，同时严守四维权限交集、L3 草稿落单前人工确认与 L4 红线。
  2. **顶栏极简收纳进左下角「设置 ⚙️」**：
     - [TopStatusBar.tsx](../agent_web/src/components/TopStatusBar.tsx) 在 ERPNext 嵌入主窗对话首页彻底隐藏技术与治理小标签（无「工作流工坊」「受控沙盒」「ERP 内核」「审批策略」「模型」「主动预警」），进入设置子页时仅保留极简「← 返回智能对话中枢」；独立 8096 入口收敛为「⚙ 设置与系统状态」弹窗。
     - [copilot_embed.js](../apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js) 在左下角「设置 ⚙️」新增「智能助手与系统治理」分组（实时拉取 `/agent-api/health` 展示业务内核/当前模型/审批策略只读摘要 + 全部 6 项治理子页直达，严守 `T(zh, en)` 零中英混杂）。
  3. **真实 `MiniMax-M4` 实测确认与 `read_knowledge` 兼容修复**：
     - 实核本地 `agent_service/data/agent_erp.db` 证实 Agent 真实调用了用户配置的 `MiniMax Coding Plan (MiniMax-M4)`（`protocol="anthropic"`, `executionMode="llm"`, `run_e6598e4bf3e545f19be40c899a59d242`）；修复 [tools_a.py](../agent_service/app/agent/tools_a.py) 与 [knowledge.py](../agent_service/app/agent/knowledge.py) 使 `read_knowledge` 兼容解析 `SOP-QUOTE@1.0#1` 引用格式，且在 [runtime.py](../agent_service/app/agent/runtime.py) 将非权限类 `INVALID_INPUT` 回传模型自我纠偏而非截断整轮。
- **实测验证结果**：
  - 全量自动化回归退出 0：`.venv-agent/bin/python -m pytest -q agent_service/tests`（**106 passed**）、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（**81 passed**）、`node --check copilot_embed.js` + `node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`（**21/21 passed**）、`npm --prefix agent_web run build`（57 modules，0 报错）、`validate-v1-batch.py --all` 与 `validate-v2-batch.py --all` 全绿、`git diff --check` 0 告警。
  - 实站重建与 Orca 浏览器实测通过：重建 Phase 0 ERPNext（`http://localhost:8080`）并热重启本地 `8096` `agent_service`（保留用户库与 `MiniMax-M4` 配置）；实测 8080 嵌入主窗零顶栏杂项、零旧版切换按钮、设置弹窗实时显示 `ERPNext v16 / MiniMax-M4 / 两阶段复核` 与 6 项治理入口、子页仅显示极简返回栏；在隔离 8097 演练实例实测「★ 存为操作记忆」与「示例 ▾ → 我的操作记忆」复用，全程控制台 0 报错（未触发外部付费调用）。

### 2026-12-22 AI-Native ERP v2.1（CR-001 + CR-002：统一对话式 ERP Agent、四维权限交集、34 项受控工具、实时 SSE 时间线与双入口联动）全批次本地实施与实站验证完成

- **统筹与分工回执（Orca Orchestration Run `run_0722d60063ae`）**：
  - **总负责人 / 集成与验收**：`Antigravity Gemini Neon XHigh`（本会话）。
  - **前端独立 Worker**：`antigravity` / `gemini-4-neon` / `effort: high`（终端 `structworker_c3b3fd34-ecaa-45b6-b137-0f3dab73fd44`），复用完成全部 5 批：Batch 0（`task_0af13728571a` / `ctx_4697cb5843db`）、Batch A（`task_9f3267476718` / `ctx_e34793572045`）、Batch B（`task_a6337fb25cd3` / `ctx_953f2d80d41a`）、Batch C（`task_f291d7f290ca` / `ctx_acd6dfbf6e1e`）、Batch D（`task_20b62d2e6269` / `ctx_7c5c5aa4ec1e`）。
  - **后端独立 Worker**：`codex` / `gpt-6.3-astra` / `effort: high`（终端 `structworker_aa32175c-7448-4357-b2d0-f2822439e793`），完成 Batch 0（`task_3b5587379353` / `ctx_a8d4df7f60c6`）、Batch A（`task_9239738bd259` / `ctx_4137d963e688`）、Batch B（`task_d0a89ca2ffeb` / `ctx_d5549ac2f896`）与 Batch C（`task_45a9e657d82d` / `ctx_4839655a8ae3` 全部代码及 19 项单测通过后触发 5 小时会话配额上限，未静默替换其他模型；已用 `worker-stop` 隔离防跨批次自动恢复，Batch D 剩余 3 项后端工具适配及实站联调修复由总负责人直接完成并全量回归）。

- **分批可恢复进度与核心交付**：
  1. **Batch 0（已完成并验收）· 身份透传、四维权限交集与 34 项工具目录**：
     - 后端新增 [agent/__init__.py](../agent_service/app/agent/__init__.py)、[registry.py](../agent_service/app/agent/registry.py)、[permissions.py](../agent_service/app/agent/permissions.py)、[audit.py](../agent_service/app/agent/audit.py)，升级 [auth.py](../agent_service/app/auth.py)、[storage.py](../agent_service/app/storage.py)、[main.py](../agent_service/app/main.py)、[erp/port.py](../agent_service/app/erp/port.py)、[erp/erpnext.py](../agent_service/app/erp/erpnext.py)、[erp/synthetic.py](../agent_service/app/erp/synthetic.py)、[workflows/dynamic_planner.py](../agent_service/app/workflows/dynamic_planner.py)、[workflows/doc_preview.py](../agent_service/app/workflows/doc_preview.py)、[workflows/workflow_evolution.py](../agent_service/app/workflows/workflow_evolution.py) 及 [business_api.py](../apps/hardware_erp/hardware_erp/business_api.py)；实现四维权限交集（ERP 原生岗位 × 管理员工具策略 × 单据/资料范围 × 任务授权）、未映射角色 0 工具（移除默认销售经办）、完整角色/公司/仓库范围、CSRF 与会话透传、旧计划/轨迹/下载跨用户收紧及策略变更差异审计。
     - 前端新增 [AgentPermissionsPanel.tsx](../agent_web/src/components/agent/AgentPermissionsPanel.tsx)，更新 [api.ts](../agent_web/src/types/api.ts)、[client.ts](../agent_web/src/api/client.ts)、[session.tsx](../agent_web/src/state/session.tsx)、[SidebarNav.tsx](../agent_web/src/components/SidebarNav.tsx)、[ApprovalGovernancePanel.tsx](../agent_web/src/components/ApprovalGovernancePanel.tsx)、[App.tsx](../agent_web/src/App.tsx)、[tokens.css](../agent_web/src/styles/tokens.css)、[zhLabels.ts](../agent_web/src/utils/zhLabels.ts)。
  2. **Batch A（已完成并验收）· 连续会话、12 项只读/试算工具、双协议模型工具循环与实时 SSE 时间线**：
     - 后端新增 [sessions.py](../agent_service/app/agent/sessions.py)、[knowledge.py](../agent_service/app/agent/knowledge.py)、[tools_a.py](../agent_service/app/agent/tools_a.py)、[runtime.py](../agent_service/app/agent/runtime.py)，在 [gateway.py](../agent_service/app/llm/gateway.py) 实现 OpenAI 兼容与 Anthropic Messages 双协议 `complete_with_tools`，打通 13 个会话/附件/运行/SSE/轮询/停止/澄清接口、诚实计时（零虚构思考时长）与仅公开摘要（不落盘原始私有推理）。
     - 前端新增 [timelineModel.ts](../agent_web/src/components/agent/timelineModel.ts)、[AgentSessionSidebar.tsx](../agent_web/src/components/agent/AgentSessionSidebar.tsx)、[AgentRunTimeline.tsx](../agent_web/src/components/agent/AgentRunTimeline.tsx)、[AgentWorkingQuoteCard.tsx](../agent_web/src/components/agent/AgentWorkingQuoteCard.tsx)、[AgentChatWorkspace.tsx](../agent_web/src/components/agent/AgentChatWorkspace.tsx)，接入 [UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx) 与 [FloatingDrawerView.tsx](../agent_web/src/components/FloatingDrawerView.tsx)（主窗与悬浮抽屉按账号隔离共享会话、保留旧版固定工作流回退开关）。
  3. **Batch B（已完成并验收）· 11 项跨业务查询/库存/缺口分析/受限导出工具与实站只读路由**：
     - 后端在 [business_api.py](../apps/hardware_erp/hardware_erp/business_api.py) 新增 `documents`、`stock`、`backorders`、`shipments` 四个实站只读路由，新增 [tools_b.py](../agent_service/app/agent/tools_b.py) 与 [result_export.py](../agent_service/app/templates/result_export.py)（Excel/PDF 模板、结果回看与撤权重验下载）；双仓去重库存、缺失返回 `null` 不按 0 计算、严格区分 `erpnext` / 助手台账 / 合成来源。
     - 前端新增 [AgentResultTableCard.tsx](../agent_web/src/components/agent/AgentResultTableCard.tsx)（数据来源徽标、覆盖范围告警、`未知` 替代 `null`、单号离线预览与鉴权 Blob 导出）。
  4. **Batch C（已完成并验收）· 8 项草稿准备/核对/落单工具、受控草稿 API、人工确认门禁与原生回读**：
     - 后端在 [business_api.py](../apps/hardware_erp/hardware_erp/business_api.py) 补齐报价草稿 `PUT`、`order-options` 及采销订单草稿 `POST/GET/PUT`（`docstatus=0`、乐观版本锁、幂等防重）；新增 [tools_c.py](../agent_service/app/agent/tools_c.py) 与 [confirmations.py](../agent_service/app/agent/confirmations.py)（绑定本人/动作/摘要/版本/有效期，确认后实站回读核验成功才发 `write_verified(verified=true)`，英文原单遵守 DEC-019 人工核对，采购截图平账/防重阻断）。
     - 前端新增 [AgentDraftConfirmCard.tsx](../agent_web/src/components/agent/AgentDraftConfirmCard.tsx) 并衔接 [QuotationArtifactCard.tsx](../agent_web/src/components/QuotationArtifactCard.tsx)、[OrdersWorkbenchPanel.tsx](../agent_web/src/components/OrdersWorkbenchPanel.tsx)、[ScreenshotPurchasePanel.tsx](../agent_web/src/components/ScreenshotPurchasePanel.tsx)（无 `write_verified` 证据绝不显示绿色已保存）。
  5. **Batch D（已完成并验收）· 最终 3 项既有能力迁移工具（34/34 全启用）、ERP 页面桥接与全量回归**：
     - 后端新增 [tools_d.py](../agent_service/app/agent/tools_d.py)（`read_shortcut`、`read_procedure`、`open_erp_view`）、`POST /api/v2/agent/runs/{run_id}/page-feedback`，适配 [workflow_evolution.py](../agent_service/app/workflows/workflow_evolution.py)、[visual_choreographer.py](../agent_service/app/workflows/visual_choreographer.py)、[computer_use_sandbox.py](../agent_service/app/workflows/computer_use_sandbox.py)，全部 34 项工具按四维交集开放且零 L4 执行工具。
     - 前端与 ERP 桥接更新 [copilot_embed.js](../apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js)（跨 iframe `erp:session_sync`、白名单 `erp:open_erp_view` 与 `cur_frm.is_dirty()` 未保存保护、设置弹窗直达「智能助手权限与自动化」）及 [WorkflowWorkshopPanel.tsx](../agent_web/src/components/WorkflowWorkshopPanel.tsx)、[AlertCenterPanel.tsx](../agent_web/src/components/AlertCenterPanel.tsx)、[FulfillmentBackorderPanel.tsx](../agent_web/src/components/FulfillmentBackorderPanel.tsx)、[ComputerUsePanel.tsx](../agent_web/src/components/ComputerUsePanel.tsx)。

- **实站联调中发现并现场修复的真实缺陷**：
  1. **Frappe v16 懒加载 CSRF 令牌**：首次登录未访问 `/desk` 时 `frappe.session.data.csrf_token` 为空会导致实站写接口返回 `403 CSRF_REQUIRED`；已在 [business_api.py](../apps/hardware_erp/hardware_erp/business_api.py) 的 `whoami` 新增 `_session_csrf_token(ensure=True)` 调用 `frappe.sessions.get_csrf_token()`，并在 [test_business_api.py](../scripts/test_business_api.py) 补测。
  2. **实站常见计量单位解析**：[tools_a.py](../agent_service/app/agent/tools_a.py) 的 `QUANTITY` 正则补齐 `Piece / Nos / 块 / 根 / 台 / 米 / 卷` 等实站 ERPNext 单位。
  3. **前端草稿差异细节**：[AgentDraftConfirmCard.tsx](../agent_web/src/components/agent/AgentDraftConfirmCard.tsx) 修复新建草稿 `targetVersion == null` 时展示「原单 vnull」；[zhLabels.ts](../agent_web/src/utils/zhLabels.ts) 补齐 `productId` 等字段纯中文映射。
  4. **单工具失败终态判定**：[runtime.py](../agent_service/app/agent/runtime.py) 修正无任何成功工具调用时报告 `failed` 而非误报 `partial`。

- **严格区分实测结果（全部为最终代码最新实跑结果）**：
  - **本地自动化（模拟模型协议 + 合成适配器 + 前端契约）**：
    - `.venv-agent/bin/python -m pytest -q agent_service/tests`：**104 passed**（`test_agent_batch0.py` 19、`test_agent_batchA.py` 25、`test_agent_batchB.py` 11、`test_agent_batchC.py` 19、`test_agent_batchD.py` 6，及全部 v1/v2 单测；仅 1 条 Starlette 弃用警告，退出 0）。
    - `.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`：**81 passed**（退出 0）。
    - `node --check apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js`：**0 语法错**；`node --test scripts/test_agent_timeline.js scripts/test_ui_i18n.js scripts/test_phase0_form_display.js`：**20/20 passed**（退出 0）。
    - `npm --prefix agent_web run build`（`tsc -b && vite build`）：**0 报错**（59 modules，退出 0）。
    - `.venv-agent/bin/python scripts/validate-v1-batch.py --all`：**v1 Batch 1–6 PASS**；`.venv-agent/bin/python scripts/validate-v2-batch.py --all`：**v2 Batch 1–6 PASS**。
    - `git diff --check` 退出 0；敏感密钥与直连 ERP 数据库驱动扫描 0 命中；既有的 4 项无关本地改动（`workbench.js`、`workbench_list.js`、`IMPLEMENTATION_PLAN.md`、`output/ERP项目-源文件与业务样本清单.xlsx`）严格原样保留。
  - **本地隔离实站（Docker ERPNext v16 `http://localhost:8080` + Nginx 同源 `/agent-api/`）**：
    - `./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh` 退出 0（`erpnext 16.33.0`、`hardware_erp 0.1.0`、`erpnext_zh 0.1.1` 健康）。
    - 11/11 实站端到端检查全部通过（`same_origin_health`、`demo_headers_blocked_on_live` 401、`lazy_csrf_token_on_fresh_login` 56 位令牌、`r1.sales@example.invalid` 防伪造头与四维原生权限交集——`Quotation`/`stock` 实返 403、`Sales Order` 实返 200、`r1.finance@example.invalid` 未映射 0 工具、跨账号会话 403、实站 `documents`/`stock`/`backorders`/`shipments` 均返回 `source="erpnext"`、经 Nginx `/agent-api/` 实时 16 条 SSE 事件与 2.5s 延迟分片 0.083s/2.584s 零缓冲验证、C1 确认落盘 `SAL-QTN-2026-00017` 并经原生 `/api/resource/Quotation/...` 回读核验 `docstatus=0` 后清理、`r1.sales` 实站创建 `SAL-ORD-2026-00011` 原生回读 `docstatus=0` 后清理）。
  - **真实浏览器双入口（Orca 内置浏览器）**：
    - 独立演练入口 `http://127.0.0.1:8096`：实测空白页、A1 询价试算与键盘展开工具时间线、C1 确认门禁与真实等待计时（`总计 14.7 秒 / 实际处理 0.0 秒 / 等待人工 14.7 秒`）及回读核验卡、「Agent 权限与自动化」7 岗位 34 工具治理页、420px 窄屏抽屉 `/?embed=drawer` 跨入口共享会话，控制台 0 报错。
    - ERPNext v16 实站双入口 `http://localhost:8080/desk/hardware-workbench`：登录 `Administrator` 后实测侧栏「★ 智能对话中枢」（`/agent-app/?embed=main&apiBase=/agent-api`，真实权限徽标、无演练身份下拉、实站查库存 19 行 `ERP 实站数据`）→ 悬浮球抽屉（`/agent-app/?embed=drawer&apiBase=/agent-api`，跨 iframe `erp:session_sync` 同步显示同一会话）→ 左下角「设置 ⚙️ → 智能助手权限与自动化」直达嵌入权限页（`真实 ERP 会话`、`34 项可用 / 共 34 项`），控制台 0 报错。
  - **未验证项 / 待所有者验收**：
    1. **真实外部 BYOK 大模型（DeepSeek OpenAI 兼容 / MiniMax Anthropic 兼容）线上实连**：两种协议的工具调用、重试、撤权、防虚报已在离线模拟网关完整验证，按「未经明确确认不产生外部付费调用与外发业务数据」红线未直连真实云端 API；待所有者填入自有 Key 后按需实测。
    2. **Git 提交与远端推送**：本轮全部改动仅保留在本地 `feat/agent-erp-v2` 工作区，未执行 `git commit`、`git push` 或合并发布，待所有者验收后拍板。

### 2026-12-18 v2.0 实机试用期精细化 ERP 界面定制、右上角「查看」离线预览升级与文档体系整理

- **ERP 单据右上角「查看」升级为 V2-REQ-02 多格式离线预览（`UI-REQ-08`）**：
  - 在 [doc_preview.py](../agent_service/app/workflows/doc_preview.py) 与 [main.py](../agent_service/app/main.py) 新增同源离线预览接口（`/api/v2/documents/erp-doc/{doctype}/{docname}/bundle|stream|preview` 及 `/api/v2/documents/erp-attachment/preview`），透传浏览器真实 Frappe `sid` Cookie 严格校验读权限（未登录拦截 `401`、越权/非法外链 SSRF 拦截 `403`）；离线渲染草稿/已提交/已撤销全状态正式中文 PDF、Excel（`.xlsx`）与 Word（`.docx`），并自动聚合该单据绑定的全部真实 ERPNext 附件与智能助手原件。
  - 在 [copilot_embed.js](../apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js) 与 [erp_v2_theme.css](../apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css) 覆盖全部 10 类业务单据，保留列表点击单号进单据编辑页，将表单右上角原「查看」下拉替换为居中 `92vw × 88vh` 离线多格式预览弹窗（支持 PDF / 多 Sheet Excel / 无 XSS Word / 图片缩放旋转 / 一键下载）。
- **实机试用期 ERP 体验深度定制（`UI-REQ-01 ~ UI-REQ-07` + 悬浮球 & 虚拟鼠标加固）**：
  - 虚拟鼠标与背后 ERP 页面联动 fail-closed 加固（[agent_ghost_cursor.js](../apps/erpnext_zh/erpnext_zh/public/js/agent_ghost_cursor.js)、[visual_choreographer.py](../agent_service/app/workflows/visual_choreographer.py)、[FloatingDrawerView.tsx](../agent_web/src/components/FloatingDrawerView.tsx)、[test_v2_batch3.py](../agent_service/tests/test_v2_batch3.py)）：错误页/缺控件立即红色中止并回传聊天窗，绝不伪造完成。
  - 圆形可拖动、贴边半隐悬浮球（[FloatingOrb.tsx](../agent_web/src/components/FloatingOrb.tsx)、[copilot_embed.js](../apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js)）；彻底封堵底层原生 ERPNext 桌面露出；左侧导览栏可收起/展开；「系统设置」拆分至左下角「设置 ⚙️」（字体/中英文/缩放/系统参数）并将原分组改名为「基础信息」（[workbench_catalog.json](../apps/erpnext_zh/erpnext_zh/workbench_catalog.json)）；全局移除内部邮件与全站评论，右侧栏改造成紧凑「流程进度」卡片；修复嵌入式智能对话中枢子页返回路径（[TopStatusBar.tsx](../agent_web/src/components/TopStatusBar.tsx)、[App.tsx](../agent_web/src/App.tsx)、[vite.config.ts](../agent_web/vite.config.ts)）；统一采销列表列序与像素对齐竖向列线、去掉金额「人民币」字样；将地址/联系方式内嵌绑定在客户/供应商正下方并移除「更多信息」页签。
- **文档体系重组与计划外需求变更红线**：
  - 整理 22 份历史文档归档至 `docs/01-需求与设计/`、`02-架构与接口/`、`03-界面与中文工作台/`、`04-验收与运维手册/`、`99-历史归档/`，新增总目录 [docs/README.md](README.md) 与完整需求总览 [v1-v2-产品需求规格说明书.md](01-需求与设计/v1-v2-产品需求规格说明书.md)，更新 [README.md](../README.md) 全部链接（0 断链）。
  - 在 [v1-v2-产品需求规格说明书.md](01-需求与设计/v1-v2-产品需求规格说明书.md) 第五节与 [AGENTS.md](../AGENTS.md) 正式固化**计划外修改需求变更契约**：今后凡计划外修改需求，必须先写进 PRD 明确目标、改动文件边界、不做清单、实施方案与验收标准，待项目所有者明确确认后再动代码。
- **实测验证通过**：
  - 本地 Docker ERPNext（`http://localhost:8080`）与 `agent_service`（`0.0.0.0:8096`）同源实测通过：`ACC-PINV-2026-00003`（已撤销）与 `PUR-ORD-2026-00001` 的离线 PDF / Excel / Word 预览全绿，未登录 `401` 与 SSRF `403` 拦截生效。
  - `.venv-agent/bin/python scripts/validate-v2-batch.py --all`（v2-Batch 1–6 全绿，含新增 `test_v2_live_erp_doc_offline_renderers_and_guards`）、`node --test scripts/test_ui_i18n.js`（5/5）、`git diff --check` 与敏感信息/数据库扫描全部通过。
- **分支与下一步**：`v2-Batch 6` 及本轮实机定制/文档整理已提交至本地 `feat/agent-erp-v2`（4 个既有的无关本地改动文件严格原样保留未暂存），待项目所有者确认后推送至 `origin/feat/agent-erp-v2`。

### 2026-12-16 AI-Native ERP v2.0 Batch 6（Tier 3 受控 Computer Use 兜底执行器 + v2.0 全量封板）完成验收

- **v2-Batch 5 推送完成**：`3cd77f79e73a336fabd360c4643d9a307ac3af5d` 已推送核验至 `origin/feat/agent-erp-v2`。
- **Tier 3 受控浏览器沙盒与安全门禁**：在 [storage.py](../agent_service/app/storage.py) 新增 `agent_computer_use_tasks` 表及可配置白名单策略；新增 [computer_use_sandbox.py](../agent_service/app/workflows/computer_use_sandbox.py) 并接入 [v2_router.py](../agent_service/app/workflows/v2_router.py)、[main.py](../agent_service/app/main.py) 与 [doc_preview.py](../agent_service/app/workflows/doc_preview.py)：
  - **严格域名白名单与 SSRF/协议拦截**：非白名单域名、`file://`、`javascript:`、含明文账密 URL 与云元数据 IP 100% 拦截（`403 COMPUTER_USE_DOMAIN_BLOCKED`）并写审计日志；
  - **敏感点击前强制截图暂停与一次性确认令牌**：基于 ARIA 语义树分步执行；凡命中提交/删除/付款/过账/作废等不可逆动作，必在点击前强制暂停（`status="awaiting_confirm"`），本地离线渲染带黄色高亮目标控件的 PNG 实景截图并签发一次性 `confirmationToken`，缺失或错误令牌强制返回 `403 CONFIRMATION_TOKEN_REQUIRED`；
  - **下载产物与截图自动回链离线预览**：生成的 `.xlsx` 报表与前后实景 PNG 截图自动挂载至 `doc_preview.py`（`docType="computer_use_artifact"`，`CU-*` 超链接全站可点），仅任务发起人或老板/经理可离线预览（他人 `403` 拦截）。
- **前端受控浏览器沙盒工作台**：新增 [ComputerUsePanel.tsx](../agent_web/src/components/ComputerUsePanel.tsx) 并接入 [DocLink.tsx](../agent_web/src/components/DocLink.tsx)、[SidebarNav.tsx](../agent_web/src/components/SidebarNav.tsx)、[UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx)、[App.tsx](../agent_web/src/App.tsx)、[client.ts](../agent_web/src/api/client.ts)、[api.ts](../agent_web/src/types/api.ts) 与 [zhLabels.ts](../agent_web/src/utils/zhLabels.ts)，支持白名单管理、沙盒任务启动、ARIA 步骤视图、实景截图点击弹窗放大以及醒目的琥珀色「核对截图后授权点击 / 取消操作」确认门禁。
- **v2.0 全量封板与验收通过**：
  - [V2_SCOPE.md](../V2_SCOPE.md) 全部 5 条 DoD（`V2-DoD-1 ~ V2-DoD-5`）与 6 个垂直切片（`v2-Batch 1 ~ v2-Batch 6`）均已达标标记 `DONE`；[README.md](../README.md) 已更新 v2.0 完整说明与一键验证命令。
  - `.venv-agent/bin/python scripts/validate-v2-batch.py --all` 退出码 0（**`v2-Batch 1 ~ 6` 全部 PASS**，含 [test_v2_batch6.py](../agent_service/tests/test_v2_batch6.py)、前端 `npm run build` 0 报错与临时端口实时 HTTP 端到端实测）。
  - 全量回归通过：v1.0 `Batch 1–6` 全绿、`compileall`、74/74 既有 Python 单测、6/6 Node i18n 单测、`git diff --check`。
  - 未验证项：本机 Docker 未运行，ERPNext 8080 实站视觉换肤与同源 Nginx 代理待用户在已启动 Docker 的环境中执行 `./scripts/phase0-workbench-start.sh` 实机核对。
- **分支与下一步**：`v2-Batch 6` 已提交至本地 `feat/agent-erp-v2`，待用户确认推送后 v2.0 即可正式封板交付（后续是否合并 `main` / 打 `v2.0` tag 待用户拍板）。

### 2026-12-16 AI-Native ERP v2.0 Batch 5（L3 每周周日高阈值自总结自进化工作流引擎：空周静默 + 老板审批工坊批准转正/驳回忽略/回滚）完成验收

- **v2-Batch 4 推送完成**：`bce51c3f1679655e6448d238cfc4e82bc9d496fc` 已推送核验至 `origin/feat/agent-erp-v2`。
- **自进化存储与高阈值策略**：在 [storage.py](../agent_service/app/storage.py) 新增 `agent_workflow_candidates`、`agent_evolved_workflows`、`agent_reflection_reports`、`agent_ignored_clusters` 四张独立台账表及可配置高阈值策略（默认每周周日 20:00、回看 30 天且近 7 天活跃、满足 `≥5` 次成功或 `≥2` 位不同员工且 `≥3` 次、主工具链一致率 `≥70%`、正反馈率 `≥80%`，默认开启空周静默）。
- **周日高阈值复盘引擎与老板审批闭环**：新增 [workflow_evolution.py](../agent_service/app/workflows/workflow_evolution.py) 并接入 [v2_router.py](../agent_service/app/workflows/v2_router.py) 与 [main.py](../agent_service/app/main.py)：
  - **空周静默不打扰**：本周若无达标高频需求簇，仅落盘一条只读静默报告（`silentWeek=true`，`proposalsGenerated=0`），零提案噪音；
  - **沙盒白名单校验与老板专属审批门禁**：候选提案所有步骤均强校验位于 `GOVERNED_TOOLS` 白名单内；仅老板/经理角色可调整阈值、批准转正、驳回或启停/回滚（普通专员操作直接 `403 BOSS_APPROVAL_REQUIRED` 拦截）；
  - **批准即刻转正 L1 / 驳回永久防再打扰 / 版本回滚**：老板批准后立即升格为 `active` 企业级 L1 自进化工作流并纳入 `/api/v2/workflows` 列表，员工下次匹配对话直接以 `matchType="evolved_l1"` 命中并累计 `hitCount`；老板驳回后将需求簇写入 `agent_ignored_clusters` 避免周日重复提议；支持随时停用、重新启用与安全回滚。
- **前端老板审批工作流工坊**：新增 [WorkflowWorkshopPanel.tsx](../agent_web/src/components/WorkflowWorkshopPanel.tsx) 并接入 [SidebarNav.tsx](../agent_web/src/components/SidebarNav.tsx)（「工作流自进化工坊」待审批徽标）、[UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx)、[App.tsx](../agent_web/src/App.tsx)、[client.ts](../agent_web/src/api/client.ts)、[api.ts](../agent_web/src/types/api.ts) 与 [zhLabels.ts](../agent_web/src/utils/zhLabels.ts)，支持周日高阈值配置、一键触发复盘、提案证据审查（30天/本周频次、员工数、一致率、预计省时）、批准转正、驳回入忽略池、一键试跑与版本回滚。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v2-batch.py --all` 退出码 0（`v2-Batch 1、2、3、4、5` 全绿，含 [test_v2_batch5.py](../agent_service/tests/test_v2_batch5.py) 覆盖空周静默、高阈值触发、普通员工 403 拦截、老板批准转正并立即 L1 命中、版本回滚降级及老板驳回入忽略池防再打扰，`npm run build` 0 报错）。
  - 全量回归通过：v1.0 `Batch 1–6` 全绿、`compileall`、74/74 既有 Python 单测、6/6 Node i18n 单测、`git diff --check`。
- **分支与下一步**：v2-Batch 5 已提交至本地 `feat/agent-erp-v2`，待用户确认推送后进入最后一个切片 **v2-Batch 6（Tier 3 受控 Computer Use 兜底执行器：白名单沙盒 + 敏感点击截图确认 + v2.0 全量封板）**。

### 2026-12-15 AI-Native ERP v2.0 Batch 4（L2 未命中动态规划器：意图记忆 + 澄清追问 + “不对重分析” + 个人随时存快捷指令）完成验收

- **v2-Batch 3 推送完成**：`a66e36ea78f48c0969f89614a051d47e1828749b` 已推送核验至 `origin/feat/agent-erp-v2`。
- **意图记忆、执行轨迹与个人快捷指令存储**：在 [storage.py](../agent_service/app/storage.py) 新增 `agent_unmatched_intents`、`agent_execution_traces`、`agent_personal_shortcuts` 三张独立 SQLite 台账表及完整 CRUD 检索方法（个人快捷指令严格按 `owner_operator` 隔离，互不可见也不干扰老板工作流池）。
- **L2 受控动态规划引擎与语义兜底**：新增 [dynamic_planner.py](../agent_service/app/workflows/dynamic_planner.py) 并接入 [v2_router.py](../agent_service/app/workflows/v2_router.py) 与 [main.py](../agent_service/app/main.py)：
  - 仅在受控工具白名单 `GOVERNED_TOOLS`（查询订单/库存/价格、筛选低库存、统计分析、起草补货采购单、离线导出 `.xlsx`）内编排结构化多步 Plan 卡，并支持确定性规则与 BYOK 模型协同规划；
  - 对模糊/缺失条件的请求主动进入澄清追问态（`clarifying`），支持任意轮次输入纠偏意见触发「不对，重新分析」（`POST /api/v2/plans/{id}/reanalyze`）并留痕 `reanalysisHistory`；
  - 规划与执行双阶段强制 RBAC 角色权限预检，例如销售经办尝试执行采购补货写步骤时直接标红拦截并返回 `403 PLAN_PERMISSION_DENIED`；确认执行后真实落地查询、起草采购草稿与导出 `.xlsx`（`GET /api/v2/exports/{filename}`），并写入结构化执行轨迹与正反馈评分供下批次周日复盘聚类使用。
- **前端动态规划工作台与个人快捷指令条**：新增 [DynamicPlanPanel.tsx](../agent_web/src/components/DynamicPlanPanel.tsx) 并集成至 [UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx)、[client.ts](../agent_web/src/api/client.ts)、[api.ts](../agent_web/src/types/api.ts) 与 [zhLabels.ts](../agent_web/src/utils/zhLabels.ts)，支持直接查看每步工具与权限状态、一键确认执行、澄清回复/“不对重分析”、结果表内单号超链接点击即预览、`xlsx` 导出下载，以及聊天框上方随时保存、一键复放或删除个人快捷指令。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v2-batch.py --all` 退出码 0（`v2-Batch 1、2、3、4` 全绿，含 [test_v2_batch4.py](../agent_service/tests/test_v2_batch4.py) 覆盖意图记忆写入、跨岗 403 拦截、模糊澄清与“不对重分析”、确认执行导出 `.xlsx` 及轨迹落库、个人快捷指令隔离复放与前端 `npm run build` 0 报错）。
  - 全量回归通过：v1.0 `Batch 1–6` 全绿、`compileall`、74/74 既有 Python 单测、6/6 Node i18n 单测、`git diff --check`。
- **分支与下一步**：v2-Batch 4 已提交至本地 `feat/agent-erp-v2`，待用户确认推送后进入 **v2-Batch 5（L3 每周周日高阈值自总结自进化工作流引擎：空周静默 + 老板审批工坊批准上线/驳回/回滚）**。

### 2026-12-15 AI-Native ERP v2.0 Batch 3（系统内置独立虚拟鼠标 Ghost Cursor + 背后 ERP 实时联动可视化执行引擎）完成验收

- **v2-Batch 2 推送完成**：`298df4f171586cbac954358b663b1146f7aae29e` 已推送核验至 `origin/feat/agent-erp-v2`。
- **后端可视化步骤编排器**：新增 [visual_choreographer.py](../agent_service/app/workflows/visual_choreographer.py) 并接入 [v2_router.py](../agent_service/app/workflows/v2_router.py)（同时顺手修复纯文本采购/销售单分支的 2 处参数名）；报价、中英销售单、采购单、淘宝截图与主动预警在对话分发时自动生成确定性 `visualPlan`，所有写流程末步强制落位 `await_confirm`（`confirm_gate`），绝不自动点击提交。
- **ERPNext 端独立非阻塞虚拟鼠标与背后页面联动**：新增 [agent_ghost_cursor.js](../apps/erpnext_zh/erpnext_zh/public/js/agent_ghost_cursor.js) 并注册至 [hooks.py](../apps/erpnext_zh/erpnext_zh/hooks.py)、[erp_v2_theme.css](../apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css) 与 [copilot_embed.js](../apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js)；全程运行在 `pointer-events: none` 独立覆盖层，绝不影响用户真实鼠标，支持平滑移动、点击波纹、目标字段高亮、逐字输入回显并同步 `cur_frm.set_value`、`1x/2x` 倍速、暂停、手动输入自动礼貌让位接管，并在提交按钮旁强制琥珀色悬停等待人工确认。
- **前端动态画布虚拟鼠标同步体验**：新增 [GhostCursorOverlay.tsx](../agent_web/src/components/GhostCursorOverlay.tsx) 并在 [UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx)、[FloatingDrawerView.tsx](../agent_web/src/components/FloatingDrawerView.tsx)、[QuotationArtifactCard.tsx](../agent_web/src/components/QuotationArtifactCard.tsx)、[OrdersWorkbenchPanel.tsx](../agent_web/src/components/OrdersWorkbenchPanel.tsx) 与 [AlertCenterPanel.tsx](../agent_web/src/components/AlertCenterPanel.tsx) 注入 `data-agent-field` 精确锚点与「虚拟鼠标演示：开/关」开关，独立 `8096` 端口即可直接实时看到虚拟鼠标逐步定位填表与停在提交前的完整效果。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v2-batch.py --all` 退出码 0（`v2-Batch 1、2、3` 全绿，含 `node --check agent_ghost_cursor.js`、[test_v2_batch3.py](../agent_service/tests/test_v2_batch3.py) 及 `npm run build` 0 报错）。
  - 全量回归通过：v1.0 `Batch 1–6` 全绿、`compileall`、74/74 既有 Python 单测、6/6 Node i18n 单测、`git diff --check`。
- **分支与下一步**：v2-Batch 3 已提交至本地 `feat/agent-erp-v2`，待用户确认推送后进入 **v2-Batch 4（L2 未命中动态规划器：意图记忆 + 澄清追问 + “不对重分析” + 个人随时存快捷指令）**。

### 2026-12-15 AI-Native ERP v2.0 Batch 2（全站统一现代 UI 换肤 + ERPNext 左侧下栏直嵌 AI 中枢 + 常驻悬浮助手与真实 Session 鉴权）完成验收

- **v2-Batch 1 推送完成**：`4af103022c13b982ec21ab9d9b745d1efccdc0d0` 已推送并核验一致至 `origin/feat/agent-erp-v2`。
- **ERPNext 全站无侵入现代 UI 换肤与左侧下栏直嵌融合**：新增 [erp_v2_theme.css](../apps/erpnext_zh/erpnext_zh/public/css/erp_v2_theme.css) 与 [copilot_embed.js](../apps/erpnext_zh/erpnext_zh/public/js/copilot_embed.js) 并注册至 [hooks.py](../apps/erpnext_zh/erpnext_zh/hooks.py)（零修改 `workbench.js` 既有改动，保留 `hardware-workbench-off=1` 一键回退原版开关）：
  - 共享深岩蓝侧栏 `#0f172a`、浅灰画布 `#f4f6f9`、圆角卡片、品牌蓝 `#1d4ed8` 规范，统一改造 ERPNext 顶栏、左侧栏、列表页、单据表单与状态徽标；
  - 在 ERPNext 左侧栏底部自动挂载「智能助手中枢」专区，点击「★ 智能对话中枢」直接无刷新同源展开嵌入态 AI 对话中枢（`/agent-app/?embed=main`）；浏览其他传统 ERP 页时右下角常驻悬浮助手与右侧滑出抽屉（`/agent-app/?embed=drawer`），通过 `postMessage` 实时同步当前页面上下文（`erp:context`）并支持页面导航桥接（`erp:navigate` / `erp:open_doc`）。
- **真实 Frappe Session 鉴权与 Nginx 同源反向代理**：
  - 在 [business_api.py](../apps/hardware_erp/hardware_erp/business_api.py) 新增 `GET /api/business/v1/whoami`（[test_business_api.py](../scripts/test_business_api.py) 同步补测），在 [frappe.conf.template](../phase0/runtime/frappe.conf.template) 新增同源 `/agent-api/` 与 `/agent-app/` 代理并透传 `Cookie`；
  - 新增 [auth.py](../agent_service/app/auth.py)（`SessionAuthResolver`）与 `GET /api/v2/auth/whoami`，检测到 ERPNext 真实 `sid` Cookie 时强制向 ERPNext 校验真实登录用户与角色，完全忽略前端伪造的 `X-Role`/`X-Operator`；前端 [TopStatusBar.tsx](../agent_web/src/components/TopStatusBar.tsx)、[FloatingDrawerView.tsx](../agent_web/src/components/FloatingDrawerView.tsx) 与 [App.tsx](../agent_web/src/App.tsx) 在真实会话态下自动隐藏演练身份下拉框并支持 `?embed=main` / `?embed=drawer` / 独立悬浮抽屉。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v2-batch.py --all` 退出码 0（`v2-Batch 1`、`v2-Batch 2` 全绿，含 `node --check copilot_embed.js`、[test_v2_batch2.py](../agent_service/tests/test_v2_batch2.py) 真实会话防伪造与主题/代理契约校验、`npm run build` 0 报错及实时 HTTP 烟测）。
  - 全量回归通过：v1.0 `Batch 1–6` 全绿、`compileall`、74/74 既有 Python 单测、6/6 Node i18n 单测、`git diff --check`。
  - 未验证项：本机 Docker 未运行，ERPNext 8080 实站视觉渲染待启动 `./scripts/phase0-workbench-start.sh` 后实机核对。
- **分支与下一步**：v2-Batch 2 已提交至本地 `feat/agent-erp-v2`，待用户确认推送后进入 **v2-Batch 3（系统内置独立虚拟鼠标 Ghost Cursor + 背后 ERP 实时联动执行引擎）**。

### 2026-12-15 AI-Native ERP v2.0 Batch 1（单入口对话动态画布 + 全站订单号超链接内置 Word/PDF/Excel/图片离线预览）完成验收

- **v1.0 修复推送与 v2 分支建立**：`4881285`（模式 3 防折上折 + 排版返工 + 全站中文化）已推送核验至 `origin/feat/agent-erp-v1`，并切出 `feat/agent-erp-v2` 落盘 [V2_SCOPE.md](../V2_SCOPE.md) 与门禁脚本 [validate-v2-batch.py](../scripts/validate-v2-batch.py)。
- **单入口对话中枢与 L1 语义路由**：新增 [v2_router.py](../agent_service/app/workflows/v2_router.py)（`GET /api/v2/workflows`、`POST /api/v2/chat/dispatch`）与前端 [UnifiedCommandCenter.tsx](../agent_web/src/components/UnifiedCommandCenter.tsx)，将左侧持续对话与右侧动态画布融合为统一首页，并在 [SidebarNav.tsx](../agent_web/src/components/SidebarNav.tsx) 左侧底部设立「★ AI 对话中枢」专属区；支持在单次对话内自动按意图唤出报价、中英销售单（新增 `.docx` 解析支持，见 [order_parser.py](../agent_service/app/ingestion/order_parser.py)）、采购单、欠货多快递、淘宝截图入库、主动预警与治理工作台，并提供画布历史标签页与一键宽屏专注画布。
- **全站订单号超链接 + 100% 内网离线多格式预览弹窗**：新增 [doc_preview.py](../agent_service/app/workflows/doc_preview.py)（`GET /api/v2/documents/{doc_type}/{doc_id}/files`、`/preview`、`/stream`）与前端 [DocLink.tsx](../agent_web/src/components/DocLink.tsx)、[DocPreviewModal.tsx](../agent_web/src/components/DocPreviewModal.tsx)；全站对话回复与单据页中的所有单号自动变为可点击超链接，一点弹出 88% 视口居中预览窗，多标签离线渲染正式 PDF、多 Sheet Excel、结构化 Word `.docx`（零 XSS）、随箱装箱单与缩放/旋转图片原件，服务端强制校验角色域读权限（跨岗拦截 `403`）与目录沙盒边界。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v2-batch.py --all` 退出码 0（[test_v2_batch1.py](../agent_service/tests/test_v2_batch1.py) 2/2、`npm run build` 0 报错、实时 HTTP 端到端上传 `.docx` 采购单 → 生成中英销售单 → 离线预览 PDF/Excel/Word 三格式 + 采购经办跨读销售单 `403` 拦截）。
  - 全量回归通过：`.venv-agent/bin/python scripts/validate-v1-batch.py --all`（Batch 1–6 全绿）、`compileall`、74/74 既有 Python 单测、6/6 Node i18n 单测、`git diff --check`。
- **分支与下一步**：v2-Batch 1 已提交至本地 `feat/agent-erp-v2`，待用户确认推送后进入 **v2-Batch 2（全站统一现代 UI 换肤 + ERPNext 8080 左侧下栏直嵌 AI 中枢 + 常驻悬浮助手与真实 Session 鉴权）**。

### 2026-12-15 AI-Native ERP v1.0 用户实测修复（模式 3 方案价格隔离 + 报价工作区排版返工）

- **修复模式 3 方案反复切换叠加 95 折问题**：在 [approval_engine.py](../agent_service/app/workflows/approval_engine.py) 与 [quotation_flow.py](../agent_service/app/workflows/quotation_flow.py) 中，生成草稿或人工手动保存修改时基于当前基准草稿计算并冻结 `decisionOptions`（方案 A 含完整基准还原行与原价格来源，方案 B/C 均严格锚定基准）；在 `apply_decision_option_flow` 切换模式或反复套用方案 A/B/C 时透传 `preserve_decision_options`，绝不基于折后价二次重算，且重复点击已套用方案幂等不递增版本号；新增回归单测 `test_mode3_option_isolation_no_compound_discount`（[test_batch2.py](../agent_service/tests/test_batch2.py)）。
- **返工前端排版与表格拥挤问题**：重构 [tokens.css](../agent_web/src/styles/tokens.css)、[QuotationArtifactCard.tsx](../agent_web/src/components/QuotationArtifactCard.tsx)、[App.tsx](../agent_web/src/App.tsx) 与 [OrdersWorkbenchPanel.tsx](../agent_web/src/components/OrdersWorkbenchPanel.tsx)：取消被极度挤压的第 8 列「风险/来源」，改为商品行下方横向展示的来源与风险标签条（`.tag-strip` / `.meta-tag`）；全局为 `.btn` 与 `.badge` 增加 `white-space: nowrap` 防止下载按钮和「保单让利」徽标竖排断行；将左右分栏从 `42% / 58%` 调整为 `34% / 66%` 并缩窄侧栏、新增一键「宽屏专注编辑」切换与 1180px 自动堆叠响应式断点。
- **全站界面中文化与样式统一**：新增统一中文映射工具 [zhLabels.ts](../agent_web/src/utils/zhLabels.ts)，将审计日志、别名库、演练身份切换、单据制单/审批人、解析通道、侧栏标签、主动预警规则与时间戳全部转为自然中文（同时修复 `success` 状态误标红的问题及 `AlertCenterPanel` 按钮样式类不一致问题），底层 HTTP 请求头保持 ASCII 安全且保留中英对照销售单的英文品名。
- **验证通过**：`.venv-agent/bin/python scripts/validate-v1-batch.py --all` 退出码 0（Batch 1–6 全绿，含新增防折上折单测与 `npm run build` 0 报错）。本地改动尚未提交或推送。

### 2026-12-15 AI-Native ERP v1.0 Batch 6（主动预警提醒引擎 + v1.0 全量回归与收尾封板）完成验收

- **Batch 5 推送完成**：`0ac945c87e7cdbfe67d0fe9452dd390ff693d57b` 已核验推送至 `origin/feat/agent-erp-v1`。
- **热销/常用件（ABC）低库存主动预警 + 一键草拟采购单**：在 [synthetic.py](../agent_service/app/erp/synthetic.py) 为库存主数据补齐 `abcClass`、`isFrequentlyUsed`、`minStockQty`、`avgDailySales`、`leadTimeDays`、`preferredSupplier` 规划字段；在 [storage.py](../agent_service/app/storage.py) 新增 `agent_alerts` 台账表（`UNIQUE(fingerprint)` 防重复刷屏、暂缓窗口与自动解除）及可配置预警规则；在 [alert_engine.py](../agent_service/app/workflows/alert_engine.py) 基于确定性 `Decimal` 计算 `可用 ATP = 现存 + 在途 - 已占`（排除已入库淘宝 PO 与同单重复计数），过滤未设监控的 C 类慢动件，针对低库存热销/常用件生成采购员预警并支持 `POST /api/v1/alerts/{id}/draft-po` 一键复用 Batch 3 治理流程草拟补货采购单（生成后在途量更新、满足安全阈值自动解除预警）。
- **加急 / 超时未处理订单 SLA 与逾期欠货提醒**：全量巡检报价单、销售订单、采购订单、淘宝截图采购单与开放欠货池，自动识别加急标记（默认 2h SLA）、待经理复核（默认 8h SLA）、常规未处理（默认 24h SLA）与逾期交期/逾期补发日；支持带理由暂缓（`POST /api/v1/alerts/{id}/snooze`）、人工结案（`POST /api/v1/alerts/{id}/resolve`）以及单据确认/处理后下一次巡检自动解除。
- **前端主动预警提醒中心与顶部实时徽标**：新增 [AlertCenterPanel.tsx](../agent_web/src/components/AlertCenterPanel.tsx)（解锁侧栏 B6「主动预警提醒中心」），整合 KPI 看板、可配置阈值/SLA 规则面板、分类筛选、热销低库存一键草拟采购单、超时订单一键跳转处理与到货唤醒待补发一键补发；并在 [TopStatusBar.tsx](../agent_web/src/components/TopStatusBar.tsx) 与 [SidebarNav.tsx](../agent_web/src/components/SidebarNav.tsx) 展示实时待处理徽标计数。
- **v1.0 收尾封板与全量验收通过**：
  - [MVP_SCOPE.md](../MVP_SCOPE.md) 中 **DoD-1 ~ DoD-5 全部勾选完成**，`Batch 1 ~ Batch 6` 全部标为 `DONE`；[README.md](../README.md) 已更新完整从零一键启动、BYOK 配置与 6 大核心用例复现步骤。
  - `.venv-agent/bin/python scripts/validate-v1-batch.py --all` 退出码 0（**Batch 1、2、3、4、5、6 全部 PASS**，含 [test_batch6.py](../agent_service/tests/test_batch6.py)、前端 `npm run build` 0 报错与临时端口实时 HTTP 端到端验收）。
  - 仓库全量回归通过：`compileall`（`apps`、`scripts`、`agent_service`）、74/74 既有 Python 离线单测、6/6 Node i18n 单测、`git diff --check`、敏感信息与数据库文件扫描 0 命中。
- **分支与下一步**：Batch 6 已提交至本地 `feat/agent-erp-v1`，待用户确认推送至 `origin/feat/agent-erp-v1` 后，v1.0 即可正式验收封板（如需发布 `v1.0` tag 或启动 `BACKLOG.md` 中的 v1.1 二期需求，待用户拍板）。

### 2026-12-15 AI-Native ERP v1.0 Batch 5（淘宝等采购截图转采购入库 + 算术平账防重 + 到货自动唤醒欠货补发）完成验收

- **Batch 4 推送完成**：`6bb80a7` 已核验推送至 `origin/feat/agent-erp-v1`。
- **本地 RapidOCR + BYOK LLM 双轨截图解析与算术平账**：新增 [screenshot_parser.py](../agent_service/app/ingestion/screenshot_parser.py)（基于 `rapidocr-onnxruntime` 本地提取文字与坐标并按 Y 轴同行聚合，结合 BYOK DeepSeek / MiniMax 或确定性解析器剥离「满减/红包/官方立减/88VIP」等营销噪音，识别平台、订单号、实际店铺名、商品行、运费、优惠与实付总额；由确定性 `Decimal` 执行 `货款小计 + 运费 - 优惠 == 实付总额` 强校验）。
- **采购单防重、原图挂账与两阶段/单人入库过账**：在 [storage.py](../agent_service/app/storage.py) 新增 `agent_screenshot_purchases`（`UNIQUE(platform, external_order_no)` 防重复提交返回 `409 DUPLICATE_SCREENSHOT_ORDER`）与 `agent_wakeup_todos` 表；新增 [screenshot_purchase_flow.py](../agent_service/app/workflows/screenshot_purchase_flow.py) 实现截图上传永久保存原图（`GET /api/v1/screenshot-purchases/{id}/image`）、行内人工核改与别名回写、平账不齐拦截（`422 SCREENSHOT_UNBALANCED`）、支持默认「零星电商采购商（`SUP-TAOBAO`）+ 实际店铺名留痕」、以及按审批策略确认后自动落盘 ERP 采购单与采购入库并回补库存。
- **到货自动唤醒欠货补发池与一键补发**：采购截图审批入库过账后，自动扫描 `sales_order_backorders` 中匹配 SKU 的 `waiting_restock` 记录，将状态流转为 `ready_to_reship` 并写入 `agent_wakeup_todos` 待办；支持在工作台一键触发补发（`POST /api/v1/wakeup-todos/{id}/reship`），自动扣减新库存、生成随箱分批装箱单并关闭原欠货行。
- **前端工作区落地**：新增 [ScreenshotPurchasePanel.tsx](../agent_web/src/components/ScreenshotPurchasePanel.tsx)（解锁侧栏 B5「淘宝截图转采购入库」），支持截图上传与原图预览、平账校验状态展示、行内编辑核改、两阶段/单人入库审批与到货补发待办一键补发。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v1-batch.py --all` 退出码 0（Batch 1–5 全部 PASS；涵盖 [test_batch5.py](../agent_service/tests/test_batch5.py) 真实渲染合成淘宝截图 PNG + RapidOCR 端到端解析、重复订单号 409 拦截、算术不平 422 拦截与人工修正、两阶段入库过账、欠货自动唤醒与一键补发，`npm run build` 0 报错，及临时端口实跑 HTTP 烟测）。
  - 全量回归通过：`compileall`、74 项既有 Python 单测、6 项 Node i18n 单测、`git diff --check`、敏感信息扫描 0 命中。
- **分支与下一步**：Batch 5 已提交至本地 `feat/agent-erp-v1`，待用户确认推送至 `origin/feat/agent-erp-v1` 后进入 **Batch 6（主动预警提醒引擎：热销 ABC 低库存预警 + 加急/超时未处理订单 SLA 提醒 + v1.0 全量回归与封板）**。

### 2026-12-15 AI-Native ERP v1.0 Batch 4（分批发货 + 欠货补发池 + 一单多快递隔离 + 历史欠货精准问答）完成验收

- **Batch 3 推送完成**：`1991a32904b909d0d0c2176a671e79d6442a7735` 已核验推送至 `origin/feat/agent-erp-v1`。
- **分批发货、欠货补发池与随箱装箱单**：在 [storage.py](../agent_service/app/storage.py) 新增 `sales_order_backorders`、`order_shipments`、`shipment_parcels`、`after_sales_records` 四张独立台账表；在 [fulfillment_flow.py](../agent_service/app/workflows/fulfillment_flow.py) 实现一键按现货拆批发货（自动扣减合成库存、将缺货行连同原因和预计补发日写入欠货补发池、支持取消余量结案）与轻量售后 0 元补损/退货登记；新增 [packing_list.py](../agent_service/app/templates/packing_list.py) 生成同时列出「本批实发」与「原单尚欠待补发」的随箱装箱单（`.xlsx` + `.pdf`）。
- **一单多快递独立关联（严禁印在销售单上）**：支持单笔销售单挂载多个不同快递公司与快递单号（表单或聊天录入）、按快递单号双向秒反查销售单/客户（`GET /api/v1/tracking/lookup`），并测试确认销售单导出 `.xlsx` 零快递单号泄露。
- **Tier-R 零幻觉历史欠货对话精准问答**：新增 [qa_flow.py](../agent_service/app/workflows/qa_flow.py)（`POST /api/v1/chat/qa`），精准解析日期（如“12月3号”）、客户与单号，直接基于欠货池与物流台账回答“几月几号哪一笔有什么物品没发、准备后续再发”及快递反查，并支持聊天直接绑定多个快递单号。
- **前端工作区落地**：新增 [FulfillmentBackorderPanel.tsx](../agent_web/src/components/FulfillmentBackorderPanel.tsx)（解锁侧栏 B4「欠货补发池与多快递」），整合精准问答对话、单号反查条、分批拆单与装箱单下载、欠货池管理和一单多快递/售后登记。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v1-batch.py --all` 退出码 0（Batch 1–4 全部 PASS；涵盖 [test_batch4.py](../agent_service/tests/test_batch4.py)、`npm run build` 0 报错、以及临时端口实跑端到端：12 月 3 日缺货单拆批 85 发 / 65 入欠货池 + 挂 3 个顺丰/德邦快递号 + 销售单模板零泄露 + 按单号反查订单 + 12 月 3 号欠货精准问答零幻觉命中）。
  - 全量回归通过：`compileall`、74 项既有 Python 单测、6 项 Node i18n 单测、`git diff --check`、敏感信息扫描 0 命中。
- **分支与下一步**：Batch 4 已提交至本地 `feat/agent-erp-v1`，待用户确认推送至 `origin/feat/agent-erp-v1` 后进入 **Batch 5（淘宝等采购截图转采购入库：本地 OCR + LLM 双轨、防重、算术平账、原图挂账 + 到货自动唤醒欠货补发）**。

### 2026-12-15 AI-Native ERP v1.0 Batch 3（多格式/纯英文客户来单 → 固定中英对照销售单 + 采购单同构 + 客户改单 Diff）完成验收

- **Batch 2 推送完成**：`4de9161` 已推送至 `origin/feat/agent-erp-v1` 并核验远端 SHA 一致。
- **多格式 / 纯英文客户来单解析与 Profile 沉淀**：新增 [order_parser.py](../agent_service/app/ingestion/order_parser.py)（支持 `.xlsx / .csv / .pdf / .txt` 及邮件正文），采用「客户专属格式模板 `customer_order_profiles` 精确命中优先 → 动态列识别/BYOK 模型兜底」双轨策略，自动提取客户原单号、币种、交期与英文特殊要求，并在新格式识别后返回 `suggestedProfile` 支持一键保存沉淀。
- **固定中英对照销售单与采购单双模板**：新增 [order_templates.py](../agent_service/app/templates/order_templates.py)（固定 `.xlsx` + 正式中文/英文 `.pdf`），销售单强制使用库存主数据输出「中文标准品名 + 英文标准品名」中英对照列，绝不打印快递信息，并将客户原始来单永久挂接为私有下载附件（`GET /api/v1/orders/{id}/source-attachment`）。
- **采购单同构与客户改单已发量锁定**：在 [synthetic.py](../agent_service/app/erp/synthetic.py) 与 [order_flow.py](../agent_service/app/workflows/order_flow.py) 新增采购订单同构流程（含供应商主数据、参考成本对比、三模式与可配置两阶段审批），并实现客户改单逐行 Diff 预览与执行（`POST /api/v1/orders/{id}/amend/preview|apply`），严格拦截「新数量 < 已发数量」或「删除已发货行」（返回 `422 AMENDMENT_SHIPPED_LOCKED`）并记录改单历史。
- **全新中英订单工作区前端**：新增 [OrdersWorkbenchPanel.tsx](../agent_web/src/components/OrdersWorkbenchPanel.tsx)（解锁侧栏 B3「中英销售单与采购单」），支持上传多格式/英文来单、一键保存客户模板 Profile、行内人工编辑、改单 Diff 预览与拦截提示、两阶段/单人确认与 `.xlsx`/`.pdf`/原单附件下载。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v1-batch.py --all` 退出码 0（Batch 1、Batch 2、Batch 3 全部 PASS；涵盖 [test_batch3.py](../agent_service/tests/test_batch3.py) 2/2、`npm run build` 0 报错、以及临时端口真实 HTTP 实测：英文 Excel PO → 固定中英对照销售单 + 改单减量低于已发量 422 拦截 + `.xlsx` 回读核验）。
  - 全量回归通过：`compileall`、74 项既有 Python 单测、6 项 Node i18n 单测、`git diff --check`、敏感信息扫描 0 命中。
- **分支与下一步**：Batch 3 已提交至本地 `feat/agent-erp-v1`，待用户确认推送至 `origin/feat/agent-erp-v1` 后进入 **Batch 4（分批发货、欠货补发池、一单多快递不印订单上、历史欠货对话精准问答、随箱装箱单与轻量售后补损）**。

### 2026-12-15 AI-Native ERP v1.0 Batch 2（报价完整闭环 + 全字段人工编辑 + 三模式与可配置两阶段审批）完成验收

- **询价文件解析与 SKU 别名飞轮**：新增 [inquiry_parser.py](../agent_service/app/ingestion/inquiry_parser.py)（支持 `.xlsx / .csv / .txt` 询价文件解析）与 [sku_matcher.py](../agent_service/app/matching/sku_matcher.py)（规则精确命中 → `agent_sku_aliases` 别名库命中 → Top-3 语义候选）；人工编辑保存或提交确认时自动回写别名记忆，并支持行内快捷建品（`POST /api/v1/erp/products/quick`）与多单位换算防错（件/盒/箱自动折算与未配置单位告警）。
- **全字段人工编辑与可配置两阶段确认流**：在 [synthetic.py](../agent_service/app/erp/synthetic.py)、[quotation_flow.py](../agent_service/app/workflows/quotation_flow.py) 与 [approval_engine.py](../agent_service/app/workflows/approval_engine.py) 实现：
  - 草稿态全字段人工手动编辑（`PUT /api/v1/quotations/{id}`），自动对比 AI 初始草稿生成 `humanDiff` 留痕；
  - 完整三模式人机协同审批（模式 1 纯人工 / 模式 2 Agent 建议卡+毛利规则核查 / 模式 3 Agent 多方案对比矩阵及一键套用合规/现货/让利方案）；
  - 可配置审批流策略（`GET/PUT /api/v1/policies/approval`）：默认 `requireManagerApproval=true` 执行 **经办编辑核对 → 提交经理（锁定草稿）→ 经理批准确认或退回修改**；后续一键关闭经理复核即可切换单人自确认定稿，零代码改动。
- **固定模板双格式导出**：新增基于 ReportLab CJK CIDFont 的正式中文 PDF 渲染器 [quotation_pdf.py](../agent_service/app/templates/quotation_pdf.py)（`GET /api/v1/quotations/{id}/export.pdf`），与 [quotation_xlsx.py](../agent_service/app/templates/quotation_xlsx.py) 同步更新签字与审批模式信息。
- **可重构前端全面升级**：更新 [ChatPane.tsx](../agent_web/src/components/ChatPane.tsx)（文件上传 + 模式选择）、[QuotationArtifactCard.tsx](../agent_web/src/components/QuotationArtifactCard.tsx)（全字段行内表格编辑 + 快捷建品抽屉 + 人工 Diff 留痕 + 模式 1/2/3 卡片 + 两阶段/单人动态审批栏 + `.xlsx`/`.pdf` 下载），并新增 [ApprovalGovernancePanel.tsx](../agent_web/src/components/ApprovalGovernancePanel.tsx)（审批策略开关 + 别名记忆库管理 + 审计日志）。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v1-batch.py --all` 退出码 0（Batch 1 与 Batch 2 全部 PASS，涵盖 [test_batch2.py](../agent_service/tests/test_batch2.py) 2/2、`npm run build` 0 报错、以及临时端口真实 HTTP 实测：多单位盒装折算 + 人工改价破底价 Diff + 模式 3 一键回调底价 + 提交锁定 409 + 退回修改 + 经理确认 + `.pdf`/`.xlsx` 导出校验 + 单人自确认策略切换）。
  - 全量回归通过：`compileall`、74 项既有 Python 单测、6 项 Node i18n/展示单测、`git diff --check` 全绿。
- **分支与下一步**：Batch 2 将提交至本地 `feat/agent-erp-v1` 分支并待用户确认推送到 `origin/feat/agent-erp-v1`；下一步为 **Batch 3（多格式/纯英文客户来单 → 固定中英对照销售单 + 采购单同构 + 客户改单 Diff）**。

### 2026-12-15 AI-Native ERP v1.0 Batch 1（Walking Skeleton + 收尾前置）完成验收

- **契约与防发散收尾前置**：按所有者确认的路线 A（全新自研 AI-Native 工作台与独立 Agent 编排层 + ERPNext v16 无头内核）落盘 [MVP_SCOPE.md](../MVP_SCOPE.md)、[NON_GOALS.md](../NON_GOALS.md)（锁定 v1.0 红线）与 [BACKLOG.md](../BACKLOG.md)（收纳二期 6/7/8 项及后续灵感），更新 [README.md](../README.md) 顶部一键启动与门禁说明，新增一键启动脚本 [agent-erp-start.sh](../scripts/agent-erp-start.sh) 与门禁入口 [validate-v1-batch.py](../scripts/validate-v1-batch.py)。
- **L3 Business API 扩展**：在 [business_api.py](../apps/hardware_erp/hardware_erp/business_api.py) 新增 `quotation-options`、`quotations` 与 `quotations/{id}` 路由及校验/幂等/审计逻辑，并在 [test_business_api.py](../scripts/test_business_api.py) 补齐单测（8/8 通过），保留既有 W6 契约与未提交改动。
- **独立 Agent 服务与 BYOK 模型中心（`agent_service/`）**：基于 Python 3.12（`.venv-agent`）实现 FastAPI 服务，内置 **DeepSeek API（OpenAI 兼容）** 与 **MiniMax Coding Plan（Anthropic Messages API 兼容，默认 `https://api.minimaxi.com/anthropic`）** 及自定义兼容入口；API Key 通过 Fernet 密文存储并脱敏回显；内置 L3 适配端口（支持在线 ERPNext 与无 Docker 本地合成适配器切换）、确定性取价与固定模板 `.xlsx` 渲染（[quotation_xlsx.py](../agent_service/app/templates/quotation_xlsx.py)），以及模式 1 纯人工确认与「创建人 ≠ 审批人」守卫。
- **全新可重构前端工作台（`agent_web/`）**：基于 React 19 + TypeScript + Vite 与 CSS Design Tokens 实现左右分栏 AI 报价工作台、BYOK 模型密钥管理面板、角色切换演练条与 Batch 2–6 导航占位，构建产物可由 `agent_service` 单端口（`http://127.0.0.1:8096`）直接托管。
- **实测验证通过**：
  - `.venv-agent/bin/python scripts/validate-v1-batch.py --batch 1` 退出码 0（涵盖契约文件检查、L3 单测 8/8、Agent Service `pytest` 2/2 含 DeepSeek OpenAI / MiniMax Anthropic 协议与密钥加密验证、`npm run build` 0 报错、以及临时端口实跑端到端 HTTP 报价→模式 1 确认→下载校验 `SAL-QTN-20261215-0001` 合计 `¥365.00` 的 `.xlsx`）。
  - 全量回归通过：`.venv/bin/python -m compileall -q apps scripts`、`.venv-agent/bin/python -m compileall -q agent_service`、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（74 项全过）、`node --test scripts/test_phase0_form_display.js scripts/test_ui_i18n.js`（6/6 全过）、`git diff --check` 通过。
- **未验证项与下一步**：实站 Docker/ERPNext 8080 未在本轮启动（仅通过离线单测与合成 L3 适配器验收，真实 DeepSeek / MiniMax Key 连通性待用户在工作台填入自有 Key 后实测）；本轮改动尚未提交或推送。下一步经用户确认后进入 **Batch 2（报价完整闭环 + SKU 别名回写 + 多单位换算防错 + 行内快捷建品 + 模式 1/2/3 三模式审批）**。

### 2026-12-07 工作台全模块无刷新 SPA 路由优化

- 将 [workbench.js](../apps/erpnext_zh/erpnext_zh/public/js/workbench.js) 中带预设筛选条件的列表项（采购入库/退货/发票、销售出库/退货/发票、库存调拨/其他出入库、收款单/付款单/资金转账）及报表中心项从 `window.location.assign` 整页刷新改为 Frappe SPA 路由（`frappe.set_route` + `frappe.route_options`；同 DocType 列表内切换时通过暂停 `trigger_refresh`、清空标准筛选控件与 `filter_area.set` 实现原位局部刷新）；独立外部路由（`/w6-entry`、`/statement-invoice`）保持整页跳转。
- 在 [workbench_list.js](../apps/erpnext_zh/erpnext_zh/public/js/workbench_list.js) 补充从退货列表切回普通列表时还原主操作按钮的逻辑。
- 验证通过：`./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh`、`node --test scripts/test_phase0_form_display.js scripts/test_ui_i18n.js`（6/6），无头 Chrome 实测连续点击 12 个核心菜单项（含采购/销售/收付款/库存同 DocType 切换及报表）：`FULL_NAVIGATIONS: 0`、全部筛选条件准确生效、控制台 0 报错。本轮改动尚未提交或推送。

### 2026-12-01 对账单转表格独立模块

- 按设计第 1–9 节实现「对账单转表格」。归一化采购单号，匹配文件名与正文，拆分同序号多单，保留坏原单序号，基于私有模板生成无公式表格，提供四重核对及可选的独立复核。账单外原单仅登记；转换路径无 ERP 交易单据、库存或总账写入。
- 新增 `hardware_erp/statement_invoice/` 核心、通用配置和批次服务、`patches/configure_statement_invoice.py`。更新 `business_api.py`、`hooks.py`、`patches.txt`，接入会话、角色、幂等、审计、长队列、私有下载与增量复用。财务经办仅见本人批次，复核与经理可查全部，发起人和管理员可重跑及删除。调度器清理完成超过 30 天的批次。
- 新增 `erpnext_zh/www/statement_invoice.{py,html}` 和 `public/statement_invoice/{app.js,style.css}`。更新中文扩展路由、工作台目录、权限过滤与资料工具入口。既有语言切换改动已保留。更新 `phase0/localization/Dockerfile`、`phase0/runtime/frappe.conf.template` 与 `scripts/phase0-workbench-start.sh`，启用转换依赖和 64 MiB 上传上限。镜像沿用 Frappe 的工作簿和图片依赖。缺少独立复核工具时界面提示单引擎。
- 新增 `scripts/test_statement_invoice.py` 与 `scripts/phase0-validate-statement-invoice.py`，扩展 `scripts/test_ui_i18n.js`。本机离线依赖安装命令为 `.venv/bin/pip install -r phase0/localization/requirements.txt openpyxl==3.1.5 pdfplumber==0.11.8 pypdfium2==5.15.2 defusedxml==0.7.1`。
- 修复模板与解析缺陷。生成的第三列为文本单位，第四列为数值数量，独立复核按同一列顺序回读。渲染与核对共用下移后的合计行定位，合成用例确认唯一合计行、金额和图片锚点均正确。默认采购单正则接受下划线分隔并要求 PDF 单号带修订后缀，对账单支持省略基础修订号。续行按描述区间提取，即使左侧另有标记也能保留描述。迁移仅更新仍使用旧默认正则的标准方案，保留管理员自定义规则与其他设置。
- 本机 Docker Desktop 已启动，`./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh` 退出码 0。新镜像安装 `poppler-utils`，长队列容器实测 `pdftotext` 22.12.0，站点 ERPNext 16.33.0、Frappe 16.31.0。建表与默认正则更新补丁均执行成功。
- 实站验收均退出码 0。`.venv/bin/python scripts/phase0-validate-statement-invoice.py` 五组检查通过，覆盖权限与会话安全校验、幂等与五类状态、私有下载与合计及图片锚点、4 份表格独立复核全部通过、增量复用 3 份文件、零库存和账务过账，以及合成批次清理。`.venv/bin/python scripts/phase0-validate-w6-adapter.py` 10 项通过，`.venv/bin/python scripts/phase0-validate-workbench.py` 访客及九岗位通过，`.venv/bin/python scripts/phase0-validate-i18n.py` 3 项通过。
- 最终离线回归中，`.venv/bin/python -m compileall -q apps scripts` 通过，`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'` 73 项通过，`node --test scripts/test_phase0_form_display.js scripts/test_ui_i18n.js` 6 项通过。敏感信息扫描与 `git diff --check` 通过。此前 Orca 本地合成界面检查覆盖 1280×720 中文、390×844 英文、历史批次、动态切换和配置弹窗。实站和离线测试均使用合成数据。当前工作区尚未提交或推送。

### 2026-11-25 统一界面语言切换与动态 `<html lang>`（全中文零英文 / 全英文零中文）

- **统一语言切换与动态 `<html lang>`。**
  - W6 录单页（`apps/erpnext_zh/erpnext_zh/www/w6_entry.{py,html}`、`prototypes/w6/{index.html,app.js,style.css}` 与 `apps/erpnext_zh/erpnext_zh/public/w6/`）新增头部语言切换按钮（中文态「切换英文」、英文态 `Switch to Chinese`），实时更新 `document.documentElement.lang`（`zh-CN` ↔ `en`）与 `document.title`，通过 `localStorage.hw_ui_lang` 及 `erpnext_zh.workbench.set_language` 与 ERPNext 会话语言同步；同时修复原 `w6-entry.py` 连字符模块名导致 Frappe 无法注入服务端上下文的问题，改为 `w6_entry.py` 并通过 `hooks.py` `website_route_rules` 保留 `/w6-entry` 路由，实现 SSR 阶段即输出正确 `<html lang>` 与 `csrf-token`。
  - ERPNext Desk 工作台（`apps/erpnext_zh/erpnext_zh/workbench.py`、`workbench_catalog.json`、`public/js/{workbench,workbench_data_tools,workbench_list}.js`）同步接入动态 `<html lang>`、侧栏统一语言切换按钮及完整双语词条；清除中文界面残留英文（原 `HTTP`、`PDF`、`Excel`、`CSV` 均改为纯中文词条），英文态全部切换为纯英文词条。
  - Business API v1（`apps/hardware_erp/hardware_erp/business_api.py` 与 `view_presets.py`）支持 `X-UI-Lang` 请求头与用户语言，确保英文态下的错误提示与岗位锁定原因同样不含中文。
- **验证通过。**
  - 离线纯度与语法校验：`node --test scripts/test_phase0_form_display.js scripts/test_ui_i18n.js`（5/5 全过，严格正则核验 W6 字典、`workbench_catalog.json`、工作台 JS `T(zh, en)` 词条及默认 HTML 文本：中文态零英文字母 `[A-Za-z]`、英文态零中文字符 `[\u4e00-\u9fff]`）、`.venv/bin/python -m compileall -q apps scripts`、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（61 项全过）。
  - 实站重建与验收：`./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh`、`.venv/bin/python scripts/phase0-validate-i18n.py`（3/3 全过：访客拒绝、默认中文态 `<html lang="zh-CN">` + 纯中文目录/锁定文案、切换英文态 `<html lang="en">` + 纯英文目录/锁定文案/403 报错并自动还原中文）、`.venv/bin/python scripts/phase0-validate-w6-adapter.py`（10/10）与 `.venv/bin/python scripts/phase0-validate-workbench.py`（访客拒绝 + 九岗位全过）均通过。
- **状态。** 本轮改动尚未提交或推送。

### 2026-11-25 1A 报价取价建议引擎与最低售价提示验收

- **只读取价建议引擎（1A 剩余项）。** 新增 `apps/hardware_erp/hardware_erp/pricing_advisory.py`，并在 `apps/hardware_erp/hardware_erp/business_api.py` 暴露只读接口 `POST /api/business/v1/price-quote`（同时提供白名单方法 `hardware_erp.pricing_advisory.get_price_advisory` 供原生表单复用）。
- **透明来源、可配优先级与历史价边界。** 支持按可配置 `priorityOrder`（默认 `pricing_rule → party_price → tier_price → history_price → item_default`）依次解析原生 `Pricing Rule`、客户/供应商专价、通用档位价、指定有效窗口内（默认 180 天、可配 1–730 天）且仅限已提交非退货单据（`docstatus=1, is_return=0`）的历史成交价、以及商品默认价；返回 `selected`（含中文来源标签与参考单号）及全部候选 `candidates`，全程遵循原生读权限。
- **最低售价参考提示。** 销售方向自动按库存计量单位折算（支持 Box 等替代单位换算）对比 `Item.custom_trade_minimum_sale`，同时支持传入人工改价 `proposedRate` 校验；低于参考价时返回明确中文提示（非阻断，待业务确认是否升级为硬拦截）。
- **验证通过。**
  - 本地镜像重建、迁移及健康检查：`./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh` 通过。
  - 1A 原生取价冲突（18081 隔离站 12 项）：`.venv/bin/python scripts/phase0-validate-trade-pricing.py --apply-fixtures` 12/12 通过。
  - 1A 取价建议实站验收（8080）：`.venv/bin/python scripts/phase0-validate-pricing-advisory.py` 3/3 全通过（销售价格规则 / 往来专价 / 档位价 / 过期回退 / 盒装换算 / 低于最低售价 85 元提示；采购档位价无销售最低价告警；30 天窗口命中已批准销售订单历史价 88 元、2 天窗口回退专价 90 元、人工改价 80 元触发最低售价告警、修改价目表后历史已保存订单单价保持 88 元不变；测试数据与临时规则已清理还原）。
  - 回归验证：`.venv/bin/python scripts/phase0-validate-w6-adapter.py`（10/10）、`.venv/bin/python -m compileall -q apps scripts`、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（**61 项全过**，含新增 4 项 `test_pricing_advisory.py`）、`node --test scripts/test_phase0_form_display.js` 与 `git diff --check` 全通过。
- **方向总纲当前状态。** 方向总纲第 11 节中**所有不依赖客户外部输入的工程项**（第 1 项 Git 归档、第 2 项单租户、第 3 项 Business API 与 ERPNext 适配、第 6 项 W6 两张录单表单与同源页、第 7 项 N-4 岗位视图预设机制、第 10 项 1A 取价与 2A 来源关联）**均已完成并通过本地实站验收**。后续推进（财务口径 Q6 / 2B、客户岗位矩阵 Q4、英文原单匹配 N-3 与多格式导入 N-5 依赖样本 Q7、旧数据迁移量级 Q5 与生产服务器 D-5）均依赖客户侧输入。本轮 1A 改动尚未提交。

### 2026-11-25 2A 单据来源关联与待收发剩余量验收

- **来源订单查询与关联校验（L3 Business API v1）。** 在 `apps/hardware_erp/hardware_erp/business_api.py` 新增 `GET /api/business/v1/source-orders?kind=purchase_receipt|sales_delivery`，仅返回当前用户有权限访问、已批准（`docstatus=1`）、未关闭/未完成且存在剩余待收发数量（`qty - received_qty` / `qty - delivered_qty > 0`）的 `Purchase Order` / `Sales Order`，并按仓库 `User Permission` 过滤明细行。
- **草稿原生来源绑定。** `POST/PUT /api/business/v1/drafts` 支持行级可选字段 `sourceOrderId`、`sourceOrderItemId`，服务端校验来源订单权限、审批状态、未关闭状态、公司/往来方一致性、商品一致性及累计数量不超剩余待收发量，写入原生 `purchase_order` / `purchase_order_item` 或 `against_sales_order` / `so_detail`（并带出原单单价与单位），保持 ERPNext 原生追溯链。
- **前端引入入口。** 在 `apps/erpnext_zh/erpnext_zh/www/w6-entry.html`、`prototypes/w6/{index.html,app.js,style.css}` 及 `apps/erpnext_zh/erpnext_zh/public/w6/` 新增「按已批准订单引入」选择器，选中已批准订单后自动带出公司、往来方及剩余待收发明细行；修改商品时自动清除旧来源关联，未启用该接口的合成演示服务自动隐藏该栏。
- **验证通过。**
  - 本地镜像重建、迁移及健康检查：`./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh` 通过。
  - 2A 实站 7 项验收：`.venv/bin/python scripts/phase0-validate-source-linkage.py` 全过，覆盖 Quotation → Sales Order 原生映射追溯、越权角色（销售访问采购来源单）403、未批准草稿 PO 隐藏且关联拒写 422、已批准 PO（数量 10）列出剩余量 10、超量入库（11）拒写 422、分批入库（4）写入原生 `purchase_order` 关联且批准后剩余量更新为 6、关闭 PO 后隐藏且关联拒写 422，以及按 R1 撤销审批流逆向清理还原。
  - 全量回归：`.venv/bin/python scripts/phase0-validate-w6-adapter.py`（10/10）、`.venv/bin/python scripts/phase0-validate-workbench.py`（访客拒绝 + 九岗位全过）、`.venv/bin/python -m compileall -q apps scripts`、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（57 项全过）、`node --test scripts/test_phase0_form_display.js`、`node --check` 与 `git diff --check` 全通过。
- **未闭合项与下一步。** 本轮 2A 改动尚未提交。下一步可提交本轮改动，继续推进 **1A 取价来源提示与历史价边界**，或在客户侧提供 Q4（真实岗位与人数）、Q6（财务口径确认会）、Q7（英文原单脱敏样本）后推进对应正式交付项。

### 2026-11-25 N-4 岗位视图预设机制（DEC-020）前后端落地与验收

- **一份配置，前后端共用。** 新增 `apps/hardware_erp/hardware_erp/view_presets.py` 与迁移补丁 `patches/configure_view_presets.py`，在 MariaDB 建表 `hardware_erp_view_preset` 并按 `role × kind` 幂等初始化 R1 岗位预设（`R1库存经办` 可编辑保存，`R1库存复核`、`R1采购经理`、`R1销售经理`、`R1财务经办`、`R1财务复核`、`R1业务负责人` 只读并带具体锁定原因），配置以数据形式存储，新增或调整岗位无需改代码。
- **后端强校验与字段剥离。** 在 `apps/hardware_erp/hardware_erp/business_api.py` 集成预设引擎：`GET /api/business/v1/entry-options` 返回 `viewPreset`（合并当前用户角色的可见字段、可编辑字段、必填字段、可执行操作及具体锁定原因，且 `saveDraft` 始终受原生权限兜底约束）；`POST/PUT /api/business/v1/drafts` 服务端独立校验同一份配置，拦截越权修改锁定字段（`403 PRESET_FIELD_LOCKED`）或未授权操作（`403 PRESET_ACTION_DENIED`）；`GET/POST/PUT` 响应按 `visibleFields` 剥离不可见字段防止接口泄露。同时新增仅限 `System Manager` 的 `GET/PUT /api/business/v1/view-presets` 配置管理接口（带参数校验与审计记录）。
- **前端锁定呈现。** 更新 `prototypes/w6/{app.js,style.css}` 并同步至 `apps/erpnext_zh/erpnext_zh/public/w6/`：不可见字段保持页面结构不变并渲染「无权限查看 / 无权限」锁定占位；不可编辑字段置灰禁用并附具体锁定原因提示；无保存权限时自动禁用按钮并在顶部展示岗位锁定原因；兼容未返回 `viewPreset` 的独立合成演示服务。
- **验证通过。**
  - 本地镜像重建、迁移及健康检查：`./scripts/phase0-workbench-start.sh && ./scripts/phase0-check.sh` 通过。
  - 实站 10 项全量验收：`.venv/bin/python scripts/phase0-validate-w6-adapter.py` 通过（新增第 10 项：验证 `entry-options` 返回 `viewPreset`、非管理员调用 `/view-presets` 返回 403、管理员临时锁定 `R1库存经办` 的 `postingDate` 后前端选项立即生效且后端 `PUT /drafts/{id}` 独立拒绝并返回 `403 PRESET_FIELD_LOCKED` 与配置文案，验收后自动还原预设）。
  - 回归验证：`.venv/bin/python scripts/phase0-validate-workbench.py`（访客拒绝 + 九岗位全过）、`.venv/bin/python -m compileall -q apps scripts`、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（**57 项全过**，含新增 4 项 `test_view_presets.py`）、`node --test scripts/test_phase0_form_display.js`、`node --check` 与 `git diff --check` 全通过。
- **未闭合项与下一步。** 岗位视图预设机制已完成；具体客户岗位矩阵仍待 Q4（真实岗位清单与人数）提供后配置。下一步可继续推进不依赖客户输入的 **1A 取价优先级剩余项 / 2A 单据来源关联**，或在拿到客户输入后推进财务口径（Q6）与英文原单匹配（Q7）。本轮 N-4 改动尚未提交。

### 2026-11-24 W6 ERPNext 正式适配器与同源录单页完成验收

- **ERPNext Business API v1 适配器已完成。** 在 `apps/hardware_erp/hardware_erp/business_api.py` 与 `business_api_setup.py` 实现 `/api/business/v1` 同源适配层，并在 `phase0/runtime/frappe.conf.template` 配置 NGINX 路由映射至 `hardware_erp.business_api.dispatch`，不修改 ERPNext/Frappe Core。支持 `GET /entry-options`、`POST /drafts`、`GET /drafts/{id}`、`PUT /drafts/{id}`，内部映射原生 `Purchase Receipt` 与 `Delivery Note` 草稿。
- **权限、版本、幂等与审计。** 接入 Frappe 原生登录会话与 `X-Frappe-CSRF-Token` 校验，复用原生角色权限、公司/仓库 `User Permission` 及 `hardware_erp.approval` 审批守卫。在 `Purchase Receipt` / `Delivery Note` 增加隐藏只读字段 `custom_w6_revision`（由 `patches/configure_business_api.py` 与 `after_install` 维护），并建内部表 `hardware_erp_business_idempotency` 与 `hardware_erp_business_audit`。同键并发通过 MariaDB `GET_LOCK` 串行化并刷新 InnoDB 读快照，实测解决并发创建时 `tabSeries` 死锁竞争；同键重试返回原结果，同键异内容或版本过期返回 409，越权访问草稿返回 404 不泄露存在性，仓库越权返回 403。
- **ERPNext 同源录单页。** 新增 `apps/erpnext_zh/erpnext_zh/www/w6-entry.py`、`w6-entry.html` 与 `public/w6/{app.js,style.css}`（入口 `http://localhost:8080/w6-entry`），同步更新 `prototypes/w6/app.js` 支持 `X-Frappe-CSRF-Token` 与 401/403 提示，保留 `scripts/phase0-pilot-api.py` 合成演示兼容。
- **验证通过。**
  - 本地镜像重建与迁移：`./scripts/phase0-workbench-start.sh` 与 `./scripts/phase0-check.sh` 通过（`erpnext 16.33.0`、`frappe 16.31.0`、`erpnext_zh 0.1.1`、`hardware_erp 0.1.0`）。
  - 实站适配验收：`.venv/bin/python scripts/phase0-validate-w6-adapter.py` 全部 9 项通过，覆盖未登录 401、缺 CSRF 拒写、销售角色 403、库存复核只读（`saveDraft=False` 且写 403）、`Piece` 小数原生校验 422、采购入库与销售出库并发创建去重（201）、零库存流水与零总账验证、同键冲突 409、版本更新 1→2 与同键重放、过期版本 409 保留、跨角色读 404、临时撤销分仓 `User Permission` 后隐藏且写 403、以及 `/w6-entry` 页面 CSRF 渲染；测试草稿与临时权限已清理还原。
  - 审计核查：`hardware_erp_business_audit` 已记录 24 条操作审计（仅含操作者、时间、操作、单据类型/ID、HTTP 状态和结果码，不含业务载荷）。
  - 回归验证：`.venv/bin/python scripts/phase0-validate-workbench.py`（访客拒绝 + 九岗位全过）、`.venv/bin/python -m compileall -q apps scripts`、`.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`（53 项，含新增 7 项 `test_business_api.py`）、`node --test scripts/test_phase0_form_display.js`、`node --check` 与 `git diff --check` 均通过。
- **未闭合项与下一步。** 本轮已在本机可丢弃 R1 站完成适配器技术验收；真实客户岗位清单与人数、财务口径、英文原单脱敏样本、首发范围与冻结 R1 对齐、扫码/批量录入扩展及正式 UAT 仍待后续推进。本轮未提交或推送。

### 2026-11-23 检查点与出入库试点联调

- **版本检查点已完成。** 按文件复点为 105 个（23 个修改、82 个未跟踪），归档为 8 个生成于本轮的提交，从 `f4ad41f` 到 `995da6f`。工作台、交易字段与资料导入因共用应用钩子和配置而合为一组。暂存快照通过差异空白检查；复核了凭据模式、邮箱、个人路径、合成迁移样例和两张 U2 图片。保留容器路径、示例邮箱及本机 disposable 测试默认值。真实期初文件、异常明细和日志留在本机受控目录。
- **Business API 契约与合成后端已完成。** [契约](BUSINESS_API_W6.md) 定义两类单据的选项、草稿新建、读取及更新。演示服务 `scripts/phase0-pilot-api.py` 验证商品、往来单位、仓库和数量，处理并发重试、版本冲突和字段错误，草稿保存在本机进程内。
- **前端两张试点表单已交付并通过合成联调。** Antigravity 在独立目录完成 HTML、CSS 和 JavaScript，Codex 集成到 `prototypes/w6/`，复核并修正草稿重试、跨计量单位汇总提示及无障碍标签。采购入库和销售出库共用录单结构，分别切换供应商和客户。支持中英文商品、规格型号、单位、仓库、数量、键盘增行、删行及草稿修订。启动命令为 `python3 scripts/phase0-pilot-api.py`。
- **浏览器验收。** Chrome／Playwright 在 1280×720 和 390×844 下实测。桌面覆盖必填提示、键盘加行和删除、采购入库保存与读回、版本更新、保存回包丢失后的同键去重、修改后换键、版本冲突输入保留、销售出库和新建重置。窄屏覆盖表格内横向滚动和销售草稿保存。检查两张合成截图，交互无未预期页面异常。
- **验证。** `compileall -q apps scripts`、`unittest discover -s scripts -p 'test_*.py'`（46 项，含 4 项 HTTP 测试）、`node --test scripts/test_phase0_form_display.js` 和 `./scripts/phase0-check.sh` 通过。ERPNext 健康检查证明现有服务可用；W6 API 测试使用独立本机合成服务。
- **发布门槛。** 正式 ERPNext 适配器、真实岗位和仓库隔离、原生审批与库存对账仍待隔离站验证。客户岗位、财务口径、英文原单来源与目标单据及脱敏样本仍待确认。首发候选需与冻结 R1 对齐，正式 UAT、RC 审核和 Phase 1 部署仍未完成。

### 2026-11-23 所有者复核：渐进试点与英文原单录单顺序

W6 已选丙。先以采购入库、销售出库为试点，按实际岗位的开单频次确认。先定义试点所需的内部 Business API 契约。两张试点单据及对应权限列为首发候选，正式范围发布前与 R1 对齐。

英文原单流程已确认：上传原单 → 匹配中文商品并人工确认 → 生成中英对照新单 → 业务人员依据新单录入 ERP 草稿 → 按普通订单走权限、审批、提交与后续履约。待确认原单来自客户还是供应商、ERP 目标单据类型，再收集 3–5 家对应来源的脱敏样本。是否列为首发门槛取决于客户日常操作是否依赖该流程。

本次同步 `OWNER_DIRECTION_20261123.md` 第 5、7、8、11、12 节和 DEC-016/019/021，修正 Git 检查点的价格档位配置依赖。`git diff --check` 及总纲第 7、8 节流程顺序检查通过。本次为文档更新，未运行 ERP 测试。近期 P0 仍是复核检查点文件清单、敏感信息和测试，再按仓库授权规则提交。

### 2026-11-23 第二轮补充想法：底座替换路线与三项新增需求（历史记录，执行口径以上方复核为准）

所有者补充四类想法：逐步换掉 ERPNext 底座改自研、只服务这一家客户、英文采购单导入并模糊匹配中文后导出中英对照单、分级权限前端一致但按岗位锁住、以及多家供应商订单格式不同需按供应商匹配。全部内容已合并进 `docs/OWNER_DIRECTION_20261123.md`（该文件为本项目唯一方向总纲，第二轮内容并入第 4、6、7、8 节），并落成 DEC-018（单租户）、DEC-019（英文匹配与中英对照）、DEC-020（岗位视图预设）、DEC-021（供应商导入 profile 配置化）、DEC-022（底座替换采用分层抽离，已于 2026-11-23 确认）。本轮只更新项目文档，未改代码、未提交。

评估要点：重新实现与 ERPNext 等价的核算、库存、税务、审批、权限、报表与表单内核约需 15–20 人月（熟练团队口径），且 C0/M1/A1 三道演练、9 个证据文件、十类 PDF 与九岗位权限矩阵全部建立在现有内核之上，换底座等于证据链归零。而已记录的具体抱怨几乎全在表现层与交互层，DEC-016 本就要重做。因此已定 DEC-022 分层抽离：L1 表现层与 L2 业务编排层自研，L3 定义自有 Business API 契约作为隔离层，L4 核算内核暂用 ERPNext；L1/L2 只依赖契约不依赖 DocType 结构，将来换内核只需写新适配器。终局替换设四条触发门槛（真实订单后仍无法表达、上游升级断裂、客户要求数据自主且愿担维护、有人力与预算重写并全量重验）。当下唯一低成本动作就是先定义该契约。

工程基础核实：主数据已有 `custom_trade_name_en`（英文商品名称）、`custom_trade_requirement_en`、`custom_trade_line_requirement_en`，是别名库的现成起点；`apps/hardware_erp/hardware_erp/approval.py` 已确立"前端呈现与后端校验分离、后端为准"的范式，是岗位权限锁定机制的可复用先例；`phase0/migration/mapping-*.json` 与 `scripts/phase0-preflight-migration.py` 是供应商导入 profile 可复用的配置化结构。

已识别两个 blocker：一是 3–5 家供应商的真实英文采购单样本未到手，英文匹配与导入 profile 只能停在设计；二是岗位视图预设的粒度依赖客户真实岗位与人数（Q4）。已定方案不单独征询的项：匹配输出候选与置信度并支持人工确认后回写别名库，绝不自动替换；导入 profile 保持配置化、客户自助维护，导入一律进草稿走原有审批。

下一步：（1）按 `docs/OWNER_DIRECTION_20261123.md` 第 2.2 节把 75 个文件切成 10 个 checkpoint commit，提交前须完成敏感信息扫描、`compileall` 与 42 项 Python 测试全绿；（2）请所有者确认 W6 前端改造走甲/乙/丙哪条路径，并提供真实岗位清单与人数；（3）向客户索取 3–5 家供应商真实采购单（脱敏）。是否 push 到 origin 需所有者明确授权。

### 2026-11-23 所有者方向整理与交付路线确定

所有者就「与管家婆／金蝶差距」评审提出的六个问题给出答复，已整理为 `docs/OWNER_DIRECTION_20261123.md`，并落成三条决策：DEC-015（ERPNext 自建、为一家指定的五金工具公司定制、后期部署到 Web 域名）、DEC-016（前端形态按国内进销存习惯重做，含核心单据自定义高密度录入表单）、DEC-017（成本算法、毛利口径、折算税费率、折扣分摊、运费与尾差等财务口径延后，待客户财务部确认）。本轮只更新项目文档，未改代码、未提交。

新发现并已写入方向文档的事实：最后提交为 2026-10-27 17:18（`5aef96b`），至 11-23 工作区累积 75 个未提交文件（23 修改、52 未跟踪），`origin/main` 停在同一提交。11-04 至 11-22 的 C0 验收、M1 两轮期初迁移、A1 异站恢复、中文工作台实现、管家婆差距分析、库存状况表与含税预览引擎全部只存在于工作区，尚无 git 记录。方向文档第 2 节给出 10 组 checkpoint commit 的完整分组方案与文件归属。

方向文档同时识别出两处合并与分叉：D-3（单据手感与批量录入）与 D-6（界面偏西方、用词英译中）实为同一交付物，合并为「前端形态重做」，避免重复施工；DEC-015 留有未闭合分叉——本次仅服务这一家客户，还是需按可复制多家的架构约束设计，该答案决定租户与权限架构，越晚回答返工代价越高。另需注意 D-4 的连带风险：若先按真实财务习惯做完录入界面再与财务部对齐口径，会因输入侧锁定口径而返工，故录单应先做字段与交互顺序、计算规则留待财务确认后填充。

下一步：（1）按方向文档第 2.2 节把 75 个文件切成 10 个 checkpoint commit，提交前须完成敏感信息扫描、`compileall` 与 42 项 Python 测试全绿；（2）请所有者确认单客户 vs 可复制多家的租户模型，以及前端改造走「核心单据全定制 / 原生表单增强 / 两张单据渐进试点」哪条路；（3）与财务部开会确认方向文档第 9.1 节的口径清单。是否 push 到 origin 需所有者明确授权。

### 2026-11-22 本机期初库存草稿准备

用户确认建专用期初仓，先准备正常记录草稿，异常单列。通过本地原生服务导入所需商品资料，生成期初库存盘点草稿，并逐行回读仓库、数量、估值金额与草稿状态。负数量、正数量零金额、正数量负金额列入本机受控异常清单，零量行无需入库。未提交期初单，复核该批未创建库存流水及库存盘点总账记录。原始文件、异常记录、导入日志和单号清单留在受控环境，未写入仓库。实际过账与库存对账仍按既有审批完成，本次不构成 M1/A1 正式签核。

### 2026-11-22 商品库存格式与预设售价

用管家婆库存导出的表头核对布局，按「库存管理 → 库存状况表－商品库存」提供新报表。列包含商品图片、四级分类、编号/名称/规格/型号/品牌、零售和参考成本、财务库存数据、五档预设售价及预估收益。原生库存余额按有权访问的仓库汇总，支持仓库、日期、商品分类和快速查询。辅助成本按商品单位换算计算。参考销售总价为所选档位价乘账面库存，参考毛利率为参考销售总价扣库存金额后除参考销售总价。缺价留空，价目表记录有效期按报表截止日。下载 Excel 提供双层合并表头。新增商品价格维护按「零售价、预设售价1–5」排序，既有价目表内部名称继续使用。仅在本机新增缺少的第五档价目表及一条合成试价，附件未导入。

本机迁移和健康检查通过。合成商品跨仓汇总及单仓账面库存、金额与原生 Stock Balance 相等。检查 50 倍辅助单位换算、空白一档、第五档价格、参考收入和毛利、Excel 合并表头及实际价格位置。库存复核测试角色可读报表，销售测试角色被拒绝。Chrome 实测中文标题、筛选后下载合并表头 Excel、新增商品显示有序的零售价和五档售价均通过。41 项 Python、JS 检查和 Git 空白检查通过。

### 2026-11-22 资料工具与导入导出

在中文工作台新增「资料工具」，按采购、销售、库存、收付款、基础资料和报表分类。新增列表和已保存表单的「资料操作」，复用原生 Data Import、DataExporter、Print 和 PDF。按当前筛选或勾选记录导出，向导提供空白 Excel/CSV 模板。启用盘点单的原生整单导入配置，禁止业务导入任务启用自动提交，仍走原有审批。工具显示由目标单据及 Data Import 原生权限决定。未改变岗位授权。

本机迁移通过。Chrome 可打开六类、33 个入口的资料工具，下载报价 Excel 模板和按列表筛选的 Excel 数据、预填原生导入向导、进入报价打印，390×844 下操作按钮正常换行。通过原生接口完成合成商品 CSV 导入和筛选导出、报价及盘点 CSV 导入为草稿、PDF 文件校验以及导入自动提交拒绝。管理员的 18 个交易入口显示导入、导出和打印能力。九岗位工作台访问及访客拒绝通过，41 项 Python、原展示 Node 检查、JS 语法和 git diff 检查通过。下一步可在岗位验收时逐个验证本岗位所需交易模板和导出范围，继续[功能补齐计划](ERP_TRADE_GAP_COMPLETION_PLAN.md)的价格来源与批量录单。

### 2026-11-22 首批补齐开始执行

按[功能补齐计划](ERP_TRADE_GAP_COMPLETION_PLAN.md)启动 1A/1B。新增 `hardware_erp/trade_preview.py` 与草稿表单联动，在编辑时通过原生只读计算显示逐行含税值与整单合计。采购/销售取价通过 18081 隔离站 12 个原生场景，覆盖客户/供应商专价、数量门槛、优先级、时效、通用档位及按盒换算。两个可重复执行的验证脚本为 `scripts/phase0-validate-trade-pricing.py` 和 `scripts/phase0-validate-trade-preview.py`。本机 8080 已重建。四张合成报价通过逐行和整单预览与保存对账，验证脚本只读重跑通过。另只读复算原采购入库 36 元、采购退货 -17.50 元、销售退货 -32.50 元。Chrome 实测改数量由 2 到 3，预览从 170.10 元变为 255.15 元，实际保存同额，Desk 启动仍有已知非阻断 404。40 项 Python 测试和 Node 展示验证通过。真实顺序和历史取价决策仍需业务确认。下一步继续 1A 价格来源与历史价边界、1B 批量录单和岗位验收。管家婆保持只读，本轮无界面操作。

### 2026-11-22 本地 ERP 功能补齐计划

新增[本地 ERP 功能补齐计划](ERP_TRADE_GAP_COMPLETION_PLAN.md)，涵盖取价、录单、来源关联、同屏结算、物流成本、报表和主数据迁移。将调拨申请、智能补货、组装、外部开票等列为待确认范围。首个可执行任务为在隔离站用既有五档商品建立取价冲突与含税预览样例。计划尚未实施，本轮仅更新项目文档。

### 2026-11-22 管家婆功能对照

用户要求只读查看管家婆并逐项对比本地 ERP。查看了采购/销售开单表单、两种价格策略、往来资料及库存/财务菜单，并核对本机采购订单、ERP 原生对象定义、工作台入口和现有验收证据。新增 [网上管家婆与本地 ERP 功能差距](GUANJIAPO_ERP_GAP_ANALYSIS.md)，记录出入库与收付操作的边界、取价顺序、保存前含税核对、运费成本、开票及报表等差异。仅更新项目文档。下一步请采购、销售和财务在 W4 优先确认结算时点、取价顺序与折扣税费样例，再判断配置或开发范围。

### 2026-11-22 订单词条与档位定价

按用户提供的旧系统参考图，在报价、采购订单/入库/发票、销售订单/出库/发票补齐标记、简称、规格、型号、英文名称、英文订单要求、摘要和金额核对视图。复用原生品牌、计量单位及换算、仓库、折扣和逐行税费。新增中文操作词条，英文集中在商品及交易的名称和要求。新增品时用完整商品表单，在「档位价格」按库存单位一次录入多个原生价格，客户用「默认报价档位」设置一次，原生开单选价。实现见 `hardware_erp/trade_fields.py`、`erpnext_zh/public/js/trade_forms.js` 和 DEC-014。本机迁移已执行，`scripts/phase0-configure-trade-tiers.py --apply` 创建五档，随后只读复核新增零档。

验证通过：`scripts/phase0-check.sh`、40 项 Python 测试、Node 展示检查、九岗工作台权限及访客拒绝。Chrome 新商品保存五档，客户档位在原生报价表单带出 90 元并成功保存。1440×920 和重新加载的 390×844 均显示核对明细，窄屏可横向滚动。原生销售订单取价接口也返回 90 元。原生 API 草稿验证：采购两盒、每盒 50 件、九折、含税金额 36 元，Chrome 入库单复核中文单位「盒」、换算系数和英文备注。报价两件、档位 90 元、九折及合成税率 5%，不含税单价 81 元，含税单价 85.05 元，含税金额 170.10 元，并保存商品型号及英文要求。提交非法档位会回滚整个首次商品保存。N1 全量配置预检遇到现站合成供应商默认币种差异，现有配置保留，另取四张已存采购/报价合成草稿只读验证含税/未税金额均为 100 + 5 = 105 元。Chrome 启动阶段返回一条 `/undefined` 404，受测表单及业务交互通过。

行含税金额在保存后显示。历史单据可按留存的原生行税明细核对，缺失的商品规格或其他主数据快照留空。参考成本和最低售价是商品资料，实际价格、税务模板、角色验收及发布准入继续由业务确认。下一步以实际使用的品类、计量单位和客户档位走 W4 岗位验收，再复核正式候选全生命周期和权限矩阵。

### 2026-11-13 晚间复核与下一步

W3 业务入口及 W5 技术回归完成。修复 `workbench.js` 首次进入原生列表丢失单据类型以及报表切换串用筛选的问题。1280×720 与 390×844 各走完 38 个入口，所有列表筛选、原生目的地及高亮通过。退货办理按钮能引导到已提交普通原单。访客被拒绝、九岗菜单及近期单据权限均通过。[导航证据](../phase0/evidence/workbench-navigation-20261113.json)

M1 扩展实施并验证。另一全新站点使用 11 月 1 日截止、两仓和原生包装单位换算，一箱 50 件；同一客户两张期初发票分别核销，逐张未结 15 和 30 元。库存总值 520 元、应收 45 元、应付 8 元，八行对账相等。八张已过账单重放零新增，前一批次的数据结构仍受支持。公私附件补验通过：财务可下载合成销售发票私有附件，采购与访客被拒。[迁移与附件证据](../phase0/evidence/m1-restore-20261113.json)

A1 同端口切回已实测。候选构建从 C0 备份恢复并同步十类中文打印模板，实际导出十页并核看排版。合成候选站停用销售订单审批后，预检按其工作流名称拒绝。另建空卷，恢复 C0 的 linux/arm64 执行镜像、匹配配置与数据库/公私文件。两代库存、业务及账务对账摘要一致，恢复后七类岗位报表、十份历史模板 PDF 和九岗位权限通过。实测 509 秒，含首次找不到旧镜像、找回执行层、恢复和回读。构建证明附件已从历史缓存淘汰；归档保留经验证的平台清单、配置及执行层。已将镜像可用性预检和候选打印同步纳入演练脚本。详见[回退证据](../phase0/evidence/a1-switchback-20261113.json)及[运行手册](M1_SYNTHETIC_RUNBOOK.md)。

本地验证：40 项 Python、Node 展示检查和相关 shell 语法通过。正式验收仍缺真实组织/身份与税务映射、岗位签核、实际容量和恢复目标、独立保管的不可变候选包及部署批准。下一阶段先执行[发布计划](WORKBENCH_RELEASE_PLAN.md)中“发布评审前”的材料与缺陷核对。真实开账前继续使用合成环境；本轮未提交或推送。

### 2026-11-13 下午合成期初迁移与异站恢复

用户选择先用合成数据。C0、W1/W2 已有验收，本轮完成 M1 固定批次的两次独立迁移及一次中断续跑。18082 和 18083 为新建的独立站，不同数据库卷、同一中文来源、同一截止日（10 月 31 日）。每站六张过账单：期初库存、销售和采购期初发票、逐发票收付核销、期初权益结转。两站重放均新增零张；四份原生报表对齐七行，库存 2 件/20 元、应收 15 元、应付 8 元，过渡科目及现金净额为零。第一站已过账库存后中断，续跑只建剩余五张。此工具仅适用于给定单公司/单商品/两笔未结发票样例，不是旧系统通用导入器。

A1 已开始：对第一站停入口和后台任务，用 Bench 完整备份，并在仅含初始系统的第三站 18084 恢复。源/目标镜像一致，数据库卷和站点卷不同。实际核对七行余额、六张凭证、九条版本记录、九个岗位及公私附件；数据复验耗时 29 秒（从启动恢复计，不含备份、环境准备、后续 PDF 配置及质量检查）。另验七类原生报表、九个岗位登录及销售越权拒绝。原生 PDF 首次失败为容器内地址不可达；配置内部打印地址后，Standard 销售发票 PDF 单号、外部引用和 19 元金额通过，尚未据此验收恢复后的十类正式 PDF。

新增入口：`phase0-export-opening.py`、`phase0-rehearse-opening.py`、`phase0-new-migration-site.sh`、`phase0-restore-opening.sh`、`phase0-verify-opening-restore.py`（均在 scripts）。对账现在同时验证目标包截止日、币种、时区及两份文件摘要。复现步骤见 [演练手册](M1_SYNTHETIC_RUNBOOK.md)，脱敏实测结果见 [证据](../phase0/evidence/m1-restore-20261113.json)。39 项 Python 测试、Node 原有展示检查通过。真实资料/审批人不参与本轮；不以合成过账或技术恢复代替正式签核。

销售退货字段已在 8080 独立浏览器以 1280×720 和 390×844（刷新）确认：“办理销售贷项”“用于退货账务处理，不表示已经退还资金。”以及“原销售出库单”均出现。下一阶段计划与剩余发布条件见 [交付计划](WORKBENCH_RELEASE_PLAN.md)。

### 2026-11-13 工作台复核与期初迁移预检

C0 的两轮生命周期已在 11 月 4 日完成并归档。11 月 6 日的 W4 增量完成十类中文 PDF、收付款和退货方向及原生报表复核，证据见 `phase0/evidence/u1-output-20261106.json`。付款与销售退货详情打开、刷新后高亮通过。销售退货页的原生 issue_credit_note 字段已由“退款”改为“办理销售贷项”，该最后一次措辞修改的浏览器显示仍待复核。

11 月 13 日实测 8080 健康、四应用版本、访客拒绝、九类工作台账号与近期记录权限。13 个只读打印预览通过，已撤销单据触发预期原生拒绝，8 份来源单据回读相同。本次内置浏览器建立连接及恢复标签均超时，保留屏幕复核项。

M1 开始实施来源到目标的期初映射预检。新增 `scripts/phase0-preflight-migration.py`、`phase0/migration/mapping-example.json` 和七行标准化样例；校验源文件摘要、公司/两仓、编码和单位，核对库存/应收/应付明细与试算控制科目。原生 API 实际校验演示公司、库存商品和单位、往来、两座仓库及叶科目类型通过。第二套名称映射、源文件被替换、总账平衡但明细差一分和重复仓库映射已测试。36 项 Python 和 Node 展示检查通过。迁移预检的目标报表快照、真实身份与税务映射、受控期初单据导入及两次独立重放仍待完成。真实源账及岗位确认是正式验收输入。

当前优先项为复核退货字段在桌面和窄屏上的显示、完成 W3–W5 剩余页面与岗位清单，再按 [M1 执行计划](WORKBENCH_RELEASE_PLAN.md) 进行目标快照导出与隔离导入。A1 全站恢复和发布准入仍在后续队列。

### 2026-11-06 当前执行状态（优先于下方历史记录）

- C0 固定版本合成技术验收完成，执行日期 11 月 4 日，11 月 6 日归档复核。最终新站点完整脚本退出 0，卸载守卫期间入口及后台任务停止；重装前后双轮业务回归通过且库存/AR75/AP60/GL一致。见 [C0验收](C0_ACCEPTANCE.md) 和 `phase0/evidence/c0-validation-20261104.json`。这不是跨版本升级、完整恢复或生产准入。
- W1/W2 已实现权限后端和中文工作台。修复列表标准筛选匹配、工作台与列表加载时序，JS/CSS 资源使用内容版本防止缓存旧代码。实际浏览器收付款切换和刷新后高亮通过，采购表头/子表、未保存两种选择、原生回退、390×844和1280×720已有验证。所有首版组件仍使用原生业务对象和接口。
- M1 已启动：合成商品导入两条，重放新增零条；整批校验缺失单位及已有字段冲突，拒绝前不写入。期初CSV离线对账拒绝重复键、非法数值、不平衡试算和一分钱差异。尚未实现完整期初交易导入、真实映射、两次独立全量迁移或失败恢复。
- 当前继续 W3/W4/W5：十类打印中已发现收付款金额方向混淆及标题不统一，正在实施语义修复和原生打印回归。技术验证不代替业务/财务用词签核。接下来的队列见 [交付与迁移计划](WORKBENCH_RELEASE_PLAN.md)。真实源数据、税务口径、期初对账基准和岗位签核尚无输入；可以继续技术准备，不能虚构这些事实来关闭 M1/A1。
- 本轮保留已有未提交修改，不提交或推送；用户原有8080未保存采购草稿没有操作。源代码、应用配置和测试是进度依据。


### 2026-11-04 工作台与发布验证

本地工作台路径为 `/desk/hardware-workbench`。已部署的展示扩展包含真实权限目录、近期单据和跨路由导航。浏览器复核了新采购订单的订单日期、要求到货日期、商品编码与收货仓库。未保存提醒的“否”保留修改，“是”返回工作台。390×844 可展开导航、退回原生 Desk、重新启用中文工作台。1280×720 的侧栏与内容边界同为 194px。库存余额表可打开原生筛选和后台报表入口，返回后工作台可刷新。

本轮 `scripts/phase0-validate-workbench.py` 通过访客拒绝、九类账号页面访问、授权列表与近期单据回读。8080 的实时连接、异源拒绝与匿名拒绝通过。离线 Python 32 项及 Node 原有表单检查通过。M1 已有脱敏期初模板与离线对账工具，样例五行一致通过，改一分钱返回失败。详见 [下一阶段执行计划](WORKBENCH_RELEASE_PLAN.md)。

C0 使用新项目、新卷、127.0.0.1:18081 和逐次独立证据目录。已完成应用安装、迁移、缺少审批角色的特定原因拒绝，以及配置九类角色、九个工作流后的预检。两轮业务验收、重装后对账、M1 导入演练和 A1 恢复与岗位签核分别记录，不由已有 8080 的通过结果推定。

### Full workbench implementation authorization — 2026-10-28

Owner requested a plan followed by implementation of all first-release UI components and backend integration, beyond the prototype. `docs/WORKBENCH_IMPLEMENTATION_PLAN.md` defines W0–W6 as the grouped current task. Extend erpnext_zh presentation only; keep hardware_erp approval guard and native transactional APIs. No independent ERP rebuild or expansion into deferred business modules. This supersedes the earlier prototype-only implementation restriction; C0, M1 and A1 release gates remain open and mandatory. No commit/push in this scope unless separately requested.

### U2 first interactive prototype — 2026-10-28

- Added isolated static prototype in `prototypes/u2/` (HTML/CSS/ES modules, synthetic in-memory data; no ERP connection). Workbench, purchase list and detail/new form are connected; remaining modules explicitly show navigation previews. Local preview: http://127.0.0.1:8092 . Refresh resets mock data.
- IAB checks passed: list navigation, empty search/reset, required-field validation, supplier/item selection and save, independent manager approval, high-value return-for-edit → manager escalation → owner approval, unsaved-change confirmation and small-screen menu. Node syntax checks and git diff whitespace check passed. No backend/business regression claimed.
- Reference and actual narrow-browser screenshots inspected; retained in prototype assets. Exact 1280×720/390×844 and full desktop visual acceptance remain pending; Chrome wide-view verification was interrupted. This is a reviewable first draft, not U2 final acceptance or U3 implementation. See prototype README for design comparisons and intentional deviations (U1-compliant synthetic names/statuses, additional filters, responsive drawer).
- Existing C0 priority and U0/U1 remaining checks unchanged. No commit/push. Next UI action: owner review of layout/wording, then complete responsive/interaction QA and revise prototype before real integration.

### U0/U1 v0.2 research and prototype input — 2026-10-28

- Owner requested additional research and optimization of the two local U0/U1 drafts. Updated `docs/UI_U0_RESEARCH.md` and `docs/UI_CHINESE_TERMS.md` to v0.2; preserved original drafts in `docs/archive/*_v0.1.md`. No UI implementation, commit or push in this turn.
- Added official 管家婆 sales/receipt help, current public 金蝶星辰 function naming and a version-qualified product notice; distinguished historical summaries from read source text. Old S5 PDF timed out and is not used for business conclusions. Fixed-version ERPNext v16.33.0 payment mapping and Purchase Order metadata plus repository Workflow code support the semantic review.
- Corrected Rejected to cancellation semantics in the current R1 workflow, separated return-for-edit, removed invented available-stock/outstanding formulas, distinguished customer/supplier refund directions and conditional stock effects. Added prototype-only term policy, purchase field/action/role matrix, mock-data boundaries and error/unsaved states for U2's three connected pages.
- U2 design inputs are ready for prototype work; U0/U1 full acceptance remains open for online page checks, remaining field/output coverage and business/finance review. Docker socket was absent during the read-only check; no runtime was started or changed. No new UI prototype exists in this change. Technical execution priority remains C0 before U3; research/prototype preparation remains allowed by the UI plan.

### Public repository synchronization — 2026-10-27

- Owner explicitly authorized committing and pushing all current project changes except sensitive information. This supersedes earlier no-commit/no-push statements for this synchronization only.
- Publication scope: existing P0.9 implementation and synthetic evidence, incomplete C0 lifecycle work, release documentation and the new UI/Chinese terminology plan. C0 remains unaccepted and UI work remains planned, not implemented.
- Pre-publication checks: 25 Python tests PASS; Node display checks PASS; lifecycle shell syntax and git diff whitespace checks PASS. Changed/untracked file inventory checked for secret patterns, non-example email addresses and personal local paths: none detected. Runtime evidence uses synthetic identities. Vendored font/wheel hashes match the Dockerfile and include licenses. Local secret/backup exclusions added to .gitignore. No full lifecycle/runtime acceptance is claimed by these checks.

### UI and Chinese business terminology planning — 2026-10-27

- Owner requested a plan first, with later coordinated implementation: fixed left business categories/right content, and terminology grounded in Chinese ERP usage (管家婆、金蝶), rather than literal translation. Plan: `docs/UI_CHINESE_WORKBENCH_PLAN.md` (U0 research → U1 terminology → U2 prototype → U3 native integration → U4 acceptance). No UI code or terminology replacements implemented in this planning turn.
- Recommended architecture remains ERPNext business backend/native forms plus a bounded presentation extension in this repository; no independent ERP rebuild. Exact extension ownership and cross-route feasibility remain U3 validation items. Research/prototype can precede implementation; current technical execution priority remains C0, followed by UI implementation and affected lifecycle revalidation before M1/A1 final acceptance. Register the presentation scope amendment before implementation; historical P0.9 evidence does not accept the new UI.
- Runtime update superseding the earlier offline inspection: existing local Docker services were started at the owner's request; frontend restart resolved HTTP 502, and an authenticated Chinese Desk rendered successfully. This is page availability evidence only, not C0 or full business regression acceptance.
- Next planning deliverables are an evidence-backed terminology table and three linked prototype pages. All tasks are currently unchecked. No commit/push or deployment performed.

### Progress inspection and pre-Phase-1 plan — 2026-10-27

- Owner requested progress inspection and planning before further implementation. Plan: `docs/PRE_PHASE1_PLAN.md`; current execution priority remains P0.10/C0. No milestone was accepted by this planning pass.
- P0.9 has the recorded 2026-10-12 synthetic technical acceptance. C0 is partially implemented: clean-site initialization, global CNY/language/time-zone, local-account resolution, seed dependencies and ordinary-session CSRF fixes are present. The last purchase-return GL account fix has no subsequent complete runtime acceptance; uninstall/reinstall and two-round full regression are still unproven.
- Current read-only inspection: Docker socket absent, localhost8080/18080 unreachable; `/private/tmp/p010-lifecycle-accepted` absent. Offline execution: 25 Python tests PASS, Node display checks PASS, lifecycle shell syntax PASS, git diff --check PASS. HEAD f908acc; later work remains uncommitted/untracked; remote refs not refreshed.
- Before Phase 1: finish C0; complete controlled real-company/identity/configuration mapping plus M1 migration tooling and **two** isolated migration rehearsals (the frozen scope is stricter than the generic checklist); then A1 production-like rebuild, full regression, whole-site recovery/version rollback, employee UAT and immutable RC approval. Existing localhost/R1-only fixtures/preflight are not the real-company release configuration path. External integration/Business API/MCP/Agent items are out of scope, not unfinished mandatory development.
- This dated note supersedes stale historical next-action/production-readiness statements below. Next implementation action: verify available isolated runtime state, review/retest the final reporting fix, then run the complete C0 lifecycle and persist sanitized evidence outside temporary-only storage. No runtime mutation, commit or push was performed during this inspection.

P0.7 capability discovery and its explicit presentation repair are closed for progression as of 2026-10-09. The owner requested progression to P0.8, confirmed the single-company/CNY/Chinese/core-trading scope and delegated the remaining release-design parameters. `docs/FIRST_RELEASE_SCOPE.md` freezes R1-scope-v1 with a requirement/evidence matrix, named owner roles, measurable acceptance criteria and ordered implementation packages. This is not independent Web GPT review, production UAT or deployment authorization.

**P0.9 / N1–N4 technical implementation completed 2026-10-12 under R1-scope-v1.1. Recommended next task: P0.10 / C0, clean-site installation and lifecycle acceptance of the already-approved approval guard.** Real company/fiscal/tax/identity mapping, migration, employee UAT, full backup/restore/rollback and RC approval remain P0.11/P0.12 release gates. No deployment, commit or push is authorized or performed.

### P0.9 closeout — 2026-10-12

- N2: independent `hardware_erp`0.1.0 installed in the fixed image; nine native Workflows, nine isolated functional identities, Company/stock Warehouse User Permissions and native least-privilege permissions configured. Guard protects state/docstatus, current thresholds, company/creator identity, independent approvers and business-input integrity; return-to-Pending permits correction/reapproval. No new business Core patch, custom schema or external endpoint.
- Acceptance: 24 synthetic cases. Final expanded exercise exit0 with67 checks (two new positive fixtures); second repeat exit0 with54 checks, created[]. Repeat rechecks persistent negatives and retained audit; cancelled positive fixtures are reused, not resubmitted. Both order boundaries10,000/10,000.01 and payment20,000/20,000.01, nine types, linked receipts/invoices/returns/credits, transfers/counts, reverse cancellation, dual-role self approval, client-save/flag mutation, direct submit/cancel, intermediate edits, cancellation price changes, credit1000.01/limit1000, company/warehouse/price/admin/audit rejection verified. Twenty-one positive cases cancelled; three deliberate negative drafts retained. Native Version/Comment/Permission Log absent from automatic cleanup; SR track_changes enabled and new SR Version verified.
- N3: seven native reports assigned through Custom Role, preserving standard definitions/native role grants; stock/financial source ledgers and Journal Entry dependency are read-only. Proper functional roles run all seven; cross-company filters reject/return no business data. Ten controlled Chinese native PDF downloads/text-data checks and every rendered page reviewed; 10 PDFs/10 pages, repeated successfully. CJK font with pinned hash and native host_name internal Docker URL fix resources. Fixed NGINX socket topology validates external origins before matching private Host/Origin; authenticated native namespace passes, foreign origin403 and missing authentication rejected. Fresh browser has no error/warn messages.
- Chinese UI: in-app browser technical checklist of ten details, ten R1-filtered lists and seven reports at1280×720 /390×844; dictionary additions close observed report/actions/onboarding/help/name omissions. Stored English business fields, internal identifiers and raw content remain preserved. Native System Settings.enable_onboarding=0 removes obstructing onboarding cards; fresh browser screenshots confirm this at both sizes; full role-by-role employee UAT remains A1. See `docs/P09_ACCEPTANCE.md` for precise evidence and limitations.
- N4: `docs/OPERATOR_SOP.md` covers master/price/tax/credit, purchase/receipt/invoice/payment, stock/count, sales/shipping/receivable, returns/net-delivery explanation, reapproval/cancellation/audit, reconciliation/month close, manual legal-invoice reference, PDF and restart/recovery boundaries. Native API technical role walk-through performed; actual employee training/sign-off remains A1.
- Rebuilt/restarted final image and verified deployed approval/rules/proxy hashes match repository. Versions ERPNext16.33.0/Frappe16.31.0/erpnext_zh0.1.1/hardware_erp0.1.0. Health passes. Existing purchase/stock/sales/access/reporting/release/realtime validators each ran twice exit0; P0 AR75/AP60, six stock balances and eleven active GL vouchers preserved. Python21 tests, Node display checks, compilation and diff whitespace checks pass.
- Synthetic evidence in `phase0/evidence/`; binary PDFs/screenshots remain local outside public repository. `phase0-validate-release.py` now accepts retained cancelled N2 history while asserting zero active stock/GL balances; N1 four draft tax arithmetic fixtures still100+5=105. Unused pre-guard negative-payment draft removed; all submitted audit retained.
- Reproduce: start.sh → configure-release --apply → configure-access --apply → configure-reports --apply → validate-release → validate-release-access --exercise → validate-output → validate-realtime. Native config defaults to read-only; exercise only disposable localhost. Do not rerun old native gap probe against the expanded active Workflows or switch to base-only Compose.
- Remaining gates: clean site/migration/uninstall/upgrade lifecycle (C0), controlled real mapping, missing/incorrect actual tax applicability validation, return-tax/discount/period cases, migration rehearsal, backups/full-site version rollback, role UAT and immutable RC. Synthetic5% and untaxed threshold fixtures are not actual tax policy; neither real finance inputs nor production readiness is claimed.


### P0.9.2 / N2 guard authorization and implementation — 2026-10-12

The owner explicitly approved the minimum server-side approval guard proposal. DEC-012 and R1-scope-v1.1 record the narrow amendment. Independent `apps/hardware_erp` is installed in the disposable image; native roles/User Permissions/Workflows remain the workflow engine. N2 implementation and expanded normal/negative verification are complete; see the closeout above. The dated approval blocker below is resolved by this decision; do not request that permission again. No unrelated business customization, integration, API/MCP/Agent or Core change is authorized. N3/N4 follow after N2 acceptance.

### P0.9.2 / N2 approval boundary investigation — 2026-10-11 (historical, scope approval now received)

- **Blocked pending a concrete scope amendment:** frozen R1-09/R1-10 require server-side approval/self-approval/bypass rejection. Native Purchase Order Workflow does not enforce these across direct submit or amount changes in the same REST request. Do not mark N2 complete or silently begin N3/N4/P0.10.
- Added `scripts/phase0-probe-approval.py` (readonly default, explicit localhost-only `--exercise`), two-run sanitized evidence in `phase0/evidence/n2-native-approval-20261011.json`, and `docs/NATIVE_APPROVAL_GAP.md` with actual cases, source explanation, temporary-configuration restoration and the smallest reviewable fix proposal.
- Both six-case probes exit2 as expected gap evidence, NOT acceptance pass: normal10,000 approved; normal10,000.01 rejected; manager same-request amount increase+submit, manager direct submit, creator self-submit, and manager direct submit with native items permlevel2 guard all submit10,000.01. Only Purchase Order is evidenced; do not infer other document types have been tested.
- Submitted probe orders are cancelled; unused drafts removed; the original Workflow semantics and absence of the temporary items Property Setter restored in both runs. Four unused earlier experiment drafts also removed. Cancelled synthetic orders/audit remain; no receipts/invoices/payments/stock/GL created. No unsafe release Workflow enabled.
- Docker Desktop restarted; services started using the existing Chinese overlay with `--no-build`; frontend restart cleared initial502. Health passes with ERPNext16.33.0/Frappe16.31.0/erpnext_zh0.1.1. Original purchase/stock/sales/access validators exit0; reporting twice exit0 with identical stdout; N1 readonly config passes. AR75/AP60 and original stock/GL remain intact. P0.6 access success covers only its original narrow tests and does NOT override the new negative evidence.
- Smallest unblock action: owner approval of the isolated server-side approval guard proposed in `docs/NATIVE_APPROVAL_GAP.md`, as an N2 dependency, followed by R1 scope/DEC amendment and implementation. No Core modification, external API/MCP/Agent, or mixing business controls into the Chinese presentation app is proposed. The confirmation request cites FIRST_RELEASE_SCOPE's explicit scope-amendment rule; approval is pending. Alternative: owner explicitly revises the server-side approval requirement; never silently weaken it.
- After unblocking: complete least-privilege roles/company/warehouse restrictions, full tiered approval/return/cancellation/audit negative tests, then N3 PDF/realtime/scoped Chinese UAT and N4 SOP. Real configuration mapping, migration, recovery and production UAT remain later gates. No commit/push.

### P0.9.1 / N1 execution — 2026-10-09

- Source-controlled isolated `phase0/release-baseline.json`, native REST configure/validate scripts, three safety tests and `docs/NATIVE_CONFIGURATION.md` implement the company/two-warehouse/CNY/fiscal/account/tax/master/UOM/price/credit/terms baseline without Core, global settings, permissions or P0 transaction changes.
- New R1D synthetic company uses native chart (96 accounts including one test-tax leaf), 2026 annual fiscal year, two active warehouses, four nondefault tax templates, one independent item/customer/supplier and CNY price lists. Synthetic tax5%, price60/100, limit1000 and terms30days are calculation fixtures, not real-business facts.
- First customer root-group request failed with native validation; corrected to an independent leaf group and resumed without deleting records or overwriting drift. Corrected apply passed; two readonly configuration and tax readbacks passed with identical respective stdout; final reapply creates/changes nothing.
- Four tax fixtures are draft0 only: quotations `SAL-QTN-2026-00002/00003`, purchase orders `PUR-ORD-2026-00006/00007`; included/excluded inputs both produce net100/tax5/gross105. R1D GL/stock ledger empty. Native numbering remains unchanged.
- Full offline suite18 tests passes; JSON/Python compilation passes. Original P0 reporting after N1 passes and matches pre-N1 stdout apart from logger-added final newline; AR75/AP60, six stock balances, eleven active vouchers, cancellation/return evidence unchanged. Final health passes.
- N1 technical configuration package is complete; real fiscal/account/tax/name/user mappings remain controlled deployment/UAT inputs. Missing-tax approval rejection, actual credit blocking, return/discount/period checks are not inferred from the four drafts.
- Next N2: translate R1-scope-v1 thresholds and responsibility roles into native Workflow/Role/User Permission fixtures; prove boundary values, maker/approver separation and direct API rejection. Do not submit high-impact real transactions, introduce business customization without a native gap, or silently begin N3/M1/A1.

### Latest closeout and review — 2026-10-09

- `erpnext_zh` 0.1.1 uses native Item link/field formatting and `timeline_refresh` to translate composite item titles, CNY words and historical system Info status without rewriting records. No new Core patch; original three approved source changes remain bounded by DEC-010.
- New files: `apps/erpnext_zh/erpnext_zh/display.py`, `public/js/form_display.js`, `scripts/test_phase0_form_display.js`; hooks/version/Chinese Compose image updated. Pure authenticated money conversion has no document lookup, database access or write.
- Fixed container build dependency: pinned Flit wheel with SHA-256 verification and offline installation after two container PyPI DNS failures. Subsequent build/start succeeded. Prior amount display was overwritten by native refresh; scoped formatter correction passed rendered verification.
- Actual 2026-10-09 checks: start and pre/post health exit 0; 15 Python tests; Node hook-contract checks; Node syntax/Python compilation; Chinese catalog and ten print previews; purchase, stock, sales, access and reporting validators; source UI audit; REST original-field readback all passed. Two full reporting stdout values identical. AR CNY 75 / AP CNY 60, six selected stock balances, eleven balanced active GL vouchers and cancelled-payment trace preserved. Commands/evidence are in `docs/PHASE0_VALIDATION.md`.
- Native in-app CUA browser: 1280×720 procurement form and 390×844 fresh-load first viewport; item row expands, Chinese money/status render, no blank page/framework overlay. Resize initially retained a sidebar over content; fresh narrow reload resolved it. Existing socket.io Invalid origin remains. No full mobile workflow or complete site recovery was claimed.
- P0.7 progression is recorded from the owner's direct instruction plus this local review. P0.8 is complete under delegated scope authority, not an approval of fictitious real-company facts.
- Release conditions remain open: native PDF (not retried here), realtime origin, full frozen-screen language/mobile UAT, running-site recovery, real configuration data and migration. Protected standard templates and private/free business text remain unchanged. Optional whole-site language candidates are outside R1; retain the audit queue without claiming zero English.
- Scope: one company/two warehouses/CNY/Chinese business PDF/core trading/seven native reports; no business `hardware_erp`, external integration, independent Business API/MCP/Agent. Existing presentation app remains approved. Purchase/sales thresholds 10,000; financial additional approval 20,000; all makers and approvers separated. Tax templates and real fiscal inputs require controlled P0.9 mapping and financial UAT, not a fabricated universal rate.
- Git baseline `f908acc` matched local `origin/main` before this change; no commit/push has been performed in this task and remote refs were not refreshed. Historic repository paragraphs below are prior snapshots.

The 2026-10-06 packages below are historical evidence. Their former P0.7-review and universal-language gates are superseded only by the dated R1 scope and this closeout; later release gates remain open.

### Owner-directed Chinese presentation package — 2026-10-06

The owner requested inspection of language paths and Simplified Chinese system names. This supersedes the active English-user override, retaining its historical capability evidence.

- Inventory: 7,299 source files hashed; 811 DocType metadata files inspected for 6,165 field labels and Select options. This is not a claim of manual review of every business-logic line.
- Native Translation, site/user language, Property Setters and scoped List Client Scripts translate display names without renaming keys.
- Thin `erpnext_zh` app addresses source-proven app-title/sidebar/autocomplete gaps. The first package did not change Core; the later owner-authorized ZH-3a changes three presentation source files only (DEC-010). Privileges, transactions and accounting rules remain unchanged.
- Ten Chinese print templates render through native HTTP, retaining identifiers and source/target warehouses. Uppercase currency has offline regression tests.
- All five synthetic roles now use Chinese. Permission/approval/audit, purchase, stock, sales and native-reporting regressions passed; stock and AR/AP results are unchanged.
- Use `scripts/phase0-start.sh` with the Chinese Compose overlay; base-only recreation is unsafe after app installation.
- Scope, sources/licensing, checks and limitations: `phase0/localization/README.md`.
- Final restart/browser verification passed for the Chinese list and standard-format detail names, buttons, generator labels, sidebar and autocomplete. Repeat apply reports zero translation/user-language/list-script changes. Fresh login without a forced language query resolves to Chinese; ten native Chinese print previews passed.
- Known boundaries: protected standard Print Formats reject edits; retain original internal language properties and use controlled Chinese business defaults. Optional dynamic screens/help/code examples are not exhaustively browser-tested. Existing realtime origin error and PDF download gap remain. Therefore do not claim universal zero-English coverage or close all release gates.
- Next: resolve or explicitly accept the remaining protected-template/dynamic-screen language boundary, then obtain explicit P0.7 progression review. No P0.8/Phase 1 authorization is inferred.

Historical language statements elsewhere are superseded by this dated package.

### Chinese completion sequence — owner authorized 2026-10-06

Record and push each bounded package. The owner's subsequent explicit patch request authorizes ZH-3a now for proven gaps while ZH-2 remains open; it does not authorize unrestricted Core work.

1. [x] **ZH-1 source triage:** broaden metadata-only inventory to literal Python/JavaScript gettext, metadata descriptions, direct UI sinks and template prose; compare actual Chinese session dictionary. `scripts/phase0-audit-language-ui.py` emits `phase0/localization/ui-source-audit.json` with source path/line and classification. All 7,299 Core hashes match the existing baseline. Counts are occurrences, not distinct verified defects: 27,668 translated; 2,448 missing/identity; 663 Latin-bearing translations; 744 heuristic candidates. No extraction errors reported. Health check and three offline audit tests passed. No Core, business data or runtime settings changed. Dynamic expressions, Vue scripts, template conditions and technical/code values still need manual/runtime review; this is not universal coverage.
2. [ ] **ZH-2 native translation/extensions:** inspect prioritized Desk/form/print/report candidates, fix confirmed dictionary gaps through existing native Translation and presentation extension, verify actual-session readback and rendered flows. Do not translate internal IDs or private user content.
3. [ ] **ZH-3 bounded source fallback:** owner explicitly requested patches; first bounded batch ZH-3a below is complete. Apply only for rendered defects with no native translation hook; fixed hashes, upgrade rejection and source recovery are required. Whole-site fallback/rollback acceptance remains open. Never remove standard-template protection, permissions or accounting validation.
4. [ ] **ZH-4 regression:** browser flows, Chinese print previews and existing purchase/stock/sales/access/report validators; record untested pages, failures and unchanged balances before claiming completion.

ZH-1 was committed and pushed as `6a4e7de`, following `1d73da6`. ZH-1 closeout commands: `./scripts/phase0-check.sh`; `.venv/bin/python scripts/phase0-audit-language-ui.py`; `python3 -m unittest discover -s scripts -p 'test_phase0_language_audit.py' -v`. The full remaining triage queue is committed, not a private runtime dump. P0.7 progression approval and Phase 1 remain blocked separately.

#### ZH-2a — Common form messages and Print Format help (completed 2026-10-06)

- Added 16 controlled messages in `ui-overrides.json`: mandatory-field errors, row/bulk editing, audit attribution, markdown image actions, printing warnings and printer-language help. Existing native Translation APIs apply them; no Core or business-record mutation.
- Browser evidence exposed untranslated CSS/Jinja/Bootstrap prose and corrupted code punctuation in the existing official help translation. `print-help-source.json` snapshots the two native Frappe help keys; `print-help-prose.json` translates only prose. The helper preserves source code blocks, entities and link destinations. Source remains covered by the existing Frappe MIT attribution. Protected standard formats remain unchanged.
- Extended source extraction to HTML metadata options (previously omitted); regenerated actual-session queue: 27,698 translated occurrences, 2,438 missing/identity, 670 Latin-bearing translations, 744 heuristic candidates. The increased Latin count reflects added HTML/help scope, not a claim of new defects. All 7,299 Core hashes still match; no extraction errors. These are not unique defect counts or universal coverage.
- Actual commands passed: `.venv/bin/python -m unittest discover -s scripts -p 'test_phase0*.py' -v` (8 tests); `scripts/phase0-localize.py --apply --verify` via `.venv/bin/python` (18 controlled UI entries read back from a fresh Chinese session, installed catalog coverage, 10 Chinese print previews); repeat `--apply` (zero translation/user/list-script changes); source audit; `python3 scripts/phase0-validate-reporting.py`; `./scripts/phase0-check.sh`.
- Report regression preserved AR CNY 75 / AP CNY 60, six selected stock balances, eleven active GL vouchers and cancelled-payment traceability. No new transactions. Purchase/stock/sales/access execution validators were not rerun in this small translation-only batch; full regression remains ZH-4.
- Frontend testing skill guided rendered checks. Browser plugin is absent; the supported native in-app CUA interface was used. Desktop 1280×720 at localhost:8080: Print Format list → Trial Balance Standard detail → refresh/scroll help. Correct Chinese page identity, meaningful content, no framework overlay, Chinese help and unchanged code examples verified. Screenshot: `/private/tmp/erpnext-zh-help.jpg` (temporary, not committed). Existing `socket.io: Invalid origin` persists; no new localization error observed. Mobile and other dynamic prompts were not exercised.
- **Historical next action:** ZH-2b remained open after this batch. The owner's subsequent direct patch request authorizes the proven ZH-3a defects below, not arbitrary heuristic findings. PDF generation, realtime origin, broad dynamic coverage and P0.7 review remain unresolved.

#### ZH-3a — Guarded presentation-source patch batch (completed 2026-10-06)

- Owner explicitly requested patch repairs. DEC-010 records the presentation-only exception to Core preservation; no database access, permissions, template protection, document IDs, accounting or business validation changed.
- `phase0/localization/patches/manifest.json` and `patch_core.py` implement exact three-file patches with before/after hashes and batch prevalidation. Workflow help translates its title/state/roles/actions; version timeline translates Select/workflow values only; tags retain ID/events and gain a translated accessible name. Ten new controlled dictionary entries also close native onboarding/state gaps.
- Dockerfile builds all three apps (`frappe,erpnext,erpnext_zh`) and complete asset manifest; Compose uses distinct `16.33.0-0.1.0-p1`. First two-app asset build caused `setup_tax_filters` undefined and incomplete procurement form; correction rebuilt ERP assets too, then restart/rendered checks passed. The first failed build is not acceptance evidence.
- Audit scripts retain the immutable upstream inventory and recognize exactly three approved changed files; 7,296 others match. Source inventory regeneration refuses patched targets. Actual queue: 27,706 translated / 2,431 missing-or-identity / 670 Latin-bearing / 743 heuristic occurrences, no extraction errors. These are not unique verified defects.
- Executed: `./scripts/phase0-start.sh`; `.venv/bin/python scripts/phase0-localize.py --verify` (28 controlled UI entries and 10 Chinese print previews); `.venv/bin/python scripts/phase0-audit-language-ui.py`; `.venv/bin/python scripts/phase0-validate-{purchase,stock,sales,access,reporting}.py` separately (all exited 0, reused fixtures, unchanged stock, AR 75/AP 60, 11 active balanced GL vouchers).
- Offline full suite: 15 tests passed. Exact source forward/reverse and Node syntax checks passed for all three patched files. `APPLY_ZH_SOURCE_PATCHES=0` recovery image built successfully; isolated container verified original three upstream hashes and complete framework/ERP bundle manifest. `phase0-audit-language-source.py` on the patched runtime deliberately exited 1 with `Cannot overwrite upstream baseline with patched/drifted sources`; original inventory remained unchanged. Final `./scripts/phase0-check.sh` and `git diff --check` passed. Full running-site recovery was **not** exercised; source recovery is not database rollback.
- Frontend testing skill guided native CUA desktop 1280×720 QA at localhost:8080: procurement form renders; onboarding steps, version status change, tag accessible name and workflow help are Chinese; help opens without changing approval state. Corrected reload no longer logs the ERP-module error; existing socket.io Invalid origin persists. Small-screen and optional pages remain untested.
- **First next bounded package:** close the observed item composite-title, stored English in-words display and English historical activity text through safe presentation/native hooks, without rewriting submitted/private data. Then continue ZH-2b dynamic candidates and full ZH-4 coverage. These residuals, protected-template policy, PDF/realtime failures and P0.7 owner review remain open. Do not claim full-site zero English or start P0.8/Phase 1.

### Phase boundary directive — 2026-10-03

The project owner has reset the delivery boundary:

- **Phase 0 is the complete development and release-candidate preparation phase.** All functionality, native configuration, approved customization, deployment-required integration, migration tooling, automated validation, and release-readiness work for the first deployable ERP release must be completed and accepted here.
- **Phase 1 is the deployment and rollout phase.** It may provision environments, apply the accepted release, migrate approved data, execute deployment/UAT/cutover procedures, and stabilize operations. It must not be used to finish planned product development.
- P0.7 is only the first remaining Phase 0 gate. Passing P0.7 authorizes scope freeze and implementation planning, not progression to Phase 1.
- A Phase 1 deployment defect that requires a business-logic, schema, custom-app, report, integration-contract, or migration-code change must return to Phase 0, produce a new release candidate, and repeat the affected acceptance gates.
- Future Agent, MCP, and multi-Agent work is not silently pulled into the first ERP release. It remains deferred unless the project owner explicitly adds it to the Phase 0 release scope.

`docs/ROADMAP.md` and `docs/DECISIONS.md` now record this phase boundary at milestone level. This handoff remains the source for the ordered daily execution plan; P0.8 must refine the approved first-release scope without moving development into Phase 1.

Simplified Chinese is the native site default, with a proven English per-user override. Native role separation and configurable approval/audit workflows passed. `AR-004`, `AP-004`, and `REP-001` through `REP-010` have executed report evidence. Bilingual HTML print previews passed; LANG-003 remains `Configurable` because Chinese output is partly English and native PDF download failed. The Gap Analysis is complete. P0.8–P0.12, Phase 1, `hardware_erp`, Business API, MCP, Agent, and multi-Agent implementation remain uncompleted or deferred as scoped.

## P0.7 Technical Closeout — 2026-10-06

Implementation and local technical verification are complete. Two final full reporting runs exited `0` with identical stdout; JSON parsing, Python compilation, pre/post health checks, and diff review passed. This does not record owner acceptance or an independent Web GPT review. The remaining P0.7.8 item is the explicit progression review decision.

Smallest next action: review `docs/PHASE0_VALIDATION.md` and `docs/PHASE0_GAP_ANALYSIS.md`, accept or request changes to the synthetic native-discovery evidence and classified limitations, then record that decision here before changing the task to P0.8. First-release business scope and deployment readiness are separate later approvals.

P0.7 per-package trace (all listed commits pushed to `main`):

| Package | Commit | Evidence/change |
|---|---|---|
| P0.7.1 | `fb64159` | Revalidated transaction/runtime baseline |
| P0.7.2 | `e5b389c` | Native report scenarios and validator |
| P0.7.3 | `30fb27d` | Stock Balance / Stock Ledger |
| P0.7.4 | `5c96aad` | Purchase / Sales Analytics |
| P0.7.5 | `f1a17eb` | AR / AP / General Ledger |
| P0.7.6 | `95ef5bc` | Bilingual HTML previews and rendered screenshots |
| P0.7.7 | `34ded94` | Gap Analysis and purchase-return account assertions |

P0.7.8 changes reconcile this handoff and README with actual implementation, record the final command outcomes in the validation ledger, and leave the progression-review checkbox open. No roadmap phase boundary or durable architecture decision changed in this closeout.

## Review Decision — 2026-10-03

P0.5 sales, customer-return, and transaction-level Accounts Receivable evidence is accepted for progression to P0.6.

The acceptance is based on a fresh local runtime revalidation: ERPNext 16.33.0 and Frappe 16.31.0 passed the health check; the idempotent seed found all expected synthetic master data and opening stock; and two consecutive sales-validator executions exited `0`, reused every transaction document, and reproduced identical stock, outstanding-balance, payment-allocation, return, and party-GL evidence.

The first two health-check attempts returned HTTP 502 after Docker startup because the frontend retained a stale backend address. Restarting only the disposable `frontend` container refreshed its upstream address and the full health check passed. This recovery is recorded in `docs/PHASE0_VALIDATION.md`.

## Review Decision — 2026-09-05

Web GPT reviewed the latest `main` repository state after commit:

`af6b1db8a15c0278ce08888d6709a3d77d82107f` — `test: validate phase 0 purchase and stock flows`

The review found sufficient repository and recorded runtime evidence to accept the completed purchase and stock validation work and authorize progression to native sales validation.

This review did **not** independently re-run the user's local Docker/ERPNext environment. It accepts the committed implementation, validation logic, document IDs, REST/GL readback evidence, and recorded command results as sufficient handoff evidence for progression.

Repository implementation and future observed runtime behaviour continue to outrank this review if a conflict is discovered.

## Verified Current State

### Repository and collaboration state

- Repository: `kekepepe/erpnext-agent`.
- Branch: `main`.
- November features and evidence were captured in eight checkpoints from `f4ad41f` to `995da6f`. The subsequent pilot commit includes this handoff. The owner authorized pushing the batch to `origin/main`.
- Repository visibility is intentionally **public** for the current Web GPT → GitHub → Codex collaboration workflow.
- Public visibility is a collaboration requirement only. It is not permission to commit real company data.
- Only code, synthetic data, sanitized examples, non-sensitive documentation, and validation evidence may be committed.
- No independent hosted CI runtime evidence is recorded for these P0.7 checks; the prior Web GPT review recorded no Actions run or combined status for its then-reviewed commit.
- Current transaction-validation evidence therefore comes from the recorded local Phase 0 runtime execution, not an independent hosted CI ERPNext environment.

### Phase 0 environment

The repository contains a disposable ERPNext/Frappe v16 Phase 0 environment.

Configured baseline:

- ERPNext image: `frappe/erpnext:v16.33.0`
- MariaDB: `11.8`
- Redis: `6.2-alpine`
- Site: `frontend`
- Local endpoint: `http://localhost:8080`

`scripts/phase0-check.sh` validates:

- Docker availability
- Compose configuration
- `create-site` completion
- required running services
- ERPNext/Frappe 16.x versions
- HTTP ping response

Latest evidence recorded in `docs/PHASE0_VALIDATION.md`:

- runtime validation date: `2026-10-06 +0800`
- ERPNext: `16.33.0`
- Frappe: `16.31.0`
- `create-site`: exited successfully with exit code `0`
- nine required long-running services running
- HTTP ping returned `{"message":"pong"}`
- `./scripts/phase0-check.sh` exited `0`

The environment remains disposable. Every future transaction-validation task must rerun the health check rather than assume this runtime remains healthy.

### Reproducible synthetic dataset

The Phase 0 dataset is source-controlled in:

- `phase0/synthetic-data.json`

It is applied through:

- `scripts/phase0-seed.py`

The seed uses authenticated ERPNext REST APIs rather than direct database access.

Verified dataset:

- company:
  - `Phase Zero Hardware Trading Demo`
  - abbreviation `PZH`
  - China
  - CNY
- 2 P0 warehouses
- 4 P0 item groups
- Piece, Box, and Carton UOM coverage
- 3 P0 suppliers
- 3 P0 customers
- 20 P0 stock items
- 40 Item Price records
  - one Standard Buying price per item
  - one Standard Selling price per item
- 18 non-zero opening-stock item rows
- 2 intentionally zero-stock items
- submitted Opening Stock Stock Reconciliation:
  - `MAT-RECO-2026-00001`
- multi-level UOM example:
  - `P0-CO-SCREW`
  - Piece = `1`
  - Box = `50`
  - Carton = `500`

A final recorded rerun of:

    python3 scripts/phase0-seed.py

exited `0`, found all expected entities as existing, and did not create duplicate opening-stock transactions.

### Native purchase validation

Native purchase-flow validation passed on 2026-09-05 through:

- `phase0/purchase-validation.json`
- `scripts/phase0-validate-purchase.py`

Recorded supported cases:

- `PUR-001` through `PUR-010`
- `RET-002`
- `RET-004`
- `AP-001`
- `AP-002`
- `AP-003`
- `AP-005`

Recorded execution evidence includes:

- Purchase Orders:
  - `PUR-ORD-2026-00001`
  - `PUR-ORD-2026-00002`
  - `PUR-ORD-2026-00003`
- Purchase Receipts:
  - `MAT-PRE-2026-00001` through `MAT-PRE-2026-00004`
- Purchase Return:
  - `MAT-PRE-2026-00005`
  - linked to `MAT-PRE-2026-00004`
- Purchase Invoices:
  - `ACC-PINV-2026-00001` — CNY 152
  - `ACC-PINV-2026-00002` — CNY 120
- Payment Entries:
  - `ACC-PAY-2026-00001` — fully allocated CNY 152
  - `ACC-PAY-2026-00002` — partially allocated CNY 60
- final invoice outstanding balances:
  - CNY 0
  - CNY 60
- final tested main-warehouse balances:
  - hammer: 28
  - screwdriver: 58
  - screw: 650 Piece
- GL evidence proved:
  - supplier payable creation
  - full settlement
  - partial settlement
  - corresponding cash entries
- alternate-UOM purchase:
  - 2 Box of screws converted to 100 Piece
- purchase return:
  - 1 Box converted to -50 Piece

Preserve the existing CNY 60 open supplier payable. It is useful later for `AP-004` and reporting validation.

### Native stock validation

Native stock validation passed on 2026-09-05 through:

- `phase0/stock-validation.json`
- `scripts/phase0-validate-stock.py`

All `STK-001` through `STK-010` are recorded as `Supported`.

Recorded evidence includes:

- Opening Stock:
  - `MAT-RECO-2026-00001`
  - 18 document rows
  - 18 matching Stock Ledger Entry resulting balances
- Delivery Note:
  - `MAT-DN-2026-00001`
  - reduced `P0-AC-BITSET` from 20 to 18 Piece
- Material Transfer:
  - `MAT-STE-2026-00001`
  - moved 3 `P0-AC-GOGGLES`
  - main warehouse final quantity 12
  - secondary warehouse final quantity 3
- Stock Reconciliation:
  - `MAT-RECO-2026-00002`
  - adjusted `P0-AC-TOOLBOX` from 6 to 5 Piece
  - valuation rate CNY 95
- zero-stock / insufficient-stock evidence:
  - ERPNext rejected submission of `MAT-DN-2026-00002`
  - tested item: `P0-PT-SAW`
  - quantity remained zero
- item-level balances matched source-controlled expectations
- warehouse-level query returned:
  - 18 non-zero items in main warehouse
  - 3 goggles in secondary warehouse
- a second complete validator run reused existing documents and reproduced the same balances without duplicate stock movements

### Native sales, customer-return, and Accounts Receivable validation

Native sales validation passed on 2026-09-06 through:

- `phase0/sales-validation.json`
- `scripts/phase0-validate-sales.py`

Recorded supported cases:

- `SAL-001` through `SAL-010`
- `RET-001`
- `RET-003`
- `RET-005`
- `AR-001`
- `AR-002`
- `AR-003`
- `AR-005`

Recorded execution evidence includes:

- Quotation `SAL-QTN-2026-00001`
- Sales Orders `SAL-ORD-2026-00001` through `SAL-ORD-2026-00003`
- outbound Delivery Notes `MAT-DN-2026-00003` through `MAT-DN-2026-00006`
- customer return Delivery Note `MAT-DN-2026-00007`, linked to `MAT-DN-2026-00006`
- Sales Invoices `ACC-SINV-2026-00001` through `ACC-SINV-2026-00003`
- credit note `ACC-SINV-2026-00004`, linked to `ACC-SINV-2026-00003`
- customer Payment Entries `ACC-PAY-2026-00003` and `ACC-PAY-2026-00004`
- full-payment invoice total CNY 84 and final outstanding CNY 0
- partial-payment invoice total CNY 125, payment CNY 50, and preserved outstanding CNY 75
- alternate-UOM delivery of 1 Box converted to 50 Piece
- return of -1 Box / -50 Piece restored the screw balance to 650 Piece
- party-specific receivable GL debits of CNY 84, 125, and 32.5
- payment receivable GL credits of CNY 84 and 50
- credit-note receivable GL credit of CNY 32.5
- final main-warehouse quantities: pliers 16, measuring tape 25, screws 650 Piece

The first transaction-producing run created all documents but failed its final assertion because it expected a fully returned Sales Order to remain 100% delivered. Observed ERPNext v16 behaviour correctly represents the returned order as net `per_delivered = 0`, `status = To Deliver`. The assertion was corrected, and two following complete runs exited `0`, reused every document, and reproduced identical final evidence without duplicate effects.

`AR-004` remains `Not Tested`: the open CNY 75 receivable was preserved for the later reporting task, but no Accounts Receivable report was executed here.

### API boundary already demonstrated during Phase 0

The reusable client:

- `scripts/phase0_api.py`

uses ERPNext HTTP REST resources and explicitly called whitelisted ERPNext methods.

Current Phase 0 scripts do **not** require direct MariaDB access to perform tested transactions.

This is consistent with the architectural constraint that future automation must operate through reviewed ERP service/API boundaries.

Do not interpret the current Phase 0 REST client as the final Business API layer. The governed Business API remains a later phase.

### Areas still not proven

No valid execution evidence currently proves completion of:

- fully localized formal customer/supplier-facing output and downloadable PDF output
- explicit P0.7 progression review acceptance
- approved first-release scope and Phase 0 development plan
- production-ready native configuration and any approved `hardware_erp` customization
- migration rehearsal, release candidate, and deployment-readiness acceptance
- Phase 1 deployment and rollout
- `hardware_erp` Custom App
- governed Business API
- MCP Server
- Agent implementation
- multi-Agent orchestration

These must remain incomplete until actual evidence exists.

`ERP与AI智能体设计笔记.md` remains architectural intent and product direction only. It is not implementation evidence.

## Completed

- [x] Selected ERPNext/Frappe v16 as the ERP Core direction.
- [x] Initially defined native-capability discovery; expanded Phase 0 to complete first-release development and release preparation under DEC-008.
- [x] Bootstrapped a disposable local ERPNext v16 validation environment.
- [x] Pinned Phase 0 container images.
- [x] Added startup and teardown instructions.
- [x] Added `scripts/phase0-check.sh`.
- [x] Recorded historical successful runtime baseline on 2026-08-30.
- [x] Revalidated the Phase 0 runtime.
- [x] Established GitHub as the daily Web GPT ↔ GitHub ↔ Codex coordination channel.
- [x] Established `AGENTS.md`, `docs/AI_HANDOFF.md`, `docs/ROADMAP.md`, and `docs/DECISIONS.md`.
- [x] Established Obsidian as milestone knowledge storage rather than per-task coordination.
- [x] Confirmed public repository visibility is intentional for the current collaboration workflow.
- [x] Added a reproducible REST API seed.
- [x] Initialized the synthetic Phase 0 company and representative master data.
- [x] Initialized 20 items.
- [x] Initialized 3 suppliers.
- [x] Initialized 3 customers.
- [x] Initialized 2 warehouses.
- [x] Initialized 40 buying/selling Item Price records.
- [x] Initialized meaningful Piece / Box / Carton UOM scenarios.
- [x] Submitted reproducible opening stock.
- [x] Established `docs/PHASE0_VALIDATION.md`.
- [x] Executed native purchase validation `PUR-001` through `PUR-010`.
- [x] Verified full receipt.
- [x] Verified multiple partial receipts.
- [x] Verified alternate-UOM purchasing.
- [x] Verified Purchase Invoice and supplier payable creation.
- [x] Verified full supplier payment.
- [x] Verified partial supplier payment.
- [x] Verified purchase return.
- [x] Executed native stock validation `STK-001` through `STK-010`.
- [x] Verified opening-stock ledger evidence.
- [x] Verified delivery stock reduction.
- [x] Verified warehouse transfer.
- [x] Verified stock reconciliation.
- [x] Verified zero-stock query behaviour.
- [x] Verified native insufficient-stock rejection.
- [x] Verified item-level and warehouse-level stock queries.
- [x] Verified purchase and stock validators can be rerun without duplicating their tested stock movements.
- [x] Web GPT reviewed the committed purchase/stock evidence on 2026-09-05 and accepted progression to the sales-validation task.
- [x] Added reproducible source-controlled sales-validation scenarios.
- [x] Executed native sales validation `SAL-001` through `SAL-010`.
- [x] Verified Quotation to Sales Order mapping, full delivery, and multiple partial deliveries.
- [x] Verified alternate-UOM selling and the 1 Box to 50 Piece stock effect.
- [x] Verified Sales Invoice receivable creation and full/partial customer settlement.
- [x] Executed and traced customer stock return and Sales Invoice credit-note accounting.
- [x] Executed and recorded `RET-001`, `RET-003`, `RET-005`, `AR-001`, `AR-002`, `AR-003`, and `AR-005`.
- [x] Verified two complete post-correction sales-validator runs reused all documents without duplicate stock or accounting movement.
- [x] Configured Simplified Chinese as the native site default and verified a persistent per-user English override.
- [x] Added five synthetic System Users for purchase, sales, stock, finance, and approval validation.
- [x] Executed `PER-001` through `PER-006` with positive and denied authenticated REST checks.
- [x] Configured and executed native Purchase Order, Sales Order, and Payment Entry Workflows.
- [x] Verified creator/manager separation, submit/cancel transitions, owner/modified-by attribution, and Version audit evidence.
- [x] Re-ran the P0.6 validator idempotently and re-ran P0.5 sales/AR regression successfully.
- [x] Executed native stock, purchase, sales, AR/AP, and General Ledger reports with source-voucher/REST traceability.
- [x] Verified bilingual HTML print previews and recorded localization/PDF limitations.
- [x] Completed evidence-based Gap Analysis and two identical final reporting regression runs.

## In Progress

- [x] P0.7.8 progression and P0.8 scope freeze recorded on 2026-10-09.
- [x] P0.9.1 / N1 synthetic native configuration baseline completed.
- [x] Execute P0.9.2 / N2 native role/approval package; real mapping and release UAT remain pending.

### P0.7.7 execution record — 2026-10-06

Completed the evidence-based `docs/PHASE0_GAP_ANALYSIS.md`: six configuration/process/operational items, each with impact, evidence, implementation path, owner role, and P0.8/P0.9/P0.12 disposition. No executed case currently justifies `hardware_erp` or ERPNext Core modification.

Extended `phase0/reporting-validation.json` and `scripts/phase0-validate-reporting.py` to assert the purchase return's submitted status, `is_return`, original receipt linkage, exact GL accounts, and CNY 17.5 debit/credit reversal. Updated `docs/PHASE0_VALIDATION.md` with that evidence and the native-discovery conclusion.

JSON parsing and Python compilation passed. Two complete reporting-validator runs exited `0` and their full outputs were identical, including all four print-preview hashes. Health checks before and after those runs exited `0`. P0.7.8 documentation reconciliation and review-gate closeout follow this work package.

## Problems / Risks

### Runtime lifecycle

The Phase 0 environment is disposable.

A previous Docker Desktop stopped-state blocker was resolved, but that does not prove Docker is running for the next task.

For any future transaction validation:

- check Docker
- start/reuse the Phase 0 stack
- run `./scripts/phase0-check.sh`
- stop if runtime health cannot be re-established

Do not claim current runtime health from an old timestamp.

### Shared mutable Phase 0 dataset

Purchase and stock validation intentionally changed synthetic inventory and accounting state.

The sales validator uses the **current validated state** and scenarios whose final state can be deterministically read back after execution.

Do not assume original opening quantities still exist.

Prefer dedicated scenario customers/items or explicit baseline reads so that one validator does not make another validator's expected state ambiguous.

### Idempotency

Submitted ERPNext transactions are not disposable individual API calls.

A rerun must:

- detect already-created scenario documents
- verify their contents
- reuse them when they match
- avoid submitting duplicate Sales Orders, Deliveries, Invoices, Payments, or Returns
- fail visibly when an existing document conflicts with source-controlled expectations

Do not obtain apparent idempotency by silently skipping validation.

### Accounts Receivable evidence

A submitted Sales Invoice alone is not sufficient proof of AR behaviour.

The validator should verify, where ERPNext exposes appropriate native evidence:

- submitted Sales Invoice
- customer
- grand total
- outstanding amount
- receivable GL posting
- full-payment settlement
- partial-payment settlement
- Payment Entry references
- traceability back to the source sales document

Do not infer accounting correctness from document status alone.

### Sales return evidence

A sales return must not be treated as proven merely because ERPNext exposes a return button or method.

Execution evidence should verify:

- returned quantity
- source-document linkage
- negative/return quantity semantics
- restored inventory where applicable
- accounting reversal/credit effect where applicable
- resulting outstanding balance or credit behaviour if an invoice return is used

Use native whitelisted ERPNext operations where possible.

Preserve any failed method/API attempt in the evidence ledger.

### UOM conversion

At least one sales scenario must exercise an alternate UOM against a Piece stock UOM.

A suitable existing dataset example is:

- `P0-CO-SCREW`
- 1 Box = 50 Piece
- 1 Carton = 500 Piece

The validator must compare sales UOM quantity with resulting stock quantity rather than only checking the displayed order UOM.

### Public repository boundary

Never commit:

- production passwords
- API tokens
- reusable credentials
- real customer data
- real supplier data
- real internal prices
- confidential contracts
- personal information
- non-public financial data
- production exports

Only synthetic/sanitized Phase 0 evidence may be recorded.

### No independent CI ERPNext execution

The latest reviewed commit has no recorded GitHub Actions execution or combined commit status.

This is not a blocker for the current local Phase 0 validation workflow.

Do not describe the local ERPNext transaction evidence as independently reproduced by hosted CI.

Static CI may be added later if useful, but do not let CI infrastructure work displace the current Phase 0 evidence task.

### Premature customization

Do not create:

- Custom Fields
- Custom DocTypes
- Server Scripts
- Frappe Custom App
- custom reports
- ERPNext Core modifications

unless a later evidence-based Gap Analysis establishes that native configuration/process behaviour is insufficient.

### Premature Agent/API work

Do not start:

- `hardware_erp`
- production/staging architecture
- Business API design implementation
- MCP Server
- Agent
- multi-Agent orchestration

during the current task.

## Next Actions

### v2.2 Batch 2

- [x] V22-REQ-04～07 本地集成、12.25 合成站与浏览器验收完成。可从 [工作台](http://localhost:8080/desk/hardware-workbench) 和 [商品库存](http://localhost:8080/desk/hardware-inventory) 复核。
- [ ] 所有者试用并决定是否单独提交 Batch 2。正式经营核对仍需有发票、回款、红字及多币种的获授权验收数据和财务签收。

### 当前 P0 执行队列（下方 P0.5 等为历史检查表）

- [x] Git 检查点：归档 105 个既有文件，完成敏感信息复核及基线验证。
- [x] W6 Business API v1 契约、本机合成接口与两张录单表单；桌面和窄屏浏览器联调通过。
- [x] W6 ERPNext 适配：完成 `/api/business/v1` 正式适配器与 `/w6-entry` 同源录单页，已在本地可丢弃 R1 站通过 9 项会话/CSRF/角色/仓库越权/并发幂等/版本冲突/零过账验证与九岗位回归；真实岗位和首发范围待确认。
- [x] W0/W1/W2：环境、权限后端、导航框架及基础浏览器验证。
- [x] C0：全新隔离安装、双次迁移、实际停写后卸载重装、双轮回归及脱敏证据归档。
- [x] W3/W5 技术复验：两种尺寸各 38 项、详情语义和岗位权限通过。
- [ ] W4：岗位确认术语、真实异常流程与使用反馈。
- [ ] M1：受控组织/身份/会计映射、完整主数据与期初导入、两次独立演练和失败恢复；合成六单两站/四表七行及中断续跑已通过；完整真实期初和岗位确认仍待输入。
- [ ] A1/W6：合成批次已异站恢复并回读，合成匹配版本回退与十类正式 PDF 已复验；待真实环境容量、实际岗位 UAT、不可变RC与发布准入。Phase 1仍未开始。


## P0 — Current Phase

### P0.5 — Native Sales + Accounts Receivable Validation

This Codex task is complete, revalidated, and accepted as of 2026-10-03.

Execute in this order.

#### P0.5.1 — Inspect and re-establish runtime

- [x] Read:
  1. `AGENTS.md`
  2. `README.md`
  3. `docs/AI_HANDOFF.md`
  4. `docs/ROADMAP.md`
  5. `docs/DECISIONS.md`
  6. `docs/PHASE0_VALIDATION.md`
- [x] Inspect actual Git state.
- [x] Preserve unrelated user changes if the worktree is dirty.
- [x] Confirm the current branch and relationship to `origin/main`.
- [x] Inspect the existing seed, purchase validator, stock validator, REST client, and validation JSON files before designing the sales validator.
- [x] Check Docker availability.
- [x] Start/reuse the Phase 0 stack if necessary:

    docker compose -f phase0/compose.yaml up -d

- [x] Run:

    ./scripts/phase0-check.sh

- [x] Record actual command outcome and runtime evidence.
- [x] If runtime validation fails, preserve the failure and stop transaction work until the smallest concrete blocker is resolved.
- [x] Do not mark runtime validation successful unless the command actually passes.

#### P0.5.2 — Revalidate required synthetic master data

- [x] Run the existing seed idempotently:

    python3 scripts/phase0-seed.py

- [x] Confirm required customers, items, warehouses, selling prices, and UOM conversions still exist.
- [x] Do not reset the database merely to simplify the sales test.
- [x] Do not destroy existing purchase/stock evidence with `down -v`.
- [x] Preserve the CNY 60 open payable unless there is a documented reason the current task requires otherwise.

#### P0.5.3 — Define reproducible sales scenarios

Add the smallest coherent source-controlled sales scenario definition, expected to be similar in role to:

- `phase0/purchase-validation.json`
- `phase0/stock-validation.json`

A likely new file is:

- `phase0/sales-validation.json`

Use only synthetic existing P0 entities.

The scenario set should cover at minimum:

- one standard full-delivery/full-payment sale
- one partial/multiple-delivery and partial-payment sale
- one alternate-UOM sale
- one customer return tied to a previously executed sale

Do not invent extra business requirements merely to increase test count.

The scenario file must define expected quantities, UOMs, rates, customers, warehouses, and payment expectations clearly enough for deterministic validation.

#### P0.5.4 — Implement native sales validator

Add the smallest coherent validator, expected to be similar in role to:

- `scripts/phase0-validate-purchase.py`
- `scripts/phase0-validate-stock.py`

A likely new file is:

- `scripts/phase0-validate-sales.py`

Reuse `scripts/phase0_api.py` where practical.

Extend shared API helpers only when required by an actual sales-validation need.

Use:

- authenticated ERPNext REST resources
- whitelisted native ERPNext mapping/action methods where required

Do not:

- access MariaDB directly
- patch ERPNext Core
- bypass ERPNext validation/business rules
- create custom DocTypes/fields to make a test pass

#### P0.5.5 — Execute `SAL-001` through `SAL-010`

Validate the existing ledger cases exactly rather than replacing them with a new numbering scheme.

Required coverage:

- [x] `SAL-001` — Create Quotation
- [x] `SAL-002` — Create and submit Sales Order
- [x] `SAL-003` — Deliver full Sales Order quantity
- [x] `SAL-004` — Deliver one Sales Order through multiple partial deliveries
- [x] `SAL-005` — Sell an item using an alternate UOM with conversion
- [x] `SAL-006` — Delivery correctly reduces stock
- [x] `SAL-007` — Create Sales Invoice
- [x] `SAL-008` — Sales Invoice creates Accounts Receivable
- [x] `SAL-009` — Record full customer payment
- [x] `SAL-010` — Record partial customer payment

For each case, record:

- prerequisites
- execution steps
- expected result
- actual result
- relevant document IDs
- REST readback
- stock balance evidence where relevant
- GL/outstanding-balance evidence where relevant
- result state:
  - `Supported`
  - `Configurable`
  - `Gap`
  - `Not Tested`
- notes/failures

Do not force all cases to become `Supported`. The purpose is capability discovery.

#### P0.5.6 — Execute customer sales-return evidence

Validate:

- [x] `RET-001` — Customer returns previously sold goods
- [x] `RET-003` — Sales return reverses stock effects correctly
- [x] `RET-005` — Return-related accounting effects are traceable

Where native ERPNext behaviour separates stock return and invoice/credit accounting behaviour, record that distinction rather than merging different native concepts into a false single workflow.

Document the exact native return path used.

#### P0.5.7 — Execute Accounts Receivable evidence

Validate transaction-level AR cases:

- [x] `AR-001` — Sales Invoice creates customer receivable
- [x] `AR-002` — Full payment clears customer outstanding balance
- [x] `AR-003` — Partial payment reduces outstanding balance correctly

If the current transaction execution also directly proves `AR-005`, record the evidence and result.

Do **not** mark:

- `AR-004` — Outstanding receivables can be reported

as complete unless a real reporting query/report is executed and its output is checked. Reporting is otherwise reserved for the later reporting task.

#### P0.5.8 — Prove idempotency

After the first complete successful execution, run the complete sales validator again.

The second run must:

- reuse matching existing transaction documents
- not duplicate stock movement
- not duplicate accounting movement
- return the same expected final state
- fail if existing documents conflict with the source-controlled scenario

Record the second-run result explicitly.

#### P0.5.9 — Update Phase 0 evidence

Update `docs/PHASE0_VALIDATION.md` in the same implementation change.

For each executed case:

- replace `Not Tested` only when valid execution evidence exists
- preserve failed attempts
- preserve blocked attempts
- preserve unexpected native behaviour
- record document IDs
- record actual balances
- record accounting evidence
- record idempotent rerun evidence

Do not rewrite failed exploration attempts as if they never happened.

#### P0.5.10 — Close out the Codex task

Before handoff:

- [x] Run appropriate JSON validation.
- [x] Run Python compilation/static syntax validation for changed scripts.
- [x] Run `./scripts/phase0-check.sh`.
- [x] Run the seed.
- [x] Run the complete sales validator.
- [x] Run the complete sales validator a second time.
- [x] Review `git diff`.
- [x] Review `git status`.
- [x] Update this `docs/AI_HANDOFF.md` with actual results.
- [x] Record exact changed files.
- [x] Record all relevant document IDs.
- [x] Record outstanding balances.
- [x] Record final affected stock balances.
- [x] Record GL evidence where applicable.
- [x] Record failures and corrections.
- [x] Recommend the next Phase 0 task based on evidence.
- [x] Do not start permissions/reporting work unless this handoff has first been completed.
- [x] Do not start Phase 1+ work.

### P0.6 — Permissions, Roles, Approval and Audit Validation

P0.6 is complete as of 2026-10-03.

Planned next scope:

- [x] Set native System Settings language to Simplified Chinese.
- [x] Validate a representative user's native language override to English and persistence after a new login.
- [x] Record untranslated UI, data, and print-output boundaries without adding a custom language switcher.
- [x] Define representative synthetic Phase 0 roles/users if required.
- [x] Validate relevant purchase permissions.
- [x] Validate relevant sales permissions.
- [x] Validate stock-operation permissions.
- [x] Validate accounting/payment permissions.
- [x] Verify create/read/write/submit/cancel boundaries relevant to the MVP.
- [x] Validate native ERPNext approval/workflow options where relevant.
- [x] Validate approval history / Version / audit trace where applicable.
- [x] Classify results as `Supported`, `Configurable`, `Gap`, or `Not Tested`.
- [x] Avoid customization before the result is known.

### P0.7 — Reporting Validation and Gap Analysis

P0.7 implementation and technical closeout are complete. Its explicit progression review remains the first unchecked P0 item.

Execute the following work packages in order. Do not begin implementation of confirmed gaps or Phase 1 deployment while any P0.7 package remains incomplete.

#### P0.7.1 — Re-establish the evidence baseline

- [x] Run `./scripts/phase0-check.sh` and record the current runtime result.
- [x] Run `scripts/phase0-seed.py` idempotently.
- [x] Re-run purchase, stock, sales, and access validators when required to prove that the reporting source transactions and configuration still match their recorded state.
- [x] Confirm the preserved CNY 60 supplier payable and CNY 75 customer receivable still exist.
- [x] Preserve cancelled P0.6 approval fixtures as audit evidence; do not include their reversed amounts in open-balance expectations.

#### P0.7.2 — Define reproducible reporting scenarios

- [x] Add the smallest source-controlled reporting expectation file, `phase0/reporting-validation.json`.
- [x] Add an idempotent native-report validator, `scripts/phase0-validate-reporting.py`.
- [x] Use ERPNext report/query APIs and reviewed REST boundaries; do not query MariaDB directly.
- [x] Define expected rows, quantities, parties, vouchers, and balances before marking a report supported.
- [x] Treat a report name or visible menu item as insufficient evidence without executing and checking its output.

#### P0.7.3 — Validate stock reporting

- [x] `REP-001` — Stock Balance reports current quantity by item.
- [x] `REP-002` — Stock Balance or equivalent native output separates warehouse quantities correctly.
- [x] Validate Stock Ledger movement history for opening stock, receipt, delivery, transfer, reconciliation, and return documents.
- [x] Trace selected report quantities back to their Stock Ledger Entry and source voucher identifiers.

#### P0.7.4 — Validate purchase and sales reporting

- [x] `REP-003` — Purchase history/status can be reported by supplier.
- [x] `REP-004` — Purchase history/status can be reported by item.
- [x] `REP-005` — Sales history/status can be reported by customer.
- [x] `REP-006` — Sales history/status can be reported by item.
- [x] Verify report totals and quantities against the already validated Purchase Orders and Sales Orders; preserve receipt, delivery, and return traceability under Stock Ledger evidence.
- [x] Record how cancelled P0.6 fixtures appear or are excluded.

#### P0.7.5 — Validate AR, AP, and General Ledger reporting

- [x] `AR-004` / `REP-007` — Accounts Receivable reports the preserved CNY 75 customer balance against the correct invoice and customer.
- [x] `AP-004` / `REP-008` — Accounts Payable reports the preserved CNY 60 supplier balance against the correct invoice and supplier.
- [x] `REP-009` — General Ledger reports the expected invoice, payment, credit-note, and cancellation postings.
- [x] `REP-010` — Selected report balances trace back to native source vouchers without manual database lookup.
- [x] Confirm the cancelled CNY 1 P0.6 Payment Entry has no net open-balance effect while its audit/accounting reversal remains traceable.

#### P0.7.6 — Close the remaining language/output boundary

- [x] `LANG-003` — Execute Chinese and English print/preview output for representative purchase and sales documents.
- [x] Distinguish interface translation, saved master/transaction data, standard print labels, and custom translated content.
- [x] Classify bilingual output as `Configurable` from actual rendered evidence; record the mixed-language standard format and failed PDF generation separately.
- [x] Do not build custom print formats merely to force a passing Phase 0 result.

#### P0.7.7 — Produce the evidence-based Gap Analysis

- [x] Review every `Not Tested`, `Configurable`, failed, or unexpected case in `docs/PHASE0_VALIDATION.md`.
- [x] Create `docs/PHASE0_GAP_ANALYSIS.md` only after the report and bilingual-output evidence above exists.
- [x] Classify each confirmed issue as native configuration, acceptable process adjustment, integration, customization, deferment, or unresolved investigation.
- [x] Record business impact, evidence, workaround, recommended owner, and Phase 0 implementation or explicit post-release deferral for each item.
- [x] Do not classify a preference as a technical gap without execution evidence.

#### P0.7.8 — P0.7 closeout and review gate

- [x] Run JSON validation and Python compilation for every new or changed scenario/validator.
- [x] Run the complete reporting validator twice and prove idempotent read-only results.
- [x] Re-run `./scripts/phase0-check.sh`.
- [x] Review `git diff`, `git diff --check`, and `git status`.
- [x] Update `docs/PHASE0_VALIDATION.md`, this handoff, and the Gap Analysis with actual results and failures.
- [x] Confirm the native-discovery subset of Phase 0 exit criteria in `docs/ROADMAP.md` has evidence; the complete development/release criteria remain pending P0.8–P0.12.
- [x] Owner-directed P0.7 progression and local evidence review recorded 2026-10-09; Phase remains 0.

Expected P0.7 deliverables:

- `phase0/reporting-validation.json`
- `scripts/phase0-validate-reporting.py`
- updated `docs/PHASE0_VALIDATION.md`
- `docs/PHASE0_GAP_ANALYSIS.md` after evidence is sufficient
- updated `docs/AI_HANDOFF.md`

P0.7 must remain read-only with respect to validated business transactions wherever possible. It may create only narrowly scoped report/print evidence when native execution requires it, and must preserve all existing P0 balances and audit fixtures.

### P0.8 — First-release scope freeze and phase-document alignment

Begin only after P0.7 evidence and the Gap Analysis are reviewed. This gate turns evidence into an approved, testable first-release scope.

- [x] Build a requirement-to-evidence matrix for purchase, stock, sales, returns, AR, AP, reporting, language/print, permissions, approvals, audit, and required operating controls.
- [x] For every confirmed requirement, record one disposition: native configuration, process/SOP, `hardware_erp` customization, deployment-required integration, or explicit post-release deferral.
- [x] Label each item `Must`, `Should`, or `Deferred`; no `Must` item may have an unresolved owner, acceptance criterion, or implementation path.
- [x] Define measurable acceptance criteria and the validation layer for every `Must` and accepted `Should` item.
- [x] Freeze the first-release functional scope, supported organization structure, roles, approval matrix, language/print boundary, reports, and data-migration scope.
- [x] Decide whether `hardware_erp` is required. If no confirmed gap requires it, record that the first release remains native/configuration-only.
- [x] Explicitly decide whether any external integration or governed Business API is required for the first deployment. Keep MCP and Agent work deferred unless separately approved by the project owner.
- [x] Verify that the approved first-release scope remains consistent with the Phase 0 development / Phase 1 deployment boundary in `docs/ROADMAP.md`.
- [x] Refine `docs/DECISIONS.md` only if P0.8 introduces another durable architecture, security, or workflow decision beyond the recorded phase boundary.
- [x] Update this handoff so the first unchecked P0 item is the first approved implementation package.

P0.8 deliverables:

- approved requirement-to-evidence and scope matrix
- updated `docs/PHASE0_GAP_ANALYSIS.md`
- confirmed phase alignment across `docs/ROADMAP.md`, `docs/DECISIONS.md`, and this handoff
- ordered Phase 0 implementation backlog with owners and acceptance evidence

P0.8 completed 2026-10-09 under explicit delegated scope authority. Deliverable: `docs/FIRST_RELEASE_SCOPE.md` (R1-scope-v1). Implementation and production UAT are not completed by this scope freeze. First package is N1 / P0.9.1; all real data stays outside the public repository.

### P0.9 — Complete native ERP configuration and operating model

Implement and source-control every approved native/configuration-first requirement before writing custom code for the same need. N1–N4 technical packages completed 2026-10-12. Real-business mapping/acceptance remains a release gate, not a claimed N1 production deployment.

- [x] P0.9.1 / N1: implement and twice verify the isolated native organization/fiscal/account/tax/master/UOM/pricing/terms/credit technical baseline; real mapping and UAT remain explicitly pending in `docs/NATIVE_CONFIGURATION.md`.
- [x] Finalize least-privilege roles, User Permissions, approval thresholds, Workflows, segregation of duties, and audit retention settings. **Complete 2026-10-12:** native controls plus the approved guard dependency (DEC-012) verified; real UAT remains A1.
- [x] Finalize required native reports, dashboards, print formats, language settings, and customer/supplier-facing output.
- [x] Store reproducible fixtures, exports, scripts, or documented configuration steps without committing secrets or real business records.
- [x] Write operator SOPs for master data, purchase, receiving, stock, sales, returns, AR/AP, approval, reconciliation, period operations, and exception handling.
- [x] Add automated or repeatable acceptance checks and rerun affected regression validators twice where idempotency applies.
- [x] Update validation evidence and close each native/configuration item against its requirement ID.

### P0.10 — Implement only approved customization gaps

This package is conditional. Skip it with an explicit evidence-backed decision if P0.8 finds no required customization.

- [x] Create `hardware_erp` only for approved `Must`/accepted `Should` gaps that native configuration or an acceptable process cannot satisfy.
- [x] Trace every custom field, DocType, validation, report, hook, permission rule, and integration point to a frozen requirement and confirmed gap.
- [ ] Preserve ERPNext Core; do not patch core files.
- [x] Add unit/integration/permission tests, fixtures and lifecycle/rollback/upgrade notes for the approved guard; no app schema migration patch required.
- [ ] Verify fresh installation and migration on a clean environment, not only the long-lived disposable Phase 0 site.
- [ ] Run full affected workflow, accounting, stock, access, approval, audit, reporting, and print regressions.
- [ ] Resolve all release-blocking defects in Phase 0 and record remaining non-blockers as explicitly accepted deferrals.

### P0.11 — Complete deployment-required data and integration development

This package includes only capabilities required by the frozen first-release scope.

- [ ] Define source-to-target mappings, ownership, cleansing rules, reconciliation totals, rejection handling, and rollback for opening master and transaction data.
- [ ] Build and version sanitized import templates and migration tooling; never commit production exports, credentials, or private business data.
- [ ] Execute at least one representative migration rehearsal in an isolated environment and reconcile record counts, stock, AR, AP, and accounting balances.
- [ ] Implement only approved deployment-required integrations or Business API operations, with authentication, authorization, least privilege, idempotency, audit logging, error contracts, and retry/reconciliation behaviour.
- [ ] Add contract, negative-permission, failure-recovery, and replay tests for each included integration.
- [ ] Keep direct database access, MCP, Agent, and multi-Agent implementation out of the release unless separately approved in P0.8.

### P0.12 — Build and accept the deployable release candidate

P0.12 is the final Phase 0 gate. Phase 1 remains blocked until every applicable item passes or has explicit owner-approved risk acceptance.

- [ ] Rebuild the candidate from source on a clean, production-like staging environment using documented, repeatable steps.
- [ ] Pin and inventory ERPNext/Frappe, custom app, OS/container, database, queue, and other dependency versions.
- [ ] Run the complete functional regression suite covering purchase, stock, sales, returns, AR/AP, reporting, print, permissions, approvals, audit, customization, integration, and migration scope.
- [ ] Execute security and operational checks for secrets, least privilege, TLS assumptions, session/authentication settings, auditability, logging, monitoring, capacity, and failure recovery.
- [ ] Prove backup and restore on an isolated environment and reconcile critical business balances after restore.
- [ ] Rehearse deployment, migration, smoke test, rollback, and disaster-recovery procedures with measured timings and named owners.
- [ ] Run business UAT against the frozen acceptance matrix and obtain owner sign-off for all release-blocking workflows.
- [ ] Produce a versioned release candidate, immutable manifest/checksums, configuration inventory, migration package, known-issues list, deployment runbook, cutover checklist, rollback plan, and support/escalation plan.
- [ ] Review `git diff`, repository status, validation evidence, open risks, and all deferred items.
- [ ] Obtain explicit deployment-readiness approval before changing `current_phase` to Phase 1.

Phase 0 is complete only when the accepted first-release scope is implemented, reproducible, regression-tested, migration-tested, recoverable, documented, and packaged as a deployable release candidate. Completion of analysis alone is not Phase 0 completion.

## P1 — Deployment and Rollout Only

Phase 1 remains blocked until P0.7 through P0.12 are complete and the deployment-readiness gate is explicitly approved.

Phase 1 may execute only the accepted release candidate and its approved runbooks:

- [ ] Provision and verify staging/production infrastructure, environment separation, domains/TLS, secret management, backups, logging, monitoring, and access ownership.
- [ ] Install the exact accepted ERPNext/Frappe and `hardware_erp` release versions from the Phase 0 manifest.
- [ ] Apply the approved configuration and execute the rehearsed migration/import process.
- [ ] Reconcile master-data counts, stock, AR, AP, accounting balances, permissions, workflows, reports, and integrations.
- [ ] Run deployment smoke tests and the approved production UAT subset; obtain business and technical go/no-go approval.
- [ ] Execute cutover, communication, rollback checkpoints, and support escalation according to the runbook.
- [ ] Monitor the stabilization window and close deployment incidents with evidence.
- [ ] Hand over operating procedures, credentials ownership, backup/restore responsibility, monitoring, known issues, and support ownership.

Phase 1 must not add planned features, new schema, new custom business rules, new reports, or new integration contracts. A purely environmental or configuration deployment correction may be handled in Phase 1 only when it does not change the frozen product behaviour and is recorded. Any product/code/migration change returns the work to Phase 0, creates a new release candidate, and repeats affected P0.12 checks before redeployment.

Do not treat the disposable Phase 0 Compose topology as approved production architecture or as P0.12 production-like evidence.

## Deferred work after the first deployment

Unapproved customization, optional integrations, Business API expansion, MCP, Agent pilots, and multi-Agent orchestration are outside the first-release plan. They require an explicit new scope decision and a new development/validation cycle; they must not be inserted into Phase 1 deployment work.

## Completed P0.5 Acceptance Criteria

The criteria below are retained as completed historical evidence for P0.5. Current P0.7 acceptance and closeout requirements are defined under `P0.7.8` above.

### Repository state

- Codex inspected current Git/GitHub state before changing files.
- Unrelated user changes were preserved.
- Actual implementation was inspected before trusting documentation.
- No unrelated roadmap-phase implementation was added.

### Runtime

- `docker compose -f phase0/compose.yaml config --quiet` succeeds directly or as part of the existing health check.
- `create-site` remains successfully completed.
- required Phase 0 services are running.
- ERPNext reports 16.x.
- Frappe reports 16.x.
- ping returns `pong`.
- `./scripts/phase0-check.sh` exits `0`.
- the current execution date and outcome are recorded.
- any failure remains visible.

### Dataset

- existing synthetic company is used or explicitly revalidated.
- required customers exist.
- required selling prices exist.
- required warehouse exists.
- alternate-UOM test item exists.
- existing purchase/stock evidence is not destroyed.
- real/private business data is not introduced.

### Sales scenario definition

- reproducible source-controlled sales scenarios exist.
- scenarios cover full sale, partial delivery/payment, alternate UOM, and customer return.
- expected quantities and monetary values are defined before validation.
- scenarios are synthetic.
- scenario design avoids accidental duplication with previous stock-test Delivery Notes.

### Sales flow

Actual execution evidence exists for every case marked complete among:

- `SAL-001`
- `SAL-002`
- `SAL-003`
- `SAL-004`
- `SAL-005`
- `SAL-006`
- `SAL-007`
- `SAL-008`
- `SAL-009`
- `SAL-010`

Evidence must include appropriate combinations of:

- submitted/native document status
- customer
- source-document links
- quantities
- UOM
- conversion factor / stock quantity
- delivery percentages/status
- invoice totals
- outstanding amounts
- stock balances
- Payment Entry allocations
- GL rows

### Accounts Receivable

For cases marked complete:

- Sales Invoice creates a traceable customer receivable.
- full payment reduces the tested invoice outstanding balance to zero.
- partial payment leaves exactly the expected outstanding amount.
- Payment Entry references the correct invoice.
- receivable/payment GL effects are checked rather than inferred solely from UI/document status.

### Customer return

For cases marked complete:

- the return references the original sale/delivery/invoice as appropriate.
- returned quantity is verified.
- stock effect is verified.
- accounting effect is verified where applicable.
- resulting source/return relationship is traceable.
- any limitation in native ERPNext return handling is documented rather than hidden.

### Alternate UOM

For the alternate-UOM case:

- sales document UOM is verified.
- conversion factor is verified.
- stock quantity is verified in Piece.
- resulting stock balance matches the converted quantity.

### Idempotency

- the complete sales validator succeeds once.
- the complete sales validator is run again.
- the second run does not create duplicate transactional effects.
- matching existing documents are validated before reuse.
- final balances after rerun equal the expected balances.

### Validation evidence

`docs/PHASE0_VALIDATION.md`:

- records actual execution results
- retains the four allowed result states
- preserves failed attempts
- contains relevant document IDs
- contains actual expected-vs-observed evidence
- does not mark unexecuted cases as complete

### Handoff closeout

Before Codex hands the task back:

- changed JSON files parse successfully
- changed Python scripts compile successfully
- runtime health validation was executed
- sales validator was executed
- idempotent rerun was executed
- `git diff` was reviewed
- `git status` was reviewed
- this `docs/AI_HANDOFF.md` was updated in the same implementation change
- completed and incomplete work are clearly separated
- blockers remain visible
- recommended next action is evidence-based
- no Phase 1, Custom App, API, MCP, Agent, or multi-Agent implementation was started opportunistically

## Existing Execution Records to Preserve

### Synthetic Dataset / Runtime

Previously recorded commands include:

    git pull --ff-only origin main
    docker info
    docker compose -f phase0/compose.yaml up -d
    docker compose -f phase0/compose.yaml ps -a
    ./scripts/phase0-check.sh
    python3 -m json.tool phase0/synthetic-data.json
    python3 -m py_compile scripts/phase0-seed.py
    python3 scripts/phase0-seed.py

Previously recorded results:

- runtime health passed
- JSON parse passed
- Python compilation passed
- final seed exited `0`
- company count `1`
- warehouses `2`
- suppliers `3`
- customers `3`
- items `20`
- Item Prices `40`
- Opening Stock `MAT-RECO-2026-00001`
- 18 non-zero opening-stock rows
- `P0-CO-SCREW` UOM conversions Piece `1`, Box `50`, Carton `500`

Preserved historical seed/runtime failures:

- initial unprivileged Docker access was denied
- Docker Desktop was found stopped and subsequently started
- first opening-stock seed attempt failed because Stock Reconciliation `remarks` cannot be used in the attempted list filter
- second attempt failed because Opening Stock requires an Asset/Liability difference account
- submitted Stock Reconciliation did not retain the expected `remarks`
- final idempotency logic was changed to compare company, purpose, submitted status, and complete item/warehouse/quantity content

Do not remove these records merely because the corrected path now passes.

### Purchase Flow — 2026-09-05

Previously recorded commands include:

    git fetch --prune origin
    ./scripts/phase0-check.sh
    python3 scripts/phase0-seed.py
    python3 scripts/phase0-validate-purchase.py

Recorded evidence:

- Purchase Orders:
  - `PUR-ORD-2026-00001`
  - `PUR-ORD-2026-00002`
  - `PUR-ORD-2026-00003`
- Purchase Receipts:
  - `MAT-PRE-2026-00001` through `MAT-PRE-2026-00004`
- Purchase Return:
  - `MAT-PRE-2026-00005`
- Purchase Invoices:
  - `ACC-PINV-2026-00001`
  - `ACC-PINV-2026-00002`
- Payment Entries:
  - `ACC-PAY-2026-00001`
  - `ACC-PAY-2026-00002`
- invoice totals:
  - CNY 152
  - CNY 120
- outstanding after payment:
  - CNY 0
  - CNY 60
- final tested main-warehouse quantities:
  - hammer 28
  - screwdriver 58
  - screw 650 Piece

Preserved failure:

The first purchase-return attempt used:

`erpnext.controllers.sales_and_purchase_return.make_return_doc`

and received HTTP 403 because that lower-level path was not whitelisted.

The validated implementation uses the whitelisted native wrapper:

`erpnext.stock.doctype.purchase_receipt.purchase_receipt.make_purchase_return`

Do not remove the failed attempt from project evidence.

### Stock Flow — 2026-09-05

Previously recorded commands:

    ./scripts/phase0-check.sh
    python3 scripts/phase0-validate-stock.py
    python3 scripts/phase0-validate-stock.py

Recorded evidence:

- `MAT-RECO-2026-00001` — Opening Stock
- `MAT-DN-2026-00001` — stock-reduction Delivery Note
- `MAT-STE-2026-00001` — Material Transfer
- `MAT-RECO-2026-00002` — Stock Reconciliation
- `MAT-DN-2026-00002` — zero-stock Delivery Note draft rejected at submission
- 18 matching Opening Stock ledger balances
- 18 non-zero main-warehouse items
- 3 `P0-AC-GOGGLES` in secondary warehouse
- second complete validator run reused existing documents and reproduced expected balances

Preserved failure:

The first Opening Stock ledger assertion incorrectly treated Stock Reconciliation `actual_qty` as the final opening quantity.

Observed ERPNext v16 behaviour showed:

- `actual_qty = 0` on the tested opening Stock Ledger Entry rows
- resulting opening balance in `qty_after_transaction`

The validator was corrected to verify:

- `qty_after_transaction`
- warehouse
- valuation rate

Preserve this behaviour as observed native evidence.

### Sales, Customer Return, and Accounts Receivable — 2026-09-06

Commands actually run included:

    git fetch --prune origin
    git pull --ff-only origin main
    docker info
    docker compose -f phase0/compose.yaml up -d
    ./scripts/phase0-check.sh
    python3 scripts/phase0-seed.py
    python3 -m json.tool phase0/sales-validation.json
    env PYTHONPYCACHEPREFIX=/tmp/erpnext-phase0-pyc python3 -m py_compile scripts/phase0-validate-sales.py
    python3 scripts/phase0-validate-sales.py
    python3 scripts/phase0-validate-sales.py
    python3 scripts/phase0-validate-sales.py

Actual runtime and master-data results:

- Docker Desktop was running with all nine Phase 0 long-running services.
- `./scripts/phase0-check.sh` exited `0` with ERPNext 16.33.0, Frappe 16.31.0, and a healthy ping response.
- The seed exited `0`; every required company, customer, item, warehouse, price, UOM, and Opening Stock document was reported as existing.
- The existing CNY 60 supplier payable and all purchase/stock evidence were preserved.

Actual sales and accounting evidence:

- Quotation: `SAL-QTN-2026-00001`.
- Sales Orders: `SAL-ORD-2026-00001` through `SAL-ORD-2026-00003`.
- Outbound Delivery Notes: `MAT-DN-2026-00003` through `MAT-DN-2026-00006`.
- Customer return: `MAT-DN-2026-00007`, linked to `MAT-DN-2026-00006`, quantity -1 Box / -50 Piece.
- Sales Invoices: `ACC-SINV-2026-00001` CNY 84, `ACC-SINV-2026-00002` CNY 125, and `ACC-SINV-2026-00003` CNY 32.5.
- Credit note: `ACC-SINV-2026-00004`, linked to `ACC-SINV-2026-00003`, grand total and outstanding both -CNY 32.5.
- Customer payments: `ACC-PAY-2026-00003` fully allocated CNY 84 and `ACC-PAY-2026-00004` partially allocated CNY 50.
- Final tested invoice outstanding amounts: CNY 0 and CNY 75 for the full and partial scenarios.
- Party receivable GL debits: CNY 84, CNY 125, and CNY 32.5.
- Party receivable GL credits from payments: CNY 84 and CNY 50.
- Party receivable GL credit from the credit note: CNY 32.5.
- Final main-warehouse stock: pliers 16, measuring tape 25, screws 650 Piece.
- `AR-004` remains `Not Tested`; the CNY 75 receivable is intentionally preserved for reporting validation.

Idempotency and failure evidence:

- The first transaction-producing execution created all required documents, then failed the validator's final assertion because it expected the fully returned Sales Order to retain `per_delivered = 100`.
- ERPNext v16 instead reports the returned order's net state as `per_delivered = 0`, `status = To Deliver`; the assertion was corrected to distinguish historical delivery evidence from the post-return net order state.
- Two complete executions after the correction exited `0`, reported all transaction documents as `EXISTS`, and returned identical stock, invoice, payment, return, and GL evidence without duplicate effects.

Changed files:

- `README.md`
- `phase0/sales-validation.json`
- `scripts/phase0-validate-sales.py`
- `docs/PHASE0_VALIDATION.md`
- `docs/AI_HANDOFF.md`

Historical recommendation at the 2026-09-06 handoff: review the completed P0.5 evidence before authorizing P0.6. This recommendation was satisfied by the 2026-10-03 closeout revalidation and acceptance below.

### P0.5 Closeout Revalidation — 2026-10-03

Commands actually run included:

    docker info --format '{{.ServerVersion}}'
    docker compose -f phase0/compose.yaml up -d
    docker compose -f phase0/compose.yaml ps -a
    docker compose -f phase0/compose.yaml restart frontend
    ./scripts/phase0-check.sh
    python3 -m json.tool phase0/synthetic-data.json
    python3 -m json.tool phase0/sales-validation.json
    env PYTHONPYCACHEPREFIX=/tmp/erpnext-p05-pyc python3 -m py_compile scripts/phase0_api.py scripts/phase0-seed.py scripts/phase0-validate-purchase.py scripts/phase0-validate-stock.py scripts/phase0-validate-sales.py
    python3 scripts/phase0-seed.py
    python3 scripts/phase0-validate-sales.py
    python3 scripts/phase0-validate-sales.py

Actual results:

- Docker Engine `29.5.2` was started; all nine required long-running Phase 0 services were running and `create-site` remained exited `0`.
- The first two health-check attempts returned HTTP 502. Logs showed the already-running frontend still referenced the backend's previous container address. Restarting only `frontend` restored the upstream connection; the next complete health check exited `0` with ERPNext `16.33.0`, Frappe `16.31.0`, and a healthy ping.
- Compose configuration, both relevant JSON files, and all five Python scripts passed static validation.
- The seed exited `0`, reported all synthetic entities and `MAT-RECO-2026-00001` as existing, and summarized company `1`, warehouses `2`, suppliers `3`, customers `3`, and items `20`.
- Two consecutive sales-validator executions exited `0`. Both reported the existing Quotation, three Sales Orders, four outbound Delivery Notes, three Sales Invoices, two customer payments, customer return, and credit note without creating duplicates.
- Both runs reproduced final stock of pliers `16`, measuring tape `25`, and screws `650`; invoice outstanding balances `0`, `75`, and `32.5`; payment receivable credits `84` and `50`; and credit-note receivable credit `32.5`.
- P0.5 was accepted and authorized progression to P0.6.

### Language, Permissions, Approval, and Audit — 2026-10-03

Implemented through:

- `phase0/access-validation.json`
- `scripts/phase0-validate-access.py`
- the shared `scripts/phase0_api.py` REST client

Actual results:

- Native System Settings persisted `language = zh`.
- Five synthetic System Users were created for purchase, sales, stock, finance, and approval roles. Authenticated Desk boot pages resolved `zh` for four Chinese users and `en` for the sales user's explicit English override.
- Positive and negative REST checks passed: purchase could access Purchase Order but not Payment Entry/Stock Entry; sales could access Sales Order but not Purchase Order/Payment Entry/Stock Entry; stock could access Stock Entry but not Payment Entry; finance could access Payment Entry/Purchase Invoice/Sales Invoice but not Stock Entry.
- `P0 Purchase Order Approval`, `P0 Sales Order Approval`, and `P0 Payment Entry Approval` were configured as active native Workflows.
- Business creators could create Pending documents but could not execute the manager-only Approve transition. The synthetic approval manager submitted and then cancelled the validation documents through Workflow transitions.
- Final evidence included cancelled Purchase Orders `PUR-ORD-2026-00004` and `PUR-ORD-2026-00005`, cancelled Sales Order `SAL-ORD-2026-00004`, and cancelled CNY 1 Payment Entry `ACC-PAY-2026-00005`.
- Each selected approval fixture had two Version records; `owner` remained the business creator and `modified_by` identified the approval manager.
- A complete rerun reused the five users, three Workflows, and cancelled validation documents without new transaction effects.
- P0.5 sales/AR regression passed afterward with stock `16`, `25`, and `650`, and outstanding balances `0`, `75`, and `32.5` unchanged.

Preserved failures and corrections:

- filtering Purchase Order by `supplier_order_info` was rejected as a non-permitted REST list filter; the validator now queries by allowed party fields and inspects candidate documents
- the first manager-only approver lacked base Item/document access; the synthetic approval identity now combines the relevant User and Manager roles
- the failed approval left `PUR-ORD-2026-00004` Pending; the corrected run recovered, approved, and cancelled it instead of deleting it
- direct API invocation of non-whitelisted `frappe.boot.get_bootinfo` was rejected; resolved language is verified from the authenticated Desk `/app` HTML

Historical P0.6 recommendation: continue to P0.7 reporting and output validation. Those checks are now implemented; see the 2026-10-06 P0.7 closeout above.

## Notes for Next Agent

Before making any change:

1. Read `AGENTS.md`.
2. Read `README.md`.
3. Read this `docs/AI_HANDOFF.md`.
4. Read `docs/ROADMAP.md`.
5. Read `docs/DECISIONS.md`.
6. Read `docs/PHASE0_VALIDATION.md`.
7. Inspect the actual repository.
8. Inspect current Git status.
9. Inspect existing Phase 0 scripts and JSON scenario files.
10. Revalidate the runtime.

Important constraints:

- Actual code, configuration, tests, Git state, and observed runtime behaviour outrank this document.
- The Web GPT review has accepted purchase/stock evidence for progression; it has not independently rerun the user's Docker environment.
- P0.5 sales, return, and transaction-level AR evidence was revalidated and accepted on 2026-10-03.
- P0.6 language, permissions, roles, approval, and audit validation completed on 2026-10-03. Use native ERPNext language settings; do not add a custom language switcher without evidence that native behaviour is insufficient.
- Current task is P0.10 / C0; P0.9 closeout and R1-scope-v1.1 supersede historical tasks.
- Do not renumber or silently replace the existing Phase 0 validation cases.
- Do not mark a test complete without actual execution evidence.
- Use synthetic/sanitized data only.
- Preserve existing purchase/stock evidence.
- Preserve the CNY 60 open payable for later AP/reporting validation.
- Prefer deterministic, source-controlled scenarios.
- Keep validation scripts idempotent.
- Use ERPNext REST/native whitelisted methods rather than direct DB access.
- Preserve ERPNext Core.
- Do not add customization to force a native validation case to pass.
- Record native limitations as `Configurable`, `Gap`, or `Not Tested` according to evidence.
- P0.7/P0.8 and N1 technical baseline are closed for progression; execute N2 first. Phase 1 remains blocked until P0.12 deployment-readiness acceptance.
- Do not begin `hardware_erp` or deployment-required integration development during P0.7. They may begin only if P0.8 approves them and orders them into P0.10/P0.11.
- Do not begin Phase 1 until P0.7 through P0.12 are complete and deployment readiness is explicitly approved.
- Keep MCP, Agent, and multi-Agent work deferred unless the project owner explicitly adds it to a future Phase 0 release scope.
- Treat `ERP与AI智能体设计笔记.md` as direction, not implementation proof.
- Update this handoff in the same change as the implementation/evidence it describes.
- The owner-approved Phase 0 development / Phase 1 deployment boundary is recorded in `docs/ROADMAP.md` and `docs/DECISIONS.md`; keep them aligned if P0.8 changes milestones or introduces another durable decision.
- Do not modify Obsidian during this routine Phase 0 task.
