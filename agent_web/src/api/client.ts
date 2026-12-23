import type {
  AfterSalesRecord,
  AgentAttachmentRef,
  AgentConfirmationDecisionResult,
  AgentConnectorAuditLog,
  AgentConnectorConfirmationItem,
  AgentConnectorTokenCreateRequest,
  AgentConnectorTokenIssueResult,
  AgentConnectorTokenRevokeResult,
  AgentConnectorTokensData,
  AgentMemoriesData,
  AgentMyPermissionsData,
  AgentPageFeedbackResult,
  AgentPendingConfirmation,
  AgentPolicyMatrixData,
  AgentRolePolicyUpdateRequest,
  AgentRolePolicyUpdateResult,
  AgentRunDetail,
  AgentRunEvent,
  AgentRunStartResponse,
  AgentRunStatus,
  AgentRunStopResponse,
  AgentRunTiming,
  AgentSavedMemory,
  AgentSessionDetail,
  AgentSessionSummary,
  AgentStructuredResult,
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
  roles?: string[];
  warehouses?: string[];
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

function buildActorHeaders(actor?: ActorIdentity, initial?: HeadersInit): Headers {
  const headers = new Headers(initial || {});
  if (actor) {
    headers.set("X-Operator", actor.operator);
    headers.set("X-Role", actor.role);
    if (actor.roles !== undefined) {
      headers.set("X-Roles", actor.roles.join(","));
    }
    if (actor.warehouses && actor.warehouses.length > 0) {
      headers.set("X-Warehouses", actor.warehouses.join(","));
    }
  }
  return headers;
}

async function requestJson<T>(
  url: string,
  options: RequestInit & { actor?: ActorIdentity; idempotencyKey?: string } = {},
): Promise<T> {
  const headers = buildActorHeaders(options.actor, options.headers);
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (!isFormData && !headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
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

  getApprovalPolicy: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: ApprovalPolicy }>("/api/v1/policies/approval", { actor });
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

  listAliases: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { aliases: SkuAliasRecord[] } }>("/api/v1/aliases", { actor });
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

  deleteAlias: async (aliasId: number, actor?: ActorIdentity) => {
    await requestJson(`/api/v1/aliases/${aliasId}`, { method: "DELETE", actor });
  },

  listAuditLogs: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { logs: AuditLogRecord[] } }>("/api/v1/audit-logs", { actor });
    return res.data.logs;
  },

  getPresets: async () => {
    const res = await requestJson<{ data: { presets: ModelPreset[] } }>("/api/v1/models/presets");
    return res.data.presets;
  },

  listProviders: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { providers: ModelProvider[] } }>("/api/v1/models/providers", { actor });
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

  activateProvider: async (providerId: string, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: ModelProvider }>(`/api/v1/models/providers/${providerId}/activate`, {
      method: "POST",
      actor,
    });
    return res.data;
  },

  deleteProvider: async (providerId: string, actor?: ActorIdentity) => {
    await requestJson(`/api/v1/models/providers/${providerId}`, { method: "DELETE", actor });
  },

  testConnection: async (
    payload: {
      providerId?: string;
      protocol?: string;
      baseUrl?: string;
      modelId?: string;
      apiKey?: string;
    },
    actor?: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: { ok: boolean; replyPreview: string; latencyMs: number } }>(
      "/api/v1/models/test",
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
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

  listQuotations: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { quotations: QuotationRecordSummary[] } }>("/api/v1/quotations", { actor });
    return res.data.quotations;
  },

  getQuotationDetail: async (quotationId: string, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: ChatQuotationResult }>(
      `/api/v1/quotations/${encodeURIComponent(quotationId)}`,
      { actor },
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

  listOrders: async (orderType?: "sales_order" | "purchase_order", actor?: ActorIdentity) => {
    const qs = orderType ? `?orderType=${orderType}` : "";
    const res = await requestJson<{ data: { orders: OrderSummary[] } }>(`/api/v1/orders${qs}`, { actor });
    return res.data.orders;
  },

  getOrderDetail: async (orderId: string, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: OrderResult }>(`/api/v1/orders/${encodeURIComponent(orderId)}`, { actor });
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
    actor?: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AmendmentPreview }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/amend/preview`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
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

  listShipments: async (salesOrderId?: string, actor?: ActorIdentity) => {
    const qs = salesOrderId ? `?salesOrderId=${encodeURIComponent(salesOrderId)}` : "";
    const res = await requestJson<{ data: { shipments: ShipmentRecord[] } }>(`/api/v1/shipments${qs}`, { actor });
    return res.data.shipments;
  },

  listBackorders: async (onlyOpen = true, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { backorders: BackorderRecord[] } }>(
      `/api/v1/backorders?onlyOpen=${onlyOpen ? "true" : "false"}`,
      { actor },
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

  listOrderParcels: async (orderId: string, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { parcels: ParcelRecord[] } }>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/parcels`,
      { actor },
    );
    return res.data.parcels;
  },

  deleteParcel: async (parcelId: string, actor?: ActorIdentity) => {
    await requestJson(`/api/v1/parcels/${encodeURIComponent(parcelId)}`, { method: "DELETE", actor });
  },

  lookupTracking: async (trackingNo: string, actor?: ActorIdentity) => {
    const res = await requestJson<{
      data: {
        query: string;
        count: number;
        matches: {
          parcel: ParcelRecord;
          salesOrder: { id: string; customerName: string; orderDate: string; externalPoNo: string } | null;
        }[];
      };
    }>(`/api/v1/tracking/lookup?trackingNo=${encodeURIComponent(trackingNo)}`, { actor });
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

  listAfterSales: async (salesOrderId?: string, actor?: ActorIdentity) => {
    const qs = salesOrderId ? `?salesOrderId=${encodeURIComponent(salesOrderId)}` : "";
    const res = await requestJson<{ data: { records: AfterSalesRecord[] } }>(`/api/v1/after-sales${qs}`, { actor });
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

  listScreenshotPurchases: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { records: ScreenshotPurchaseRecord[] } }>("/api/v1/screenshot-purchases", {
      actor,
    });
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

  listWakeupTodos: async (onlyOpen = true, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { todos: WakeupTodoRecord[] } }>(
      `/api/v1/wakeup-todos?onlyOpen=${onlyOpen ? "true" : "false"}`,
      { actor },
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

  listV2Workflows: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { workflows: V2WorkflowInfo[] } }>("/api/v2/workflows", { actor });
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

  listPlans: async (actor?: ActorIdentity, limit = 30) => {
    const res = await requestJson<{ data: { plans: DynamicPlanRecord[] } }>(
      `/api/v2/plans?limit=${encodeURIComponent(String(limit))}`,
      { actor },
    );
    return res.data.plans;
  },

  getDynamicPlan: async (intentId: string, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: DynamicPlanRecord }>(`/api/v2/plans/${encodeURIComponent(intentId)}`, {
      actor,
    });
    return res.data;
  },

  listTraces: async (actor?: ActorIdentity, limit = 50) => {
    const res = await requestJson<{ data: { traces: Record<string, unknown>[] } }>(
      `/api/v2/traces?limit=${encodeURIComponent(String(limit))}`,
      { actor },
    );
    return res.data.traces;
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

  getEvolutionOverview: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: EvolutionOverviewData }>("/api/v2/evolution/overview", { actor });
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

  getComputerUsePolicy: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { policy: ComputerUsePolicy } }>("/api/v2/computer-use/policy", { actor });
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

  listComputerUseTasks: async (actor?: ActorIdentity) => {
    const res = await requestJson<{ data: { tasks: ComputerUseTaskRecord[] } }>("/api/v2/computer-use/tasks", {
      actor,
    });
    return res.data.tasks;
  },

  getComputerUseTask: async (taskId: string, actor?: ActorIdentity) => {
    const res = await requestJson<{ data: ComputerUseTaskRecord }>(
      `/api/v2/computer-use/tasks/${encodeURIComponent(taskId)}`,
      { actor },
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

  // --- v2.1 Batch 0: Agent Identity & Tool Permissions ---

  getMyAgentPermissions: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentMyPermissionsData }>("/api/v2/agent/permissions/me", { actor });
    return res.data;
  },

  getAgentPermissionPolicy: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentPolicyMatrixData }>("/api/v2/agent/permissions/policy", { actor });
    return res.data;
  },

  updateAgentRolePermissionPolicy: async (
    roleKey: string,
    payload: AgentRolePolicyUpdateRequest,
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AgentRolePolicyUpdateResult }>(
      `/api/v2/agent/permissions/policy/${encodeURIComponent(roleKey)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  // --- v2.1 Batch A: Conversational Agent Sessions, Runs, SSE Stream, Poll, Stop & Clarify ---

  listAgentSessions: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: { sessions: AgentSessionSummary[] } }>("/api/v2/agent/sessions", { actor });
    return res.data.sessions;
  },

  createAgentSession: async (
    payload: { title?: string; pageContext?: Record<string, unknown> | null; readOnly?: boolean },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AgentSessionDetail }>("/api/v2/agent/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  getAgentSession: async (sessionId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentSessionDetail }>(
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}`,
      { actor },
    );
    return res.data;
  },

  updateAgentSession: async (
    sessionId: string,
    payload: { title?: string; readOnly?: boolean; activeDocRef?: Record<string, unknown> | null },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AgentSessionDetail }>(
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  uploadAgentSessionAttachment: async (sessionId: string, file: File, actor: ActorIdentity) => {
    const form = new FormData();
    form.append("file", file);
    const res = await requestJson<{ data: AgentAttachmentRef }>(
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/attachments`,
      {
        method: "POST",
        body: form,
        actor,
      },
    );
    return res.data;
  },

  startAgentRun: async (
    sessionId: string,
    payload: {
      message: string;
      readOnly?: boolean;
      pageContext?: Record<string, unknown> | null;
      selectedRowIds?: string[];
      file?: File | null;
    },
    actor: ActorIdentity,
  ) => {
    const url = `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/runs`;
    if (payload.file) {
      const form = new FormData();
      form.append("message", payload.message);
      if (payload.readOnly !== undefined) form.append("readOnly", String(Boolean(payload.readOnly)));
      if (payload.pageContext) form.append("pageContext", JSON.stringify(payload.pageContext));
      if (payload.selectedRowIds && payload.selectedRowIds.length > 0) {
        form.append("selectedRowIds", JSON.stringify(payload.selectedRowIds));
      }
      form.append("file", payload.file);
      const res = await requestJson<{ data: AgentRunStartResponse }>(url, {
        method: "POST",
        body: form,
        actor,
      });
      return res.data;
    }
    const res = await requestJson<{ data: AgentRunStartResponse }>(url, {
      method: "POST",
      body: JSON.stringify({
        message: payload.message,
        readOnly: Boolean(payload.readOnly),
        pageContext: payload.pageContext || undefined,
        selectedRowIds: payload.selectedRowIds || undefined,
      }),
      actor,
    });
    return res.data;
  },

  getAgentRun: async (runId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentRunDetail }>(
      `/api/v2/agent/runs/${encodeURIComponent(runId)}`,
      { actor },
    );
    return res.data;
  },

  pollAgentRunEvents: async (runId: string, afterSeq: number, actor: ActorIdentity, pollUrl?: string) => {
    const base = pollUrl || `/api/v2/agent/runs/${encodeURIComponent(runId)}/events/poll`;
    const sep = base.includes("?") ? "&" : "?";
    const res = await requestJson<{
      data: {
        events: AgentRunEvent[];
        status?: AgentRunStatus;
        timing?: AgentRunTiming;
        done?: boolean;
      };
    }>(`${base}${sep}afterSeq=${encodeURIComponent(String(afterSeq))}`, { actor });
    return res.data;
  },

  stopAgentRun: async (runId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentRunStopResponse }>(
      `/api/v2/agent/runs/${encodeURIComponent(runId)}/stop`,
      {
        method: "POST",
        actor,
      },
    );
    return res.data;
  },

  clarifyAgentRun: async (
    runId: string,
    payload: { selections?: Record<string, string>; message?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AgentRunStartResponse }>(
      `/api/v2/agent/runs/${encodeURIComponent(runId)}/clarify`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  /**
   * Fetch-based SSE consumer with ReadableStream (carries same-origin cookies AND demo headers),
   * automatic afterSeq reconnect on stream drop, and seamless incremental poll fallback.
   */
  streamAgentRunEvents: async (opts: {
    runId: string;
    actor: ActorIdentity;
    afterSeq?: number;
    streamUrl?: string;
    pollUrl?: string;
    signal?: AbortSignal;
    onEvent: (event: AgentRunEvent) => void;
    onConnectionState?: (state: "streaming" | "reconnecting" | "polling" | "closed") => void;
  }): Promise<{ lastSeq: number; terminal: boolean }> => {
    const TERMINAL_EVENT_TYPES = new Set([
      "run_completed",
      "run_partial",
      "run_failed",
      "run_stopped",
      "awaiting_clarification",
      "awaiting_confirmation",
    ]);
    let lastSeq = opts.afterSeq ?? 0;
    let reachedTerminal = false;

    const handleParsedEvent = (raw: string) => {
      const trimmed = raw.trim();
      if (!trimmed || trimmed === "[DONE]") return;
      try {
        const parsed = JSON.parse(trimmed) as AgentRunEvent;
        if (parsed && typeof parsed.seq === "number") {
          if (parsed.seq <= lastSeq) return;
          lastSeq = parsed.seq;
          opts.onEvent(parsed);
          if (TERMINAL_EVENT_TYPES.has(parsed.type)) {
            reachedTerminal = true;
          }
        }
      } catch {
        // Ignore non-JSON keepalive comments or malformed chunks
      }
    };

    const runSseAttempt = async (): Promise<boolean> => {
      const base = opts.streamUrl || `/api/v2/agent/runs/${encodeURIComponent(opts.runId)}/events`;
      const sep = base.includes("?") ? "&" : "?";
      const url = resolveApiUrl(`${base}${sep}afterSeq=${encodeURIComponent(String(lastSeq))}`);
      const headers = buildActorHeaders(opts.actor, { Accept: "text/event-stream" });

      const resp = await fetch(url, {
        method: "GET",
        credentials: "same-origin",
        headers,
        signal: opts.signal,
      });

      if (!resp.ok || !resp.body) {
        return false;
      }

      opts.onConnectionState?.("streaming");
      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      try {
        while (true) {
          if (opts.signal?.aborted) break;
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() || "";
          for (const frame of frames) {
            const dataLines = frame
              .split(/\r?\n/)
              .filter((line) => line.startsWith("data:"))
              .map((line) => line.slice(5).trimStart());
            if (dataLines.length > 0) {
              handleParsedEvent(dataLines.join("\n"));
            }
          }
          if (reachedTerminal) break;
        }
        if (buffer.trim()) {
          const dataLines = buffer
            .split(/\r?\n/)
            .filter((line) => line.startsWith("data:"))
            .map((line) => line.slice(5).trimStart());
          if (dataLines.length > 0) {
            handleParsedEvent(dataLines.join("\n"));
          }
        }
      } finally {
        reader.releaseLock();
      }
      return true;
    };

    // Try SSE with up to 2 reconnect attempts using lastSeq
    for (let attempt = 0; attempt < 2 && !reachedTerminal && !opts.signal?.aborted; attempt += 1) {
      if (attempt > 0) {
        opts.onConnectionState?.("reconnecting");
        await new Promise((resolve) => setTimeout(resolve, 350));
      }
      try {
        const ok = await runSseAttempt();
        if (!ok) break;
      } catch {
        if (opts.signal?.aborted) break;
      }
    }

    // Fallback to incremental polling if SSE dropped or unavailable before terminal state
    if (!reachedTerminal && !opts.signal?.aborted) {
      opts.onConnectionState?.("polling");
      let consecutiveErrors = 0;
      while (!reachedTerminal && !opts.signal?.aborted) {
        try {
          const poll = await apiClient.pollAgentRunEvents(opts.runId, lastSeq, opts.actor, opts.pollUrl);
          consecutiveErrors = 0;
          for (const evt of poll.events || []) {
            if (typeof evt.seq === "number" && evt.seq > lastSeq) {
              lastSeq = evt.seq;
              opts.onEvent(evt);
              if (TERMINAL_EVENT_TYPES.has(evt.type)) {
                reachedTerminal = true;
              }
            }
          }
          if (
            poll.done ||
            (poll.status &&
              ["completed", "partial", "failed", "stopped", "awaiting_clarification", "awaiting_confirmation"].includes(
                poll.status,
              ))
          ) {
            reachedTerminal = true;
            break;
          }
        } catch {
          consecutiveErrors += 1;
          if (consecutiveErrors >= 5) break;
        }
        await new Promise((resolve) => setTimeout(resolve, 650));
      }
    }

    opts.onConnectionState?.("closed");
    return { lastSeq, terminal: reachedTerminal };
  },

  // --- v2.1 Batch B: Cross-Business Result Retrieval & Authorized Export Download ---

  getAgentSessionResult: async (sessionId: string, resultRef: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentStructuredResult }>(
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/results/${encodeURIComponent(resultRef)}`,
      { actor },
    );
    return res.data;
  },

  downloadAgentExport: async (
    downloadUrl: string,
    filename: string,
    actor: ActorIdentity,
  ): Promise<{ filename: string; sizeBytes: number }> => {
    const resp = await fetch(resolveApiUrl(downloadUrl), {
      method: "GET",
      credentials: "same-origin",
      headers: buildActorHeaders(actor),
    });
    if (!resp.ok) {
      const text = await resp.text().catch(() => "");
      let parsed: any = null;
      try {
        parsed = text ? JSON.parse(text) : null;
      } catch {
        parsed = null;
      }
      const detail = parsed?.detail;
      const message =
        (typeof detail === "string" ? detail : detail?.message) ||
        parsed?.error?.message ||
        (resp.status === 403
          ? "无权下载该导出文件（权限已撤销或非本人授权范围）。"
          : `导出文件下载失败（HTTP ${resp.status}）`);
      throw new Error(message);
    }

    const blob = await resp.blob();
    const disposition = resp.headers.get("content-disposition") || "";
    let resolvedName = filename;
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;\n]+)/i);
    const plainMatch = disposition.match(/filename="?([^";\n]+)"?/i);
    if (!resolvedName && utf8Match) {
      try {
        resolvedName = decodeURIComponent(utf8Match[1]);
      } catch {
        resolvedName = utf8Match[1];
      }
    } else if (!resolvedName && plainMatch) {
      resolvedName = plainMatch[1];
    }
    if (!resolvedName) resolvedName = "导出结果.xlsx";

    if (typeof window !== "undefined" && typeof document !== "undefined") {
      const objectUrl = URL.createObjectURL(blob);
      try {
        const a = document.createElement("a");
        a.href = objectUrl;
        a.download = resolvedName;
        a.style.display = "none";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
      }
    }
    return { filename: resolvedName, sizeBytes: blob.size };
  },

  // --- v2.1 Batch C: Confirmation Decisions & Bilingual Row Verification ---

  decideAgentConfirmation: async (
    confirmationId: string,
    payload: { decision: "confirm" | "cancel"; note?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AgentConfirmationDecisionResult }>(
      `/api/v2/agent/confirmations/${encodeURIComponent(confirmationId)}/decide`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  getAgentConfirmation: async (confirmationId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentPendingConfirmation }>(
      `/api/v2/agent/confirmations/${encodeURIComponent(confirmationId)}`,
      { actor },
    );
    return res.data;
  },

  verifyAgentSessionRows: async (
    sessionId: string,
    payload: { rowIds?: string[]; selections?: Record<string, string>; bilingualConfirmed?: boolean },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: Record<string, unknown> }>(
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/verify-rows`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  // --- v2.1 Batch D: ERP Page Navigation & Human Takeover Feedback ---

  sendAgentPageFeedback: async (
    runId: string,
    payload: {
      callId?: string;
      action: string;
      status: "navigated" | "blocked_unsaved" | "human_takeover" | "failed";
      detail?: string;
    },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AgentPageFeedbackResult }>(
      `/api/v2/agent/runs/${encodeURIComponent(runId)}/page-feedback`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  // --- v2.1 CR-003: Agent Task Memories ---

  saveAgentSessionMemory: async (
    sessionId: string,
    payload: { title?: string; promptTemplate?: string; runId?: string },
    actor: ActorIdentity,
  ) => {
    const res = await requestJson<{ data: AgentSavedMemory }>(
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}/save-memory`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        actor,
      },
    );
    return res.data;
  },

  listAgentMemories: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentMemoriesData }>("/api/v2/agent/memories", { actor });
    return res.data;
  },

  // --- v2.1 CR-004: Delete Agent Session ---

  deleteAgentSession: async (sessionId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: { deleted: boolean; sessionId: string } }>(
      `/api/v2/agent/sessions/${encodeURIComponent(sessionId)}`,
      {
        method: "DELETE",
        actor,
      },
    );
    return res.data;
  },

  // --- v2.1 CR-006: External Agent Connector Governance ---

  listConnectorTokens: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentConnectorTokensData }>("/api/v2/agent/connector/tokens", { actor });
    return res.data;
  },

  createConnectorToken: async (payload: AgentConnectorTokenCreateRequest, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentConnectorTokenIssueResult }>("/api/v2/agent/connector/tokens", {
      method: "POST",
      body: JSON.stringify(payload),
      actor,
    });
    return res.data;
  },

  revokeConnectorToken: async (tokenId: string, actor: ActorIdentity) => {
    const res = await requestJson<{ data: AgentConnectorTokenRevokeResult }>(
      `/api/v2/agent/connector/tokens/${encodeURIComponent(tokenId)}`,
      {
        method: "DELETE",
        actor,
      },
    );
    return res.data;
  },

  listConnectorAuditLogs: async (actor: ActorIdentity, limit = 50) => {
    const res = await requestJson<{ data: { logs: AgentConnectorAuditLog[] } }>(
      `/api/v2/agent/connector/audit?limit=${encodeURIComponent(String(limit))}`,
      { actor },
    );
    return res.data.logs;
  },

  listConnectorConfirmations: async (actor: ActorIdentity) => {
    const res = await requestJson<{ data: { confirmations: AgentConnectorConfirmationItem[] } }>(
      "/api/v2/agent/connector/confirmations",
      { actor },
    );
    return res.data.confirmations;
  },
};
