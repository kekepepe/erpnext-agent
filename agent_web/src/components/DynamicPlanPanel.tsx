import React, { useEffect, useState } from "react";
import { apiClient, resolveApiUrl } from "../api/client";
import { useSession } from "../state/session";
import type {
  DocLinkRef,
  DynamicPlanExecutionResult,
  DynamicPlanRecord,
} from "../types/api";
import { DocLink } from "./DocLink";

interface DynamicPlanPanelProps {
  initialRecord: DynamicPlanRecord | null;
  intentId?: string;
  onPreviewDoc: (ref: DocLinkRef) => void;
  onShortcutSaved?: () => void;
}

export const DynamicPlanPanel: React.FC<DynamicPlanPanelProps> = ({
  initialRecord,
  intentId,
  onPreviewDoc,
  onShortcutSaved,
}) => {
  const { actor } = useSession();
  const [record, setRecord] = useState<DynamicPlanRecord | null>(initialRecord);
  const [execResult, setExecResult] = useState<DynamicPlanExecutionResult | null>(null);
  const [feedback, setFeedback] = useState("");
  const [shortcutTitle, setShortcutTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (initialRecord) {
      setRecord(initialRecord);
      setShortcutTitle(initialRecord.plan.title || "");
      setExecResult(null);
      setNotice("");
      setError("");
      return;
    }
    if (!intentId) return;
    apiClient
      .getDynamicPlan(intentId)
      .then((rec) => {
        setRecord(rec);
        setShortcutTitle(rec.plan.title || "");
      })
      .catch((err) => setError(err instanceof Error ? err.message : "加载动态计划失败"));
  }, [initialRecord, intentId]);

  if (!record) {
    return (
      <div className="panel-body" style={{ color: "var(--text-muted)" }}>
        正在加载动态执行计划...
      </div>
    );
  }

  const plan = record.plan;

  const handleReanalyze = async (fbText?: string) => {
    const text = (fbText ?? feedback).trim();
    if (!text) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiClient.reanalyzeDynamicPlan(record.id, text, actor);
      setRecord(updated);
      setShortcutTitle(updated.plan.title || "");
      setFeedback("");
      setExecResult(null);
      setNotice("已根据您的补充反馈重新分析并更新执行步骤，请核对后决定是否执行。");
    } catch (err) {
      setError(err instanceof Error ? err.message : "重新分析失败");
    } finally {
      setBusy(false);
    }
  };

  const handleExecute = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await apiClient.executeDynamicPlan(record.id, actor);
      setRecord(res.intent);
      setExecResult(res);
      setNotice(res.summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : "执行动态计划失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveShortcut = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const fullPrompt = [record.prompt, ...record.feedbackHistory].join("，");
      const saved = await apiClient.createPersonalShortcut(
        {
          title: shortcutTitle.trim() || plan.title,
          promptTemplate: fullPrompt,
          intentId: record.id,
        },
        actor,
      );
      setNotice(`已存为您的个人快捷指令「${saved.title}」，以后可一键复用（仅本人可见，不打扰老板）。`);
      if (onShortcutSaved) onShortcutSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存快捷指令失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="panel-body" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>{plan.title}</h2>
          <span className="badge warn">未命中内置工作流 · 已写意图记忆</span>
          {record.status === "executed" && <span className="badge ok">已确认执行</span>}
        </div>
        <span style={{ fontSize: 12, color: "var(--text-muted)" }}>计划编号：{record.id}</span>
      </div>

      <div style={{ fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
        <div>
          <strong>原始需求：</strong>
          {record.prompt}
        </div>
        {record.feedbackHistory.length > 0 && (
          <div style={{ marginTop: 4 }}>
            <strong>补充纠偏：</strong>
            {record.feedbackHistory.join(" → ")}
          </div>
        )}
        <div style={{ marginTop: 6 }}>{plan.summary}</div>
      </div>

      {notice && <div className="alert-box ok">{notice}</div>}
      {error && <div className="alert-box err">{error}</div>}

      {/* Clarification Mode */}
      {plan.needsClarification && (
        <div className="alert-box warn">
          <strong>请进一步明确您的具体需求：</strong>
          <ul style={{ margin: "6px 0 10px", paddingLeft: 18 }}>
            {plan.clarificationQuestions.map((q, i) => (
              <li key={i}>{q}</li>
            ))}
          </ul>
          <div className="quick-chips">
            {plan.clarificationChips.map((chip) => (
              <button
                key={chip}
                type="button"
                className="chip-btn"
                disabled={busy}
                onClick={() => void handleReanalyze(chip)}
              >
                {chip}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Governed Plan Steps */}
      {plan.steps.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <strong style={{ fontSize: 13.5 }}>受控分步执行计划（仅调用白名单 ERP 工具）：</strong>
          {plan.steps.map((st) => (
            <div
              key={st.stepNo}
              className="panel"
              style={{
                padding: "10px 14px",
                borderLeft: `4px solid ${!st.allowed ? "#dc2626" : st.riskLevel === "write" ? "#d97706" : "#1d4ed8"}`,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <strong style={{ fontSize: 13.5 }}>
                  步骤 {st.stepNo}：{st.title}
                </strong>
                <div style={{ display: "flex", gap: 6 }}>
                  <span className={`badge ${st.riskLevel === "write" ? "warn" : "brand"}`}>
                    {st.riskLevel === "write" ? "写操作（需审批）" : "只读安全操作"}
                  </span>
                  <span className={`badge ${st.allowed ? "ok" : "danger"}`}>
                    {st.allowed ? "权限校验通过" : "当前角色无权限"}
                  </span>
                </div>
              </div>
              {st.permissionWarning && (
                <div style={{ fontSize: 12.5, color: "var(--danger)", marginTop: 6 }}>{st.permissionWarning}</div>
              )}
            </div>
          ))}
        </div>
      )}

      {plan.blockedReasons.length > 0 && (
        <div className="alert-box err">
          <strong>权限预检拦截：</strong>
          {plan.blockedReasons.join("；")}
        </div>
      )}

      {/* Action bar: Confirm Execute OR Re-analyze ("不对，重新分析") */}
      <div className="approval-bar">
        <div className="composer-row" style={{ flexWrap: "wrap" }}>
          <input
            className="composer-input"
            placeholder="不对或需要调整？输入补充要求（例如：只要已确认的、按金额倒序并导出Excel）"
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <button
            type="button"
            className="btn"
            disabled={busy || !feedback.trim()}
            onClick={() => void handleReanalyze()}
          >
            不对，重新分析
          </button>
          <button
            type="button"
            className="btn primary"
            disabled={busy || !plan.canExecute}
            onClick={() => void handleExecute()}
          >
            {busy ? "执行中..." : "确认执行此计划"}
          </button>
        </div>
      </div>

      {/* Execution Results + Save as Personal Shortcut */}
      {execResult && (
        <div className="panel" style={{ padding: 14, display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <strong>执行结果（{execResult.table?.rows.length ?? 0} 条记录）</strong>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {execResult.exportDownloadUrl && (
                <a
                  className="btn primary"
                  href={resolveApiUrl(execResult.exportDownloadUrl)}
                  download={execResult.exportFilename}
                >
                  下载导出表格 ({execResult.exportFilename})
                </a>
              )}
            </div>
          </div>

          {execResult.table && (
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    {execResult.table.columns.map((col) => (
                      <th key={col}>{col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {execResult.table.rows.length === 0 ? (
                    <tr>
                      <td colSpan={execResult.table.columns.length} style={{ textAlign: "center", color: "var(--text-muted)" }}>
                        当前条件下暂无匹配记录。
                      </td>
                    </tr>
                  ) : (
                    execResult.table.rows.map((row, ri) => (
                      <tr key={ri}>
                        {row.map((cell, ci) => (
                          <td key={ci}>
                            {ci === 0 && /^(?:SAL-QTN|SAL-ORD|PUR-ORD|TB)-/i.test(cell) ? (
                              <DocLink docId={cell} onPreview={onPreviewDoc} />
                            ) : (
                              cell
                            )}
                          </td>
                        ))}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}

          {/* Save as Personal Shortcut */}
          <div
            style={{
              padding: "10px 12px",
              borderRadius: 8,
              background: "var(--bg-subtle)",
              border: "1px solid var(--border-subtle)",
              display: "flex",
              gap: 8,
              alignItems: "center",
              flexWrap: "wrap",
            }}
          >
            <strong style={{ fontSize: 12.5 }}>常用？存为个人快捷指令：</strong>
            <input
              className="inline-input"
              style={{ flex: 1, minWidth: 180 }}
              placeholder="给这条快捷指令起个好记的名字"
              value={shortcutTitle}
              onChange={(e) => setShortcutTitle(e.target.value)}
            />
            <button type="button" className="btn success" disabled={busy} onClick={() => void handleSaveShortcut()}>
              ★ 存为我的快捷指令
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
