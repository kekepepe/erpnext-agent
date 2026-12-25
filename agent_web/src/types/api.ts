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
  recommendation?: "APPROVE" | "REVIEW" | "REJECT" | "PENDING_VERIFICATION";
  recommendationLabel?: string;
  estimatedMarginPct?: string | null;
  pendingVerification?: boolean;
  missingEvidence?: string[];
  routingReason?: string;
  summary?: string;
  checks?: AdvisoryCheck[];
}

export interface DecisionOption {
  id: string;
  title: string;
  tag: string;
  grandTotal: string;
  estimatedMarginPct: string | null;
  deliveryImpact: string;
  riskNote: string;
  recommended: boolean;
}

export interface DraftSaveResult {
  saved: boolean;
  erpDocId: string;
  docType: "quotation" | "sales_order" | "purchase_order" | string;
  status: string;
  readBackVerified?: boolean;
  message: string;
}

export interface AiAnalysisResult {
  status: "completed" | "pending_verification" | "failed" | string;
  pendingVerification: boolean;
  missingEvidence?: string[];
  errorCode?: string;
  message?: string;
  analysis?: Record<string, unknown> | null;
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
  draftSaveResult?: DraftSaveResult;
  aiAnalysisResult?: AiAnalysisResult;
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
  draftSaveResult?: DraftSaveResult;
  aiAnalysisResult?: AiAnalysisResult;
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
  draftSaveResult?: DraftSaveResult;
  aiAnalysisResult?: AiAnalysisResult;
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
  draftSaveResult?: DraftSaveResult;
  aiAnalysisResult?: AiAnalysisResult;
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
  draftSaveResult?: DraftSaveResult;
  aiAnalysisResult?: AiAnalysisResult;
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
  canonicalRoles?: string[];
  isAdmin?: boolean;
  scopes?: {
    companies: string[] | null;
    warehouses: string[] | null;
  };
  policyVersion?: number;
}

// --- v2.1 Batch 0: Agent Identity, Tool Catalog & Permission Policy ---

export interface AgentL4NativeAction {
  action: string;
  zhName: string;
  note: string;
}

export interface AgentEffectiveToolPermission {
  toolId: string;
  zhName: string;
  batch: "A" | "B" | "C" | "D" | string;
  riskLevel: "L0" | "L1" | "L2" | "L3" | string;
  enabledInBatch: boolean;
  description: string;
  dataSource: string;
  erpAllowed: boolean;
  adminAllowed: boolean;
  effectiveAllowed: boolean;
  canExport: boolean;
  allowSanitizedLlm: boolean;
  allowedFields: string[];
  maskedFields: string[];
  dataScopeNote: string;
  requireExtraConfirm: boolean;
  denialReason: string;
}

export interface AgentMyPermissionsData {
  actor: AuthWhoAmI;
  policyVersion: number;
  isAdmin: boolean;
  summary: {
    totalCatalogTools: number;
    enabledInCurrentBatch: number;
    permittedToolsCount: number;
    canExport: boolean;
    allowSanitizedLlm: boolean;
  };
  tools: AgentEffectiveToolPermission[];
  l4NativeOnly: AgentL4NativeAction[];
}

export interface AgentToolCatalogItem {
  toolId: string;
  zhName: string;
  batch: "A" | "B" | "C" | "D" | string;
  riskLevel: "L0" | "L1" | "L2" | "L3" | string;
  enabledInBatch: boolean;
  description: string;
  forbiddenConditions: string;
  version: string;
  dataSource: string;
  erpAllowedRoles: string[];
  requiresExportPerm: boolean;
  availableFields: string[];
  sensitiveFields: string[];
  retryable: boolean;
}

export interface AgentRoleToolOverride {
  enabled: boolean;
  requireConfirm: boolean;
  dataScopeNote: string;
}

export interface AgentRolePolicy {
  roleCode: string;
  canonicalRole: string;
  zhLabel: string;
  canExport: boolean;
  allowSanitizedLlm: boolean;
  allowedWarehouses: string[];
  blockedFields: string[];
  toolOverrides: Record<string, AgentRoleToolOverride>;
}

export interface AgentPolicyChangeDiff {
  field: string;
  before: unknown;
  after: unknown;
}

export interface AgentPolicyChangeLog {
  id: number;
  policyVersion: number;
  operator: string;
  role: string;
  targetRole: string;
  summary: string;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  diff: AgentPolicyChangeDiff[];
  createdAt: string;
}

export interface AgentPolicyMatrixData {
  policyVersion: number;
  roles: AgentRolePolicy[];
  catalog: AgentToolCatalogItem[];
  l4NativeOnly: AgentL4NativeAction[];
  changeLogs: AgentPolicyChangeLog[];
}

export interface AgentRolePolicyUpdateRequest {
  canExport: boolean;
  allowSanitizedLlm: boolean;
  allowedWarehouses: string[];
  blockedFields: string[];
  toolOverrides: Record<string, AgentRoleToolOverride>;
  note?: string;
}

export interface AgentRolePolicyUpdateResult {
  policyVersion: number;
  rolePolicy: AgentRolePolicy;
  changeLog: AgentPolicyChangeLog;
}

// --- v2.1 Batch A: Conversational Agent Sessions, Runs, SSE Events & Working Quote ---

export type AgentEventType =
  | "run_started"
  | "model_started"
  | "model_finished"
  | "summary"
  | "plan_preview"
  | "tool_started"
  | "tool_finished"
  | "source_refs"
  | "page_action"
  | "awaiting_clarification"
  | "awaiting_confirmation"
  | "resumed"
  | "write_verified"
  | "reply_delta"
  | "run_completed"
  | "run_partial"
  | "run_failed"
  | "run_stopped";

export type AgentRunStatus =
  | "queued"
  | "running"
  | "awaiting_clarification"
  | "awaiting_confirmation"
  | "completed"
  | "partial"
  | "failed"
  | "stopped"
  | string;

export type AgentExecutionMode = "llm" | "deterministic" | string;

export interface AgentRunTiming {
  acceptedAtMs: number;
  endedAtMs: number | null;
  totalMs: number;
  waitMs: number;
  activeProcessingMs: number;
  modelResponseMs: number | null;
  thinkingMs: number | null;
  thinkingAvailable: boolean;
  toolActiveMs: number;
  toolCallCount: number;
  otherProcessingMs: number;
  incompleteCount?: number;
}

export interface AgentSourceRef {
  kind?: "document" | "attachment" | "knowledge" | "stock" | "price" | string;
  docType?: string;
  docId?: string;
  fileId?: string;
  fileName?: string;
  label: string;
  location?: string;
  version?: string;
  asOf?: string;
  snippet?: string;
}

export interface AgentRunEvent {
  runId: string;
  seq: number;
  timestamp: string;
  timestampMs: number;
  type: AgentEventType;
  callId?: string;
  parentRef?: string;
  parallelGroupId?: string;
  attempt?: number;
  durationMs?: number | null;
  payload: Record<string, unknown>;
  timing?: AgentRunTiming;
}

export interface AgentAttachmentRef {
  id: string;
  sessionId?: string;
  filename: string;
  mimeType?: string;
  sizeBytes?: number;
  kind?: string;
  uploadedBy?: string;
  createdAt?: string;
  downloadUrl?: string;
  previewUrl?: string;
}

export interface AgentClarificationCandidate {
  productId: string;
  productName: string;
  englishName?: string;
  specification?: string;
  model?: string;
  uom?: string;
  confidence?: number;
  reason?: string;
}

export interface AgentClarificationItem {
  rowId: string;
  lineNo?: number;
  rawText: string;
  sourceLocation?: string;
  question?: string;
  candidates: AgentClarificationCandidate[];
}

export interface AgentPendingClarification {
  runId?: string;
  prompt?: string;
  items: AgentClarificationItem[];
}

export interface AgentWorkingQuoteLine {
  rowId: string;
  lineNo: number;
  rawText?: string;
  sourceLocation?: string;
  productId?: string;
  productName?: string;
  englishName?: string;
  specification?: string;
  model?: string;
  quantity: string | number;
  uom: string;
  stockUom?: string;
  conversionFactor?: string | number;
  unitPrice?: string | number | null;
  amount?: string | number | null;
  currency?: string;
  priceSource?: string;
  priceList?: string;
  priceBasis?: string;
  stockQty?: string | number | null;
  availableQty?: string | number | null;
  shortageQty?: string | number | null;
  warehouse?: string;
  asOf?: string;
  status?: "matched" | "ambiguous" | "unmatched" | "pending" | string;
  warning?: string;
  candidates?: AgentClarificationCandidate[];
}

export interface AgentWorkingQuoteDiffItem {
  rowId?: string;
  lineNo?: number;
  field: string;
  label?: string;
  before: string | number | null;
  after: string | number | null;
  deltaAmount?: string | number | null;
}

export interface AgentWorkingQuote {
  quoteRef?: string;
  version: number;
  isTemporary?: boolean;
  savedToErp?: boolean;
  customerId?: string;
  customerName?: string;
  priceList?: string;
  tierLabel?: string;
  currency?: string;
  warehouse?: string;
  asOf?: string;
  grandTotal?: string | number | null;
  previousGrandTotal?: string | number | null;
  deltaGrandTotal?: string | number | null;
  readOnlyConstraint?: boolean;
  notes?: string[];
  lines: AgentWorkingQuoteLine[];
  unmatchedLines?: AgentWorkingQuoteLine[];
  diffs?: AgentWorkingQuoteDiffItem[];
}

// --- v2.1 Batch B: Cross-Business Structured Results & Restricted Export Artifacts ---

export interface AgentResultColumn {
  key: string;
  label: string;
  align?: "left" | "right" | "center";
  kind?: "text" | "number" | "money" | "doc_link" | "status" | "badge";
}

export interface AgentExportArtifact {
  exportId: string;
  filename: string;
  format: "xlsx" | "pdf" | string;
  downloadUrl: string;
  rowCount: number;
  coverage?: string;
  source?: string;
  asOf?: string;
}

export interface AgentStructuredResult {
  resultRef: string;
  kind:
    | "shortage"
    | "backorders"
    | "stock"
    | "documents"
    | "shipments"
    | "tracking"
    | "alerts"
    | "summary"
    | "comparison"
    | string;
  title: string;
  source: "erpnext" | "assistant_ledger" | "synthetic" | "upload" | "merged" | string;
  sourceLabel?: string;
  coverage?: string;
  asOf?: string;
  complete?: boolean;
  page?: number;
  pageSize?: number;
  total?: number;
  hasMore?: boolean;
  warnings?: string[];
  columns: AgentResultColumn[];
  rows: Record<string, unknown>[];
  summary?: Record<string, unknown>;
  exports?: AgentExportArtifact[];
}

// --- v2.1 Batch C: Temporary Working Draft, Human Confirmation Gate, Bilingual/Screenshot Checks & Read-Back ---

export interface AgentDraftDiffItem {
  rowId?: string;
  lineNo?: number;
  field: string;
  label?: string;
  before: unknown;
  after: unknown;
}

export interface AgentBilingualReviewState {
  required: boolean;
  verified: boolean;
  verifiedRef?: string;
  rows: {
    rowId: string;
    rawText: string;
    productId?: string;
    productName?: string;
    englishName?: string;
    quantity?: string;
    uom?: string;
    status: string;
  }[];
}

export interface AgentScreenshotCheckState {
  platform: string;
  externalOrderNo: string;
  shopName?: string;
  subtotalAmount: string;
  freightAmount: string;
  discountAmount: string;
  paidAmount: string;
  mathBalanced: boolean;
  mathDiff: string;
  duplicateBlocked?: boolean;
  warning?: string;
}

export interface AgentWorkingDraft {
  draftRef: string;
  docType: "quotation" | "sales_order" | "purchase_order" | string;
  docTypeLabel?: string;
  action: "create" | "update" | string;
  targetDocId?: string;
  targetVersion?: string | number;
  version: number;
  isTemporary: boolean;
  savedToErp: boolean;
  partnerId?: string;
  partnerName?: string;
  currency?: string;
  grandTotal?: string;
  lines: Record<string, unknown>[];
  differences?: AgentDraftDiffItem[];
  validation?: {
    valid: boolean;
    issues: string[];
    warnings: string[];
  };
  bilingualReview?: AgentBilingualReviewState | null;
  screenshotCheck?: AgentScreenshotCheckState | null;
}

export interface AgentPendingConfirmation {
  confirmationId: string;
  runId: string;
  action: "create_draft" | "update_draft" | string;
  docType: string;
  docTypeLabel?: string;
  targetDocId?: string;
  targetVersion?: string | number;
  draftRef: string;
  draftVersion: number;
  status:
    | "pending"
    | "confirmed"
    | "cancelled"
    | "expired"
    | "invalidated"
    | "executed"
    | "pending_verification"
    | string;
  expiresAt?: string;
  summary: string;
  impactSummary: string;
  partnerName?: string;
  grandTotal?: string;
  currency?: string;
  lines?: Record<string, unknown>[];
  differences?: AgentDraftDiffItem[];
  warnings?: string[];
  validationPassed?: boolean;
  readBackRequired?: boolean;
}

export interface AgentWriteVerification {
  docType: string;
  docId: string;
  version?: string | number;
  verified: boolean;
  docstatus?: number;
  grandTotal?: string;
  lineCount?: number;
  summary: string;
}

export interface AgentConfirmationDecisionResult {
  confirmationId: string;
  status: string;
  decision: "confirm" | "cancel" | string;
  runId: string;
  sessionId: string;
  docType?: string;
  docId?: string;
  version?: string | number;
  readBackVerified: boolean;
  writeVerification?: AgentWriteVerification | null;
  message: string;
  timing?: AgentRunTiming;
}

// --- v2.1 Batch D: ERP Page View Action & Client Feedback ---

export interface AgentPageActionPayload {
  callId?: string;
  runId?: string;
  action: "open_erp_view" | "highlight" | "human_takeover" | string;
  targetKind?: "document" | "list" | string;
  doctype?: string;
  docname?: string;
  erpRoute?: string[];
  nativeTodoNote?: string;
  protectUnsaved?: boolean;
  status?: "pending_client_ack" | "navigated" | "blocked_unsaved" | "human_takeover" | "failed" | string;
  detail?: string;
}

export interface AgentPageFeedbackResult {
  recorded: boolean;
  event?: AgentRunEvent;
}

// --- v2.1 CR-003: Agent Task Memories ---

export interface AgentSavedMemory {
  memoryId: string;
  id?: string;
  title: string;
  promptTemplate: string;
  toolSequence: string[];
  useCount: number;
  createdAt: string;
  updatedAt?: string;
  ownerOperator?: string;
}

export interface AgentEnterpriseProcedure {
  id: string;
  name: string;
  category?: string;
  description?: string;
  samplePrompt?: string;
  toolSequence?: string[];
  allowedRoles?: string[];
  status?: string;
  hitCount?: number;
}

export interface AgentBuiltinProcedure {
  id: string;
  title: string;
  category?: string;
  description?: string;
  samplePrompt?: string;
  toolSequence?: string[];
}

export interface AgentMemoriesData {
  personal: AgentSavedMemory[];
  enterprise: AgentEnterpriseProcedure[];
  builtinProcedures: AgentBuiltinProcedure[];
}

export interface AgentSessionMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  runId?: string;
  attachments?: AgentAttachmentRef[];
  createdAt?: string;
}

export interface AgentRunStartResponse {
  sessionId: string;
  runId: string;
  parentRunId?: string;
  status: AgentRunStatus;
  executionMode: AgentExecutionMode;
  streamUrl: string;
  pollUrl: string;
  timing: AgentRunTiming;
}

export interface AgentRunStopResponse {
  runId: string;
  status: "stopped" | string;
  completedCalls: { callId?: string; toolId?: string; zhName?: string; summary?: string }[];
  cancelledCalls: { callId?: string; toolId?: string; zhName?: string; reason?: string }[];
  pendingVerification: { callId?: string; toolId?: string; zhName?: string; reason?: string }[];
  timing?: AgentRunTiming;
}

export interface AgentRunDetail {
  runId: string;
  sessionId: string;
  operator?: string;
  userMessage?: string;
  status: AgentRunStatus;
  executionMode: AgentExecutionMode;
  readOnly?: boolean;
  streamUrl?: string;
  pollUrl?: string;
  events: AgentRunEvent[];
  timing: AgentRunTiming;
  finalReply: string;
  workingQuote?: AgentWorkingQuote | null;
  workingResult?: AgentStructuredResult | null;
  workingDraft?: AgentWorkingDraft | null;
  pendingConfirmation?: AgentPendingConfirmation | null;
  writeVerification?: AgentWriteVerification | null;
  exports?: AgentExportArtifact[];
  pendingClarification?: AgentPendingClarification | null;
  sources?: AgentSourceRef[];
  canvasHint?: { open?: boolean; kind?: string; title?: string } | null;
  stopSummary?: AgentRunStopResponse | null;
  createdAt?: string;
  updatedAt?: string;
}

export interface AgentSessionSummary {
  sessionId: string;
  id?: string;
  title: string;
  operator?: string;
  ownerOperator?: string;
  companyId?: string;
  readOnly?: boolean;
  constraints?: { readOnly?: boolean };
  activeDocRef?: DocLinkRef | null;
  contextConflict?: DocLinkRef | null;
  lastRunId?: string | null;
  attachmentCount?: number;
  runCount?: number;
  lastRunStatus?: AgentRunStatus;
  hasWorkingQuote?: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface AgentSessionDetail extends AgentSessionSummary {
  pageContext?: ErpPageContext | null;
  attachments: AgentAttachmentRef[];
  messages?: AgentSessionMessage[];
  runs: AgentRunDetail[];
  workingQuote?: AgentWorkingQuote | null;
  workingResult?: AgentStructuredResult | null;
  workingDraft?: AgentWorkingDraft | null;
  pendingConfirmation?: AgentPendingConfirmation | null;
  writeVerification?: AgentWriteVerification | null;
  exports?: AgentExportArtifact[];
  pendingClarification?: AgentPendingClarification | null;
  sources?: AgentSourceRef[];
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

// --- v2.1 CR-006: External Agent Connector (MCP + OpenAPI) Governance ---

export type AgentConnectorTokenStatus = "active" | "revoked" | string;
export type AgentConnectorProtocol = "mcp" | "openapi" | string;

export interface AgentConnectorTokenItem {
  tokenId: string;
  tokenPrefix: string;
  name: string;
  clientHint: string;
  ownerOperator: string;
  ownerDisplayName: string;
  status: AgentConnectorTokenStatus;
  readOnly: boolean;
  allowDraftRequest: boolean;
  allowedTools: string[];
  allowedWarehouses: string[];
  rateLimitPerMin: number;
  createdAt: string;
  expiresAt: string;
  lastUsedAt?: string | null;
  revokedAt?: string | null;
  revokedBy?: string | null;
}

export interface AgentConnectorTokensData {
  isAdmin: boolean;
  mcpEndpointPath: string;
  openApiBasePath: string;
  erpMode: string;
  tokens: AgentConnectorTokenItem[];
}

export interface AgentConnectorTokenCreateRequest {
  name: string;
  clientHint?: string;
  expiresInDays?: number;
  readOnly?: boolean;
  allowDraftRequest?: boolean;
  allowedTools?: string[];
  allowedWarehouses?: string[];
}

export interface AgentConnectorTokenIssueResult {
  token: AgentConnectorTokenItem;
  plainToken: string;
  mcpEndpointPath: string;
  openApiBasePath: string;
  warning: string;
}

export interface AgentConnectorTokenRevokeResult {
  revoked: boolean;
  tokenId: string;
  status: string;
  revokedAt?: string | null;
  revokedBy?: string | null;
}

export interface AgentConnectorAuditLog {
  id: number | string;
  auditId: string;
  createdAt: string;
  tokenId: string;
  tokenName: string;
  ownerOperator: string;
  protocol: AgentConnectorProtocol;
  method: string;
  toolId: string;
  clientName: string;
  status: string;
  httpStatus: number;
  summary: string;
  argumentsPreview?: Record<string, unknown>;
  confirmationId?: string | null;
  durationMs: number;
}

export interface AgentConnectorConfirmationItem {
  confirmationId: string;
  sessionId: string;
  runId: string;
  ownerOperator: string;
  tokenId: string;
  tokenName: string;
  action: string;
  docType: string;
  targetDocId?: string | null;
  draftRef: string;
  draftVersion: number;
  status:
    | "pending"
    | "executed"
    | "cancelled"
    | "expired"
    | "failed"
    | "pending_verification"
    | string;
  impactSummary: string;
  diff: unknown[];
  payloadSummary?: Record<string, unknown>;
  resultDocId?: string | null;
  readBackVerified: boolean;
  expiresAt: string;
  createdAt: string;
  updatedAt: string;
}
