# 企业 ERP 扩展合成预览候选

候选覆盖基线 `55fc1dda50e525c14b3274b2fbaceaf84485868d` 和 Batch 1–18 白名单增量，位于 `feat/erp-expansion`。18/18 批合成门禁通过。完整候选 SHA 以本地 Git 提交和调度器核对结果为准。预览采用 ERPNext 16.33.0、Frappe 16.31.0、MariaDB 11.8、Redis 6.2 及本地 Frappe Charts。运行入口、停止方法与开关见[操作说明](EXPANSION_PREVIEW_RUNBOOK.md)。

主工作区的对账单转表格和全站语言切换仍是单独的本地改动。检查本地引用、提交路径历史和 stash 未发现可纳入的独立归档。主工作区的已跟踪差异经 `git apply --check` 复核，在工作台、两处应用钩子、业务 API 和交接文档共六个文件需要合并处理。独立归档并获准后才能验证合并产物。本候选中的中英文切换覆盖扩展工作台、电商管理和合成 B2B 界面。

## 五个能力域

| 能力域 | 阶段完成度 | 验收边界与证据 |
| --- | --- | --- |
| 岗位看板与报表 | 合成和所选原生读适配已验证 | 经营、销售、采购、仓储、财务五个面板覆盖授权筛选、钻取、导出和状态呈现。原生报表按授权读取，Q6 未确认口径显示待确认。[指标契约](EXPANSION_METRICS.md) · [读接口](EXPANSION_REPORTS_API.md) |
| 实时工作台与待办 | 合成和原生信号适配已验证 | 授权订阅、重连和快照、撤权清空、受控取样。Batch 7 的合成 HTTP 消费端有 30 个样本，p95 5.855 毫秒，0 错误。实际网络和容量待 UAT。[实时契约](EXPANSION_REALTIME_API.md) |
| 内部电商管理 | 合成流程和选定原生适配已验证 | 渠道、目录、当时价格与可售快照、异常和审计、人工确认及幂等原生销售订单草稿、履约回读、售后与差异。支付、退款、物流通过模拟夹具演练。[电商契约](COMMERCE_API.md) |
| 合成 B2B 客户入口 | 合成环境浏览器已验证 | 授权目录和买方隔离、包装和起订量、地址核对、提交申请、重复回执、缺货转待确认和进度查询。Batch 15 记录 B2B 12 项和内部电商回归 15 项。[Batch 15](../phase0/evidence/erp-expansion/batch-15.json) |
| 自研规则对照试验 | 离线合成对照已验证 | SKU 与单位、包装和报价候选的版本化理由。17 案例中 11 个已解释的预期差异，未预期差异 0。试验无 ERP 写入。[Batch 16](../phase0/evidence/erp-expansion/batch-16.json) |

原生 ERPNext 保持交易和账务权威。扩展持有渠道订单、处理状态、事件和读投影。人工确认后的桥接止于原生销售订单草稿，W6 仍只创建采购入库和销售出库草稿。审批、正式提交、库存及总账、发票、税务与收付款沿用原生流程。合成可售快照到期后转待确认，正式可售承诺仍需预占和并发验收。

## 批次证据索引

| 阶段 | 核查记录 |
| --- | --- |
| 隔离基线、指标、报表 | [1 基线](../phase0/evidence/erp-expansion/batch-1.json) · [2 指标权限](../phase0/evidence/erp-expansion/batch-2.json) · [3 读接口](../phase0/evidence/erp-expansion/batch-3.json) |
| 看板与实时 | [4 经营](../phase0/evidence/erp-expansion/batch-4.json) · [5 销售采购](../phase0/evidence/erp-expansion/batch-5.json) · [6 库存财务](../phase0/evidence/erp-expansion/batch-6.json) · [7 实时服务](../phase0/evidence/erp-expansion/batch-7.json) · [8 实时页面](../phase0/evidence/erp-expansion/batch-8.json) |
| 电商与 B2B | [9 状态存储](../phase0/evidence/erp-expansion/batch-9.json) · [10 目录可售](../phase0/evidence/erp-expansion/batch-10.json) · [11 接单](../phase0/evidence/erp-expansion/batch-11.json) · [12 原生草稿](../phase0/evidence/erp-expansion/batch-12.json) · [13 履约售后](../phase0/evidence/erp-expansion/batch-13.json) · [14 内部电商](../phase0/evidence/erp-expansion/batch-14.json) · [15 B2B](../phase0/evidence/erp-expansion/batch-15.json) |
| 离线试验 | [16 对照门禁](../phase0/evidence/erp-expansion/batch-16.json) · [逐案差异](../phase0/evidence/erp-expansion/batch-16-rule-differences.json) |
| 恢复与候选交接 | [17 全链路、恢复及切回](../phase0/evidence/erp-expansion/batch-17.json) · [18 最终回归、退出码与证据哈希](../phase0/evidence/erp-expansion/batch-18.json) |

Batch 17 的早期中断演练留存 1 条合成确认订单，缺少关联的原生草稿，已标记 `NATIVE_SALES_ORDER_MISSING`。最终备份恢复对比的业务字段差异为 0。早期留存和最终恢复分别计数。验证原件、截图和恢复包留在本机受控目录，仓库保存脱敏证据与恢复文件哈希。

## 真实输入与正式放行

| 责任方 | 待交输入 | 放行证据 |
| --- | --- | --- |
| 所有者、业务负责人 | 首发纳入范围、Q4 岗位与人数、日常操作与授权矩阵 | 冻结版本范围，实际岗位完成 W4 UAT，验证职责分离与仓库访问 |
| 财务负责人 | Q6 税务、成本、毛利、折扣、运费和尾差规则及对账样本 | 原生余额与应收应付复核，确认 2B 与财务指标口径 |
| 英文原单业务负责人 | Q7 来源、目标单据类型与 3–5 家相应来源的脱敏样本 | 批准人工匹配、中英对照新单、ERP 草稿到原生审批流程；验收 N-3/N-5 |
| 渠道负责人和仓储 | 一条真实渠道、SKU、销售单位、定价、结算、配送及退货规则 | 沙盒渠道认证、库存预占、并发与回收、取消和漏单补偿验收 |
| 财务、仓储和渠道负责人 | 支付、退款、结算和物流沙盒及签核规则 | 外部回调、重复保护、金额币种、拆单、退货与对账复核 |
| 数据负责人、运维、所有者 | M1 真实映射及期初底稿，A1 类生产容量、域名/TLS、托管凭据、备份与恢复目标 | 两次独立迁移、余额与库存对账、恢复和回切、故障与并发演练、真实 UAT、不可变生产候选及部署批准 |
| 所有者、财务与仓储 | 拟切换的底座域、维护职责、历史保留和切回时限 | 代表性周期双跑、逐笔及余额核对、迁移回切实测和独立签核 |

本里程碑的验收级别为合成预览，可由运行说明在既有隔离站复验。客户 UAT、正式上线及底座切换待上表对应准入。
