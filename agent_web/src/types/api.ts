export interface ErpHealth {
  mode: string;
  connected: boolean;
  note?: string;
  baseUrl?: string;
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

export interface HealthResponse {
  status: string;
  version: string;
  erp: ErpHealth;
  activeModel: ModelProvider | null;
}

export interface QuotationLine {
  lineNo: number;
  productId: string;
  productName: string;
  englishName?: string;
  specification?: string;
  model?: string;
  uom: string;
  quantity: string;
  rate: string;
  amount: string;
  priceSource?: string;
  minimumSaleRate?: string;
  belowMinimumSale?: boolean;
  stockQty?: string;
  remark?: string;
}

export interface QuotationDoc {
  id: string;
  companyId: string;
  customerId: string;
  customerName: string;
  tierLabel?: string;
  priceList: string;
  transactionDate: string;
  validTill: string;
  currency: string;
  grandTotal: string;
  status: string;
  approvalMode?: number;
  createdBy: string;
  confirmedBy?: string;
  confirmNote?: string;
  lines: QuotationLine[];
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
  warnings: string[];
  assistantReply: string;
  quotation: QuotationDoc;
  exportUrl: string;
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
