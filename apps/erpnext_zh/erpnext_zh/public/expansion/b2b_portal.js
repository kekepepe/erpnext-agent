/* Synthetic B2B Customer Ordering Portal (Batch 15).
 * Standalone storefront at /b2b-order using same-origin Website User session,
 * server-authoritative pricing & availability, exact BigInt decimal arithmetic,
 * packaging/MOQ validation, shipping address verification, idempotent submission,
 * out-of-stock -> pending_review flow, and customer-scoped order progress queries.
 */
(function (root) {
  "use strict";

  const i18n = root.hardware_expansion_i18n || (typeof require === "function" ? require("./i18n.js") : null);
  const clientMod = root.hardware_expansion_commerce_client || (typeof require === "function" ? require("./commerce_client.js") : null);

  const INT_QTY_RE = /^[1-9][0-9]{0,8}$/;
  const DEC_TEXT_RE = /^(?:0|[1-9][0-9]{0,12})(?:\.[0-9]{1,9})?$/;
  const COUNTRY_CODE_RE = /^[A-Z]{2}$/;
  const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;

  const MESSAGES_ZH = {
    "b2b.title": "合成 B2B 客户下单入口",
    "b2b.subtitle": "按当前客户会话读取服务端授权目录、专属报价与可售库存，支持包装/起订量校验、收货核对与订单进度追踪。",
    "b2b.preview.badge": "隔离合成预览",
    "b2b.preview.banner": "仅用于隔离合成站验证：客户目录、报价与可售提示完全由服务端按当前会话决定；禁止接入真实支付网关或外部物流渠道。",
    "b2b.session.label": "当前会话",
    "b2b.channel.label": "渠道",
    "b2b.refresh": "刷新数据",
    "b2b.tab.catalog": "商品目录",
    "b2b.tab.cart": "购物车与下单",
    "b2b.tab.orders": "我的订单与进度",
    "b2b.loading": "正在向服务端读取授权目录与会话…",
    "b2b.denied.title": "无权访问合成 B2B 下单入口",
    "b2b.denied.body": "此入口仅向已绑定客户的合成网站账号开放。系统账号请前往内部电商管理，或使用授权 B2B 客户账号登录。",
    "b2b.disabled.title": "合成 B2B 下单入口未启用",
    "b2b.disabled.body": "当前站点未开启合成电商预览开关，请联系管理员或在隔离验证环境中启用。",
    "b2b.revoked.title": "会话授权已变更或收回，页面数据已清空",
    "b2b.revoked.body": "服务端拒绝了当前会话的目录或订单请求，页面缓存的报价、购物车与订单信息已立即清除。",
    "b2b.expired.title": "登录会话已失效",
    "b2b.expired.body": "请重新登录合成 B2B 客户账号后继续下单。",
    "b2b.go_login": "前往登录",
    "b2b.go_admin": "前往内部电商管理",
    "b2b.catalog.title": "授权商品目录与实时报价",
    "b2b.catalog.search_placeholder": "按 SKU 或商品名称筛选",
    "b2b.catalog.paused": "当前 B2B 渠道已暂停发布，暂不接受新订单。",
    "b2b.catalog.empty": "当前账号暂无可浏览的授权商品。",
    "b2b.catalog.load_more": "加载更多商品",
    "b2b.catalog.pack_spec": "销售包装",
    "b2b.catalog.moq": "起订量",
    "b2b.catalog.stock_hint": "可售提示",
    "b2b.catalog.observed_at": "库存快照时间",
    "b2b.catalog.price_source.party_price": "客户专价",
    "b2b.catalog.price_source.tier_price": "渠道价目表",
    "b2b.catalog.price_none": "暂无有效报价",
    "b2b.catalog.price_valid": "有效期",
    "b2b.catalog.qty_label": "订购包装数",
    "b2b.catalog.check_btn": "核验数量",
    "b2b.catalog.add_btn": "加入购物车",
    "b2b.catalog.add_pending_btn": "加入购物车（缺货转待确认）",
    "b2b.catalog.subtotal_preview": "预计小计",
    "b2b.catalog.stock_units_preview": "折合库存单位",
    "b2b.avail.available": "有货可订",
    "b2b.avail.out_of_stock": "库存不足（转待确认）",
    "b2b.avail.unknown": "库存待核实（转待确认）",
    "b2b.avail.stale": "库存已过期（转待确认）",
    "b2b.avail.not_for_sale": "暂停销售",
    "b2b.avail.max_qty": "当前最多可订",
    "b2b.val.invalid_integer": "包装数量须为正整数（如 2），不支持小数或零。",
    "b2b.val.below_minimum": "数量低于起订量，请至少订购",
    "b2b.val.unavailable": "该商品暂停销售或暂无有效服务端报价，不可下单。",
    "b2b.val.out_of_stock_notice": "请求数量超出当前可售上限，提交后将带缺货标记进入后台人工待确认。",
    "b2b.val.unknown_notice": "当前库存状态待核实，提交后将进入后台人工待确认队列。",
    "b2b.val.stale_notice": "当前库存快照已过期，提交后将进入后台人工待确认队列。",
    "b2b.cart.title": "购物车明细与包装核对",
    "b2b.cart.empty": "购物车为空，请先在「商品目录」中选择授权商品加入。",
    "b2b.cart.recheck_all": "重新核对服务端报价与库存",
    "b2b.cart.clear": "清空购物车",
    "b2b.cart.remove": "移除",
    "b2b.cart.col.sku": "SKU / 商品",
    "b2b.cart.col.pack": "包装 / 起订量",
    "b2b.cart.col.qty": "包装数量",
    "b2b.cart.col.price": "服务端单价",
    "b2b.cart.col.amount": "行金额",
    "b2b.cart.col.status": "服务端核验状态",
    "b2b.cart.col.actions": "操作",
    "b2b.cart.pending_banner": "购物车包含库存不足或待核实商品：订单申请仍可提交，系统将以「待复核」接收并标记库存异常，由内部人员核实处理。",
    "b2b.cart.blocked_banner": "购物车存在未通过包装/起订量或可售校验的行，请修正后再提交。",
    "b2b.cart.lines_count": "商品行数",
    "b2b.cart.total_amount": "订单申请总额",
    "b2b.addr.title": "收货信息核对",
    "b2b.addr.recipient": "收货人",
    "b2b.addr.recipient_placeholder": "请输入收货人姓名或联系人",
    "b2b.addr.country_code": "国家/地区代码（两位大写）",
    "b2b.addr.country_placeholder": "例如 CN",
    "b2b.addr.city": "城市",
    "b2b.addr.city_placeholder": "例如 合成城市",
    "b2b.addr.address_line": "详细收货地址",
    "b2b.addr.address_placeholder": "请输入街道、门牌号或园区仓库地址",
    "b2b.addr.preview_title": "待提交收货信息核对摘要",
    "b2b.addr.preview_empty": "请完整填写上方收货人、两位国家代码、城市和详细地址。",
    "b2b.addr.err.recipient": "请填写有效收货人（1–100 字符）。",
    "b2b.addr.err.country_code": "请填写两位大写字母国家代码（如 CN）。",
    "b2b.addr.err.city": "请填写有效城市（1–100 字符）。",
    "b2b.addr.err.address_line": "请填写有效详细收货地址（1–200 字符）。",
    "b2b.order_meta.ext_no": "申请单号（来源编号）",
    "b2b.order_meta.ref": "来源引用",
    "b2b.submit.btn": "提交订单申请",
    "b2b.submit.submitting": "正在提交至服务端…",
    "b2b.submit.no_real_pay": "提示：本入口仅提交合成订单申请，不涉及任何真实在线支付或外部发运。",
    "b2b.receipt.title_ok": "订单申请已提交并进入后台待复核",
    "b2b.receipt.title_issues": "订单申请已提交，因库存/校验异常已转入后台人工待确认",
    "b2b.receipt.order_id": "平台订单 ID",
    "b2b.receipt.ext_no": "申请单号",
    "b2b.receipt.revision": "来源修订",
    "b2b.receipt.state": "当前状态",
    "b2b.receipt.issues_label": "待确认异常项",
    "b2b.receipt.resend_btn": "重发当前请求（验证幂等去重）",
    "b2b.receipt.view_order_btn": "查看该订单进度",
    "b2b.receipt.new_order_btn": "开始新订单",
    "b2b.receipt.dup_verified": "重复提交已由服务端幂等去重：返回同一订单回执，未创建重复订单（累计提交次数：",
    "b2b.receipt.conflict_msg": "检测到相同单号或重试键的内容冲突（409），已按契约拦截并记入待复核冲突。",
    "b2b.orders.title": "我的 B2B 订单与进度查询",
    "b2b.orders.search_placeholder": "按订单 ID 或申请单号筛选",
    "b2b.orders.empty": "当前客户账号暂无 B2B 订单记录。",
    "b2b.orders.load_more": "加载更多订单",
    "b2b.orders.view_detail": "查看进度",
    "b2b.orders.col.ext_no": "申请单号 / 修订",
    "b2b.orders.col.order_id": "订单 ID",
    "b2b.orders.col.amount": "订单金额",
    "b2b.orders.col.order_state": "订单状态",
    "b2b.orders.col.fulfillment_state": "履约进度",
    "b2b.orders.col.payment_state": "支付状态",
    "b2b.orders.col.aftersales_state": "售后状态",
    "b2b.orders.col.updated_at": "更新时间",
    "b2b.orders.col.actions": "操作",
    "b2b.detail.title": "订单详情与状态进度",
    "b2b.detail.select_hint": "点击任意订单查看提交时的价格/库存快照与最新处理进度。",
    "b2b.detail.refresh": "刷新本单进度",
    "b2b.detail.issues_notice": "该订单含待确认异常项，正在等待内部人员复核处理：",
    "b2b.detail.step.intake": "1. 订单受理",
    "b2b.detail.step.review": "2. 内部确认",
    "b2b.detail.step.fulfillment": "3. 履约发货",
    "b2b.detail.step.aftersales": "4. 售后状态",
    "b2b.detail.lines_title": "订单商品行与当时快照",
    "b2b.detail.col.line": "行",
    "b2b.detail.col.sku": "SKU / 商品",
    "b2b.detail.col.qty": "数量 / 包装",
    "b2b.detail.col.price": "当时单价",
    "b2b.detail.col.amount": "行金额",
    "b2b.detail.col.snapshot": "下单时可售快照",
    "b2b.state.pending_review": "待复核",
    "b2b.state.confirmed": "已确认",
    "b2b.state.rejected": "已驳回",
    "b2b.state.cancelled": "已取消",
    "b2b.state.unfulfilled": "待发货",
    "b2b.state.partially_shipped": "部分发货",
    "b2b.state.shipped": "已发货",
    "b2b.state.unpaid": "未支付",
    "b2b.state.authorized": "已预授权",
    "b2b.state.paid": "已支付（模拟）",
    "b2b.state.failed": "支付失败",
    "b2b.state.partially_refunded": "部分退款（模拟）",
    "b2b.state.refunded": "已退款（模拟）",
    "b2b.state.voided": "已作废",
    "b2b.state.none": "无售后",
    "b2b.state.requested": "售后已申请",
    "b2b.state.approved": "售后已批准",
    "b2b.state.closed": "售后已结案",
    "b2b.issue.out_of_stock": "库存不足（out_of_stock）",
    "b2b.issue.unknown": "库存待核实（unknown）",
    "b2b.issue.stale": "库存快照过期（stale）",
    "b2b.issue.not_for_sale": "商品暂停销售（not_for_sale）",
    "b2b.issue.below_minimum": "低于起订量（below_minimum）",
    "b2b.issue.price_mismatch": "价格不符（price_mismatch）",
    "b2b.issue.price_unavailable": "缺少有效报价（price_unavailable）",
    "b2b.issue.packaging_mismatch": "包装换算不符（packaging_mismatch）",
    "b2b.issue.line_amount_mismatch": "行金额不符（line_amount_mismatch）",
    "b2b.issue.total_amount_mismatch": "整单金额不符（total_amount_mismatch）",
    "b2b.issue.unknown_sku": "未知 SKU（unknown_sku）",
    "b2b.issue.partial_match": "部分匹配（partial_match）",
    "b2b.issue.shared_stock_item": "同物料多行合并待核（shared_stock_item）",
    "b2b.msg.added_to_cart": "已加入购物车。",
    "b2b.msg.rechecked": "已向服务端完成最新报价与可售库存核对。",
    "b2b.msg.refreshed": "数据已刷新。",
    "b2b.msg.qty_checked": "已完成服务端数量与库存核验。"
  };

  const MESSAGES_EN = {
    "b2b.title": "Synthetic B2B Ordering Portal",
    "b2b.subtitle": "Server-authoritative customer catalog, pricing, and sellable stock hints with packaging/MOQ validation, shipping verification, and order progress.",
    "b2b.preview.badge": "Isolated Synthetic Preview",
    "b2b.preview.banner": "Isolated synthetic preview only: visible SKUs, prices, and stock availability are decided by the server for your session. Real payment gateways and external shipping are disabled.",
    "b2b.session.label": "Session",
    "b2b.channel.label": "Channel",
    "b2b.refresh": "Refresh",
    "b2b.tab.catalog": "Catalog",
    "b2b.tab.cart": "Cart & Checkout",
    "b2b.tab.orders": "My Orders & Progress",
    "b2b.loading": "Loading authorized catalog and session…",
    "b2b.denied.title": "Access Denied to B2B Ordering Portal",
    "b2b.denied.body": "This route is restricted to authorized bound B2B customer accounts. Internal staff should use Commerce Management.",
    "b2b.disabled.title": "Synthetic B2B Portal Disabled",
    "b2b.disabled.body": "The synthetic commerce preview flag is currently off for this site.",
    "b2b.revoked.title": "Session Authorization Revoked — Data Cleared",
    "b2b.revoked.body": "The server rejected the current session request. Cached catalog, cart, and order data have been cleared immediately.",
    "b2b.expired.title": "Session Expired",
    "b2b.expired.body": "Please sign in again with your synthetic B2B customer account.",
    "b2b.go_login": "Sign In",
    "b2b.go_admin": "Open Commerce Management",
    "b2b.catalog.title": "Authorized Catalog & Server Quotes",
    "b2b.catalog.search_placeholder": "Filter by SKU or product label",
    "b2b.catalog.paused": "This B2B channel is currently paused and not accepting new orders.",
    "b2b.catalog.empty": "No authorized SKUs are currently published for your account.",
    "b2b.catalog.load_more": "Load More SKUs",
    "b2b.catalog.pack_spec": "Pack Spec",
    "b2b.catalog.moq": "MOQ",
    "b2b.catalog.stock_hint": "Availability",
    "b2b.catalog.observed_at": "Snapshot Observed",
    "b2b.catalog.price_source.party_price": "Customer Price",
    "b2b.catalog.price_source.tier_price": "Channel Price List",
    "b2b.catalog.price_none": "No Active Quote",
    "b2b.catalog.price_valid": "Validity",
    "b2b.catalog.qty_label": "Pack Qty",
    "b2b.catalog.check_btn": "Verify Qty",
    "b2b.catalog.add_btn": "Add to Cart",
    "b2b.catalog.add_pending_btn": "Add to Cart (Pending Stock Review)",
    "b2b.catalog.subtotal_preview": "Line Subtotal",
    "b2b.catalog.stock_units_preview": "Stock Units",
    "b2b.avail.available": "Available",
    "b2b.avail.out_of_stock": "Out of Stock (Pending Review)",
    "b2b.avail.unknown": "Stock Unconfirmed (Pending Review)",
    "b2b.avail.stale": "Stale Stock (Pending Review)",
    "b2b.avail.not_for_sale": "Not for Sale",
    "b2b.avail.max_qty": "Max Orderable",
    "b2b.val.invalid_integer": "Pack quantity must be a positive integer (e.g. 2).",
    "b2b.val.below_minimum": "Quantity is below minimum order quantity:",
    "b2b.val.unavailable": "SKU is not for sale or lacks an active server quote.",
    "b2b.val.out_of_stock_notice": "Requested quantity exceeds current sellable stock; submission will enter back-office pending confirmation.",
    "b2b.val.unknown_notice": "Stock cannot be confirmed right now; submission will enter back-office pending confirmation.",
    "b2b.val.stale_notice": "Stock snapshot is stale; submission will enter back-office pending confirmation.",
    "b2b.cart.title": "Cart & Packaging Verification",
    "b2b.cart.empty": "Your cart is empty. Add authorized SKUs from the Catalog tab.",
    "b2b.cart.recheck_all": "Re-verify Server Prices & Stock",
    "b2b.cart.clear": "Clear Cart",
    "b2b.cart.remove": "Remove",
    "b2b.cart.col.sku": "SKU / Product",
    "b2b.cart.col.pack": "Pack / MOQ",
    "b2b.cart.col.qty": "Pack Qty",
    "b2b.cart.col.price": "Server Unit Price",
    "b2b.cart.col.amount": "Line Amount",
    "b2b.cart.col.status": "Server Check",
    "b2b.cart.col.actions": "Actions",
    "b2b.cart.pending_banner": "Cart includes out-of-stock or unconfirmed items: you may still submit the application, and it will enter back-office Pending Review with stock issues.",
    "b2b.cart.blocked_banner": "Fix packaging, MOQ, or unavailable SKU errors before submitting.",
    "b2b.cart.lines_count": "Line Count",
    "b2b.cart.total_amount": "Application Total",
    "b2b.addr.title": "Shipping Address Verification",
    "b2b.addr.recipient": "Recipient",
    "b2b.addr.recipient_placeholder": "Enter recipient contact name",
    "b2b.addr.country_code": "Country Code (2-letter uppercase)",
    "b2b.addr.country_placeholder": "e.g. CN",
    "b2b.addr.city": "City",
    "b2b.addr.city_placeholder": "e.g. Synthetic City",
    "b2b.addr.address_line": "Street / Warehouse Address",
    "b2b.addr.address_placeholder": "Enter full delivery address",
    "b2b.addr.preview_title": "Verified Shipping Summary",
    "b2b.addr.preview_empty": "Complete recipient, 2-letter country code, city, and delivery address above.",
    "b2b.addr.err.recipient": "Enter a valid recipient (1–100 printable characters).",
    "b2b.addr.err.country_code": "Enter a 2-letter uppercase ISO country code (e.g. CN).",
    "b2b.addr.err.city": "Enter a valid city (1–100 printable characters).",
    "b2b.addr.err.address_line": "Enter a valid delivery address (1–200 printable characters).",
    "b2b.order_meta.ext_no": "Order Request No.",
    "b2b.order_meta.ref": "Source Reference",
    "b2b.submit.btn": "Submit Order Application",
    "b2b.submit.submitting": "Submitting to server…",
    "b2b.submit.no_real_pay": "Note: Synthetic order application only — no real payment or external carrier dispatch.",
    "b2b.receipt.title_ok": "Order Application Submitted (Pending Back-Office Review)",
    "b2b.receipt.title_issues": "Order Application Submitted — Routed to Pending Confirmation (Stock/Validation Issues)",
    "b2b.receipt.order_id": "Order ID",
    "b2b.receipt.ext_no": "Order Request No.",
    "b2b.receipt.revision": "Source Revision",
    "b2b.receipt.state": "Current State",
    "b2b.receipt.issues_label": "Pending Confirmation Issues",
    "b2b.receipt.resend_btn": "Resend Same Request (Verify Idempotency)",
    "b2b.receipt.view_order_btn": "View Order Progress",
    "b2b.receipt.new_order_btn": "Start New Order",
    "b2b.receipt.dup_verified": "Duplicate submission deduplicated by server: returned identical receipt without creating a duplicate order (attempts: ",
    "b2b.receipt.conflict_msg": "Conflict detected (409) for same order revision or idempotency key; recorded for review.",
    "b2b.orders.title": "My B2B Orders & Progress",
    "b2b.orders.search_placeholder": "Filter by Order ID or Request No.",
    "b2b.orders.empty": "No B2B orders found for this customer account.",
    "b2b.orders.load_more": "Load More Orders",
    "b2b.orders.view_detail": "Inspect Progress",
    "b2b.orders.col.ext_no": "Request No. / Rev",
    "b2b.orders.col.order_id": "Order ID",
    "b2b.orders.col.amount": "Amount",
    "b2b.orders.col.order_state": "Order State",
    "b2b.orders.col.fulfillment_state": "Fulfillment",
    "b2b.orders.col.payment_state": "Payment",
    "b2b.orders.col.aftersales_state": "Aftersales",
    "b2b.orders.col.updated_at": "Updated",
    "b2b.orders.col.actions": "Actions",
    "b2b.detail.title": "Order Detail & Status Progress",
    "b2b.detail.select_hint": "Select any order to inspect recorded price/stock snapshots and progress.",
    "b2b.detail.refresh": "Refresh Progress",
    "b2b.detail.issues_notice": "This order has pending confirmation issues awaiting back-office review:",
    "b2b.detail.step.intake": "1. Intake",
    "b2b.detail.step.review": "2. Confirmation",
    "b2b.detail.step.fulfillment": "3. Fulfillment",
    "b2b.detail.step.aftersales": "4. Aftersales",
    "b2b.detail.lines_title": "Order Lines & Recorded Snapshots",
    "b2b.detail.col.line": "#",
    "b2b.detail.col.sku": "SKU / Product",
    "b2b.detail.col.qty": "Qty / Pack",
    "b2b.detail.col.price": "Unit Price",
    "b2b.detail.col.amount": "Line Amount",
    "b2b.detail.col.snapshot": "Availability Snapshot",
    "b2b.state.pending_review": "Pending Review",
    "b2b.state.confirmed": "Confirmed",
    "b2b.state.rejected": "Rejected",
    "b2b.state.cancelled": "Cancelled",
    "b2b.state.unfulfilled": "Unfulfilled",
    "b2b.state.partially_shipped": "Partially Shipped",
    "b2b.state.shipped": "Shipped",
    "b2b.state.unpaid": "Unpaid",
    "b2b.state.authorized": "Authorized",
    "b2b.state.paid": "Paid (Mock)",
    "b2b.state.failed": "Failed",
    "b2b.state.partially_refunded": "Partially Refunded (Mock)",
    "b2b.state.refunded": "Refunded (Mock)",
    "b2b.state.voided": "Voided",
    "b2b.state.none": "None",
    "b2b.state.requested": "Requested",
    "b2b.state.approved": "Approved",
    "b2b.state.closed": "Closed",
    "b2b.issue.out_of_stock": "Out of Stock (out_of_stock)",
    "b2b.issue.unknown": "Stock Unconfirmed (unknown)",
    "b2b.issue.stale": "Stale Stock Snapshot (stale)",
    "b2b.issue.not_for_sale": "Not for Sale (not_for_sale)",
    "b2b.issue.below_minimum": "Below MOQ (below_minimum)",
    "b2b.issue.price_mismatch": "Price Mismatch (price_mismatch)",
    "b2b.issue.price_unavailable": "Price Unavailable (price_unavailable)",
    "b2b.issue.packaging_mismatch": "Packaging Mismatch (packaging_mismatch)",
    "b2b.issue.line_amount_mismatch": "Line Amount Mismatch (line_amount_mismatch)",
    "b2b.issue.total_amount_mismatch": "Total Amount Mismatch (total_amount_mismatch)",
    "b2b.issue.unknown_sku": "Unknown SKU (unknown_sku)",
    "b2b.issue.partial_match": "Partial Match (partial_match)",
    "b2b.issue.shared_stock_item": "Shared Stock Item Review (shared_stock_item)",
    "b2b.msg.added_to_cart": "Added to cart.",
    "b2b.msg.rechecked": "Server quotes and availability verified.",
    "b2b.msg.refreshed": "Data refreshed.",
    "b2b.msg.qty_checked": "Server quantity and availability verified."
  };

  if (i18n && typeof i18n.registerMessages === "function") {
    i18n.registerMessages("zh", MESSAGES_ZH);
    i18n.registerMessages("en", MESSAGES_EN);
  }

  function t(lang, key, fallback) {
    if (i18n && typeof i18n.t === "function") return i18n.t(lang, key, fallback);
    const dict = lang === "en" ? MESSAGES_EN : MESSAGES_ZH;
    return dict[key] || MESSAGES_ZH[key] || fallback || key;
  }

  // ---- Exact BigInt Decimal Helpers (no floating-point drift) ----
  function parseDecimal(raw) {
    const str = String(raw == null ? "" : raw).trim();
    if (!DEC_TEXT_RE.test(str)) {
      throw new Error("Invalid decimal string: " + str);
    }
    const dot = str.indexOf(".");
    if (dot === -1) {
      return { num: BigInt(str), scale: 0 };
    }
    const intPart = str.slice(0, dot);
    const fracPart = str.slice(dot + 1);
    return { num: BigInt(intPart + fracPart), scale: fracPart.length };
  }

  function formatScaled(num, scale) {
    const negative = num < 0n;
    const abs = negative ? -num : num;
    const digits = abs.toString();
    if (scale <= 0) {
      return (negative ? "-" : "") + digits;
    }
    const padded = digits.padStart(scale + 1, "0");
    const intPart = padded.slice(0, padded.length - scale);
    let fracPart = padded.slice(padded.length - scale);
    fracPart = fracPart.replace(/0+$/, "");
    return (negative ? "-" : "") + (fracPart ? intPart + "." + fracPart : intPart);
  }

  function multiplyDecimalByInt(decStr, intStr) {
    const qty = String(intStr == null ? "" : intStr).trim();
    if (!INT_QTY_RE.test(qty)) {
      throw new Error("Invalid positive integer quantity: " + qty);
    }
    const parsed = parseDecimal(decStr);
    return formatScaled(parsed.num * BigInt(qty), parsed.scale);
  }

  function addDecimals(values) {
    if (!Array.isArray(values) || values.length === 0) return "0";
    const parsed = values.map(parseDecimal);
    const maxScale = parsed.reduce((m, p) => (p.scale > m ? p.scale : m), 0);
    let total = 0n;
    for (const p of parsed) {
      const factor = 10n ** BigInt(maxScale - p.scale);
      total += p.num * factor;
    }
    return formatScaled(total, maxScale);
  }

  function formatDisplayMoney(decStr, currency) {
    if (decStr === null || decStr === undefined || decStr === "") return "—";
    const canonical = formatScaled(parseDecimal(decStr).num, parseDecimal(decStr).scale);
    const dot = canonical.indexOf(".");
    let shown = canonical;
    if (dot === -1) shown = canonical + ".00";
    else if (canonical.length - dot - 1 < 2) shown = canonical + "0";
    return currency ? shown + " " + currency : shown;
  }

  // ---- Pure Validation & Payload Helpers ----
  function validatePackQuantity(rawQty, minimumQty) {
    const str = String(rawQty == null ? "" : rawQty).trim();
    if (!INT_QTY_RE.test(str)) {
      return { valid: false, code: "invalid_integer", quantity: null };
    }
    const minStr = String(minimumQty == null ? "1" : minimumQty).trim();
    const minVal = INT_QTY_RE.test(minStr) ? BigInt(minStr) : 1n;
    if (BigInt(str) < minVal) {
      return { valid: false, code: "below_minimum", quantity: str, minimum: minVal.toString() };
    }
    return { valid: true, code: "ok", quantity: str, minimum: minVal.toString() };
  }

  function isPrintable(str) {
    for (let i = 0; i < str.length; i++) {
      const code = str.charCodeAt(i);
      if (code < 0x20 || code === 0x7f) return false;
    }
    return true;
  }

  function validateShippingAddress(addr) {
    const input = addr || {};
    const recipient = String(input.recipient || "").trim();
    const countryCode = String(input.country_code || "").trim().toUpperCase();
    const city = String(input.city || "").trim();
    const addressLine = String(input.address_line || "").trim();
    const errors = {};

    if (!recipient || recipient.length > 100 || !isPrintable(recipient)) {
      errors.recipient = "b2b.addr.err.recipient";
    }
    if (!COUNTRY_CODE_RE.test(countryCode)) {
      errors.country_code = "b2b.addr.err.country_code";
    }
    if (!city || city.length > 100 || !isPrintable(city)) {
      errors.city = "b2b.addr.err.city";
    }
    if (!addressLine || addressLine.length > 200 || !isPrintable(addressLine)) {
      errors.address_line = "b2b.addr.err.address_line";
    }

    return {
      valid: Object.keys(errors).length === 0,
      errors,
      normalized: {
        recipient,
        country_code: countryCode,
        city,
        address_line: addressLine
      }
    };
  }

  function classifyAvailability(item, qtyStr) {
    const qtyCheck = validatePackQuantity(qtyStr, item && item.minimum_quantity);
    if (!item) {
      return { tier: "unavailable", canAdd: false, canSubmit: false, willPendingReview: false, reason: "not_for_sale" };
    }
    const availStatus = (item.availability && item.availability.status) || "unknown";
    if (availStatus === "not_for_sale" || !item.price || !item.price.unit_price) {
      return {
        tier: "unavailable",
        canAdd: false,
        canSubmit: false,
        willPendingReview: false,
        reason: availStatus === "not_for_sale" ? "not_for_sale" : "price_unavailable"
      };
    }
    if (!qtyCheck.valid) {
      return {
        tier: qtyCheck.code,
        canAdd: false,
        canSubmit: false,
        willPendingReview: false,
        reason: qtyCheck.code
      };
    }
    const maxRaw = item.availability && item.availability.max_quantity;
    const exceedsMax = maxRaw !== null && maxRaw !== undefined && INT_QTY_RE.test(String(maxRaw))
      ? BigInt(qtyCheck.quantity) > BigInt(String(maxRaw))
      : (maxRaw === "0");

    if (availStatus === "out_of_stock" || exceedsMax) {
      return {
        tier: "backorder_pending",
        canAdd: true,
        canSubmit: true,
        willPendingReview: true,
        reason: "out_of_stock"
      };
    }
    if (availStatus === "unknown" || availStatus === "stale") {
      return {
        tier: "backorder_pending",
        canAdd: true,
        canSubmit: true,
        willPendingReview: true,
        reason: availStatus
      };
    }
    return {
      tier: "ready",
      canAdd: true,
      canSubmit: true,
      willPendingReview: false,
      reason: null
    };
  }

  function generateOrderNumbers() {
    const now = new Date();
    const ymd = now.toISOString().slice(0, 10).replace(/-/g, "");
    const rand = Math.random().toString(36).slice(2, 8).toUpperCase();
    const ts = now.getTime().toString(36).slice(-4).toUpperCase();
    return {
      externalOrderNo: "B2B-" + ymd + "-" + ts + rand,
      sourceReference: "PORTAL-" + ymd + "-" + ts + rand
    };
  }

  function buildOrderPayload({ externalOrderNo, sourceReference, sourceUpdatedAt, shippingAddress, cartItems }) {
    if (!Array.isArray(cartItems) || cartItems.length < 1 || cartItems.length > 25) {
      throw new Error("Order must include between 1 and 25 distinct SKU lines.");
    }
    const addrCheck = validateShippingAddress(shippingAddress);
    if (!addrCheck.valid) {
      throw new Error("Invalid shipping address.");
    }
    const extNo = String(externalOrderNo || "").trim();
    const srcRef = String(sourceReference || "").trim();
    if (!ID_RE.test(extNo) || !ID_RE.test(srcRef)) {
      throw new Error("Invalid external_order_no or source_reference.");
    }

    const seen = new Set();
    let currency = null;
    const lines = [];
    const lineAmounts = [];

    for (const entry of cartItems) {
      const item = entry.item;
      if (!item || !item.sku || seen.has(item.sku)) {
        throw new Error("Duplicate or invalid SKU in cart.");
      }
      seen.add(item.sku);
      const qtyCheck = validatePackQuantity(entry.quantity, item.minimum_quantity);
      if (!qtyCheck.valid) {
        throw new Error("Invalid quantity or below MOQ for SKU " + item.sku);
      }
      if (!item.price || !item.price.unit_price || !item.price.currency) {
        throw new Error("Missing server quote for SKU " + item.sku);
      }
      if (currency === null) currency = item.price.currency;
      else if (currency !== item.price.currency) {
        throw new Error("Mixed currencies in cart are not permitted.");
      }
      const lineAmount = multiplyDecimalByInt(item.price.unit_price, qtyCheck.quantity);
      lineAmounts.push(lineAmount);
      lines.push({
        sku: item.sku,
        sales_uom: item.sales_uom,
        units_per_pack: String(item.units_per_pack),
        quantity: qtyCheck.quantity,
        unit_price: String(item.price.unit_price),
        line_amount: lineAmount
      });
    }

    return {
      version: 1,
      external_order_no: extNo,
      source_revision: 1,
      source_reference: srcRef,
      source_updated_at: sourceUpdatedAt || new Date().toISOString(),
      currency,
      total_amount: addDecimals(lineAmounts),
      shipping_address: addrCheck.normalized,
      lines
    };
  }

  function isAuthRevokedError(res) {
    if (!res || res.ok) return false;
    return res.httpStatus === 401 || res.httpStatus === 403
      || res.code === "UNAUTHORIZED"
      || res.code === "COMMERCE_FORBIDDEN"
      || res.code === "COMMERCE_ORIGIN_FORBIDDEN"
      || res.code === "CATALOG_NOT_FOUND";
  }

  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === "className") node.className = v;
        else if (k === "textContent") node.textContent = v;
        else if (k === "disabled" || k === "checked" || k === "selected" || k === "readOnly" || k === "required") {
          node[k] = Boolean(v);
        } else if (k.startsWith("on") && typeof v === "function") {
          node.addEventListener(k.slice(2).toLowerCase(), v);
        } else {
          node.setAttribute(k, String(v));
        }
      }
    }
    for (const child of children.flat()) {
      if (child === undefined || child === null || child === false) continue;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function stateBadgeClass(stateVal) {
    if (["confirmed", "shipped", "paid", "approved", "closed", "available"].includes(stateVal)) return "hwb2b-badge hwb2b-badge-ok";
    if (["pending_review", "partially_shipped", "requested", "out_of_stock", "unknown", "stale", "partially_refunded"].includes(stateVal)) return "hwb2b-badge hwb2b-badge-warn";
    if (["rejected", "cancelled", "failed", "voided", "not_for_sale"].includes(stateVal)) return "hwb2b-badge hwb2b-badge-danger";
    if (["unfulfilled", "unpaid", "authorized"].includes(stateVal)) return "hwb2b-badge hwb2b-badge-info";
    return "hwb2b-badge hwb2b-badge-muted";
  }

  function formatIssue(lang, issue) {
    if (!issue) return "";
    const code = typeof issue === "object" ? issue.code : String(issue);
    const lineNo = typeof issue === "object" && issue.line_number ? issue.line_number : null;
    const text = t(lang, "b2b.issue." + code, code);
    if (lineNo !== null) {
      return lang === "en" ? ("Line " + lineNo + ": " + text) : ("第 " + lineNo + " 行：" + text);
    }
    return text;
  }

  // ---- Interactive Portal Controller ----
  function mountB2BPortal(container, bootstrap, options) {
    const opts = options || {};
    const initial = bootstrap || { channelId: "synthetic-b2b", accessState: "allowed" };
    const formatTime = (clientMod && clientMod.formatShanghaiTime) || (v => String(v || "—"));

    const draftNums = generateOrderNumbers();
    const state = {
      lang: i18n ? i18n.detectInitialLang("zh") : "zh",
      channelId: initial.channelId || "synthetic-b2b",
      channelLabel: initial.channelLabel || initial.channelId || "synthetic-b2b",
      userEmail: initial.userEmail || "",
      userLabel: initial.userLabel || initial.userEmail || "",
      isSystemUser: Boolean(initial.isSystemUser),
      accessState: initial.accessState || "allowed", // allowed | denied | disabled | revoked | expired
      deniedCode: initial.deniedCode || null,
      deniedMessage: initial.deniedMessage || null,
      csrfToken: "",
      activeTab: "catalog", // catalog | cart | orders
      loading: false,
      submitting: false,
      feedback: null, // { type: ok|warn|error, text }
      catalogEnabled: true,
      catalogItems: [],
      catalogNextAfter: null,
      catalogSearch: "",
      catalogQtyDraft: {}, // sku -> raw string
      catalogCheckState: {}, // sku -> { checking, error, checkedItem }
      cart: [], // [{ sku, quantity, item, checking, error }]
      address: {
        recipient: "",
        country_code: "CN",
        city: "",
        address_line: ""
      },
      addressErrors: {},
      draftExternalOrderNo: draftNums.externalOrderNo,
      draftSourceReference: draftNums.sourceReference,
      draftIdempotencyKey: clientMod ? clientMod.makeIdempotencyKey("b2b-order") : "b2b-order-1",
      draftSourceUpdatedAt: null,
      lastSubmission: null, // { payload, idempotencyKey, receipt, attempts, duplicateVerified, conflictError }
      orders: [],
      ordersNextAfter: null,
      ordersSearch: "",
      selectedOrderId: null,
      selectedOrder: null,
      loadingDetail: false
    };

    const client = opts.client || clientMod.createCommerceClient({
      prefix: opts.apiPrefix || "/api/business/v1/commerce",
      getCsrfToken: () => state.csrfToken,
      fetch: opts.fetch
    });

    function clearSensitiveState(newAccessState, code, message) {
      state.accessState = newAccessState;
      state.deniedCode = code || null;
      state.deniedMessage = message || null;
      state.csrfToken = "";
      state.catalogItems = [];
      state.catalogNextAfter = null;
      state.catalogQtyDraft = {};
      state.catalogCheckState = {};
      state.cart = [];
      state.orders = [];
      state.ordersNextAfter = null;
      state.selectedOrderId = null;
      state.selectedOrder = null;
      state.lastSubmission = null;
      state.feedback = null;
      render();
    }

    function handlePotentialRevocation(res) {
      if (!isAuthRevokedError(res)) return false;
      const mode = (res.httpStatus === 401 || res.code === "UNAUTHORIZED") ? "expired" : "revoked";
      clearSensitiveState(mode, res.code, res.message);
      return true;
    }

    function setFeedback(type, text) {
      state.feedback = text ? { type, text } : null;
    }

    function rotateDraftIdentity() {
      const nums = generateOrderNumbers();
      state.draftExternalOrderNo = nums.externalOrderNo;
      state.draftSourceReference = nums.sourceReference;
      state.draftIdempotencyKey = client.makeIdempotencyKey("b2b-order");
      state.draftSourceUpdatedAt = null;
    }

    async function loadSessionAndInitialData() {
      if (state.accessState !== "allowed") {
        render();
        return;
      }
      state.loading = true;
      render();

      const sessRes = await client.getOrderSession(state.channelId);
      if (!sessRes.ok) {
        state.loading = false;
        if (!handlePotentialRevocation(sessRes)) {
          setFeedback("error", sessRes.message + " (" + sessRes.code + ")");
          render();
        }
        return;
      }
      state.csrfToken = sessRes.data.csrf_token || "";

      const [catRes, ordRes] = await Promise.all([
        client.getCatalog(state.channelId, { limit: 25 }),
        client.getOrders({ limit: 50 })
      ]);

      state.loading = false;
      if (!catRes.ok) {
        if (!handlePotentialRevocation(catRes)) {
          setFeedback("error", catRes.message + " (" + catRes.code + ")");
          render();
        }
        return;
      }
      if (!ordRes.ok) {
        if (!handlePotentialRevocation(ordRes)) {
          setFeedback("error", ordRes.message + " (" + ordRes.code + ")");
          render();
        }
        return;
      }

      state.catalogEnabled = Boolean(catRes.data.enabled);
      state.catalogItems = Array.isArray(catRes.data.items) ? catRes.data.items : [];
      state.catalogNextAfter = catRes.data.next_after || null;
      for (const item of state.catalogItems) {
        if (!Object.prototype.hasOwnProperty.call(state.catalogQtyDraft, item.sku)) {
          state.catalogQtyDraft[item.sku] = String(item.minimum_quantity || "1");
        }
      }

      state.orders = Array.isArray(ordRes.data.orders) ? ordRes.data.orders : [];
      state.ordersNextAfter = ordRes.data.next_after || null;
      if (state.selectedOrderId) {
        await loadOrderDetail(state.selectedOrderId, { silent: true });
      }
      render();
    }

    async function loadMoreCatalog() {
      if (!state.catalogNextAfter) return;
      const res = await client.getCatalog(state.channelId, { after: state.catalogNextAfter, limit: 25 });
      if (!res.ok) {
        if (!handlePotentialRevocation(res)) {
          setFeedback("error", res.message + " (" + res.code + ")");
          render();
        }
        return;
      }
      const nextItems = Array.isArray(res.data.items) ? res.data.items : [];
      state.catalogItems = state.catalogItems.concat(nextItems);
      state.catalogNextAfter = res.data.next_after || null;
      for (const item of nextItems) {
        if (!Object.prototype.hasOwnProperty.call(state.catalogQtyDraft, item.sku)) {
          state.catalogQtyDraft[item.sku] = String(item.minimum_quantity || "1");
        }
      }
      render();
    }

    async function verifyCatalogSkuQuantity(sku, rawQty) {
      const qtyStr = String(rawQty == null ? "" : rawQty).trim();
      state.catalogQtyDraft[sku] = qtyStr;
      if (!INT_QTY_RE.test(qtyStr)) {
        state.catalogCheckState[sku] = {
          checking: false,
          error: t(state.lang, "b2b.val.invalid_integer")
        };
        render();
        return null;
      }
      state.catalogCheckState[sku] = { checking: true, error: null };
      render();
      const res = await client.getCatalogItem(state.channelId, sku, { quantity: qtyStr });
      if (!res.ok) {
        state.catalogCheckState[sku] = { checking: false, error: res.message };
        if (!handlePotentialRevocation(res)) render();
        return null;
      }
      const updated = res.data;
      state.catalogItems = state.catalogItems.map(it => (it.sku === sku ? updated : it));
      state.catalogCheckState[sku] = { checking: false, error: null, checkedItem: updated };
      setFeedback("ok", t(state.lang, "b2b.msg.qty_checked"));
      render();
      return updated;
    }

    async function addSkuToCart(item) {
      const rawQty = state.catalogQtyDraft[item.sku] || String(item.minimum_quantity || "1");
      const qtyCheck = validatePackQuantity(rawQty, item.minimum_quantity);
      if (!qtyCheck.valid) {
        const msg = qtyCheck.code === "below_minimum"
          ? (t(state.lang, "b2b.val.below_minimum") + " " + qtyCheck.minimum + " " + item.sales_uom)
          : t(state.lang, "b2b.val.invalid_integer");
        state.catalogCheckState[item.sku] = { checking: false, error: msg };
        setFeedback("error", msg);
        render();
        return;
      }

      // Live server check for exact requested pack quantity before adding
      const res = await client.getCatalogItem(state.channelId, item.sku, { quantity: qtyCheck.quantity });
      if (!res.ok) {
        if (!handlePotentialRevocation(res)) {
          setFeedback("error", res.message + " (" + res.code + ")");
          render();
        }
        return;
      }
      const latestItem = res.data;
      state.catalogItems = state.catalogItems.map(it => (it.sku === item.sku ? latestItem : it));
      const cls = classifyAvailability(latestItem, qtyCheck.quantity);
      if (!cls.canAdd) {
        const msg = cls.reason === "below_minimum"
          ? (t(state.lang, "b2b.val.below_minimum") + " " + latestItem.minimum_quantity + " " + latestItem.sales_uom)
          : t(state.lang, "b2b.val.unavailable");
        setFeedback("error", msg);
        render();
        return;
      }

      const existing = state.cart.find(c => c.sku === latestItem.sku);
      if (existing) {
        existing.quantity = qtyCheck.quantity;
        existing.item = latestItem;
        existing.error = null;
      } else {
        state.cart.push({
          sku: latestItem.sku,
          quantity: qtyCheck.quantity,
          item: latestItem,
          checking: false,
          error: null
        });
      }
      // Fresh draft key whenever cart changes after a previous submission
      if (state.lastSubmission) {
        rotateDraftIdentity();
      }
      setFeedback(
        cls.willPendingReview ? "warn" : "ok",
        cls.willPendingReview
          ? (t(state.lang, "b2b.msg.added_to_cart") + " " + t(state.lang, "b2b.val.out_of_stock_notice"))
          : t(state.lang, "b2b.msg.added_to_cart")
      );
      render();
    }

    async function updateCartQuantity(sku, rawQty) {
      const entry = state.cart.find(c => c.sku === sku);
      if (!entry) return;
      entry.quantity = String(rawQty == null ? "" : rawQty).trim();
      if (state.lastSubmission) {
        rotateDraftIdentity();
      }
      const qtyCheck = validatePackQuantity(entry.quantity, entry.item.minimum_quantity);
      if (!qtyCheck.valid) {
        entry.error = qtyCheck.code === "below_minimum"
          ? (t(state.lang, "b2b.val.below_minimum") + " " + qtyCheck.minimum + " " + entry.item.sales_uom)
          : t(state.lang, "b2b.val.invalid_integer");
        render();
        return;
      }
      entry.error = null;
      entry.checking = true;
      render();
      const res = await client.getCatalogItem(state.channelId, sku, { quantity: qtyCheck.quantity });
      entry.checking = false;
      if (!res.ok) {
        if (!handlePotentialRevocation(res)) {
          entry.error = res.message;
          render();
        }
        return;
      }
      entry.item = res.data;
      state.catalogItems = state.catalogItems.map(it => (it.sku === sku ? res.data : it));
      render();
    }

    async function recheckAllCartItems() {
      for (const entry of state.cart) {
        const qtyCheck = validatePackQuantity(entry.quantity, entry.item.minimum_quantity);
        if (!qtyCheck.valid) continue;
        entry.checking = true;
      }
      render();
      for (const entry of state.cart) {
        const qtyCheck = validatePackQuantity(entry.quantity, entry.item.minimum_quantity);
        if (!qtyCheck.valid) {
          entry.checking = false;
          continue;
        }
        const res = await client.getCatalogItem(state.channelId, entry.sku, { quantity: qtyCheck.quantity });
        entry.checking = false;
        if (!res.ok) {
          if (handlePotentialRevocation(res)) return;
          entry.error = res.message;
        } else {
          entry.item = res.data;
          entry.error = null;
        }
      }
      setFeedback("ok", t(state.lang, "b2b.msg.rechecked"));
      render();
    }

    async function loadOrders() {
      const res = await client.getOrders({ limit: 50 });
      if (!res.ok) {
        if (!handlePotentialRevocation(res)) {
          setFeedback("error", res.message + " (" + res.code + ")");
          render();
        }
        return;
      }
      state.orders = Array.isArray(res.data.orders) ? res.data.orders : [];
      state.ordersNextAfter = res.data.next_after || null;
      render();
    }

    async function loadMoreOrders() {
      if (!state.ordersNextAfter) return;
      const res = await client.getOrders({ after: state.ordersNextAfter, limit: 50 });
      if (!res.ok) {
        if (!handlePotentialRevocation(res)) {
          setFeedback("error", res.message + " (" + res.code + ")");
          render();
        }
        return;
      }
      state.orders = state.orders.concat(Array.isArray(res.data.orders) ? res.data.orders : []);
      state.ordersNextAfter = res.data.next_after || null;
      render();
    }

    async function loadOrderDetail(orderId, { silent = false } = {}) {
      state.selectedOrderId = orderId;
      state.loadingDetail = true;
      if (!silent) render();
      const res = await client.getOrder(orderId);
      state.loadingDetail = false;
      if (!res.ok) {
        if (res.httpStatus === 401 || res.httpStatus === 403) {
          handlePotentialRevocation(res);
          return;
        }
        state.selectedOrder = null;
        if (!silent) {
          setFeedback("error", res.message + " (" + res.code + ")");
          render();
        }
        return;
      }
      state.selectedOrder = res.data;
      render();
    }

    async function submitOrderApplication() {
      if (state.submitting) return;
      if (state.cart.length === 0) {
        setFeedback("error", t(state.lang, "b2b.cart.empty"));
        render();
        return;
      }
      const addrCheck = validateShippingAddress(state.address);
      state.addressErrors = addrCheck.errors;
      if (!addrCheck.valid) {
        setFeedback("error", t(state.lang, "b2b.addr.preview_empty"));
        render();
        return;
      }

      // Ensure every cart line passes packaging/MOQ and has a valid server price
      for (const entry of state.cart) {
        const cls = classifyAvailability(entry.item, entry.quantity);
        if (!cls.canSubmit) {
          setFeedback("error", t(state.lang, "b2b.cart.blocked_banner"));
          render();
          return;
        }
      }

      if (!state.draftSourceUpdatedAt) {
        state.draftSourceUpdatedAt = new Date().toISOString();
      }
      let payload;
      try {
        payload = buildOrderPayload({
          externalOrderNo: state.draftExternalOrderNo,
          sourceReference: state.draftSourceReference,
          sourceUpdatedAt: state.draftSourceUpdatedAt,
          shippingAddress: addrCheck.normalized,
          cartItems: state.cart
        });
      } catch (err) {
        setFeedback("error", String(err && err.message ? err.message : err));
        render();
        return;
      }

      state.submitting = true;
      render();
      const idempotencyKey = state.draftIdempotencyKey;
      const res = await client.submitOrder(state.channelId, payload, idempotencyKey);
      state.submitting = false;

      if (!res.ok) {
        if (handlePotentialRevocation(res)) return;
        if (res.httpStatus === 409) {
          setFeedback("error", t(state.lang, "b2b.receipt.conflict_msg") + " (" + res.code + ")");
        } else {
          setFeedback("error", res.message + " (" + res.code + ")");
        }
        render();
        return;
      }

      const receipt = res.data;
      const prevSub = state.lastSubmission;
      if (prevSub && prevSub.idempotencyKey === idempotencyKey && prevSub.receipt && prevSub.receipt.order_id === receipt.order_id) {
        prevSub.attempts += 1;
        prevSub.duplicateVerified = true;
        prevSub.receipt = receipt;
        setFeedback(
          "ok",
          t(state.lang, "b2b.receipt.dup_verified") + prevSub.attempts + (state.lang === "en" ? ")" : "）")
        );
      } else {
        state.lastSubmission = {
          payload,
          idempotencyKey,
          receipt,
          attempts: 1,
          duplicateVerified: false,
          conflictError: null
        };
        const hasIssues = Array.isArray(receipt.issues) && receipt.issues.length > 0;
        setFeedback(
          hasIssues ? "warn" : "ok",
          hasIssues ? t(state.lang, "b2b.receipt.title_issues") : t(state.lang, "b2b.receipt.title_ok")
        );
      }
      await loadOrders();
      render();
    }

    async function resendLastSubmission() {
      if (!state.lastSubmission || state.submitting) return;
      state.submitting = true;
      render();
      const { payload, idempotencyKey, receipt } = state.lastSubmission;
      const res = await client.submitOrder(state.channelId, payload, idempotencyKey);
      state.submitting = false;
      if (!res.ok) {
        if (handlePotentialRevocation(res)) return;
        state.lastSubmission.conflictError = res.message + " (" + res.code + ")";
        setFeedback("error", state.lastSubmission.conflictError);
        render();
        return;
      }
      const nextReceipt = res.data;
      state.lastSubmission.attempts += 1;
      state.lastSubmission.duplicateVerified = (nextReceipt.order_id === receipt.order_id);
      state.lastSubmission.receipt = nextReceipt;
      setFeedback(
        "ok",
        t(state.lang, "b2b.receipt.dup_verified") + state.lastSubmission.attempts + (state.lang === "en" ? ")" : "）")
      );
      await loadOrders();
      render();
    }

    function startNewOrder() {
      state.cart = [];
      state.lastSubmission = null;
      state.addressErrors = {};
      rotateDraftIdentity();
      setFeedback(null, "");
      render();
    }

    // ---- Renderers ----
    function renderAccessBlocked() {
      const L = state.lang;
      let titleKey = "b2b.denied.title";
      let bodyKey = "b2b.denied.body";
      if (state.accessState === "disabled") {
        titleKey = "b2b.disabled.title";
        bodyKey = "b2b.disabled.body";
      } else if (state.accessState === "revoked") {
        titleKey = "b2b.revoked.title";
        bodyKey = "b2b.revoked.body";
      } else if (state.accessState === "expired") {
        titleKey = "b2b.expired.title";
        bodyKey = "b2b.expired.body";
      }

      const actions = [];
      if (state.isSystemUser) {
        actions.push(el("a", { className: "hwb2b-btn hwb2b-btn-primary", href: "/desk/hardware-workbench?view=commerce", textContent: t(L, "b2b.go_admin") }));
      }
      actions.push(el("a", { className: "hwb2b-btn", href: "/login?redirect-to=/b2b-order", textContent: t(L, "b2b.go_login") }));

      return el(
        "div",
        {
          className: "hwb2b-state-box is-denied",
          role: "alert",
          "data-access-state": state.accessState,
          "data-denied-code": state.deniedCode || ""
        },
        el("h2", { textContent: t(L, titleKey) }),
        el("p", { textContent: t(L, bodyKey) }),
        state.deniedCode
          ? el("p", { className: "hwb2b-mono", textContent: state.deniedCode + (state.deniedMessage ? " — " + state.deniedMessage : "") })
          : null,
        el("div", { className: "hwb2b-receipt-actions", style: "justify-content:center" }, ...actions)
      );
    }

    function renderCatalogTab() {
      const L = state.lang;
      const filtered = state.catalogItems.filter(item => {
        if (!state.catalogSearch) return true;
        const q = state.catalogSearch.toLowerCase();
        return String(item.sku || "").toLowerCase().includes(q)
          || String(item.label || "").toLowerCase().includes(q);
      });

      const children = [
        el(
          "div",
          { className: "hwb2b-card-head" },
          el("h2", { textContent: t(L, "b2b.catalog.title") }),
          el("input", {
            type: "search",
            className: "hwb2b-input",
            id: "hwb2b-catalog-search",
            value: state.catalogSearch,
            placeholder: t(L, "b2b.catalog.search_placeholder"),
            "aria-label": t(L, "b2b.catalog.search_placeholder"),
            onInput: ev => {
              state.catalogSearch = ev.target.value;
              render();
            }
          })
        )
      ];

      if (!state.catalogEnabled) {
        children.push(el("div", { className: "hwb2b-inline-msg is-warn", textContent: t(L, "b2b.catalog.paused") }));
      } else if (filtered.length === 0) {
        children.push(el("div", { className: "hwb2b-state-box", textContent: t(L, "b2b.catalog.empty") }));
      } else {
        const cards = filtered.map(item => {
          const rawQty = state.catalogQtyDraft[item.sku] !== undefined
            ? state.catalogQtyDraft[item.sku]
            : String(item.minimum_quantity || "1");
          const checkState = state.catalogCheckState[item.sku] || {};
          const cls = classifyAvailability(item, rawQty);
          const avail = item.availability || {};
          const availStatus = avail.status || "unknown";
          const price = item.price;

          let subtotalText = "—";
          let stockUnitsText = "—";
          if (INT_QTY_RE.test(rawQty)) {
            if (price && price.unit_price) {
              subtotalText = formatDisplayMoney(multiplyDecimalByInt(price.unit_price, rawQty), price.currency);
            }
            if (item.units_per_pack) {
              stockUnitsText = multiplyDecimalByInt(String(item.units_per_pack), rawQty) + " " + (item.stock_uom || "");
            }
          }

          let noticeEl = null;
          if (checkState.error) {
            noticeEl = el("div", { className: "hwb2b-inline-msg is-error", "data-sku-error": item.sku, textContent: checkState.error });
          } else if (cls.tier === "invalid_integer") {
            noticeEl = el("div", { className: "hwb2b-inline-msg is-error", "data-sku-error": item.sku, textContent: t(L, "b2b.val.invalid_integer") });
          } else if (cls.tier === "below_minimum") {
            noticeEl = el("div", {
              className: "hwb2b-inline-msg is-error",
              "data-sku-error": item.sku,
              textContent: t(L, "b2b.val.below_minimum") + " " + item.minimum_quantity + " " + item.sales_uom
            });
          } else if (cls.tier === "unavailable") {
            noticeEl = el("div", { className: "hwb2b-inline-msg is-error", "data-sku-error": item.sku, textContent: t(L, "b2b.val.unavailable") });
          } else if (cls.tier === "backorder_pending") {
            const noticeKey = cls.reason === "unknown"
              ? "b2b.val.unknown_notice"
              : (cls.reason === "stale" ? "b2b.val.stale_notice" : "b2b.val.out_of_stock_notice");
            noticeEl = el("div", { className: "hwb2b-inline-msg is-warn", "data-sku-warn": item.sku, textContent: t(L, noticeKey) });
          }

          return el(
            "article",
            { className: "hwb2b-sku-card", "data-sku-card": item.sku },
            el(
              "div",
              { className: "hwb2b-sku-top" },
              el(
                "div",
                null,
                el("h3", { className: "hwb2b-sku-title", textContent: item.label || item.sku }),
                el("div", { className: "hwb2b-mono", textContent: item.sku })
              ),
              el("span", {
                className: stateBadgeClass(availStatus),
                "data-sku-avail": availStatus,
                textContent: t(L, "b2b.avail." + availStatus, availStatus)
              })
            ),
            el(
              "div",
              { className: "hwb2b-price-box" },
              el("div", {
                className: "hwb2b-price-main",
                "data-sku-price": price ? price.unit_price : "",
                textContent: price
                  ? (price.unit_price + " " + price.currency + " / " + (price.uom || item.sales_uom))
                  : t(L, "b2b.catalog.price_none")
              }),
              price
                ? el("div", {
                    className: "hwb2b-price-meta",
                    textContent: t(L, "b2b.catalog.price_source." + price.source, price.source)
                      + (price.valid_from ? (" · " + t(L, "b2b.catalog.price_valid") + ": " + price.valid_from + (price.valid_upto ? (" ~ " + price.valid_upto) : "+")) : "")
                  })
                : null
            ),
            el(
              "div",
              { className: "hwb2b-kv-list" },
              el("div", { className: "hwb2b-kv-item" },
                el("span", { textContent: t(L, "b2b.catalog.pack_spec") }),
                el("strong", { textContent: "1 " + item.sales_uom + " = " + item.units_per_pack + " " + item.stock_uom })
              ),
              el("div", { className: "hwb2b-kv-item" },
                el("span", { textContent: t(L, "b2b.catalog.moq") }),
                el("strong", { textContent: item.minimum_quantity + " " + item.sales_uom })
              ),
              el("div", { className: "hwb2b-kv-item" },
                el("span", { textContent: t(L, "b2b.avail.max_qty") }),
                el("strong", {
                  "data-sku-max": avail.max_quantity != null ? String(avail.max_quantity) : "",
                  textContent: avail.max_quantity != null ? (avail.max_quantity + " " + item.sales_uom) : "—"
                })
              ),
              el("div", { className: "hwb2b-kv-item" },
                el("span", { textContent: t(L, "b2b.catalog.observed_at") }),
                el("strong", { textContent: formatTime(avail.observed_at) })
              )
            ),
            el(
              "div",
              { className: "hwb2b-qty-row" },
              el("label", {
                htmlFor: "hwb2b-qty-" + item.sku,
                style: "font-size:12px;font-weight:600;",
                textContent: t(L, "b2b.catalog.qty_label") + " (" + item.sales_uom + ")"
              }),
              el("input", {
                id: "hwb2b-qty-" + item.sku,
                type: "text",
                inputMode: "numeric",
                className: "hwb2b-input hwb2b-qty-input" + ((cls.tier === "invalid_integer" || cls.tier === "below_minimum") ? " is-invalid" : ""),
                "data-sku-qty": item.sku,
                value: rawQty,
                onInput: ev => {
                  state.catalogQtyDraft[item.sku] = ev.target.value;
                  if (state.catalogCheckState[item.sku]) state.catalogCheckState[item.sku].error = null;
                  render();
                }
              }),
              el("button", {
                type: "button",
                className: "hwb2b-btn hwb2b-btn-sm",
                "data-sku-check": item.sku,
                disabled: Boolean(checkState.checking),
                textContent: t(L, "b2b.catalog.check_btn"),
                onClick: () => verifyCatalogSkuQuantity(item.sku, state.catalogQtyDraft[item.sku])
              })
            ),
            el(
              "div",
              { className: "hwb2b-price-meta" },
              t(L, "b2b.catalog.stock_units_preview") + ": " + stockUnitsText + " · "
                + t(L, "b2b.catalog.subtotal_preview") + ": " + subtotalText
            ),
            noticeEl,
            el(
              "button",
              {
                type: "button",
                className: cls.willPendingReview ? "hwb2b-btn hwb2b-btn-warn" : "hwb2b-btn hwb2b-btn-primary",
                "data-sku-add": item.sku,
                disabled: !cls.canAdd || Boolean(checkState.checking),
                textContent: cls.willPendingReview ? t(L, "b2b.catalog.add_pending_btn") : t(L, "b2b.catalog.add_btn"),
                onClick: () => addSkuToCart(item)
              }
            )
          );
        });
        children.push(el("div", { className: "hwb2b-catalog-grid" }, ...cards));
        if (state.catalogNextAfter) {
          children.push(
            el("div", { style: "margin-top:14px;text-align:center;" },
              el("button", {
                type: "button",
                className: "hwb2b-btn",
                textContent: t(L, "b2b.catalog.load_more"),
                onClick: loadMoreCatalog
              })
            )
          );
        }
      }

      return el("section", { className: "hwb2b-card", id: "hwb2b-catalog-section" }, ...children);
    }

    function renderSubmissionReceipt() {
      const sub = state.lastSubmission;
      if (!sub) return null;
      const L = state.lang;
      const receipt = sub.receipt;
      const issues = Array.isArray(receipt.issues) ? receipt.issues : [];
      const hasIssues = issues.length > 0;

      return el(
        "section",
        {
          className: "hwb2b-receipt-card" + (hasIssues ? " has-issues" : ""),
          id: "hwb2b-receipt-card",
          "data-receipt-order-id": receipt.order_id,
          "data-receipt-issues": String(issues.length),
          "data-duplicate-verified": sub.duplicateVerified ? "true" : "false"
        },
        el("h3", {
          style: "margin:0 0 10px;font-size:16px;",
          textContent: hasIssues ? t(L, "b2b.receipt.title_issues") : t(L, "b2b.receipt.title_ok")
        }),
        el(
          "div",
          { className: "hwb2b-detail-grid" },
          el("div", { className: "hwb2b-detail-kv" },
            el("span", { textContent: t(L, "b2b.receipt.order_id") }),
            el("strong", { className: "hwb2b-mono", id: "hwb2b-receipt-order-id", textContent: receipt.order_id })
          ),
          el("div", { className: "hwb2b-detail-kv" },
            el("span", { textContent: t(L, "b2b.receipt.ext_no") }),
            el("strong", { className: "hwb2b-mono", id: "hwb2b-receipt-ext-no", textContent: sub.payload.external_order_no })
          ),
          el("div", { className: "hwb2b-detail-kv" },
            el("span", { textContent: t(L, "b2b.receipt.revision") }),
            el("strong", { textContent: "R" + receipt.source_revision })
          ),
          el("div", { className: "hwb2b-detail-kv" },
            el("span", { textContent: t(L, "b2b.receipt.state") }),
            el("strong", { textContent: t(L, "b2b.state." + receipt.initial_state, receipt.initial_state) })
          )
        ),
        hasIssues
          ? el(
              "div",
              { className: "hwb2b-inline-msg is-warn", id: "hwb2b-receipt-issues-box" },
              el("strong", { textContent: t(L, "b2b.receipt.issues_label") + ": " }),
              el("span", { textContent: issues.map(i => formatIssue(L, i)).join("；") })
            )
          : null,
        sub.duplicateVerified
          ? el("div", {
              className: "hwb2b-inline-msg is-ok",
              id: "hwb2b-duplicate-banner",
              style: "margin-top:8px;",
              textContent: t(L, "b2b.receipt.dup_verified") + sub.attempts + (L === "en" ? ")" : "）")
            })
          : null,
        el(
          "div",
          { className: "hwb2b-receipt-actions" },
          el("button", {
            type: "button",
            className: "hwb2b-btn",
            id: "hwb2b-resend-order-btn",
            disabled: state.submitting,
            textContent: t(L, "b2b.receipt.resend_btn"),
            onClick: resendLastSubmission
          }),
          el("button", {
            type: "button",
            className: "hwb2b-btn hwb2b-btn-primary",
            id: "hwb2b-receipt-view-btn",
            textContent: t(L, "b2b.receipt.view_order_btn"),
            onClick: async () => {
              state.activeTab = "orders";
              await loadOrderDetail(receipt.order_id);
              render();
            }
          }),
          el("button", {
            type: "button",
            className: "hwb2b-btn",
            id: "hwb2b-new-order-btn",
            textContent: t(L, "b2b.receipt.new_order_btn"),
            onClick: startNewOrder
          })
        )
      );
    }

    function renderCartTab() {
      const L = state.lang;
      const receiptNode = renderSubmissionReceipt();

      let hasPendingStock = false;
      let hasBlockingError = false;
      let cartCurrency = null;
      const validLineAmounts = [];

      const cartRows = state.cart.map(entry => {
        const cls = classifyAvailability(entry.item, entry.quantity);
        if (cls.willPendingReview) hasPendingStock = true;
        if (!cls.canSubmit || entry.error) hasBlockingError = true;
        const price = entry.item.price;
        if (price && price.currency) cartCurrency = price.currency;
        let lineAmt = null;
        if (price && price.unit_price && INT_QTY_RE.test(entry.quantity)) {
          lineAmt = multiplyDecimalByInt(price.unit_price, entry.quantity);
          validLineAmounts.push(lineAmt);
        }
        const availStatus = (entry.item.availability && entry.item.availability.status) || "unknown";
        return el(
          "tr",
          { "data-cart-sku": entry.sku },
          el("td", { className: "hwb2b-wrap" },
            el("div", { style: "font-weight:600;", textContent: entry.item.label || entry.sku }),
            el("div", { className: "hwb2b-mono", textContent: entry.sku })
          ),
          el("td", null,
            el("div", { textContent: "1 " + entry.item.sales_uom + " = " + entry.item.units_per_pack + " " + entry.item.stock_uom }),
            el("div", { className: "hwb2b-mono", textContent: t(L, "b2b.catalog.moq") + ": " + entry.item.minimum_quantity })
          ),
          el("td", null,
            el("input", {
              type: "text",
              inputMode: "numeric",
              className: "hwb2b-input hwb2b-qty-input" + ((!cls.canSubmit || entry.error) ? " is-invalid" : ""),
              "data-cart-qty": entry.sku,
              value: entry.quantity,
              onChange: ev => updateCartQuantity(entry.sku, ev.target.value)
            }),
            entry.error ? el("div", { className: "hwb2b-field-err", textContent: entry.error }) : null
          ),
          el("td", { className: "hwb2b-mono" },
            price ? (price.unit_price + " " + price.currency) : "—"
          ),
          el("td", { className: "hwb2b-mono", "data-cart-amount": entry.sku },
            lineAmt ? formatDisplayMoney(lineAmt, price.currency) : "—"
          ),
          el("td", null,
            el("span", {
              className: stateBadgeClass(cls.willPendingReview ? (cls.reason || availStatus) : availStatus),
              textContent: cls.canSubmit
                ? t(L, "b2b.avail." + (cls.willPendingReview ? (cls.reason || availStatus) : "available"))
                : t(L, "b2b.val." + (cls.reason || "unavailable"))
            })
          ),
          el("td", null,
            el("button", {
              type: "button",
              className: "hwb2b-btn hwb2b-btn-danger hwb2b-btn-sm",
              "data-cart-remove": entry.sku,
              textContent: t(L, "b2b.cart.remove"),
              onClick: () => {
                state.cart = state.cart.filter(c => c.sku !== entry.sku);
                if (state.lastSubmission) rotateDraftIdentity();
                render();
              }
            })
          )
        );
      });

      const cartTotalStr = validLineAmounts.length > 0 ? addDecimals(validLineAmounts) : "0";
      const addrCheck = validateShippingAddress(state.address);

      const leftCard = el(
        "section",
        { className: "hwb2b-card", id: "hwb2b-cart-items-card" },
        el(
          "div",
          { className: "hwb2b-card-head" },
          el("h2", { textContent: t(L, "b2b.cart.title") }),
          state.cart.length > 0
            ? el("div", { className: "hwb2b-toolbar", style: "margin-bottom:0;" },
                el("button", {
                  type: "button",
                  className: "hwb2b-btn hwb2b-btn-sm",
                  id: "hwb2b-recheck-cart-btn",
                  textContent: t(L, "b2b.cart.recheck_all"),
                  onClick: recheckAllCartItems
                }),
                el("button", {
                  type: "button",
                  className: "hwb2b-btn hwb2b-btn-danger hwb2b-btn-sm",
                  id: "hwb2b-clear-cart-btn",
                  textContent: t(L, "b2b.cart.clear"),
                  onClick: startNewOrder
                })
              )
            : null
        ),
        hasBlockingError
          ? el("div", { className: "hwb2b-inline-msg is-error", style: "margin-bottom:10px;", textContent: t(L, "b2b.cart.blocked_banner") })
          : null,
        (!hasBlockingError && hasPendingStock)
          ? el("div", { className: "hwb2b-inline-msg is-warn", id: "hwb2b-cart-pending-banner", style: "margin-bottom:10px;", textContent: t(L, "b2b.cart.pending_banner") })
          : null,
        state.cart.length === 0
          ? el("div", { className: "hwb2b-state-box", textContent: t(L, "b2b.cart.empty") })
          : el(
              "div",
              { className: "hwb2b-table-wrap" },
              el(
                "table",
                { className: "hwb2b-table", id: "hwb2b-cart-table" },
                el("thead", null, el("tr", null,
                  el("th", { textContent: t(L, "b2b.cart.col.sku") }),
                  el("th", { textContent: t(L, "b2b.cart.col.pack") }),
                  el("th", { textContent: t(L, "b2b.cart.col.qty") }),
                  el("th", { textContent: t(L, "b2b.cart.col.price") }),
                  el("th", { textContent: t(L, "b2b.cart.col.amount") }),
                  el("th", { textContent: t(L, "b2b.cart.col.status") }),
                  el("th", { textContent: t(L, "b2b.cart.col.actions") })
                )),
                el("tbody", null, ...cartRows)
              )
            )
      );

      function addrField(fieldKey, labelKey, placeholderKey, fullWidth) {
        const errKey = state.addressErrors[fieldKey];
        return el(
          "div",
          { className: "hwb2b-field" + (fullWidth ? " is-full" : "") },
          el("label", { htmlFor: "hwb2b-addr-" + fieldKey, textContent: t(L, labelKey) }),
          el("input", {
            id: "hwb2b-addr-" + fieldKey,
            type: "text",
            className: "hwb2b-input" + (errKey ? " is-invalid" : ""),
            value: state.address[fieldKey] || "",
            placeholder: t(L, placeholderKey),
            onInput: ev => {
              state.address[fieldKey] = fieldKey === "country_code" ? ev.target.value.toUpperCase() : ev.target.value;
              delete state.addressErrors[fieldKey];
              if (state.lastSubmission) rotateDraftIdentity();
              render();
            }
          }),
          errKey ? el("div", { className: "hwb2b-field-err", "data-addr-err": fieldKey, textContent: t(L, errKey) }) : null
        );
      }

      const rightCard = el(
        "section",
        { className: "hwb2b-card", id: "hwb2b-checkout-card" },
        el("div", { className: "hwb2b-card-head" }, el("h2", { textContent: t(L, "b2b.addr.title") })),
        el(
          "div",
          { className: "hwb2b-form-grid" },
          addrField("recipient", "b2b.addr.recipient", "b2b.addr.recipient_placeholder", false),
          addrField("country_code", "b2b.addr.country_code", "b2b.addr.country_placeholder", false),
          addrField("city", "b2b.addr.city", "b2b.addr.city_placeholder", true),
          addrField("address_line", "b2b.addr.address_line", "b2b.addr.address_placeholder", true)
        ),
        el(
          "div",
          { className: "hwb2b-address-preview", id: "hwb2b-address-preview" },
          el("div", { style: "font-size:12px;font-weight:600;color:#475569;margin-bottom:4px;", textContent: t(L, "b2b.addr.preview_title") }),
          addrCheck.valid
            ? el("div", {
                textContent: addrCheck.normalized.recipient + " · " + addrCheck.normalized.country_code
                  + " / " + addrCheck.normalized.city + " · " + addrCheck.normalized.address_line
              })
            : el("div", { style: "color:#64748b;", textContent: t(L, "b2b.addr.preview_empty") })
        ),
        el(
          "div",
          { style: "margin-top:14px;padding-top:12px;border-top:1px solid #e2e8f0;" },
          el("div", { className: "hwb2b-summary-row" },
            el("span", { textContent: t(L, "b2b.order_meta.ext_no") }),
            el("span", { className: "hwb2b-mono", id: "hwb2b-draft-ext-no", textContent: state.draftExternalOrderNo })
          ),
          el("div", { className: "hwb2b-summary-row" },
            el("span", { textContent: t(L, "b2b.cart.lines_count") }),
            el("strong", { textContent: String(state.cart.length) })
          ),
          el("div", { className: "hwb2b-summary-row hwb2b-summary-total" },
            el("span", { textContent: t(L, "b2b.cart.total_amount") }),
            el("span", {
              id: "hwb2b-cart-total",
              textContent: state.cart.length > 0 ? formatDisplayMoney(cartTotalStr, cartCurrency || "CNY") : "—"
            })
          ),
          el("p", { style: "font-size:12px;color:#64748b;margin:8px 0 12px;", textContent: t(L, "b2b.submit.no_real_pay") }),
          el("button", {
            type: "button",
            id: "hwb2b-submit-order-btn",
            className: hasPendingStock ? "hwb2b-btn hwb2b-btn-warn" : "hwb2b-btn hwb2b-btn-primary",
            style: "width:100%;",
            disabled: state.submitting || state.cart.length === 0 || hasBlockingError,
            textContent: state.submitting ? t(L, "b2b.submit.submitting") : t(L, "b2b.submit.btn"),
            onClick: submitOrderApplication
          })
        )
      );

      return el(
        "div",
        { id: "hwb2b-cart-section" },
        receiptNode,
        el("div", { className: "hwb2b-cart-layout" }, leftCard, rightCard)
      );
    }

    function renderOrderDetailCard() {
      const L = state.lang;
      if (state.loadingDetail) {
        return el("section", { className: "hwb2b-card" }, el("div", { className: "hwb2b-state-box", textContent: t(L, "b2b.loading") }));
      }
      if (!state.selectedOrder) {
        return el("section", { className: "hwb2b-card" }, el("div", { className: "hwb2b-state-box", textContent: t(L, "b2b.detail.select_hint") }));
      }
      const ord = state.selectedOrder;
      const issues = Array.isArray(ord.issues) ? ord.issues : [];

      const reviewClass = ord.order_state === "confirmed"
        ? "is-done"
        : (ord.order_state === "rejected" || ord.order_state === "cancelled"
          ? "is-danger"
          : (issues.length > 0 ? "is-warn" : "is-active"));
      const fulfillClass = ord.fulfillment_state === "shipped"
        ? "is-done"
        : (ord.fulfillment_state === "partially_shipped"
          ? "is-active"
          : (ord.fulfillment_state === "cancelled" ? "is-danger" : ""));
      const afterClass = ord.aftersales_state === "closed"
        ? "is-done"
        : (ord.aftersales_state !== "none" ? "is-warn" : "");

      const lineRows = (ord.lines || []).map(line => {
        const snap = line.availability || null;
        const snapText = snap
          ? (t(L, "b2b.avail." + snap.status, snap.status) + (snap.observed_at ? (" · " + formatTime(snap.observed_at)) : ""))
          : "—";
        return el(
          "tr",
          null,
          el("td", { textContent: String(line.line_number) }),
          el("td", { className: "hwb2b-wrap" },
            el("div", { style: "font-weight:600;", textContent: line.label || line.sku }),
            el("div", { className: "hwb2b-mono", textContent: line.sku })
          ),
          el("td", null,
            el("div", { textContent: line.quantity + " " + line.sales_uom }),
            line.submitted_units_per_pack
              ? el("div", { className: "hwb2b-mono", textContent: "× " + line.submitted_units_per_pack })
              : null
          ),
          el("td", { className: "hwb2b-mono", textContent: line.unit_price + " " + ord.currency }),
          el("td", { className: "hwb2b-mono", textContent: line.line_amount + " " + ord.currency }),
          el("td", { className: "hwb2b-wrap", textContent: snapText })
        );
      });

      return el(
        "section",
        { className: "hwb2b-card", id: "hwb2b-order-detail", "data-detail-order-id": ord.id },
        el(
          "div",
          { className: "hwb2b-card-head" },
          el("h3", { textContent: t(L, "b2b.detail.title") + " · " + ord.external_order_no }),
          el("button", {
            type: "button",
            className: "hwb2b-btn hwb2b-btn-sm",
            id: "hwb2b-refresh-detail-btn",
            textContent: t(L, "b2b.detail.refresh"),
            onClick: () => loadOrderDetail(ord.id)
          })
        ),
        el(
          "div",
          { className: "hwb2b-stepper" },
          el("div", { className: "hwb2b-step is-done" },
            el("span", { textContent: t(L, "b2b.detail.step.intake") }),
            el("strong", { textContent: "R" + ord.source_revision + " · " + formatTime(ord.created_at) })
          ),
          el("div", { className: "hwb2b-step " + reviewClass },
            el("span", { textContent: t(L, "b2b.detail.step.review") }),
            el("strong", { id: "hwb2b-detail-order-state", textContent: t(L, "b2b.state." + ord.order_state, ord.order_state) })
          ),
          el("div", { className: "hwb2b-step " + fulfillClass },
            el("span", { textContent: t(L, "b2b.detail.step.fulfillment") }),
            el("strong", { textContent: t(L, "b2b.state." + ord.fulfillment_state, ord.fulfillment_state) })
          ),
          el("div", { className: "hwb2b-step " + afterClass },
            el("span", { textContent: t(L, "b2b.detail.step.aftersales") }),
            el("strong", { textContent: t(L, "b2b.state." + ord.aftersales_state, ord.aftersales_state) })
          )
        ),
        issues.length > 0
          ? el("div", { className: "hwb2b-inline-msg is-warn", id: "hwb2b-detail-issues", style: "margin-bottom:12px;" },
              el("strong", { textContent: t(L, "b2b.detail.issues_notice") + " " }),
              el("span", { textContent: issues.map(i => formatIssue(L, i)).join("；") })
            )
          : null,
        el(
          "div",
          { className: "hwb2b-detail-grid" },
          el("div", { className: "hwb2b-detail-kv" }, el("span", { textContent: t(L, "b2b.orders.col.order_id") }), el("strong", { className: "hwb2b-mono", textContent: ord.id })),
          el("div", { className: "hwb2b-detail-kv" }, el("span", { textContent: t(L, "b2b.orders.col.amount") }), el("strong", { textContent: formatDisplayMoney(ord.total_amount, ord.currency) })),
          el("div", { className: "hwb2b-detail-kv" }, el("span", { textContent: t(L, "b2b.orders.col.payment_state") }), el("strong", { textContent: t(L, "b2b.state." + ord.payment_state, ord.payment_state) })),
          el("div", { className: "hwb2b-detail-kv" }, el("span", { textContent: t(L, "b2b.orders.col.updated_at") }), el("strong", { textContent: formatTime(ord.updated_at) }))
        ),
        el("h3", { style: "margin:0 0 8px;font-size:14px;", textContent: t(L, "b2b.detail.lines_title") }),
        el(
          "div",
          { className: "hwb2b-table-wrap" },
          el(
            "table",
            { className: "hwb2b-table" },
            el("thead", null, el("tr", null,
              el("th", { textContent: t(L, "b2b.detail.col.line") }),
              el("th", { textContent: t(L, "b2b.detail.col.sku") }),
              el("th", { textContent: t(L, "b2b.detail.col.qty") }),
              el("th", { textContent: t(L, "b2b.detail.col.price") }),
              el("th", { textContent: t(L, "b2b.detail.col.amount") }),
              el("th", { textContent: t(L, "b2b.detail.col.snapshot") })
            )),
            el("tbody", null, ...lineRows)
          )
        )
      );
    }

    function renderOrdersTab() {
      const L = state.lang;
      const filtered = state.orders.filter(ord => {
        if (!state.ordersSearch) return true;
        const q = state.ordersSearch.toLowerCase();
        return String(ord.id || "").toLowerCase().includes(q)
          || String(ord.external_order_no || "").toLowerCase().includes(q);
      });

      const rows = filtered.map(ord => el(
        "tr",
        {
          className: state.selectedOrderId === ord.id ? "is-selected" : "",
          "data-order-row": ord.id,
          "data-order-ext": ord.external_order_no
        },
        el("td", null,
          el("div", { className: "hwb2b-mono", style: "font-weight:600;", textContent: ord.external_order_no }),
          el("div", { className: "hwb2b-mono", textContent: "R" + ord.source_revision })
        ),
        el("td", { className: "hwb2b-mono", textContent: ord.id }),
        el("td", { className: "hwb2b-mono", textContent: formatDisplayMoney(ord.total_amount, ord.currency) }),
        el("td", null, el("span", { className: stateBadgeClass(ord.order_state), textContent: t(L, "b2b.state." + ord.order_state, ord.order_state) })),
        el("td", null, el("span", { className: stateBadgeClass(ord.fulfillment_state), textContent: t(L, "b2b.state." + ord.fulfillment_state, ord.fulfillment_state) })),
        el("td", null, el("span", { className: stateBadgeClass(ord.payment_state), textContent: t(L, "b2b.state." + ord.payment_state, ord.payment_state) })),
        el("td", null, el("span", { className: stateBadgeClass(ord.aftersales_state), textContent: t(L, "b2b.state." + ord.aftersales_state, ord.aftersales_state) })),
        el("td", { textContent: formatTime(ord.updated_at) }),
        el("td", null,
          el("button", {
            type: "button",
            className: "hwb2b-btn hwb2b-btn-sm",
            "data-inspect-order": ord.id,
            textContent: t(L, "b2b.orders.view_detail"),
            onClick: () => loadOrderDetail(ord.id)
          })
        )
      ));

      return el(
        "div",
        { id: "hwb2b-orders-section" },
        el(
          "section",
          { className: "hwb2b-card" },
          el(
            "div",
            { className: "hwb2b-card-head" },
            el("h2", { textContent: t(L, "b2b.orders.title") }),
            el("input", {
              type: "search",
              className: "hwb2b-input",
              id: "hwb2b-orders-search",
              value: state.ordersSearch,
              placeholder: t(L, "b2b.orders.search_placeholder"),
              "aria-label": t(L, "b2b.orders.search_placeholder"),
              onInput: ev => {
                state.ordersSearch = ev.target.value;
                render();
              }
            })
          ),
          filtered.length === 0
            ? el("div", { className: "hwb2b-state-box", textContent: t(L, "b2b.orders.empty") })
            : el(
                "div",
                { className: "hwb2b-table-wrap" },
                el(
                  "table",
                  { className: "hwb2b-table", id: "hwb2b-orders-table" },
                  el("thead", null, el("tr", null,
                    el("th", { textContent: t(L, "b2b.orders.col.ext_no") }),
                    el("th", { textContent: t(L, "b2b.orders.col.order_id") }),
                    el("th", { textContent: t(L, "b2b.orders.col.amount") }),
                    el("th", { textContent: t(L, "b2b.orders.col.order_state") }),
                    el("th", { textContent: t(L, "b2b.orders.col.fulfillment_state") }),
                    el("th", { textContent: t(L, "b2b.orders.col.payment_state") }),
                    el("th", { textContent: t(L, "b2b.orders.col.aftersales_state") }),
                    el("th", { textContent: t(L, "b2b.orders.col.updated_at") }),
                    el("th", { textContent: t(L, "b2b.orders.col.actions") })
                  )),
                  el("tbody", null, ...rows)
                )
              ),
          state.ordersNextAfter
            ? el("div", { style: "margin-top:12px;text-align:center;" },
                el("button", {
                  type: "button",
                  className: "hwb2b-btn",
                  textContent: t(L, "b2b.orders.load_more"),
                  onClick: loadMoreOrders
                })
              )
            : null
        ),
        renderOrderDetailCard()
      );
    }

    function render() {
      const L = state.lang;
      const activeEl = typeof document !== "undefined" ? document.activeElement : null;
      const focusId = activeEl && container.contains(activeEl) && activeEl.id ? activeEl.id : null;
      const selStart = focusId && typeof activeEl.selectionStart === "number" ? activeEl.selectionStart : null;
      const selEnd = focusId && typeof activeEl.selectionEnd === "number" ? activeEl.selectionEnd : null;

      document.documentElement.lang = L === "en" ? "en" : "zh-CN";
      container.innerHTML = "";
      container.setAttribute("data-lang", L);
      container.setAttribute("data-access-state", state.accessState);

      function restoreFocus() {
        if (!focusId) return;
        const nextEl = document.getElementById(focusId);
        if (nextEl && typeof nextEl.focus === "function") {
          nextEl.focus({ preventScroll: true });
          if (selStart !== null && typeof nextEl.setSelectionRange === "function") {
            try { nextEl.setSelectionRange(selStart, selEnd); } catch (_) { /* ignore */ }
          }
        }
      }

      const header = el(
        "header",
        { className: "hwb2b-header" },
        el(
          "div",
          { className: "hwb2b-title-group" },
          el("h1", { id: "hwb2b-title", textContent: t(L, "b2b.title") }),
          el("p", { className: "hwb2b-subtitle", textContent: t(L, "b2b.subtitle") })
        ),
        el(
          "div",
          { className: "hwb2b-header-actions" },
          state.userEmail
            ? el("span", {
                className: "hwb2b-session-chip",
                id: "hwb2b-session-chip",
                textContent: t(L, "b2b.session.label") + ": " + state.userEmail + " · " + t(L, "b2b.channel.label") + ": " + state.channelId
              })
            : null,
          state.accessState === "allowed"
            ? el("button", {
                type: "button",
                className: "hwb2b-btn hwb2b-btn-sm",
                id: "hwb2b-refresh-btn",
                disabled: state.loading,
                textContent: t(L, "b2b.refresh"),
                onClick: async () => {
                  await loadSessionAndInitialData();
                  if (state.accessState === "allowed") {
                    setFeedback("ok", t(state.lang, "b2b.msg.refreshed"));
                    render();
                  }
                }
              })
            : null,
          el("button", {
            type: "button",
            className: "hwb2b-btn hwb2b-btn-sm",
            id: "hwb2b-lang-toggle",
            textContent: L === "zh" ? "EN" : "中文",
            onClick: () => {
              state.lang = L === "zh" ? "en" : "zh";
              if (i18n && typeof i18n.saveLang === "function") i18n.saveLang(state.lang);
              render();
            }
          })
        )
      );

      const previewBanner = el(
        "div",
        { className: "hwb2b-preview-banner", role: "note" },
        el("span", { className: "hwb2b-preview-pill", textContent: t(L, "b2b.preview.badge") }),
        el("span", { textContent: t(L, "b2b.preview.banner") })
      );

      container.appendChild(previewBanner);
      container.appendChild(header);

      if (state.accessState !== "allowed") {
        container.appendChild(renderAccessBlocked());
        return;
      }

      if (state.feedback) {
        container.appendChild(
          el(
            "div",
            {
              className: "hwb2b-feedback hwb2b-feedback-" + state.feedback.type,
              id: "hwb2b-feedback",
              role: "status",
              "aria-live": "polite"
            },
            el("span", { textContent: state.feedback.text }),
            el("button", {
              type: "button",
              className: "hwb2b-btn hwb2b-btn-sm",
              "aria-label": "Dismiss",
              textContent: "×",
              onClick: () => {
                state.feedback = null;
                render();
              }
            })
          )
        );
      }

      const tabs = el(
        "nav",
        { className: "hwb2b-tabs", role: "tablist", "aria-label": t(L, "b2b.title") },
        ...[
          { id: "catalog", label: t(L, "b2b.tab.catalog"), count: state.catalogItems.length },
          { id: "cart", label: t(L, "b2b.tab.cart"), count: state.cart.length },
          { id: "orders", label: t(L, "b2b.tab.orders"), count: state.orders.length }
        ].map(tab => el(
          "button",
          {
            type: "button",
            role: "tab",
            id: "hwb2b-tab-" + tab.id,
            className: "hwb2b-tab" + (state.activeTab === tab.id ? " active" : ""),
            "aria-selected": state.activeTab === tab.id ? "true" : "false",
            onClick: () => {
              state.activeTab = tab.id;
              render();
            }
          },
          el("span", { textContent: tab.label }),
          el("span", { className: "hwb2b-tab-badge", textContent: String(tab.count) })
        ))
      );
      container.appendChild(tabs);

      if (state.loading) {
        container.appendChild(el("div", { className: "hwb2b-state-box", textContent: t(L, "b2b.loading") }));
        return;
      }

      if (state.activeTab === "catalog") container.appendChild(renderCatalogTab());
      else if (state.activeTab === "cart") container.appendChild(renderCartTab());
      else container.appendChild(renderOrdersTab());
      restoreFocus();
    }

    render();
    if (state.accessState === "allowed") {
      loadSessionAndInitialData();
    }

    return {
      getState: () => state,
      reload: loadSessionAndInitialData
    };
  }

  function autoBoot() {
    if (typeof document === "undefined") return;
    const container = document.getElementById("hwb2b-app");
    if (!container) return;
    let bootstrap = { channelId: "synthetic-b2b", accessState: "allowed" };
    const scriptEl = document.getElementById("hwb2b-bootstrap");
    if (scriptEl && scriptEl.textContent) {
      try {
        bootstrap = JSON.parse(scriptEl.textContent);
      } catch (_) {
        bootstrap = { channelId: "synthetic-b2b", accessState: "denied", deniedCode: "BOOTSTRAP_INVALID" };
      }
    }
    root.__hwb2bPortal = mountB2BPortal(container, bootstrap);
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", autoBoot, { once: true });
    } else {
      autoBoot();
    }
  }

  const api = {
    MESSAGES_ZH,
    MESSAGES_EN,
    parseDecimal,
    formatScaled,
    multiplyDecimalByInt,
    addDecimals,
    formatDisplayMoney,
    validatePackQuantity,
    validateShippingAddress,
    classifyAvailability,
    generateOrderNumbers,
    buildOrderPayload,
    isAuthRevokedError,
    mountB2BPortal
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_b2b_portal = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
