import type {
  AfterSalesRecord,
  AlertDraftPoResult,
  AlertInboxData,
  AlertRecord,
  AlertRules,
  AlertSummary,
  AmendmentPreview,
  ApprovalPolicy,
  AuditLogRecord,
  AuthWhoAmI,
  BackorderRecord,
  ChatQuotationResult,
  ComputerUsePolicy,
  ComputerUseTaskRecord,
  DocumentFilePreviewData,
  DocumentFilesBundle,
  DynamicPlanExecutionResult,
  DynamicPlanRecord,
  EvolutionConfig,
  EvolutionOverviewData,
  EvolvedWorkflowRecord,
  HealthResponse,
  ModelPreset,
  ModelProvider,
  OperationalQAResponse,
  OrderPartnerOption,
  OrderResult,
  OrderSummary,
  ParcelRecord,
  PersonalShortcutRecord,
  ProductOption,
  QuotationOptions,
  QuotationRecordSummary,
  ReflectionReportRecord,
  ScreenshotPurchaseRecord,
  ShipmentRecord,
  SkuAliasRecord,
  V2DispatchResponse,
  V2WorkflowInfo,
  WakeupTodoRecord,
  WorkflowCandidateRecord,
} from "../types/api";

export interface ActorIdentity {
  operator: string;
  role: string;
  label: string;
}

export function getApiBase(): string {
  if (typeof window === "undefined") return "";
  const params = new URLSearchParams(window.location.search);
  const raw = (params.get("apiBase") || "").trim();
  return raw ? raw.replace(/\/+$/, "") : "";
}

export function resolveApiUrl(path: string): string {
  if (!path) return "";
  if (/^https?:\/\//i.test(path)) return path;
  const base = getApiBase();
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

async function requestJson<T>(
  url: string,
  options: RequestInit & { actor?: ActorIdentity; idempotencyKey?: string } = {},
): Promise<T> {
  const headers = new Headers(options.headers || {});
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (!isFormData && !headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (options.actor) {
    headers.set("X-Operator", options.actor.operator);
    headers.set("X-Role", options.actor.role);
  }
  if (options.idempotencyKey) {
    headers.set("Idempotency-Key", options.idempotencyKey);
  }
  const resp = await fetch(resolveApiUrl(url), { credentials: "same-origin", ...options, headers });
  const text = await resp.text();
  let parsed: any = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = null;
  }
  if (!resp.ok) {
    const detail = parsed?.detail;
    const message =
      (typeof detail === "string" ? detail : detail?.message) ||
      parsed?.error?.message ||
      `请求失败（HTTP ${resp.status}）`;
    throw new Error(message);
  }
  return parsed as T;
}

export const apiClient = {
  getHealth: () => requestJson<HealthResponse>("/health"),

  getQuotationOptions: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: QuotationOptions }>("/api/v1/erp/quotation-options", { actor });
    return res.data;
  },

  lookupPriceQuote: async (
    payload: { customerId: string; productId: string; quantity: string; uom?: string; proposedRate?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{
      data: {
        uom: string;
        conversionFactor: string;
        uomWarning?: string | null;
        selected: { rate: string; sourceLabel: string };
      };
    }>("/api/v1/erp/price-quote", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  quickCreateProduct: async (
    payload: {
      id: string;
      label: string;
      englishName?: string;
      specification?: string;
      model?: string;
      uom?: string;
      boxFactor?: string;
      tier2Price: string;
      minimumSale?: string;
      stockQty?: string;
      bindAliasRawText?: string;
      bindCustomerId?: string;
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: { product: ProductOption; alias: SkuAliasRecord | null } }>(
      "/api/v1/erp/products/quick",
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  getApprovalPolicy: async () => {
    const res = await requestJson<{ data: ApprovalPolicy }>("/api/v1/policies/approval");
    return res.data;
  },

  updateApprovalPolicy: async (requireManagerApproval: boolean, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ApprovalPolicy }>("/api/v1/policies/approval", {
      method: "PUT",
      body: JSON.stringify({ requireManagerApproval }),
      actor,
    });
    return res.data;
  },

  listAliases: async () => {
    const res = await requestJson<{ data: { aliases: SkuAliasRecord[] } }>("/api/v1/aliases");
    return res.data.aliases;
  },

  upsertAlias: async (
    payload: { rawText: string; productId: string; customerId?: string; uom?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: SkuAliasRecord }>("/api/v1/aliases", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  deleteAlias: async (aliasId: number) => {
    await requestJson(`/api/v1/aliases/${aliasId}`, { method: "DELETE" });
  },

  listAuditLogs: async () => {
    const res = await requestJson<{ data: { logs: AuditLogRecord[] } }>("/api/v1/audit-logs");
    return res.data.logs;
  },

  getPresets: async () => {
    const res = await requestJson<{ data: { presets: ModelPreset[] } }>("/api/v1/models/presets");
    return res.data.presets;
  },

  listProviders: async () => {
    const res = await requestJson<{ data: { providers: ModelProvider[] } }>("/api/v1/models/providers");
    return res.data.providers;
  },

  upsertProvider: async (
    payload: {
      id?: string;
      name: string;
      providerType: string;
      protocol: "openai" | "anthropic";
      baseUrl: string;
      modelId: string;
      apiKey?: string;
      capabilities?: string[];
      isActive?: boolean;
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: ModelProvider }>("/api/v1/models/providers", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  activateProvider: async (providerId: string) => {
    const res = await requestJson<{ data: ModelProvider }>(`/api/v1/models/providers/${providerId}/activate`, {
      method: "POST",
    });
    return res.data;
  },

  deleteProvider: async (providerId: string) => {
    await requestJson(`/api/v1/models/providers/${providerId}`, { method: "DELETE" });
  },

  testConnection: async (payload: {
    providerId?: string;
    protocol?: string;
    baseUrl?: string;
    modelId?: string;
    apiKey?: string;
  }) => {
    const res = await requestJson<{ data: { ok: boolean; replyPreview: string; latencyMs: number } }>(
      "/api/v1/models/test",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
    return res.data;
  },

  sendQuotationChat: async (
    message: string,
    approvalMode: number,
    actor: ActorIdentity,
    idempotencyKey: string,
  ) => {
    const res = await requestJson<{ data: ChatQuotationResult }>("/api/v1/chat/quotation", {
      method: "POST",
      body: JSON.stringify({ message, approvalMode }),
      actor,
      idempotencyKey,
    });
    return res.data;
  },

  uploadInquiryFile: async (
    file: File,
    message: string,
    customerId: string,
    approvalMode: number,
    actor: ActorIdentity,
    idempotencyKey: string,
  ) => {
    const form = new FormData();
    form.append("file", file);
    form.append("message", message);
    if (customerId) form.append("customerId", customerId);
    form.append("approvalMode", String(approvalMode));
    const res = await requestJson<{ data: ChatQuotationResult }>("/api/v1/chat/quotation/upload", {
      method: "POST",
      body: form,
      actor,
      idempotencyKey,
    });
    return res.data;
  },

  listQuotations: async () => {
    const res = await requestJson<{ data: { quotations: QuotationRecordSummary[] } }>("/api/v1/quotations");
    return res.data.quotations;
  },

  getQuotationDetail: async (quotationId: string) => {
    const res = await requestJson<{ data: ChatQuotationResult }>(
      `/api/v1/quotations/${encodeURIComponent(quotationId)}`,
    );
    return res.data;
  },

  updateQuotationDraft: async (
    quotationId: string,
    payload: {
      revision?: number;
      customerId: string;
      transactionDate: string;
      validTill: string;
      remarks: string;
      approvalMode: number;
      lines: {
        productId: string;
        quantity: string;
        uom: string;
        rate: string;
        priceSource?: string;
        rawText?: string;
        remark?: string;
      }[];
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: ChatQuotationResult }>(
      `/api/v1/quotations/${encodeURIComponent(quotationId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  switchApprovalModeOrOption: async (
    quotationId: string,
    payload: { approvalMode?: number; selectedOptionId?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: ChatQuotationResult }>(
      `/api/v1/quotations/${encodeURIComponent(quotationId)}/approval-mode`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  submitQuotationForManager: async (quotationId: string, submitNote: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ChatQuotationResult }>(
      `/api/v1/quotations/${encodeURIComponent(quotationId)}/submit`,
      {
        method: "POST",
        body: JSON.stringify({ submitNote }),
        actor,
      },
    );
    return res.data;
  },

  rejectQuotationToDraft: async (quotationId: string, reason: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ChatQuotationResult }>(
      `/api/v1/quotations/${encodeURIComponent(quotationId)}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
        actor,
      },
    );
    return res.data;
  },

  confirmQuotation: async (
    quotationId: string,
    confirmNote: string,
    actor: ActorIdentity,
    requireSubmittedStage = true,
  ) => {
    const res = await requestJson<{ data: ChatQuotationResult }>(
      `/api/v1/quotations/${encodeURIComponent(quotationId)}/confirm`,
      {
        method: "POST",
        body: JSON.stringify({ confirmNote, requireSubmittedStage }),
        actor,
      },
    );
    return res.data;
  },

  // --- Batch 3: Sales Orders & Purchase Orders ---

  getOrderOptions: async (orderType: "sales_order" | "purchase_order", actor: ActorIdentity) => {
    const res = await requestJson<{
      data: { partners: OrderPartnerOption[]; products: ProductOption[] };
    }>(`/api/v1/erp/order-options?orderType=${orderType}`, { actor });
    return res.data;
  },

  createOrderFromChat: async (
    payload: { orderType: "sales_order" | "purchase_order"; message: string; partnerId?: string; externalPoNo?: string; approvalMode?: number },
    actor: ActorIdentity,
    idempotencyKey: string,
  ) => {
    const res = await requestJson<{ data: OrderResult }>("/api/v1/orders/chat", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
      idempotencyKey,
    });
    return res.data;
  },

  uploadOrderFile: async (
    file: File,
    orderType: "sales_order" | "purchase_order",
    message: string,
    partnerId: string,
    approvalMode: number,
    actor: ActorIdentity,
    idempotencyKey: string,
  ) => {
    const form = new FormData();
    form.append("file", file);
    form.append("orderType", orderType);
    form.append("message", message);
    if (partnerId) form.append("partnerId", partnerId);
    form.append("approvalMode", String(approvalMode));
    const res = await requestJson<{ data: OrderResult }>("/api/v1/orders/upload", {
      method: "POST",
      body: form,
      actor,
      idempotencyKey,
    });
    return res.data;
  },

  listOrders: async (orderType?: "sales_order" | "purchase_order") => {
    const qs = orderType ? `?orderType=${orderType}` : "";
    const res = await requestJson<{ data: { orders: OrderSummary[] } }>(`/api/v1/orders${qs}`);
    return res.data.orders;
  },

  getOrderDetail: async (orderId: string) => {
    const res = await requestJson<{ data: OrderResult }>(`/api/v1/orders/${encodeURIComponent(orderId)}`);
    return res.data;
  },

  updateOrderDraft: async (
    orderId: string,
    payload: {
      revision?: number;
      partnerId: string;
      externalPoNo: string;
      deliveryDate: string;
      remarks: string;
      approvalMode: number;
      lines: {
        productId: string;
        quantity: string;
        uom: string;
        rate?: string;
        rawText?: string;
        englishRequirement?: string;
        remark?: string;
      }[];
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: OrderResult }>(`/api/v1/orders/${encodeURIComponent(orderId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  submitOrder: async (orderId: string, submitNote: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: OrderResult }>(`/api/v1/orders/${encodeURIComponent(orderId)}/submit`, {
      method: "POST",
      body: JSON.stringify({ submitNote }),
      actor,
    });
    return res.data;
  },

  rejectOrder: async (orderId: string, reason: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: OrderResult }>(`/api/v1/orders/${encodeURIComponent(orderId)}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
      actor,
    });
    return res.data;
  },

  confirmOrder: async (orderId: string, confirmNote: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: OrderResult }>(`/api/v1/orders/${encodeURIComponent(orderId)}/confirm`, {
      method: "POST",
      body: JSON.stringify({ confirmNote, requireSubmittedStage: true }),
      actor,
    });
    return res.data;
  },

  upsertOrderProfile: async (
    payload: { customerId: string; name: string; headerRowHint: number; columnMap: Record<string, string> },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: { id: string; name: string } }>("/api/v1/order-profiles", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  previewOrderAmendment: async (
    orderId: string,
    payload: { reason: string; lines: { productId: string; quantity: string; uom: string; rate?: string }[] },
  ) => {
    const res = await requestJson<{ data: AmendmentPreview }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/amend/preview`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
    return res.data;
  },

  applyOrderAmendment: async (
    orderId: string,
    payload: { reason: string; lines: { productId: string; quantity: string; uom: string; rate?: string }[] },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: OrderResult }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/amend/apply`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  // --- Batch 4: Partial Shipments, Backorder Pool, Multi-Tracking Parcels, After-Sales & Tier-R Q&A ---

  createPartialShipment: async (
    orderId: string,
    payload: {
      autoSplitByStock?: boolean;
      shipQuantities?: Record<string, string>;
      shortageReason?: string;
      expectedReshipDate?: string;
      parcels?: { carrierName: string; trackingNo: string; packedItemsSummary?: string }[];
      remark?: string;
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{
      data: {
        shipment: ShipmentRecord;
        openBackorders: BackorderRecord[];
        parcels: ParcelRecord[];
        packingListXlsxUrl: string;
        packingListPdfUrl: string;
      };
    }>(`/api/v1/orders/${encodeURIComponent(orderId)}/shipments`, {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  listShipments: async (salesOrderId?: string) => {
    const qs = salesOrderId ? `?salesOrderId=${encodeURIComponent(salesOrderId)}` : "";
    const res = await requestJson<{ data: { shipments: ShipmentRecord[] } }>(`/api/v1/shipments${qs}`);
    return res.data.shipments;
  },

  listBackorders: async (onlyOpen = true) => {
    const res = await requestJson<{ data: { backorders: BackorderRecord[] } }>(
      `/api/v1/backorders?onlyOpen=${onlyOpen ? "true" : "false"}`,
    );
    return res.data.backorders;
  },

  closeBackorder: async (backorderId: string, reason: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: BackorderRecord }>(
      `/api/v1/backorders/${encodeURIComponent(backorderId)}/close`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
        actor,
      },
    );
    return res.data;
  },

  addOrderParcels: async (
    orderId: string,
    parcels: { carrierName: string; trackingNo: string; packedItemsSummary?: string; remark?: string }[],
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: { parcels: ParcelRecord[] } }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/parcels`,
      {
        method: "POST",
        body: JSON.stringify({ parcels }),
        actor,
      },
    );
    return res.data.parcels;
  },

  listOrderParcels: async (orderId: string) => {
    const res = await requestJson<{ data: { parcels: ParcelRecord[] } }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/parcels`,
    );
    return res.data.parcels;
  },

  deleteParcel: async (parcelId: string) => {
    await requestJson(`/api/v1/parcels/${encodeURIComponent(parcelId)}`, { method: "DELETE" });
  },

  lookupTracking: async (trackingNo: string) => {
    const res = await requestJson<{
      data: {
        query: string;
        count: number;
        matches: {
          parcel: ParcelRecord;
          salesOrder: { id: string; customerName: string; orderDate: string; externalPoNo: string } | null;
        }[];
      };
    }>(`/api/v1/tracking/lookup?trackingNo=${encodeURIComponent(trackingNo)}`);
    return res.data;
  },

  createAfterSales: async (
    orderId: string,
    payload: {
      recordType: "free_reship" | "sales_return";
      productId: string;
      quantity: string;
      reason: string;
      carrierName?: string;
      trackingNo?: string;
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AfterSalesRecord }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/after-sales`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  listAfterSales: async (salesOrderId?: string) => {
    const qs = salesOrderId ? `?salesOrderId=${encodeURIComponent(salesOrderId)}` : "";
    const res = await requestJson<{ data: { records: AfterSalesRecord[] } }>(`/api/v1/after-sales${qs}`);
    return res.data.records;
  },

  askOperationalQA: async (question: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: OperationalQAResponse }>("/api/v1/chat/qa", {
      method: "POST",
      body: JSON.stringify({ question }),
      actor,
    });
    return res.data;
  },

  // --- Batch 5: Taobao/1688 Screenshot Purchase & Backorder Wakeup ---

  ingestScreenshotPurchase: async (
    file: File | null,
    fallbackText: string,
    targetMode: "po_only" | "po_and_receipt",
    actor: ActorIdentity,
  ) => {
    const form = new FormData();
    if (file) form.append("file", file);
    form.append("fallbackText", fallbackText);
    form.append("targetMode", targetMode);
    const res = await requestJson<{ data: ScreenshotPurchaseRecord }>("/api/v1/screenshot-purchases/ingest", {
      method: "POST",
      body: form,
      actor,
    });
    return res.data;
  },

  listScreenshotPurchases: async () => {
    const res = await requestJson<{ data: { records: ScreenshotPurchaseRecord[] } }>("/api/v1/screenshot-purchases");
    return res.data.records;
  },

  updateScreenshotPurchase: async (
    recordId: string,
    payload: {
      platform?: string;
      externalOrderNo?: string;
      shopName?: string;
      trackingNo?: string;
      targetMode?: string;
      freightAmount?: string;
      discountAmount?: string;
      paidAmount?: string;
      lines?: { rawTitle: string; productId: string; uom: string; quantity: string; unitPrice: string }[];
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: ScreenshotPurchaseRecord }>(
      `/api/v1/screenshot-purchases/${encodeURIComponent(recordId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  submitScreenshotPurchase: async (recordId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ScreenshotPurchaseRecord }>(
      `/api/v1/screenshot-purchases/${encodeURIComponent(recordId)}/submit`,
      { method: "POST", actor },
    );
    return res.data;
  },

  rejectScreenshotPurchase: async (recordId: string, reason: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ScreenshotPurchaseRecord }>(
      `/api/v1/screenshot-purchases/${encodeURIComponent(recordId)}/reject`,
      { method: "POST", body: JSON.stringify({ reason }), actor },
    );
    return res.data;
  },

  confirmScreenshotPurchase: async (recordId: string, confirmNote: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ScreenshotPurchaseRecord }>(
      `/api/v1/screenshot-purchases/${encodeURIComponent(recordId)}/confirm`,
      { method: "POST", body: JSON.stringify({ confirmNote, requireSubmittedStage: true }), actor },
    );
    return res.data;
  },

  listWakeupTodos: async (onlyOpen = true) => {
    const res = await requestJson<{ data: { todos: WakeupTodoRecord[] } }>(
      `/api/v1/wakeup-todos?onlyOpen=${onlyOpen ? "true" : "false"}`,
    );
    return res.data.todos;
  },

  reshipFromWakeupTodo: async (todoId: string, carrierName: string, trackingNo: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { todo: WakeupTodoRecord } }>(
      `/api/v1/wakeup-todos/${encodeURIComponent(todoId)}/reship`,
      {
        method: "POST",
        body: JSON.stringify({ carrierName, trackingNo }),
        actor,
      },
    );
    return res.data;
  },

  // --- Batch 6: Proactive Alert Engine ---

  listAlerts: async (actor: ActorIdentity, opts?: { status?: string; category?: string; autoScan?: boolean }) => {
    const params = new URLSearchParams();
    if (opts?.status) params.set("status", opts.status);
    if (opts?.category) params.set("category", opts.category);
    if (opts?.autoScan) params.set("autoScan", "true");
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await requestJson<{ data: AlertInboxData }>(`/api/v1/alerts${qs}`, { actor });
    return res.data;
  },

  scanAlerts: async (actor: ActorIdentity, nowIso?: string) => {
    const res = await requestJson<{ data: AlertInboxData }>("/api/v1/alerts/scan", {
      method: "POST",
      body: JSON.stringify(nowIso ? { nowIso } : {}),
      actor,
    });
    return res.data;
  },

  updateAlertRules: async (rules: Partial<AlertRules>, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AlertRules }>("/api/v1/alerts/rules", {
      method: "PUT",
      body: JSON.stringify(rules),
      actor,
    });
    return res.data;
  },

  draftPoFromAlert: async (
    alertId: string,
    payload: { quantity?: string; supplierId?: string; approvalMode?: number; note?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AlertDraftPoResult }>(
      `/api/v1/alerts/${encodeURIComponent(alertId)}/draft-po`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  snoozeAlert: async (alertId: string, hours: number, reason: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { alert: AlertRecord; summary: AlertSummary } }>(
      `/api/v1/alerts/${encodeURIComponent(alertId)}/snooze`,
      {
        method: "POST",
        body: JSON.stringify({ hours, reason }),
        actor,
      },
    );
    return res.data;
  },

  resolveAlert: async (alertId: string, reason: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { alert: AlertRecord; summary: AlertSummary } }>(
      `/api/v1/alerts/${encodeURIComponent(alertId)}/resolve`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
        actor,
      },
    );
    return res.data;
  },

  // --- v2-Batch 1 & 2: Auth WhoAmI, Unified Semantic Chat Dispatcher & Offline Multi-Format Preview ---

  getAuthWhoAmI: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: AuthWhoAmI }>("/api/v2/auth/whoami", { actor });
    return res.data;
  },

  listV2Workflows: async () => {
    const res = await requestJson<{ data: { workflows: V2WorkflowInfo[] } }>("/api/v2/workflows");
    return res.data.workflows;
  },

  dispatchV2Chat: async (
    payload: { message: string; approvalMode?: number; customerId?: string; file?: File | null },
    actor: ActorIdentity,
    idempotencyKey?: string,
  ) => {
    const fd = new FormData();
    fd.append("message", payload.message);
    fd.append("approvalMode", String(payload.approvalMode ?? 0));
    if (payload.customerId) fd.append("customerId", payload.customerId);
    if (payload.file) fd.append("file", payload.file);
    const res = await requestJson<{ data: V2DispatchResponse }>("/api/v2/chat/dispatch", {
      method: "POST",
      body: fd,
      actor,
      idempotencyKey,
    });
    return res.data;
  },

  listDocumentFiles: async (docType: string, docId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: DocumentFilesBundle }>(
      `/api/v2/documents/${encodeURIComponent(docType)}/${encodeURIComponent(docId)}/files`,
      { actor },
    );
    return res.data;
  },

  getDocumentFilePreview: async (docType: string, docId: string, fileKey: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: DocumentFilePreviewData }>(
      `/api/v2/documents/${encodeURIComponent(docType)}/${encodeURIComponent(docId)}/files/${encodeURIComponent(fileKey)}/preview`,
      { actor },
    );
    return res.data;
  },

  // --- v2-Batch 4: L2 Dynamic Planner & Personal Shortcuts ---

  getDynamicPlan: async (intentId: string) => {
    const res = await requestJson<{ data: DynamicPlanRecord }>(`/api/v2/plans/${encodeURIComponent(intentId)}`);
    return res.data;
  },

  reanalyzeDynamicPlan: async (intentId: string, feedback: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: DynamicPlanRecord }>(
      `/api/v2/plans/${encodeURIComponent(intentId)}/reanalyze`,
      {
        method: "POST",
        body: JSON.stringify({ feedback }),
        actor,
      },
    );
    return res.data;
  },

  executeDynamicPlan: async (intentId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: DynamicPlanExecutionResult }>(
      `/api/v2/plans/${encodeURIComponent(intentId)}/execute`,
      {
        method: "POST",
        actor,
      },
    );
    return res.data;
  },

  listPersonalShortcuts: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: { shortcuts: PersonalShortcutRecord[] } }>("/api/v2/shortcuts", { actor });
    return res.data.shortcuts;
  },

  createPersonalShortcut: async (
    payload: { title: string; promptTemplate: string; intentId?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: PersonalShortcutRecord }>("/api/v2/shortcuts", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  runPersonalShortcut: async (shortcutId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: DynamicPlanExecutionResult & { shortcut: PersonalShortcutRecord } }>(
      `/api/v2/shortcuts/${encodeURIComponent(shortcutId)}/run`,
      {
        method: "POST",
        actor,
      },
    );
    return res.data;
  },

  deletePersonalShortcut: async (shortcutId: string, actor: ActorIdentity) => {
    await requestJson(`/api/v2/shortcuts/${encodeURIComponent(shortcutId)}`, { method: "DELETE", actor });
  },

  // --- v2-Batch 5: L3 Weekly Sunday Self-Evolution & Boss Approval Workshop ---

  getEvolutionOverview: async () => {
    const res = await requestJson<{ data: EvolutionOverviewData }>("/api/v2/evolution/overview");
    return res.data;
  },

  updateEvolutionConfig: async (payload: Partial<EvolutionConfig>, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { config: EvolutionConfig } }>("/api/v2/evolution/config", {
      method: "PUT",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data.config;
  },

  runWeeklyReflection: async (triggerMode: "manual" | "sunday_schedule", actor: ActorIdentity) => {
    const res = await requestJson<{
      data: {
        report: ReflectionReportRecord;
        generatedCandidates: WorkflowCandidateRecord[];
        silentWeek: boolean;
      };
    }>("/api/v2/evolution/reflect", {
      method: "POST",
      body: JSON.stringify({ triggerMode }),
      actor,
    });
    return res.data;
  },

  approveWorkflowCandidate: async (
    candidateId: string,
    payload: { name?: string; description?: string; reviewNote?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{
      data: { candidate: WorkflowCandidateRecord; workflow: EvolvedWorkflowRecord };
    }>(`/api/v2/evolution/candidates/${encodeURIComponent(candidateId)}/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  rejectWorkflowCandidate: async (candidateId: string, reason: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { candidate: WorkflowCandidateRecord } }>(
      `/api/v2/evolution/candidates/${encodeURIComponent(candidateId)}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
        actor,
      },
    );
    return res.data;
  },

  toggleEvolvedWorkflow: async (workflowId: string, status: "active" | "disabled", actor: ActorIdentity) => {
    const res = await requestJson<{ data: { workflow: EvolvedWorkflowRecord } }>(
      `/api/v2/evolution/workflows/${encodeURIComponent(workflowId)}/toggle`,
      {
        method: "POST",
        body: JSON.stringify({ status }),
        actor,
      },
    );
    return res.data.workflow;
  },

  rollbackEvolvedWorkflow: async (workflowId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { workflow: EvolvedWorkflowRecord; rollbackMode: string } }>(
      `/api/v2/evolution/workflows/${encodeURIComponent(workflowId)}/rollback`,
      {
        method: "POST",
        actor,
      },
    );
    return res.data;
  },

  removeIgnoredCluster: async (clusterKey: string, actor: ActorIdentity) => {
    await requestJson(`/api/v2/evolution/ignored/${encodeURIComponent(clusterKey)}`, {
      method: "DELETE",
      actor,
    });
  },

  // --- v2-Batch 6: Tier 3 Governed Computer Use Sandbox ---

  getComputerUsePolicy: async () => {
    const res = await requestJson<{ data: { policy: ComputerUsePolicy } }>("/api/v2/computer-use/policy");
    return res.data.policy;
  },

  updateComputerUsePolicy: async (payload: Partial<ComputerUsePolicy>, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { policy: ComputerUsePolicy } }>("/api/v2/computer-use/policy", {
      method: "PUT",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data.policy;
  },

  listComputerUseTasks: async () => {
    const res = await requestJson<{ data: { tasks: ComputerUseTaskRecord[] } }>("/api/v2/computer-use/tasks");
    return res.data.tasks;
  },

  getComputerUseTask: async (taskId: string) => {
    const res = await requestJson<{ data: ComputerUseTaskRecord }>(
      `/api/v2/computer-use/tasks/${encodeURIComponent(taskId)}`,
    );
    return res.data;
  },

  startComputerUseTask: async (payload: { prompt: string; targetUrl?: string }, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ComputerUseTaskRecord }>("/api/v2/computer-use/tasks", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  confirmComputerUseTask: async (taskId: string, confirmationToken: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ComputerUseTaskRecord }>(
      `/api/v2/computer-use/tasks/${encodeURIComponent(taskId)}/confirm`,
      {
        method: "POST",
        body: JSON.stringify({ confirmationToken }),
        actor,
      },
    );
    return res.data;
  },

  cancelComputerUseTask: async (taskId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: ComputerUseTaskRecord }>(
      `/api/v2/computer-use/tasks/${encodeURIComponent(taskId)}/cancel`,
      {
        method: "POST",
        actor,
      },
    );
    return res.data;
  },
};
