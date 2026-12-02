/* Internal Commerce Management Feature Area (Batch 14).
 * Consumes /api/business/v1/commerce/* and reuses hardware_expansion_realtime & hardware_expansion_i18n.
 * Preserves ERPNext native approval, inventory, accounting, and permission boundaries.
 */
(function (root) {
  "use strict";

  const i18n = root.hardware_expansion_i18n || (typeof require === "function" ? require("./i18n.js") : null);
  const clientMod = root.hardware_expansion_commerce_client || (typeof require === "function" ? require("./commerce_client.js") : null);
  const realtimeMod = root.hardware_expansion_realtime || (typeof require === "function" ? require("./realtime_client.js") : null);

  const AFTERSALES_TRANSITIONS = {
    none: ["requested"],
    requested: ["approved", "rejected"],
    approved: ["closed"],
    rejected: [],
    closed: []
  };

  const MESSAGES_ZH = {
    "commerce.nav.title": "电商管理",
    "commerce.title": "内部电商管理",
    "commerce.subtitle": "按服务端授权管理渠道、商品映射、订单复核、原生销售草稿、履约/售后、对账差异、异常重试与操作审计。",
    "commerce.preview.badge": "合成预览",
    "commerce.preview.banner": "当前为内部合成预览环境：真实支付、退款、发运和外部平台连接不属于合成预览范围；原生销售订单审批、发货与计账沿用 ERPNext 原生流程。",
    "commerce.back_workbench": "返回工作台",
    "commerce.refresh": "刷新数据",
    "commerce.loading": "正在读取电商数据…",
    "commerce.empty": "当前筛选条件下暂无记录。",
    "commerce.role.staff": "销售/电商管理岗",
    "commerce.role.staff_reviewer": "销售/电商复核岗",
    "commerce.role.warehouse": "仓储履约岗（只读）",
    "commerce.role.warehouse_notice": "当前为仓储岗位：仅展示授权仓库内的订单及履约进度；价格、金额、客户、渠道配置、对账与审计已按服务端权限隐藏。",
    "commerce.role.readonly_notice": "当前岗位仅有只读查询权限，复核、原生草稿创建、发布变更、履约刷新、售后复核与异常重试按钮已锁定（服务端独立校验 403）。",
    "commerce.denied.title": "无权访问内部电商管理",
    "commerce.denied.body": "当前登录账号不具备电商管理权限或授权已被收回。界面未保留任何受限业务数据。",
    "commerce.revoked.title": "授权已取消或变更，受权数据已收回",
    "commerce.revoked.body": "服务端拒绝了当前会话的电商或实时请求，已立即清除页面缓存的订单、渠道、对账与审计数据。",
    "commerce.tab.orders": "订单",
    "commerce.tab.channels": "渠道",
    "commerce.tab.mappings": "商品映射",
    "commerce.tab.fulfillment": "发货/售后",
    "commerce.tab.reconciliation": "对账差异",
    "commerce.tab.exceptions": "异常",
    "commerce.tab.audit": "审计",
    "commerce.rt.connected": "实时已连接",
    "commerce.rt.snapshot_only": "受控快照刷新",
    "commerce.rt.degraded_polling": "断线降级轮询 (30s)",
    "commerce.rt.reconnecting": "正在重连…",
    "commerce.rt.connecting": "正在建立订阅…",
    "commerce.rt.revoked": "授权已收回",
    "commerce.rt.fresh": "数据正常",
    "commerce.rt.delayed": "数据延迟 (>60s)",
    "commerce.rt.cleared": "数据已清除",
    "commerce.rt.last_confirmed": "最近确认刷新",
    "commerce.filter.channel": "渠道",
    "commerce.filter.order_state": "订单状态",
    "commerce.filter.fulfillment_state": "履约状态",
    "commerce.filter.aftersales_state": "售后状态",
    "commerce.filter.warehouse": "仓库",
    "commerce.filter.has_issues": "接单异常",
    "commerce.filter.search": "订单号 / 外部单号",
    "commerce.filter.search_placeholder": "输入订单 ID 或外部单号",
    "commerce.filter.all": "全部",
    "commerce.filter.issues_only": "仅有异常",
    "commerce.filter.issues_none": "无异常",
    "commerce.filter.apply": "筛选",
    "commerce.filter.reset": "重置",
    "commerce.state.pending_review": "待复核",
    "commerce.state.confirmed": "已确认",
    "commerce.state.rejected": "已驳回",
    "commerce.state.cancelled": "已取消",
    "commerce.state.unpaid": "未支付",
    "commerce.state.authorized": "已预授权",
    "commerce.state.paid": "已支付（模拟）",
    "commerce.state.failed": "支付失败",
    "commerce.state.partially_refunded": "部分退款（模拟）",
    "commerce.state.refunded": "已退款（模拟）",
    "commerce.state.voided": "已作废",
    "commerce.state.unfulfilled": "待发货",
    "commerce.state.partially_shipped": "部分发货",
    "commerce.state.shipped": "已发货",
    "commerce.state.none": "无售后",
    "commerce.state.requested": "已申请",
    "commerce.state.approved": "已批准",
    "commerce.state.closed": "已结案",
    "commerce.state.settled": "已对平",
    "commerce.state.pending": "待结算",
    "commerce.state.difference": "存在差异",
    "commerce.state.not_observed": "未观测",
    "commerce.state.enabled": "已启用",
    "commerce.state.disabled": "已停用",
    "commerce.state.idle": "正常空闲",
    "commerce.state.running": "同步中",
    "commerce.kind.internal_b2b": "内部 B2B",
    "commerce.kind.mock_external": "模拟外部渠道",
    "commerce.orders.list_title": "渠道订单列表",
    "commerce.orders.detail_title": "订单详情与人工复核",
    "commerce.orders.select_hint": "点击任意订单查看商品行快照、人工复核与原生销售草稿链接。",
    "commerce.orders.load_more": "加载更多订单",
    "commerce.orders.confirm": "确认订单",
    "commerce.orders.reject": "驳回订单",
    "commerce.orders.create_draft": "生成原生销售草稿",
    "commerce.orders.open_draft": "打开原生销售草稿",
    "commerce.orders.open_fulfillment": "查看发货/售后",
    "commerce.orders.draft_not_linked": "尚未生成草稿",
    "commerce.orders.issues_banner": "存在接单异常或冲突，确认已按契约禁用；请核对后驳回或等待来源更正修订。",
    "commerce.channels.title": "渠道配置与发布状态",
    "commerce.channels.enable": "启用发布",
    "commerce.channels.disable": "停用发布",
    "commerce.channels.view_mappings": "管理商品映射",
    "commerce.mappings.title": "渠道商品 SKU 映射",
    "commerce.mappings.policy": "目录策略",
    "commerce.mappings.new": "新建映射",
    "commerce.mappings.edit": "编辑",
    "commerce.mappings.save": "保存映射",
    "commerce.mappings.cancel_edit": "取消",
    "commerce.fulfillment.title": "原生履约投影与人工售后复核",
    "commerce.fulfillment.select_order": "选择订单",
    "commerce.fulfillment.refresh_btn": "刷新原生履约",
    "commerce.fulfillment.no_snapshot": "尚未读取该订单的原生履约快照。已确认订单可点击「刷新原生履约」从 ERPNext 读取最新交付与退货进度。",
    "commerce.fulfillment.lines_title": "商品行履约进度（库存单位）",
    "commerce.fulfillment.docs_title": "关联原生交付与退货单据",
    "commerce.fulfillment.aftersales_title": "人工售后复核",
    "commerce.fulfillment.aftersales_state": "目标售后状态",
    "commerce.fulfillment.aftersales_reason": "原因代码",
    "commerce.fulfillment.aftersales_submit": "提交售后决定",
    "commerce.fulfillment.aftersales_done": "当前售后状态已结束，无可继续转移操作。",
    "commerce.fulfillment.audit_title": "本单履约与售后记录",
    "commerce.reconciliation.title": "渠道对账差异视图",
    "commerce.reconciliation.load_more": "加载更多对账记录",
    "commerce.reconciliation.no_diff": "无差异",
    "commerce.exceptions.title": "异常中心与重试",
    "commerce.exceptions.cursors_title": "渠道同步游标状态",
    "commerce.exceptions.retry": "重试",
    "commerce.exceptions.inspect_order": "查看订单",
    "commerce.exceptions.kind.all": "全部异常",
    "commerce.exceptions.kind.sync_cursor_failure": "同步游标失败",
    "commerce.exceptions.kind.fulfillment_read_failure": "履约读取失败",
    "commerce.exceptions.kind.reconciliation_difference": "对账/履约差异",
    "commerce.exceptions.kind.intake_issue": "接单校验异常",
    "commerce.exceptions.kind.intake_conflict": "接单修订冲突",
    "commerce.audit.title": "操作审计追踪",
    "commerce.audit.category": "审计分类",
    "commerce.audit.cat.all": "全部分类",
    "commerce.audit.cat.order_review": "订单复核",
    "commerce.audit.cat.sales_draft": "原生草稿关联",
    "commerce.audit.cat.fulfillment": "履约刷新",
    "commerce.audit.cat.aftersales": "售后复核",
    "commerce.audit.cat.catalog": "渠道与映射发布",
    "commerce.audit.cat.exception_retry": "异常重试",
    "commerce.audit.cat.failure": "失败与冲突记录",
    "commerce.col.order_id": "订单 ID",
    "commerce.col.channel": "渠道",
    "commerce.col.ext_no": "外部单号 / 修订",
    "commerce.col.customer": "客户",
    "commerce.col.warehouse": "仓库",
    "commerce.col.amount": "金额",
    "commerce.col.order_state": "订单状态",
    "commerce.col.payment_state": "支付状态",
    "commerce.col.fulfillment_state": "履约状态",
    "commerce.col.aftersales_state": "售后状态",
    "commerce.col.native_draft": "原生草稿",
    "commerce.col.issues": "异常",
    "commerce.col.actions": "操作",
    "commerce.col.updated_at": "更新时间",
    "commerce.col.sku": "渠道 SKU",
    "commerce.col.item": "内部商品",
    "commerce.col.uom": "销售/库存单位",
    "commerce.col.pack": "包装换算",
    "commerce.col.min_qty": "起订量",
    "commerce.col.status": "状态",
    "commerce.col.actor": "操作人",
    "commerce.col.occurred_at": "发生时间",
    "commerce.col.code": "代码",
    "commerce.col.details": "明细",
    "commerce.col.transition": "状态变化",
    "commerce.col.request_key": "幂等键",
    "commerce.msg.order_confirmed": "订单已人工确认。",
    "commerce.msg.order_rejected": "订单已驳回。",
    "commerce.msg.draft_linked": "已关联原生销售订单草稿：",
    "commerce.msg.channel_updated": "渠道发布状态已更新。",
    "commerce.msg.mapping_saved": "SKU 映射已保存。",
    "commerce.msg.fulfillment_refreshed": "已刷新原生履约快照。",
    "commerce.msg.aftersales_saved": "售后人工复核决定已记录。",
    "commerce.msg.retry_ok": "异常重试已成功执行并写入审计。",
    "commerce.kpi.total_orders": "当前页订单",
    "commerce.kpi.pending_review": "待复核",
    "commerce.kpi.confirmed": "已确认",
    "commerce.kpi.linked_drafts": "已关联草稿",
    "commerce.kpi.with_issues": "含接单异常",
    "commerce.kpi.exc_total": "异常总数",
    "commerce.kpi.exc_sync": "同步游标失败",
    "commerce.kpi.exc_fulfillment": "履约读取失败",
    "commerce.kpi.exc_recon": "对账/履约差异",
    "commerce.kpi.exc_intake": "接单异常/冲突"
  };

  const MESSAGES_EN = {
    "commerce.nav.title": "Commerce",
    "commerce.title": "Internal Commerce Management",
    "commerce.subtitle": "Server-authorized channel management, SKU mappings, order review, native Sales Order draft links, fulfillment/aftersales, reconciliation, exception retry, and audit.",
    "commerce.preview.badge": "Synthetic Preview",
    "commerce.preview.banner": "Internal synthetic preview only: real payments, refunds, carrier shipments, and live external connectors are out of scope. Native Sales Order approval, delivery, and accounting remain in ERPNext.",
    "commerce.back_workbench": "Back to Workbench",
    "commerce.refresh": "Refresh",
    "commerce.loading": "Loading commerce data…",
    "commerce.empty": "No records match the current filter.",
    "commerce.role.staff": "Sales / Commerce Staff",
    "commerce.role.staff_reviewer": "Sales / Commerce Reviewer",
    "commerce.role.warehouse": "Warehouse Fulfillment (Read-Only)",
    "commerce.role.warehouse_notice": "Warehouse scope: only authorized warehouse orders and fulfillment progress are shown. Pricing, amounts, customer IDs, channels, reconciliation, and audit are restricted by server policy.",
    "commerce.role.readonly_notice": "Read-only staff role: review, draft creation, publication edits, fulfillment refresh, aftersales review, and exception retry are locked (independently enforced with HTTP 403 by the server).",
    "commerce.denied.title": "Commerce Management Access Denied",
    "commerce.denied.body": "Your current session does not have permission for internal commerce management, or authorization was revoked. No restricted data is retained.",
    "commerce.revoked.title": "Authorization Revoked — Scoped Data Reclaimed",
    "commerce.revoked.body": "The server rejected the commerce or realtime request for this session. Cached orders, channels, reconciliation, and audit views have been cleared.",
    "commerce.tab.orders": "Orders",
    "commerce.tab.channels": "Channels",
    "commerce.tab.mappings": "SKU Mappings",
    "commerce.tab.fulfillment": "Fulfillment & Aftersales",
    "commerce.tab.reconciliation": "Reconciliation",
    "commerce.tab.exceptions": "Exceptions",
    "commerce.tab.audit": "Audit",
    "commerce.rt.connected": "Realtime Connected",
    "commerce.rt.snapshot_only": "Controlled Snapshot Refresh",
    "commerce.rt.degraded_polling": "Degraded Polling (30s)",
    "commerce.rt.reconnecting": "Reconnecting…",
    "commerce.rt.connecting": "Connecting…",
    "commerce.rt.revoked": "Authorization Revoked",
    "commerce.rt.fresh": "Fresh",
    "commerce.rt.delayed": "Delayed (>60s)",
    "commerce.rt.cleared": "Cleared",
    "commerce.rt.last_confirmed": "Last Confirmed Refresh",
    "commerce.filter.channel": "Channel",
    "commerce.filter.order_state": "Order State",
    "commerce.filter.fulfillment_state": "Fulfillment",
    "commerce.filter.aftersales_state": "Aftersales",
    "commerce.filter.warehouse": "Warehouse",
    "commerce.filter.has_issues": "Intake Issues",
    "commerce.filter.search": "Order ID / External No",
    "commerce.filter.search_placeholder": "Order ID or external reference",
    "commerce.filter.all": "All",
    "commerce.filter.issues_only": "With Issues",
    "commerce.filter.issues_none": "No Issues",
    "commerce.filter.apply": "Filter",
    "commerce.filter.reset": "Reset",
    "commerce.state.pending_review": "Pending Review",
    "commerce.state.confirmed": "Confirmed",
    "commerce.state.rejected": "Rejected",
    "commerce.state.cancelled": "Cancelled",
    "commerce.state.unpaid": "Unpaid",
    "commerce.state.authorized": "Authorized",
    "commerce.state.paid": "Paid (Mock)",
    "commerce.state.failed": "Failed",
    "commerce.state.partially_refunded": "Partially Refunded (Mock)",
    "commerce.state.refunded": "Refunded (Mock)",
    "commerce.state.voided": "Voided",
    "commerce.state.unfulfilled": "Unfulfilled",
    "commerce.state.partially_shipped": "Partially Shipped",
    "commerce.state.shipped": "Shipped",
    "commerce.state.none": "None",
    "commerce.state.requested": "Requested",
    "commerce.state.approved": "Approved",
    "commerce.state.closed": "Closed",
    "commerce.state.settled": "Settled",
    "commerce.state.pending": "Pending",
    "commerce.state.difference": "Difference",
    "commerce.state.not_observed": "Not Observed",
    "commerce.state.enabled": "Enabled",
    "commerce.state.disabled": "Disabled",
    "commerce.state.idle": "Idle",
    "commerce.state.running": "Running",
    "commerce.kind.internal_b2b": "Internal B2B",
    "commerce.kind.mock_external": "Mock External",
    "commerce.orders.list_title": "Channel Orders",
    "commerce.orders.detail_title": "Order Detail & Manual Review",
    "commerce.orders.select_hint": "Select an order to inspect snapshots, review decisions, and native Sales Order draft links.",
    "commerce.orders.load_more": "Load More Orders",
    "commerce.orders.confirm": "Confirm Order",
    "commerce.orders.reject": "Reject Order",
    "commerce.orders.create_draft": "Create Native Sales Draft",
    "commerce.orders.open_draft": "Open Native Sales Draft",
    "commerce.orders.open_fulfillment": "Open Fulfillment / Aftersales",
    "commerce.orders.draft_not_linked": "Not Linked",
    "commerce.orders.issues_banner": "Order has intake issues or conflicts; confirmation is blocked by contract. Reject or wait for a corrected source revision.",
    "commerce.channels.title": "Channels & Publication",
    "commerce.channels.enable": "Enable Publication",
    "commerce.channels.disable": "Disable Publication",
    "commerce.channels.view_mappings": "Manage SKU Mappings",
    "commerce.mappings.title": "Channel SKU Mappings",
    "commerce.mappings.policy": "Catalog Policy",
    "commerce.mappings.new": "New Mapping",
    "commerce.mappings.edit": "Edit",
    "commerce.mappings.save": "Save Mapping",
    "commerce.mappings.cancel_edit": "Cancel",
    "commerce.fulfillment.title": "Native Fulfillment Projection & Aftersales Review",
    "commerce.fulfillment.select_order": "Select Order",
    "commerce.fulfillment.refresh_btn": "Refresh Native Fulfillment",
    "commerce.fulfillment.no_snapshot": "No native fulfillment snapshot recorded yet. For confirmed orders, click Refresh Native Fulfillment to read ERPNext deliveries and returns.",
    "commerce.fulfillment.lines_title": "Line Fulfillment Progress (Stock UOM)",
    "commerce.fulfillment.docs_title": "Linked Native Deliveries & Returns",
    "commerce.fulfillment.aftersales_title": "Manual Aftersales Review",
    "commerce.fulfillment.aftersales_state": "Target Aftersales State",
    "commerce.fulfillment.aftersales_reason": "Reason Code",
    "commerce.fulfillment.aftersales_submit": "Record Aftersales Decision",
    "commerce.fulfillment.aftersales_done": "Aftersales workflow is terminal; no further transitions available.",
    "commerce.fulfillment.audit_title": "Order Fulfillment & Aftersales History",
    "commerce.reconciliation.title": "Reconciliation Differences",
    "commerce.reconciliation.load_more": "Load More Reconciliation",
    "commerce.reconciliation.no_diff": "No Differences",
    "commerce.exceptions.title": "Exceptions & Retry",
    "commerce.exceptions.cursors_title": "Channel Sync Cursors",
    "commerce.exceptions.retry": "Retry",
    "commerce.exceptions.inspect_order": "Inspect Order",
    "commerce.exceptions.kind.all": "All Exceptions",
    "commerce.exceptions.kind.sync_cursor_failure": "Sync Cursor Failure",
    "commerce.exceptions.kind.fulfillment_read_failure": "Fulfillment Read Failure",
    "commerce.exceptions.kind.reconciliation_difference": "Reconciliation Difference",
    "commerce.exceptions.kind.intake_issue": "Intake Issue",
    "commerce.exceptions.kind.intake_conflict": "Intake Conflict",
    "commerce.audit.title": "Operations Audit Trail",
    "commerce.audit.category": "Category",
    "commerce.audit.cat.all": "All Categories",
    "commerce.audit.cat.order_review": "Order Review",
    "commerce.audit.cat.sales_draft": "Sales Draft Link",
    "commerce.audit.cat.fulfillment": "Fulfillment Refresh",
    "commerce.audit.cat.aftersales": "Aftersales Review",
    "commerce.audit.cat.catalog": "Channel & Mapping",
    "commerce.audit.cat.exception_retry": "Exception Retry",
    "commerce.audit.cat.failure": "Failures & Conflicts",
    "commerce.col.order_id": "Order ID",
    "commerce.col.channel": "Channel",
    "commerce.col.ext_no": "External No / Rev",
    "commerce.col.customer": "Customer",
    "commerce.col.warehouse": "Warehouse",
    "commerce.col.amount": "Amount",
    "commerce.col.order_state": "Order State",
    "commerce.col.payment_state": "Payment",
    "commerce.col.fulfillment_state": "Fulfillment",
    "commerce.col.aftersales_state": "Aftersales",
    "commerce.col.native_draft": "Native Draft",
    "commerce.col.issues": "Issues",
    "commerce.col.actions": "Actions",
    "commerce.col.updated_at": "Updated At",
    "commerce.col.sku": "Channel SKU",
    "commerce.col.item": "Internal Item",
    "commerce.col.uom": "Sales / Stock UOM",
    "commerce.col.pack": "Pack Factor",
    "commerce.col.min_qty": "Min Qty",
    "commerce.col.status": "Status",
    "commerce.col.actor": "Actor",
    "commerce.col.occurred_at": "Occurred At",
    "commerce.col.code": "Code",
    "commerce.col.details": "Details",
    "commerce.col.transition": "Transition",
    "commerce.col.request_key": "Idempotency Key",
    "commerce.msg.order_confirmed": "Order confirmed.",
    "commerce.msg.order_rejected": "Order rejected.",
    "commerce.msg.draft_linked": "Native Sales Order draft linked: ",
    "commerce.msg.channel_updated": "Channel publication updated.",
    "commerce.msg.mapping_saved": "SKU mapping saved.",
    "commerce.msg.fulfillment_refreshed": "Native fulfillment snapshot refreshed.",
    "commerce.msg.aftersales_saved": "Aftersales review recorded.",
    "commerce.msg.retry_ok": "Exception retry completed and audited.",
    "commerce.kpi.total_orders": "Orders Loaded",
    "commerce.kpi.pending_review": "Pending Review",
    "commerce.kpi.confirmed": "Confirmed",
    "commerce.kpi.linked_drafts": "Draft Linked",
    "commerce.kpi.with_issues": "With Issues",
    "commerce.kpi.exc_total": "Total Exceptions",
    "commerce.kpi.exc_sync": "Sync Failures",
    "commerce.kpi.exc_fulfillment": "Read Failures",
    "commerce.kpi.exc_recon": "Recon Diffs",
    "commerce.kpi.exc_intake": "Intake Issues"
  };

  if (i18n && typeof i18n.registerMessages === "function") {
    i18n.registerMessages("zh", MESSAGES_ZH);
    i18n.registerMessages("en", MESSAGES_EN);
  }

  function t(lang, key, fallback) {
    if (i18n && typeof i18n.t === "function") return i18n.t(lang, key, fallback);
    const table = lang === "en" ? MESSAGES_EN : MESSAGES_ZH;
    return Object.prototype.hasOwnProperty.call(table, key) ? table[key] : (fallback !== undefined ? fallback : key);
  }

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === "className") node.className = v;
        else if (k === "textContent") node.textContent = String(v);
        else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
        else if (k === "dataset" && typeof v === "object") {
          for (const [dk, dv] of Object.entries(v)) {
            if (dv !== undefined && dv !== null) node.dataset[dk] = String(dv);
          }
        } else if (v === true) node.setAttribute(k, "");
        else node.setAttribute(k, String(v));
      }
    }
    for (const child of children) {
      if (child === undefined || child === null || child === false) continue;
      if (typeof child === "string" || typeof child === "number") {
        node.appendChild(document.createTextNode(String(child)));
      } else {
        node.appendChild(child);
      }
    }
    return node;
  }

  function badgeClassForState(state) {
    switch (state) {
      case "confirmed":
      case "shipped":
      case "paid":
      case "settled":
      case "approved":
      case "closed":
      case "enabled":
      case "idle":
        return "hwc-badge hwc-badge-ok";
      case "pending_review":
      case "partially_shipped":
      case "partially_refunded":
      case "requested":
      case "pending":
      case "authorized":
      case "running":
        return "hwc-badge hwc-badge-warn";
      case "rejected":
      case "cancelled":
      case "failed":
      case "difference":
      case "disabled":
      case "voided":
        return "hwc-badge hwc-badge-danger";
      case "unfulfilled":
      case "unpaid":
        return "hwc-badge hwc-badge-info";
      default:
        return "hwc-badge hwc-badge-muted";
    }
  }

  function stateBadge(lang, state) {
    const val = state || "none";
    return el("span", {
      className: badgeClassForState(val),
      textContent: t(lang, "commerce.state." + val, val)
    });
  }

  function getVisibleTabs(capabilities) {
    const caps = capabilities || {};
    const defs = [
      { id: "orders", key: "commerce.tab.orders", allowed: Boolean(caps.view_orders) },
      { id: "channels", key: "commerce.tab.channels", allowed: Boolean(caps.view_channels) },
      { id: "mappings", key: "commerce.tab.mappings", allowed: Boolean(caps.view_mappings) },
      { id: "fulfillment", key: "commerce.tab.fulfillment", allowed: Boolean(caps.view_fulfillment) },
      { id: "reconciliation", key: "commerce.tab.reconciliation", allowed: Boolean(caps.view_reconciliation) },
      { id: "exceptions", key: "commerce.tab.exceptions", allowed: Boolean(caps.view_exceptions) },
      { id: "audit", key: "commerce.tab.audit", allowed: Boolean(caps.view_audit) }
    ];
    return defs.filter(d => d.allowed);
  }

  function isRevocationFailure(res) {
    if (!res || res.ok) return false;
    return res.httpStatus === 401 || (res.httpStatus === 403 && [
      "COMMERCE_FORBIDDEN", "COMMERCE_ORIGIN_FORBIDDEN", "COMMERCE_DISABLED"
    ].includes(res.code));
  }

  let activeInstance = null;

  function mount(host, options) {
    if (activeInstance && typeof activeInstance.destroy === "function") {
      activeInstance.destroy();
      activeInstance = null;
    }

    const opts = options || {};
    const client = opts.client || clientMod.createCommerceClient({
      prefix: opts.apiPrefix || "/api/business/v1/commerce",
      getCsrfToken: opts.getCsrfToken,
      fetch: opts.fetch
    });
    const formatTime = clientMod.formatShanghaiTime;
    const onNavigateDoc = opts.navigateToDoc || ((doctype, name) => {
      const slug = String(doctype || "").toLowerCase().replace(/[^a-z0-9]+/g, "-");
      window.location.assign("/desk/" + slug + "/" + encodeURIComponent(name));
    });
    const onBackWorkbench = opts.onBackWorkbench || (() => {
      window.location.assign("/desk/hardware-workbench");
    });

    const urlParams = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : new URLSearchParams();
    const initialTab = opts.initialTab || urlParams.get("tab") || "orders";
    const initialOrderId = opts.initialOrderId || urlParams.get("order") || "";

    const state = {
      lang: i18n ? i18n.detectInitialLang(opts.lang || "zh") : "zh",
      loading: true,
      destroyed: false,
      revoked: false,
      revokedReason: null,
      denied: false,
      deniedMessage: "",
      context: null,
      activeTab: initialTab,
      feedback: null,
      realtimeStatus: {
        connectionState: "snapshot_only",
        freshnessState: "fresh",
        lastConfirmedAt: null,
        staleElapsedSeconds: 0,
        lastErrorCode: null,
        retainedSnapshot: false
      },
      // Cached domain data (wiped immediately on revocation)
      channels: [],
      orders: [],
      ordersNextAfter: null,
      orderFilters: {
        channel_id: "",
        order_state: "",
        fulfillment_state: "",
        aftersales_state: "",
        warehouse_id: "",
        has_issues: "",
        search: ""
      },
      selectedOrderId: initialOrderId,
      selectedOrder: null,
      orderDetailLoading: false,
      mappingChannelId: "",
      mappingData: null,
      mappingFormMode: null, // null | "create" | "edit"
      mappingDraft: null,
      fulfillmentOrderId: initialOrderId,
      fulfillmentData: null,
      fulfillmentLoading: false,
      aftersalesState: "",
      aftersalesReason: "PARTIAL_RETURN_CHECK",
      reconciliationOrders: [],
      reconciliationNextAfter: null,
      exceptionsData: null,
      exceptionKindFilter: "all",
      auditEvents: [],
      auditTotal: 0,
      auditFilters: { category: "all", order_id: "", channel_id: "", limit: "50" },
      busyAction: null
    };

    let rtManager = null;

    function clearAllData() {
      state.channels = [];
      state.orders = [];
      state.ordersNextAfter = null;
      state.selectedOrder = null;
      state.mappingData = null;
      state.mappingFormMode = null;
      state.mappingDraft = null;
      state.fulfillmentData = null;
      state.reconciliationOrders = [];
      state.reconciliationNextAfter = null;
      state.exceptionsData = null;
      state.auditEvents = [];
      state.auditTotal = 0;
    }

    function stopRealtime() {
      if (rtManager) {
        try { rtManager.stop(); } catch (_) { /* ignore */ }
        rtManager = null;
      }
    }

    function reclaimOnRevocation(code) {
      stopRealtime();
      clearAllData();
      state.revoked = true;
      state.revokedReason = code || "COMMERCE_FORBIDDEN";
      state.loading = false;
      state.realtimeStatus = Object.assign({}, state.realtimeStatus, {
        connectionState: "revoked",
        freshnessState: "cleared",
        retainedSnapshot: false,
        lastErrorCode: state.revokedReason
      });
      render();
    }

    function setFeedback(type, message) {
      state.feedback = message ? { type, message } : null;
      render();
    }

    function syncUrl() {
      try {
        if (typeof window === "undefined" || !window.history || !window.history.replaceState) return;
        const url = new URL(window.location.href);
        url.searchParams.set("view", "commerce");
        url.searchParams.set("tab", state.activeTab);
        if (state.selectedOrderId) url.searchParams.set("order", state.selectedOrderId);
        else url.searchParams.delete("order");
        window.history.replaceState(null, "", url.pathname + url.search);
      } catch (_) { /* ignore */ }
    }

    function checkReadAuth(res) {
      if (isRevocationFailure(res)) {
        reclaimOnRevocation(res.code);
        return false;
      }
      return true;
    }

    function markConfirmedRefresh() {
      state.realtimeStatus = Object.assign({}, state.realtimeStatus, {
        lastConfirmedAt: new Date().toISOString(),
        freshnessState: "fresh",
        staleElapsedSeconds: 0,
        lastErrorCode: null
      });
    }

    async function loadChannels() {
      if (!state.context || !state.context.capabilities.view_channels) return true;
      const res = await client.getChannels();
      if (!checkReadAuth(res)) return false;
      if (res.ok) {
        state.channels = res.data.channels || [];
        if (!state.mappingChannelId && state.channels.length) {
          state.mappingChannelId = state.channels[0].id;
        }
        return true;
      }
      setFeedback("error", res.message || res.code);
      return false;
    }

    async function loadOrders({ append = false } = {}) {
      if (!state.context || !state.context.capabilities.view_orders) return true;
      const params = Object.assign({ limit: "100" }, state.orderFilters);
      if (state.context.role !== "staff") {
        delete params.aftersales_state;
        delete params.has_issues;
      }
      if (append && state.ordersNextAfter) params.after = state.ordersNextAfter;
      const res = await client.getOrders(params);
      if (!checkReadAuth(res)) return false;
      if (res.ok) {
        const rows = res.data.orders || [];
        state.orders = append ? state.orders.concat(rows) : rows;
        state.ordersNextAfter = res.data.next_after || null;
        if (!state.selectedOrderId && state.orders.length) {
          state.selectedOrderId = state.orders[0].id;
        }
        if (!state.fulfillmentOrderId && state.orders.length) {
          state.fulfillmentOrderId = state.orders[0].id;
        }
        markConfirmedRefresh();
        return true;
      }
      setFeedback("error", res.message || res.code);
      return false;
    }

    async function loadOrderDetail(orderId) {
      if (!orderId || !state.context || !state.context.capabilities.view_orders) {
        state.selectedOrder = null;
        return true;
      }
      state.orderDetailLoading = true;
      render();
      const res = await client.getOrder(orderId);
      state.orderDetailLoading = false;
      if (!checkReadAuth(res)) return false;
      if (res.ok) {
        state.selectedOrder = res.data;
        state.selectedOrderId = orderId;
        markConfirmedRefresh();
        return true;
      }
      state.selectedOrder = null;
      if (res.httpStatus !== 404) setFeedback("error", res.message || res.code);
      return false;
    }

    async function loadMappings(channelId) {
      if (!state.context || !state.context.capabilities.view_mappings) return true;
      const cid = channelId || state.mappingChannelId || (state.channels[0] && state.channels[0].id);
      if (!cid) {
        state.mappingData = null;
        return true;
      }
      state.mappingChannelId = cid;
      const res = await client.getMappings(cid, { limit: "25" });
      if (!checkReadAuth(res)) return false;
      if (res.ok) {
        state.mappingData = res.data;
        markConfirmedRefresh();
        return true;
      }
      setFeedback("error", res.message || res.code);
      return false;
    }

    async function loadFulfillment(orderId) {
      if (!state.context || !state.context.capabilities.view_fulfillment) return true;
      const oid = orderId || state.fulfillmentOrderId || state.selectedOrderId || (state.orders[0] && state.orders[0].id);
      if (!oid) {
        state.fulfillmentData = null;
        return true;
      }
      state.fulfillmentOrderId = oid;
      state.fulfillmentLoading = true;
      render();
      if (!state.context.capabilities.view_native_fulfillment) {
        // Warehouse role reads order-level fulfillment progress without commercial fields.
        const res = await client.getOrder(oid);
        state.fulfillmentLoading = false;
        if (!checkReadAuth(res)) return false;
        if (res.ok) {
          state.fulfillmentData = { warehouseOrder: res.data };
          markConfirmedRefresh();
          return true;
        }
        state.fulfillmentData = null;
        return false;
      }
      const [ordRes, fulRes] = await Promise.all([client.getOrder(oid), client.getFulfillment(oid)]);
      state.fulfillmentLoading = false;
      if (!checkReadAuth(ordRes) || !checkReadAuth(fulRes)) return false;
      if (fulRes.ok) {
        state.fulfillmentData = Object.assign({}, fulRes.data, { order: ordRes.ok ? ordRes.data : null });
        const allowedNext = AFTERSALES_TRANSITIONS[fulRes.data.aftersales_state || "none"] || [];
        state.aftersalesState = allowedNext[0] || "";
        markConfirmedRefresh();
        return true;
      }
      state.fulfillmentData = {
        order_id: oid,
        order: ordRes.ok ? ordRes.data : null,
        error: fulRes
      };
      if (fulRes.code === "FULFILLMENT_REFRESH_REQUIRED") {
        setFeedback("info", fulRes.message);
      } else {
        setFeedback("error", fulRes.message || fulRes.code);
      }
      return false;
    }

    async function loadReconciliation({ append = false } = {}) {
      if (!state.context || !state.context.capabilities.view_reconciliation) return true;
      const params = { limit: "50" };
      if (append && state.reconciliationNextAfter) params.after = state.reconciliationNextAfter;
      const res = await client.getReconciliation(params);
      if (!checkReadAuth(res)) return false;
      if (res.ok) {
        const rows = res.data.orders || [];
        state.reconciliationOrders = append ? state.reconciliationOrders.concat(rows) : rows;
        state.reconciliationNextAfter = res.data.next_after || null;
        markConfirmedRefresh();
        return true;
      }
      setFeedback("error", res.message || res.code);
      return false;
    }

    async function loadExceptions() {
      if (!state.context || !state.context.capabilities.view_exceptions) return true;
      const res = await client.getExceptions();
      if (!checkReadAuth(res)) return false;
      if (res.ok) {
        state.exceptionsData = res.data;
        markConfirmedRefresh();
        return true;
      }
      setFeedback("error", res.message || res.code);
      return false;
    }

    async function loadAudit() {
      if (!state.context || !state.context.capabilities.view_audit) return true;
      const res = await client.getAudit(state.auditFilters);
      if (!checkReadAuth(res)) return false;
      if (res.ok) {
        state.auditEvents = res.data.events || [];
        state.auditTotal = Number(res.data.total || 0);
        markConfirmedRefresh();
        return true;
      }
      setFeedback("error", res.message || res.code);
      return false;
    }

    async function refreshActiveTab() {
      if (state.revoked || state.denied || !state.context) return { ok: false, revoked: state.revoked };
      // Re-verify session context on every refresh so live revocations reclaim immediately.
      const ctxRes = await client.getContext();
      if (!checkReadAuth(ctxRes)) return { ok: false, revoked: true };
      if (ctxRes.ok) state.context = ctxRes.data;

      if (state.context.capabilities.view_channels && !state.channels.length) {
        await loadChannels();
        if (state.revoked) return { ok: false, revoked: true };
      }

      if (state.activeTab === "orders") {
        await loadOrders();
        if (!state.revoked && state.selectedOrderId) await loadOrderDetail(state.selectedOrderId);
      } else if (state.activeTab === "channels") {
        await Promise.all([loadChannels(), loadExceptions()]);
      } else if (state.activeTab === "mappings") {
        await loadChannels();
        if (!state.revoked) await loadMappings(state.mappingChannelId);
      } else if (state.activeTab === "fulfillment") {
        if (!state.orders.length) await loadOrders();
        if (!state.revoked) await loadFulfillment(state.fulfillmentOrderId);
      } else if (state.activeTab === "reconciliation") {
        await loadReconciliation();
      } else if (state.activeTab === "exceptions") {
        await loadExceptions();
      } else if (state.activeTab === "audit") {
        await loadAudit();
      }
      // Keep exception badge fresh for staff
      if (!state.revoked && state.context.capabilities.view_exceptions && state.activeTab !== "exceptions" && state.activeTab !== "channels") {
        await loadExceptions();
      }
      render();
      return { ok: !state.revoked };
    }

    function startRealtime() {
      stopRealtime();
      if (!realtimeMod || !state.context || !state.context.realtime || !state.context.realtime.enabled) {
        state.realtimeStatus.connectionState = "snapshot_only";
        return;
      }
      const rt = state.context.realtime;
      const streams = [];
      if (rt.push_allowed && state.context.company_id && Array.isArray(state.context.warehouse_ids)) {
        for (const wh of state.context.warehouse_ids.slice(0, 4)) {
          streams.push({
            key: "stock_ledger|" + JSON.stringify({ company: state.context.company_id, warehouse: wh }),
            metric: "warehouse.movements",
            source: "stock_ledger",
            scope: { company: state.context.company_id, warehouse: wh }
          });
        }
      }
      const rtClient = realtimeMod.createRealtimeClient({
        endpoint: rt.endpoint,
        actionsEndpoint: rt.actions_endpoint,
        getCsrfToken: opts.getCsrfToken,
        fetch: opts.fetch
      });
      rtManager = realtimeMod.createSubscriptionManager({
        client: rtClient,
        streams,
        pollSeconds: rt.poll_seconds || 30,
        staleSeconds: rt.stale_seconds || 60,
        onSnapshotRequired: async () => {
          const result = await refreshActiveTab();
          return result && result.revoked ? { ok: false, revoked: true } : { ok: true };
        },
        onRevoked: code => {
          reclaimOnRevocation(code);
        },
        onStatusChange: st => {
          state.realtimeStatus = Object.assign({}, state.realtimeStatus, st);
          if (!state.destroyed) render();
        }
      });
      rtManager.start();
    }

    async function switchTab(tabId, { orderId, channelId } = {}) {
      const allowedTabs = getVisibleTabs(state.context && state.context.capabilities);
      if (!allowedTabs.some(tb => tb.id === tabId)) {
        tabId = allowedTabs[0] ? allowedTabs[0].id : "orders";
      }
      state.activeTab = tabId;
      state.feedback = null;
      if (orderId) {
        state.selectedOrderId = orderId;
        state.fulfillmentOrderId = orderId;
      }
      if (channelId) {
        state.mappingChannelId = channelId;
      }
      syncUrl();
      render();
      await refreshActiveTab();
    }

    async function handleOrderReview(decision) {
      if (!state.selectedOrder || state.busyAction) return;
      state.busyAction = "review";
      render();
      const res = await client.reviewOrder(state.selectedOrder.id, {
        state: decision,
        expected_version: state.selectedOrder.version
      });
      state.busyAction = null;
      if (isRevocationFailure(res) && res.httpStatus === 401) {
        reclaimOnRevocation(res.code);
        return;
      }
      if (res.ok) {
        setFeedback("ok", t(state.lang, decision === "confirmed" ? "commerce.msg.order_confirmed" : "commerce.msg.order_rejected"));
        await loadOrders();
        if (!state.revoked) await loadOrderDetail(state.selectedOrder.id);
        render();
      } else {
        setFeedback("error", "[" + res.code + "] " + res.message);
      }
    }

    async function handleCreateSalesDraft() {
      if (!state.selectedOrder || state.busyAction) return;
      state.busyAction = "sales-draft";
      render();
      const res = await client.createSalesDraft(state.selectedOrder.id, {
        expected_version: state.selectedOrder.version
      });
      state.busyAction = null;
      if (res.ok) {
        setFeedback("ok", t(state.lang, "commerce.msg.draft_linked") + res.data.sales_order_id);
        await loadOrders();
        if (!state.revoked) await loadOrderDetail(state.selectedOrder.id);
        render();
      } else {
        setFeedback("error", "[" + res.code + "] " + res.message);
      }
    }

    async function handleToggleChannel(channel) {
      if (state.busyAction) return;
      state.busyAction = "pub:" + channel.id;
      render();
      const res = await client.setChannelPublication(channel.id, !channel.enabled);
      state.busyAction = null;
      if (res.ok) {
        setFeedback("ok", t(state.lang, "commerce.msg.channel_updated") + " (" + channel.id + ")");
        await loadChannels();
        render();
      } else {
        setFeedback("error", "[" + res.code + "] " + res.message);
      }
    }

    async function handleSaveMapping(ev) {
      ev.preventDefault();
      if (!state.mappingDraft || state.busyAction) return;
      const d = state.mappingDraft;
      const sku = String(d.sku || "").trim();
      if (!sku) {
        setFeedback("error", "SKU 不能为空。");
        return;
      }
      state.busyAction = "save-mapping";
      render();
      const payload = {
        create: state.mappingFormMode === "create",
        item_id: String(d.item_id || "").trim(),
        variant_id: String(d.variant_id || "").trim() || null,
        sales_uom: String(d.sales_uom || "").trim(),
        stock_uom: String(d.stock_uom || "").trim(),
        units_per_pack: String(d.units_per_pack || "").trim(),
        minimum_quantity: String(d.minimum_quantity || "").trim(),
        enabled: Boolean(d.enabled)
      };
      const res = await client.saveMapping(state.mappingChannelId, sku, payload);
      state.busyAction = null;
      if (res.ok) {
        state.mappingFormMode = null;
        state.mappingDraft = null;
        setFeedback("ok", t(state.lang, "commerce.msg.mapping_saved") + " (" + sku + ")");
        await loadMappings(state.mappingChannelId);
        render();
      } else {
        setFeedback("error", "[" + res.code + "] " + res.message);
      }
    }

    async function handleRefreshFulfillment() {
      const order = state.fulfillmentData && state.fulfillmentData.order;
      const version = (state.fulfillmentData && state.fulfillmentData.version) || (order && order.version);
      if (!state.fulfillmentOrderId || !version || state.busyAction) return;
      state.busyAction = "refresh-fulfillment";
      render();
      const res = await client.refreshFulfillment(state.fulfillmentOrderId, { expected_version: version });
      state.busyAction = null;
      if (res.ok) {
        setFeedback("ok", t(state.lang, "commerce.msg.fulfillment_refreshed") + " (v" + res.data.version + ")");
        await loadFulfillment(state.fulfillmentOrderId);
        render();
      } else {
        setFeedback("error", "[" + res.code + "] " + res.message);
      }
    }

    async function handleAftersalesSubmit(ev) {
      ev.preventDefault();
      if (!state.fulfillmentData || !state.aftersalesState || state.busyAction) return;
      state.busyAction = "aftersales";
      render();
      const res = await client.reviewAftersales(state.fulfillmentOrderId, {
        expected_version: state.fulfillmentData.version,
        state: state.aftersalesState,
        reason_code: String(state.aftersalesReason || "").trim()
      });
      state.busyAction = null;
      if (res.ok) {
        setFeedback("ok", t(state.lang, "commerce.msg.aftersales_saved") + " (" + res.data.next_state + ")");
        await loadFulfillment(state.fulfillmentOrderId);
        render();
      } else {
        setFeedback("error", "[" + res.code + "] " + res.message);
      }
    }

    async function handleRetryException(exc) {
      if (state.busyAction) return;
      state.busyAction = "retry:" + exc.id;
      render();
      let payload;
      if (exc.retry_action === "sync_cursor") {
        payload = {
          kind: "sync_cursor",
          channel_id: exc.channel_id,
          warehouse_id: exc.warehouse_id,
          stream: exc.stream
        };
      } else if (exc.retry_action === "fulfillment_refresh") {
        payload = {
          kind: "fulfillment_refresh",
          order_id: exc.order_id,
          expected_version: exc.order_version
        };
      } else {
        state.busyAction = null;
        return;
      }
      const res = await client.retryException(payload);
      state.busyAction = null;
      if (res.ok) {
        setFeedback("ok", t(state.lang, "commerce.msg.retry_ok") + " (" + exc.code + ")");
        await loadExceptions();
        render();
      } else {
        setFeedback("error", "[" + res.code + "] " + res.message);
      }
    }

    function openNativeDoc(doctype, name) {
      const returnPath = "/desk/hardware-workbench?view=commerce&tab=" + encodeURIComponent(state.activeTab)
        + (state.selectedOrderId ? "&order=" + encodeURIComponent(state.selectedOrderId) : "");
      onNavigateDoc(doctype, name, returnPath);
    }

    function renderRealtimeBar() {
      const st = state.realtimeStatus;
      const barClass = [
        "hwc-realtime-bar",
        st.connectionState === "degraded_polling" ? "is-degraded" : "",
        st.freshnessState === "delayed" ? "is-delayed" : "",
        st.connectionState === "revoked" ? "is-revoked" : ""
      ].filter(Boolean).join(" ");

      const connLabel = t(state.lang, "commerce.rt." + (st.connectionState || "snapshot_only"), st.connectionState);
      const freshLabel = t(state.lang, "commerce.rt." + (st.freshnessState || "fresh"), st.freshnessState)
        + (st.freshnessState === "delayed" && st.staleElapsedSeconds ? " (" + st.staleElapsedSeconds + "s)" : "");

      return el("div", {
        className: barClass,
        dataset: {
          testid: "commerce-realtime-bar",
          connectionState: st.connectionState || "snapshot_only",
          freshnessState: st.freshnessState || "fresh"
        }
      },
      el("div", { className: "hwc-realtime-meta" },
        el("span", null, el("span", { className: "hwc-status-dot" }), el("strong", { textContent: connLabel })),
        el("span", { className: "hwc-badge hwc-badge-info", textContent: freshLabel }),
        el("span", { textContent: t(state.lang, "commerce.rt.last_confirmed") + ": " + formatTime(st.lastConfirmedAt) })
      ),
      el("div", { className: "hwc-realtime-meta" },
        el("button", {
          type: "button",
          className: "hwc-btn hwc-btn-sm",
          dataset: { action: "manual-refresh" },
          onClick: () => refreshActiveTab(),
          textContent: t(state.lang, "commerce.refresh")
        })
      ));
    }

    function renderOrdersView() {
      const L = state.lang;
      const caps = state.context.capabilities;
      const isStaff = state.context.role === "staff";
      const wrap = el("div", { dataset: { commerceView: "orders" } });

      // KPI strip
      const pendingCount = state.orders.filter(o => o.order_state === "pending_review").length;
      const confirmedCount = state.orders.filter(o => o.order_state === "confirmed").length;
      const linkedCount = state.orders.filter(o => Boolean(o.sales_order_id)).length;
      const issueOrdersCount = state.orders.filter(o => Number(o.issue_count || 0) > 0).length;

      const kpis = [
        { label: t(L, "commerce.kpi.total_orders"), val: String(state.orders.length) },
        { label: t(L, "commerce.kpi.pending_review"), val: String(pendingCount) },
        { label: t(L, "commerce.kpi.confirmed"), val: String(confirmedCount) }
      ];
      if (isStaff) {
        kpis.push({ label: t(L, "commerce.kpi.linked_drafts"), val: String(linkedCount) });
        kpis.push({ label: t(L, "commerce.kpi.with_issues"), val: String(issueOrdersCount) });
      }
      wrap.appendChild(el("div", { className: "hwc-kpi-grid" },
        ...kpis.map(k => el("div", { className: "hwc-kpi-card" },
          el("div", { className: "hwc-kpi-label", textContent: k.label }),
          el("div", { className: "hwc-kpi-value", textContent: k.val })
        ))
      ));

      // Filter form
      const filterForm = el("form", {
        className: "hwc-filters",
        dataset: { testid: "orders-filter-form" },
        onSubmit: async ev => {
          ev.preventDefault();
          await loadOrders();
          if (!state.revoked) {
            if (state.orders.length && !state.orders.some(o => o.id === state.selectedOrderId)) {
              state.selectedOrderId = state.orders[0].id;
            }
            if (state.selectedOrderId && state.orders.some(o => o.id === state.selectedOrderId)) {
              await loadOrderDetail(state.selectedOrderId);
            } else {
              state.selectedOrder = null;
            }
            render();
          }
        }
      });

      const addSelect = (name, labelKey, optionsList) => {
        const sel = el("select", {
          name,
          value: state.orderFilters[name] || "",
          onChange: ev => { state.orderFilters[name] = ev.target.value; }
        }, ...optionsList.map(([val, lbl]) => el("option", {
          value: val,
          selected: (state.orderFilters[name] || "") === val,
          textContent: lbl
        })));
        filterForm.appendChild(el("div", { className: "hwc-field" },
          el("label", { textContent: t(L, labelKey) }),
          sel
        ));
      };

      if (isStaff) {
        addSelect("channel_id", "commerce.filter.channel", [
          ["", t(L, "commerce.filter.all")],
          ...state.channels.map(c => [c.id, c.label + " (" + c.id + ")"])
        ]);
      }
      addSelect("order_state", "commerce.filter.order_state", [
        ["", t(L, "commerce.filter.all")],
        ["pending_review", t(L, "commerce.state.pending_review")],
        ["confirmed", t(L, "commerce.state.confirmed")],
        ["rejected", t(L, "commerce.state.rejected")],
        ["cancelled", t(L, "commerce.state.cancelled")]
      ]);
      addSelect("fulfillment_state", "commerce.filter.fulfillment_state", [
        ["", t(L, "commerce.filter.all")],
        ["unfulfilled", t(L, "commerce.state.unfulfilled")],
        ["partially_shipped", t(L, "commerce.state.partially_shipped")],
        ["shipped", t(L, "commerce.state.shipped")],
        ["cancelled", t(L, "commerce.state.cancelled")]
      ]);
      if (isStaff) {
        addSelect("aftersales_state", "commerce.filter.aftersales_state", [
          ["", t(L, "commerce.filter.all")],
          ["none", t(L, "commerce.state.none")],
          ["requested", t(L, "commerce.state.requested")],
          ["approved", t(L, "commerce.state.approved")],
          ["rejected", t(L, "commerce.state.rejected")],
          ["closed", t(L, "commerce.state.closed")]
        ]);
      }
      addSelect("warehouse_id", "commerce.filter.warehouse", [
        ["", t(L, "commerce.filter.all")],
        ...(state.context.warehouse_ids || []).map(w => [w, w])
      ]);
      if (isStaff) {
        addSelect("has_issues", "commerce.filter.has_issues", [
          ["", t(L, "commerce.filter.all")],
          ["1", t(L, "commerce.filter.issues_only")],
          ["0", t(L, "commerce.filter.issues_none")]
        ]);
      }

      filterForm.appendChild(el("div", { className: "hwc-field" },
        el("label", { textContent: t(L, "commerce.filter.search") }),
        el("input", {
          type: "text",
          name: "search",
          value: state.orderFilters.search || "",
          placeholder: t(L, "commerce.filter.search_placeholder"),
          onInput: ev => { state.orderFilters.search = ev.target.value; }
        })
      ));

      filterForm.appendChild(el("div", { className: "hwc-filter-actions" },
        el("button", {
          type: "submit",
          className: "hwc-btn hwc-btn-primary",
          dataset: { action: "apply-order-filters" },
          textContent: t(L, "commerce.filter.apply")
        }),
        el("button", {
          type: "button",
          className: "hwc-btn",
          dataset: { action: "reset-order-filters" },
          onClick: async () => {
            state.orderFilters = {
              channel_id: "", order_state: "", fulfillment_state: "",
              aftersales_state: "", warehouse_id: "", has_issues: "", search: ""
            };
            await loadOrders();
            if (!state.revoked && state.orders.length) await loadOrderDetail(state.orders[0].id);
            render();
          },
          textContent: t(L, "commerce.filter.reset")
        })
      ));
      wrap.appendChild(filterForm);

      // Orders Table
      const listSection = el("section", { className: "hwc-section" },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.orders.list_title") + " (" + state.orders.length + ")" })
        )
      );

      if (!state.orders.length) {
        listSection.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.empty") }));
      } else {
        const headers = isStaff
          ? [
              t(L, "commerce.col.order_id"), t(L, "commerce.col.channel"), t(L, "commerce.col.ext_no"),
              t(L, "commerce.col.customer"), t(L, "commerce.col.warehouse"), t(L, "commerce.col.amount"),
              t(L, "commerce.col.order_state"), t(L, "commerce.col.payment_state"),
              t(L, "commerce.col.fulfillment_state"), t(L, "commerce.col.aftersales_state"),
              t(L, "commerce.col.native_draft"), t(L, "commerce.col.issues"), t(L, "commerce.col.actions")
            ]
          : [
              t(L, "commerce.col.order_id"), t(L, "commerce.col.channel"), t(L, "commerce.col.warehouse"),
              t(L, "commerce.col.order_state"), t(L, "commerce.col.fulfillment_state"),
              t(L, "commerce.col.updated_at"), t(L, "commerce.col.actions")
            ];

        const tbody = el("tbody");
        for (const row of state.orders) {
          const selected = row.id === state.selectedOrderId;
          const tr = el("tr", { className: selected ? "is-selected" : "", dataset: { orderId: row.id } });
          tr.appendChild(el("td", { className: "hwc-mono" },
            el("button", {
              type: "button",
              className: "hwc-link hwc-mono",
              dataset: { action: "select-order", orderId: row.id },
              onClick: async () => {
                state.selectedOrderId = row.id;
                syncUrl();
                await loadOrderDetail(row.id);
                render();
              },
              textContent: row.id
            })
          ));
          tr.appendChild(el("td", { textContent: row.channel_id }));
          if (isStaff) {
            tr.appendChild(el("td", { className: "hwc-mono", textContent: row.external_order_no + " (r" + row.source_revision + ")" }));
            tr.appendChild(el("td", { className: "hwc-wrap", textContent: row.customer_id }));
            tr.appendChild(el("td", { className: "hwc-wrap", textContent: row.warehouse_id }));
            tr.appendChild(el("td", { className: "hwc-mono", textContent: row.currency + " " + row.total_amount }));
            tr.appendChild(el("td", null, stateBadge(L, row.order_state)));
            tr.appendChild(el("td", null, stateBadge(L, row.payment_state)));
            tr.appendChild(el("td", null, stateBadge(L, row.fulfillment_state)));
            tr.appendChild(el("td", null, stateBadge(L, row.aftersales_state)));
            const draftCell = el("td", { className: "hwc-mono" });
            if (row.sales_order_id) {
              draftCell.appendChild(el("a", {
                href: "/desk/sales-order/" + encodeURIComponent(row.sales_order_id),
                className: "hwc-link hwc-mono",
                dataset: { testid: "row-native-draft-link", orderId: row.id, salesOrderId: row.sales_order_id },
                onClick: ev => { ev.preventDefault(); openNativeDoc("Sales Order", row.sales_order_id); },
                textContent: row.sales_order_id.slice(0, 18) + "…"
              }));
            } else {
              draftCell.appendChild(el("span", { className: "hwc-badge hwc-badge-muted", textContent: t(L, "commerce.orders.draft_not_linked") }));
            }
            tr.appendChild(draftCell);
            tr.appendChild(el("td", null,
              Number(row.issue_count || 0) > 0
                ? el("span", { className: "hwc-badge hwc-badge-danger", textContent: String(row.issue_count) })
                : el("span", { className: "hwc-badge hwc-badge-ok", textContent: "0" })
            ));
          } else {
            tr.appendChild(el("td", { className: "hwc-wrap", textContent: row.warehouse_id }));
            tr.appendChild(el("td", null, stateBadge(L, row.order_state)));
            tr.appendChild(el("td", null, stateBadge(L, row.fulfillment_state)));
            tr.appendChild(el("td", { className: "hwc-mono", textContent: formatTime(row.updated_at) }));
          }
          tr.appendChild(el("td", null,
            el("button", {
              type: "button",
              className: "hwc-btn hwc-btn-sm",
              onClick: async () => {
                state.selectedOrderId = row.id;
                syncUrl();
                await loadOrderDetail(row.id);
                render();
              },
              textContent: L === "en" ? "Detail" : "详情"
            })
          ));
          tbody.appendChild(tr);
        }

        listSection.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table", dataset: { testid: "orders-table" } },
            el("thead", null, el("tr", null, ...headers.map(h => el("th", { textContent: h })))),
            tbody
          )
        ));
        if (state.ordersNextAfter) {
          listSection.appendChild(el("div", { className: "hwc-actions-row", style: "margin-top:10px" },
            el("button", {
              type: "button",
              className: "hwc-btn",
              onClick: async () => { await loadOrders({ append: true }); render(); },
              textContent: t(L, "commerce.orders.load_more")
            })
          ));
        }
      }
      wrap.appendChild(listSection);

      // Order Detail Section
      const detailSection = el("section", { className: "hwc-section", dataset: { testid: "order-detail" } },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.orders.detail_title") })
        )
      );
      if (state.orderDetailLoading) {
        detailSection.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.loading") }));
      } else if (!state.selectedOrder) {
        detailSection.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.orders.select_hint") }));
      } else {
        const ord = state.selectedOrder;
        const hasIssues = (Array.isArray(ord.issues) && ord.issues.length > 0)
          || (Array.isArray(ord.intake_conflicts) && ord.intake_conflicts.length > 0);

        const kvs = [
          [t(L, "commerce.col.order_id"), ord.id + " (v" + ord.version + ")"],
          [t(L, "commerce.col.channel"), ord.channel_id],
          [t(L, "commerce.col.warehouse"), ord.warehouse_id],
          [t(L, "commerce.col.order_state"), stateBadge(L, ord.order_state)],
          [t(L, "commerce.col.fulfillment_state"), stateBadge(L, ord.fulfillment_state)]
        ];
        if (isStaff) {
          kvs.splice(2, 0, [t(L, "commerce.col.ext_no"), ord.external_order_no + " / rev " + ord.source_revision]);
          kvs.push([t(L, "commerce.col.customer"), ord.customer_id]);
          kvs.push([t(L, "commerce.col.amount"), ord.currency + " " + ord.total_amount]);
          kvs.push([t(L, "commerce.col.payment_state"), stateBadge(L, ord.payment_state)]);
          kvs.push([t(L, "commerce.col.aftersales_state"), stateBadge(L, ord.aftersales_state)]);
          if (ord.source_reference) kvs.push([L === "en" ? "Source Ref" : "来源引用", ord.source_reference]);
          if (ord.shipping_address) {
            const a = ord.shipping_address;
            kvs.push([L === "en" ? "Shipping Address" : "收货信息（合成）",
              [a.recipient, a.country_code, a.city, a.address_line].filter(Boolean).join(" / ")]);
          }
          if (ord.sales_order_id) {
            kvs.push([t(L, "commerce.col.native_draft"), el("a", {
              href: "/desk/sales-order/" + encodeURIComponent(ord.sales_order_id),
              className: "hwc-link hwc-mono",
              dataset: { testid: "native-draft-link", salesOrderId: ord.sales_order_id },
              onClick: ev => { ev.preventDefault(); openNativeDoc("Sales Order", ord.sales_order_id); },
              textContent: ord.sales_order_id
            })]);
          }
        }
        kvs.push([t(L, "commerce.col.updated_at"), formatTime(ord.updated_at)]);

        detailSection.appendChild(el("div", { className: "hwc-detail-grid" },
          ...kvs.map(([k, v]) => el("div", { className: "hwc-detail-kv" },
            el("span", { textContent: k }),
            typeof v === "string" ? el("strong", { textContent: v }) : v
          ))
        ));

        if (hasIssues) {
          detailSection.appendChild(el("div", { className: "hwc-feedback hwc-feedback-error" },
            el("span", { textContent: t(L, "commerce.orders.issues_banner") }),
            el("span", {
              className: "hwc-mono",
              textContent: [
                ...(ord.issues || []).map(i => (typeof i === "object" ? i.code : String(i))),
                ...(ord.intake_conflicts || []).map(c => c.code)
              ].join(", ")
            })
          ));
        }

        // Action Buttons
        const actions = el("div", { className: "hwc-actions-row" });
        if (isStaff && ord.order_state === "pending_review") {
          actions.appendChild(el("button", {
            type: "button",
            className: "hwc-btn hwc-btn-primary",
            disabled: !caps.review_orders || hasIssues || Boolean(state.busyAction),
            dataset: { action: "confirm-order" },
            onClick: () => handleOrderReview("confirmed"),
            textContent: t(L, "commerce.orders.confirm")
          }));
          actions.appendChild(el("button", {
            type: "button",
            className: "hwc-btn hwc-btn-danger",
            disabled: !caps.review_orders || Boolean(state.busyAction),
            dataset: { action: "reject-order" },
            onClick: () => handleOrderReview("rejected"),
            textContent: t(L, "commerce.orders.reject")
          }));
        }
        if (isStaff && ord.order_state === "confirmed") {
          if (ord.sales_order_id) {
            actions.appendChild(el("a", {
              href: "/desk/sales-order/" + encodeURIComponent(ord.sales_order_id),
              className: "hwc-btn hwc-btn-primary",
              dataset: { testid: "open-native-draft-btn", salesOrderId: ord.sales_order_id },
              onClick: ev => { ev.preventDefault(); openNativeDoc("Sales Order", ord.sales_order_id); },
              textContent: t(L, "commerce.orders.open_draft")
            }));
          } else {
            actions.appendChild(el("button", {
              type: "button",
              className: "hwc-btn hwc-btn-primary",
              disabled: !caps.create_sales_draft || hasIssues || Boolean(state.busyAction),
              dataset: { action: "create-sales-draft" },
              onClick: handleCreateSalesDraft,
              textContent: t(L, "commerce.orders.create_draft")
            }));
          }
        }
        actions.appendChild(el("button", {
          type: "button",
          className: "hwc-btn",
          dataset: { action: "open-order-fulfillment" },
          onClick: () => switchTab("fulfillment", { orderId: ord.id }),
          textContent: t(L, "commerce.orders.open_fulfillment")
        }));
        detailSection.appendChild(actions);

        // Order lines table
        const lineHeaders = isStaff
          ? ["#", t(L, "commerce.col.sku"), t(L, "commerce.col.item"), L === "en" ? "Label" : "商品描述",
             L === "en" ? "Qty" : "数量", t(L, "commerce.col.uom"), t(L, "commerce.col.pack"),
             L === "en" ? "Unit Price" : "单价", L === "en" ? "Line Amount" : "行金额"]
          : ["#", t(L, "commerce.col.sku"), t(L, "commerce.col.item"), L === "en" ? "Label" : "商品描述",
             L === "en" ? "Qty" : "数量", t(L, "commerce.col.uom"), t(L, "commerce.col.pack")];

        const lBody = el("tbody");
        for (const line of ord.lines || []) {
          const cells = [
            el("td", { textContent: String(line.line_number) }),
            el("td", { className: "hwc-mono", textContent: line.sku }),
            el("td", { className: "hwc-mono", textContent: line.variant_id || line.item_id || "—" }),
            el("td", { className: "hwc-wrap", textContent: line.label }),
            el("td", { className: "hwc-mono", textContent: line.quantity }),
            el("td", { textContent: (line.sales_uom || "—") + " / " + (line.stock_uom || "—") }),
            el("td", { className: "hwc-mono", textContent: line.units_per_pack || "—" })
          ];
          if (isStaff) {
            cells.push(el("td", { className: "hwc-mono", textContent: line.unit_price }));
            cells.push(el("td", { className: "hwc-mono", textContent: line.line_amount }));
          }
          lBody.appendChild(el("tr", null, ...cells));
        }
        detailSection.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table", dataset: { testid: "order-lines-table" } },
            el("thead", null, el("tr", null, ...lineHeaders.map(h => el("th", { textContent: h })))),
            lBody
          )
        ));
      }
      wrap.appendChild(detailSection);
      return wrap;
    }

    function renderChannelsView() {
      const L = state.lang;
      const manageable = new Set(state.context.manageable_channel_ids || []);
      const cursors = (state.exceptionsData && state.exceptionsData.sync_cursors) || [];
      const section = el("section", { className: "hwc-section", dataset: { commerceView: "channels" } },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.channels.title") })
        )
      );

      if (!state.channels.length) {
        section.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.empty") }));
        return section;
      }

      const cards = el("div", { className: "hwc-channel-cards", dataset: { testid: "channels-grid" } });
      for (const ch of state.channels) {
        const chCursors = cursors.filter(c => c.channel_id === ch.id);
        const canEdit = manageable.has(ch.id);
        cards.appendChild(el("div", { className: "hwc-channel-card", dataset: { channelId: ch.id } },
          el("div", { className: "hwc-section-head", style: "margin-bottom:4px" },
            el("strong", { textContent: ch.label }),
            stateBadge(L, ch.enabled ? "enabled" : "disabled")
          ),
          el("div", { className: "hwc-mono", style: "color:#64748b", textContent: ch.id + " · " + t(L, "commerce.kind." + ch.kind, ch.kind) }),
          el("div", { style: "font-size:12px", textContent: (L === "en" ? "Company: " : "公司：") + ch.company_id }),
          el("div", { style: "font-size:12px", textContent: (L === "en" ? "Warehouses: " : "授权仓库：") + (ch.warehouse_ids || []).join(", ") }),
          chCursors.length
            ? el("div", { style: "font-size:12px" },
                el("span", { textContent: (L === "en" ? "Sync Cursors: " : "同步游标：") }),
                ...chCursors.map(cur => el("span", { style: "margin-right:6px" }, stateBadge(L, cur.status)))
              )
            : null,
          el("div", { className: "hwc-actions-row", style: "margin:4px 0 0" },
            el("button", {
              type: "button",
              className: ch.enabled ? "hwc-btn hwc-btn-danger hwc-btn-sm" : "hwc-btn hwc-btn-primary hwc-btn-sm",
              disabled: !canEdit || Boolean(state.busyAction),
              dataset: { action: "toggle-channel", channelId: ch.id },
              onClick: () => handleToggleChannel(ch),
              textContent: t(L, ch.enabled ? "commerce.channels.disable" : "commerce.channels.enable")
            }),
            el("button", {
              type: "button",
              className: "hwc-btn hwc-btn-sm",
              dataset: { action: "open-channel-mappings", channelId: ch.id },
              onClick: () => switchTab("mappings", { channelId: ch.id }),
              textContent: t(L, "commerce.channels.view_mappings")
            })
          )
        ));
      }
      section.appendChild(cards);
      return section;
    }

    function renderMappingsView() {
      const L = state.lang;
      const manageable = new Set(state.context.manageable_channel_ids || []);
      const canEdit = manageable.has(state.mappingChannelId);
      const wrap = el("div", { dataset: { commerceView: "mappings" } });

      // Selector & Policy Bar
      const topSec = el("section", { className: "hwc-section" },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.mappings.title") }),
          el("div", { className: "hwc-actions-row", style: "margin:0" },
            el("select", {
              dataset: { testid: "mapping-channel-select" },
              onChange: async ev => {
                state.mappingChannelId = ev.target.value;
                state.mappingFormMode = null;
                state.mappingDraft = null;
                await loadMappings(state.mappingChannelId);
                render();
              }
            }, ...state.channels.map(c => el("option", {
              value: c.id,
              selected: c.id === state.mappingChannelId,
              textContent: c.label + " (" + c.id + ")"
            }))),
            el("button", {
              type: "button",
              className: "hwc-btn hwc-btn-primary hwc-btn-sm",
              disabled: !canEdit || Boolean(state.busyAction),
              dataset: { action: "new-mapping" },
              onClick: () => {
                state.mappingFormMode = "create";
                state.mappingDraft = {
                  sku: "", item_id: "P0-CO-SCREW", variant_id: "",
                  sales_uom: "Piece", stock_uom: "Piece",
                  units_per_pack: "1", minimum_quantity: "1", enabled: true
                };
                render();
              },
              textContent: t(L, "commerce.mappings.new")
            })
          )
        )
      );

      if (state.mappingData && state.mappingData.policy) {
        const p = state.mappingData.policy;
        topSec.appendChild(el("div", { className: "hwc-detail-grid" },
          el("div", { className: "hwc-detail-kv" },
            el("span", { textContent: t(L, "commerce.mappings.policy") }),
            el("strong", { textContent: p.price_list + " (" + p.currency + ")" })
          ),
          el("div", { className: "hwc-detail-kv" },
            el("span", { textContent: L === "en" ? "Buffer Stock" : "安全缓冲库存" }),
            el("strong", { textContent: String(p.buffer_stock_qty) })
          ),
          el("div", { className: "hwc-detail-kv" },
            el("span", { textContent: L === "en" ? "Channel Publication" : "渠道发布状态" }),
            stateBadge(L, state.mappingData.enabled ? "enabled" : "disabled")
          )
        ));
      }

      if (state.mappingFormMode && state.mappingDraft) {
        const d = state.mappingDraft;
        const form = el("form", {
          className: "hwc-section",
          style: "background:#f8fafc",
          dataset: { testid: "mapping-form" },
          onSubmit: handleSaveMapping
        },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: state.mappingFormMode === "create" ? t(L, "commerce.mappings.new") : t(L, "commerce.mappings.edit") + ": " + d.sku })
        ),
        el("div", { className: "hwc-form-grid" },
          el("div", { className: "hwc-field" },
            el("label", { textContent: t(L, "commerce.col.sku") }),
            el("input", {
              name: "sku", value: d.sku, disabled: state.mappingFormMode === "edit",
              onInput: ev => { d.sku = ev.target.value; }
            })
          ),
          el("div", { className: "hwc-field" },
            el("label", { textContent: t(L, "commerce.col.item") }),
            el("input", { name: "item_id", value: d.item_id, onInput: ev => { d.item_id = ev.target.value; } })
          ),
          el("div", { className: "hwc-field" },
            el("label", { textContent: L === "en" ? "Variant ID (optional)" : "变体编码（可选）" }),
            el("input", { name: "variant_id", value: d.variant_id || "", onInput: ev => { d.variant_id = ev.target.value; } })
          ),
          el("div", { className: "hwc-field" },
            el("label", { textContent: L === "en" ? "Sales UOM" : "销售单位" }),
            el("input", { name: "sales_uom", value: d.sales_uom, onInput: ev => { d.sales_uom = ev.target.value; } })
          ),
          el("div", { className: "hwc-field" },
            el("label", { textContent: L === "en" ? "Stock UOM" : "库存单位" }),
            el("input", { name: "stock_uom", value: d.stock_uom, onInput: ev => { d.stock_uom = ev.target.value; } })
          ),
          el("div", { className: "hwc-field" },
            el("label", { textContent: t(L, "commerce.col.pack") }),
            el("input", { name: "units_per_pack", value: d.units_per_pack, onInput: ev => { d.units_per_pack = ev.target.value; } })
          ),
          el("div", { className: "hwc-field" },
            el("label", { textContent: t(L, "commerce.col.min_qty") }),
            el("input", { name: "minimum_quantity", value: d.minimum_quantity, onInput: ev => { d.minimum_quantity = ev.target.value; } })
          ),
          el("div", { className: "hwc-field" },
            el("label", { textContent: t(L, "commerce.col.status") }),
            el("select", {
              name: "enabled",
              onChange: ev => { d.enabled = ev.target.value === "1"; }
            },
            el("option", { value: "1", selected: Boolean(d.enabled), textContent: t(L, "commerce.state.enabled") }),
            el("option", { value: "0", selected: !d.enabled, textContent: t(L, "commerce.state.disabled") })
            )
          )
        ),
        el("div", { className: "hwc-actions-row", style: "margin:0" },
          el("button", {
            type: "submit",
            className: "hwc-btn hwc-btn-primary",
            disabled: Boolean(state.busyAction),
            dataset: { action: "save-mapping" },
            textContent: t(L, "commerce.mappings.save")
          }),
          el("button", {
            type: "button",
            className: "hwc-btn",
            onClick: () => { state.mappingFormMode = null; state.mappingDraft = null; render(); },
            textContent: t(L, "commerce.mappings.cancel_edit")
          })
        ));
        topSec.appendChild(form);
      }

      const rows = (state.mappingData && state.mappingData.mappings) || [];
      if (!rows.length) {
        topSec.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.empty") }));
      } else {
        const tbody = el("tbody");
        for (const m of rows) {
          tbody.appendChild(el("tr", { dataset: { sku: m.sku } },
            el("td", { className: "hwc-mono", textContent: m.sku }),
            el("td", { className: "hwc-mono", textContent: m.variant_id ? m.item_id + " / " + m.variant_id : m.item_id }),
            el("td", { textContent: m.sales_uom + " / " + m.stock_uom }),
            el("td", { className: "hwc-mono", textContent: String(m.units_per_pack) }),
            el("td", { className: "hwc-mono", textContent: String(m.minimum_quantity) }),
            el("td", null, stateBadge(L, m.enabled ? "enabled" : "disabled")),
            el("td", { className: "hwc-mono", textContent: m.updated_by + " · " + formatTime(m.updated_at) }),
            el("td", null,
              el("button", {
                type: "button",
                className: "hwc-btn hwc-btn-sm",
                disabled: !canEdit || Boolean(state.busyAction),
                dataset: { action: "edit-mapping", sku: m.sku },
                onClick: () => {
                  state.mappingFormMode = "edit";
                  state.mappingDraft = {
                    sku: m.sku,
                    item_id: m.item_id,
                    variant_id: m.variant_id || "",
                    sales_uom: m.sales_uom,
                    stock_uom: m.stock_uom,
                    units_per_pack: String(m.units_per_pack),
                    minimum_quantity: String(m.minimum_quantity),
                    enabled: Boolean(m.enabled)
                  };
                  render();
                },
                textContent: t(L, "commerce.mappings.edit")
              })
            )
          ));
        }
        topSec.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table", dataset: { testid: "mappings-table" } },
            el("thead", null, el("tr", null,
              el("th", { textContent: t(L, "commerce.col.sku") }),
              el("th", { textContent: t(L, "commerce.col.item") }),
              el("th", { textContent: t(L, "commerce.col.uom") }),
              el("th", { textContent: t(L, "commerce.col.pack") }),
              el("th", { textContent: t(L, "commerce.col.min_qty") }),
              el("th", { textContent: t(L, "commerce.col.status") }),
              el("th", { textContent: t(L, "commerce.col.updated_at") }),
              el("th", { textContent: t(L, "commerce.col.actions") })
            )),
            tbody
          )
        ));
      }
      wrap.appendChild(topSec);
      return wrap;
    }

    function renderFulfillmentView() {
      const L = state.lang;
      const caps = state.context.capabilities;
      const wrap = el("div", { dataset: { commerceView: "fulfillment" } });
      const selectOptions = state.orders.slice();
      if (state.fulfillmentOrderId && !selectOptions.some(o => o.id === state.fulfillmentOrderId)) {
        selectOptions.unshift({
          id: state.fulfillmentOrderId,
          external_order_no: state.fulfillmentData && state.fulfillmentData.order
            ? state.fulfillmentData.order.external_order_no : ""
        });
      }

      const headSec = el("section", { className: "hwc-section" },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.fulfillment.title") }),
          el("div", { className: "hwc-actions-row", style: "margin:0" },
            el("select", {
              dataset: { testid: "fulfillment-order-select" },
              onChange: async ev => {
                state.fulfillmentOrderId = ev.target.value;
                state.selectedOrderId = ev.target.value;
                syncUrl();
                await loadFulfillment(state.fulfillmentOrderId);
                render();
              }
            }, ...selectOptions.map(o => el("option", {
              value: o.id,
              selected: o.id === state.fulfillmentOrderId,
              textContent: o.external_order_no ? o.id + " (" + o.external_order_no + ")" : o.id
            }))),
            caps.view_native_fulfillment
              ? el("button", {
                  type: "button",
                  className: "hwc-btn hwc-btn-primary hwc-btn-sm",
                  disabled: !caps.refresh_fulfillment || Boolean(state.busyAction) || !state.fulfillmentOrderId,
                  dataset: { action: "refresh-fulfillment" },
                  onClick: handleRefreshFulfillment,
                  textContent: t(L, "commerce.fulfillment.refresh_btn")
                })
              : null
          )
        )
      );

      if (state.fulfillmentLoading) {
        headSec.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.loading") }));
        wrap.appendChild(headSec);
        return wrap;
      }

      if (!caps.view_native_fulfillment) {
        const whOrd = state.fulfillmentData && state.fulfillmentData.warehouseOrder;
        if (!whOrd) {
          headSec.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.empty") }));
        } else {
          headSec.appendChild(el("div", { className: "hwc-detail-grid" },
            el("div", { className: "hwc-detail-kv" }, el("span", { textContent: t(L, "commerce.col.order_id") }), el("strong", { textContent: whOrd.id })),
            el("div", { className: "hwc-detail-kv" }, el("span", { textContent: t(L, "commerce.col.warehouse") }), el("strong", { textContent: whOrd.warehouse_id })),
            el("div", { className: "hwc-detail-kv" }, el("span", { textContent: t(L, "commerce.col.order_state") }), stateBadge(L, whOrd.order_state)),
            el("div", { className: "hwc-detail-kv" }, el("span", { textContent: t(L, "commerce.col.fulfillment_state") }), stateBadge(L, whOrd.fulfillment_state))
          ));
          const tbody = el("tbody");
          for (const ln of whOrd.lines || []) {
            tbody.appendChild(el("tr", null,
              el("td", { textContent: String(ln.line_number) }),
              el("td", { className: "hwc-mono", textContent: ln.sku }),
              el("td", { className: "hwc-mono", textContent: ln.variant_id || ln.item_id || "—" }),
              el("td", { className: "hwc-wrap", textContent: ln.label }),
              el("td", { className: "hwc-mono", textContent: ln.quantity + " " + ln.sales_uom }),
              el("td", { className: "hwc-mono", textContent: (ln.units_per_pack || "—") + " " + (ln.stock_uom || "") })
            ));
          }
          headSec.appendChild(el("div", { className: "hwc-table-wrap" },
            el("table", { className: "hwc-table", dataset: { testid: "warehouse-fulfillment-table" } },
              el("thead", null, el("tr", null,
                el("th", { textContent: "#" }), el("th", { textContent: t(L, "commerce.col.sku") }),
                el("th", { textContent: t(L, "commerce.col.item") }), el("th", { textContent: L === "en" ? "Label" : "商品描述" }),
                el("th", { textContent: L === "en" ? "Order Qty" : "订购数" }), el("th", { textContent: t(L, "commerce.col.pack") })
              )),
              tbody
            )
          ));
        }
        wrap.appendChild(headSec);
        return wrap;
      }

      const fd = state.fulfillmentData;
      const snap = fd && fd.snapshot;
      if (!fd || !snap) {
        headSec.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.fulfillment.no_snapshot") }));
        wrap.appendChild(headSec);
        return wrap;
      }

      headSec.appendChild(el("div", { className: "hwc-detail-grid", dataset: { testid: "fulfillment-summary" } },
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: t(L, "commerce.col.order_id") }),
          el("strong", { textContent: fd.order_id + " (v" + fd.version + ")" })
        ),
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: t(L, "commerce.col.native_draft") }),
          snap.sales_order_id
            ? el("a", {
                href: "/desk/sales-order/" + encodeURIComponent(snap.sales_order_id),
                className: "hwc-link hwc-mono",
                dataset: { testid: "fulfillment-so-link", salesOrderId: snap.sales_order_id },
                onClick: ev => { ev.preventDefault(); openNativeDoc("Sales Order", snap.sales_order_id); },
                textContent: snap.sales_order_id
              })
            : el("strong", { textContent: t(L, "commerce.orders.draft_not_linked") })
        ),
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: t(L, "commerce.col.fulfillment_state") }),
          stateBadge(L, snap.fulfillment_state)
        ),
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: t(L, "commerce.col.payment_state") }),
          stateBadge(L, snap.payment_state)
        ),
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: t(L, "commerce.col.aftersales_state") }),
          stateBadge(L, fd.aftersales_state)
        ),
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: L === "en" ? "Reconciliation" : "对账状态" }),
          stateBadge(L, snap.reconciliation_state)
        ),
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: L === "en" ? "Observed At" : "观测时间" }),
          el("strong", { className: "hwc-mono", textContent: formatTime(snap.observed_at) })
        ),
        el("div", { className: "hwc-detail-kv" },
          el("span", { textContent: L === "en" ? "Native Updated" : "原生单据更新" }),
          el("strong", { className: "hwc-mono", textContent: formatTime(snap.native_updated_at) })
        )
      ));

      // Line quantities
      const lineBody = el("tbody");
      for (const ln of snap.lines || []) {
        lineBody.appendChild(el("tr", null,
          el("td", { textContent: String(ln.line_number) }),
          el("td", { textContent: ln.stock_uom }),
          el("td", { className: "hwc-mono", textContent: ln.ordered }),
          el("td", { className: "hwc-mono", textContent: ln.shipped }),
          el("td", { className: "hwc-mono", textContent: ln.returned }),
          el("td", { className: "hwc-mono", textContent: ln.remaining })
        ));
      }
      headSec.appendChild(el("h4", { style: "font-size:13px;margin:10px 0 6px", textContent: t(L, "commerce.fulfillment.lines_title") }));
      headSec.appendChild(el("div", { className: "hwc-table-wrap" },
        el("table", { className: "hwc-table", dataset: { testid: "fulfillment-lines-table" } },
          el("thead", null, el("tr", null,
            el("th", { textContent: "#" }),
            el("th", { textContent: L === "en" ? "Stock UOM" : "库存单位" }),
            el("th", { textContent: L === "en" ? "Ordered" : "应发数量" }),
            el("th", { textContent: L === "en" ? "Shipped" : "已发数量" }),
            el("th", { textContent: L === "en" ? "Returned" : "已退数量" }),
            el("th", { textContent: L === "en" ? "Remaining" : "剩余待发" })
          )),
          lineBody
        )
      ));

      // Native Documents
      headSec.appendChild(el("h4", { style: "font-size:13px;margin:14px 0 6px", textContent: t(L, "commerce.fulfillment.docs_title") }));
      if (!(snap.documents || []).length) {
        headSec.appendChild(el("div", { className: "hwc-state-box", style: "padding:14px", textContent: t(L, "commerce.empty") }));
      } else {
        const dBody = el("tbody");
        for (const doc of snap.documents) {
          dBody.appendChild(el("tr", null,
            el("td", { className: "hwc-mono" },
              el("a", {
                href: "/desk/delivery-note/" + encodeURIComponent(doc.id),
                className: "hwc-link hwc-mono",
                onClick: ev => { ev.preventDefault(); openNativeDoc("Delivery Note", doc.id); },
                textContent: doc.id
              })
            ),
            el("td", null, el("span", {
              className: doc.is_return ? "hwc-badge hwc-badge-warn" : "hwc-badge hwc-badge-info",
              textContent: doc.is_return ? (L === "en" ? "Sales Return" : "销售退货") : (L === "en" ? "Delivery" : "销售出库")
            })),
            el("td", { textContent: doc.docstatus === 1 ? (L === "en" ? "Submitted" : "已提交") : (L === "en" ? "Cancelled" : "已撤销") }),
            el("td", { className: "hwc-mono", textContent: doc.return_against || "—" }),
            el("td", { className: "hwc-mono", textContent: (doc.lines || []).map(l => "#" + l.line_number + ":" + l.quantity + " " + l.stock_uom).join(", ") || "—" }),
            el("td", { className: "hwc-mono", textContent: formatTime(doc.posted_at) })
          ));
        }
        headSec.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table", dataset: { testid: "fulfillment-docs-table" } },
            el("thead", null, el("tr", null,
              el("th", { textContent: L === "en" ? "Delivery Note" : "原生单号" }),
              el("th", { textContent: L === "en" ? "Type" : "类型" }),
              el("th", { textContent: t(L, "commerce.col.status") }),
              el("th", { textContent: L === "en" ? "Return Against" : "原出库单" }),
              el("th", { textContent: L === "en" ? "Lines" : "行数量" }),
              el("th", { textContent: L === "en" ? "Posted At" : "过账时间" })
            )),
            dBody
          )
        ));
      }
      wrap.appendChild(headSec);

      // Manual Aftersales Review Panel
      const asSec = el("section", { className: "hwc-section", dataset: { testid: "aftersales-section" } },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.fulfillment.aftersales_title") }),
          stateBadge(L, fd.aftersales_state)
        )
      );
      const nextStates = AFTERSALES_TRANSITIONS[fd.aftersales_state || "none"] || [];
      if (!nextStates.length) {
        asSec.appendChild(el("div", { className: "hwc-state-box", style: "padding:14px", textContent: t(L, "commerce.fulfillment.aftersales_done") }));
      } else {
        if (!nextStates.includes(state.aftersalesState)) state.aftersalesState = nextStates[0];
        asSec.appendChild(el("form", {
          className: "hwc-filters",
          style: "margin-bottom:0",
          dataset: { testid: "aftersales-form" },
          onSubmit: handleAftersalesSubmit
        },
        el("div", { className: "hwc-field" },
          el("label", { textContent: t(L, "commerce.fulfillment.aftersales_state") }),
          el("select", {
            name: "aftersales_state",
            onChange: ev => { state.aftersalesState = ev.target.value; }
          }, ...nextStates.map(s => el("option", {
            value: s, selected: s === state.aftersalesState, textContent: t(L, "commerce.state." + s, s)
          })))
        ),
        el("div", { className: "hwc-field" },
          el("label", { textContent: t(L, "commerce.fulfillment.aftersales_reason") }),
          el("input", {
            type: "text",
            name: "reason_code",
            value: state.aftersalesReason,
            onInput: ev => { state.aftersalesReason = ev.target.value; }
          })
        ),
        el("div", { className: "hwc-filter-actions" },
          el("button", {
            type: "submit",
            className: "hwc-btn hwc-btn-primary",
            disabled: !caps.review_aftersales || Boolean(state.busyAction),
            dataset: { action: "submit-aftersales" },
            textContent: t(L, "commerce.fulfillment.aftersales_submit")
          })
        )));
      }
      wrap.appendChild(asSec);

      // Order-level Fulfillment Audit
      if ((fd.audit || []).length || (fd.read_failures || []).length) {
        const histSec = el("section", { className: "hwc-section" },
          el("div", { className: "hwc-section-head" },
            el("h3", { textContent: t(L, "commerce.fulfillment.audit_title") })
          )
        );
        const aBody = el("tbody");
        for (const a of fd.audit || []) {
          aBody.appendChild(el("tr", null,
            el("td", { className: "hwc-mono", textContent: formatTime(a.occurred_at) }),
            el("td", { textContent: a.operation }),
            el("td", { textContent: a.actor }),
            el("td", { className: "hwc-mono", textContent: a.previous_state + " → " + a.next_state }),
            el("td", { className: "hwc-mono", textContent: a.reason_code || "—" }),
            el("td", { className: "hwc-mono", textContent: "v" + a.version })
          ));
        }
        histSec.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table" },
            el("thead", null, el("tr", null,
              el("th", { textContent: t(L, "commerce.col.occurred_at") }),
              el("th", { textContent: t(L, "commerce.col.actions") }),
              el("th", { textContent: t(L, "commerce.col.actor") }),
              el("th", { textContent: t(L, "commerce.col.transition") }),
              el("th", { textContent: t(L, "commerce.fulfillment.aftersales_reason") }),
              el("th", { textContent: "Version" })
            )),
            aBody
          )
        ));
        wrap.appendChild(histSec);
      }

      return wrap;
    }

    function renderReconciliationView() {
      const L = state.lang;
      const rows = state.reconciliationOrders || [];
      const wrap = el("div", { dataset: { commerceView: "reconciliation" } });

      const settledCount = rows.filter(r => r.reconciliation_state === "settled").length;
      const diffCount = rows.filter(r => r.reconciliation_state === "difference").length;
      const pendingCount = rows.filter(r => r.reconciliation_state === "pending" || r.reconciliation_state === "not_observed").length;

      wrap.appendChild(el("div", { className: "hwc-kpi-grid" },
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: L === "en" ? "Observed Orders" : "已观测订单" }), el("div", { className: "hwc-kpi-value", textContent: String(rows.length) })),
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.state.settled") }), el("div", { className: "hwc-kpi-value", textContent: String(settledCount) })),
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.state.difference") }), el("div", { className: "hwc-kpi-value", textContent: String(diffCount) })),
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.state.pending") }), el("div", { className: "hwc-kpi-value", textContent: String(pendingCount) }))
      ));

      const sec = el("section", { className: "hwc-section" },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.reconciliation.title") })
        )
      );
      if (!rows.length) {
        sec.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.empty") }));
      } else {
        const tbody = el("tbody");
        for (const r of rows) {
          const src = r.source || {};
          const setl = r.settlement;
          const setlText = setl
            ? (setl.currency + " " + setl.expected_capture
               + " / " + (Object.entries(setl.captured_by_currency || {}).map(([c, a]) => c + " " + a).join(", ") || "0")
               + (setl.matched_currency_refunds && setl.matched_currency_refunds !== "0" ? " (ref " + setl.matched_currency_refunds + ")" : ""))
            : "—";
          const diffCell = el("td", { className: "hwc-wrap" });
          if (!(r.differences || []).length) {
            diffCell.appendChild(el("span", { className: "hwc-badge hwc-badge-ok", textContent: t(L, "commerce.reconciliation.no_diff") }));
          } else {
            for (const d of r.differences) {
              const parts = [d.code];
              if (d.document_id) parts.push(d.document_id);
              if (d.expected !== undefined || d.actual !== undefined) parts.push((d.expected ?? "?") + "→" + (d.actual ?? "?"));
              diffCell.appendChild(el("div", { style: "margin-bottom:3px" },
                el("span", { className: "hwc-badge hwc-badge-danger hwc-mono", textContent: parts.join(" · ") })
              ));
            }
          }
          tbody.appendChild(el("tr", { dataset: { orderId: r.order_id } },
            el("td", { className: "hwc-mono", textContent: r.order_id }),
            el("td", { className: "hwc-mono", textContent: (src.channel_id || "") + " / " + (src.external_order_no || "") + " (r" + (src.source_revision || 1) + ")" }),
            el("td", null, stateBadge(L, r.reconciliation_state)),
            el("td", { className: "hwc-mono", textContent: setlText }),
            diffCell,
            el("td", { className: "hwc-mono", textContent: formatTime(r.observed_at) }),
            el("td", null,
              el("button", {
                type: "button",
                className: "hwc-btn hwc-btn-sm",
                dataset: { action: "recon-open-fulfillment", orderId: r.order_id },
                onClick: () => switchTab("fulfillment", { orderId: r.order_id }),
                textContent: t(L, "commerce.orders.open_fulfillment")
              })
            )
          ));
        }
        sec.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table", dataset: { testid: "reconciliation-table" } },
            el("thead", null, el("tr", null,
              el("th", { textContent: t(L, "commerce.col.order_id") }),
              el("th", { textContent: t(L, "commerce.col.ext_no") }),
              el("th", { textContent: t(L, "commerce.col.status") }),
              el("th", { textContent: L === "en" ? "Settlement (Expected / Captured)" : "结算摘要（应收/模拟实收）" }),
              el("th", { textContent: L === "en" ? "Differences" : "差异明细" }),
              el("th", { textContent: L === "en" ? "Observed At" : "观测时间" }),
              el("th", { textContent: t(L, "commerce.col.actions") })
            )),
            tbody
          )
        ));
        if (state.reconciliationNextAfter) {
          sec.appendChild(el("div", { className: "hwc-actions-row", style: "margin-top:10px" },
            el("button", {
              type: "button",
              className: "hwc-btn",
              onClick: async () => { await loadReconciliation({ append: true }); render(); },
              textContent: t(L, "commerce.reconciliation.load_more")
            })
          ));
        }
      }
      wrap.appendChild(sec);
      return wrap;
    }

    function renderExceptionsView() {
      const L = state.lang;
      const caps = state.context.capabilities;
      const data = state.exceptionsData || { summary: {}, exceptions: [], sync_cursors: [] };
      const sum = data.summary || {};
      const wrap = el("div", { dataset: { commerceView: "exceptions" } });

      wrap.appendChild(el("div", { className: "hwc-kpi-grid" },
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.kpi.exc_total") }), el("div", { className: "hwc-kpi-value", textContent: String(sum.total || 0) })),
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.kpi.exc_sync") }), el("div", { className: "hwc-kpi-value", textContent: String(sum.sync_cursor_failures || 0) })),
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.kpi.exc_fulfillment") }), el("div", { className: "hwc-kpi-value", textContent: String(sum.fulfillment_failures || 0) })),
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.kpi.exc_recon") }), el("div", { className: "hwc-kpi-value", textContent: String(sum.reconciliation_differences || 0) })),
        el("div", { className: "hwc-kpi-card" }, el("div", { className: "hwc-kpi-label", textContent: t(L, "commerce.kpi.exc_intake") }), el("div", { className: "hwc-kpi-value", textContent: String((sum.intake_issues || 0) + (sum.intake_conflicts || 0)) }))
      ));

      const kinds = ["all", "sync_cursor_failure", "fulfillment_read_failure", "reconciliation_difference", "intake_issue", "intake_conflict"];
      const filtered = (data.exceptions || []).filter(e => state.exceptionKindFilter === "all" || e.kind === state.exceptionKindFilter);

      const sec = el("section", { className: "hwc-section" },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.exceptions.title") }),
          el("div", { className: "hwc-actions-row", style: "margin:0" },
            ...kinds.map(k => el("button", {
              type: "button",
              className: state.exceptionKindFilter === k ? "hwc-btn hwc-btn-primary hwc-btn-sm" : "hwc-btn hwc-btn-sm",
              dataset: { exceptionFilter: k },
              onClick: () => { state.exceptionKindFilter = k; render(); },
              textContent: t(L, "commerce.exceptions.kind." + k, k)
            }))
          )
        )
      );

      if (!filtered.length) {
        sec.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.empty") }));
      } else {
        const tbody = el("tbody");
        for (const exc of filtered) {
          const actionCell = el("td");
          if (exc.retryable) {
            actionCell.appendChild(el("button", {
              type: "button",
              className: "hwc-btn hwc-btn-primary hwc-btn-sm",
              disabled: !caps.retry_exceptions || Boolean(state.busyAction),
              dataset: { action: "retry-exception", exceptionId: exc.id, retryAction: exc.retry_action },
              onClick: () => handleRetryException(exc),
              textContent: t(L, "commerce.exceptions.retry")
            }));
          }
          if (exc.order_id) {
            actionCell.appendChild(el("button", {
              type: "button",
              className: "hwc-btn hwc-btn-sm",
              style: exc.retryable ? "margin-left:6px" : "",
              onClick: () => switchTab("orders", { orderId: exc.order_id }),
              textContent: t(L, "commerce.exceptions.inspect_order")
            }));
          }
          tbody.appendChild(el("tr", { dataset: { exceptionId: exc.id, exceptionKind: exc.kind } },
            el("td", null, el("span", {
              className: exc.severity === "error" ? "hwc-badge hwc-badge-danger" : "hwc-badge hwc-badge-warn",
              textContent: t(L, "commerce.exceptions.kind." + exc.kind, exc.kind)
            })),
            el("td", { className: "hwc-mono", textContent: exc.code }),
            el("td", { className: "hwc-wrap", textContent: exc.channel_id + " / " + exc.warehouse_id }),
            el("td", { className: "hwc-mono", textContent: exc.order_id ? exc.order_id + (exc.external_order_no ? " (" + exc.external_order_no + ")" : "") : (exc.stream || "—") }),
            el("td", { className: "hwc-wrap hwc-mono", textContent: JSON.stringify(exc.details || {}) }),
            el("td", { className: "hwc-mono", textContent: formatTime(exc.occurred_at) }),
            actionCell
          ));
        }
        sec.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table", dataset: { testid: "exceptions-table" } },
            el("thead", null, el("tr", null,
              el("th", { textContent: L === "en" ? "Type" : "异常类别" }),
              el("th", { textContent: t(L, "commerce.col.code") }),
              el("th", { textContent: t(L, "commerce.col.channel") + " / " + t(L, "commerce.col.warehouse") }),
              el("th", { textContent: t(L, "commerce.col.order_id") }),
              el("th", { textContent: t(L, "commerce.col.details") }),
              el("th", { textContent: t(L, "commerce.col.occurred_at") }),
              el("th", { textContent: t(L, "commerce.col.actions") })
            )),
            tbody
          )
        ));
      }
      wrap.appendChild(sec);

      // Sync Cursors Table
      const curSec = el("section", { className: "hwc-section" },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.exceptions.cursors_title") })
        )
      );
      const cBody = el("tbody");
      for (const cur of data.sync_cursors || []) {
        cBody.appendChild(el("tr", { dataset: { cursorKey: cur.channel_id + "|" + cur.warehouse_id + "|" + cur.stream } },
          el("td", { className: "hwc-mono", textContent: cur.channel_id }),
          el("td", { className: "hwc-wrap", textContent: cur.warehouse_id }),
          el("td", { className: "hwc-mono", textContent: cur.stream }),
          el("td", null, stateBadge(L, cur.status)),
          el("td", { className: "hwc-mono", textContent: String(cur.failure_count) }),
          el("td", { className: "hwc-mono", textContent: cur.error_code || "—" }),
          el("td", { className: "hwc-mono", textContent: formatTime(cur.last_success_at) }),
          el("td", { className: "hwc-mono", textContent: cur.updated_by + " · " + formatTime(cur.updated_at) })
        ));
      }
      curSec.appendChild(el("div", { className: "hwc-table-wrap" },
        el("table", { className: "hwc-table", dataset: { testid: "sync-cursors-table" } },
          el("thead", null, el("tr", null,
            el("th", { textContent: t(L, "commerce.col.channel") }),
            el("th", { textContent: t(L, "commerce.col.warehouse") }),
            el("th", { textContent: "Stream" }),
            el("th", { textContent: t(L, "commerce.col.status") }),
            el("th", { textContent: L === "en" ? "Failures" : "累计失败" }),
            el("th", { textContent: t(L, "commerce.col.code") }),
            el("th", { textContent: L === "en" ? "Last Success" : "最近成功" }),
            el("th", { textContent: t(L, "commerce.col.updated_at") })
          )),
          cBody
        )
      ));
      wrap.appendChild(curSec);
      return wrap;
    }

    function renderAuditView() {
      const L = state.lang;
      const wrap = el("div", { dataset: { commerceView: "audit" } });
      const cats = ["all", "order_review", "sales_draft", "fulfillment", "aftersales", "catalog", "exception_retry", "failure"];

      wrap.appendChild(el("form", {
        className: "hwc-filters",
        dataset: { testid: "audit-filter-form" },
        onSubmit: async ev => { ev.preventDefault(); await loadAudit(); render(); }
      },
      el("div", { className: "hwc-field" },
        el("label", { textContent: t(L, "commerce.audit.category") }),
        el("select", {
          name: "category",
          onChange: ev => { state.auditFilters.category = ev.target.value; }
        }, ...cats.map(c => el("option", {
          value: c, selected: state.auditFilters.category === c, textContent: t(L, "commerce.audit.cat." + c, c)
        })))
      ),
      el("div", { className: "hwc-field" },
        el("label", { textContent: t(L, "commerce.col.order_id") }),
        el("input", {
          type: "text",
          name: "order_id",
          value: state.auditFilters.order_id,
          placeholder: "syn-order-...",
          onInput: ev => { state.auditFilters.order_id = ev.target.value; }
        })
      ),
      el("div", { className: "hwc-filter-actions" },
        el("button", { type: "submit", className: "hwc-btn hwc-btn-primary", textContent: t(L, "commerce.filter.apply") })
      )));

      const sec = el("section", { className: "hwc-section" },
        el("div", { className: "hwc-section-head" },
          el("h3", { textContent: t(L, "commerce.audit.title") + " (" + state.auditEvents.length + " / " + state.auditTotal + ")" })
        )
      );
      if (!state.auditEvents.length) {
        sec.appendChild(el("div", { className: "hwc-state-box", textContent: t(L, "commerce.empty") }));
      } else {
        const tbody = el("tbody");
        for (const ev of state.auditEvents) {
          const detailCell = el("td", { className: "hwc-wrap hwc-mono" });
          if (ev.sales_order_id) {
            detailCell.appendChild(el("a", {
              href: "/desk/sales-order/" + encodeURIComponent(ev.sales_order_id),
              className: "hwc-link hwc-mono",
              onClick: e => { e.preventDefault(); openNativeDoc("Sales Order", ev.sales_order_id); },
              textContent: ev.sales_order_id
            }));
          } else {
            detailCell.textContent = [ev.reason_code, ev.code, ev.version ? "v" + ev.version : ""].filter(Boolean).join(" · ") || "—";
          }
          tbody.appendChild(el("tr", { dataset: { auditCategory: ev.category, auditAction: ev.action } },
            el("td", { className: "hwc-mono", textContent: formatTime(ev.occurred_at) }),
            el("td", null, el("span", { className: "hwc-badge hwc-badge-info", textContent: t(L, "commerce.audit.cat." + ev.category, ev.category) })),
            el("td", { className: "hwc-mono", textContent: ev.action }),
            el("td", { textContent: ev.actor }),
            el("td", { className: "hwc-mono", textContent: ev.order_id || ev.channel_id || "—" }),
            el("td", { className: "hwc-mono", textContent: (ev.previous_state ? ev.previous_state + " → " : "") + (ev.next_state || "—") }),
            detailCell,
            el("td", { className: "hwc-mono", textContent: ev.request_key || "—" })
          ));
        }
        sec.appendChild(el("div", { className: "hwc-table-wrap" },
          el("table", { className: "hwc-table", dataset: { testid: "audit-table" } },
            el("thead", null, el("tr", null,
              el("th", { textContent: t(L, "commerce.col.occurred_at") }),
              el("th", { textContent: t(L, "commerce.audit.category") }),
              el("th", { textContent: t(L, "commerce.col.actions") }),
              el("th", { textContent: t(L, "commerce.col.actor") }),
              el("th", { textContent: t(L, "commerce.col.order_id") + " / " + t(L, "commerce.col.channel") }),
              el("th", { textContent: t(L, "commerce.col.transition") }),
              el("th", { textContent: t(L, "commerce.col.details") }),
              el("th", { textContent: t(L, "commerce.col.request_key") })
            )),
            tbody
          )
        ));
      }
      wrap.appendChild(sec);
      return wrap;
    }

    function render() {
      if (state.destroyed || !host) return;
      const L = state.lang;
      const rootNode = el("div", {
        className: "hwc-root",
        dataset: { testid: "commerce-root", lang: L, activeTab: state.activeTab }
      });

      // Synthetic preview banner
      rootNode.appendChild(el("div", { className: "hwc-banner", role: "note" },
        el("span", { className: "hwc-banner-pill", textContent: t(L, "commerce.preview.badge") }),
        el("span", { textContent: t(L, "commerce.preview.banner") })
      ));

      // Header
      const roleLabel = state.context
        ? (state.context.role === "warehouse"
            ? t(L, "commerce.role.warehouse")
            : (state.context.can_review ? t(L, "commerce.role.staff_reviewer") : t(L, "commerce.role.staff")))
        : "";
      const langSwitch = el("div", { className: "hwe-segmented", role: "group", "aria-label": t(L, "lang.label", "语言") },
        el("button", {
          type: "button",
          className: "hwe-seg-btn" + (L === "zh" ? " active" : ""),
          dataset: { langBtn: "zh" },
          onClick: () => {
            state.lang = i18n ? i18n.saveLang("zh") : "zh";
            render();
          },
          textContent: "中文"
        }),
        el("button", {
          type: "button",
          className: "hwe-seg-btn" + (L === "en" ? " active" : ""),
          dataset: { langBtn: "en" },
          onClick: () => {
            state.lang = i18n ? i18n.saveLang("en") : "en";
            render();
          },
          textContent: "EN"
        })
      );

      rootNode.appendChild(el("div", { className: "hwc-header" },
        el("div", { className: "hwc-title-block" },
          el("h2", { textContent: t(L, "commerce.title") }),
          el("p", { className: "hwc-subtitle", textContent: t(L, "commerce.subtitle") })
        ),
        el("div", { className: "hwc-header-controls" },
          state.context
            ? el("div", { className: "hwc-identity", dataset: { testid: "commerce-identity" } },
                el("strong", { textContent: state.context.user }),
                el("span", { textContent: "·" }),
                el("span", { textContent: roleLabel })
              )
            : null,
          langSwitch,
          el("button", {
            type: "button",
            className: "hwc-btn hwc-btn-sm",
            dataset: { action: "back-workbench" },
            onClick: onBackWorkbench,
            textContent: t(L, "commerce.back_workbench")
          })
        )
      ));

      if (state.revoked) {
        rootNode.appendChild(renderRealtimeBar());
        rootNode.appendChild(el("div", { className: "hwc-state-box is-denied", role: "alert", dataset: { testid: "commerce-revoked-banner" } },
          el("strong", { textContent: t(L, "commerce.revoked.title") }),
          el("p", { textContent: t(L, "commerce.revoked.body") }),
          el("span", { className: "hwc-badge hwc-badge-danger hwc-mono", textContent: state.revokedReason || "COMMERCE_FORBIDDEN" })
        ));
        host.replaceChildren(rootNode);
        return;
      }

      if (state.denied) {
        rootNode.appendChild(el("div", { className: "hwc-state-box is-denied", role: "alert", dataset: { testid: "commerce-denied-banner" } },
          el("strong", { textContent: t(L, "commerce.denied.title") }),
          el("p", { textContent: state.deniedMessage || t(L, "commerce.denied.body") })
        ));
        host.replaceChildren(rootNode);
        return;
      }

      if (state.loading || !state.context) {
        rootNode.appendChild(el("div", { className: "hwc-state-box", role: "status", textContent: t(L, "commerce.loading") }));
        host.replaceChildren(rootNode);
        return;
      }

      // Realtime status bar
      rootNode.appendChild(renderRealtimeBar());

      // Role scope notice
      if (state.context.role === "warehouse") {
        rootNode.appendChild(el("div", { className: "hwc-role-notice", dataset: { testid: "warehouse-scope-notice" }, textContent: t(L, "commerce.role.warehouse_notice") }));
      } else if (!state.context.can_review) {
        rootNode.appendChild(el("div", { className: "hwc-role-notice", dataset: { testid: "readonly-scope-notice" }, textContent: t(L, "commerce.role.readonly_notice") }));
      }

      // Tabs
      const visibleTabs = getVisibleTabs(state.context.capabilities);
      const excCount = state.exceptionsData && state.exceptionsData.summary ? state.exceptionsData.summary.total : null;
      const tabBar = el("div", { className: "hwc-tabs", role: "tablist", dataset: { testid: "commerce-tabs" } });
      for (const tb of visibleTabs) {
        const active = tb.id === state.activeTab;
        tabBar.appendChild(el("button", {
          type: "button",
          role: "tab",
          className: "hwc-tab" + (active ? " active" : ""),
          "aria-selected": active ? "true" : "false",
          dataset: { commerceTab: tb.id },
          onClick: () => switchTab(tb.id),
          textContent: t(L, tb.key)
        },
        tb.id === "exceptions" && excCount !== null
          ? el("span", { className: "hwc-tab-count", dataset: { testid: "exceptions-badge-count" }, textContent: String(excCount) })
          : null
        ));
      }
      rootNode.appendChild(tabBar);

      // Inline Feedback
      if (state.feedback) {
        const fbClass = state.feedback.type === "ok"
          ? "hwc-feedback hwc-feedback-ok"
          : (state.feedback.type === "info" ? "hwc-feedback hwc-feedback-info" : "hwc-feedback hwc-feedback-error");
        rootNode.appendChild(el("div", { className: fbClass, role: "status", dataset: { testid: "commerce-feedback", feedbackType: state.feedback.type } },
          el("span", { textContent: state.feedback.message }),
          el("button", {
            type: "button",
            className: "hwc-btn hwc-btn-sm",
            onClick: () => { state.feedback = null; render(); },
            textContent: "×"
          })
        ));
      }

      // Active View Body
      if (state.activeTab === "orders") rootNode.appendChild(renderOrdersView());
      else if (state.activeTab === "channels") rootNode.appendChild(renderChannelsView());
      else if (state.activeTab === "mappings") rootNode.appendChild(renderMappingsView());
      else if (state.activeTab === "fulfillment") rootNode.appendChild(renderFulfillmentView());
      else if (state.activeTab === "reconciliation") rootNode.appendChild(renderReconciliationView());
      else if (state.activeTab === "exceptions") rootNode.appendChild(renderExceptionsView());
      else if (state.activeTab === "audit") rootNode.appendChild(renderAuditView());

      host.replaceChildren(rootNode);
    }

    async function init() {
      render();
      const ctxRes = await client.getContext();
      if (state.destroyed) return;
      if (!ctxRes.ok) {
        state.loading = false;
        state.denied = true;
        state.deniedMessage = ctxRes.message || ctxRes.code;
        clearAllData();
        render();
        return;
      }
      state.context = ctxRes.data;
      state.loading = false;
      const visible = getVisibleTabs(state.context.capabilities);
      if (!visible.some(tb => tb.id === state.activeTab)) {
        state.activeTab = visible[0] ? visible[0].id : "orders";
      }
      syncUrl();
      await refreshActiveTab();
      if (!state.revoked && !state.destroyed) {
        startRealtime();
      }
    }

    const instance = {
      getState: () => ({
        lang: state.lang,
        activeTab: state.activeTab,
        revoked: state.revoked,
        denied: state.denied,
        ordersCount: state.orders.length,
        channelsCount: state.channels.length,
        auditCount: state.auditEvents.length,
        realtimeStatus: state.realtimeStatus
      }),
      refresh: refreshActiveTab,
      switchTab,
      destroy: () => {
        state.destroyed = true;
        stopRealtime();
        clearAllData();
      }
    };
    activeInstance = instance;
    init();
    return instance;
  }

  const api = { mount, getVisibleTabs, AFTERSALES_TRANSITIONS, MESSAGES_ZH, MESSAGES_EN };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_commerce = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
