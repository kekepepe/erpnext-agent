import React, { useCallback, useEffect, useState } from "react";
import { apiClient, resolveApiUrl } from "../api/client";
import { useSession } from "../state/session";
import type { ComputerUsePolicy, ComputerUseTaskRecord, DocLinkRef } from "../types/api";
import { formatLocalDateTime } from "../utils/zhLabels";
import { DocLink } from "./DocLink";

interface ComputerUsePanelProps {
  initialTaskId?: string;
  onPreviewDoc: (ref: DocLinkRef) => void;
}

const BOSS_ROLES = new Set([
  "sales_manager",
  "purchase_manager",
  "director",
  "system_manager",
  "R1业务负责人",
  "R1销售经理",
  "R1采购经理",
  "System Manager",
]);

export const ComputerUsePanel: React.FC<ComputerUsePanelProps> = ({ initialTaskId, onPreviewDoc }) => {
  const { actor } = useSession();
  const isBoss = BOSS_ROLES.has(actor.role);

  const [policy, setPolicy] = useState<ComputerUsePolicy | null>(null);
  const [tasks, setTasks] = useState<ComputerUseTaskRecord[]>([]);
  const [activeTask, setActiveTask] = useState<ComputerUseTaskRecord | null>(null);
  const [targetUrl, setTargetUrl] = useState("http://127.0.0.1:8080/app/query-report");
  const [prompt, setPrompt] = useState("在白名单页面导出自定义库存报表并截图；如需正式提交先暂停给我确认");
  const [hostsInput, setHostsInput] = useState("");
  const [showPolicyEdit, setShowPolicyEdit] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadAll = useCallback(async () => {
    try {
      const [pol, list] = await Promise.all([
        apiClient.getComputerUsePolicy(actor),
        apiClient.listComputerUseTasks(actor),
      ]);
      setPolicy(pol);
      setHostsInput(pol.allowedHosts.join(", "));
      setTasks(list);
      if (initialTaskId) {
        const found = list.find((t) => t.id === initialTaskId);
        if (found) {
          setActiveTask(found);
          return;
        }
      }
      if (list.length > 0) {
        setActiveTask((prev) => (prev ? list.find((t) => t.id === prev.id) || list[0] : list[0]));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载受控浏览器沙盒失败");
    }
  }, [initialTaskId, actor]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleStart = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const rec = await apiClient.startComputerUseTask({ prompt: prompt.trim(), targetUrl: targetUrl.trim() }, actor);
      setActiveTask(rec);
      setNotice(rec.auditSummary);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "受控浏览器任务启动失败");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async () => {
    if (!activeTask || !activeTask.confirmationToken || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiClient.confirmComputerUseTask(activeTask.id, activeTask.confirmationToken, actor);
      setActiveTask(updated);
      setNotice(updated.auditSummary);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "确认敏感操作失败");
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async () => {
    if (!activeTask || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiClient.cancelComputerUseTask(activeTask.id, actor);
      setActiveTask(updated);
      setNotice(updated.auditSummary);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "取消任务失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSavePolicy = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const allowedHosts = hostsInput
        .split(/[,，\n\s]+/)
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      const updated = await apiClient.updateComputerUsePolicy({ allowedHosts }, actor);
      setPolicy(updated);
      setNotice("已更新受控浏览器白名单域名策略。");
      setShowPolicyEdit(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存白名单失败");
    } finally {
      setBusy(false);
    }
  };

  const latestSnap = activeTask?.snapshots?.[activeTask.snapshots.length - 1] || null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Header & Whitelist Banner */}
      <div className="panel" style={{ padding: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <h2 style={{ margin: 0, fontSize: 17 }}>受控浏览器沙盒兜底（Tier 3 Computer Use）</h2>
              <span className="badge ok">白名单域名隔离</span>
              <span className="badge warn">敏感点击前强制截图暂停确认</span>
            </div>
            <p style={{ margin: "6px 0 0", fontSize: 12.8, color: "var(--text-secondary)", lineHeight: 1.55 }}>
              仅用于无 API 的内部自定义报表页或白名单物流/打印门户。操作基于 ARIA 语义树在独立沙盒执行（绝不抢占您本机物理鼠标），
              遇到提交、删除、付款、过账等不可逆点击前必停下并呈现实景截图，下载文件自动回链内置离线预览弹窗。
            </p>
          </div>
          <button type="button" className="btn" onClick={() => setShowPolicyEdit((v) => !v)}>
            {showPolicyEdit ? "收起白名单配置" : "管理允许域名白名单"}
          </button>
        </div>

        <div className="agent-workbench-hint" style={{ marginTop: 10, marginBottom: 0 }}>
          v2.1 安全红线：受控浏览器仅用于已获准且缺失 API 的场景；权限拒绝后严禁借由浏览器换途径重试，且沙盒演示截图与操作过程绝不作为 ERP 写入或过账成功凭据。
        </div>

        <div className="tag-strip" style={{ marginTop: 10 }}>
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>当前允许白名单域名：</span>
          {(policy?.allowedHosts || []).map((h) => (
            <span key={h} className="meta-tag brand">
              {h}
            </span>
          ))}
        </div>

        {showPolicyEdit && (
          <div style={{ marginTop: 12, padding: 12, background: "#f8fafc", borderRadius: 10, border: "1px solid var(--border-subtle)" }}>
            <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 6 }}>
              编辑允许域名（逗号或换行分隔，仅老板/经理可修改）：
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <input
                className="cell-input"
                style={{ flex: 1, minWidth: 260 }}
                value={hostsInput}
                onChange={(e) => setHostsInput(e.target.value)}
              />
              <button type="button" className="btn primary" disabled={busy || !isBoss} onClick={() => void handleSavePolicy()}>
                保存白名单
              </button>
            </div>
          </div>
        )}

        <form onSubmit={handleStart} style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <input
              className="cell-input"
              style={{ width: 320, maxWidth: "100%" }}
              placeholder="目标白名单 URL（例如 http://127.0.0.1:8080/app/query-report）"
              value={targetUrl}
              onChange={(e) => setTargetUrl(e.target.value)}
            />
            <input
              className="cell-input"
              style={{ flex: 1, minWidth: 260 }}
              placeholder="描述要浏览器执行的动作（含提交/付款/删除字样时将自动触发截图暂停门禁）"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
            />
            <button type="submit" className="btn primary" disabled={busy || !prompt.trim()}>
              {busy ? "沙盒执行中..." : "启动受控沙盒任务"}
            </button>
          </div>
        </form>

        {notice && (
          <div className="advisory-box" style={{ marginTop: 10, background: "var(--ok-bg)", borderColor: "#bbf7d0" }}>
            <strong style={{ color: "var(--ok)" }}>沙盒反馈：</strong> {notice}
          </div>
        )}
        {error && (
          <div className="advisory-box" style={{ marginTop: 10, background: "var(--danger-bg)", borderColor: "#fecaca" }}>
            <strong style={{ color: "var(--danger)" }}>安全拦截 / 提示：</strong> {error}
          </div>
        )}
      </div>

      {/* Active Task Inspection + Mandatory Screenshot Confirmation Gate */}
      {activeTask && (
        <div className="panel" style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <strong style={{ fontSize: 15 }}>沙盒任务</strong>
              <DocLink
                docId={activeTask.id}
                docType="computer_use_artifact"
                label={`${activeTask.id}（弹窗离线看全套截图与表格）`}
                onPreview={onPreviewDoc}
              />
              <span
                className={`badge ${
                  activeTask.status === "completed"
                    ? "ok"
                    : activeTask.status === "awaiting_confirm"
                      ? "warn"
                      : "danger"
                }`}
              >
                {activeTask.status === "completed"
                  ? "已安全完成"
                  : activeTask.status === "awaiting_confirm"
                    ? "已暂停 · 等待核图确认敏感点击"
                    : activeTask.status === "cancelled"
                      ? "已取消"
                      : activeTask.status}
              </span>
            </div>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
              命中白名单：{activeTask.targetHost} · {formatLocalDateTime(activeTask.updatedAt)}
            </span>
          </div>

          {/* Mandatory Confirmation Gate */}
          {activeTask.status === "awaiting_confirm" && (
            <div
              style={{
                border: "2px solid #d97706",
                background: "#fffbeb",
                borderRadius: 12,
                padding: 14,
                display: "flex",
                flexDirection: "column",
                gap: 10,
              }}
            >
              <div style={{ fontWeight: 700, color: "#92400e", fontSize: 14 }}>
                ⚠ 敏感不可逆操作前强制截图确认门禁（未获人工令牌严禁点击）
              </div>
              <div style={{ fontSize: 13, color: "#78350f" }}>
                请先仔细核对下方沙盒预检截图中的黄色高亮目标控件与参数。确认无误后点击「我已核对截图，授权执行此敏感点击」，系统将提交一次性确认令牌完成操作；否则请点击「取消操作」。
              </div>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                <button type="button" className="btn success" disabled={busy} onClick={() => void handleConfirm()}>
                  我已核对截图，授权执行此敏感点击
                </button>
                <button type="button" className="btn danger" disabled={busy} onClick={() => void handleCancel()}>
                  取消操作（不执行点击）
                </button>
              </div>
            </div>
          )}

          {/* Steps + Screenshot two-column view */}
          <div style={{ display: "grid", gridTemplateColumns: "minmax(280px, 1fr) minmax(360px, 1.3fr)", gap: 14 }}>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <h3 style={{ margin: 0, fontSize: 13.5 }}>ARIA 语义执行步骤</h3>
              {activeTask.steps.map((st) => (
                <div
                  key={st.stepNo}
                  style={{
                    padding: "8px 10px",
                    borderRadius: 8,
                    border: `1px solid ${st.status === "awaiting_confirm" ? "#f59e0b" : "var(--border-subtle)"}`,
                    background: st.status === "awaiting_confirm" ? "#fffbeb" : "#f8fafc",
                    fontSize: 12.6,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                    <strong>
                      {st.stepNo}. {st.label}
                    </strong>
                    <span
                      className={`badge ${
                        st.status === "done" ? "ok" : st.status === "awaiting_confirm" ? "warn" : ""
                      }`}
                    >
                      {st.status === "done"
                        ? "已完成"
                        : st.status === "awaiting_confirm"
                          ? "等待核图确认"
                          : st.status === "cancelled"
                            ? "已取消"
                            : "待执行"}
                    </span>
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 3 }}>
                    ARIA 节点：{st.ariaRef} · 风险等级：{st.riskLevel === "irreversible" ? "敏感不可逆" : "安全只读"}
                  </div>
                </div>
              ))}
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <h3 style={{ margin: 0, fontSize: 13.5 }}>
                最新沙盒视口截图（{latestSnap ? latestSnap.label : "暂无"}）
              </h3>
              {latestSnap ? (
                <div style={{ border: "1px solid var(--border-subtle)", borderRadius: 10, overflow: "hidden", background: "#0f172a" }}>
                  <img
                    src={resolveApiUrl(latestSnap.imageUrl)}
                    alt={latestSnap.label}
                    style={{ width: "100%", display: "block", cursor: "pointer" }}
                    onClick={() =>
                      onPreviewDoc({
                        docType: "computer_use_artifact",
                        docId: activeTask.id,
                        label: activeTask.id,
                      })
                    }
                  />
                </div>
              ) : (
                <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>暂无截图</div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* History list */}
      {tasks.length > 0 && (
        <div className="panel" style={{ padding: 14 }}>
          <h3 style={{ margin: "0 0 8px", fontSize: 14 }}>最近受控浏览器沙盒记录（{tasks.length}）</h3>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {tasks.slice(0, 8).map((t) => (
              <button
                key={t.id}
                type="button"
                className={`btn ${activeTask?.id === t.id ? "primary" : ""}`}
                onClick={() => setActiveTask(t)}
              >
                {t.id} · {t.targetHost}（{t.status === "awaiting_confirm" ? "待确认" : t.status === "completed" ? "已完成" : "已取消"}）
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
