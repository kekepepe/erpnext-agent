/**
 * 统一中文显示映射工具：
 * 底层 HTTP 头与 API 契约保持 ASCII 编码不变，界面展示全部转为自然中文。
 */

const OPERATOR_ZH: Record<string, string> = {
  sales_clerk_01: "销售专员1",
  sales_mgr_01: "销售经理1",
  purch_clerk_01: "采购专员1",
  purch_mgr_01: "采购经理1",
  wh_clerk_01: "仓管专员1",
  system: "系统自动",
};

const ROLE_ZH: Record<string, string> = {
  sales_clerk: "销售经办",
  sales_manager: "销售经理",
  purchase_clerk: "采购经办",
  purchase_manager: "采购经理",
  warehouse_clerk: "库存经办",
  director: "业务负责人",
  system_manager: "系统管理员",
  "System Manager": "系统管理员",
  R1销售经办: "销售经办",
  R1销售经理: "销售经理",
  R1采购经办: "采购经办",
  R1采购经理: "采购经理",
  R1库存经办: "库存经办",
  R1业务负责人: "业务负责人",
};

const ACTION_ZH: Record<string, string> = {
  ALERT_SCAN_EXECUTED: "执行主动预警巡检",
  ALERT_RULES_UPDATED: "更新预警阈值与时效规则",
  ALERT_DRAFT_PO_CREATED: "低库存一键草拟补货采购单",
  ALERT_SNOOZED: "暂缓预警提醒",
  ALERT_RESOLVED: "标记预警已处理",
  create_quotation_draft: "创建报价单草稿",
  upload_inquiry_quotation: "上传询价单生成报价",
  update_quotation_draft: "修改报价单草稿",
  submit_quotation_for_manager: "提交报价单给经理复核",
  reject_quotation_to_draft: "退回报价单修改",
  confirm_quotation: "确认报价单定稿",
  create_sales_order_draft: "创建销售订单草稿",
  create_purchase_order_draft: "创建采购订单草稿",
  update_sales_order_draft: "修改销售订单草稿",
  update_purchase_order_draft: "修改采购订单草稿",
  submit_order_for_manager: "提交订单给经理复核",
  reject_order_to_draft: "退回订单修改",
  confirm_order: "确认订单定稿",
  apply_order_amendment: "执行客户改单",
  create_partial_shipment: "执行分批发货与欠货拆单",
  close_backorder_remaining: "取消剩余欠货并结案",
  add_order_parcels: "登记一单多快递",
  after_sales_free_reship: "登记零元补损重发",
  after_sales_sales_return: "登记售后退货",
  ingest_screenshot_purchase: "识别采购截图生成草稿",
  update_screenshot_purchase: "修改截图采购草稿",
  submit_screenshot_purchase: "提交截图采购单复核",
  reject_screenshot_purchase: "退回截图采购单修改",
  confirm_screenshot_purchase: "确认截图采购单并入库",
  update_approval_policy: "切换审批流策略",
  upsert_model_provider: "保存大模型接口配置",
  create_quick_product: "行内快捷新建商品",
  upsert_sku_alias: "维护商品别名记忆",
  upsert_order_profile: "保存客户来单模板",
  preview_document_file: "在线预览单据文件",
  create_dynamic_plan: "生成动态执行计划（L2）",
  reanalyze_dynamic_plan: "按反馈重新分析动态计划",
  execute_dynamic_plan: "确认执行动态计划",
  save_personal_shortcut: "保存个人快捷指令",
  run_weekly_reflection: "执行每周周日高阈值复盘",
  update_evolution_config: "调整自进化高阈值策略",
  approve_workflow_candidate: "老板批准转正自进化工作流",
  reject_workflow_candidate: "老板驳回并忽略候选工作流",
  toggle_evolved_workflow: "启停自进化工作流",
  rollback_evolved_workflow: "回滚自进化工作流版本",
  remove_ignored_cluster: "移出需求忽略池",
  computer_use_domain_blocked: "拦截非白名单浏览器访问",
  computer_use_task_started: "启动受控浏览器沙盒任务",
  computer_use_confirm_denied: "拦截无令牌敏感点击",
  computer_use_confirmed_execute: "人工核图确认执行敏感点击",
  computer_use_cancelled: "取消受控浏览器敏感操作",
  update_computer_use_policy: "更新受控浏览器白名单策略",
};

const TARGET_TYPE_ZH: Record<string, string> = {
  Quotation: "报价单",
  SalesOrder: "销售订单",
  sales_order: "销售订单",
  PurchaseOrder: "采购订单",
  purchase_order: "采购订单",
  ScreenshotPurchase: "淘宝截图采购单",
  AlertEngine: "主动预警引擎",
  AlertRules: "预警规则",
  Alert: "主动预警",
  ApprovalPolicy: "审批策略",
  ModelProvider: "模型配置",
  Item: "商品主数据",
  SkuAlias: "商品别名",
  OrderProfile: "客户来单模板",
  Shipment: "分批发货单",
  Backorder: "欠货台账",
  AfterSales: "售后记录",
  DynamicPlan: "动态执行计划",
  PersonalShortcut: "个人快捷指令",
  ReflectionReport: "周日复盘报告",
  WorkflowCandidate: "候选工作流提案",
  EvolvedWorkflow: "企业级自进化工作流",
  EvolutionConfig: "自进化阈值策略",
  IgnoredCluster: "忽略需求池",
  ComputerUseTask: "受控浏览器沙盒任务",
  ComputerUsePolicy: "受控浏览器白名单策略",
  computer_use_artifact: "受控沙盒抓取产物",
};

const TARGET_ID_ZH: Record<string, string> = {
  scan: "全量巡检",
  default: "全局默认",
};

const PARSE_MODE_ZH: Record<string, string> = {
  llm_byok: "大模型智能解析",
  local_rule_fallback: "本地规则引擎解析",
  rule_fallback: "本地规则引擎解析",
  customer_profile: "客户专属模板解析",
  file_rule_fallback: "表格规则解析",
  local_ocr_rule: "本地文字识别 + 规则解析",
  local_ocr_llm: "本地文字识别 + 大模型解析",
  text_fallback_rule: "文本兜底规则解析",
  alert_one_click_po: "预警一键补货生成",
};

export function formatOperatorName(operator?: string | null): string {
  if (!operator) return "-";
  return OPERATOR_ZH[operator] || operator;
}

export function formatRoleName(role?: string | null): string {
  if (!role) return "-";
  return ROLE_ZH[role] || role;
}

export function formatActorDisplay(operator?: string | null, role?: string | null): string {
  const op = formatOperatorName(operator);
  if (!role) return op;
  return `${op}（${formatRoleName(role)}）`;
}

export function formatAuditAction(action: string): string {
  return ACTION_ZH[action] || action;
}

export function formatAuditTarget(targetType: string, targetId?: string): string {
  const typeLabel = TARGET_TYPE_ZH[targetType] || targetType;
  if (!targetId) return typeLabel;
  const idLabel = TARGET_ID_ZH[targetId] || targetId;
  return `${typeLabel} · ${idLabel}`;
}

export function formatAuditResult(status: string): { text: string; tone: "ok" | "warn" | "danger" } {
  const norm = (status || "").trim().toUpperCase();
  if (norm === "OK" || norm === "SUCCESS") {
    return { text: "成功", tone: "ok" };
  }
  if (norm === "FORBIDDEN" || norm === "DENIED" || norm === "SELF_APPROVAL_BLOCKED") {
    return { text: "无权限拦截", tone: "danger" };
  }
  if (
    norm === "CONFLICT" ||
    norm === "DRAFT_LOCKED" ||
    norm === "ALREADY_CONFIRMED" ||
    norm === "SUBMIT_REQUIRED_FIRST" ||
    norm === "DUPLICATE_SCREENSHOT_ORDER"
  ) {
    return { text: "状态拦截", tone: "warn" };
  }
  if (norm === "VALIDATION_ERROR" || norm === "SCREENSHOT_UNBALANCED" || norm === "AMENDMENT_SHIPPED_LOCKED") {
    return { text: "校验拦截", tone: "danger" };
  }
  if (norm === "ERROR" || norm === "FAILED" || norm === "NOT_FOUND") {
    return { text: "失败", tone: "danger" };
  }
  return { text: status || "未知", tone: "warn" };
}

export function formatParseMode(mode?: string | null): string {
  if (!mode) return "本地规则解析";
  return PARSE_MODE_ZH[mode] || mode;
}

export function formatLocalDateTime(iso?: string | null): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}
