export interface ErpHealth {
  mode: string;
  connected: boolean;
  note?: string;
  baseUrl?: string;
}

export interface ApprovalPolicy {
  requireManagerApproval: boolean;
}

export interface ModelPreset {
  providerType: string;
  label: string;
  protocol: "openai" | "anthropic";
  defaultBaseUrl: string;
  alternateBaseUrls: string[];
  recommendedModels: string[];
  defaultModelId: string;
  capabilities: string[];
  docUrl: string;
  notes: string;
}

export interface ModelProvider {
  id: string;
  name: string;
  providerType: string;
  protocol: "openai" | "anthropic";
  baseUrl: string;
  modelId: string;
  keyMasked: string;
  capabilities: string[];
  isActive: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface AlertSummary {
  openTotal: number;
  criticalCount: number;
  lowStockCount: number;
  orderSlaCount: number;
  backorderOverdueCount: number;
  openWakeupCount: number;
  badgeTotal: number;
  snoozedCount: number;
  resolvedCount: number;
}

export interface HealthResponse {
  status: string;
  version: string;
  erp: ErpHealth;
  activeModel: ModelProvider | null;
  approvalPolicy?: ApprovalPolicy;
  alertSummary?: AlertSummary;
}

export interface CustomerOption {
  id: string;
  label: string;
  priceList: string;
  tierLabel?: string;
  customerGroup?: string;
}

export interface ProductOption {
  id: string;
  label: string;
  englishName: string;
  specification: string;
  model: string;
  uom: string;
  uomConversions?: Record<string, string>;
  minimumSale: string;
  costPrice?: string;
  stockQty?: string;
}

export interface QuotationOptions {
  companies: { id: string; label: string }[];
  customers: CustomerOption[];
  products: ProductOption[];
  defaults: {
    companyId: string;
    transactionDate: string;
    validTill?: string;
  };
}

export interface MatchCandidate {
  productId: string;
  productName?: string;
  englishName?: string;
  confidence: number;
  source: string;
  reason: string;
}

export interface QuotationLine {
  lineNo: number;
  productId: string;
  productName: string;
  englishName?: string;
  specification?: string;
  model?: string;
  uom: string;
  stockUom?: string;
  conversionFactor?: string;
  stockQtyRequired?: string;
  uomWarning?: string;
  quantity: string;
  rate: string;
  stockUomRate?: string;
  amount: string;
  priceSource?: string;
  minimumSaleRate?: string;
  costPrice?: string;
  belowMinimumSale?: boolean;
  stockQty?: string;
  stockShortage?: boolean;
  rawText?: string;
  matchConfidence?: number;
  matchSource?: string;
  matchReason?: string;
  matchCandidates?: MatchCandidate[];
  needsReview?: boolean;
  remark?: string;
}

export interface QuotationDoc {
  id: string;
  revision?: number;
  companyId: string;
  customerId: string;
  customerName: string;
  tierLabel?: string;
  priceList: string;
  transactionDate: string;
  validTill: string;
  currency: string;
  remarks?: string;
  grandTotal: string;
  status: string;
  approvalMode?: number;
  createdBy: string;
  submittedBy?: string;
  confirmedBy?: string;
  confirmNote?: string;
  rejectReason?: string;
  lines: QuotationLine[];
}

export interface HumanDiffItem {
  scope: string;
  field: string;
  label: string;
  before: string;
  after: string;
}

export interface AdvisoryCheck {
  code: string;
  level: "ok" | "warn" | "danger";
  title: string;
  detail: string;
}

export interface ApprovalAdvisory {
  recommendation?: "APPROVE" | "REVIEW" | "REJECT";
  recommendationLabel?: string;
  estimatedMarginPct?: string;
  routingReason?: string;
  summary?: string;
  checks?: AdvisoryCheck[];
}

export interface DecisionOption {
  id: string;
  title: string;
  tag: string;
  grandTotal: string;
  estimatedMarginPct: string;
  deliveryImpact: string;
  riskNote: string;
  recommended: boolean;
}

export interface UnmatchedInquiryItem {
  rawText: string;
  quantity: string;
  uom: string;
  remark: string;
  candidates: MatchCandidate[];
}

export interface ChatQuotationResult {
  recordId: string;
  erpQuotationId: string;
  erpMode: string;
  parseMode: string;
  llmMeta: Record<string, unknown>;
  fallbackNotice: string;
  approvalMode: number;
  approvalModeLabel: string;
  requireManagerApproval: boolean;
  stage: string;
  humanDiff: HumanDiffItem[];
  advisory: ApprovalAdvisory;
  decisionOptions: DecisionOption[];
  selectedOptionId: string;
  submittedBy: string;
  submittedAt: string;
  confirmedBy: string;
  confirmedAt: string;
  rejectReason: string;
  unmatchedItems: UnmatchedInquiryItem[];
  warnings: string[];
  assistantReply: string;
  quotation: QuotationDoc;
  exportUrl: string;
  exportPdfUrl: string;
}

export interface QuotationRecordSummary {
  id: string;
  erpQuotationId: string;
  customerId: string;
  customerName: string;
  priceList: string;
  approvalMode: number;
  status: string;
  parseMode: string;
  sourceMessage: string;
  payload: QuotationDoc;
  createdBy: string;
  confirmedBy: string;
  confirmedAt: string;
  updatedAt: string;
}

export interface SkuAliasRecord {
  id: number;
  customerId: string;
  rawText: string;
  normalizedText: string;
  productId: string;
  uom: string;
  conversionFactor: string;
  confirmCount: number;
  lastConfirmedBy: string;
  updatedAt: string;
}

export interface AuditLogRecord {
  id: number;
  operator: string;
  role: string;
  action: string;
  targetType: string;
  targetId: string;
  status: string;
  detail: Record<string, unknown>;
  createdAt: string;
}

export interface OrderPartnerOption {
  id: string;
  label: string;
  priceList?: string;
  leadDays?: number;
}

export interface OrderLine {
  lineNo: number;
  productId: string;
  productName: string;
  englishName: string;
  bilingualName: string;
  specification: string;
  model: string;
  uom: string;
  stockUom?: string;
  conversionFactor?: string;
  quantity: string;
  shippedQty: string;
  remainingQty: string;
  rate: string;
  amount: string;
  priceSource?: string;
  belowMinimumSale?: boolean;
  aboveCostWarning?: boolean;
  stockQty?: string;
  stockShortage?: boolean;
  rawText?: string;
  englishRequirement?: string;
  remark?: string;
}

export interface OrderDoc {
  id: string;
  orderType: "sales_order" | "purchase_order";
  revision: number;
  companyId: string;
  partnerId: string;
  partnerName: string;
  priceList: string;
  externalPoNo: string;
  transactionDate: string;
  deliveryDate: string;
  currency: string;
  urgency: string;
  remarks: string;
  grandTotal: string;
  status: string;
  approvalMode?: number;
  createdBy: string;
  submittedBy?: string;
  confirmedBy?: string;
  rejectReason?: string;
  lines: OrderLine[];
}

export interface OrderResult {
  recordId: string;
  orderType: "sales_order" | "purchase_order";
  erpOrderId: string;
  erpMode: string;
  parseMode: string;
  profileId: string;
  suggestedProfile: { headerRowHint: number; columnMap: Record<string, string> } | null;
  sourceFilename: string;
  sourceAttachmentUrl: string;
  approvalMode: number;
  approvalModeLabel: string;
  requireManagerApproval: boolean;
  stage: string;
  humanDiff: HumanDiffItem[];
  advisory: ApprovalAdvisory;
  decisionOptions: DecisionOption[];
  submittedBy: string;
  confirmedBy: string;
  rejectReason: string;
  amendmentHistory: { revision: number; operator: string; reason: string; at: string }[];
  unmatchedItems: UnmatchedInquiryItem[];
  assistantReply: string;
  order: OrderDoc;
  exportUrl: string;
  exportPdfUrl: string;
}

export interface OrderSummary {
  id: string;
  orderType: "sales_order" | "purchase_order";
  erpOrderId: string;
  partnerId: string;
  partnerName: string;
  externalPoNo: string;
  status: string;
  parseMode: string;
  payload: OrderDoc;
}

export interface AmendmentPreview {
  orderId: string;
  canApply: boolean;
  added: { productId: string; quantity: string; uom: string; rate: string }[];
  modified: { productId: string; bilingualName: string; oldQty: string; newQty: string; shippedQty: string; oldRate: string; newRate: string }[];
  removed: { productId: string; bilingualName: string; oldQty: string; shippedQty: string; uom: string }[];
  blocked: { productId: string; bilingualName: string; code: string; message: string }[];
}

export interface BackorderRecord {
  id: string;
  salesOrderId: string;
  orderDate: string;
  customerId: string;
  customerName: string;
  productId: string;
  productName: string;
  englishName: string;
  specification: string;
  uom: string;
  orderedQty: string;
  shippedQty: string;
  backorderQty: string;
  cancelledQty: string;
  status: string;
  shortageReason: string;
  expectedReshipDate: string;
  linkedPoId: string;
}

export interface ShipmentRecord {
  id: string;
  salesOrderId: string;
  batchNo: number;
  shipmentType: string;
  shipDate: string;
  operator: string;
  items: {
    productId: string;
    productName: string;
    englishName?: string;
    uom: string;
    orderedQty: string;
    shipQty: string;
    totalShippedQty: string;
    remainingQty: string;
  }[];
  remark: string;
}

export interface ParcelRecord {
  id: string;
  salesOrderId: string;
  shipmentId: string;
  carrierName: string;
  trackingNo: string;
  parcelSeq: string;
  packedItemsSummary: string;
  shippingFee: string;
  shippedAt: string;
  remark: string;
}

export interface AfterSalesRecord {
  id: string;
  salesOrderId: string;
  recordType: string;
  productId: string;
  productName: string;
  quantity: string;
  uom: string;
  reason: string;
  carrierName: string;
  trackingNo: string;
  operator: string;
  createdAt: string;
}

export interface OperationalQAResponse {
  intent: string;
  toolUsed: string;
  answer: string;
  records: Record<string, unknown>[];
}

export interface ScreenshotPurchaseLine {
  lineNo: number;
  rawTitle: string;
  cleanTitle: string;
  productId: string;
  productName: string;
  uom: string;
  quantity: string;
  unitPrice: string;
  matchConfidence: number;
  matchReason: string;
  needsReview: boolean;
}

export interface WakeupTodoRecord {
  id: string;
  backorderId: string;
  salesOrderId: string;
  customerId: string;
  customerName: string;
  productId: string;
  productName: string;
  backorderQty: string;
  restockedQty: string;
  sourceReceiptId: string;
  status: string;
  message: string;
  createdAt: string;
}

export interface ScreenshotPurchaseRecord {
  id: string;
  platform: string;
  externalOrderNo: string;
  shopName: string;
  supplierId: string;
  orderTime: string;
  carrierName: string;
  trackingNo: string;
  subtotalAmount: string;
  freightAmount: string;
  discountAmount: string;
  paidAmount: string;
  mathBalanced: boolean;
  mathDiff: string;
  mathWarning: string;
  parseTrack: string;
  ocrText: string;
  imageFilename: string;
  imageUrl: string;
  targetMode: "po_only" | "po_and_receipt";
  status: string;
  approvalMode: number;
  requireManagerApproval: boolean;
  lines: ScreenshotPurchaseLine[];
  linkedPoId: string;
  receiptId: string;
  wokenBackorders: WakeupTodoRecord[];
  createdBy: string;
  submittedBy: string;
  confirmedBy: string;
  rejectReason: string;
}

export interface AlertRules {
  abcClasses: string[];
  includeFrequentlyUsed: boolean;
  includeCWithMinStock: boolean;
  safetyDays: number;
  restockTargetDays: number;
  urgentSlaHours: number;
  normalSlaHours: number;
  pendingApprovalSlaHours: number;
  enableBackorderOverdue: boolean;
}

export interface AlertRecord {
  id: string;
  fingerprint: string;
  category: "low_stock" | "order_sla" | "backorder_overdue" | string;
  severity: "critical" | "warning" | "info" | string;
  title: string;
  message: string;
  targetRole: string;
  entityType: string;
  entityId: string;
  status: "open" | "snoozed" | "resolved" | string;
  snoozedUntil: string;
  snoozeReason: string;
  resolvedReason: string;
  resolvedBy: string;
  resolvedAt: string;
  linkedActionId: string;
  payload: Record<string, unknown>;
  firstDetectedAt: string;
  lastDetectedAt: string;
  updatedAt: string;
}

export interface AlertInboxData {
  scannedAt?: string;
  summary: AlertSummary;
  rules: AlertRules;
  alerts: AlertRecord[];
  wakeupTodos: WakeupTodoRecord[];
  activeDetected?: number;
  autoResolvedCount?: number;
}

export interface AlertDraftPoResult {
  alert: AlertRecord | null;
  purchaseOrder: {
    erpOrderId: string;
    partnerId: string;
    partnerName: string;
    grandTotal: string;
    status: string;
    approvalMode: number;
    exportXlsxUrl: string;
    exportPdfUrl: string;
  };
  summary: AlertSummary;
  message: string;
}

// --- v2-Batch 1: Unified Semantic Router & Offline Multi-Format Document Preview ---

export interface DocLinkRef {
  docType: string;
  docId: string;
  label?: string;
}

export interface V2WorkflowInfo {
  id: string;
  name: string;
  category: string;
  widget: string;
  description: string;
  samplePrompt: string;
}

export interface V2CanvasInstruction {
  widget: "quotation" | "orders" | "fulfillment" | "screenshot" | "alerts" | "governance" | "models" | "welcome" | "keep" | string;
  title: string;
  props: Record<string, unknown>;
}

export interface VisualActionStep {
  stepNo: number;
  action: "navigate" | "focus_and_type" | "fill_child_row" | "api_notice" | "await_confirm" | string;
  label: string;
  erpRoute?: string[];
  erpField?: string;
  webSelector?: string;
  value?: string;
  riskLevel: "read" | "write_draft" | "confirm_gate" | string;
}

export interface VisualActionPlan {
  planId: string;
  workflowId: string;
  title: string;
  requiresFinalConfirm: boolean;
  steps: VisualActionStep[];
}

export interface V2DispatchResponse {
  workflowId: string;
  workflowName: string;
  matchType: "builtin" | "unmatched" | string;
  confidence: number;
  reply: string;
  docLinks: DocLinkRef[];
  previewDoc?: DocLinkRef;
  suggestedWorkflows?: V2WorkflowInfo[];
  canvas: V2CanvasInstruction;
  visualPlan?: VisualActionPlan;
  data: Record<string, unknown>;
}

export interface DocumentFileEntry {
  fileKey: string;
  label: string;
  filename: string;
  kind: "pdf" | "xlsx" | "docx" | "image" | "text" | string;
  mimeType: string;
  sizeBytes: number;
  streamUrl: string;
  downloadUrl: string;
  previewDataUrl: string;
}

export interface DocumentFilesBundle {
  docType: string;
  docTypeLabel: string;
  docId: string;
  title: string;
  partnerName: string;
  status: string;
  files: DocumentFileEntry[];
}

export interface XlsxPreviewSheet {
  name: string;
  rows: string[][];
  maxCols: number;
  mergedRanges: string[];
}

export interface DocxPreviewBlock {
  type: "heading" | "paragraph" | "table";
  style?: string;
  text?: string;
  rows?: string[][];
}

export interface DocumentFilePreviewData extends DocumentFileEntry {
  sheets?: XlsxPreviewSheet[];
  blocks?: DocxPreviewBlock[];
  content?: string;
}

export interface AuthWhoAmI {
  authenticated: boolean;
  authMode: "erpnext_session" | "synthetic_demo" | string;
  allowRoleSwitch: boolean;
  operator: string;
  displayName: string;
  role: string;
  roles: string[];
}

export interface ErpPageContext {
  route: string[];
  viewType: string;
  doctype: string;
  docname: string;
  title: string;
  isDirty: boolean;
  user: string;
  fullName: string;
  roles: string[];
  lang: string;
}

// --- v2-Batch 4: L2 Dynamic Planner & Personal Shortcuts ---

export interface DynamicPlanStep {
  stepNo: number;
  tool: string;
  toolLabel: string;
  title: string;
  riskLevel: "read" | "ui_read" | "write" | string;
  params: Record<string, unknown>;
  allowed: boolean;
  permissionWarning: string;
}

export interface DynamicPlanSpec {
  needsClarification: boolean;
  clusterKey: string;
  title: string;
  summary: string;
  clarificationQuestions: string[];
  clarificationChips: string[];
  steps: DynamicPlanStep[];
  canExecute: boolean;
  blockedReasons: string[];
  hasWriteStep: boolean;
}

export interface DynamicPlanRecord {
  id: string;
  operator: string;
  role: string;
  prompt: string;
  feedbackHistory: string[];
  clusterKey: string;
  status: "planned" | "clarifying" | "executed" | string;
  plan: DynamicPlanSpec;
  createdAt: string;
  updatedAt: string;
}

export interface DynamicPlanExecutionResult {
  intent: DynamicPlanRecord;
  summary: string;
  stepResults: Record<string, unknown>[];
  table: {
    title: string;
    columns: string[];
    rows: string[][];
    docLinks?: DocLinkRef[];
  } | null;
  exportDownloadUrl: string;
  exportFilename: string;
  docLinks: DocLinkRef[];
}

export interface PersonalShortcutRecord {
  id: string;
  ownerOperator: string;
  title: string;
  promptTemplate: string;
  toolSequence: string[];
  useCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface EvolutionConfig {
  enabled: boolean;
  scheduleDay: string;
  scheduleHour: number;
  lookbackDays: number;
  activeRecentDays: number;
  minOccurrences: number;
  minDistinctUsers: number;
  minMultiUserOccurrences: number;
  minConsistency: number;
  minPositiveRate: number;
  emptyWeekSilent: boolean;
}

export interface WorkflowCandidateRecord {
  id: string;
  clusterKey: string;
  title: string;
  description: string;
  triggerKeywords: string[];
  samplePrompt: string;
  toolSequence: string[];
  stepTemplates: { stepNo: number; tool: string; title: string; params: Record<string, unknown> }[];
  evidence: {
    occurrences30d: number;
    occurrences7d: number;
    distinctUsers: number;
    userList: string[];
    consistencyRate: number;
    positiveRate: number;
    estimatedWeeklyMinutesSaved: number;
    samplePrompts: string[];
  };
  sandboxCheck: {
    passed: boolean;
    allowedRoles: string[];
    requiresConfirm: boolean;
    hasWriteStep?: boolean;
    notes: string;
  };
  status: "pending_boss" | "approved" | "rejected";
  reviewNote: string;
  reviewedBy: string;
  reviewedAt: string;
  promotedWorkflowId: string;
  reportId: string;
  createdAt: string;
  updatedAt: string;
}

export interface EvolvedWorkflowRecord {
  id: string;
  clusterKey: string;
  name: string;
  category: string;
  description: string;
  triggerKeywords: string[];
  samplePrompt: string;
  toolSequence: string[];
  stepTemplates: { stepNo: number; tool: string; title: string; params: Record<string, unknown> }[];
  allowedRoles: string[];
  version: number;
  previousVersions: Record<string, unknown>[];
  status: "active" | "disabled";
  hitCount: number;
  approvedBy: string;
  approvedAt: string;
  updatedAt: string;
}

export interface ReflectionReportRecord {
  id: string;
  triggerMode: string;
  windowStart: string;
  windowEnd: string;
  tracesScanned: number;
  clustersEvaluated: number;
  proposalsGenerated: number;
  silentWeek: boolean;
  summary: string;
  details: Record<string, unknown>;
  triggeredBy: string;
  createdAt: string;
}

export interface IgnoredClusterRecord {
  clusterKey: string;
  reason: string;
  ignoredBy: string;
  ignoredAt: string;
}

export interface EvolutionOverviewData {
  config: EvolutionConfig;
  pendingBossCount: number;
  activeEvolvedCount: number;
  candidates: WorkflowCandidateRecord[];
  evolvedWorkflows: EvolvedWorkflowRecord[];
  reports: ReflectionReportRecord[];
  ignoredClusters: IgnoredClusterRecord[];
}

export interface ComputerUsePolicy {
  enabled: boolean;
  allowedHosts: string[];
  requireScreenshotConfirm: boolean;
  allowFileDownloadToPreview: boolean;
  maxStepsPerTask: number;
}

export interface ComputerUseStep {
  stepNo: number;
  action: string;
  ariaRef: string;
  label: string;
  riskLevel: "read" | "irreversible" | string;
  requiresHumanConfirm: boolean;
  status: "pending" | "done" | "awaiting_confirm" | "cancelled";
}

export interface ComputerUseTaskRecord {
  id: string;
  operator: string;
  role: string;
  prompt: string;
  targetUrl: string;
  targetHost: string;
  status: "planned" | "awaiting_confirm" | "completed" | "cancelled";
  confirmationToken: string;
  policy: {
    allowedHostMatched: string;
    playwrightInstalled: boolean;
    engineMode: string;
  };
  ariaTree: { ref: string; role: string; name: string; value: string }[];
  steps: ComputerUseStep[];
  snapshots: {
    stepNo: number;
    phase: string;
    label: string;
    imageUrl: string;
    capturedAt: string;
  }[];
  artifacts: {
    fileKey: string;
    label: string;
    filename: string;
  }[];
  auditSummary: string;
  createdAt: string;
  updatedAt: string;
}
