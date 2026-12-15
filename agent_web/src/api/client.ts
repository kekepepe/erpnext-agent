import type {
  ChatQuotationResult,
  HealthResponse,
  ModelPreset,
  ModelProvider,
  QuotationRecordSummary,
} from "../types/api";

export interface ActorIdentity {
  operator: string;
  role: string;
  label: string;
}

async function requestJson<T>(
  url: string,
  options: RequestInit & { actor?: ActorIdentity; idempotencyKey?: string } = {},
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (options.actor) {
    headers.set("X-Operator", options.actor.operator);
    headers.set("X-Role", options.actor.role);
  }
  if (options.idempotencyKey) {
    headers.set("Idempotency-Key", options.idempotencyKey);
  }
  const resp = await fetch(url, { ...options, headers });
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

  sendQuotationChat: async (message: string, actor: ActorIdentity, idempotencyKey: string) => {
    const res = await requestJson<{ data: ChatQuotationResult }>("/api/v1/chat/quotation", {
      method: "POST",
      body: JSON.stringify({ message }),
      actor,
      idempotencyKey,
    });
    return res.data;
  },

  listQuotations: async () => {
    const res = await requestJson<{ data: { quotations: QuotationRecordSummary[] } }>("/api/v1/quotations");
    return res.data.quotations;
  },

  confirmQuotationMode1: async (quotationId: string, confirmNote: string, actor: ActorIdentity) => {
    const res = await requestJson<{
      data: {
        recordId: string;
        erpQuotationId: string;
        status: string;
        confirmedBy: string;
        confirmedAt: string;
        quotation: ChatQuotationResult["quotation"];
        exportUrl: string;
      };
    }>(`/api/v1/quotations/${encodeURIComponent(quotationId)}/confirm`, {
      method: "POST",
      body: JSON.stringify({ confirmNote }),
      actor,
    });
    return res.data;
  },
};
