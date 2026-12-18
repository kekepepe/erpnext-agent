# 独立功能设计方案：对账单与原 PDF 订单批量转形式发票表格

**状态**：设计待评审 / 待移交实施（未改代码、未改 Core）  
**适用阶段**：Phase 0 扩展能力（独立工具模块，不修改 ERPNext 核算/库存/审批 Core）  
**关联决策**：DEC-004（不改 Core）、DEC-007（公开仓库零敏感数据）、DEC-018（单租户）、DEC-020（岗位权限前后端一致）、DEC-021（配置化导入 Profile）、DEC-022（分层抽离 L1/L2/L3/L4）、DEC-023（同源 Business API v1）

---

## 1. 背景与目标

业务人员每月需要根据**一份月度对账单（XLSX）**和**一批原始英文采购订单（PDF，单批通常 50–200 份）**，按公司固定格式模板（含抬头、样式及底部印章图片）批量生成对应编号的**形式发票表格（XLSX）**，并完成金额、船名/客户名、明细行、缺失文件与账单外文件的交叉核对。

本方案将该离线脚本流程沉淀为 ERP 系统内一个**独立功能模块「对账单转表格（Statement-to-Invoice Converter）」**，提供：

1. **Web 一站式操作界面**：上传对账单 XLSX、批量 PDF（或 PDF 压缩包 ZIP）及选用模板/配置方案，填写账期前缀与发票日期，一键后台批量转换。
2. **异步任务与进度可视**：通过 Frappe 后台队列执行大批量解析与生成，避免 HTTP 超时与阻塞 Web 进程。
3. **四重自动核对 + 可选独立双引擎复核**：在线查看每张单据状态（通过 / 需人工复核 / 解析失败保留编号 / 缺 PDF / 账单外 PDF），定位差异原因，支持单份下载与整批 ZIP 打包下载。
4. **配置化 Profile（无硬编码客户规则）**：将 PO 号正则、PDF 列坐标、对账单列映射、模板单元格锚点与输出命名规则全部配置化存储；私有业务模板、真实对账单与 PDF 均存放在站点私有文件目录，不进入代码仓库。
5. **清晰边界**：本模块为**单证转换与对账制表工具**，**零库存流水、零总账过账、不自动修改 ERP 正式单据**；数据结构预留对接后续 N-3（英文商品匹配）与 N-5（多格式导入草稿）的扩展点。

---

## 2. 总体架构与分层归属（对齐 DEC-022）

```text
┌──────────────────────────────────────────────────────────────────────┐
│ L1 表现层（apps/erpnext_zh）                                          │
│  - 独立页面：/statement-invoice（www/statement_invoice.{py,html}）     │
│  - 静态资源：public/statement_invoice/{app.js,style.css}              │
│  - 工作台入口：workbench_catalog.json 新增独立功能入口 + 双语切换       │
├──────────────────────────────────────────────────────────────────────┤
│ L3 同源契约层（apps/hardware_erp/hardware_erp/business_api.py）        │
│  - 路由前缀：/api/business/v1/statement-invoices/...                  │
│  - 统一鉴权（登录会话 + CSRF + 角色授权 + 幂等键 + 操作审计）           │
├──────────────────────────────────────────────────────────────────────┤
│ L2 转换与校验引擎（apps/hardware_erp/hardware_erp/statement_invoice/） │
│  - profiles.py      Profile 配置管理（JSON 校验与默认模板）            │
│  - statement.py     对账单 XLSX 解析、多 PO 拆分与辅助明细金额匹配      │
│  - pdf_parser.py    PDF 坐标解析（pdfplumber 主引擎）                  │
│  - xlsx_renderer.py 模板复制、行插入、底部图片锚点下移、自适应行高       │
│  - validator.py     四重金额/字段核对 + 可选 Poppler 独立双引擎复核     │
│  - service.py       批次持久化、异步入队、ZIP 打包、私有文件隔离        │
├──────────────────────────────────────────────────────────────────────┤
│ L4 运行时与存储（MariaDB + Frappe Queue + Site Private Files）         │
│  - 内部表：hardware_erp_stmt_profile / _batch / _batch_item           │
│  - 私有存储：sites/<site>/private/files/statement_invoice/<batch_id>/ │
└──────────────────────────────────────────────────────────────────────┘
```

### 为什么不直接放进原生 Desk Form 或同步接口？

- **并发与超时**：单批 150–200 份 PDF 解析 + XLSX 渲染耗时约 15–60 秒，必须走 `frappe.enqueue(queue="long")` 异步执行，前端轮询状态。
- **隐私隔离**：真实对账单、原 PDF、含公司抬头/公章/银行账号的模板均属于机密业务资料，绝不可存入 `public/files` 或代码库，只能存于站点 `private/files` 并经鉴权接口流式下载。
- **零 Core 侵入**：全部代码位于 `hardware_erp` 和 `erpnext_zh`，不修改 Frappe/ERPNext 源码。

---

## 3. 核心业务流程与关键规则

### 3.1 端到端用户操作流程

```text
1. 管理员/财务/制单员打开「对账单转表格」（/statement-invoice）
   ↓
2. 选择解析方案（Profile）与已上传的形式发票模板（首次可现场上传私有模板）
   ↓
3. 上传：
   - 对账单 XLSX（单文件）
   - 原始订单 PDF（支持多选 PDF 文件，或直接上传一个包含 PDF 的 ZIP 包）
   ↓
4. 填写批次参数：
   - 发票编号前缀（如 202610 → 生成 202610001）
   - 发票日期（YYYYMMDD，如 20261109）
   - 文件命名规则（默认按 Profile，例如 {month}--{seq}.xlsx）
   - 是否启用独立双引擎复核（可选，默认开启当系统检测到 pdftotext 可用时）
   ↓
5. 点击「开始转换」→ 服务端校验上传包大小/格式/CSRF → 生成批次 ID 并入队
   ↓
6. 页面实时显示进度条与阶段（解析对账单 → 解析 PDF → 生成表格 → 校验复核 → 打包）
   ↓
7. 完成后展示汇总看板与逐单核对表（按状态筛选）：
   - 通过（OK）
   - 需人工复核（CHECK_REQUIRED）
   - PDF 解析失败（SKIPPED，已保留账单序号）
   - 账单有但缺 PDF（MISSING_PDF）
   - 账单外 PDF（SKIPPED_NOT_IN_STATEMENT）
   ↓
8. 操作：
   - 查看每单差异说明与详情
   - 单份下载指定 XLSX
   - 一键下载整批 ZIP（所有生成的 XLSX + 逐单核对报告 CSV + 缺失 PDF 清单 CSV + 账单外 PDF 清单 CSV + 可选独立复核 JSON/CSV）
   - 补传缺失或修正后的 PDF 后，在同批次上执行「增量重跑」（保留已匹配且金额一致的已生成表格）
```

### 3.2 对账单解析规则（`statement.py`）

1. **主表行识别**：按 Profile 指定的序号列（如 A 列）和 PO 列（如 B 列）扫描，仅序号列为有效数字且 PO 列非空的行生成正式序号条目；序号为数字但 PO 列为空的行记录到 `blank_sequences`，不误报为缺 PDF。
2. **PO 归一化规则**：
   - 去首尾空白、统一小写。
   - 若 Profile 配置 `strip_base_revision_suffix: "-1"`，则仅去除 `-1` 基础修订尾缀；`-2`、`-3` 等后续修订版**必须原样保留**，绝不把省略修订号当作匹配 `-2` 的通配符。
3. **单行多 PO 拆分**：
   - 当主表同一行 PO 列包含多个 PO 号时，按出现顺序生成同一 `sequence` 下的多条记录（按 `sequence * 1000 + index` 排序），输出文件名与发票号自动附加子序号 `-01`、`-02`（如 `202610012-01`、`10--12-01.xlsx`）。
   - 若 Profile 配置了辅助拆分列（如 `breakdown_po_col` 与 `breakdown_amount_col`），优先从拆分列精确读取各 PO 单笔金额；若无单笔金额，则标记为 `null`（报表标注“无单笔拆分金额”），**绝不臆造分摊金额**。
4. **重复 PO 处理**：若同一 PO 出现在对账单多个序号行，全部保留并独立成单；若输出文件名出现冲突，立即报错阻断。

### 3.3 PDF 解析规则（`pdf_parser.py`）

1. **文件名与正文交叉核验**：分别从文件名与 PDF 正文提取 PO 号并归一化；若不一致，判定解析失败并标明“文件名 PO 与 PDF 正文 PO 不一致”，防止张冠李戴。
2. **表头与总额提取**：
   - 按 Profile 正则提取 PO 号、客户/船名（空白折叠为单空格）、`Total`、目标币种总额（如 `Amount CNY`）。
   - 总额提取支持回退机制：主正则未命中时，截断至交货条款关键词之前，取末尾两个两位小数金额作为 `Total` 与币种总额。
3. **明细行坐标解析**：
   - 使用 `pdfplumber.extract_words(x_tolerance=1, y_tolerance=3, keep_blank_chars=False, use_text_flow=False)` 按行高容差聚合为逻辑行，自动剔除页脚区域（`top >= page.height - footer_margin`）。
   - 起始行判定：首词在行号列 X 区间内且匹配行号格式（如 `\d+\.\d{2}`），同时存在描述列文本与金额列数字。
   - **大数量列宽兼容**：数量列左边界适当放宽（如 `x0 >= 370` 至单位列起点），取该区间内最后一个两位小数 token，避免 `1,008.00`、`5,000.00` 等大数量向左溢出被漏读。
   - **续行描述与备注完整保留**：起始行之后、下一个起始行或 `Total` 之前的续行文本（跨描述列至右侧备注范围）按行保留原貌（规格、品牌、包装备注等）；通过 Profile 可配置的噪声过滤前缀/模式排除页眉页脚与固定条款。
   - **行内折扣提取**：识别价格/金额列附近的百分比 token（如 `-10%`），按 Profile 配置追加 `Discount: <rate>` 至描述，并参与算术校验。
4. **单份失败隔离（不中断整批）**：若某份 PDF 解析抛出异常，不中断其余订单处理；在结果表中**保留其对应账单序号与发票号占位**，状态记为 `SKIPPED` 并记录具体异常信息。

### 3.4 XLSX 形式发票渲染规则（`xlsx_renderer.py`）

1. **严格复用模板样式**：从用户已上传的私有模板复制生成目标文件，逐行复制样式（字体、填充、边框、对齐、数字格式、保护属性）。
2. **动态插行与底部图片/印章锚点同步下移**：
   - 在模板明细区下方插入 `len(line_items)` 行。
   - 遍历工作表 `_images`，对起始行号 `>= inserted_at_row - 1` 的图片锚点，将 `_from.row` 与 `to.row` 同步增加 `line_count`，确保底部签章/图片不与明细行重叠。
3. **中英文混排自适应行高**：
   - 使用 `unicodedata.east_asian_width` 计算每行视觉宽度，按模板品名列宽估算折行行数，动态设置行高（如 `min(400.0, max(18.0, lines * 16.5))`），避免长描述被截断。
4. **精确金额与打印布局**：
   - 全程使用 `Decimal`（`ROUND_HALF_UP`，精度 `0.01`），写入数值并设置 `#,##0.00` 格式，**不写入易错公式**。
   - 按 Profile 锚点写入日期、发票号、客户/船名、PO 号、明细各列及合计行（如 `合计：`）。
   - 设置列宽、`fitToPage=True`、`fitToWidth=1`、`fitToHeight=0`、表头重复打印行（如 `11:11`）及动态 `print_area`。

### 3.5 四重自动核对与可选独立双引擎复核（`validator.py`）

每份生成结果必须执行以下核对，全部通过记 `OK`，任一项存在差异记 `CHECK_REQUIRED`（仍生成 XLSX 供人工核对，并在 `notes` 列出全部差异）：

1. **PDF 内部闭环核对**：明细行金额之和 == PDF `Total` == PDF 目标币种总额。
2. **XLSX 回读闭环核对**：重新读取已保存 XLSX 的 PO 号与合计行，核对与明细行金额之和一致，且扫描整表**无公式单元格或错误值**（`data_type not in ('e', 'f')`）。
3. **对账单交叉核对**：
   - 金额核对：若对账单存在单笔金额，必须与 PDF 总额逐分相等。
   - 船名/客户名核对：去多余空格并忽略大小写后比对，不一致则提示差异。
   - 覆盖率核对：单独输出「对账单存在但未上传 PDF（`MISSING_PDF`）」与「上传了 PDF 但对账单未列出（`SKIPPED_NOT_IN_STATEMENT`）」。
4. **逐行算术核验**：检查 `round(qty * price * (1 - discount), 2) == line_amount`；若 PDF 原始行金额本身存在舍入或人工调价差异，**保留 PDF 原值不擅自篡改**，但标 `CHECK_REQUIRED` 提示人工确认。
5. **可选独立双引擎复核（Poppler 复验）**：
   - 当批次勾选“独立双引擎复核”且运行环境存在 `pdftotext` 时，用 `pdftotext -bbox-layout` + `-layout` 独立再解析一遍原始 PDF，并与已保存 XLSX 逐行逐格（行号、单位、数量、单价、金额、描述去空白文本）比对。
   - 任何描述字符或数值差异均单独归档至 `audit_report.json` 与 `audit_results.csv`，实现“生成与复核解耦”。

---

## 4. Profile 配置化结构（对齐 DEC-021）

所有与特定客户或版式相关的规则均存储在 `hardware_erp_stmt_profile` 表中，**不在代码里写死真实客户名或私有规则**。仓库仅内置脱敏通用默认配置，实际客户规则由管理员通过界面导入或微调。

```json
{
  "profileId": "standard-po-v1",
  "name": "通用英文采购单转形式发票（示例）",
  "poPattern": "\\b[a-z]{3,4}-\\d{7}-\\d+\\b",
  "statementPoTokenPattern": "\\b[a-z]{3,4}-\\d{7}(?:-\\d+)?\\b",
  "stripBaseRevisionSuffix": "-1",
  "pdfRules": {
    "footerMarginPt": 48,
    "lineTolerancePt": 3.0,
    "lineNoMaxX": 45,
    "lineNoPattern": "\\d+\\.\\d{2}",
    "descMinX": 200,
    "descFirstLineMaxX": 370,
    "descContinuationMaxX": 590,
    "qtyMinX": 370,
    "qtyMaxX": 407,
    "unitMinX": 407,
    "unitMaxX": 440,
    "priceMinX": 440,
    "priceMaxX": 520,
    "amountMinX": 520,
    "vesselRegex": "Customer name:\\s*(.*?)\\s+Delivery address:",
    "totalRegex": "\\bTotal\\s+(-?[\\d,]+\\.\\d{2})",
    "currencyAmountRegex": "\\bAmount\\s+CNY\\s+(-?[\\d,]+\\.\\d{2})",
    "fallbackStopRegex": "\\bTime of delivery:",
    "appendDiscountLabel": "Discount: ",
    "skipLinePrefixes": ["TOTAL", "AMOUNT CNY", "TIME OF DELIVERY", "TERMS OF DELIVERY"]
  },
  "statementRules": {
    "sequenceCol": 1,
    "poCol": 2,
    "vesselCol": 3,
    "amountCol": 5,
    "breakdownPoCol": 12,
    "breakdownAmountCol": 13
  },
  "templateRules": {
    "dateCell": "B8",
    "invoiceNoCell": "F8",
    "vesselCell": "B9",
    "poCell": "F9",
    "headerRow": 11,
    "firstItemRow": 12,
    "insertAtRow": 13,
    "totalLabelCol": 5,
    "totalLabelText": "合计：",
    "totalAmountCol": 6,
    "printTitleRows": "11:11",
    "descriptionWrapWidth": 29,
    "columnWidths": { "A": 12.75, "B": 31.0, "C": 7.5, "D": 7.5, "E": 8.5, "F": 12.5 }
  },
  "namingRules": {
    "filePattern": "{batch_tag}--{seq}.xlsx",
    "multiPoFilePattern": "{batch_tag}--{seq}-{sub:02d}.xlsx",
    "invoiceNoPattern": "{prefix}{seq:03d}",
    "multiPoInvoiceNoPattern": "{prefix}{seq:03d}-{sub:02d}"
  }
}
```

---

## 5. 数据表设计（MariaDB 内部表，不污染核心 DocType）

沿用 `hardware_erp/business_api_setup.py` 的建表模式，新增 3 张内部表（由 `patches/configure_statement_invoice.py` 与 `after_install` 幂等创建）：

### 5.1 `hardware_erp_stmt_profile`（解析方案与模板登记表）
| 字段 | 类型 | 说明 |
|---|---|---|
| `profile_id` | VARCHAR(64) PK | 方案唯一标识 |
| `name` | VARCHAR(140) | 方案中文名 |
| `name_en` | VARCHAR(140) | 方案英文名 |
| `config_json` | LONGTEXT | 完整 Profile JSON |
| `template_file_rel` | VARCHAR(255) | 默认私有模板相对路径（位于站点 `private/files/statement_invoice/templates/`） |
| `template_sha256` | VARCHAR(64) | 模板文件校验值 |
| `is_active` | TINYINT(1) | 是否启用 |
| `updated_by` | VARCHAR(140) | 最后维护人 |
| `updated_at` | DATETIME(6) | 更新时间 |

### 5.2 `hardware_erp_stmt_batch`（转换批次主表）
| 字段 | 类型 | 说明 |
|---|---|---|
| `batch_id` | VARCHAR(64) PK | 批次 ID（如 `SI-20261201-XXXXXX`） |
| `profile_id` | VARCHAR(64) | 使用的方案 ID |
| `invoice_prefix` | VARCHAR(32) | 发票号前缀（如 `202610`） |
| `invoice_date` | VARCHAR(8) | 发票日期（`YYYYMMDD`） |
| `batch_tag` | VARCHAR(32) | 文件名前缀标签（如 `10`） |
| `enable_dual_verify` | TINYINT(1) | 是否开启独立双引擎复核 |
| `skip_existing` | TINYINT(1) | 重跑时是否复用一致文件 |
| `status` | VARCHAR(24) | `queued` / `running` / `completed` / `completed_with_warnings` / `failed` |
| `progress_stage` | VARCHAR(64) | 当前执行阶段 |
| `progress_done` | INT | 已处理数 |
| `progress_total` | INT | 总数 |
| `summary_json` | LONGTEXT | 统计汇总（总条目/成功/需确认/解析失败/缺PDF/账单外PDF/空序号列表/双引擎差异数） |
| `error_message` | TEXT | 批次级致命错误（脱敏简述） |
| `statement_file_rel` | VARCHAR(255) | 私有对账单路径 |
| `template_file_rel` | VARCHAR(255) | 私有模板快照路径 |
| `zip_file_rel` | VARCHAR(255) | 生成的整批 ZIP 相对路径 |
| `created_by` | VARCHAR(140) | 发起人（用于权限与隔离） |
| `created_at` | DATETIME(6) | 创建时间 |
| `finished_at` | DATETIME(6) | 完成时间 |

### 5.3 `hardware_erp_stmt_batch_item`（批次逐单结果表）
| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGINT PK AUTO_INCREMENT | 主键 |
| `batch_id` | VARCHAR(64) INDEX | 所属批次 |
| `sort_order` | INT | 排序键 |
| `statement_sequence` | INT NULL | 账单序号 |
| `po_no` | VARCHAR(64) | 归一化 PO 号 |
| `pdf_filename` | VARCHAR(255) | 原 PDF 文件名 |
| `invoice_no` | VARCHAR(64) | 分配的发票号 |
| `output_filename` | VARCHAR(255) | 输出 XLSX 文件名 |
| `vessel` | VARCHAR(255) | 船名/客户名 |
| `line_count` | INT NULL | 明细行数 |
| `pdf_total` | DECIMAL(18,2) NULL | PDF 总额 |
| `statement_total` | DECIMAL(18,2) NULL | 对账单金额 |
| `xlsx_total` | DECIMAL(18,2) NULL | 生成表格合计 |
| `status` | VARCHAR(32) | `OK` / `CHECK_REQUIRED` / `SKIPPED` / `MISSING_PDF` / `SKIPPED_NOT_IN_STATEMENT` |
| `dual_verify_status` | VARCHAR(32) | `PASSED` / `DIFF` / `SKIPPED` |
| `notes` | TEXT | 核对差异与错误原因 |
| `output_file_rel` | VARCHAR(255) | 私有 XLSX 相对路径 |

---

## 6. 同源 Business API 契约（`/api/business/v1/statement-invoices/...`）

复用 `phase0/runtime/frappe.conf.template` 中已有的 `/api/business/v1/` 路由与 `hardware_erp.business_api` 统一鉴权、CSRF、错误处理、幂等与审计框架：

| 方法与路径 | 权限 | 用途 |
|---|---|---|
| `GET /statement-invoices/options` | 已授权角色 | 获取可用 Profile 列表、已上传模板信息、系统是否支持独立双引擎复核（`pdftotextAvailable`）、上传限制及当前用户权限能力 |
| `GET /statement-invoices/batches` | 已授权角色 | 分页查看历史批次列表（普通操作员仅见本人批次；财务复核/经理/管理员可按权限查看全部） |
| `POST /statement-invoices/batches` | 允许发起转换角色 | `multipart/form-data` 上传对账单 XLSX + 多个 PDF 或 ZIP + 模板（或沿用方案默认模板）+ 批次参数，校验后建批并入队 `frappe.enqueue`；支持 `Idempotency-Key` |
| `GET /statement-invoices/batches/{batchId}` | 批次可见权限 | 查询批次执行状态、进度、统计汇总及逐单结果列表（支持按 `status` 过滤与关键字搜索） |
| `POST /statement-invoices/batches/{batchId}/rerun` | 批次操作权限 | 允许补传缺失/修正 PDF，复用原对账单与模板执行增量重跑（遵循 `skip_existing`） |
| `GET /statement-invoices/batches/{batchId}/download/zip` | 批次可见权限 | 鉴权流式下载整批 ZIP 包（含全部 XLSX + CSV/JSON 核对报告） |
| `GET /statement-invoices/batches/{batchId}/download/file/{outputName}` | 批次可见权限 | 鉴权流式下载单份生成 XLSX（严格路径穿越校验，仅允许本批次合法文件名） |
| `DELETE /statement-invoices/batches/{batchId}` | 发起人或管理员 | 删除批次记录并物理清理站点私有文件目录 |
| `GET/PUT /statement-invoices/profiles` | `System Manager` | 查询/维护解析 Profile 与上传默认模板 |

---

## 7. 前端页面与工作台集成设计

1. **路由与页面**：
   - 新增 `apps/erpnext_zh/erpnext_zh/www/statement_invoice.{py,html}`，通过 `hooks.py` `website_route_rules` 映射 `/statement-invoice`。
   - SSR 阶段即检查登录态与系统用户身份，输出正确 `<html lang="zh-CN|en">` 与 `csrf-token`，沿用与 `/w6-entry` 一致的**纯中文 / 纯英文动态双语切换**（中文态零英文字母残留、英文态零中文残留，接入 `scripts/test_ui_i18n.js` 校验）。
2. **工作台入口**：
   - 在 `apps/erpnext_zh/erpnext_zh/workbench_catalog.json`（及 `workbench.py` 权限过滤）中单开独立功能入口：**「对账单转表格 / Statement Invoice Converter」**（可挂在「资料工具」快捷卡片及左侧导航独立入口，仅对有权限角色显示）。
3. **页面布局（紧凑实用、管家婆风格）**：
   - **顶部栏**：标题、返回工作台按钮、语言切换按钮、方案配置入口（仅管理员可见）。
   - **左侧/上方任务创建区**：
     - 方案选择 & 模板状态提示（支持拖拽上传新模板）
     - 拖拽上传对账单（`.xlsx`）与批量订单（多选 `.pdf` 或单包 `.zip`），即时显示已选文件数与总大小
     - 参数行：发票前缀、发票日期、文件名前缀标签、复选框（增量跳过已有 / 启用双引擎复核）
     - 主按钮：「开始批量转换」
   - **下方结果与核对工作区**：
     - 顶部 5 张统计汇总卡片（全部 / 通过 OK / 需复核 / 缺 PDF / 解析失败，点击卡片直接筛选表格）
     - 进度条（运行中每 1.5s 轮询，完成自动停止）
     - 批量操作栏：「下载整批压缩包」「补传 PDF 增量重跑」「导出核对清单」
     - 高密度逐单核对表：账单序号 | PO 号 | 客户/船名 | 发票号 | 明细行数 | 对账单金额 | PDF 金额 | 生成金额 | 状态标签 | 差异说明 | 单份下载
   - **历史批次抽屉/列表**：随时切回历史批次复查或重新下载，无需重传。

---

## 8. 安全、权限、容量与运维边界

1. **权限控制（DEC-020 对齐）**：
   - 定义受控允许角色集合（例如财务经办、财务复核、业务负责人、采购/销售授权角色、系统管理员——最终随 Q4 真实岗位确认）；未授权角色与访客访问页面或 API 均返回 `403/401`。
   - 数据隔离：批次目录按 `batch_id` 隔离，下载接口严禁路径拼接穿越（`Path.resolve()` + 严格白名单文件名匹配 DB 记录），所有写入记录写入 `hardware_erp_business_audit`（不含敏感业务载荷）。
2. **上传安全与资源上限**：
   - NGINX（`phase0/runtime/frappe.conf.template`）：为 `/api/business/v1/statement-invoices/` 单独核定 `client_max_body_size`（建议 50M–100M），其他 JSON 接口仍保持 `MAX_BODY_BYTES = 65536` 严格防滥用。
   - ZIP 解压安全防护：**严防 Zip Slip（路径穿越）与 Zip Bomb（解压膨胀上限）**；限制单批最多 500 个 PDF、单个 PDF ≤ 10MB、解压总大小 ≤ 200MB；仅提取 `.pdf` 文件，忽略 `__MACOSX/` 与隐藏文件。
   - 模板/对账单校验：验证真实 XLSX 文件头与 `openpyxl` 可读性，防止伪装文件。
3. **容器依赖与可复现构建**：
   - `openpyxl`：Frappe v16 镜像已内置（实施时先验证版本）。
   - `pdfplumber`（及其纯 Python 依赖 `pdfminer.six` / `pypdfium2` 等）：在 `phase0/localization/Dockerfile` 固定版本安装，并保证离线/可复现构建校验与 `C0` 生命周期验收兼容。
   - `poppler-utils`（`pdftotext`）：用于可选独立双引擎复核；若环境缺失则自动降级为单引擎并在界面明确提示，不阻断主转换流程。
4. **私有文件清理与备份边界**：
   - 批次生成物默认保留 30 天（可通过定时任务或手动删除清理），模板文件随私有文件纳入站点备份策略。

---

## 9. 分步实施计划（供 GPT / Codex 按序开发与验收）

### Step 1：核心纯 Python 引擎与离线单测（无 Frappe 强耦合）
- **文件**：`apps/hardware_erp/hardware_erp/statement_invoice/{__init__.py,models.py,profiles.py,statement.py,pdf_parser.py,xlsx_renderer.py,validator.py}`
- **要求**：将解析、渲染、核对与可选 Poppler 双引擎复核写成可脱离 Frappe 独立运行的纯 Python 模块，使用 `Decimal` 运算，完整覆盖多 PO 同序号拆分、辅助拆分列、大数量列偏移、续行保留、底部图片锚点下移、自适应行高、四重核对与异常隔离。
- **验证**：新增 `scripts/test_statement_invoice.py`（纯合成测试夹具：代码动态生成合成 PDF、合成对账单 XLSX、合成带图片模板 XLSX），覆盖正常、多 PO 拆分、缺 PDF、账单外 PDF、金额/船名不符、行算术偏差、坏 PDF 保留序号、Zip Slip 防护，要求全部通过。

### Step 2：数据库表、私有文件服务、异步任务与 Business API 适配
- **文件**：
  - `apps/hardware_erp/hardware_erp/statement_invoice/service.py`
  - `apps/hardware_erp/hardware_erp/patches/configure_statement_invoice.py`（并登记到 `patches.txt` 与 `hooks.py` `after_install`）
  - `apps/hardware_erp/hardware_erp/business_api.py`（新增 `/statement-invoices/*` 路由分发）
  - `phase0/runtime/frappe.conf.template`（核定上传体积与超时配置）
  - `phase0/localization/Dockerfile`（锁定安装 `pdfplumber` 及可选 `poppler-utils`）
- **要求**：实现建批、私有文件存储、`frappe.enqueue` 异步转换、增量重跑、单份/ZIP 鉴权流式下载、幂等与操作审计、Profile 管理 API。

### Step 3：前端独立页面、双语纯度与工作台入口
- **文件**：
  - `apps/erpnext_zh/erpnext_zh/www/statement_invoice.{py,html}`
  - `apps/erpnext_zh/erpnext_zh/public/statement_invoice/{app.js,style.css}`
  - `apps/erpnext_zh/erpnext_zh/hooks.py`（新增 `/statement-invoice` 路由规则）
  - `apps/erpnext_zh/erpnext_zh/workbench_catalog.json`、`workbench.py`、`public/js/workbench.js`
- **要求**：实现拖拽上传、批次进度轮询、状态筛选核对表、单份/整批下载、增量重跑、历史批次查看与管理员 Profile 配置弹窗；严格满足统一中英文切换（中文零英文残留、英文零中文残留）与 1280×720 / 390×844 响应式布局。

### Step 4：实站端到端验收与全量回归
- **新增验收脚本**：`scripts/phase0-validate-statement-invoice.py`（仅用动态生成的纯合成数据，在 8080 本机站实测）：
  1. 访客 401、无权角色 403、缺 CSRF 拒写 403；
  2. 上传合成模板 + 合成对账单 + 合成 PDF 压缩包（含正常单、同序号多 PO、金额偏差单、坏 PDF、缺 PDF、账单外 PDF）；
  3. 轮询至任务完成，校验返回统计与逐单状态精确匹配；
  4. 下载单份 XLSX 与整批 ZIP，回读验证单元格内容、图片锚点行号下移与无公式错误；
  5. 验证补传缺失 PDF 增量重跑与已一致文件复用；
  6. 验收后自动清理测试批次与私有文件。
- **全量回归**：
  - `.venv/bin/python -m compileall -q apps scripts`
  - `.venv/bin/python -m unittest discover -s scripts -p 'test_*.py'`
  - `node --test scripts/test_phase0_form_display.js scripts/test_ui_i18n.js`
  - `.venv/bin/python scripts/phase0-validate-w6-adapter.py`
  - `.venv/bin/python scripts/phase0-validate-workbench.py`
  - `.venv/bin/python scripts/phase0-validate-i18n.py`
  - 敏感信息扫描与 `git diff --check`（确保零真实客户名、零真实单据、零私人路径进入仓库）。

---

## 10. 实施前需确认的 3 个轻量问题

1. **使用岗位范围**：默认开放给「财务经办、财务复核、业务负责人、系统管理员」，还是采购/销售文员也需要直接操作？（决定初始角色白名单）
2. **是否同时保留「跳过账单外 PDF」作为默认策略**：即只为对账单中出现的 PO 生成形式发票，对账单未列出的 PDF 仅登记到清单不生成文件（与原脚本逻辑一致）。
3. **未来衔接预期**：本期明确只做“对账单 + PDF → 形式发票 XLSX 批量生成与核对”（零过账、不写 ERP 单据）；后续拿到 Q7 样本做 N-3/N-5 时，是否希望在同一批次结果页加一个“将已解析订单带入 ERP 销售/采购草稿”的入口？本方案的 `hardware_erp_stmt_batch_item` 与解析数据结构已为此预留扩展空间。
