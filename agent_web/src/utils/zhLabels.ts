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
  director_01: "业务负责人1",
  multi_sales_wh_01: "复合岗位专员（销售+仓管）",
  unmapped_user_01: "未映射账号",
  Administrator: "系统管理员",
  system: "系统自动",
};

export const ROLE_LABELS: Record<string, string> = {
  enterprise_director: "企业主管",
  企业主管: "企业主管",
  enterprise_finance_purchase: "财务与采购负责人",
  财务与采购负责人: "财务与采购负责人",
  enterprise_warehouse: "仓库负责人",
  仓库负责人: "仓库负责人",
  enterprise_clerk: "业务员",
  业务员: "业务员",
  sales_clerk: "销售经办",
  sales_manager: "销售经理",
  purchase_clerk: "采购经办",
  purchase_manager: "采购经理",
  warehouse_clerk: "库存经办",
  director: "业务负责人",
  system_manager: "系统管理员",
  "System Manager": "系统管理员",
  unmapped: "未映射岗位",
  R1销售经办: "销售经办",
  R1销售经理: "销售经理",
  R1采购经办: "采购经办",
  R1采购经理: "采购经理",
  R1库存经办: "库存经办",
  R1业务负责人: "业务负责人",
};

const ROLE_ZH = ROLE_LABELS;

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
  save_agent_memory: "保存操作记忆",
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
  update_agent_permission_policy: "更新 Agent 岗位权限策略",
  agent_permission_denied: "拦截无权限 Agent 调用",
  plan_owner_mismatch: "拦截跨账号计划访问",
  trace_access_denied: "拦截跨账号执行轨迹访问",
  export_access_denied: "拦截无权限导出下载",
  forged_header_ignored: "忽略伪造身份请求头",
  document_preview_denied: "拦截无权限单据预览",
  query_erp_report: "查询受控业务报表",
  run_analysis_sandbox: "受控内存数据分析",
  get_confirmation_status: "查询草稿确认状态",
  connector_token_created: "签发外部智能体令牌",
  connector_token_revoked: "吊销外部智能体令牌",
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
  AgentMemory: "操作记忆",
  ReflectionReport: "周日复盘报告",
  WorkflowCandidate: "候选工作流提案",
  EvolvedWorkflow: "企业级自进化工作流",
  EvolutionConfig: "自进化阈值策略",
  IgnoredCluster: "忽略需求池",
  ComputerUseTask: "受控浏览器沙盒任务",
  ComputerUsePolicy: "受控浏览器白名单策略",
  computer_use_artifact: "受控沙盒抓取产物",
  AgentPermissionPolicy: "Agent 岗位权限策略",
  AgentTool: "Agent 工具调用",
  ExecutionTrace: "执行轨迹",
  ExportFile: "导出文件",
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

const AUTH_MODE_ZH: Record<string, string> = {
  erpnext_session: "真实 ERP 会话",
  synthetic_demo: "合成演练会话",
};

const RISK_LEVEL_ZH: Record<string, string> = {
  L0: "L0 · 阅读上下文",
  L1: "L1 · 只读查询",
  L2: "L2 · 计算与产物",
  L3: "L3 · 持久草稿写入",
  L4: "L4 · 受控业务红线",
};

const BATCH_ZH: Record<string, string> = {
  A: "A 批 · 会话与询价试算",
  B: "B 批 · 跨单据查询与交付",
  C: "C 批 · 草稿准备与落单",
  D: "D 批 · 既有能力复用",
};

export const FIELD_ZH: Record<string, string> = {
  costPrice: "成本价",
  cost_price: "成本价",
  minimumSale: "最低售价",
  minimum_sale: "最低售价",
  minimumSaleRate: "最低售价",
  supplierBasePrice: "供应商底价",
  supplier_base_price: "供应商底价",
  purchasePrice: "采购进价",
  purchase_price: "采购进价",
  marginPct: "预估毛利率",
  estimatedMarginPct: "预估毛利率",
  contactPhone: "联系人电话",
  contact_phone: "联系人电话",
  contactMobile: "联系人手机",
  contactEmail: "联系人邮箱",
  contactAddress: "详细地址",
  customerPriceTier: "客户报价档位",
  priceList: "价目表",
  salesPrice: "销售单价",
  currency: "币种",
  evidence: "取价依据",
  rate: "单价",
  amount: "金额",
  amounts: "金额分解明细",
  totals: "汇总金额",
  grandTotal: "单据合计",
  impaCode: "IMPA码",
  impa_code: "IMPA码",
  shortName: "简名",
  short_name: "简名",
  taxInclusiveRate: "含税单价",
  tax_inclusive_rate: "含税单价",
  taxRate: "增值税率",
  tax_rate: "增值税率",
  reservedStockQty: "锁仓数量",
  reserved_stock_qty: "锁仓数量",
  unsettledOutQty: "已出库未核算",
  unsettled_out_qty: "已出库未核算",
  pendingSoQty: "销售待发货",
  pending_so_qty: "销售待发货",
  pendingSoTotalQty: "销售待发货总量",
  pending_so_total_qty: "销售待发货总量",
  unreservedSoQty: "未锁仓待发货",
  unreserved_so_qty: "未锁仓待发货",
  unsettledInQty: "已入库未核算",
  unsettled_in_qty: "已入库未核算",
  pendingPoQty: "采购在途",
  pending_po_qty: "采购在途",
  draftOutTotalQty: "出库草稿总量",
  draft_out_total_qty: "出库草稿总量",
  coveredDraftOutQty: "锁仓已覆盖出库草稿",
  covered_draft_out_qty: "锁仓已覆盖出库草稿",
  uncoveredDraftOutQty: "未覆盖出库草稿",
  uncovered_draft_out_qty: "未覆盖出库草稿",
  lockCoveredQty: "锁仓已覆盖",
  lock_covered_qty: "锁仓已覆盖",
  netUncoveredQty: "净占用自由库存",
  net_uncovered_qty: "净占用自由库存",
  isEffective: "是否有效",
  is_effective: "是否有效",
  isCancelled: "是否已撤销",
  is_cancelled: "是否已撤销",
  isExpired: "是否已过期",
  is_expired: "是否已过期",
  erpStatus: "单据业务状态",
  erp_status: "单据业务状态",
  returnReason: "审批退回原因",
  custom_return_reason: "审批退回原因",
  cancelled: "已撤销",
  expired: "已过期",
  Returned: "已退回待修改",
  returned: "已退回待修改",
  salesOrderLineId: "原订单行",
  sales_order_line_id: "原订单行",
  ownLockedQty: "本单已锁仓",
  own_locked_qty: "本单已锁仓",
  unreservedDemandQty: "未锁仓需求",
  unreserved_demand_qty: "未锁仓需求",
  freeAvailableQty: "仓内自由库存",
  free_available_qty: "仓内自由库存",
  remainingFreeAfterFill: "分配后剩余自由库存",
  remaining_free_after_fill: "分配后剩余自由库存",
  projectedAvailableQty: "预计可用数量",
  projected_available_qty: "预计可用数量",
  warehouseName: "仓库名称",
  warehouse_name: "仓库名称",
  brand: "品牌",
  stockQty: "现存数量",
  reservedQty: "占用库存",
  inTransitQty: "在途库存",
  availableQty: "可用库存",
  shortageQty: "缺口数量",
  backorderQty: "欠货数量",
  basis: "统计口径",
  warehouse: "仓库",
  warehouseId: "仓库",
  productId: "商品编号",
  productName: "商品名称",
  partnerId: "往来单位",
  customerId: "客户",
  deliveryDate: "交期",
  validTill: "有效期",
  externalPoNo: "外部订单号",
  englishName: "英文品名",
  names: "中英文品名",
  specification: "规格型号",
  specifications: "规格参数",
  conversions: "单位换算",
  model: "型号",
  uom: "计量单位",
  quantity: "数量",
  quantities: "建议数量",
  trackingNo: "快递单号",
  trackingRefs: "运单关联",
  carrierName: "快递公司",
  remarks: "备注",
  text: "原文内容",
  rows: "明细行数据",
  header: "单据表头",
  locations: "原文位置",
  differences: "变更差异",
  downloadRef: "受限下载链接",
  previewRef: "离线预览引用",
  documentRef: "单据引用",
  draftRef: "临时草稿引用",
  resultRef: "结果集引用",
  fileRefs: "附件引用",
  formats: "文件格式",
  owners: "归属人",
  partners: "往来单位",
  candidates: "商品候选",
  reasons: "匹配依据",
  reason: "原因说明",
  unmatchedRows: "未匹配行",
  pendingRows: "待核对行",
  state: "状态",
  version: "版本号",
  versions: "制度版本",
  titles: "制度标题",
  references: "来源引用",
  coverage: "覆盖范围",
  source: "数据来源",
  asOf: "查询时点",
  expectedReshipDate: "预计补发日",
  packingLists: "装箱单",
  orders: "关联订单",
  batches: "发货批次",
  alerts: "预警列表",
  count: "记录条数",
  changes: "差异变化",
  issues: "校验异常",
  warnings: "校验警告",
  warning: "提示信息",
  orderNo: "平台订单号",
  checks: "平账防重校验",
  questions: "待确认事项",
  docId: "单据编号",
  template: "模板内容",
  parameters: "参数模板",
  steps: "推荐步骤",
  conditions: "适用条件",
  target: "定位目标页",
  feedback: "页面反馈",
  canExport: "允许导出文件",
  allowSanitizedLlm: "允许传递脱敏内容给模型",
  allowedWarehouses: "限制访问仓库",
  blockedFields: "隐藏/脱敏字段",
  toolOverrides: "工具启停与确认策略",
  docstatus: "单据状态",
  docstatusBasis: "单据状态口径",
  docstatus_basis: "单据状态口径",
  doctype: "单据类型",
  reportName: "报表名称",
  report_name: "报表名称",
  isReturn: "是否退货",
  is_return: "是否退货",
  netTotal: "不含税金额",
  net_total: "不含税金额",
  returnRate: "退货率",
  return_rate: "退货率",
  growthPct: "环比变化",
  growth_pct: "环比变化",
  orderCount: "订单数",
  order_count: "订单数",
};

export function formatAuthMode(mode?: string | null): string {
  if (!mode) return "未知会话模式";
  return AUTH_MODE_ZH[mode] || mode;
}

export function formatRiskLevel(level?: string | null): string {
  if (!level) return "-";
  return RISK_LEVEL_ZH[level.toUpperCase()] || level;
}

export function formatBatchLabel(batch?: string | null): string {
  if (!batch) return "-";
  return BATCH_ZH[batch.toUpperCase()] || `${batch} 批`;
}

export function formatFieldLabel(field?: string | null): string {
  if (!field) return "-";
  if (field.startsWith("toolOverrides.")) {
    const rest = field.slice("toolOverrides.".length);
    return `工具策略（${rest}）`;
  }
  return FIELD_ZH[field] || field;
}

const AGENT_RUN_STATUS_ZH: Record<string, string> = {
  queued: "已接收",
  running: "正在处理",
  awaiting_clarification: "等待补充",
  awaiting_confirmation: "等待确认",
  completed: "已完成",
  partial: "部分完成",
  failed: "执行失败",
  stopped: "已停止",
};

const AGENT_EXECUTION_MODE_ZH: Record<string, string> = {
  llm: "智能模型协同处理",
  deterministic: "确定性受控工具处理（未调用外部模型）",
};

const AGENT_TOOL_STATUS_ZH: Record<string, string> = {
  planned: "预计",
  running: "执行中",
  success: "已完成",
  ok: "已完成",
  completed: "已完成",
  empty: "无匹配数据",
  clarification: "需补充确认",
  needs_clarification: "需补充确认",
  partial: "部分完成",
  denied: "无权限拦截",
  forbidden: "无权限拦截",
  unavailable: "服务不可用",
  conflict: "版本冲突",
  pending_verification: "待人工核实",
  PENDING_VERIFICATION: "待人工核实",
  cancelled: "已取消",
  failed: "执行失败",
  error: "执行失败",
};

export const ADVISORY_RECOMMENDATION_ZH: Record<string, string> = {
  APPROVE: "建议通过",
  REVIEW: "建议复核",
  REJECT: "建议驳回",
  PENDING_VERIFICATION: "待人工核实",
  pending_verification: "待人工核实",
};

export const AI_ANALYSIS_STATUS_ZH: Record<string, string> = {
  completed: "已完成",
  pending_verification: "待人工核实",
  PENDING_VERIFICATION: "待人工核实",
  failed: "分析暂不可用",
};

export function formatRecommendationLabel(recommendation?: string | null): string {
  if (!recommendation) return "待人工核实";
  const raw = recommendation.trim();
  return ADVISORY_RECOMMENDATION_ZH[raw] || ADVISORY_RECOMMENDATION_ZH[raw.toUpperCase()] || "待人工核实";
}

export function formatAiAnalysisStatus(status?: string | null): string {
  if (!status) return "待人工核实";
  const raw = status.trim();
  return AI_ANALYSIS_STATUS_ZH[raw] || AI_ANALYSIS_STATUS_ZH[raw.toLowerCase()] || "待人工核实";
}

const WORKING_LINE_STATUS_ZH: Record<string, string> = {
  matched: "已匹配",
  ambiguous: "需澄清",
  unmatched: "未匹配",
  pending: "待核对",
};

export function formatAgentRunStatus(status?: string | null): string {
  if (!status) return "处理中";
  return AGENT_RUN_STATUS_ZH[status.toLowerCase()] || status;
}

export function formatAgentExecutionMode(mode?: string | null): string {
  if (!mode) return "确定性受控工具处理";
  return AGENT_EXECUTION_MODE_ZH[mode.toLowerCase()] || mode;
}

export function formatAgentToolStatus(status?: string | null): string {
  if (!status) return "未知状态";
  return AGENT_TOOL_STATUS_ZH[status.toLowerCase()] || status;
}

export function formatWorkingLineStatus(status?: string | null): string {
  if (!status) return "待核对";
  return WORKING_LINE_STATUS_ZH[status.toLowerCase()] || status;
}

export const AGENT_TOOL_ZH: Record<string, string> = {
  get_context: "当前工作对象",
  search_knowledge: "搜索业务资料",
  read_knowledge: "读取资料原文",
  list_attachments: "列出附件",
  read_file: "读取文件",
  find_partner: "查客户或供应商",
  match_items: "匹配商品",
  get_item: "读取商品资料",
  read_document: "读取单据",
  resolve_price: "按条件取价",
  calculate_quote: "试算报价",
  preview_document: "预览资料或单据",
  search_documents: "筛选单据",
  get_stock: "查分仓库存",
  get_backorders: "查欠货",
  get_shipments: "查发货批次",
  lookup_tracking: "反查快递",
  list_alerts: "读取预警",
  calculate_shortage: "核对缺口",
  filter_rows: "筛选排序",
  summarize_rows: "分组汇总",
  compare_rows: "对比明细",
  export_file: "导出文件",
  query_erp_report: "查询受控业务报表",
  run_analysis_sandbox: "受控内存数据分析",
  parse_order: "解析客户来单",
  check_purchase_image: "核对采购截图",
  build_bilingual_order: "生成中英对照单",
  suggest_restock: "建议补货",
  prepare_draft: "拟制草稿",
  validate_draft: "校验草稿",
  create_draft: "新建业务草稿",
  update_draft: "更新业务草稿",
  read_shortcut: "读取个人快捷指令",
  read_procedure: "读取企业操作模板",
  open_erp_view: "定位 ERP 页面",
};

const DATA_SOURCE_ZH: Record<string, { label: string; tone: "ok" | "indigo" | "warn" | "brand" }> = {
  erpnext: { label: "ERP 实站数据", tone: "ok" },
  assistant_ledger: { label: "助手台账", tone: "indigo" },
  synthetic: { label: "演练合成数据", tone: "warn" },
  upload: { label: "本次上传文件", tone: "brand" },
  merged: { label: "多源合并核对", tone: "brand" },
};

export const RESULT_KIND_ZH: Record<string, string> = {
  shortage: "库存缺口核对",
  backorders: "欠货明细",
  stock: "分仓库存快照",
  documents: "业务单据清单",
  shipments: "发货批次记录",
  tracking: "快递运单关联",
  alerts: "主动预警列表",
  summary: "分组汇总统计",
  comparison: "明细对比差异",
  analytics: "受控业务报表",
  sandbox_analysis: "内存数据分析",
};

export const RESULT_METRIC_ZH: Record<string, string> = {
  totalRows: "明细行数",
  rowCount: "明细行数",
  skuCount: "涉及商品数",
  totalSkus: "涉及商品数",
  canFulfillCount: "可补齐商品",
  fulfillableSkus: "可补齐商品",
  shortageCount: "仍有缺口商品",
  shortageSkus: "仍有缺口商品",
  pendingCount: "待核对行数",
  pendingRows: "待核对行数",
  totalDemandQty: "总需求数量",
  totalBackorderQty: "总欠货数量",
  totalAvailableQty: "总可用库存",
  reservedStockQty: "锁仓数量",
  unsettledOutQty: "已出库未核算",
  pendingSoQty: "销售待发货",
  unsettledInQty: "已入库未核算",
  pendingPoQty: "采购在途",
  coveredDraftOutQty: "锁仓已覆盖出库草稿",
  uncoveredDraftOutQty: "未覆盖出库草稿",
  isEffective: "是否有效",
  isCancelled: "是否已撤销",
  isExpired: "是否已过期",
  cancelled: "已撤销",
  expired: "已过期",
  Returned: "已退回待修改",
  returned: "已退回待修改",
  salesOrderLineId: "原订单行",
  ownLockedQty: "本单已锁仓",
  unreservedDemandQty: "未锁仓需求",
  freeAvailableQty: "仓内自由库存",
  remainingFreeAfterFill: "分配后剩余自由库存",
  taxInclusiveRate: "含税单价",
  impaCode: "IMPA码",
  shortName: "简名",
  totalShortageQty: "总缺口数量",
  totalAmount: "汇总金额",
  grandTotal: "合计金额",
  netTotal: "不含税金额",
  orderCount: "订单数",
  returnRate: "退货率",
  growthPct: "环比变化",
  isReturn: "是否退货",
  doctype: "单据类型",
  reportName: "报表名称",
  docstatusBasis: "单据状态口径",
  warehouse: "核对仓库",
  currency: "币种",
  matchedOrders: "关联订单数",
  shipmentCount: "发货批次数",
  parcelCount: "快递包裹数",
  openAlerts: "待处理预警",
  criticalAlerts: "严重/加急预警",
};

const DOCSTATUS_BASIS_ZH: Record<string, string> = {
  "0": "仅草稿单据",
  "1": "仅已提交正式单据",
  "2": "仅已撤销单据",
  draft: "仅草稿单据",
  draft_only: "仅草稿单据",
  submitted: "仅已提交正式单据",
  submitted_only: "仅已提交正式单据",
  cancelled: "仅已撤销单据",
  cancelled_only: "仅已撤销单据",
  all: "含草稿、已提交及已撤销单据",
  all_status: "含草稿、已提交及已撤销单据",
  draft_and_submitted: "含草稿与已提交单据（不含已撤销）",
  non_cancelled: "含草稿与已提交单据（不含已撤销）",
  exclude_cancelled: "不含已撤销单据",
  submitted_minus_returns: "仅已提交正式单据（含退货冲减）",
};

const ANALYTICS_DOCTYPE_ZH: Record<string, string> = {
  quotation: "报价单",
  "sales order": "销售订单",
  sales_order: "销售订单",
  "delivery note": "销售出库单",
  delivery_note: "销售出库单",
  "sales invoice": "销售发票",
  sales_invoice: "销售发票",
  "purchase order": "采购订单",
  purchase_order: "采购订单",
  "purchase receipt": "采购入库单",
  purchase_receipt: "采购入库单",
  "purchase invoice": "采购发票",
  purchase_invoice: "采购发票",
  "payment entry": "收付款单",
  payment_entry: "收付款单",
  customer: "客户",
  supplier: "供应商",
  item: "商品",
  bin: "分仓库存明细",
};

const NATIVE_REPORT_NAME_ZH: Record<string, string> = {
  "stock balance": "库存余额表",
  stock_balance: "库存余额表",
  "stock ledger": "库存流水账",
  stock_ledger: "库存流水账",
  "sales analytics": "销售分析表",
  sales_analytics: "销售分析表",
  "purchase analytics": "采购分析表",
  purchase_analytics: "采购分析表",
  "accounts receivable": "应收账款表",
  accounts_receivable: "应收账款表",
  "accounts payable": "应付账款表",
  accounts_payable: "应付账款表",
  "sales order analysis": "销售订单分析",
  sales_order_analysis: "销售订单分析",
  "purchase order analysis": "采购订单分析",
  purchase_order_analysis: "采购订单分析",
};

export const CONNECTOR_TOOL_ZH: Record<string, string> = {
  get_confirmation_status: "查询草稿确认状态",
  request_draft_confirmation: "发起草稿确认申请",
  initialize: "建立连接初始化",
  "notifications/initialized": "完成连接握手",
  ping: "连通心跳检测",
  "tools/list": "读取授权工具清单",
  "tools/call": "调用受控业务工具",
  "resources/list": "读取授权资源清单",
  "resources/read": "读取资源内容",
  whoami: "核验令牌身份权限",
};

export const CONNECTOR_PROTOCOL_ZH: Record<string, string> = {
  mcp: "MCP 连接器",
  openapi: "OpenAPI 接口",
};

export const CONNECTOR_TOKEN_STATUS_ZH: Record<string, string> = {
  active: "有效",
  revoked: "已吊销",
  expired: "已过期",
};

export const CONNECTOR_CLIENT_ZH: Record<string, string> = {
  antigravity: "Antigravity",
  codex: "Codex",
  minimax_code: "MiniMax Code",
  workbuddy: "WorkBuddy",
  claude: "Claude",
  cursor: "Cursor",
  other: "其他外部智能体",
};

const CONNECTOR_ERP_MODE_ZH: Record<string, string> = {
  erpnext: "ERPNext 实站模式",
  synthetic: "本机合成演练模式",
};

export function formatAgentToolName(toolId?: string | null, fallback?: string): string {
  if (!toolId) return fallback || "执行工具";
  return AGENT_TOOL_ZH[toolId] || CONNECTOR_TOOL_ZH[toolId] || fallback || toolId;
}

export function formatConnectorProtocol(protocol?: string | null): string {
  if (!protocol) return "外部智能体接口";
  return CONNECTOR_PROTOCOL_ZH[protocol.trim().toLowerCase()] || "外部智能体接口";
}

export function formatConnectorTokenStatus(status?: string | null): string {
  if (!status) return "状态未知";
  return CONNECTOR_TOKEN_STATUS_ZH[status.trim().toLowerCase()] || "状态未知";
}

export function formatConnectorClientHint(hint?: string | null): string {
  if (!hint) return "其他外部智能体";
  const raw = hint.trim();
  const key = raw.toLowerCase().replace(/[\s-]+/g, "_");
  if (CONNECTOR_CLIENT_ZH[key]) return CONNECTOR_CLIENT_ZH[key];
  if (/[\u4e00-\u9fff]/.test(raw)) return raw;
  return CONNECTOR_CLIENT_ZH[raw] || raw;
}

export function formatConnectorErpMode(mode?: string | null): string {
  if (!mode) return "业务接口模式";
  return CONNECTOR_ERP_MODE_ZH[mode.trim().toLowerCase()] || "业务接口模式";
}

export function formatConnectorAuditStatus(
  status?: string | null,
): { text: string; tone: "ok" | "warn" | "danger" | "brand" } {
  const norm = (status || "").trim().toLowerCase();
  if (norm === "ok" || norm === "success" || norm === "completed") {
    return { text: "成功", tone: "ok" };
  }
  if (
    norm === "awaiting_human_confirmation" ||
    norm === "awaiting_confirmation" ||
    norm === "pending_confirmation" ||
    norm === "pending"
  ) {
    return { text: "等待人工确认", tone: "warn" };
  }
  if (
    norm === "denied" ||
    norm === "forbidden" ||
    norm === "unauthorized" ||
    norm === "rejected" ||
    norm === "cancelled"
  ) {
    return { text: "已拒绝", tone: "danger" };
  }
  if (norm === "rate_limited" || norm === "too_many_requests") {
    return { text: "已限流", tone: "warn" };
  }
  if (norm === "failed" || norm === "error" || norm === "unavailable" || norm === "bad_request") {
    return { text: "失败", tone: "danger" };
  }
  if (norm === "empty") {
    return { text: "无匹配数据", tone: "brand" };
  }
  return { text: "已记录", tone: "brand" };
}

export function formatConnectorActionLabel(action?: string | null): string {
  if (!action) return "业务草稿操作";
  const key = action.trim().toLowerCase();
  if (key === "create_draft") return "新建业务草稿";
  if (key === "update_draft") return "更新业务草稿";
  if (key === "request_draft_confirmation") return "发起草稿确认申请";
  return formatAgentToolName(action, "业务草稿操作");
}

export function formatDataSourceBadge(
  source?: string | null,
  sourceLabel?: string | null,
): { label: string; tone: "ok" | "indigo" | "warn" | "brand" } {
  const key = (source || "").trim().toLowerCase();
  const hasZhLabel = Boolean(sourceLabel && /[\u4e00-\u9fff]/.test(sourceLabel));
  if (key === "merged") {
    return { label: hasZhLabel ? sourceLabel! : DATA_SOURCE_ZH.merged.label, tone: "brand" };
  }
  const hit = DATA_SOURCE_ZH[key];
  if (hit) return hit;
  return { label: hasZhLabel ? sourceLabel! : "业务数据", tone: "brand" };
}

export function formatResultKind(kind?: string | null): string {
  if (!kind) return "跨业务查询结果";
  return RESULT_KIND_ZH[kind.toLowerCase()] || "跨业务查询结果";
}

export function formatResultMetricLabel(key: string): string {
  return RESULT_METRIC_ZH[key] || formatFieldLabel(key);
}

export function formatDocstatusBasis(basis?: unknown): string {
  if (basis === null || basis === undefined) return "";
  const raw = String(basis).trim();
  if (!raw) return "";
  const key = raw.toLowerCase().replace(/[\s-]+/g, "_");
  if (DOCSTATUS_BASIS_ZH[key]) return DOCSTATUS_BASIS_ZH[key];
  if (/[\u4e00-\u9fff]/.test(raw)) return raw;
  return "按单据状态口径统计";
}

export function formatDocTypeLabel(doctype?: string | null): string {
  if (!doctype) return "-";
  const raw = doctype.trim();
  const key = raw.toLowerCase();
  return ANALYTICS_DOCTYPE_ZH[key] || TARGET_TYPE_ZH[raw] || (/[\u4e00-\u9fff]/.test(raw) ? raw : "业务单据");
}

export function formatReportNameLabel(reportName?: string | null): string {
  if (!reportName) return "-";
  const raw = reportName.trim();
  const key = raw.toLowerCase();
  return NATIVE_REPORT_NAME_ZH[key] || (/[\u4e00-\u9fff]/.test(raw) ? raw : "受控业务报表");
}

export const DOCUMENT_STATUS_ZH: Record<string, string> = {
  draft: "草稿",
  Draft: "草稿",
  submitted: "已提交",
  Submitted: "已提交",
  cancelled: "已撤销",
  Cancelled: "已撤销",
  expired: "已过期",
  Expired: "已过期",
  Pending: "待审批",
  pending: "待审批",
  Approved: "已批准",
  approved: "已批准",
  Returned: "已退回待修改",
  returned: "已退回待修改",
  Rejected: "已撤销",
  rejected: "已撤销",
  Open: "有效待处理",
  open: "有效待处理",
  Ordered: "已转销售订单",
  ordered: "已转销售订单",
  Lost: "已丢单",
  lost: "已丢单",
};

export function formatDocumentStatus(status?: string | null): string {
  if (!status) return "未知状态";
  const raw = status.trim();
  return DOCUMENT_STATUS_ZH[raw] || DOCUMENT_STATUS_ZH[raw.toLowerCase()] || raw;
}

export function formatResultMetricValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "未知";
  if (key === "docstatusBasis" || key === "docstatus_basis") {
    return formatDocstatusBasis(value);
  }
  if (key === "doctype") {
    return formatDocTypeLabel(String(value));
  }
  if (key === "reportName" || key === "report_name") {
    return formatReportNameLabel(String(value));
  }
  if (key === "status" || key === "erpStatus" || key === "erp_status" || key === "workflow_state") {
    return formatDocumentStatus(String(value));
  }
  if (key === "isEffective" || key === "is_effective" || key === "isCancelled" || key === "is_cancelled" || key === "isExpired" || key === "is_expired") {
    if (value === true || value === 1 || String(value).toLowerCase() === "true" || String(value) === "1") {
      return "是";
    }
    if (value === false || value === 0 || String(value).toLowerCase() === "false" || String(value) === "0") {
      return "否";
    }
  }
  if (key === "isReturn" || key === "is_return") {
    if (value === true || value === 1 || String(value).toLowerCase() === "true" || String(value) === "1") {
      return "是（退货）";
    }
    if (value === false || value === 0 || String(value).toLowerCase() === "false" || String(value) === "0") {
      return "否";
    }
  }
  if (key === "docstatus") {
    return formatDocstatusBasis(value);
  }
  if (typeof value === "boolean") {
    return value ? "是" : "否";
  }
  return String(value);
}

const CONFIRMATION_STATUS_ZH: Record<string, string> = {
  pending: "等待你确认保存草稿",
  confirmed: "已确认执行",
  executed: "已执行保存",
  cancelled: "已取消（零写入）",
  expired: "确认已过期",
  invalidated: "内容已变更，旧确认已失效",
  failed: "保存失败",
  pending_verification: "写入结果待核实",
};

const DRAFT_DOC_TYPE_ZH: Record<string, string> = {
  quotation: "报价单草稿",
  sales_order: "销售订单草稿",
  purchase_order: "采购订单草稿",
};

export function formatConfirmationStatus(status?: string | null): string {
  if (!status) return "待确认";
  return CONFIRMATION_STATUS_ZH[status.toLowerCase()] || "待确认";
}

export function formatDraftDocType(docType?: string | null, fallback?: string): string {
  if (fallback) return fallback;
  if (!docType) return "业务草稿";
  return DRAFT_DOC_TYPE_ZH[docType.toLowerCase()] || "业务草稿";
}

const PAGE_ACTION_STATUS_ZH: Record<string, string> = {
  pending_client_ack: "待定位目标页面",
  navigated: "已跳转目标页面",
  done: "已定位目标页面",
  blocked_unsaved: "未保存表单保护（已暂停跳转）",
  human_takeover: "已由人工接管",
  failed: "页面定位失败",
};

export function formatPageActionStatus(status?: string | null): string {
  if (!status) return "待定位目标页面";
  return PAGE_ACTION_STATUS_ZH[status.toLowerCase()] || "页面操作反馈";
}

const WORKSPACE_TAB_TITLE_ZH: Record<string, string> = {
  command: "智能对话中枢",
  quotation: "询价报价管理",
  orders: "中英销售与采购",
  fulfillment: "欠货补发与快递",
  screenshot: "淘宝截图转入库",
  alerts: "主动预警提醒",
  evolution: "工作流与操作记忆",
  computer_use: "受控浏览器沙盒",
  governance: "审批策略与别名库",
  agent_permissions: "智能助手权限与自动化",
  models: "自有模型与密钥",
};

export function formatWorkspaceTabTitle(tab?: string | null): string {
  if (!tab) return "智能对话中枢";
  return WORKSPACE_TAB_TITLE_ZH[tab] || "系统设置与治理";
}
