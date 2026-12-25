import type {
  AgentExecutionMode,
  AgentExportArtifact,
  AgentPendingClarification,
  AgentPendingConfirmation,
  AgentRunEvent,
  AgentRunStatus,
  AgentRunStopResponse,
  AgentRunTiming,
  AgentSourceRef,
  AgentStructuredResult,
  AgentWorkingDraft,
  AgentWorkingQuote,
  AgentWriteVerification,
} from "../../types/api";

export interface TimelineToolAttemptRecord {
  attempt: number;
  status: string;
  durationMs: number | null;
  error?: string;
}

export interface TimelineToolItem {
  callId: string;
  toolId: string;
  zhName: string;
  purpose: string;
  targetLabel: string;
  status: string;
  parallelGroupId?: string;
  attempt: number;
  previousAttempts: TimelineToolAttemptRecord[];
  startedAtMs: number | null;
  endedAtMs: number | null;
  durationMs: number | null;
  summary: string;
  params: Record<string, unknown>;
  sources: AgentSourceRef[];
  coverage?: string;
  asOf?: string;
  warnings: string[];
  artifacts: { label: string; docType?: string; docId?: string; downloadUrl?: string }[];
  isWrite?: boolean;
}

export interface TimelinePlannedStep {
  stepKey: string;
  toolId: string;
  zhName: string;
  label: string;
  fulfilledByCallId?: string;
}

export interface TimelineSummaryEntry {
  seq: number;
  text: string;
  stage?: string;
  timestampMs: number;
}

export interface TimelinePageAction {
  seq: number;
  callId?: string;
  runId?: string;
  action: string;
  label: string;
  targetKind?: string;
  doctype?: string;
  docname?: string;
  erpRoute?: string[];
  nativeTodoNote?: string;
  protectUnsaved?: boolean;
  status: string;
  detail?: string;
  timestampMs: number;
}

export interface TimelineWriteVerification {
  seq: number;
  docType?: string;
  docId: string;
  version?: string | number;
  verified: boolean;
  summary: string;
}

export type TimelineGroupedNode =
  | { kind: "single"; item: TimelineToolItem }
  | { kind: "parallel_group"; groupId: string; label: string; items: TimelineToolItem[] };

export interface ReducedAgentRunState {
  status: AgentRunStatus;
  executionMode: AgentExecutionMode;
  lastSeq: number;
  events: AgentRunEvent[];
  plannedSteps: TimelinePlannedStep[];
  summaries: TimelineSummaryEntry[];
  toolCalls: TimelineToolItem[];
  groupedTools: TimelineGroupedNode[];
  sources: AgentSourceRef[];
  pageActions: TimelinePageAction[];
  writeVerifications: TimelineWriteVerification[];
  pendingClarification: AgentPendingClarification | null;
  pendingConfirmation: AgentPendingConfirmation | null;
  stopSummary: AgentRunStopResponse | null;
  workingQuote: AgentWorkingQuote | null;
  workingResult: AgentStructuredResult | null;
  workingDraft: AgentWorkingDraft | null;
  writeVerification: AgentWriteVerification | null;
  hasVerifiedWrite: boolean;
  exports: AgentExportArtifact[];
  replyText: string;
  timing: AgentRunTiming;
  defaultCollapsed: boolean;
  hasAttentionItems: boolean;
}

export interface TimingDisplayView {
  headline: string;
  statusLabel: string;
  modeLabel: string | null;
  thinkingLabel: string | null;
  modelResponseLabel: string | null;
  toolSummaryLabel: string;
  totalElapsedLabel: string;
  activeProcessingLabel: string;
  waitLabel: string | null;
  isFrozen: boolean;
}

const RUN_STATUS_ZH: Record<string, string> = {
  queued: "已接收",
  running: "正在处理",
  awaiting_clarification: "等待补充",
  awaiting_confirmation: "等待确认",
  completed: "已完成",
  partial: "部分完成",
  failed: "执行失败",
  stopped: "已停止",
};

const TOOL_STATUS_ZH: Record<string, string> = {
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

export const RESULT_FIELD_ZH: Record<string, string> = {
  salesOrderLineId: "原订单行",
  ownLockedQty: "本单已锁仓",
  unreservedDemandQty: "未锁仓需求",
  freeAvailableQty: "仓内自由库存",
  remainingFreeAfterFill: "分配后剩余自由库存",
};

export const RECOMMENDATION_ZH: Record<string, string> = {
  APPROVE: "建议通过",
  REVIEW: "建议复核",
  REJECT: "建议驳回",
  PENDING_VERIFICATION: "待人工核实",
  pending_verification: "待人工核实",
};

export function formatResultFieldZh(field?: string | null): string {
  if (!field) return "";
  return RESULT_FIELD_ZH[field] || field;
}

export function formatRecommendationZh(recommendation?: string | null): string {
  if (!recommendation) return "待人工核实";
  const raw = recommendation.trim();
  return RECOMMENDATION_ZH[raw] || RECOMMENDATION_ZH[raw.toUpperCase()] || "待人工核实";
}

export const BATCH_B_TOOL_ZH: Record<string, string> = {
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
};

export const BATCH_C_TOOL_ZH: Record<string, string> = {
  parse_order: "解析客户来单",
  check_purchase_image: "核对采购截图",
  build_bilingual_order: "生成中英对照单",
  suggest_restock: "建议补货",
  prepare_draft: "拟制草稿",
  validate_draft: "校验草稿",
  create_draft: "新建业务草稿",
  update_draft: "更新业务草稿",
};

export const BATCH_D_TOOL_ZH: Record<string, string> = {
  read_shortcut: "读取个人快捷指令",
  read_procedure: "读取企业操作模板",
  open_erp_view: "定位 ERP 页面",
};

const PAGE_ACTION_STATUS_ZH: Record<string, string> = {
  pending_client_ack: "待定位目标页面",
  navigated: "已跳转目标页面",
  done: "已定位目标页面",
  blocked_unsaved: "未保存表单保护（已暂停跳转）",
  human_takeover: "已由人工接管",
  failed: "页面定位失败",
};

const CONFIRMATION_STATUS_ZH: Record<string, string> = {
  pending: "等待你确认保存草稿",
  confirmed: "已确认执行",
  executed: "已执行保存",
  cancelled: "已取消（零写入）",
  expired: "确认已过期",
  invalidated: "内容已变更，旧确认已失效",
  pending_verification: "写入结果待核实",
};

export const ALL_TOOL_ZH: Record<string, string> = {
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
  ...BATCH_B_TOOL_ZH,
  ...BATCH_C_TOOL_ZH,
  ...BATCH_D_TOOL_ZH,
};

const DATA_SOURCE_INFO_ZH: Record<string, { label: string; tone: "ok" | "indigo" | "warn" | "brand" }> = {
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

export function formatToolNameZh(toolId?: string | null, fallback?: string): string {
  if (toolId && ALL_TOOL_ZH[toolId]) return ALL_TOOL_ZH[toolId];
  if (fallback && fallback !== toolId) return fallback;
  return "执行工具";
}

export function formatDataSourceInfo(
  source?: string | null,
  sourceLabel?: string | null,
): { label: string; tone: "ok" | "indigo" | "warn" | "brand" } {
  const key = (source || "").trim().toLowerCase();
  const hasZhLabel = Boolean(sourceLabel && /[\u4e00-\u9fff]/.test(sourceLabel));
  if (key === "merged") {
    return { label: hasZhLabel ? sourceLabel! : DATA_SOURCE_INFO_ZH.merged.label, tone: "brand" };
  }
  const hit = DATA_SOURCE_INFO_ZH[key];
  if (hit) return hit;
  return { label: hasZhLabel ? sourceLabel! : "业务数据", tone: "brand" };
}

export function formatResultKindZh(kind?: string | null): string {
  if (!kind) return "跨业务查询结果";
  return RESULT_KIND_ZH[kind.toLowerCase()] || "跨业务查询结果";
}

export function formatConfirmationStatusZh(status?: string | null): string {
  if (!status) return "待确认";
  return CONFIRMATION_STATUS_ZH[status.toLowerCase()] || "待确认";
}

export function formatPageActionStatusZh(status?: string | null): string {
  if (!status) return "待定位目标页面";
  return PAGE_ACTION_STATUS_ZH[status.toLowerCase()] || "页面操作反馈";
}

const TERMINAL_TOOL_STATUSES = new Set([
  "success",
  "ok",
  "completed",
  "empty",
  "clarification",
  "needs_clarification",
  "partial",
  "denied",
  "forbidden",
  "unavailable",
  "conflict",
  "pending_verification",
  "cancelled",
  "failed",
  "error",
]);

const TERMINAL_RUN_STATUSES = new Set(["completed", "partial", "failed", "stopped"]);
const WAITING_RUN_STATUSES = new Set(["awaiting_clarification", "awaiting_confirmation"]);

export function formatSeconds(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return "未提供";
  const clamped = Math.max(0, ms);
  return `${(clamped / 1000).toFixed(1)} 秒`;
}

export function formatRunStatusZh(status?: string | null): string {
  if (!status) return "处理中";
  return RUN_STATUS_ZH[status.toLowerCase()] || "处理中";
}

export function formatToolStatusZh(status?: string | null): string {
  if (!status) return "处理中";
  return TOOL_STATUS_ZH[status.toLowerCase()] || "处理中";
}

export function mergeIntervalsMs(intervals: Array<[number, number]>): number {
  const valid = intervals
    .filter(([s, e]) => Number.isFinite(s) && Number.isFinite(e) && e >= s)
    .sort((a, b) => a[0] - b[0]);
  if (valid.length === 0) return 0;
  let total = 0;
  let [curStart, curEnd] = valid[0];
  for (let i = 1; i < valid.length; i += 1) {
    const [s, e] = valid[i];
    if (s <= curEnd) {
      curEnd = Math.max(curEnd, e);
    } else {
      total += curEnd - curStart;
      curStart = s;
      curEnd = e;
    }
  }
  total += curEnd - curStart;
  return Math.max(0, Math.round(total));
}

export function dedupeAndSortEvents(events: AgentRunEvent[]): AgentRunEvent[] {
  const bySeq = new Map<number, AgentRunEvent>();
  for (const evt of events || []) {
    if (!evt || typeof evt.seq !== "number") continue;
    if (!bySeq.has(evt.seq)) {
      bySeq.set(evt.seq, evt);
    }
  }
  return Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
}

export function groupToolCalls(items: TimelineToolItem[]): TimelineGroupedNode[] {
  const nodes: TimelineGroupedNode[] = [];
  const groupIndexById = new Map<string, number>();

  for (const item of items) {
    if (item.parallelGroupId) {
      const existingIdx = groupIndexById.get(item.parallelGroupId);
      if (existingIdx !== undefined) {
        const node = nodes[existingIdx];
        if (node && node.kind === "parallel_group") {
          node.items.push(item);
          continue;
        }
      }
      groupIndexById.set(item.parallelGroupId, nodes.length);
      nodes.push({
        kind: "parallel_group",
        groupId: item.parallelGroupId,
        label: "并行核对",
        items: [item],
      });
    } else {
      nodes.push({ kind: "single", item });
    }
  }

  // If a parallel group only ended up with 1 call, unwrap it cleanly into single
  return nodes.map((node) => {
    if (node.kind === "parallel_group" && node.items.length === 1) {
      return { kind: "single", item: node.items[0] };
    }
    return node;
  });
}

function asString(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : v === null || v === undefined ? fallback : String(v);
}

function asRecord(v: unknown): Record<string, unknown> {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
}

function normalizeSourceRefs(raw: unknown): AgentSourceRef[] {
  if (!Array.isArray(raw)) return [];
  const list: AgentSourceRef[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const rec = item as Record<string, unknown>;
    const label = asString(rec.label || rec.docId || rec.fileName || rec.title || "");
    if (!label) continue;
    list.push({
      kind: asString(rec.kind, "document"),
      docType: rec.docType ? asString(rec.docType) : undefined,
      docId: rec.docId ? asString(rec.docId) : undefined,
      fileId: rec.fileId ? asString(rec.fileId) : undefined,
      fileName: rec.fileName ? asString(rec.fileName) : undefined,
      label,
      location: rec.location ? asString(rec.location) : undefined,
      version: rec.version ? asString(rec.version) : undefined,
      asOf: rec.asOf ? asString(rec.asOf) : undefined,
      snippet: rec.snippet ? asString(rec.snippet) : undefined,
    });
  }
  return list;
}

function normalizeExports(raw: unknown): AgentExportArtifact[] {
  if (!Array.isArray(raw)) return [];
  const out: AgentExportArtifact[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const rec = item as Record<string, unknown>;
    const downloadUrl = asString(rec.downloadUrl || "");
    if (!downloadUrl) continue;
    const exportId = asString(rec.exportId || rec.id || downloadUrl);
    out.push({
      exportId,
      filename: asString(rec.filename || rec.label || "导出结果.xlsx"),
      format: asString(rec.format || (asString(rec.filename).toLowerCase().endsWith(".pdf") ? "pdf" : "xlsx")),
      downloadUrl,
      rowCount: typeof rec.rowCount === "number" ? rec.rowCount : Number(rec.rowCount || 0) || 0,
      coverage: rec.coverage ? asString(rec.coverage) : undefined,
      source: rec.source ? asString(rec.source) : undefined,
      asOf: rec.asOf ? asString(rec.asOf) : undefined,
    });
  }
  return out;
}

export function reduceAgentRunEvents(
  rawEvents: AgentRunEvent[],
  options?: {
    baseTiming?: Partial<AgentRunTiming> | null;
    executionMode?: AgentExecutionMode;
    runStatus?: AgentRunStatus;
    initialReply?: string;
    initialWorkingQuote?: AgentWorkingQuote | null;
    initialWorkingResult?: AgentStructuredResult | null;
    initialWorkingDraft?: AgentWorkingDraft | null;
    initialPendingConfirmation?: AgentPendingConfirmation | null;
    initialWriteVerification?: AgentWriteVerification | null;
    initialExports?: AgentExportArtifact[];
    initialClarification?: AgentPendingClarification | null;
    initialStopSummary?: AgentRunStopResponse | null;
    initialSources?: AgentSourceRef[];
  },
): ReducedAgentRunState {
  const events = dedupeAndSortEvents(rawEvents);
  const lastSeq = events.length > 0 ? events[events.length - 1].seq : 0;

  let status: AgentRunStatus = options?.runStatus || (events.length > 0 ? "running" : "queued");
  let executionMode: AgentExecutionMode = options?.executionMode || "deterministic";

  const plannedSteps: TimelinePlannedStep[] = [];
  const summaries: TimelineSummaryEntry[] = [];
  const toolOrder: string[] = [];
  const toolMap = new Map<string, TimelineToolItem>();
  const sourceMap = new Map<string, AgentSourceRef>();
  const pageActions: TimelinePageAction[] = [];
  const upsertPageAction = (incoming: TimelinePageAction) => {
    if (incoming.callId) {
      const idx = pageActions.findIndex((pa) => pa.callId === incoming.callId);
      if (idx !== -1) {
        pageActions[idx] = {
          ...pageActions[idx],
          ...incoming,
          label: incoming.label || pageActions[idx].label,
          doctype: incoming.doctype || pageActions[idx].doctype,
          docname: incoming.docname || pageActions[idx].docname,
          erpRoute: incoming.erpRoute && incoming.erpRoute.length > 0 ? incoming.erpRoute : pageActions[idx].erpRoute,
          nativeTodoNote: incoming.nativeTodoNote || pageActions[idx].nativeTodoNote,
        };
        return;
      }
    }
    pageActions.push(incoming);
  };
  const writeVerifications: TimelineWriteVerification[] = [];

  for (const src of options?.initialSources || []) {
    sourceMap.set(`${src.kind || ""}:${src.docId || src.fileId || src.label}:${src.location || ""}`, src);
  }

  let pendingClarification: AgentPendingClarification | null = options?.initialClarification || null;
  let pendingConfirmation: AgentPendingConfirmation | null = options?.initialPendingConfirmation || null;
  let stopSummary: AgentRunStopResponse | null = options?.initialStopSummary || null;
  let workingQuote: AgentWorkingQuote | null = options?.initialWorkingQuote || null;
  let workingResult: AgentStructuredResult | null = options?.initialWorkingResult || null;
  let workingDraft: AgentWorkingDraft | null = options?.initialWorkingDraft || null;
  let writeVerification: AgentWriteVerification | null = options?.initialWriteVerification || null;
  const exportMap = new Map<string, AgentExportArtifact>();
  const registerExports = (items: AgentExportArtifact[]) => {
    for (const art of items) {
      if (!art.downloadUrl) continue;
      exportMap.set(art.exportId || art.downloadUrl, art);
    }
  };
  if (options?.initialExports) registerExports(options.initialExports);
  if (workingResult?.exports) registerExports(workingResult.exports);
  let replyText = options?.initialReply || "";

  // Timing trackers from events
  let acceptedAtMs: number = options?.baseTiming?.acceptedAtMs ?? (events[0]?.timestampMs || 0);
  let endedAtMs: number | null = options?.baseTiming?.endedAtMs ?? null;
  let waitStartedAtMs: number | null = null;
  let computedWaitMs = 0;

  const modelStartByKey = new Map<string, number>();
  const modelIntervals: Array<[number, number]> = [];
  let modelResponseSumMs: number | null = null;
  let thinkingAvailable = Boolean(options?.baseTiming?.thinkingAvailable);
  let thinkingMs: number | null = options?.baseTiming?.thinkingMs ?? null;

  const toolIntervals: Array<[number, number]> = [];
  let actualToolCallsCount = 0;
  let latestServerTiming: AgentRunTiming | null = null;

  const ensureToolItem = (callId: string, payload: Record<string, unknown>, evt: AgentRunEvent): TimelineToolItem => {
    let existing = toolMap.get(callId);
    if (!existing) {
      const toolId = asString(payload.toolId || payload.tool || callId);
      existing = {
        callId,
        toolId,
        zhName: formatToolNameZh(toolId, asString(payload.zhName || payload.toolLabel || payload.actionName || "")),
        purpose: asString(payload.purpose || payload.description || ""),
        targetLabel: asString(payload.target || payload.targetLabel || ""),
        status: "running",
        parallelGroupId: evt.parallelGroupId || (payload.parallelGroupId ? asString(payload.parallelGroupId) : undefined),
        attempt: evt.attempt ?? (typeof payload.attempt === "number" ? payload.attempt : 1),
        previousAttempts: [],
        startedAtMs: null,
        endedAtMs: null,
        durationMs: null,
        summary: "",
        params: asRecord(payload.params),
        sources: [],
        warnings: [],
        artifacts: [],
        isWrite: Boolean(payload.isWrite || payload.riskLevel === "L3"),
      };
      toolMap.set(callId, existing);
      toolOrder.push(callId);
    }
    return existing;
  };

  for (const evt of events) {
    const p = asRecord(evt.payload);
    if (evt.timing) {
      latestServerTiming = evt.timing;
    }

    switch (evt.type) {
      case "run_started": {
        if (!acceptedAtMs) acceptedAtMs = evt.timestampMs;
        if (p.executionMode) executionMode = asString(p.executionMode);
        if (!TERMINAL_RUN_STATUSES.has(status)) status = "running";
        break;
      }

      case "plan_preview": {
        const steps = Array.isArray(p.steps) ? p.steps : [];
        for (let i = 0; i < steps.length; i += 1) {
          const st = asRecord(steps[i]);
          const toolId = asString(st.toolId || st.tool || `step_${i + 1}`);
          const zhName = formatToolNameZh(toolId, asString(st.zhName || st.label || ""));
          const label = asString(st.label || st.purpose || zhName);
          const stepKey = `${toolId}:${i}`;
          if (!plannedSteps.some((item) => item.stepKey === stepKey)) {
            plannedSteps.push({ stepKey, toolId, zhName, label });
          }
        }
        break;
      }

      case "model_started": {
        if (executionMode !== "deterministic" || p.executionMode === "llm") {
          executionMode = "llm";
        }
        const mKey = evt.callId || `model_${evt.seq}`;
        modelStartByKey.set(mKey, evt.timestampMs);
        break;
      }

      case "model_finished": {
        const mKey = evt.callId || "";
        const started = mKey && modelStartByKey.has(mKey) ? modelStartByKey.get(mKey)! : null;
        const dur =
          typeof evt.durationMs === "number"
            ? evt.durationMs
            : typeof p.modelResponseMs === "number"
              ? p.modelResponseMs
              : typeof p.latencyMs === "number"
                ? p.latencyMs
                : started !== null
                  ? Math.max(0, evt.timestampMs - started)
                  : null;
        if (started !== null) {
          modelIntervals.push([started, evt.timestampMs]);
          modelStartByKey.delete(mKey);
        } else if (dur !== null) {
          modelIntervals.push([Math.max(0, evt.timestampMs - dur), evt.timestampMs]);
        }
        if (dur !== null) {
          modelResponseSumMs = (modelResponseSumMs ?? 0) + dur;
        }
        if (p.thinkingAvailable === true && typeof p.thinkingMs === "number") {
          thinkingAvailable = true;
          thinkingMs = (thinkingMs ?? 0) + p.thinkingMs;
        }
        break;
      }

      case "summary": {
        const text = asString(p.text || p.summary || "").trim();
        if (text) {
          summaries.push({
            seq: evt.seq,
            text,
            stage: p.stage ? asString(p.stage) : undefined,
            timestampMs: evt.timestampMs,
          });
        }
        break;
      }

      case "tool_started": {
        const callId = evt.callId || `tool_${evt.seq}`;
        const existed = toolMap.has(callId);
        const item = ensureToolItem(callId, p, evt);
        const attempt = evt.attempt ?? (typeof p.attempt === "number" ? p.attempt : item.attempt || 1);

        if (!existed) {
          actualToolCallsCount += 1;
        } else if (attempt > item.attempt && TERMINAL_TOOL_STATUSES.has(item.status)) {
          // Genuine retry on same callId: preserve previous attempt failure history
          item.previousAttempts.push({
            attempt: item.attempt,
            status: item.status,
            durationMs: item.durationMs,
            error: item.summary || item.warnings[0],
          });
          item.status = "running";
          actualToolCallsCount += 1;
        }

        item.attempt = attempt;
        if (p.toolId) item.toolId = asString(p.toolId);
        if (p.zhName || p.toolLabel || p.toolId) {
          item.zhName = formatToolNameZh(item.toolId, asString(p.zhName || p.toolLabel || item.zhName));
        }
        if (p.purpose || p.description) item.purpose = asString(p.purpose || p.description);
        if (p.target || p.targetLabel) item.targetLabel = asString(p.target || p.targetLabel);
        if (evt.parallelGroupId || p.parallelGroupId) {
          item.parallelGroupId = evt.parallelGroupId || asString(p.parallelGroupId);
        }
        if (Object.keys(asRecord(p.params)).length > 0) {
          item.params = asRecord(p.params);
        }
        if (item.startedAtMs === null || evt.timestampMs < item.startedAtMs) {
          item.startedAtMs = evt.timestampMs;
        }

        // Out-of-order protection: if tool_finished already arrived before tool_started, keep terminal status & update interval!
        if (TERMINAL_TOOL_STATUSES.has(item.status) && item.endedAtMs !== null) {
          if (item.durationMs === null) {
            item.durationMs = Math.max(0, item.endedAtMs - item.startedAtMs);
          }
          toolIntervals.push([item.startedAtMs, item.endedAtMs]);
        }

        // Link to first unfulfilled planned step matching toolId
        const matchPlan = plannedSteps.find((st) => !st.fulfilledByCallId && st.toolId === item.toolId);
        if (matchPlan) matchPlan.fulfilledByCallId = callId;
        break;
      }

      case "tool_finished": {
        const callId = evt.callId || `tool_${evt.seq}`;
        const existed = toolMap.has(callId);
        const item = ensureToolItem(callId, p, evt);
        if (!existed) {
          actualToolCallsCount += 1;
        }

        const attempt = evt.attempt ?? (typeof p.attempt === "number" ? p.attempt : item.attempt || 1);
        // Ignore stale duplicate terminal event for an older attempt
        if (TERMINAL_TOOL_STATUSES.has(item.status) && attempt < item.attempt) {
          break;
        }
        item.attempt = Math.max(item.attempt, attempt);
        if (p.toolId) item.toolId = asString(p.toolId);
        if (p.zhName || p.toolLabel || p.toolId) {
          item.zhName = formatToolNameZh(item.toolId, asString(p.zhName || p.toolLabel || item.zhName));
        }
        if (p.purpose || p.description) item.purpose = asString(p.purpose || p.description);
        if (p.target || p.targetLabel) item.targetLabel = asString(p.target || p.targetLabel);
        if (evt.parallelGroupId || p.parallelGroupId) {
          item.parallelGroupId = evt.parallelGroupId || asString(p.parallelGroupId);
        }

        const rawStatus = asString(p.status || "success").toLowerCase();
        item.status = TERMINAL_TOOL_STATUSES.has(rawStatus) ? rawStatus : "success";
        item.summary = asString(p.summary || p.message || item.summary);
        item.endedAtMs = evt.timestampMs;

        const dur =
          typeof evt.durationMs === "number"
            ? evt.durationMs
            : typeof p.durationMs === "number"
              ? p.durationMs
              : item.startedAtMs !== null
                ? Math.max(0, evt.timestampMs - item.startedAtMs)
                : null;
        item.durationMs = dur;

        if (item.startedAtMs !== null) {
          toolIntervals.push([item.startedAtMs, evt.timestampMs]);
        } else if (dur !== null) {
          toolIntervals.push([Math.max(0, evt.timestampMs - dur), evt.timestampMs]);
        }

        const srcs = normalizeSourceRefs(p.sources);
        if (srcs.length > 0) {
          item.sources = srcs;
          for (const src of srcs) {
            sourceMap.set(`${src.kind || ""}:${src.docId || src.fileId || src.label}:${src.location || ""}`, src);
          }
        }
        if (p.coverage) item.coverage = asString(p.coverage);
        if (p.asOf) item.asOf = asString(p.asOf);
        if (Array.isArray(p.warnings)) {
          item.warnings = p.warnings.map((w) => asString(w)).filter(Boolean);
        }
        if (Array.isArray(p.artifacts)) {
          item.artifacts = p.artifacts
            .filter((a): a is Record<string, unknown> => Boolean(a && typeof a === "object"))
            .map((a) => ({
              label: asString(a.label || a.filename || "产物文件"),
              docType: a.docType ? asString(a.docType) : undefined,
              docId: a.docId ? asString(a.docId) : undefined,
              downloadUrl: a.downloadUrl ? asString(a.downloadUrl) : undefined,
            }));
          registerExports(normalizeExports(p.artifacts));
        }
        if (Array.isArray(p.exports)) {
          registerExports(normalizeExports(p.exports));
        }
        if (p.exportArtifact && typeof p.exportArtifact === "object") {
          registerExports(normalizeExports([p.exportArtifact]));
        } else if (typeof p.downloadUrl === "string" && p.downloadUrl) {
          registerExports(
            normalizeExports([
              {
                exportId: p.exportId || p.downloadUrl,
                filename: p.filename || p.summary || "导出结果.xlsx",
                format: p.format || "xlsx",
                downloadUrl: p.downloadUrl,
                rowCount: p.rowCount || 0,
                coverage: p.coverage,
                source: p.source,
                asOf: p.asOf,
              },
            ]),
          );
        }
        if (p.workingQuote && typeof p.workingQuote === "object") {
          workingQuote = p.workingQuote as AgentWorkingQuote;
        }
        if (p.workingResult && typeof p.workingResult === "object") {
          workingResult = p.workingResult as AgentStructuredResult;
          if (workingResult.exports) registerExports(workingResult.exports);
        }
        if (p.workingDraft && typeof p.workingDraft === "object") {
          workingDraft = p.workingDraft as AgentWorkingDraft;
        }
        if (p.pendingConfirmation && typeof p.pendingConfirmation === "object") {
          pendingConfirmation = p.pendingConfirmation as AgentPendingConfirmation;
        }
        if (p.pageAction && typeof p.pageAction === "object") {
          const pa = asRecord(p.pageAction);
          upsertPageAction({
            seq: evt.seq,
            callId: evt.callId || (pa.callId ? asString(pa.callId) : undefined),
            runId: evt.runId,
            action: asString(pa.action || "open_erp_view"),
            label: asString(pa.label || (pa.docname ? `定位单据 ${pa.docname}` : pa.doctype ? `定位列表 ${pa.doctype}` : "定位 ERP 页面")),
            targetKind: pa.targetKind ? asString(pa.targetKind) : undefined,
            doctype: pa.doctype ? asString(pa.doctype) : undefined,
            docname: pa.docname ? asString(pa.docname) : undefined,
            erpRoute: Array.isArray(pa.erpRoute) ? pa.erpRoute.map((x) => asString(x)) : undefined,
            nativeTodoNote: pa.nativeTodoNote ? asString(pa.nativeTodoNote) : undefined,
            protectUnsaved: pa.protectUnsaved !== false,
            status: asString(pa.status || "pending_client_ack"),
            detail: pa.detail ? asString(pa.detail) : undefined,
            timestampMs: evt.timestampMs,
          });
        }
        break;
      }

      case "source_refs": {
        for (const src of normalizeSourceRefs(p.sources || p.refs || [])) {
          sourceMap.set(`${src.kind || ""}:${src.docId || src.fileId || src.label}:${src.location || ""}`, src);
        }
        break;
      }

      case "page_action": {
        const pa = p.pageAction && typeof p.pageAction === "object" ? asRecord(p.pageAction) : p;
        const docname = pa.docname ? asString(pa.docname) : undefined;
        const doctype = pa.doctype ? asString(pa.doctype) : undefined;
        upsertPageAction({
          seq: evt.seq,
          callId: evt.callId || (pa.callId ? asString(pa.callId) : undefined),
          runId: evt.runId,
          action: asString(pa.action || "open_erp_view"),
          label: asString(
            pa.label ||
              pa.message ||
              (docname ? `定位单据 ${docname}` : doctype ? `定位列表 ${doctype}` : "定位 ERP 页面"),
          ),
          targetKind: pa.targetKind ? asString(pa.targetKind) : undefined,
          doctype,
          docname,
          erpRoute: Array.isArray(pa.erpRoute) ? pa.erpRoute.map((x) => asString(x)) : undefined,
          nativeTodoNote: pa.nativeTodoNote ? asString(pa.nativeTodoNote) : undefined,
          protectUnsaved: pa.protectUnsaved !== false,
          status: asString(pa.status || "pending_client_ack"),
          detail: pa.detail ? asString(pa.detail) : undefined,
          timestampMs: evt.timestampMs,
        });
        break;
      }

      case "write_verified": {
        const docId = asString(p.docId || "").trim();
        const verified = p.verified === true && Boolean(docId);
        const rec: AgentWriteVerification = {
          docType: asString(p.docType || workingDraft?.docType || pendingConfirmation?.docType || "quotation"),
          docId,
          version: (p.version as string | number | undefined) ?? undefined,
          verified,
          docstatus: typeof p.docstatus === "number" ? p.docstatus : undefined,
          grandTotal: p.grandTotal !== undefined && p.grandTotal !== null ? asString(p.grandTotal) : undefined,
          lineCount: typeof p.lineCount === "number" ? p.lineCount : undefined,
          summary: asString(
            p.summary ||
              (verified ? "已通过 ERP 原生业务接口回读核验" : "写入结果待核实，请先查询原单"),
          ),
        };
        writeVerification = rec;
        writeVerifications.push({
          seq: evt.seq,
          docType: rec.docType,
          docId: rec.docId,
          version: rec.version,
          verified: rec.verified,
          summary: rec.summary,
        });
        if (verified && workingDraft) {
          workingDraft = { ...workingDraft, savedToErp: true, isTemporary: false, targetDocId: rec.docId };
        }
        if (pendingConfirmation) {
          pendingConfirmation = {
            ...pendingConfirmation,
            status: verified ? "executed" : "pending_verification",
          };
        }
        break;
      }

      case "awaiting_clarification": {
        status = "awaiting_clarification";
        waitStartedAtMs = evt.timestampMs;
        if (p.clarification && typeof p.clarification === "object") {
          pendingClarification = p.clarification as AgentPendingClarification;
        } else if (Array.isArray(p.items)) {
          pendingClarification = {
            runId: evt.runId,
            prompt: p.prompt ? asString(p.prompt) : undefined,
            items: p.items as AgentPendingClarification["items"],
          };
        }
        if (p.workingQuote && typeof p.workingQuote === "object") {
          workingQuote = p.workingQuote as AgentWorkingQuote;
        }
        if (p.workingDraft && typeof p.workingDraft === "object") {
          workingDraft = p.workingDraft as AgentWorkingDraft;
        }
        break;
      }

      case "awaiting_confirmation": {
        status = "awaiting_confirmation";
        waitStartedAtMs = evt.timestampMs;
        const confRaw =
          (p.confirmation && typeof p.confirmation === "object"
            ? p.confirmation
            : p.pendingConfirmation && typeof p.pendingConfirmation === "object"
              ? p.pendingConfirmation
              : p.confirmationId
                ? p
                : null) as AgentPendingConfirmation | null;
        if (confRaw) {
          pendingConfirmation = {
            ...confRaw,
            runId: confRaw.runId || evt.runId,
            status: confRaw.status || "pending",
          };
        }
        if (p.workingDraft && typeof p.workingDraft === "object") {
          workingDraft = p.workingDraft as AgentWorkingDraft;
        }
        break;
      }

      case "resumed": {
        if (waitStartedAtMs !== null) {
          computedWaitMs += Math.max(0, evt.timestampMs - waitStartedAtMs);
          waitStartedAtMs = null;
        }
        pendingClarification = null;
        status = "running";
        break;
      }

      case "reply_delta": {
        const chunk = asString(p.delta ?? p.text ?? "");
        if (chunk) replyText += chunk;
        break;
      }

      case "run_completed":
      case "run_partial":
      case "run_failed":
      case "run_stopped": {
        if (waitStartedAtMs !== null) {
          computedWaitMs += Math.max(0, evt.timestampMs - waitStartedAtMs);
          waitStartedAtMs = null;
        }
        endedAtMs = evt.timestampMs;
        status =
          evt.type === "run_completed"
            ? "completed"
            : evt.type === "run_partial"
              ? "partial"
              : evt.type === "run_failed"
                ? "failed"
                : "stopped";

        if (typeof p.finalReply === "string" && p.finalReply.trim()) {
          replyText = p.finalReply;
        } else if (typeof p.reply === "string" && p.reply.trim() && !replyText) {
          replyText = p.reply;
        }
        if (p.workingQuote && typeof p.workingQuote === "object") {
          workingQuote = p.workingQuote as AgentWorkingQuote;
        }
        if (p.workingResult && typeof p.workingResult === "object") {
          workingResult = p.workingResult as AgentStructuredResult;
          if (workingResult.exports) registerExports(workingResult.exports);
        }
        if (p.workingDraft && typeof p.workingDraft === "object") {
          workingDraft = p.workingDraft as AgentWorkingDraft;
        }
        if (p.pendingConfirmation && typeof p.pendingConfirmation === "object") {
          pendingConfirmation = p.pendingConfirmation as AgentPendingConfirmation;
        }
        if (p.writeVerification && typeof p.writeVerification === "object") {
          const wv = p.writeVerification as AgentWriteVerification;
          if (wv.docId || wv.verified === false) {
            writeVerification = { ...wv, verified: wv.verified === true && Boolean(wv.docId) };
          }
        }
        if (Array.isArray(p.exports)) {
          registerExports(normalizeExports(p.exports));
        }
        if (evt.type === "run_stopped") {
          stopSummary = {
            runId: evt.runId,
            status: "stopped",
            completedCalls: Array.isArray(p.completedCalls)
              ? (p.completedCalls as AgentRunStopResponse["completedCalls"])
              : [],
            cancelledCalls: Array.isArray(p.cancelledCalls)
              ? (p.cancelledCalls as AgentRunStopResponse["cancelledCalls"])
              : [],
            pendingVerification: Array.isArray(p.pendingVerification)
              ? (p.pendingVerification as AgentRunStopResponse["pendingVerification"])
              : [],
            timing: evt.timing,
          };
          // Mark any still-running tool call as pending_verification or cancelled
          for (const item of toolMap.values()) {
            if (!TERMINAL_TOOL_STATUSES.has(item.status)) {
              item.status = item.isWrite ? "pending_verification" : "cancelled";
              item.endedAtMs = evt.timestampMs;
              if (item.startedAtMs !== null && item.durationMs === null) {
                item.durationMs = Math.max(0, evt.timestampMs - item.startedAtMs);
              }
            }
          }
        }
        break;
      }
    }
  }

  const toolCalls = toolOrder.map((id) => toolMap.get(id)!);
  const groupedTools = groupToolCalls(toolCalls);

  // Merge authoritative server timing with event-derived union calculations
  const unionToolActiveMs = mergeIntervalsMs(toolIntervals);
  const unionModelMs = modelIntervals.length > 0 ? mergeIntervalsMs(modelIntervals) : modelResponseSumMs;

  const finalEndedAtMs = latestServerTiming?.endedAtMs ?? endedAtMs;
  const finalAcceptedAtMs = latestServerTiming?.acceptedAtMs ?? acceptedAtMs;
  const derivedTotalMs =
    finalEndedAtMs !== null && finalAcceptedAtMs > 0 ? Math.max(0, finalEndedAtMs - finalAcceptedAtMs) : 0;

  const waitMs = latestServerTiming?.waitMs ?? options?.baseTiming?.waitMs ?? computedWaitMs;
  const totalMs = latestServerTiming?.totalMs ?? options?.baseTiming?.totalMs ?? derivedTotalMs;
  const activeProcessingMs =
    latestServerTiming?.activeProcessingMs ??
    options?.baseTiming?.activeProcessingMs ??
    Math.max(0, totalMs - waitMs);
  const toolActiveMs =
    latestServerTiming?.toolActiveMs ??
    (toolIntervals.length > 0 ? unionToolActiveMs : (options?.baseTiming?.toolActiveMs ?? 0));
  const toolCallCount =
    latestServerTiming?.toolCallCount ??
    (actualToolCallsCount > 0 ? actualToolCallsCount : (options?.baseTiming?.toolCallCount ?? toolCalls.length));

  const resolvedModelResponseMs =
    executionMode === "deterministic"
      ? null
      : (latestServerTiming?.modelResponseMs ?? options?.baseTiming?.modelResponseMs ?? unionModelMs);
  const resolvedThinkingAvailable =
    executionMode === "deterministic"
      ? false
      : Boolean(latestServerTiming?.thinkingAvailable ?? thinkingAvailable);
  const resolvedThinkingMs =
    resolvedThinkingAvailable
      ? (latestServerTiming?.thinkingMs ?? thinkingMs ?? null)
      : null;

  const otherProcessingMs =
    latestServerTiming?.otherProcessingMs ??
    Math.max(0, activeProcessingMs - toolActiveMs - (resolvedModelResponseMs ?? 0));

  const timing: AgentRunTiming = {
    acceptedAtMs: finalAcceptedAtMs,
    endedAtMs: finalEndedAtMs,
    totalMs,
    waitMs,
    activeProcessingMs,
    modelResponseMs: resolvedModelResponseMs,
    thinkingMs: resolvedThinkingMs,
    thinkingAvailable: resolvedThinkingAvailable,
    toolActiveMs,
    toolCallCount,
    otherProcessingMs,
    incompleteCount: latestServerTiming?.incompleteCount,
  };

  // Strict honesty rule (PRD 6.6 #4): ONLY true when real write_verified(verified=true, docId) exists!
  const hasVerifiedWrite = Boolean(
    writeVerification && writeVerification.verified === true && Boolean(writeVerification.docId?.trim()),
  );

  const hasAttentionItems =
    status !== "completed" ||
    Boolean(pendingClarification) ||
    Boolean(pendingConfirmation && pendingConfirmation.status === "pending") ||
    Boolean(writeVerification && !writeVerification.verified) ||
    pageActions.some((pa) => ["blocked_unsaved", "failed", "human_takeover"].includes(pa.status)) ||
    toolCalls.some((t) =>
      ["failed", "error", "denied", "forbidden", "unavailable", "conflict", "pending_verification", "partial"].includes(
        t.status,
      ),
    );

  const defaultCollapsed = status === "completed" && !hasAttentionItems;

  return {
    status,
    executionMode,
    lastSeq,
    events,
    plannedSteps,
    summaries,
    toolCalls,
    groupedTools,
    sources: Array.from(sourceMap.values()),
    pageActions,
    writeVerifications,
    pendingClarification,
    pendingConfirmation,
    stopSummary,
    workingQuote,
    workingResult,
    workingDraft,
    writeVerification,
    hasVerifiedWrite,
    exports: Array.from(exportMap.values()),
    replyText,
    timing,
    defaultCollapsed,
    hasAttentionItems,
  };
}

export function buildTimingDisplay(
  state: ReducedAgentRunState,
  opts?: { nowMs?: number; disconnected?: boolean },
): TimingDisplayView {
  const { status, executionMode, timing, toolCalls } = state;
  const isTerminal = TERMINAL_RUN_STATUSES.has(status);
  const isWaiting = WAITING_RUN_STATUSES.has(status);
  const isFrozen = isTerminal || isWaiting || Boolean(opts?.disconnected);

  // Live elapsed only advances while actively running and connected
  const liveTotalMs =
    !isFrozen && opts?.nowMs && timing.acceptedAtMs > 0
      ? Math.max(timing.totalMs, opts.nowMs - timing.acceptedAtMs)
      : timing.totalMs;

  const liveActiveMs =
    !isFrozen && opts?.nowMs && timing.acceptedAtMs > 0
      ? Math.max(timing.activeProcessingMs, liveTotalMs - timing.waitMs)
      : timing.activeProcessingMs;

  const statusLabel = formatRunStatusZh(status);

  // Honest model / thinking timing: NEVER fabricate "已思考 X 秒" when thinkingAvailable is false or deterministic!
  let modeLabel: string | null = null;
  let thinkingLabel: string | null = null;
  let modelResponseLabel: string | null = null;

  if (executionMode === "deterministic") {
    modeLabel = "确定性受控工具处理（未调用外部模型）";
  } else {
    if (timing.thinkingAvailable && timing.thinkingMs !== null) {
      thinkingLabel = `已思考 ${formatSeconds(timing.thinkingMs)}`;
    }
    if (timing.modelResponseMs !== null) {
      modelResponseLabel = `模型响应 ${formatSeconds(timing.modelResponseMs)}`;
    }
  }

  const toolSummaryLabel =
    timing.toolCallCount > 0
      ? `${timing.toolCallCount} 次工具调用（占用 ${formatSeconds(timing.toolActiveMs)}）`
      : "0 次工具调用";

  const totalElapsedLabel = formatSeconds(liveTotalMs);
  const activeProcessingLabel = formatSeconds(liveActiveMs);
  const waitLabel = timing.waitMs > 0 ? `等待人工 ${formatSeconds(timing.waitMs)}` : null;

  let headline = "";
  if (status === "queued") {
    headline = "已接收，准备开始处理";
  } else if (status === "running") {
    const runningTool = [...toolCalls].reverse().find((t) => t.status === "running");
    if (runningTool) {
      headline = `正在执行 ${runningTool.zhName} · 已用 ${activeProcessingLabel}`;
    } else if (executionMode === "deterministic") {
      headline = `正在按受控工具核对 · 已用 ${activeProcessingLabel}`;
    } else {
      headline = `正在分析 · 已用 ${activeProcessingLabel}`;
    }
    if (opts?.disconnected) {
      headline += "（连接已暂停，计时已冻结）";
    }
  } else if (isWaiting) {
    headline = `${statusLabel} · 已处理 ${activeProcessingLabel}`;
  } else {
    // Terminal single-line summary
    const parts: string[] = [statusLabel];
    if (timing.waitMs > 0) {
      parts.push(`总计 ${totalElapsedLabel}（实际处理 ${activeProcessingLabel} · 等待人工 ${formatSeconds(timing.waitMs)}）`);
    } else {
      parts.push(`用时 ${activeProcessingLabel}`);
    }
    if (executionMode === "deterministic") {
      parts.push("确定性处理");
    } else if (thinkingLabel) {
      parts.push(thinkingLabel);
      if (modelResponseLabel) parts.push(modelResponseLabel);
    } else if (modelResponseLabel) {
      parts.push(modelResponseLabel);
    }
    if (timing.toolCallCount > 0) {
      parts.push(`${timing.toolCallCount} 次工具调用`);
    }
    headline = parts.join(" · ");
  }

  return {
    headline,
    statusLabel,
    modeLabel,
    thinkingLabel,
    modelResponseLabel,
    toolSummaryLabel,
    totalElapsedLabel,
    activeProcessingLabel,
    waitLabel,
    isFrozen,
  };
}
