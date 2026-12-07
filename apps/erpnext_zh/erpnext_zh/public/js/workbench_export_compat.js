/* Compatibility Excel Export Workbench UI (Batch 5).
 * Connects the workbench to the three server-authorized v1 compatibility export endpoints:
 *   1. Sales Order Management (/api/business/v1/reports/sales-order-management[/xlsx])
 *   2. Purchase Order Item Summary (/api/business/v1/reports/purchase-item-summary[/xlsx])
 *   3. Stock Movement Documents (/api/business/v1/reports/stock-movement-documents[/xlsx])
 * Preserves independent native ERPNext export & report entry points.
 * Never caches cross-user data; always enforces live server authorization.
 */
(function (root) {
  "use strict";

  const OPTIONS_URL = "/api/business/v1/reports/export-compat-options";

  const I18N = {
    zh: {
      "title": "兼容 Excel 导出中心",
      "subtitle": "对接服务端受权读模型，提供与模板契约 v1 一致的预览、筛选、勾选导出、零数据空表下载，并保留独立原生导出入口。",
      "back_workbench": "返回工作台",
      "data_tools": "资料工具",
      "lang_label": "界面语言",
      "lang_zh": "中文",
      "lang_en": "EN",
      "tab.sales_order_management": "销售订单管理",
      "tab.purchase_item_summary": "采购订单统计－商品汇总",
      "tab.stock_movement_documents": "库存变动单据查询",
      "badge.can_read": "可查询预览",
      "badge.no_read": "无查询权限",
      "badge.can_export": "可导出兼容 Excel",
      "badge.no_export": "无导出权限",
      "badge.native_preserved": "已保留原生导出",
      "filters.title": "服务端筛选条件",
      "filters.apply": "查询预览",
      "filters.reset": "重置筛选",
      "filters.company": "公司（必填）",
      "filters.from_date": "开始日期",
      "filters.to_date": "结束日期",
      "filters.receipt_cutoff": "入库截止日",
      "filters.time_type": "时间类型",
      "filters.order_status": "订单状态",
      "filters.completion_status": "完成状态",
      "filters.party": "往来单位",
      "filters.supplier": "供应商",
      "filters.warehouse": "仓库",
      "filters.item": "商品",
      "filters.currency": "币种",
      "filters.created_by": "制单人",
      "filters.order_id": "订单编号",
      "filters.document_type": "单据类型",
      "filters.document_status": "单据状态",
      "filters.business_type": "业务类型",
      "filters.reversal_filter": "红冲过滤",
      "filters.document_id": "单据编号",
      "filters.all": "全部",
      "filters.select_company": "请选择公司",
      "filters.unavailable_title": "未提供受权可靠来源的筛选（仅作快照说明，未应用过滤）",
      "filters.unavailable_desc": "以下原样表筛选项在当前 ERPNext 原生数据中缺少受权可靠来源或待业务签核，界面不假称已应用；导出工作簿快照中将按服务端真实状态标为「待确认」或「不可用」。",
      "filters.purchase_mode_note": "统计方式固定为「商品／库存单位／交易币种」，与服务端聚合口径一致。",
      "filters.stock_reversal_note": "默认「待确认」不改变查询范围；选择原生退货/撤销/价值调整过滤属于显式非正式红冲口径。",
      "actions.export_filtered": "下载兼容 Excel（按当前筛选）",
      "actions.export_empty": "下载兼容 Excel（空表）",
      "actions.export_selected": "导出勾选（兼容 Excel）",
      "actions.selected_count": "已勾选 {n} 项",
      "actions.clear_selection": "清除勾选",
      "actions.native_export": "继续使用原生导出",
      "actions.native_report": "打开原生报表",
      "actions.downloading": "正在生成兼容 Excel…",
      "actions.download_ok": "已触发兼容 Excel 下载：{file}",
      "pending.title": "待确认口径说明（未签核字段保持留空，不估算替代）",
      "pending.sales": "销售订单管理：生单状态（对应出库或开票）、待收款金额、收款状态、完成金额及差异金额尚待财务/业务签核（Q6），服务端与导出工作簿均保持留空并附批注说明。",
      "pending.purchase": "采购订单统计－商品汇总：正式入库金额与差异金额口径尚待财务/业务签核（Q6，含入库计价、税费、汇率与退货规则），不以已开票金额充当入库金额，正式列保持留空并附批注说明。",
      "pending.stock": "库存变动单据查询：旧系统红冲与 ERPNext 退货/撤销/价值调整对应口径尚未确认（默认不改变查询范围）；单据状态按原生 docstatus 展示并与库存流水/总账过账证据分开判定，不从已提交推断「财务核算成功」。",
      "status.loading": "正在向服务端请求受权预览数据…",
      "status.empty_title": "当前筛选条件下暂无匹配记录（零数据）",
      "status.empty_desc": "您仍可点击「下载兼容 Excel（空表）」获取符合 v1 模板契约（含标题、筛选快照、表头与合计行结构）的空工作簿。",
      "status.no_read_title": "无权查看该兼容报表",
      "status.no_read_desc": "当前登录账号不具备读取该报表源单的原生权限。服务端已拒绝数据读取，前端未缓存或展示任何受限数据。",
      "status.no_export_notice": "当前账号具备只读预览权限，但缺少原生导出（export）权限。下载兼容 Excel 按钮已按服务端授权禁用；如强行调用下载接口服务端将返回 403 拒绝。",
      "status.revoked_title": "权限不足或授权已被撤销",
      "status.revoked_desc": "服务端拒绝了当前请求（HTTP {status}）。为防止越权残留，页面已立即清除内存与视图中缓存的预览数据与勾选状态。",
      "status.error_title": "请求未通过服务端校验",
      "status.carry_selected": "已从原生列表带入 {n} 项勾选单据，可直接点击「导出勾选（兼容 Excel）」或调整筛选。",
      "meta.user": "当前账号",
      "meta.timezone": "站点时区",
      "meta.row_count": "结果行数",
      "meta.snapshot": "筛选快照",
      "meta.server_notes": "服务端批注与口径说明",
      "meta.no_totals": "库存变动单据查询按模板契约不设合计行。",
      "meta.totals": "合计",
      "meta.pending_cell": "待确认",
      "meta.blank_cell": "—",
      "meta.has_image": "有图（导出时按权限嵌入）",
      "meta.no_image": "—",
      "meta.select_all": "全选当前页",
      "meta.select_row": "勾选此行",
      "meta.native_hint": "如需继续使用 ERPNext 原生导出或原生报表，请点击右侧独立入口。",
      "meta.excluded_doctypes": "权限未覆盖的源单类型已自动排除：",
      "group.ordered": "订货",
      "group.received": "入库",
      "group.difference": "差异",
      "group.master_info": "主表信息",
      "col.row_number": "行号",
      "col.customer": "购买单位",
      "col.warehouse": "仓库",
      "col.order_id": "订单编号",
      "col.ordered_at": "订单时间",
      "col.order_status": "订单状态",
      "col.generation_status": "生单状态",
      "col.completion_status": "完成状态",
      "col.receivable_amount": "待收款金额",
      "col.collection_status": "收款状态",
      "col.advance_amount": "预收款金额",
      "col.ordered_qty": "订货数量",
      "col.ordered_amount": "订货金额",
      "col.completed_qty": "完成数量",
      "col.completed_amount": "完成金额",
      "col.difference_qty": "差异数量",
      "col.difference_amount": "差异金额",
      "col.image": "图片",
      "col.item_name": "商品名称",
      "col.uom": "单位",
      "col.specification": "规格",
      "col.model": "型号",
      "col.brand": "品牌",
      "col.qty_short": "数量",
      "col.amount_short": "金额",
      "col.document_id": "单据编号",
      "col.created_at": "录单时间",
      "col.document_status": "单据状态",
      "col.document_type": "单据类型",
      "col.business_type": "业务类型",
      "col.party": "往来单位",
      "col.quantity": "数量",
      "col.posting_evidence": "过账证据（库存/总账）",
      "unavail.generation_status": "生单状态（待确认）",
      "unavail.collection_status": "收款状态（待确认）",
      "unavail.handler": "经手人（不可用）",
      "unavail.source_order": "来源单号（不可用）",
      "unavail.business_type": "业务类型（不可用）",
      "unavail.party_tag": "往来单位标签（不可用）",
      "unavail.mark": "标记（不可用）",
      "unavail.replenishment_batch": "补货批次（不可用）",
      "unavail.delivery_method": "交货方式（不可用）",
    },
    en: {
      "title": "Compatibility Excel Export Center",
      "subtitle": "Server-authorized v1 template preview, filtering, checked-row export, zero-data empty workbook download, with independent native export preserved.",
      "back_workbench": "Back to Workbench",
      "data_tools": "Data Tools",
      "lang_label": "Language",
      "lang_zh": "中文",
      "lang_en": "EN",
      "tab.sales_order_management": "Sales Order Management",
      "tab.purchase_item_summary": "Purchase Order Item Summary",
      "tab.stock_movement_documents": "Stock Movement Documents",
      "badge.can_read": "Read Authorized",
      "badge.no_read": "No Read Access",
      "badge.can_export": "XLSX Export Authorized",
      "badge.no_export": "No Export Permission",
      "badge.native_preserved": "Native Export Preserved",
      "filters.title": "Server Filters",
      "filters.apply": "Preview",
      "filters.reset": "Reset Filters",
      "filters.company": "Company (Required)",
      "filters.from_date": "From Date",
      "filters.to_date": "To Date",
      "filters.receipt_cutoff": "Receipt Cutoff",
      "filters.time_type": "Time Basis",
      "filters.order_status": "Order Status",
      "filters.completion_status": "Completion Status",
      "filters.party": "Party",
      "filters.supplier": "Supplier",
      "filters.warehouse": "Warehouse",
      "filters.item": "Item",
      "filters.currency": "Currency",
      "filters.created_by": "Created By",
      "filters.order_id": "Order ID",
      "filters.document_type": "Document Type",
      "filters.document_status": "Document Status",
      "filters.business_type": "Business Type",
      "filters.reversal_filter": "Reversal Filter",
      "filters.document_id": "Document ID",
      "filters.all": "All",
      "filters.select_company": "Select Company",
      "filters.unavailable_title": "Unavailable / Unconfirmed Snapshot Filters (Not Applied)",
      "filters.unavailable_desc": "The filters below have no authorized reliable ERPNext source or await business sign-off. They are never falsely applied; the exported snapshot records their real status (Pending / Unavailable).",
      "filters.purchase_mode_note": "Aggregation mode is fixed to Item / Stock UOM / Transaction Currency per server contract.",
      "filters.stock_reversal_note": "Default 'Pending' does not alter scope. Explicit native return/cancel/value-adjustment filters are non-formal red-ink proxies.",
      "actions.export_filtered": "Download Compat Excel (Filtered)",
      "actions.export_empty": "Download Compat Excel (Empty Sheet)",
      "actions.export_selected": "Export Checked (Compat Excel)",
      "actions.selected_count": "{n} Checked",
      "actions.clear_selection": "Clear Selection",
      "actions.native_export": "Use Native Export",
      "actions.native_report": "Open Native Report",
      "actions.downloading": "Generating compatibility Excel…",
      "actions.download_ok": "Compatibility Excel downloaded: {file}",
      "pending.title": "Pending Business / Finance Sign-off (Unconfirmed Columns Stay Blank)",
      "pending.sales": "Sales Order Management: Generation Status (delivery vs invoice), Receivable Amount, Collection Status, Completed Amount, and Difference Amount await Q6 sign-off and remain blank with workbook notes.",
      "pending.purchase": "Purchase Item Summary: Formal Received Amount and Difference Amount await Q6 sign-off (valuation, tax, FX, return rules). Billed invoice amounts are never substituted; formal columns stay blank with notes.",
      "pending.stock": "Stock Movement Documents: Legacy red-ink reversal mapping awaits confirmation (default scope unchanged); Document Status reflects native docstatus separately from SLE/GL posting evidence and never implies accounting success.",
      "status.loading": "Loading server-authorized preview…",
      "status.empty_title": "No matching records (Zero-Data Empty State)",
      "status.empty_desc": "You can still click 'Download Compat Excel (Empty Sheet)' to download a contract-compliant v1 empty workbook.",
      "status.no_read_title": "Access Denied for This Compatibility Report",
      "status.no_read_desc": "Your current account lacks native read permission on the underlying documents. No restricted data is cached or displayed.",
      "status.no_export_notice": "Your account has read-only preview access without native export permission. Compatibility Excel download is disabled per server authorization (direct /xlsx calls return HTTP 403).",
      "status.revoked_title": "Permission Denied or Revoked",
      "status.revoked_desc": "The server rejected this request (HTTP {status}). Cached preview rows, totals, and selections have been cleared immediately.",
      "status.error_title": "Server Validation Error",
      "status.carry_selected": "Carried {n} checked document(s) from the native list. You can export checked rows directly or adjust filters.",
      "meta.user": "Account",
      "meta.timezone": "Site Timezone",
      "meta.row_count": "Rows",
      "meta.snapshot": "Filter Snapshot",
      "meta.server_notes": "Server Notes & Policy",
      "meta.no_totals": "Stock Movement Documents has no total row per template contract.",
      "meta.totals": "Total",
      "meta.pending_cell": "Pending",
      "meta.blank_cell": "—",
      "meta.has_image": "Image (embedded if authorized)",
      "meta.no_image": "—",
      "meta.select_all": "Select all rows",
      "meta.select_row": "Select row",
      "meta.native_hint": "Independent native ERPNext export and reports remain available via the native actions.",
      "meta.excluded_doctypes": "Source DocTypes excluded due to permissions: ",
      "group.ordered": "Ordered",
      "group.received": "Received",
      "group.difference": "Difference",
      "group.master_info": "Document Master Info",
      "col.row_number": "No.",
      "col.customer": "Customer",
      "col.warehouse": "Warehouse",
      "col.order_id": "Order ID",
      "col.ordered_at": "Order Time",
      "col.order_status": "Order Status",
      "col.generation_status": "Generation Status",
      "col.completion_status": "Completion Status",
      "col.receivable_amount": "Receivable Amount",
      "col.collection_status": "Collection Status",
      "col.advance_amount": "Advance Amount",
      "col.ordered_qty": "Ordered Qty",
      "col.ordered_amount": "Ordered Amount",
      "col.completed_qty": "Completed Qty",
      "col.completed_amount": "Completed Amount",
      "col.difference_qty": "Difference Qty",
      "col.difference_amount": "Difference Amount",
      "col.image": "Image",
      "col.item_name": "Item Name",
      "col.uom": "UOM",
      "col.specification": "Spec",
      "col.model": "Model",
      "col.brand": "Brand",
      "col.qty_short": "Qty",
      "col.amount_short": "Amount",
      "col.document_id": "Document ID",
      "col.created_at": "Created Time",
      "col.document_status": "Document Status",
      "col.document_type": "Document Type",
      "col.business_type": "Business Type",
      "col.party": "Party",
      "col.quantity": "Quantity",
      "col.posting_evidence": "Posting Evidence (SLE/GL)",
      "unavail.generation_status": "Generation Status (Pending)",
      "unavail.collection_status": "Collection Status (Pending)",
      "unavail.handler": "Handler (Unavailable)",
      "unavail.source_order": "Source Order (Unavailable)",
      "unavail.business_type": "Business Type (Unavailable)",
      "unavail.party_tag": "Party Tag (Unavailable)",
      "unavail.mark": "Mark (Unavailable)",
      "unavail.replenishment_batch": "Replenishment Batch (Unavailable)",
      "unavail.delivery_method": "Delivery Method (Unavailable)",
    },
  };

  const SALES_ORDER_STATUSES = [
    ["", "全部", "All"],
    ["草稿", "草稿", "Draft"],
    ["待交货和开票", "待交货和开票", "To Deliver and Bill"],
    ["待开票", "待开票", "To Bill"],
    ["待交货", "待交货", "To Deliver"],
    ["已完成", "已完成", "Completed"],
    ["已撤销", "已撤销", "Cancelled"],
    ["已关闭", "已关闭", "Closed"],
    ["暂挂", "暂挂", "On Hold"],
  ];

  const SALES_COMPLETION_STATUSES = [
    ["", "全部", "All"],
    ["已完成", "已完成", "Completed"],
    ["部分完成", "部分完成", "Partially Completed"],
    ["未完成", "未完成", "Open / Not Completed"],
  ];

  const PURCHASE_ORDER_STATUSES = [
    ["active", "未撤销（默认）", "Active (Default)"],
    ["draft", "草稿", "Draft"],
    ["submitted", "已提交", "Submitted"],
    ["cancelled", "已撤销", "Cancelled"],
    ["all", "全部", "All"],
  ];

  const PURCHASE_COMPLETION_STATUSES = [
    ["", "全部", "All"],
    ["complete", "已完成", "Complete"],
    ["partial", "部分完成", "Partial"],
    ["open", "未完成", "Open"],
    ["unknown", "待核对", "Unknown / Unverified"],
  ];

  const STOCK_DOC_TYPES = [
    ["", "全部", "All"],
    ["purchase_receipt", "采购入库单 (Purchase Receipt)", "Purchase Receipt"],
    ["delivery_note", "销售出库单 (Delivery Note)", "Delivery Note"],
    ["stock_entry", "库存移动单 (Stock Entry)", "Stock Entry"],
    ["stock_reconciliation", "库存盘点调整单 (Stock Reconciliation)", "Stock Reconciliation"],
    ["sales_invoice", "销售发票（更新库存）", "Sales Invoice (Update Stock)"],
    ["purchase_invoice", "采购发票（更新库存）", "Purchase Invoice (Update Stock)"],
  ];

  const STOCK_DOC_STATUSES = [
    ["all", "全部（默认）", "All (Default)"],
    ["active", "未撤销", "Active"],
    ["draft", "草稿", "Draft"],
    ["submitted", "已提交", "Submitted"],
    ["cancelled", "已撤销", "Cancelled"],
  ];

  const STOCK_BUSINESS_TYPES = [
    ["", "全部", "All"],
    ["purchase_receipt", "采购入库", "Purchase Receipt"],
    ["purchase_return", "采购退货", "Purchase Return"],
    ["sales_delivery", "销售出库", "Sales Delivery"],
    ["sales_return", "销售退货", "Sales Return"],
    ["material_receipt", "物料移入", "Material Receipt"],
    ["material_issue", "物料移出", "Material Issue"],
    ["material_transfer", "跨仓调拨", "Material Transfer"],
    ["opening_stock", "期初库存", "Opening Stock"],
    ["stock_reconciliation", "库存盘点调整", "Stock Reconciliation"],
    ["value_adjustment", "价值调整", "Value Adjustment"],
    ["purchase_invoice_receipt", "采购发票入库", "Purchase Invoice Receipt"],
    ["purchase_invoice_return", "采购发票退货", "Purchase Invoice Return"],
    ["sales_invoice_delivery", "销售发票出库", "Sales Invoice Delivery"],
    ["sales_invoice_return", "销售发票退货", "Sales Invoice Return"],
  ];

  const STOCK_REVERSAL_FILTERS = [
    ["pending", "待确认（默认，不改变范围）", "Pending (Default, Unchanged Scope)"],
    ["exclude_returns", "仅排除原生退货（非正式红冲口径）", "Exclude Native Returns (Non-Formal)"],
    ["only_returns", "仅原生退货（非正式红冲口径）", "Only Native Returns (Non-Formal)"],
    ["exclude_cancelled", "仅排除已撤销单据（非正式红冲口径）", "Exclude Cancelled (Non-Formal)"],
    ["only_cancelled", "仅已撤销单据（非正式红冲口径）", "Only Cancelled (Non-Formal)"],
    ["only_value_adjustment", "仅价值调整（非正式红冲口径）", "Only Value Adjustment (Non-Formal)"],
    ["exclude_value_adjustment", "仅排除价值调整（非正式红冲口径）", "Exclude Value Adjustment (Non-Formal)"],
  ];

  const REPORTS = {
    sales_order_management: {
      id: "sales_order_management",
      apiPath: "/api/business/v1/reports/sales-order-management",
      xlsxPath: "/api/business/v1/reports/sales-order-management/xlsx",
      fallbackFile: "sales-order-management-v1.xlsx",
      nativeDoctype: "Sales Order",
      nativeReport: "Sales Analytics",
      pendingKey: "pending.sales",
      selectionParam: "order_ids",
      rowKey: (row) => row.order_id || "",
      pendingColumns: new Set([
        "generation_status", "receivable_amount", "collection_status",
        "completed_amount", "difference_amount",
      ]),
      unavailableFilters: [
        "generation_status", "collection_status", "handler", "source_order",
        "business_type", "party_tag", "mark", "replenishment_batch", "delivery_method",
      ],
      columns: [
        { key: "customer", labelKey: "col.customer" },
        { key: "warehouse", labelKey: "col.warehouse" },
        { key: "order_id", labelKey: "col.order_id", mono: true },
        { key: "ordered_at", labelKey: "col.ordered_at", mono: true },
        { key: "order_status", labelKey: "col.order_status" },
        { key: "generation_status", labelKey: "col.generation_status", pending: true },
        { key: "completion_status", labelKey: "col.completion_status" },
        { key: "receivable_amount", labelKey: "col.receivable_amount", num: true, pending: true },
        { key: "collection_status", labelKey: "col.collection_status", pending: true },
        { key: "advance_amount", labelKey: "col.advance_amount", num: true },
        { key: "ordered_qty", labelKey: "col.ordered_qty", num: true },
        { key: "ordered_amount", labelKey: "col.ordered_amount", num: true },
        { key: "completed_qty", labelKey: "col.completed_qty", num: true },
        { key: "completed_amount", labelKey: "col.completed_amount", num: true, pending: true },
        { key: "difference_qty", labelKey: "col.difference_qty", num: true },
        { key: "difference_amount", labelKey: "col.difference_amount", num: true, pending: true },
      ],
      totalKeys: new Set([
        "receivable_amount", "advance_amount", "ordered_qty",
        "ordered_amount", "completed_qty", "completed_amount",
      ]),
      defaultFilters: (opts) => ({
        company: opts.default_company || "",
        from_date: "",
        to_date: "",
        time_type: "transaction_date",
        order_status: "",
        completion_status: "",
        party: "",
        warehouse: "",
        item: "",
        created_by: "",
        order_id: "",
      }),
    },
    purchase_item_summary: {
      id: "purchase_item_summary",
      apiPath: "/api/business/v1/reports/purchase-item-summary",
      xlsxPath: "/api/business/v1/reports/purchase-item-summary/xlsx",
      fallbackFile: "purchase-item-summary-v1.xlsx",
      nativeDoctype: "Purchase Order",
      nativeReport: "Purchase Analytics",
      pendingKey: "pending.purchase",
      selectionParam: "items",
      rowKey: (row, idx, payload) => (payload?.units?.[idx]?.item_code) || row.item_name || "",
      pendingColumns: new Set(["received_amount", "difference_amount"]),
      unavailableFilters: [],
      groupedHeaders: [
        { span: 1, key: "row_number", labelKey: "col.row_number" },
        { span: 1, key: "image", labelKey: "col.image" },
        { span: 1, key: "item_name", labelKey: "col.item_name" },
        { span: 1, key: "uom", labelKey: "col.uom" },
        { span: 1, key: "specification", labelKey: "col.specification" },
        { span: 1, key: "model", labelKey: "col.model" },
        { span: 1, key: "brand", labelKey: "col.brand" },
        { span: 2, groupKey: "group.ordered", children: ["col.qty_short", "col.amount_short"] },
        { span: 2, groupKey: "group.received", children: ["col.qty_short", "col.amount_short"] },
        { span: 2, groupKey: "group.difference", children: ["col.qty_short", "col.amount_short"] },
      ],
      columns: [
        { key: "row_number", labelKey: "col.row_number", num: true },
        { key: "image", labelKey: "col.image", isImage: true },
        { key: "item_name", labelKey: "col.item_name" },
        { key: "uom", labelKey: "col.uom" },
        { key: "specification", labelKey: "col.specification" },
        { key: "model", labelKey: "col.model" },
        { key: "brand", labelKey: "col.brand" },
        { key: "ordered_qty", labelKey: "col.qty_short", num: true },
        { key: "ordered_amount", labelKey: "col.amount_short", num: true },
        { key: "received_qty", labelKey: "col.qty_short", num: true },
        { key: "received_amount", labelKey: "col.amount_short", num: true, pending: true },
        { key: "difference_qty", labelKey: "col.qty_short", num: true },
        { key: "difference_amount", labelKey: "col.amount_short", num: true, pending: true },
      ],
      totalKeys: new Set([
        "ordered_qty", "ordered_amount", "received_qty",
        "received_amount", "difference_qty", "difference_amount",
      ]),
      defaultFilters: (opts) => ({
        company: opts.default_company || "",
        from_date: "",
        to_date: "",
        receipt_cutoff: opts.today || "",
        order_status: "active",
        completion_status: "",
        supplier: "",
        warehouse: "",
        item: "",
        currency: "",
        order_id: "",
      }),
    },
    stock_movement_documents: {
      id: "stock_movement_documents",
      apiPath: "/api/business/v1/reports/stock-movement-documents",
      xlsxPath: "/api/business/v1/reports/stock-movement-documents/xlsx",
      fallbackFile: "stock-movement-documents-v1.xlsx",
      nativeDoctype: "Stock Entry",
      nativeReport: "Stock Ledger",
      pendingKey: "pending.stock",
      selectionParam: "document_ids",
      rowKey: (row) => row.document_id || "",
      pendingColumns: new Set(),
      unavailableFilters: [],
      groupedHeaders: [
        { span: 1, key: "row_number", labelKey: "col.row_number" },
        {
          span: 8,
          groupKey: "group.master_info",
          children: [
            "col.document_id", "col.created_at", "col.document_status", "col.document_type",
            "col.business_type", "col.warehouse", "col.party", "col.quantity",
          ],
        },
      ],
      columns: [
        { key: "row_number", labelKey: "col.row_number", num: true },
        { key: "document_id", labelKey: "col.document_id", mono: true },
        { key: "created_at", labelKey: "col.created_at", mono: true },
        { key: "document_status", labelKey: "col.document_status" },
        { key: "document_type", labelKey: "col.document_type" },
        { key: "business_type", labelKey: "col.business_type" },
        { key: "warehouse", labelKey: "col.warehouse" },
        { key: "party", labelKey: "col.party" },
        { key: "quantity", labelKey: "col.quantity", num: true },
      ],
      totalKeys: new Set(),
      defaultFilters: (opts) => ({
        company: opts.default_company || "",
        from_date: "",
        to_date: "",
        time_type: "creation",
        document_type: "",
        document_status: "all",
        business_type: "",
        reversal_filter: "pending",
        warehouse: "",
        document_id: "",
        party: "",
      }),
    },
  };

  const REPORT_ORDER = [
    "sales_order_management",
    "purchase_item_summary",
    "stock_movement_documents",
  ];

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === "className") node.className = v;
        else if (k === "textContent") node.textContent = v;
        else if (k === "disabled") node.disabled = Boolean(v);
        else if (k === "checked") node.checked = Boolean(v);
        else if (k === "value") node.value = String(v);
        else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
        else if (k.startsWith("data-") || k.startsWith("aria-") || k === "id" || k === "type" || k === "name" || k === "placeholder" || k === "role" || k === "title" || k === "scope" || k === "colSpan" || k === "rowSpan" || k === "for") {
          if (k === "colSpan") node.colSpan = v;
          else if (k === "rowSpan") node.rowSpan = v;
          else node.setAttribute(k, String(v));
        }
      }
    }
    if (Array.isArray(children)) {
      for (const child of children) {
        if (child === null || child === undefined || child === false) continue;
        node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
      }
    } else if (typeof children === "string") {
      node.textContent = children;
    }
    return node;
  }

  function parseDispositionFilename(header) {
    if (!header) return null;
    const utf8Match = header.match(/filename\*=UTF-8''([^;]+)/i);
    if (utf8Match) {
      try { return decodeURIComponent(utf8Match[1].trim()); } catch (_) { /* ignore */ }
    }
    const plainMatch = header.match(/filename=([^;]+)/i);
    if (plainMatch) return plainMatch[1].trim().replace(/^"|"$/g, "");
    return null;
  }

  function buildQueryParams(filters, extra) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters || {})) {
      if (value !== undefined && value !== null && String(value).trim() !== "") {
        params.set(key, String(value).trim());
      }
    }
    if (extra) {
      for (const [key, value] of Object.entries(extra)) {
        if (value !== undefined && value !== null && String(value).trim() !== "") {
          params.set(key, String(value).trim());
        }
      }
    }
    return params;
  }

  function mount(host, opts) {
    const config = opts || {};
    let destroyed = false;
    const initialLang = (config.lang && String(config.lang).toLowerCase().startsWith("en")) ? "en" : "zh";
    const initialReport = REPORT_ORDER.includes(config.initialReport) ? config.initialReport : "sales_order_management";
    const carriedIds = Array.isArray(config.selectedIds) ? config.selectedIds.filter(Boolean) : [];
    const carriedParam = config.selectedParam || null;

    const state = {
      lang: initialLang,
      activeReport: initialReport,
      loadedForUser: null,
      optionsData: null,
      filtersByReport: {},
      selectedByReport: {},
      carriedByReport: {},
      loadingOptions: true,
      loadingData: false,
      downloading: false,
      payload: null,
      errorBanner: null,
      statusNotice: null,
      revokedBanner: null,
    };

    if (carriedIds.length) {
      state.carriedByReport[initialReport] = {
        ids: carriedIds.slice(),
        param: carriedParam || REPORTS[initialReport].selectionParam,
      };
    }

    function t(key, vars) {
      const dict = I18N[state.lang] || I18N.zh;
      let text = dict[key] ?? I18N.zh[key] ?? key;
      if (vars) {
        for (const [k, v] of Object.entries(vars)) {
          text = text.replace(`{${k}}`, String(v));
        }
      }
      return text;
    }

    function reportSpec() {
      return REPORTS[state.activeReport];
    }

    function reportPerm(reportId) {
      const id = reportId || state.activeReport;
      return state.optionsData?.reports?.[id] || { can_read: false, can_export: false, can_native_export: false };
    }

    function currentFilters() {
      const id = state.activeReport;
      if (!state.filtersByReport[id]) {
        const defaults = REPORTS[id].defaultFilters({
          default_company: state.optionsData?.options?.default_company || "",
          today: state.optionsData?.today || "",
        });
        state.filtersByReport[id] = defaults;
      }
      return state.filtersByReport[id];
    }

    function selectedSet() {
      const id = state.activeReport;
      if (!state.selectedByReport[id]) state.selectedByReport[id] = new Set();
      return state.selectedByReport[id];
    }

    function clearSensitiveState() {
      state.payload = null;
      state.selectedByReport = {};
      state.carriedByReport = {};
    }

    function ensureUserBoundary(serverUser) {
      const sessionUser = serverUser || (root.frappe?.session?.user) || null;
      if (state.loadedForUser && sessionUser && state.loadedForUser !== sessionUser) {
        clearSensitiveState();
        state.optionsData = null;
        state.filtersByReport = {};
      }
      if (sessionUser) state.loadedForUser = sessionUser;
    }

    async function loadOptions() {
      ensureUserBoundary();
      state.loadingOptions = true;
      state.errorBanner = null;
      state.revokedBanner = null;
      render();
      try {
        const res = await fetch(OPTIONS_URL, {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store",
          headers: { "Accept": "application/json" },
        });
        if (!res.ok) {
          let errBody = null;
          try { errBody = await res.json(); } catch (_) { /* ignore */ }
          clearSensitiveState();
          state.optionsData = null;
          state.revokedBanner = {
            status: res.status,
            code: errBody?.error?.code || "FORBIDDEN",
            message: errBody?.error?.message || "",
          };
          state.loadingOptions = false;
          render();
          return false;
        }
        const json = await res.json();
        const data = json?.data;
        ensureUserBoundary(data?.user);
        state.optionsData = data;
        state.loadingOptions = false;
        // Initialize default filters for active report
        currentFilters();
        render();
        return true;
      } catch (err) {
        clearSensitiveState();
        state.loadingOptions = false;
        state.errorBanner = { message: String(err?.message || err) };
        render();
        return false;
      }
    }

    async function fetchPreview() {
      if (destroyed) return;
      ensureUserBoundary();
      const spec = reportSpec();
      const perm = reportPerm();
      state.errorBanner = null;
      state.statusNotice = null;
      state.revokedBanner = null;

      if (!perm.can_read) {
        clearSensitiveState();
        render();
        return;
      }

      const filters = currentFilters();
      if (!filters.company) {
        state.payload = null;
        state.errorBanner = { message: t("filters.select_company") };
        render();
        return;
      }

      const carried = state.carriedByReport[state.activeReport];
      const extra = {};
      if (carried && carried.ids.length && !filters.order_id && !filters.document_id && !filters.item) {
        extra[carried.param] = carried.ids.join(",");
      }
      const params = buildQueryParams(filters, extra);
      state.loadingData = true;
      render();
      try {
        const res = await fetch(`${spec.apiPath}?${params.toString()}`, {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store",
          headers: { "Accept": "application/json" },
        });
        if (!res.ok) {
          let errBody = null;
          try { errBody = await res.json(); } catch (_) { /* ignore */ }
          state.loadingData = false;
          if (res.status === 401 || res.status === 403) {
            clearSensitiveState();
            if (state.optionsData?.reports?.[state.activeReport]) {
              state.optionsData.reports[state.activeReport].can_read = false;
              state.optionsData.reports[state.activeReport].can_export = false;
            }
            state.revokedBanner = {
              status: res.status,
              code: errBody?.error?.code || "FORBIDDEN",
              message: errBody?.error?.message || "",
            };
          } else {
            state.payload = null;
            state.errorBanner = {
              status: res.status,
              code: errBody?.error?.code || "ERROR",
              message: errBody?.error?.message || `HTTP ${res.status}`,
            };
          }
          render();
          return;
        }
        const json = await res.json();
        state.loadingData = false;
        state.payload = json?.data || null;
        // Prune selection to keys still present in preview
        const validKeys = new Set(
          (state.payload?.rows || []).map((row, idx) => spec.rowKey(row, idx, state.payload)).filter(Boolean)
        );
        const sel = selectedSet();
        for (const key of Array.from(sel)) {
          if (!validKeys.has(key)) sel.delete(key);
        }
        render();
      } catch (err) {
        state.loadingData = false;
        state.payload = null;
        state.errorBanner = { message: String(err?.message || err) };
        render();
      }
    }

    async function downloadCompatXlsx(mode) {
      if (destroyed) return false;
      ensureUserBoundary();
      const spec = reportSpec();
      const filters = currentFilters();
      state.errorBanner = null;
      state.statusNotice = null;
      state.revokedBanner = null;

      if (!filters.company) {
        state.errorBanner = { message: t("filters.select_company") };
        render();
        return false;
      }

      const extra = {};
      if (mode === "selected") {
        const checked = Array.from(selectedSet());
        const carried = state.carriedByReport[state.activeReport];
        if (checked.length) {
          extra[spec.selectionParam] = checked.join(",");
        } else if (carried && carried.ids.length) {
          extra[carried.param] = carried.ids.join(",");
        } else {
          return false;
        }
      } else {
        const carried = state.carriedByReport[state.activeReport];
        if (carried && carried.ids.length && !filters.order_id && !filters.document_id && !filters.item) {
          extra[carried.param] = carried.ids.join(",");
        }
      }

      const params = buildQueryParams(filters, extra);
      state.downloading = true;
      render();
      try {
        const res = await fetch(`${spec.xlsxPath}?${params.toString()}`, {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store",
          headers: { "Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/json" },
        });
        if (!res.ok) {
          let errBody = null;
          try { errBody = await res.json(); } catch (_) { /* ignore */ }
          state.downloading = false;
          if (res.status === 401 || res.status === 403) {
            clearSensitiveState();
            if (state.optionsData?.reports?.[state.activeReport]) {
              state.optionsData.reports[state.activeReport].can_export = false;
            }
            state.revokedBanner = {
              status: res.status,
              code: errBody?.error?.code || "FORBIDDEN",
              message: errBody?.error?.message || "",
            };
          } else {
            state.errorBanner = {
              status: res.status,
              code: errBody?.error?.code || "ERROR",
              message: errBody?.error?.message || `HTTP ${res.status}`,
            };
          }
          render();
          return false;
        }
        const blob = await res.blob();
        const filename = parseDispositionFilename(res.headers.get("Content-Disposition")) || spec.fallbackFile;
        const blobUrl = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = blobUrl;
        anchor.download = filename;
        anchor.style.display = "none";
        document.body.appendChild(anchor);
        anchor.click();
        setTimeout(() => {
          anchor.remove();
          URL.revokeObjectURL(blobUrl);
        }, 2000);
        state.downloading = false;
        state.statusNotice = t("actions.download_ok", { file: filename });
        render();
        return true;
      } catch (err) {
        state.downloading = false;
        state.errorBanner = { message: String(err?.message || err) };
        render();
        return false;
      }
    }

    function openNativeExport() {
      const spec = reportSpec();
      const filters = currentFilters();
      const nativeFilters = [];
      if (filters.company) nativeFilters.push([spec.nativeDoctype, "company", "=", filters.company]);
      const checked = Array.from(selectedSet());
      if (checked.length && (spec.id === "sales_order_management" || spec.id === "stock_movement_documents")) {
        nativeFilters.push([spec.nativeDoctype, "name", "in", checked]);
      } else if (filters.order_id && (spec.id === "sales_order_management" || spec.id === "purchase_item_summary")) {
        nativeFilters.push([spec.nativeDoctype, "name", "=", filters.order_id]);
      } else if (filters.document_id && spec.id === "stock_movement_documents") {
        nativeFilters.push([spec.nativeDoctype, "name", "=", filters.document_id]);
      }
      if (root.hardware_data_tools?.openExporter) {
        root.hardware_data_tools.openExporter(spec.nativeDoctype, nativeFilters, false);
        return;
      }
      if (root.frappe?.require) {
        root.frappe.require("data_import_tools.bundle.js", () => {
          root.frappe.model.with_doctype(spec.nativeDoctype, () => {
            const exporter = new root.frappe.data_import.DataExporter(spec.nativeDoctype, "Insert New Records", "Excel");
            exporter.dialog.set_value("export_records", nativeFilters.length ? "by_filter" : "all");
            if (nativeFilters.length) exporter.filter_group.add_filters_to_filter_group(nativeFilters);
          });
        });
      }
    }

    function openNativeReport() {
      const spec = reportSpec();
      root.location.assign("/desk/query-report/" + encodeURIComponent(spec.nativeReport));
    }

    function switchReport(reportId) {
      if (!REPORT_ORDER.includes(reportId) || reportId === state.activeReport) return;
      state.activeReport = reportId;
      state.payload = null;
      state.errorBanner = null;
      state.statusNotice = null;
      state.revokedBanner = null;
      if (typeof config.onReportChange === "function") {
        config.onReportChange(reportId);
      }
      currentFilters();
      fetchPreview();
    }

    function resetFilters() {
      const id = state.activeReport;
      delete state.carriedByReport[id];
      state.selectedByReport[id] = new Set();
      state.filtersByReport[id] = REPORTS[id].defaultFilters({
        default_company: state.optionsData?.options?.default_company || "",
        today: state.optionsData?.today || "",
      });
      fetchPreview();
    }

    function renderSelectField(labelKey, fieldName, options, currentVal, onChange) {
      const select = el("select", {
        className: "hw-ec-input",
        name: fieldName,
        "data-filter": fieldName,
        onChange: (ev) => onChange(ev.target.value),
      }, options.map(([val, zhLabel, enLabel]) => {
        const opt = el("option", { value: val, textContent: state.lang === "en" ? (enLabel || zhLabel) : zhLabel });
        if (String(currentVal ?? "") === String(val)) opt.selected = true;
        return opt;
      }));
      return el("label", { className: "hw-ec-field" }, [
        el("span", { className: "hw-ec-label", textContent: t(labelKey) }),
        select,
      ]);
    }

    function renderInputField(labelKey, fieldName, type, currentVal, onChange, placeholder) {
      const input = el("input", {
        className: "hw-ec-input",
        type: type || "text",
        name: fieldName,
        value: currentVal || "",
        placeholder: placeholder || "",
        "data-filter": fieldName,
        onChange: (ev) => onChange(ev.target.value),
      });
      return el("label", { className: "hw-ec-field" }, [
        el("span", { className: "hw-ec-label", textContent: t(labelKey) }),
        input,
      ]);
    }

    function renderFilters() {
      const spec = reportSpec();
      const filters = currentFilters();
      const opts = state.optionsData?.options || {};
      const setVal = (key) => (val) => {
        filters[key] = val;
        if (key === "order_id" || key === "document_id" || key === "item") {
          delete state.carriedByReport[state.activeReport];
        }
      };

      const companyOptions = [["", t("filters.select_company"), t("filters.select_company")]].concat(
        (opts.companies || []).map((c) => [c, c, c])
      );
      const whOptions = [["", t("filters.all"), t("filters.all")]].concat(
        (opts.warehouses || [])
          .filter((w) => !filters.company || !w.company || w.company === filters.company)
          .map((w) => [w.name, w.name, w.name])
      );
      const itemOptions = [["", t("filters.all"), t("filters.all")]].concat(
        (opts.items || []).map((i) => [i.name, `${i.name} · ${i.label}`, `${i.name} · ${i.label}`])
      );
      const custOptions = [["", t("filters.all"), t("filters.all")]].concat(
        (opts.customers || []).map((c) => [c.name, `${c.name} · ${c.label}`, `${c.name} · ${c.label}`])
      );
      const suppOptions = [["", t("filters.all"), t("filters.all")]].concat(
        (opts.suppliers || []).map((s) => [s.name, `${s.name} · ${s.label}`, `${s.name} · ${s.label}`])
      );
      const currOptions = [["", t("filters.all"), t("filters.all")]].concat(
        (opts.currencies || []).map((c) => [c, c, c])
      );

      const fields = [
        renderSelectField("filters.company", "company", companyOptions, filters.company, setVal("company")),
        renderInputField("filters.from_date", "from_date", "date", filters.from_date, setVal("from_date")),
        renderInputField("filters.to_date", "to_date", "date", filters.to_date, setVal("to_date")),
      ];

      if (spec.id === "sales_order_management") {
        fields.push(
          renderSelectField("filters.time_type", "time_type", [
            ["transaction_date", "订单日期", "Order Date"],
            ["creation", "录入时间", "Created Time"],
          ], filters.time_type, setVal("time_type")),
          renderSelectField("filters.order_status", "order_status", SALES_ORDER_STATUSES, filters.order_status, setVal("order_status")),
          renderSelectField("filters.completion_status", "completion_status", SALES_COMPLETION_STATUSES, filters.completion_status, setVal("completion_status")),
          renderSelectField("filters.party", "party", custOptions, filters.party, setVal("party")),
          renderSelectField("filters.warehouse", "warehouse", whOptions, filters.warehouse, setVal("warehouse")),
          renderSelectField("filters.item", "item", itemOptions, filters.item, setVal("item")),
          renderInputField("filters.created_by", "created_by", "text", filters.created_by, setVal("created_by")),
          renderInputField("filters.order_id", "order_id", "text", filters.order_id, setVal("order_id"))
        );
      } else if (spec.id === "purchase_item_summary") {
        fields.push(
          renderInputField("filters.receipt_cutoff", "receipt_cutoff", "date", filters.receipt_cutoff, setVal("receipt_cutoff")),
          renderSelectField("filters.order_status", "order_status", PURCHASE_ORDER_STATUSES, filters.order_status, setVal("order_status")),
          renderSelectField("filters.completion_status", "completion_status", PURCHASE_COMPLETION_STATUSES, filters.completion_status, setVal("completion_status")),
          renderSelectField("filters.supplier", "supplier", suppOptions, filters.supplier, setVal("supplier")),
          renderSelectField("filters.warehouse", "warehouse", whOptions, filters.warehouse, setVal("warehouse")),
          renderSelectField("filters.item", "item", itemOptions, filters.item, setVal("item")),
          renderSelectField("filters.currency", "currency", currOptions, filters.currency, setVal("currency")),
          renderInputField("filters.order_id", "order_id", "text", filters.order_id, setVal("order_id"))
        );
      } else if (spec.id === "stock_movement_documents") {
        fields.push(
          renderSelectField("filters.time_type", "time_type", [
            ["creation", "录单时间（源单 creation）", "Created Time (creation)"],
            ["posting_date", "过账日期（源单 posting_date）", "Posting Date (posting_date)"],
          ], filters.time_type, setVal("time_type")),
          renderSelectField("filters.document_type", "document_type", STOCK_DOC_TYPES, filters.document_type, setVal("document_type")),
          renderSelectField("filters.document_status", "document_status", STOCK_DOC_STATUSES, filters.document_status, setVal("document_status")),
          renderSelectField("filters.business_type", "business_type", STOCK_BUSINESS_TYPES, filters.business_type, setVal("business_type")),
          renderSelectField("filters.reversal_filter", "reversal_filter", STOCK_REVERSAL_FILTERS, filters.reversal_filter, setVal("reversal_filter")),
          renderSelectField("filters.warehouse", "warehouse", whOptions, filters.warehouse, setVal("warehouse")),
          renderInputField("filters.document_id", "document_id", "text", filters.document_id, setVal("document_id")),
          renderInputField("filters.party", "party", "text", filters.party, setVal("party"))
        );
      }

      const extraNodes = [];
      if (spec.unavailableFilters.length) {
        extraNodes.push(
          el("details", { className: "hw-ec-unavail", "data-testid": "ec-unavailable-filters" }, [
            el("summary", { textContent: `${t("filters.unavailable_title")} (${spec.unavailableFilters.length})` }),
            el("p", { className: "hw-ec-unavail-desc", textContent: t("filters.unavailable_desc") }),
            el("div", { className: "hw-ec-chip-list" }, spec.unavailableFilters.map((key) =>
              el("span", { className: "hw-ec-chip hw-ec-chip-muted", textContent: t(`unavail.${key}`) })
            )),
          ])
        );
      } else if (spec.id === "purchase_item_summary") {
        extraNodes.push(el("p", { className: "hw-ec-filter-note", textContent: t("filters.purchase_mode_note") }));
      } else if (spec.id === "stock_movement_documents") {
        extraNodes.push(el("p", { className: "hw-ec-filter-note", textContent: t("filters.stock_reversal_note") }));
      }

      return el("section", { className: "hw-ec-card hw-ec-filters", "aria-label": t("filters.title") }, [
        el("div", { className: "hw-ec-card-head" }, [
          el("h3", { textContent: t("filters.title") }),
          el("div", { className: "hw-ec-filter-btns" }, [
            el("button", {
              type: "button",
              className: "btn btn-primary btn-sm",
              "data-testid": "ec-apply-filters",
              disabled: state.loadingData,
              textContent: t("filters.apply"),
              onClick: () => fetchPreview(),
            }),
            el("button", {
              type: "button",
              className: "btn btn-default btn-sm",
              "data-testid": "ec-reset-filters",
              disabled: state.loadingData,
              textContent: t("filters.reset"),
              onClick: () => resetFilters(),
            }),
          ]),
        ]),
        el("div", { className: "hw-ec-filter-grid" }, fields),
        ...extraNodes,
      ]);
    }

    function renderActionBar() {
      const perm = reportPerm();
      const rows = state.payload?.rows || [];
      const isEmpty = Boolean(state.payload && rows.length === 0);
      const checkedCount = selectedSet().size;
      const carriedCount = state.carriedByReport[state.activeReport]?.ids?.length || 0;
      const effectiveSelected = checkedCount || carriedCount;

      return el("section", { className: "hw-ec-card hw-ec-actions-bar", "data-testid": "ec-action-bar" }, [
        el("div", { className: "hw-ec-action-group" }, [
          el("button", {
            type: "button",
            className: "btn btn-primary btn-sm",
            "data-testid": "ec-download-filtered",
            disabled: !perm.can_export || state.downloading || state.loadingData,
            textContent: state.downloading
              ? t("actions.downloading")
              : (isEmpty ? t("actions.export_empty") : t("actions.export_filtered")),
            onClick: () => downloadCompatXlsx("filtered"),
          }),
          el("button", {
            type: "button",
            className: "btn btn-default btn-sm",
            "data-testid": "ec-download-selected",
            disabled: !perm.can_export || effectiveSelected === 0 || state.downloading || state.loadingData,
            textContent: `${t("actions.export_selected")} (${effectiveSelected})`,
            onClick: () => downloadCompatXlsx("selected"),
          }),
          effectiveSelected > 0 ? el("span", {
            className: "hw-ec-selected-pill",
            "data-testid": "ec-selected-count",
            textContent: t("actions.selected_count", { n: effectiveSelected }),
          }) : null,
          effectiveSelected > 0 ? el("button", {
            type: "button",
            className: "btn btn-default btn-xs",
            "data-testid": "ec-clear-selection",
            textContent: t("actions.clear_selection"),
            onClick: () => {
              state.selectedByReport[state.activeReport] = new Set();
              delete state.carriedByReport[state.activeReport];
              fetchPreview();
            },
          }) : null,
        ]),
        el("div", { className: "hw-ec-action-group hw-ec-native-group" }, [
          el("button", {
            type: "button",
            className: "btn btn-default btn-sm",
            "data-testid": "ec-native-export",
            disabled: !perm.can_native_export,
            textContent: t("actions.native_export"),
            onClick: () => openNativeExport(),
          }),
          el("button", {
            type: "button",
            className: "btn btn-default btn-sm",
            "data-testid": "ec-native-report",
            textContent: t("actions.native_report"),
            onClick: () => openNativeReport(),
          }),
        ]),
      ]);
    }

    function renderSnapshotAndNotes() {
      const payload = state.payload;
      if (!payload) return null;
      const snapEntries = Object.entries(payload.snapshot || {});
      const notes = payload.notes || [];
      const excluded = payload.excluded_doctypes || [];

      return el("section", { className: "hw-ec-card hw-ec-meta-card", "data-testid": "ec-snapshot-meta" }, [
        el("div", { className: "hw-ec-meta-top" }, [
          el("span", { textContent: `${t("meta.row_count")}：${(payload.rows || []).length}` }),
          payload.timezone ? el("span", { textContent: `${t("meta.timezone")}：${payload.timezone}` }) : null,
          el("span", { className: "hw-ec-muted", textContent: t("meta.native_hint") }),
        ]),
        snapEntries.length ? el("div", { className: "hw-ec-snapshot-grid" }, snapEntries.map(([k, v]) =>
          el("div", { className: "hw-ec-snap-item" }, [
            el("span", { className: "hw-ec-snap-key", textContent: k }),
            el("span", { className: "hw-ec-snap-val", textContent: v === null || v === undefined ? t("meta.blank_cell") : String(v) }),
          ])
        )) : null,
        excluded.length ? el("div", { className: "hw-ec-excluded-note" }, [
          el("strong", { textContent: t("meta.excluded_doctypes") }),
          el("span", { textContent: excluded.map((e) => e.doctype).join("、") }),
        ]) : null,
        notes.length ? el("details", { className: "hw-ec-notes-details" }, [
          el("summary", { textContent: `${t("meta.server_notes")} (${notes.length})` }),
          el("ul", { className: "hw-ec-notes-list" }, notes.map((line) => el("li", { textContent: line }))),
        ]) : null,
      ]);
    }

    function renderTable() {
      const spec = reportSpec();
      const payload = state.payload;
      if (state.loadingData) {
        return el("div", { className: "hw-ec-state", role: "status", textContent: t("status.loading") });
      }
      if (!payload) return null;
      const rows = payload.rows || [];
      if (rows.length === 0) {
        return el("section", { className: "hw-ec-card hw-ec-empty", "data-testid": "ec-empty-state" }, [
          el("h4", { textContent: t("status.empty_title") }),
          el("p", { textContent: t("status.empty_desc") }),
        ]);
      }

      const sel = selectedSet();
      const rowKeys = rows.map((row, idx) => spec.rowKey(row, idx, payload)).filter(Boolean);
      const allChecked = rowKeys.length > 0 && rowKeys.every((k) => sel.has(k));

      const theadRows = [];
      if (spec.groupedHeaders) {
        const topCells = [
          el("th", { rowSpan: 2, className: "hw-ec-check-col" }, [
            el("input", {
              type: "checkbox",
              "aria-label": t("meta.select_all"),
              "data-testid": "ec-select-all",
              checked: allChecked,
              onChange: (ev) => {
                if (ev.target.checked) rowKeys.forEach((k) => sel.add(k));
                else sel.clear();
                render();
              },
            }),
          ]),
        ];
        const subCells = [];
        for (const item of spec.groupedHeaders) {
          if (item.span === 1) {
            topCells.push(el("th", { rowSpan: 2, textContent: t(item.labelKey) }));
          } else {
            topCells.push(el("th", { colSpan: item.span, className: "hw-ec-group-th", textContent: t(item.groupKey) }));
            for (const childKey of item.children) {
              subCells.push(el("th", { textContent: t(childKey) }));
            }
          }
        }
        theadRows.push(el("tr", null, topCells));
        theadRows.push(el("tr", null, subCells));
      } else {
        const headerCells = [
          el("th", { className: "hw-ec-check-col" }, [
            el("input", {
              type: "checkbox",
              "aria-label": t("meta.select_all"),
              "data-testid": "ec-select-all",
              checked: allChecked,
              onChange: (ev) => {
                if (ev.target.checked) rowKeys.forEach((k) => sel.add(k));
                else sel.clear();
                render();
              },
            }),
          ]),
        ];
        for (const col of spec.columns) {
          headerCells.push(el("th", {
            className: col.pending ? "hw-ec-pending-th" : "",
            textContent: t(col.labelKey),
          }));
        }
        theadRows.push(el("tr", null, headerCells));
      }

      const tbodyRows = rows.map((row, idx) => {
        const rk = spec.rowKey(row, idx, payload);
        const checked = Boolean(rk && sel.has(rk));
        const cells = [
          el("td", { className: "hw-ec-check-col" }, [
            el("input", {
              type: "checkbox",
              "aria-label": `${t("meta.select_row")} ${rk}`,
              "data-row-key": rk,
              checked,
              disabled: !rk,
              onChange: (ev) => {
                if (!rk) return;
                if (ev.target.checked) sel.add(rk);
                else sel.delete(rk);
                render();
              },
            }),
          ]),
        ];
        for (const col of spec.columns) {
          const val = row[col.key];
          let text;
          let cls = col.num ? "hw-ec-num" : (col.mono ? "hw-ec-mono" : "");
          if (col.isImage) {
            text = val ? t("meta.has_image") : t("meta.no_image");
            cls = "hw-ec-muted";
          } else if (val === null || val === undefined || val === "") {
            if (col.pending) {
              text = t("meta.pending_cell");
              cls = `${cls} hw-ec-pending-cell`.trim();
            } else {
              text = t("meta.blank_cell");
              cls = `${cls} hw-ec-muted`.trim();
            }
          } else {
            text = String(val);
          }
          cells.push(el("td", { className: cls, textContent: text }));
        }
        return el("tr", { className: checked ? "hw-ec-row-selected" : "" }, cells);
      });

      let tfoot = null;
      if (spec.totalKeys.size > 0) {
        const totals = payload.totals || {};
        const footCells = [el("td", { className: "hw-ec-check-col" })];
        spec.columns.forEach((col, colIdx) => {
          if (colIdx === 0) {
            footCells.push(el("td", { className: "hw-ec-total-label", textContent: t("meta.totals") }));
          } else if (spec.totalKeys.has(col.key)) {
            const val = totals[col.key];
            footCells.push(el("td", {
              className: "hw-ec-num hw-ec-total-val",
              textContent: val === null || val === undefined ? t("meta.blank_cell") : String(val),
            }));
          } else {
            footCells.push(el("td", { textContent: "" }));
          }
        });
        tfoot = el("tfoot", null, [el("tr", { className: "hw-ec-total-row" }, footCells)]);
      }

      return el("section", { className: "hw-ec-card hw-ec-table-card" }, [
        el("div", { className: "hw-ec-table-wrap", "data-testid": "ec-table-wrap" }, [
          el("table", { className: "hw-ec-table", "data-testid": "ec-preview-table" }, [
            el("thead", null, theadRows),
            el("tbody", null, tbodyRows),
            tfoot,
          ]),
        ]),
        spec.totalKeys.size === 0 ? el("p", { className: "hw-ec-no-total-note", textContent: t("meta.no_totals") }) : null,
      ]);
    }

    function render() {
      if (destroyed) return;
      const spec = reportSpec();
      const perm = reportPerm();
      const carried = state.carriedByReport[state.activeReport];

      const header = el("section", { className: "hw-ec-header" }, [
        el("div", { className: "hw-ec-title-block" }, [
          el("h2", { "data-testid": "ec-title", textContent: t("title") }),
          el("p", { textContent: t("subtitle") }),
        ]),
        el("div", { className: "hw-ec-header-controls" }, [
          el("div", { className: "hw-ec-lang-toggle", role: "group", "aria-label": t("lang_label") }, [
            el("button", {
              type: "button",
              className: `btn btn-xs ${state.lang === "zh" ? "btn-primary" : "btn-default"}`,
              "data-testid": "ec-lang-zh",
              textContent: t("lang_zh"),
              onClick: () => { state.lang = "zh"; render(); },
            }),
            el("button", {
              type: "button",
              className: `btn btn-xs ${state.lang === "en" ? "btn-primary" : "btn-default"}`,
              "data-testid": "ec-lang-en",
              textContent: t("lang_en"),
              onClick: () => { state.lang = "en"; render(); },
            }),
          ]),
          el("button", {
            type: "button",
            className: "btn btn-default btn-sm",
            "data-testid": "ec-back-workbench",
            textContent: t("back_workbench"),
            onClick: () => {
              if (typeof config.onBackWorkbench === "function") config.onBackWorkbench();
              else root.frappe?.set_route("hardware-workbench");
            },
          }),
        ]),
      ]);

      const tabs = el("nav", { className: "hw-ec-tabs", role: "tablist", "aria-label": t("title") },
        REPORT_ORDER.map((id) => {
          const rPerm = reportPerm(id);
          const active = id === state.activeReport;
          return el("button", {
            type: "button",
            role: "tab",
            "aria-selected": active ? "true" : "false",
            "data-report-tab": id,
            className: `hw-ec-tab ${active ? "active" : ""} ${!rPerm.can_read ? "restricted" : ""}`,
            onClick: () => switchReport(id),
          }, [
            el("span", { textContent: t(`tab.${id}`) }),
            el("span", {
              className: `hw-ec-badge ${rPerm.can_export ? "ok" : (rPerm.can_read ? "warn" : "deny")}`,
              textContent: rPerm.can_export ? t("badge.can_export") : (rPerm.can_read ? t("badge.no_export") : t("badge.no_read")),
            }),
          ]);
        })
      );

      const children = [header, tabs];

      if (state.optionsData?.user) {
        children.push(el("div", { className: "hw-ec-identity-bar" }, [
          el("span", { textContent: `${t("meta.user")}：${state.optionsData.user}` }),
          state.optionsData.timezone ? el("span", { textContent: `${t("meta.timezone")}：${state.optionsData.timezone}` }) : null,
          el("span", { className: "hw-ec-badge ok", textContent: t("badge.native_preserved") }),
        ]));
      }

      if (state.loadingOptions) {
        children.push(el("div", { className: "hw-ec-state", role: "status", textContent: t("status.loading") }));
        host.replaceChildren(el("div", { className: "hw-ec-root", "data-testid": "ec-root" }, children));
        return;
      }

      if (state.revokedBanner) {
        children.push(el("div", { className: "hw-ec-alert hw-ec-alert-danger", role: "alert", "data-testid": "ec-revoked-banner" }, [
          el("strong", { textContent: t("status.revoked_title") }),
          el("p", { textContent: t("status.revoked_desc", { status: state.revokedBanner.status || 403 }) }),
          state.revokedBanner.message ? el("p", { className: "hw-ec-alert-detail", textContent: state.revokedBanner.message }) : null,
        ]));
      }

      if (state.errorBanner) {
        children.push(el("div", { className: "hw-ec-alert hw-ec-alert-danger", role: "alert", "data-testid": "ec-error-banner" }, [
          el("strong", { textContent: t("status.error_title") }),
          el("p", { textContent: state.errorBanner.message }),
        ]));
      }

      if (state.statusNotice) {
        children.push(el("div", { className: "hw-ec-alert hw-ec-alert-ok", role: "status", "data-testid": "ec-status-notice" }, [
          el("span", { textContent: state.statusNotice }),
        ]));
      }

      // Pending sign-off banner (always visible for active report)
      children.push(el("div", { className: "hw-ec-alert hw-ec-alert-info", "data-testid": "ec-pending-banner" }, [
        el("strong", { textContent: t("pending.title") }),
        el("p", { textContent: t(spec.pendingKey) }),
      ]));

      if (!perm.can_read) {
        children.push(el("section", { className: "hw-ec-card hw-ec-denied", role: "alert", "data-testid": "ec-denied-banner" }, [
          el("h3", { textContent: t("status.no_read_title") }),
          el("p", { textContent: t("status.no_read_desc") }),
        ]));
        host.replaceChildren(el("div", { className: "hw-ec-root", "data-testid": "ec-root" }, children));
        return;
      }

      if (!perm.can_export) {
        children.push(el("div", { className: "hw-ec-alert hw-ec-alert-warn", role: "status", "data-testid": "ec-no-export-notice" }, [
          el("span", { textContent: t("status.no_export_notice") }),
        ]));
      }

      if (carried && carried.ids.length) {
        children.push(el("div", { className: "hw-ec-alert hw-ec-alert-ok", "data-testid": "ec-carried-banner" }, [
          el("span", { textContent: t("status.carry_selected", { n: carried.ids.length }) }),
        ]));
      }

      children.push(renderFilters());
      children.push(renderActionBar());
      const metaCard = renderSnapshotAndNotes();
      if (metaCard) children.push(metaCard);
      const tableNode = renderTable();
      if (tableNode) children.push(tableNode);

      host.replaceChildren(el("div", { className: "hw-ec-root", "data-testid": "ec-root" }, children));
    }

    loadOptions().then((ok) => {
      if (ok && !destroyed) fetchPreview();
    });

    return {
      destroy() {
        destroyed = true;
        clearSensitiveState();
      },
      switchReport,
      refresh: () => loadOptions().then((ok) => { if (ok && !destroyed) fetchPreview(); }),
    };
  }

  root.hardware_export_compat = {
    mount,
    REPORTS,
    REPORT_ORDER,
    buildQueryParams,
    parseDispositionFilename,
  };
})(window);
