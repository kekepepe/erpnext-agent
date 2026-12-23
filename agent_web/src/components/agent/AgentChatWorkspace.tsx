import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiClient } from "../../api/client";
import { useSession } from "../../state/session";
import type {
  AgentExportArtifact,
  AgentRunDetail,
  AgentRunEvent,
  AgentSavedMemory,
  AgentSessionDetail,
  AgentSessionSummary,
  AuthWhoAmI,
  DocLinkRef,
  ErpPageContext,
  PersonalShortcutRecord,
} from "../../types/api";
import { RichTextWithDocLinks } from "../DocLink";
import { AgentDraftConfirmCard } from "./AgentDraftConfirmCard";
import { AgentResultTableCard } from "./AgentResultTableCard";
import { AgentRunTimeline } from "./AgentRunTimeline";
import { AgentSessionSidebar } from "./AgentSessionSidebar";
import { AgentWorkingQuoteCard } from "./AgentWorkingQuoteCard";
import { dedupeAndSortEvents, reduceAgentRunEvents, type TimelinePageAction } from "./timelineModel";

interface AgentChatWorkspaceProps {
  authInfo?: AuthWhoAmI | null;
  erpContext?: ErpPageContext | null;
  onPreviewDoc: (ref: DocLinkRef) => void;
  onRefreshGlobal?: () => Promise<void> | void;
}

const EXAMPLE_PROMPTS = [
  "把有现货的做成报价草稿，先让我核对再保存",
  "核对客户 A 的欠货和已发批次，查一号仓能补多少，导出缺口",
  "只保留缺口超过 10 件的",
  "客户A要100件 M8x30内六角螺栓，只查价格，不要创建报价单",
  "按客户 A 的价查一下这份询价表，看看现货够不够，先别开单",
  "第二行改成20把，先看看总价和差额，不要保存",
  "查一下刚才那张单为什么用这个价",
];

function isRunActive(status?: string): boolean {
  return status === "queued" || status === "running";
}

export const AgentChatWorkspace: React.FC<AgentChatWorkspaceProps> = ({
  authInfo,
  erpContext,
  onPreviewDoc,
  onRefreshGlobal,
}) => {
  const { actor, activeAgentSessionId, setActiveAgentSessionId, syncSessionOperatorKey } = useSession();

  const [sessions, setSessions] = useState<AgentSessionSummary[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [deletingSessionId, setDeletingSessionId] = useState<string | null>(null);
  const [activeSession, setActiveSession] = useState<AgentSessionDetail | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [examplesOpen, setExamplesOpen] = useState(false);
  const [shortcuts, setShortcuts] = useState<PersonalShortcutRecord[]>([]);
  const [personalMemories, setPersonalMemories] = useState<AgentSavedMemory[]>([]);
  const [savingMemoryRunId, setSavingMemoryRunId] = useState<string | null>(null);
  const [savedMemoryByRun, setSavedMemoryByRun] = useState<Record<string, { memoryId: string; notice: string }>>({});
  const [memoryErrorByRun, setMemoryErrorByRun] = useState<Record<string, string>>({});

  // Composer state
  const [input, setInput] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [readOnlyMode, setReadOnlyMode] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [sendBusy, setSendBusy] = useState(false);
  const [stopBusyRunId, setStopBusyRunId] = useState<string | null>(null);
  const [clarifyBusyRunId, setClarifyBusyRunId] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState("");
  const [connectionState, setConnectionState] = useState<"streaming" | "reconnecting" | "polling" | "closed">("closed");
  const [visualNotices, setVisualNotices] = useState<{ id: string; tone: "err" | "info"; text: string }[]>([]);

  // Right canvas on-demand visibility
  const [canvasOpen, setCanvasOpen] = useState(false);
  const [canvasKind, setCanvasKind] = useState<"quote" | "result" | "draft">("quote");
  const [downloadingExportId, setDownloadingExportId] = useState<string | null>(null);
  const [exportErrorByRun, setExportErrorByRun] = useState<Record<string, string>>({});
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [verifyBusy, setVerifyBusy] = useState(false);
  const [confirmError, setConfirmError] = useState("");
  const [confirmNotice, setConfirmNotice] = useState("");
  const lastAutoOpenedQuoteVersionRef = useRef<string>("");
  const lastAutoOpenedResultKeyRef = useRef<string>("");
  const lastAutoOpenedDraftKeyRef = useRef<string>("");

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const composerInputRef = useRef<HTMLTextAreaElement | null>(null);
  const isComposingRef = useRef<boolean>(false);
  const lastCompositionEndRef = useRef<number>(0);
  const feedEndRef = useRef<HTMLDivElement | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const streamingRunIdRef = useRef<string | null>(null);

  // Align shared session storage key with real ERP session operator when present
  useEffect(() => {
    if (authInfo?.operator) {
      syncSessionOperatorKey(authInfo.operator);
    }
  }, [authInfo?.operator, syncSessionOperatorKey]);

  const stopActiveStream = useCallback(() => {
    if (streamAbortRef.current) {
      streamAbortRef.current.abort();
      streamAbortRef.current = null;
    }
    streamingRunIdRef.current = null;
    setConnectionState("closed");
  }, []);

  useEffect(() => {
    return () => stopActiveStream();
  }, [stopActiveStream]);

  // Listen for visual execution state feedback from the ERPNext parent bridge
  useEffect(() => {
    const onVisualState = (evt: MessageEvent) => {
      if (evt.origin !== window.location.origin) return;
      if (evt.data?.type !== "erp:visual_state" || !evt.data.data) return;
      const st = evt.data.data as { failed?: boolean; error?: string; awaitingConfirm?: boolean };
      if (st.failed && st.error) {
        setVisualNotices((prev) => [
          ...prev,
          { id: `vf-${Date.now()}`, tone: "err", text: `⚠ ERP 页面联动中止：${st.error}` },
        ]);
      } else if (st.awaitingConfirm) {
        setVisualNotices((prev) => [
          ...prev,
          { id: `vc-${Date.now()}`, tone: "info", text: "左侧 ERP 表单已填入草稿明细，等待您核对后手工确认。" },
        ]);
      }
    };
    window.addEventListener("message", onVisualState);
    return () => window.removeEventListener("message", onVisualState);
  }, []);

  // Listen for parent ERPNext page_action_result feedback (Batch D open_erp_view / unsaved protection / human takeover)
  useEffect(() => {
    const onPageActionResult = (evt: MessageEvent) => {
      if (evt.origin !== window.location.origin) return;
      if (!evt.data || evt.data.type !== "erp:page_action_result" || !evt.data.data) return;
      const d = evt.data.data as {
        callId?: string;
        runId?: string;
        action?: string;
        status?: "navigated" | "blocked_unsaved" | "human_takeover" | "failed";
        detail?: string;
      };
      const targetRunId = d.runId || activeSession?.runs?.[activeSession.runs.length - 1]?.runId;
      const status = d.status || "navigated";
      if (!targetRunId) return;

      void apiClient
        .sendAgentPageFeedback(
          targetRunId,
          {
            callId: d.callId,
            action: d.action || "open_erp_view",
            status,
            detail: d.detail,
          },
          actor,
        )
        .then((res) => {
          if (res.event) {
            setActiveSession((prev) => {
              if (!prev) return prev;
              return {
                ...prev,
                runs: (prev.runs || []).map((r) =>
                  r.runId === targetRunId
                    ? { ...r, events: dedupeAndSortEvents([...(r.events || []), res.event!]) }
                    : r,
                ),
              };
            });
          }
        })
        .catch(() => {
          // Locally reflect page feedback even if network temporarily unavailable
          const fallbackEvt: AgentRunEvent = {
            runId: targetRunId,
            seq: Date.now(),
            timestamp: new Date().toISOString(),
            timestampMs: Date.now(),
            type: "page_action",
            callId: d.callId,
            payload: { action: d.action || "open_erp_view", status, detail: d.detail || "" },
          };
          setActiveSession((prev) => {
            if (!prev) return prev;
            return {
              ...prev,
              runs: (prev.runs || []).map((r) =>
                r.runId === targetRunId ? { ...r, events: [...(r.events || []), fallbackEvt] } : r,
              ),
            };
          });
        });
    };
    window.addEventListener("message", onPageActionResult);
    return () => window.removeEventListener("message", onPageActionResult);
  }, [activeSession, actor]);

  // Load current user's personal shortcuts & saved task memories
  const loadPersonalMemories = useCallback(async () => {
    const [scRes, memRes] = await Promise.all([
      apiClient.listPersonalShortcuts(actor).catch(() => []),
      apiClient.listAgentMemories(actor).catch(() => null),
    ]);
    setShortcuts(scRes);
    if (memRes && Array.isArray(memRes.personal)) {
      setPersonalMemories(memRes.personal);
    } else {
      setPersonalMemories([]);
    }
  }, [actor]);

  useEffect(() => {
    void loadPersonalMemories();
  }, [loadPersonalMemories]);

  const mergedPersonalMemories = useMemo(() => {
    const seen = new Set<string>();
    const items: { id: string; title: string; promptTemplate: string; useCount: number }[] = [];
    for (const mem of personalMemories) {
      const key = mem.memoryId || mem.id || mem.promptTemplate;
      if (!key || seen.has(key)) continue;
      seen.add(key);
      items.push({
        id: key,
        title: mem.title,
        promptTemplate: mem.promptTemplate,
        useCount: mem.useCount || 0,
      });
    }
    for (const sc of shortcuts) {
      const key = sc.id || sc.promptTemplate;
      if (!key || seen.has(key) || seen.has(sc.promptTemplate)) continue;
      seen.add(key);
      items.push({
        id: key,
        title: sc.title,
        promptTemplate: sc.promptTemplate,
        useCount: sc.useCount || 0,
      });
    }
    return items;
  }, [personalMemories, shortcuts]);

  const handleSaveRunMemory = useCallback(
    async (run: AgentRunDetail) => {
      if (!activeSession || savingMemoryRunId) return;
      setSavingMemoryRunId(run.runId);
      setMemoryErrorByRun((prev) => ({ ...prev, [run.runId]: "" }));
      try {
        const rawPrompt = (run.userMessage || activeSession.title || "").trim();
        const cleanTitle =
          rawPrompt.replace(/^\[附件：[^\]]+\]\s*/, "").slice(0, 24) || activeSession.title || "常用操作记忆";
        const saved = await apiClient.saveAgentSessionMemory(
          activeSession.sessionId,
          {
            title: cleanTitle,
            promptTemplate: rawPrompt || cleanTitle,
            runId: run.runId,
          },
          actor,
        );
        setSavedMemoryByRun((prev) => ({
          ...prev,
          [run.runId]: {
            memoryId: saved.memoryId,
            notice: "已保存为操作记忆，后续同类任务将自动按此步骤提效执行",
          },
        }));
        await loadPersonalMemories();
      } catch (err) {
        setMemoryErrorByRun((prev) => ({
          ...prev,
          [run.runId]: err instanceof Error ? err.message : "保存操作记忆失败，请稍后重试。",
        }));
      } finally {
        setSavingMemoryRunId(null);
      }
    },
    [activeSession, actor, loadPersonalMemories, savingMemoryRunId],
  );

  const handleOpenErpView = useCallback(
    (pa: TimelinePageAction) => {
      const targetRunId = pa.runId || activeSession?.runs?.[activeSession.runs.length - 1]?.runId || "";
      const isEmbedded = typeof window !== "undefined" && window.parent && window.parent !== window;
      if (isEmbedded) {
        try {
          window.parent.postMessage(
            {
              type: "erp:open_erp_view",
              callId: pa.callId || "",
              runId: targetRunId,
              targetKind: pa.targetKind || (pa.docname ? "document" : "list"),
              doctype: pa.doctype || "",
              docname: pa.docname || "",
              erpRoute: pa.erpRoute,
              protectUnsaved: pa.protectUnsaved !== false,
            },
            window.location.origin,
          );
          return;
        } catch {
          // Fall through to standalone preview
        }
      }
      if (pa.docname) {
        onPreviewDoc({
          docType: (pa.doctype || "sales_order").toLowerCase().replace(/\s+/g, "_"),
          docId: pa.docname,
          label: pa.docname,
        });
      }
      if (targetRunId) {
        void apiClient
          .sendAgentPageFeedback(
            targetRunId,
            {
              callId: pa.callId,
              action: pa.action || "open_erp_view",
              status: "navigated",
              detail: pa.docname
                ? `已在工作台打开单据 ${pa.docname} 预览，正式审批或过账请在原 ERP 页面办理。`
                : "独立工作台已提示目标入口，请在原 ERP 页面办理。",
            },
            actor,
          )
          .then((res) => {
            if (res.event) {
              setActiveSession((prev) => {
                if (!prev) return prev;
                return {
                  ...prev,
                  runs: (prev.runs || []).map((r) =>
                    r.runId === targetRunId
                      ? { ...r, events: dedupeAndSortEvents([...(r.events || []), res.event!]) }
                      : r,
                  ),
                };
              });
            }
          })
          .catch(() => {});
      }
    },
    [activeSession, actor, onPreviewDoc],
  );

  const loadSessionsList = useCallback(async () => {
    setSessionsLoading(true);
    try {
      const list = await apiClient.listAgentSessions(actor);
      setSessions(list);
      return list;
    } catch {
      setSessions([]);
      return [];
    } finally {
      setSessionsLoading(false);
    }
  }, [actor]);

  const attachStreamToRun = useCallback(
    async (
      runId: string,
      opts: { sessionId: string; afterSeq: number; streamUrl?: string; pollUrl?: string },
    ) => {
      if (streamingRunIdRef.current === runId) return;
      stopActiveStream();
      const ctrl = new AbortController();
      streamAbortRef.current = ctrl;
      streamingRunIdRef.current = runId;

      const applyEventToRun = (evt: AgentRunEvent) => {
        setActiveSession((prev) => {
          if (!prev || prev.sessionId !== opts.sessionId) return prev;
          const nextRuns = (prev.runs || []).map((r) => {
            if (r.runId !== runId) return r;
            const mergedEvents = dedupeAndSortEvents([...(r.events || []), evt]);
            const reduced = reduceAgentRunEvents(mergedEvents, {
              baseTiming: evt.timing || r.timing,
              executionMode: r.executionMode,
              runStatus: r.status,
              initialReply: r.finalReply,
              initialWorkingQuote: r.workingQuote,
              initialWorkingResult: r.workingResult,
              initialWorkingDraft: r.workingDraft,
              initialPendingConfirmation: r.pendingConfirmation,
              initialWriteVerification: r.writeVerification,
              initialExports: r.exports,
              initialClarification: r.pendingClarification,
              initialStopSummary: r.stopSummary,
              initialSources: r.sources,
            });
            return {
              ...r,
              status: reduced.status,
              executionMode: reduced.executionMode,
              events: mergedEvents,
              timing: reduced.timing,
              finalReply: reduced.replyText || r.finalReply,
              workingQuote: reduced.workingQuote || r.workingQuote,
              workingResult: reduced.workingResult || r.workingResult,
              workingDraft: reduced.workingDraft || r.workingDraft,
              pendingConfirmation: reduced.pendingConfirmation ?? r.pendingConfirmation,
              writeVerification: reduced.writeVerification ?? r.writeVerification,
              exports: reduced.exports.length > 0 ? reduced.exports : r.exports,
              pendingClarification: reduced.pendingClarification,
              stopSummary: reduced.stopSummary || r.stopSummary,
              sources: reduced.sources.length > 0 ? reduced.sources : r.sources,
            };
          });
          const updatedRun = nextRuns.find((r) => r.runId === runId);
          return {
            ...prev,
            runs: nextRuns,
            workingQuote: updatedRun?.workingQuote || prev.workingQuote,
            workingResult: updatedRun?.workingResult || prev.workingResult,
            workingDraft: updatedRun?.workingDraft || prev.workingDraft,
            pendingConfirmation: updatedRun?.pendingConfirmation ?? prev.pendingConfirmation,
            writeVerification: updatedRun?.writeVerification ?? prev.writeVerification,
            exports: updatedRun?.exports?.length ? updatedRun.exports : prev.exports,
            pendingClarification: updatedRun?.pendingClarification ?? prev.pendingClarification,
          };
        });
      };

      try {
        await apiClient.streamAgentRunEvents({
          runId,
          actor,
          afterSeq: opts.afterSeq,
          streamUrl: opts.streamUrl,
          pollUrl: opts.pollUrl,
          signal: ctrl.signal,
          onEvent: applyEventToRun,
          onConnectionState: setConnectionState,
        });
      } finally {
        if (streamingRunIdRef.current === runId) {
          streamingRunIdRef.current = null;
          streamAbortRef.current = null;
        }
        // Re-fetch authoritative session detail when run settles (without re-executing anything!)
        if (!ctrl.signal.aborted) {
          try {
            const refreshed = await apiClient.getAgentSession(opts.sessionId, actor);
            setActiveSession(refreshed);
            await loadSessionsList();
            await onRefreshGlobal?.();
          } catch {
            // Keep locally accumulated events if refresh temporarily fails
          }
        }
      }
    },
    [actor, loadSessionsList, onRefreshGlobal, stopActiveStream],
  );

  const loadSessionDetail = useCallback(
    async (sessionId: string) => {
      setErrorBanner("");
      try {
        const detail = await apiClient.getAgentSession(sessionId, actor);
        // Hydrate any historical runs whose events array was omitted in session summary
        const hydratedRuns = await Promise.all(
          (detail.runs || []).map(async (r) => {
            if (Array.isArray(r.events)) return r;
            try {
              return await apiClient.getAgentRun(r.runId, actor);
            } catch {
              return { ...r, events: [] };
            }
          }),
        );
        const fullDetail: AgentSessionDetail = { ...detail, runs: hydratedRuns };
        setActiveSession(fullDetail);
        setReadOnlyMode(Boolean(fullDetail.readOnly ?? fullDetail.constraints?.readOnly));

        // Resume SSE cleanly if the latest run is still active (refresh / switch entry never re-sends prompt!)
        const latestRun = hydratedRuns.length > 0 ? hydratedRuns[hydratedRuns.length - 1] : null;
        if (latestRun && isRunActive(latestRun.status)) {
          const maxSeq = (latestRun.events || []).reduce((acc, e) => Math.max(acc, e.seq || 0), 0);
          void attachStreamToRun(latestRun.runId, {
            sessionId: fullDetail.sessionId,
            afterSeq: maxSeq,
            streamUrl: latestRun.streamUrl,
            pollUrl: latestRun.pollUrl,
          });
        } else {
          stopActiveStream();
        }
      } catch (err) {
        // If session belongs to another user or was deleted, clear stale shared session id
        setActiveSession(null);
        setActiveAgentSessionId(null, { broadcast: false });
        setErrorBanner(err instanceof Error ? err.message : "无法读取该会话（可能无访问权限或已失效）。");
      }
    },
    [actor, attachStreamToRun, setActiveAgentSessionId, stopActiveStream],
  );

  // On actor change: clear previous user's state & reload this actor's sessions
  useEffect(() => {
    stopActiveStream();
    setActiveSession(null);
    setCanvasOpen(false);
    setExportErrorByRun({});
    setSavedMemoryByRun({});
    setMemoryErrorByRun({});
    setErrorBanner("");
    void loadSessionsList();
  }, [actor, loadSessionsList, stopActiveStream]);

  // Whenever shared activeAgentSessionId changes (e.g. synced across tabs or embedded host), load it
  useEffect(() => {
    if (!activeAgentSessionId) {
      if (activeSession !== null) {
        stopActiveStream();
        setActiveSession(null);
        setCanvasOpen(false);
      }
      return;
    }
    if (activeSession?.sessionId === activeAgentSessionId) return;
    void loadSessionDetail(activeAgentSessionId);
  }, [activeAgentSessionId, activeSession, loadSessionDetail, stopActiveStream]);

  // Compute latest working quote, structured cross-business result & exports across session & runs
  const currentWorkingQuote = useMemo(() => {
    if (!activeSession) return null;
    for (let i = (activeSession.runs || []).length - 1; i >= 0; i -= 1) {
      const wq = activeSession.runs[i].workingQuote;
      if (wq) return wq;
    }
    return activeSession.workingQuote || null;
  }, [activeSession]);

  const currentWorkingResult = useMemo(() => {
    if (!activeSession) return null;
    for (let i = (activeSession.runs || []).length - 1; i >= 0; i -= 1) {
      const wr = activeSession.runs[i].workingResult;
      if (wr) return wr;
    }
    return activeSession.workingResult || null;
  }, [activeSession]);

  const currentWorkingDraft = useMemo(() => {
    if (!activeSession) return null;
    for (let i = (activeSession.runs || []).length - 1; i >= 0; i -= 1) {
      const wd = activeSession.runs[i].workingDraft;
      if (wd) return wd;
    }
    return activeSession.workingDraft || null;
  }, [activeSession]);

  const currentPendingConfirmation = useMemo(() => {
    if (!activeSession) return null;
    for (let i = (activeSession.runs || []).length - 1; i >= 0; i -= 1) {
      const pc = activeSession.runs[i].pendingConfirmation;
      if (pc) return pc;
    }
    return activeSession.pendingConfirmation || null;
  }, [activeSession]);

  const currentWriteVerification = useMemo(() => {
    if (!activeSession) return null;
    for (let i = (activeSession.runs || []).length - 1; i >= 0; i -= 1) {
      const wv = activeSession.runs[i].writeVerification;
      if (wv) return wv;
    }
    return activeSession.writeVerification || null;
  }, [activeSession]);

  const currentExports = useMemo(() => {
    if (!activeSession) return [];
    const map = new Map<string, AgentExportArtifact>();
    for (const art of activeSession.exports || []) {
      if (art.downloadUrl) map.set(art.exportId || art.downloadUrl, art);
    }
    for (const r of activeSession.runs || []) {
      for (const art of r.exports || []) {
        if (art.downloadUrl) map.set(art.exportId || art.downloadUrl, art);
      }
      for (const art of r.workingResult?.exports || []) {
        if (art.downloadUrl) map.set(art.exportId || art.downloadUrl, art);
      }
    }
    return Array.from(map.values());
  }, [activeSession]);

  const currentSources = useMemo(() => {
    if (!activeSession) return [];
    const list = [...(activeSession.sources || [])];
    for (const r of activeSession.runs || []) {
      for (const s of r.sources || []) list.push(s);
    }
    return list;
  }, [activeSession]);

  // Auto-open right canvas ON DEMAND when a working quote or structured result arrives/updates
  useEffect(() => {
    if (!currentWorkingQuote || !activeSession) return;
    const key = `${activeSession.sessionId}:v${currentWorkingQuote.version}:${currentWorkingQuote.lines.length}`;
    if (lastAutoOpenedQuoteVersionRef.current !== key) {
      lastAutoOpenedQuoteVersionRef.current = key;
      setCanvasKind("quote");
      setCanvasOpen(true);
    }
  }, [currentWorkingQuote, activeSession]);

  useEffect(() => {
    if (!currentWorkingResult || !activeSession) return;
    const key = `${activeSession.sessionId}:${currentWorkingResult.resultRef}:${currentWorkingResult.rows.length}:${currentWorkingResult.exports?.length || 0}`;
    if (lastAutoOpenedResultKeyRef.current !== key) {
      lastAutoOpenedResultKeyRef.current = key;
      setCanvasKind("result");
      setCanvasOpen(true);
    }
  }, [currentWorkingResult, activeSession]);

  useEffect(() => {
    if (!activeSession) return;
    if (!currentWorkingDraft && !currentPendingConfirmation && !currentWriteVerification) return;
    const key = `${activeSession.sessionId}:${currentWorkingDraft?.draftRef || ""}:${currentWorkingDraft?.version || ""}:${currentPendingConfirmation?.confirmationId || ""}:${currentPendingConfirmation?.status || ""}:${currentWriteVerification?.docId || ""}:${currentWriteVerification?.verified ? "1" : "0"}`;
    if (lastAutoOpenedDraftKeyRef.current !== key) {
      lastAutoOpenedDraftKeyRef.current = key;
      setCanvasKind("draft");
      setCanvasOpen(true);
    }
  }, [currentWorkingDraft, currentPendingConfirmation, currentWriteVerification, activeSession]);

  const handleDecideConfirmation = useCallback(
    async (confirmationId: string, decision: "confirm" | "cancel") => {
      if (!activeSession || confirmBusy) return;
      setConfirmBusy(true);
      setConfirmError("");
      setConfirmNotice("");
      try {
        const res = await apiClient.decideAgentConfirmation(confirmationId, { decision }, actor);
        setConfirmNotice(
          res.message ||
            (decision === "cancel"
              ? "已取消本次保存，ERP 零写入。"
              : res.readBackVerified
                ? `草稿 ${res.docId} 已保存并通过 ERP 原生回读核验。`
                : "写入结果待核实，请先检查原单。"),
        );
        const refreshed = await apiClient.getAgentSession(activeSession.sessionId, actor);
        setActiveSession(refreshed);
        await loadSessionsList();
        await onRefreshGlobal?.();
      } catch (err) {
        setConfirmError(err instanceof Error ? err.message : "提交确认决策失败，请稍后重试。");
      } finally {
        setConfirmBusy(false);
      }
    },
    [activeSession, actor, confirmBusy, loadSessionsList, onRefreshGlobal],
  );

  const handleVerifyBilingual = useCallback(
    async (payload: { rowIds: string[]; bilingualConfirmed: boolean }) => {
      if (!activeSession || verifyBusy) return;
      setVerifyBusy(true);
      setConfirmError("");
      setConfirmNotice("");
      try {
        await apiClient.verifyAgentSessionRows(activeSession.sessionId, payload, actor);
        setConfirmNotice("已完成英文原单标准中文品名人工核对，现在可以确认保存草稿。");
        const refreshed = await apiClient.getAgentSession(activeSession.sessionId, actor);
        setActiveSession(refreshed);
      } catch (err) {
        setConfirmError(err instanceof Error ? err.message : "记录中英品名核对失败。");
      } finally {
        setVerifyBusy(false);
      }
    },
    [activeSession, actor, verifyBusy],
  );

  const handleContinueEdit = useCallback(() => {
    setConfirmNotice("请在下方输入框说明修改内容（例如改数量或单价）；修改后旧确认将自动失效，零写入。");
    composerInputRef.current?.focus();
  }, []);

  const handleDownloadExportForRun = useCallback(
    async (runId: string, artifact: AgentExportArtifact) => {
      setDownloadingExportId(artifact.exportId);
      setExportErrorByRun((prev) => ({ ...prev, [runId]: "" }));
      try {
        await apiClient.downloadAgentExport(artifact.downloadUrl, artifact.filename, actor);
      } catch (err) {
        setExportErrorByRun((prev) => ({
          ...prev,
          [runId]: err instanceof Error ? err.message : "无权下载该导出文件。",
        }));
      } finally {
        setDownloadingExportId(null);
      }
    },
    [actor],
  );

  // Auto-scroll chat feed on new runs/events
  const totalEventsCount = useMemo(
    () => (activeSession?.runs || []).reduce((sum, r) => sum + (r.events?.length || 0), 0),
    [activeSession],
  );
  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [activeSession?.runs?.length, totalEventsCount]);

  const handleNewSession = () => {
    stopActiveStream();
    setActiveSession(null);
    setActiveAgentSessionId(null);
    setCanvasOpen(false);
    setReadOnlyMode(false);
    setSelectedFile(null);
    setExportErrorByRun({});
    setSavedMemoryByRun({});
    setMemoryErrorByRun({});
    setConfirmError("");
    setConfirmNotice("");
    setErrorBanner("");
    lastAutoOpenedQuoteVersionRef.current = "";
    lastAutoOpenedResultKeyRef.current = "";
    lastAutoOpenedDraftKeyRef.current = "";
  };

  const handleDeleteSession = async (sessionId: string) => {
    if (deletingSessionId) return;
    setDeletingSessionId(sessionId);
    setErrorBanner("");
    try {
      await apiClient.deleteAgentSession(sessionId, actor);
      setSessions((prev) => prev.filter((item) => item.sessionId !== sessionId));
      if (activeSession?.sessionId === sessionId || activeAgentSessionId === sessionId) {
        handleNewSession();
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "删除会话失败，请稍后重试。");
    } finally {
      setDeletingSessionId(null);
    }
  };

  const handleToggleReadOnly = async (nextVal: boolean) => {
    setReadOnlyMode(nextVal);
    if (activeSession) {
      try {
        const updated = await apiClient.updateAgentSession(activeSession.sessionId, { readOnly: nextVal }, actor);
        setActiveSession((prev) =>
          prev
            ? {
                ...prev,
                readOnly: updated.readOnly ?? updated.constraints?.readOnly ?? nextVal,
                constraints: updated.constraints ?? { readOnly: nextVal },
              }
            : updated,
        );
      } catch {
        // Local toggle still sent on next run
      }
    }
  };

  const startConversationTurn = async (textToSend: string, fileToSend: File | null) => {
    const cleanText = textToSend.trim();
    if (!cleanText && !fileToSend) return;
    setSendBusy(true);
    setErrorBanner("");

    try {
      let targetSession = activeSession;
      if (!targetSession) {
        const created = await apiClient.createAgentSession(
          {
            title: cleanText ? cleanText.slice(0, 28) : fileToSend?.name || "新业务会话",
            pageContext: erpContext ? (erpContext as unknown as Record<string, unknown>) : null,
            readOnly: readOnlyMode,
          },
          actor,
        );
        targetSession = { ...created, runs: created.runs || [], attachments: created.attachments || [] };
        setActiveSession(targetSession);
        setActiveAgentSessionId(created.sessionId);
      }

      const startRes = await apiClient.startAgentRun(
        targetSession.sessionId,
        {
          message: cleanText || `请解析并核对上传的附件：${fileToSend?.name || ""}`,
          readOnly: readOnlyMode,
          pageContext: erpContext ? (erpContext as unknown as Record<string, unknown>) : null,
          file: fileToSend,
        },
        actor,
      );

      // Optimistically insert the new run so UI immediately shows "已接收" before first SSE frame
      const optimisticRun: AgentRunDetail = {
        runId: startRes.runId,
        sessionId: startRes.sessionId,
        operator: authInfo?.operator || actor.operator,
        userMessage: fileToSend
          ? `[附件：${fileToSend.name}]${cleanText ? ` ${cleanText}` : ""}`
          : cleanText,
        status: startRes.status || "queued",
        executionMode: startRes.executionMode || "deterministic",
        readOnly: readOnlyMode,
        streamUrl: startRes.streamUrl,
        pollUrl: startRes.pollUrl,
        events: [],
        timing: startRes.timing,
        finalReply: "",
        workingQuote: null,
        pendingClarification: null,
        sources: [],
      };

      setActiveSession((prev) => {
        const base = prev && prev.sessionId === startRes.sessionId ? prev : targetSession!;
        const exists = (base.runs || []).some((r) => r.runId === startRes.runId);
        return {
          ...base,
          runs: exists ? base.runs : [...(base.runs || []), optimisticRun],
        };
      });

      void loadSessionsList();
      void attachStreamToRun(startRes.runId, {
        sessionId: startRes.sessionId,
        afterSeq: 0,
        streamUrl: startRes.streamUrl,
        pollUrl: startRes.pollUrl,
      });
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "发送请求失败，请检查网络或权限后重试。");
    } finally {
      setSendBusy(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (sendBusy) return;
    const text = input;
    const file = selectedFile;
    if (!text.trim() && !file) return;
    setInput("");
    setSelectedFile(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
    await startConversationTurn(text, file);
  };

  const handleStopRun = async (runId: string) => {
    setStopBusyRunId(runId);
    try {
      const stopRes = await apiClient.stopAgentRun(runId, actor);
      stopActiveStream();
      setActiveSession((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          runs: (prev.runs || []).map((r) =>
            r.runId === runId
              ? {
                  ...r,
                  status: "stopped",
                  stopSummary: stopRes,
                  timing: stopRes.timing || r.timing,
                }
              : r,
          ),
        };
      });
      await loadSessionsList();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "停止执行失败");
    } finally {
      setStopBusyRunId(null);
    }
  };

  const handleClarifyRun = async (
    runId: string,
    payload: { selections: Record<string, string>; message: string },
  ) => {
    if (!activeSession) return;
    setClarifyBusyRunId(runId);
    setErrorBanner("");
    try {
      const res = await apiClient.clarifyAgentRun(runId, payload, actor);
      const clarifyRun: AgentRunDetail = {
        runId: res.runId,
        sessionId: res.sessionId,
        operator: authInfo?.operator || actor.operator,
        userMessage:
          payload.message ||
          `已确认歧义选项：${Object.entries(payload.selections)
            .map(([, v]) => v)
            .join("、")}`,
        status: res.status || "running",
        executionMode: res.executionMode || "deterministic",
        readOnly: readOnlyMode,
        streamUrl: res.streamUrl,
        pollUrl: res.pollUrl,
        events: [],
        timing: res.timing,
        finalReply: "",
        workingQuote: null,
        pendingClarification: null,
        sources: [],
      };
      setActiveSession((prev) => {
        if (!prev) return prev;
        const clearedPrev = (prev.runs || []).map((r) =>
          r.runId === runId ? { ...r, pendingClarification: null } : r,
        );
        const exists = clearedPrev.some((r) => r.runId === res.runId);
        return {
          ...prev,
          pendingClarification: null,
          runs: exists ? clearedPrev : [...clearedPrev, clarifyRun],
        };
      });
      void attachStreamToRun(res.runId, {
        sessionId: res.sessionId,
        afterSeq: 0,
        streamUrl: res.streamUrl,
        pollUrl: res.pollUrl,
      });
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "提交澄清补充失败");
    } finally {
      setClarifyBusyRunId(null);
    }
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (let i = 0; i < items.length; i += 1) {
      const f = items[i].getAsFile();
      if (f) {
        setSelectedFile(f);
        break;
      }
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragActive(false);
    const f = e.dataTransfer?.files?.[0];
    if (f) setSelectedFile(f);
  };

  const runs = activeSession?.runs || [];
  const hasRunningTurn = runs.some((r) => isRunActive(r.status));
  const erpCtxLabel =
    erpContext && (erpContext.doctype || erpContext.docname)
      ? `${erpContext.doctype}${erpContext.docname ? ` · ${erpContext.docname}` : ""}`
      : "";
  const hasDraftCanvas = Boolean(currentWorkingDraft || currentPendingConfirmation || currentWriteVerification);
  const hasAnyCanvasArtifact = Boolean(currentWorkingQuote || currentWorkingResult || hasDraftCanvas);
  const effectiveCanvasKind: "quote" | "result" | "draft" =
    canvasKind === "draft" && hasDraftCanvas
      ? "draft"
      : canvasKind === "result" && currentWorkingResult
        ? "result"
        : canvasKind === "quote" && currentWorkingQuote
          ? "quote"
          : hasDraftCanvas
            ? "draft"
            : currentWorkingResult
              ? "result"
              : "quote";
  const showRightCanvas = canvasOpen && hasAnyCanvasArtifact;

  return (
    <div
      className={`agent-v21-shell ${showRightCanvas ? "with-canvas" : ""} ${sidebarCollapsed ? "sidebar-collapsed" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragActive(true);
      }}
      onDragLeave={() => setDragActive(false)}
      onDrop={handleDrop}
    >
      {/* Left: Collapsible session list */}
      <AgentSessionSidebar
        sessions={sessions}
        activeSessionId={activeSession?.sessionId || activeAgentSessionId}
        collapsed={sidebarCollapsed}
        loading={sessionsLoading}
        deletingSessionId={deletingSessionId}
        onToggleCollapse={() => setSidebarCollapsed((v) => !v)}
        onNewSession={handleNewSession}
        onSelectSession={(id) => {
          setActiveAgentSessionId(id);
        }}
        onDeleteSession={handleDeleteSession}
      />

      {/* Center: Continuous conversation + fixed bottom composer */}
      <section className={`panel agent-chat-column ${dragActive ? "drag-active" : ""}`}>
        <div className="panel-header agent-chat-topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
            <h2 style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {activeSession?.title || "智能 ERP 对话助手"}
            </h2>
            {readOnlyMode && <span className="badge warn">仅查询（禁止写入）</span>}
            {connectionState === "polling" && <span className="meta-tag warn">增量轮询同步中</span>}
            {connectionState === "reconnecting" && <span className="meta-tag warn">正在断线重连...</span>}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            {hasDraftCanvas && (
              <button
                type="button"
                className={`btn ${canvasOpen && effectiveCanvasKind === "draft" ? "primary" : ""}`}
                style={{ padding: "4px 10px", fontSize: 12 }}
                onClick={() => {
                  if (canvasOpen && effectiveCanvasKind === "draft") {
                    setCanvasOpen(false);
                  } else {
                    setCanvasKind("draft");
                    setCanvasOpen(true);
                  }
                }}
              >
                {canvasOpen && effectiveCanvasKind === "draft"
                  ? "收起草稿与确认"
                  : currentPendingConfirmation?.status === "pending"
                    ? "草稿与确认（待确认）"
                    : currentWriteVerification?.verified
                      ? "已核验草稿"
                      : "草稿与确认"}
              </button>
            )}
            {currentWorkingResult && (
              <button
                type="button"
                className={`btn ${canvasOpen && effectiveCanvasKind === "result" ? "primary" : ""}`}
                style={{ padding: "4px 10px", fontSize: 12 }}
                onClick={() => {
                  if (canvasOpen && effectiveCanvasKind === "result") {
                    setCanvasOpen(false);
                  } else {
                    setCanvasKind("result");
                    setCanvasOpen(true);
                  }
                }}
              >
                {canvasOpen && effectiveCanvasKind === "result"
                  ? "收起核对明细"
                  : `核对明细 (${currentWorkingResult.rows.length} 行)`}
              </button>
            )}
            {currentWorkingQuote && (
              <button
                type="button"
                className={`btn ${canvasOpen && effectiveCanvasKind === "quote" ? "primary" : ""}`}
                style={{ padding: "4px 10px", fontSize: 12 }}
                onClick={() => {
                  if (canvasOpen && effectiveCanvasKind === "quote") {
                    setCanvasOpen(false);
                  } else {
                    setCanvasKind("quote");
                    setCanvasOpen(true);
                  }
                }}
              >
                {canvasOpen && effectiveCanvasKind === "quote"
                  ? "收起试算工作稿"
                  : `报价试算 (v${currentWorkingQuote.version})`}
              </button>
            )}
          </div>
        </div>

        <div className="panel-body agent-chat-body">
          {errorBanner && (
            <div className="alert-box err" style={{ marginBottom: 12 }}>
              {errorBanner}
            </div>
          )}

          {runs.length === 0 ? (
            <div className="agent-empty-state">
              <h3>直接说你要完成的事</h3>
              <p>
                可直接输入业务目标、粘贴或拖入询价表 / 订单文件 / 截图，或引用当前 ERP 页面单据。助手将按当前账号授权自主查资料、核对价格与库存，并全程展示实时过程与依据。
              </p>
              <div style={{ marginTop: 12 }}>
                <button
                  type="button"
                  className="btn"
                  style={{ fontSize: 12.5 }}
                  aria-expanded={examplesOpen}
                  onClick={() => setExamplesOpen((v) => !v)}
                >
                  {examplesOpen ? "收起快捷示例 ▴" : "查看快捷示例 ▾"}
                </button>
                {examplesOpen && (
                  <div className="agent-example-list agent-example-groups">
                    {mergedPersonalMemories.length > 0 && (
                      <div className="agent-example-group">
                        <div className="agent-example-group-title">★ 我的操作记忆</div>
                        <div className="quick-chips">
                          {mergedPersonalMemories.map((mem) => (
                            <button
                              key={mem.id}
                              type="button"
                              className="chip-btn"
                              style={{ borderColor: "var(--ok)", color: "var(--ok)" }}
                              disabled={sendBusy}
                              title={`操作记忆（已复用 ${mem.useCount} 次）：${mem.promptTemplate}`}
                              onClick={() => {
                                setExamplesOpen(false);
                                void startConversationTurn(mem.promptTemplate, null);
                              }}
                            >
                              ★ {mem.title}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                    <div className="agent-example-group">
                      {mergedPersonalMemories.length > 0 && (
                        <div className="agent-example-group-title">快捷示例</div>
                      )}
                      <div className="quick-chips">
                        {EXAMPLE_PROMPTS.map((sample) => (
                          <button
                            key={sample}
                            type="button"
                            className="chip-btn"
                            disabled={sendBusy}
                            onClick={() => {
                              setExamplesOpen(false);
                              void startConversationTurn(sample, null);
                            }}
                          >
                            {sample}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="chat-feed">
              {runs.map((run) => {
                const replyContent = run.finalReply?.trim();
                const isStreamingThisRun = streamingRunIdRef.current === run.runId;
                return (
                  <React.Fragment key={run.runId}>
                    {run.userMessage && <div className="msg user">{run.userMessage}</div>}
                    <div className="agent-assistant-turn">
                      <AgentRunTimeline
                        run={run}
                        disconnected={isStreamingThisRun && connectionState === "reconnecting"}
                        stopBusy={stopBusyRunId === run.runId}
                        clarifyBusy={clarifyBusyRunId === run.runId}
                        onStopRun={handleStopRun}
                        onSubmitClarification={handleClarifyRun}
                        onPreviewDoc={onPreviewDoc}
                        onOpenErpView={handleOpenErpView}
                        onDecideConfirmation={(cid, dec) => void handleDecideConfirmation(cid, dec)}
                        onContinueEdit={handleContinueEdit}
                        confirmBusy={confirmBusy}
                        onOpenWorkingDraft={
                          run.workingDraft || run.pendingConfirmation || run.writeVerification || hasDraftCanvas
                            ? () => {
                                setCanvasKind("draft");
                                setCanvasOpen(true);
                              }
                            : undefined
                        }
                        onDownloadExport={(art) => void handleDownloadExportForRun(run.runId, art)}
                        downloadingExportId={downloadingExportId}
                        exportError={exportErrorByRun[run.runId] || ""}
                        onSaveAsMemory={() => void handleSaveRunMemory(run)}
                        savingMemory={savingMemoryRunId === run.runId}
                        memorySaved={Boolean(savedMemoryByRun[run.runId])}
                        memoryNotice={savedMemoryByRun[run.runId]?.notice || ""}
                        memoryError={memoryErrorByRun[run.runId] || ""}
                        onOpenWorkingResult={
                          run.workingResult || currentWorkingResult
                            ? () => {
                                setCanvasKind("result");
                                setCanvasOpen(true);
                              }
                            : undefined
                        }
                        onOpenWorkingQuote={
                          run.workingQuote
                            ? () => {
                                setCanvasKind("quote");
                                setCanvasOpen(true);
                              }
                            : undefined
                        }
                      />
                      {replyContent && (
                        <div className="msg assistant agent-final-reply">
                          <RichTextWithDocLinks text={replyContent} onPreview={onPreviewDoc} />
                        </div>
                      )}
                    </div>
                  </React.Fragment>
                );
              })}

              {visualNotices.map((n) => (
                <div key={n.id} className={`msg ${n.tone === "err" ? "error" : "assistant"}`}>
                  {n.text}
                </div>
              ))}
              <div ref={feedEndRef} />
            </div>
          )}
        </div>

        {/* Fixed bottom composer */}
        <form className="chat-composer agent-composer" onSubmit={handleSubmit}>
          {/* Context tags, attachments, read-only toggle & collapsible examples */}
          <div className="agent-composer-toolbar">
            <label className="perm-check-label agent-readonly-pill">
              <input
                type="checkbox"
                checked={readOnlyMode}
                onChange={(e) => void handleToggleReadOnly(e.target.checked)}
              />
              <span>仅查询（禁止写入）</span>
            </label>

            {erpCtxLabel && (
              <span className="badge ok" title="切换 ERP 页面不会更换当前会话，仅作为可引用上下文">
                当前单据：{erpCtxLabel}
              </span>
            )}

            {(activeSession?.attachments || []).slice(-3).map((att) => (
              <span key={att.id} className="meta-tag brand">
                📎 {att.filename}
              </span>
            ))}

            {runs.length > 0 && (
              <button
                type="button"
                className="chip-btn"
                style={{ marginLeft: "auto" }}
                aria-expanded={examplesOpen}
                onClick={() => setExamplesOpen((v) => !v)}
              >
                {examplesOpen ? "收起示例 ▴" : "示例 ▾"}
              </button>
            )}
          </div>

          {runs.length > 0 && examplesOpen && (
            <div className="agent-example-groups">
              {mergedPersonalMemories.length > 0 && (
                <div className="agent-example-group">
                  <div className="agent-example-group-title">★ 我的操作记忆</div>
                  <div className="quick-chips">
                    {mergedPersonalMemories.map((mem) => (
                      <button
                        key={mem.id}
                        type="button"
                        className="chip-btn"
                        style={{ borderColor: "var(--ok)", color: "var(--ok)" }}
                        disabled={sendBusy || hasRunningTurn}
                        title={`操作记忆（已复用 ${mem.useCount} 次）：${mem.promptTemplate}`}
                        onClick={() => {
                          setExamplesOpen(false);
                          void startConversationTurn(mem.promptTemplate, null);
                        }}
                      >
                        ★ {mem.title}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              <div className="agent-example-group">
                {mergedPersonalMemories.length > 0 && (
                  <div className="agent-example-group-title">快捷示例</div>
                )}
                <div className="quick-chips">
                  {EXAMPLE_PROMPTS.map((sample) => (
                    <button
                      key={sample}
                      type="button"
                      className="chip-btn"
                      disabled={sendBusy || hasRunningTurn}
                      onClick={() => {
                        setExamplesOpen(false);
                        void startConversationTurn(sample, null);
                      }}
                    >
                      {sample}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <input
              ref={fileInputRef}
              type="file"
              accept=".xlsx,.xls,.csv,.pdf,.docx,.txt,.png,.jpg,.jpeg,.webp"
              style={{ display: "none" }}
              onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
            />
            <button
              type="button"
              className="btn"
              style={{ padding: "5px 10px", fontSize: 12 }}
              disabled={sendBusy}
              onClick={() => fileInputRef.current?.click()}
            >
              上传 / 拖入文件
            </button>
            {selectedFile && (
              <>
                <span className="badge brand">待发送：{selectedFile.name}</span>
                <button
                  type="button"
                  className="btn danger"
                  style={{ padding: "4px 8px", fontSize: 12 }}
                  onClick={() => {
                    setSelectedFile(null);
                    if (fileInputRef.current) fileInputRef.current.value = "";
                  }}
                >
                  移除
                </button>
              </>
            )}
          </div>

          <div className="composer-row">
            <textarea
              ref={composerInputRef}
              className="composer-input"
              rows={2}
              placeholder="直接说你要完成的事，支持粘贴/拖入询价表或继续追问..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onPaste={handlePaste}
              onCompositionStart={() => {
                isComposingRef.current = true;
              }}
              onCompositionEnd={() => {
                isComposingRef.current = false;
                lastCompositionEndRef.current = Date.now();
              }}
              onKeyDown={(e) => {
                const nativeEvt = e.nativeEvent as KeyboardEvent;
                const imeActive =
                  nativeEvt.isComposing ||
                  nativeEvt.keyCode === 229 ||
                  e.key === "Process" ||
                  isComposingRef.current ||
                  Date.now() - lastCompositionEndRef.current < 250;
                if (imeActive) return;
                if (e.key === "Enter" && !e.shiftKey && !e.altKey) {
                  e.preventDefault();
                  void handleSubmit(e);
                }
              }}
            />
            <button
              type="submit"
              className="btn primary"
              disabled={sendBusy || (!input.trim() && !selectedFile)}
            >
              {sendBusy ? "发送中..." : "发送"}
            </button>
          </div>
        </form>
      </section>

      {/* Right: On-demand working quote / cross-business result / draft confirmation canvas */}
      {showRightCanvas && (
        <>
          <button
            type="button"
            className="agent-canvas-backdrop"
            aria-label="收起右侧结果画布"
            onClick={() => setCanvasOpen(false)}
          />
          <aside className="agent-right-canvas-wrap" aria-label="右侧结果画布">
            {[Boolean(currentWorkingQuote), Boolean(currentWorkingResult), hasDraftCanvas].filter(Boolean).length >= 2 && (
              <div className="agent-canvas-switcher" role="tablist" aria-label="右侧产物视图切换">
                {currentWorkingQuote && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={effectiveCanvasKind === "quote"}
                    className={`canvas-tab-pill ${effectiveCanvasKind === "quote" ? "active" : ""}`}
                    onClick={() => setCanvasKind("quote")}
                  >
                    报价试算（v{currentWorkingQuote.version}）
                  </button>
                )}
                {currentWorkingResult && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={effectiveCanvasKind === "result"}
                    className={`canvas-tab-pill ${effectiveCanvasKind === "result" ? "active" : ""}`}
                    onClick={() => setCanvasKind("result")}
                  >
                    核对明细（{currentWorkingResult.rows.length} 行）
                  </button>
                )}
                {hasDraftCanvas && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={effectiveCanvasKind === "draft"}
                    className={`canvas-tab-pill ${effectiveCanvasKind === "draft" ? "active" : ""}`}
                    onClick={() => setCanvasKind("draft")}
                  >
                    {currentPendingConfirmation?.status === "pending" ? "草稿与确认（待确认）" : "草稿与确认"}
                  </button>
                )}
              </div>
            )}
            {effectiveCanvasKind === "draft" && hasDraftCanvas ? (
              <AgentDraftConfirmCard
                draft={currentWorkingDraft}
                confirmation={currentPendingConfirmation}
                writeVerification={currentWriteVerification}
                decisionBusy={confirmBusy}
                verifyBusy={verifyBusy}
                decisionError={confirmError}
                decisionNotice={confirmNotice}
                onDecide={(cid, dec) => void handleDecideConfirmation(cid, dec)}
                onContinueEdit={handleContinueEdit}
                onVerifyBilingual={(pl) => void handleVerifyBilingual(pl)}
                onClose={() => setCanvasOpen(false)}
                onPreviewDoc={onPreviewDoc}
              />
            ) : effectiveCanvasKind === "result" && currentWorkingResult ? (
              <AgentResultTableCard
                result={currentWorkingResult}
                exports={currentExports}
                sources={currentSources}
                onClose={() => setCanvasOpen(false)}
                onPreviewDoc={onPreviewDoc}
              />
            ) : currentWorkingQuote ? (
              <AgentWorkingQuoteCard
                quote={currentWorkingQuote}
                sources={currentSources}
                attachments={activeSession?.attachments}
                onClose={() => setCanvasOpen(false)}
                onPreviewDoc={onPreviewDoc}
              />
            ) : null}
          </aside>
        </>
      )}
    </div>
  );
};
