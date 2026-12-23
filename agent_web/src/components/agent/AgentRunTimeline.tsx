import React, { useEffect, useMemo, useRef, useState } from "react";
import type {
  AgentClarificationItem,
  AgentExportArtifact,
  AgentRunDetail,
  AgentSourceRef,
  DocLinkRef,
} from "../../types/api";
import { DocLink } from "../DocLink";
import {
  buildTimingDisplay,
  formatPageActionStatusZh,
  formatSeconds,
  formatToolStatusZh,
  reduceAgentRunEvents,
  type TimelinePageAction,
  type TimelineToolItem,
} from "./timelineModel";

interface AgentRunTimelineProps {
  run: AgentRunDetail;
  disconnected?: boolean;
  compact?: boolean;
  stopBusy?: boolean;
  clarifyBusy?: boolean;
  onStopRun?: (runId: string) => void;
  onSubmitClarification?: (
    runId: string,
    payload: { selections: Record<string, string>; message: string },
  ) => void;
  onPreviewDoc: (ref: DocLinkRef) => void;
  onOpenWorkingQuote?: () => void;
  onOpenWorkingResult?: () => void;
  onOpenWorkingDraft?: () => void;
  onOpenErpView?: (action: TimelinePageAction) => void;
  onDecideConfirmation?: (confirmationId: string, decision: "confirm" | "cancel") => void;
  onContinueEdit?: () => void;
  confirmBusy?: boolean;
  onDownloadExport?: (artifact: AgentExportArtifact) => void;
  downloadingExportId?: string | null;
  exportError?: string;
  onSaveAsMemory?: (runId: string) => void;
  savingMemory?: boolean;
  memorySaved?: boolean;
  memoryNotice?: string;
  memoryError?: string;
}

function toolStatusIcon(status: string): { symbol: string; tone: string } {
  const s = (status || "").toLowerCase();
  if (s === "planned") return { symbol: "·", tone: "muted" };
  if (s === "running") return { symbol: "◌", tone: "running" };
  if (s === "success" || s === "ok" || s === "completed") return { symbol: "✓", tone: "ok" };
  if (s === "empty") return { symbol: "○", tone: "muted" };
  if (s === "clarification" || s === "needs_clarification" || s === "partial" || s === "pending_verification") {
    return { symbol: "⚠", tone: "warn" };
  }
  if (s === "cancelled") return { symbol: "■", tone: "muted" };
  return { symbol: "✕", tone: "danger" };
}

function renderSourceChip(src: AgentSourceRef, idx: number, onPreviewDoc: (ref: DocLinkRef) => void) {
  if (src.docId) {
    return (
      <span key={`${src.docId}-${idx}`} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
        <DocLink docId={src.docId} docType={src.docType} label={src.label} onPreview={onPreviewDoc} />
        {src.location && <span className="sub-en">{src.location}</span>}
      </span>
    );
  }
  return (
    <span key={`${src.label}-${idx}`} className="meta-tag">
      {src.label}
      {src.location ? ` · ${src.location}` : ""}
      {src.version ? ` (${src.version})` : ""}
    </span>
  );
}

const ToolCallCard: React.FC<{
  item: TimelineToolItem;
  treePrefix?: string;
  onPreviewDoc: (ref: DocLinkRef) => void;
}> = ({ item, treePrefix, onPreviewDoc }) => {
  const [expanded, setExpanded] = useState(
    ["failed", "error", "denied", "forbidden", "unavailable", "conflict", "pending_verification"].includes(item.status),
  );
  const icon = toolStatusIcon(item.status);
  const paramEntries = Object.entries(item.params || {});

  return (
    <div className={`agent-tool-card tone-${icon.tone}`}>
      <button
        type="button"
        className="agent-tool-header"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
      >
        <span className="agent-tool-left">
          {treePrefix && (
            <span className="agent-tree-glyph" aria-hidden="true">
              {treePrefix}
            </span>
          )}
          <span className={`agent-tool-icon tone-${icon.tone}`} aria-hidden="true">
            {icon.symbol}
          </span>
          <span className="agent-tool-name">{item.zhName}</span>
          {(item.targetLabel || item.summary) && (
            <span className="agent-tool-brief">
              {item.targetLabel && item.summary && item.targetLabel !== item.summary
                ? `${item.targetLabel} · ${item.summary}`
                : item.summary || item.targetLabel}
            </span>
          )}
          {item.attempt > 1 && <span className="meta-tag warn">第 {item.attempt} 次尝试</span>}
        </span>

        <span className="agent-tool-right">
          <span className={`agent-tool-status tone-${icon.tone}`}>{formatToolStatusZh(item.status)}</span>
          <span className="agent-tool-duration">
            {item.status === "running"
              ? "进行中"
              : item.durationMs !== null
                ? formatSeconds(item.durationMs)
                : item.status === "planned"
                  ? "预计"
                  : "—"}
          </span>
          <span className="agent-chevron" aria-hidden="true">
            {expanded ? "▴" : "▾"}
          </span>
        </span>
      </button>

      {expanded && (
        <div className="agent-tool-detail">
          <div className="agent-tool-detail-row">
            <span className="agent-detail-label">工具标识</span>
            <span className="perm-tool-id" style={{ marginTop: 0 }}>
              {item.toolId}
            </span>
          </div>
          {item.purpose && (
            <div className="agent-tool-detail-row">
              <span className="agent-detail-label">执行目的</span>
              <span>{item.purpose}</span>
            </div>
          )}
          {paramEntries.length > 0 && (
            <div className="agent-tool-detail-row">
              <span className="agent-detail-label">脱敏参数</span>
              <div className="tag-strip" style={{ marginTop: 0 }}>
                {paramEntries.map(([k, v]) => (
                  <span key={k} className="meta-tag">
                    {k}：{typeof v === "object" ? JSON.stringify(v) : String(v)}
                  </span>
                ))}
              </div>
            </div>
          )}
          {(item.coverage || item.asOf) && (
            <div className="agent-tool-detail-row">
              <span className="agent-detail-label">范围与时点</span>
              <span>
                {[item.coverage, item.asOf ? `时点：${item.asOf}` : ""].filter(Boolean).join(" · ")}
              </span>
            </div>
          )}
          {item.sources.length > 0 && (
            <div className="agent-tool-detail-row">
              <span className="agent-detail-label">授权来源</span>
              <div className="tag-strip" style={{ marginTop: 0 }}>
                {item.sources.map((src, idx) => renderSourceChip(src, idx, onPreviewDoc))}
              </div>
            </div>
          )}
          {item.previousAttempts.length > 0 && (
            <div className="agent-tool-detail-row">
              <span className="agent-detail-label">重试历史</span>
              <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                {item.previousAttempts.map((att) => (
                  <span key={att.attempt} style={{ fontSize: 12, color: "var(--warn)" }}>
                    第 {att.attempt} 次：{formatToolStatusZh(att.status)}
                    {att.error ? `（${att.error}）` : ""}
                    {att.durationMs !== null ? ` · ${formatSeconds(att.durationMs)}` : ""}
                  </span>
                ))}
              </div>
            </div>
          )}
          {item.warnings.length > 0 && (
            <div className="agent-tool-detail-row">
              <span className="agent-detail-label">提示告警</span>
              <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                {item.warnings.map((w, idx) => (
                  <span key={idx} style={{ fontSize: 12, color: "#b45309" }}>
                    ⚠ {w}
                  </span>
                ))}
              </div>
            </div>
          )}
          {item.artifacts.length > 0 && (
            <div className="agent-tool-detail-row">
              <span className="agent-detail-label">生成产物</span>
              <div className="tag-strip" style={{ marginTop: 0 }}>
                {item.artifacts.map((art, idx) =>
                  art.docId ? (
                    <DocLink
                      key={`${art.docId}-${idx}`}
                      docId={art.docId}
                      docType={art.docType}
                      label={art.label}
                      onPreview={onPreviewDoc}
                    />
                  ) : (
                    <span key={idx} className="meta-tag brand">
                      {art.label}
                    </span>
                  ),
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export const AgentRunTimeline: React.FC<AgentRunTimelineProps> = ({
  run,
  disconnected = false,
  compact = false,
  stopBusy = false,
  clarifyBusy = false,
  onStopRun,
  onSubmitClarification,
  onPreviewDoc,
  onOpenWorkingQuote,
  onOpenWorkingResult,
  onOpenWorkingDraft,
  onOpenErpView,
  onDecideConfirmation,
  onContinueEdit,
  confirmBusy = false,
  onDownloadExport,
  downloadingExportId = null,
  exportError = "",
  onSaveAsMemory,
  savingMemory = false,
  memorySaved = false,
  memoryNotice = "",
  memoryError = "",
}) => {
  const reduced = useMemo(
    () =>
      reduceAgentRunEvents(run.events || [], {
        baseTiming: run.timing,
        executionMode: run.executionMode,
        runStatus: run.status,
        initialReply: run.finalReply,
        initialWorkingQuote: run.workingQuote,
        initialWorkingResult: run.workingResult,
        initialWorkingDraft: run.workingDraft,
        initialPendingConfirmation: run.pendingConfirmation,
        initialWriteVerification: run.writeVerification,
        initialExports: run.exports,
        initialClarification: run.pendingClarification,
        initialStopSummary: run.stopSummary,
        initialSources: run.sources,
      }),
    [run],
  );

  // Smooth local timer ONLY while running and connected; freezes immediately on waiting/terminal/disconnect
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  const clarifyComposingRef = useRef<boolean>(false);
  const clarifyCompositionEndRef = useRef<number>(0);
  const isActivelyRunning = reduced.status === "running" && !disconnected;

  useEffect(() => {
    if (!isActivelyRunning) return;
    setNowMs(Date.now());
    const id = window.setInterval(() => {
      setNowMs(Date.now());
    }, 150);
    return () => window.clearInterval(id);
  }, [isActivelyRunning]);

  const display = useMemo(
    () => buildTimingDisplay(reduced, { nowMs: isActivelyRunning ? nowMs : undefined, disconnected }),
    [reduced, isActivelyRunning, nowMs, disconnected],
  );

  const [userToggled, setUserToggled] = useState<boolean | null>(null);
  const [summaryExpanded, setSummaryExpanded] = useState<boolean>(false);
  const [clarifySelections, setClarifySelections] = useState<Record<string, string>>({});
  const [clarifyNote, setClarifyNote] = useState("");

  // Reset manual collapse preference if run transitions to needing attention (e.g. failed / stopped / clarification)
  useEffect(() => {
    if (reduced.hasAttentionItems) {
      setUserToggled(null);
    }
  }, [reduced.hasAttentionItems]);

  const isExpanded = userToggled !== null ? userToggled : !reduced.defaultCollapsed;
  const unfulfilledPlans = reduced.plannedSteps.filter((p) => !p.fulfilledByCallId);
  const canStop = (reduced.status === "running" || reduced.status === "queued") && Boolean(onStopRun);
  const canSaveMemory =
    reduced.status === "completed" &&
    (reduced.toolCalls.length > 0 || (reduced.timing?.toolCallCount ?? 0) > 0) &&
    Boolean(onSaveAsMemory);

  const handleClarifySubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!onSubmitClarification || clarifyBusy) return;
    if (Object.keys(clarifySelections).length === 0 && !clarifyNote.trim()) return;
    onSubmitClarification(run.runId, {
      selections: clarifySelections,
      message: clarifyNote.trim(),
    });
    setClarifyNote("");
  };

  return (
    <div className={`agent-timeline status-${reduced.status} ${compact ? "compact" : ""}`}>
      {/* Header bar */}
      <div className="agent-timeline-header">
        <button
          type="button"
          className="agent-timeline-toggle"
          aria-expanded={isExpanded}
          onClick={() => setUserToggled(!isExpanded)}
        >
          <span className={`agent-status-dot status-${reduced.status}`} aria-hidden="true" />
          <span className="agent-timeline-headline">{display.headline}</span>
          <span className="agent-chevron" aria-hidden="true">
            {isExpanded ? "▴" : "▾"}
          </span>
        </button>

        <div className="agent-timeline-actions">
          {(reduced.workingDraft || reduced.pendingConfirmation || reduced.writeVerification) && onOpenWorkingDraft && (
            <button
              type="button"
              className={`btn ${reduced.pendingConfirmation?.status === "pending" ? "primary" : ""}`}
              style={{ padding: "3px 9px", fontSize: 11.5 }}
              onClick={onOpenWorkingDraft}
            >
              {reduced.hasVerifiedWrite
                ? "查看已核验草稿"
                : reduced.pendingConfirmation?.status === "pending"
                  ? "核对并确认草稿"
                  : "查看临时草稿"}
            </button>
          )}
          {reduced.workingResult && onOpenWorkingResult && (
            <button
              type="button"
              className="btn"
              style={{ padding: "3px 9px", fontSize: 11.5 }}
              onClick={onOpenWorkingResult}
            >
              查看结果明细
            </button>
          )}
          {reduced.workingQuote && onOpenWorkingQuote && (
            <button
              type="button"
              className="btn"
              style={{ padding: "3px 9px", fontSize: 11.5 }}
              onClick={onOpenWorkingQuote}
            >
              查看试算工作稿
            </button>
          )}
          {canStop && (
            <button
              type="button"
              className="btn danger agent-stop-btn"
              disabled={stopBusy}
              onClick={() => onStopRun?.(run.runId)}
            >
              {stopBusy ? "正在停止..." : "停止"}
            </button>
          )}
        </div>
      </div>

      {isExpanded && (
        <div className="agent-timeline-body">
          {/* Deterministic / Model honest mode bar */}
          {display.modeLabel && (
            <div className="agent-mode-banner">
              <span className="meta-tag brand">{display.modeLabel}</span>
            </div>
          )}

          {/* Public summary (strictly separated from factual tool calls) */}
          {(reduced.summaries.length > 0 || display.thinkingLabel) && (
            <div className="agent-summary-block">
              <button
                type="button"
                className="agent-summary-toggle"
                aria-expanded={summaryExpanded}
                onClick={() => setSummaryExpanded((v) => !v)}
              >
                <span>{summaryExpanded ? "▾" : "▸"}</span>
                <strong>
                  {display.thinkingLabel ? `${display.thinkingLabel} · 查看摘要` : "思考摘要 · 查看过程说明"}
                </strong>
                {!summaryExpanded && reduced.summaries.length > 0 && (
                  <span className="agent-summary-preview">
                    {reduced.summaries[reduced.summaries.length - 1].text}
                  </span>
                )}
              </button>
              {summaryExpanded && (
                <div className="agent-summary-content">
                  {reduced.summaries.length > 0 ? (
                    reduced.summaries.map((s) => (
                      <div key={s.seq} className="agent-summary-line">
                        {s.text}
                      </div>
                    ))
                  ) : (
                    <div className="agent-summary-line" style={{ color: "var(--text-muted)" }}>
                      暂无可公开摘要，以下为已执行的事实工具记录。
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Factual tool execution timeline (with parallel tree grouping) */}
          {reduced.groupedTools.length > 0 && (
            <div className="agent-tool-list" role="region" aria-label="工具执行记录">
              {reduced.groupedTools.map((node, nodeIdx) => {
                if (node.kind === "single") {
                  return (
                    <ToolCallCard key={node.item.callId} item={node.item} onPreviewDoc={onPreviewDoc} />
                  );
                }
                return (
                  <div key={`${node.groupId}-${nodeIdx}`} className="agent-parallel-group">
                    <div className="agent-parallel-header">
                      <span className="agent-tree-glyph" aria-hidden="true">
                        ┌
                      </span>
                      <span>{node.label}（{node.items.length} 项并发）</span>
                    </div>
                    <div className="agent-parallel-items">
                      {node.items.map((item, idx) => (
                        <ToolCallCard
                          key={item.callId}
                          item={item}
                          treePrefix={idx === node.items.length - 1 ? "└" : "├"}
                          onPreviewDoc={onPreviewDoc}
                        />
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {/* Unfulfilled planned steps (marked as 预计, not running) */}
          {unfulfilledPlans.length > 0 && reduced.status === "running" && (
            <div className="agent-planned-list">
              {unfulfilledPlans.map((st) => (
                <div key={st.stepKey} className="agent-planned-row">
                  <span className="meta-tag">预计下一步</span>
                  <span style={{ fontWeight: 500 }}>{st.zhName}</span>
                  {st.label && st.label !== st.zhName && (
                    <span style={{ color: "var(--text-muted)" }}>{st.label}</span>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Page actions (strictly separate from write_verified; never marks form fill/navigation as saved!) */}
          {reduced.pageActions.length > 0 && (
            <div className="agent-page-action-list">
              <div className="agent-sub-box-title">
                ERP 页面定位与人工接管回执（仅定位或交由原流程办理，不代表已保存或过账）
              </div>
              {reduced.pageActions.map((pa, idx) => {
                const tone =
                  pa.status === "navigated" || pa.status === "done"
                    ? "ok"
                    : pa.status === "failed"
                      ? "danger"
                      : "warn";
                return (
                  <div key={`${pa.callId || pa.seq}-${idx}`} className={`agent-page-action-card tone-${tone}`}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        <span className={`badge ${tone}`}>{formatPageActionStatusZh(pa.status)}</span>
                        <strong>{pa.label}</strong>
                        {pa.doctype && (
                          <span className="meta-tag">
                            {pa.doctype}
                            {pa.docname ? ` · ${pa.docname}` : ""}
                          </span>
                        )}
                      </div>
                      {onOpenErpView && (
                        <button
                          type="button"
                          className="btn primary"
                          style={{ padding: "3px 10px", fontSize: 12 }}
                          onClick={() => onOpenErpView({ ...pa, runId: pa.runId || run.runId })}
                        >
                          前往原 ERP 页面办理
                        </button>
                      )}
                    </div>
                    {pa.nativeTodoNote && (
                      <div style={{ fontSize: 12.2, color: "var(--text-primary)", marginTop: 4 }}>
                        待办说明：{pa.nativeTodoNote}
                      </div>
                    )}
                    {pa.detail && (
                      <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 3 }}>
                        页面反馈：{pa.detail}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* Verified ERP write read-back receipts (strict honesty: ONLY verified=true renders green saved!) */}
          {reduced.hasVerifiedWrite && reduced.writeVerification && (
            <div className="agent-sub-box ok">
              <div className="agent-sub-box-title">已保存草稿 · 已通过 ERP 原生回读核验</div>
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", fontSize: 12.5 }}>
                <span className="badge ok">回读一致</span>
                <DocLink
                  docId={reduced.writeVerification.docId}
                  docType={reduced.writeVerification.docType}
                  onPreview={onPreviewDoc}
                />
                <span>{reduced.writeVerification.summary}</span>
              </div>
            </div>
          )}

          {reduced.writeVerification && !reduced.writeVerification.verified && (
            <div className="alert-box err" style={{ padding: "8px 10px", fontSize: 12.3 }}>
              <strong>写入结果待核实（请先查原单，禁止自动重试）：</strong>
              {reduced.writeVerification.summary}
            </div>
          )}

          {/* Inline Human Confirmation Gate (ensures narrow drawers never obstruct confirm/edit/cancel) */}
          {reduced.pendingConfirmation && reduced.pendingConfirmation.status === "pending" && !reduced.hasVerifiedWrite && (
            <div className="agent-clarify-card">
              <div className="agent-clarify-header">
                <span className="badge warn" style={{ fontWeight: 700 }}>
                  等待你确认保存草稿
                </span>
                <strong>{reduced.pendingConfirmation.summary || "请核对临时草稿后确认是否写入 ERP"}</strong>
              </div>
              {reduced.pendingConfirmation.impactSummary && (
                <div style={{ fontSize: 12.2, color: "var(--text-secondary)" }}>
                  影响说明：{reduced.pendingConfirmation.impactSummary}
                </div>
              )}
              {(() => {
                const bilingualBlocked = Boolean(
                  reduced.workingDraft?.bilingualReview?.required && !reduced.workingDraft.bilingualReview.verified,
                );
                const screenshotBlocked = Boolean(
                  reduced.workingDraft?.screenshotCheck &&
                    (!reduced.workingDraft.screenshotCheck.mathBalanced ||
                      reduced.workingDraft.screenshotCheck.duplicateBlocked),
                );
                const validationBlocked = Boolean(
                  (reduced.workingDraft?.validation && reduced.workingDraft.validation.valid === false) ||
                    reduced.pendingConfirmation.validationPassed === false,
                );
                const blocked = bilingualBlocked || screenshotBlocked || validationBlocked;
                return (
                  <>
                    <div className="agent-confirm-actions">
                      <button
                        type="button"
                        className="btn primary"
                        disabled={confirmBusy || blocked || !onDecideConfirmation}
                        onClick={() =>
                          onDecideConfirmation?.(reduced.pendingConfirmation!.confirmationId, "confirm")
                        }
                      >
                        {confirmBusy ? "保存核验中..." : "确认保存草稿"}
                      </button>
                      {onContinueEdit && (
                        <button type="button" className="btn" disabled={confirmBusy} onClick={onContinueEdit}>
                          继续修改
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn danger"
                        disabled={confirmBusy || !onDecideConfirmation}
                        onClick={() =>
                          onDecideConfirmation?.(reduced.pendingConfirmation!.confirmationId, "cancel")
                        }
                      >
                        取消
                      </button>
                      {onOpenWorkingDraft && (
                        <button type="button" className="btn" onClick={onOpenWorkingDraft}>
                          查看完整差异与明细
                        </button>
                      )}
                    </div>
                    {blocked && (
                      <div style={{ fontSize: 12, color: "var(--danger)" }}>
                        {bilingualBlocked
                          ? "英文原单尚未完成人工中英品名核对，请点击「查看完整差异与明细」先核对确认。"
                          : screenshotBlocked
                            ? "采购截图未通过平账或防重校验，已阻断保存。"
                            : "草稿存在校验错误，请继续修改。"}
                      </div>
                    )}
                  </>
                );
              })()}
            </div>
          )}

          {/* Waiting for clarification interactive card */}
          {reduced.status === "awaiting_clarification" && reduced.pendingClarification && (
            <form className="agent-clarify-card" onSubmit={handleClarifySubmit}>
              <div className="agent-clarify-header">
                <span className="badge warn">等待补充确认</span>
                <strong>{reduced.pendingClarification.prompt || "以下条目存在歧义，请选择准确规格或输入补充说明（已有正确结果将保留）"}</strong>
              </div>

              {reduced.pendingClarification.items.map((item: AgentClarificationItem) => {
                const chosen = clarifySelections[item.rowId] || "";
                return (
                  <div key={item.rowId} className="agent-clarify-item">
                    <div className="agent-clarify-item-title">
                      {item.lineNo ? <span className="meta-tag brand">第 {item.lineNo} 行</span> : null}
                      <strong>{item.rawText}</strong>
                      {item.sourceLocation && <span className="sub-en">来源：{item.sourceLocation}</span>}
                    </div>
                    {item.question && (
                      <div style={{ fontSize: 12.2, color: "var(--text-secondary)", marginBottom: 6 }}>
                        {item.question}
                      </div>
                    )}
                    <div className="agent-clarify-candidates">
                      {item.candidates.map((cand) => {
                        const selected = chosen === cand.productId;
                        return (
                          <button
                            key={cand.productId}
                            type="button"
                            className={`agent-clarify-option ${selected ? "selected" : ""}`}
                            onClick={() =>
                              setClarifySelections((prev) => ({ ...prev, [item.rowId]: cand.productId }))
                            }
                          >
                            <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                              <strong>{cand.productName}</strong>
                              <span className="perm-tool-id" style={{ marginTop: 0 }}>
                                {cand.productId}
                              </span>
                            </div>
                            <div style={{ fontSize: 11.8, color: "var(--text-secondary)" }}>
                              {[cand.specification, cand.model, cand.uom ? `单位：${cand.uom}` : ""]
                                .filter(Boolean)
                                .join(" · ")}
                            </div>
                            {cand.reason && (
                              <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>{cand.reason}</div>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}

              <div className="agent-clarify-footer">
                <input
                  className="inline-input"
                  style={{ flex: 1, minWidth: 160 }}
                  placeholder="可选：直接输入补充说明（如：第3行选长款）"
                  value={clarifyNote}
                  onChange={(e) => setClarifyNote(e.target.value)}
                  onCompositionStart={() => {
                    clarifyComposingRef.current = true;
                  }}
                  onCompositionEnd={() => {
                    clarifyComposingRef.current = false;
                    clarifyCompositionEndRef.current = Date.now();
                  }}
                  onKeyDown={(e) => {
                    const nativeEvt = e.nativeEvent as KeyboardEvent;
                    const imeActive =
                      nativeEvt.isComposing ||
                      nativeEvt.keyCode === 229 ||
                      e.key === "Process" ||
                      clarifyComposingRef.current ||
                      Date.now() - clarifyCompositionEndRef.current < 250;
                    if (e.key === "Enter" && imeActive) {
                      e.preventDefault();
                    }
                  }}
                />
                <button
                  type="submit"
                  className="btn primary"
                  disabled={clarifyBusy || (Object.keys(clarifySelections).length === 0 && !clarifyNote.trim())}
                >
                  {clarifyBusy ? "提交中..." : "确认补充并继续"}
                </button>
              </div>
            </form>
          )}

          {/* Stopped summary card */}
          {reduced.status === "stopped" && (
            <div className="agent-stop-card">
              <div style={{ fontWeight: 600, marginBottom: 6, color: "var(--text-primary)" }}>
                本轮已停止，执行状态清单如下：
              </div>
              <div className="agent-stop-buckets">
                <div>
                  <span className="meta-tag ok">
                    已完成（{reduced.stopSummary?.completedCalls.length ?? reduced.toolCalls.filter((t) => t.status === "success").length}）
                  </span>
                  {(reduced.stopSummary?.completedCalls || []).map((c, idx) => (
                    <div key={idx} className="sub-en">
                      ✓ {c.zhName || c.toolId} {c.summary ? `· ${c.summary}` : ""}
                    </div>
                  ))}
                </div>
                <div>
                  <span className="meta-tag">
                    已取消（{reduced.stopSummary?.cancelledCalls.length ?? reduced.toolCalls.filter((t) => t.status === "cancelled").length}）
                  </span>
                  {(reduced.stopSummary?.cancelledCalls || []).map((c, idx) => (
                    <div key={idx} className="sub-en">
                      ■ {c.zhName || c.toolId} {c.reason ? `· ${c.reason}` : ""}
                    </div>
                  ))}
                </div>
                <div>
                  <span className="meta-tag warn">
                    待核实（{reduced.stopSummary?.pendingVerification.length ?? reduced.toolCalls.filter((t) => t.status === "pending_verification").length}）
                  </span>
                  {(reduced.stopSummary?.pendingVerification || []).map((c, idx) => (
                    <div key={idx} className="sub-en">
                      ⚠ {c.zhName || c.toolId} {c.reason ? `· ${c.reason}` : ""}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* Timing breakdown footer */}
          <div className="agent-timing-bar">
            <span>总耗时：{display.totalElapsedLabel}</span>
            <span>实际处理：{display.activeProcessingLabel}</span>
            {display.waitLabel && <span>{display.waitLabel}</span>}
            {display.thinkingLabel && <span>{display.thinkingLabel}</span>}
            {display.modelResponseLabel && <span>{display.modelResponseLabel}</span>}
            <span>工具：{display.toolSummaryLabel}</span>
          </div>
        </div>
      )}

      {/* PRD 6.4 Quick Action Bar (always visible on completed/partial runs with results, exports, sources or memory save) */}
      {(reduced.status === "completed" || reduced.status === "partial") &&
        (reduced.workingResult ||
          reduced.exports.length > 0 ||
          reduced.sources.some((s) => Boolean(s.docId)) ||
          canSaveMemory) && (
          <div className="agent-quick-actions">
            {reduced.workingResult && onOpenWorkingResult && (
              <button
                type="button"
                className="btn"
                style={{ padding: "4px 10px", fontSize: 12 }}
                onClick={onOpenWorkingResult}
              >
                查看结果明细
              </button>
            )}
            {reduced.exports.map((art) => {
              const isPdf = (art.format || "").toLowerCase() === "pdf";
              const busy = downloadingExportId === art.exportId;
              return (
                <button
                  key={art.exportId}
                  type="button"
                  className="btn primary"
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  disabled={busy || !onDownloadExport}
                  onClick={() => onDownloadExport?.(art)}
                >
                  {busy ? "正在校验下载..." : isPdf ? "下载 PDF" : "下载 Excel"}
                </button>
              );
            })}
            {(() => {
              const firstDocSource = reduced.sources.find((s) => Boolean(s.docId));
              if (!firstDocSource?.docId) return null;
              return (
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  onClick={() =>
                    onPreviewDoc({
                      docType: firstDocSource.docType || "sales_order",
                      docId: firstDocSource.docId!,
                      label: firstDocSource.label,
                    })
                  }
                >
                  查看原单及查询时点
                </button>
              );
            })()}
            {canSaveMemory && (
              <button
                type="button"
                className={`btn ${memorySaved ? "agent-memory-saved-btn" : ""}`}
                style={{ padding: "4px 10px", fontSize: 12 }}
                disabled={savingMemory || memorySaved}
                onClick={() => onSaveAsMemory?.(run.runId)}
              >
                {savingMemory
                  ? "正在保存操作记忆..."
                  : memorySaved
                    ? "✓ 已存为操作记忆"
                    : "★ 存为操作记忆"}
              </button>
            )}
            {memoryNotice && <div className="agent-memory-notice">{memoryNotice}</div>}
            {memoryError && (
              <div className="alert-box err" style={{ width: "100%", marginTop: 4, padding: "6px 10px", fontSize: 12 }}>
                {memoryError}
              </div>
            )}
            {exportError && (
              <div className="alert-box err" style={{ width: "100%", marginTop: 4, padding: "6px 10px", fontSize: 12 }}>
                {exportError}
              </div>
            )}
          </div>
        )}
    </div>
  );
};
