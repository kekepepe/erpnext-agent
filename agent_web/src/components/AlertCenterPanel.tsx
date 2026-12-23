import React, { useCallback, useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import type { AlertInboxData, AlertRecord, AlertRules } from "../types/api";
import { formatLocalDateTime, formatOperatorName, formatRoleName } from "../utils/zhLabels";
import type { WorkspaceTab } from "./SidebarNav";

interface AlertCenterPanelProps {
  onNavigateTab: (tab: WorkspaceTab) => void;
  onChanged?: () => void;
}

type FilterKey = "open" | "low_stock" | "order_sla" | "backorder_overdue" | "wakeup" | "snoozed" | "resolved";

const ROLE_LABELS: Record<string, string> = {
  purchase_clerk: "采购经办",
  purchase_manager: "采购经理",
  sales_clerk: "销售经办",
  sales_manager: "销售经理",
  warehouse_clerk: "仓库/发货经办",
};

export const AlertCenterPanel: React.FC<AlertCenterPanelProps> = ({ onNavigateTab, onChanged }) => {
  const { actor } = useSession();
  const [inbox, setInbox] = useState<AlertInboxData | null>(null);
  const [filter, setFilter] = useState<FilterKey>("open");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [showRules, setShowRules] = useState(false);
  const [ruleDraft, setRuleDraft] = useState<AlertRules | null>(null);
  const [poQtyOverrides, setPoQtyOverrides] = useState<Record<string, string>>({});
  const [snoozeReasons, setSnoozeReasons] = useState<Record<string, string>>({});
  const [reshipTracking, setReshipTracking] = useState<Record<string, { carrier: string; tracking: string }>>({});

  const loadInbox = useCallback(
    async (autoScan = false) => {
      setBusy(true);
      setError("");
      try {
        const data = await apiClient.listAlerts(actor, { status: "all", autoScan });
        setInbox(data);
        setRuleDraft(data.rules);
        if (onChanged) onChanged();
      } catch (err) {
        setError(err instanceof Error ? err.message : "加载预警中心失败");
      } finally {
        setBusy(false);
      }
    },
    [actor, onChanged],
  );

  useEffect(() => {
    void loadInbox(true);
  }, [loadInbox]);

  const handleScanNow = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const data = await apiClient.scanAlerts(actor);
      setInbox(data);
      setRuleDraft(data.rules);
      setNotice(
        `巡检完成：检出 ${data.activeDetected ?? 0} 条活跃异常，自动解除 ${data.autoResolvedCount ?? 0} 条已处理预警。`,
      );
      if (onChanged) onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "执行主动巡检失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveRules = async () => {
    if (!ruleDraft) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiClient.updateAlertRules(ruleDraft, actor);
      const data = await apiClient.scanAlerts(actor);
      setInbox(data);
      setRuleDraft(data.rules);
      setNotice("预警规则已保存，并已按新阈值重新巡检。");
      if (onChanged) onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存预警规则失败");
    } finally {
      setBusy(false);
    }
  };

  const handleDraftPo = async (alert: AlertRecord) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const qtyOverride = poQtyOverrides[alert.id] || String(alert.payload.suggestedRestockQty || "");
      const res = await apiClient.draftPoFromAlert(
        alert.id,
        {
          quantity: qtyOverride || undefined,
          supplierId: String(alert.payload.preferredSupplierId || "") || undefined,
          approvalMode: 2,
          note: "主动预警中心一键草拟补货",
        },
        actor,
      );
      setNotice(res.message);
      await loadInbox(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "一键草拟采购单失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSnooze = async (alert: AlertRecord, hours: number) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const reason = snoozeReasons[alert.id] || `暂缓 ${hours} 小时后再提醒`;
      await apiClient.snoozeAlert(alert.id, hours, reason, actor);
      setNotice(`已暂缓预警 ${alert.id}（${hours} 小时内不重复提醒）。`);
      await loadInbox(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "暂缓预警失败");
    } finally {
      setBusy(false);
    }
  };

  const handleResolve = async (alert: AlertRecord) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiClient.resolveAlert(alert.id, "已在预警中心确认处理", actor);
      setNotice(`预警 ${alert.id} 已标记为已解决。`);
      await loadInbox(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "标记已处理失败");
    } finally {
      setBusy(false);
    }
  };

  const handleReshipWakeup = async (todoId: string) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const cfg = reshipTracking[todoId] || { carrier: "顺丰速运", tracking: "" };
      await apiClient.reshipFromWakeupTodo(todoId, cfg.carrier, cfg.tracking, actor);
      setNotice(`到货待补发任务 ${todoId} 已一键完成补发并生成随箱装箱单！`);
      await loadInbox(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "一键补发失败");
    } finally {
      setBusy(false);
    }
  };

  const summary = inbox?.summary;
  const allAlerts = inbox?.alerts ?? [];
  const wakeupTodos = inbox?.wakeupTodos ?? [];

  const filteredAlerts = allAlerts.filter((a) => {
    if (filter === "open") return a.status === "open";
    if (filter === "low_stock") return a.status === "open" && a.category === "low_stock";
    if (filter === "order_sla") return a.status === "open" && a.category === "order_sla";
    if (filter === "backorder_overdue") return a.status === "open" && a.category === "backorder_overdue";
    if (filter === "snoozed") return a.status === "snoozed";
    if (filter === "resolved") return a.status === "resolved";
    return false;
  });

  return (
    <main className="workspace-single" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="panel" style={{ padding: 18 }} data-agent-field="alert-center-header">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>主动预警提醒中心（热销低库存预警 + 加急/超时订单提醒）</h2>
            <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--text-muted)" }}>
              自动按可用库存（现存 + 在途 - 已占）监控 A/B 类热销与常用件安全阈值，一键让智能助手草拟采购单；实时捕获加急/超时未处理单据与逾期补发，支持防刷屏去重、暂缓与条件解除自动闭环。
            </p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn" onClick={() => setShowRules((v) => !v)} disabled={busy}>
              {showRules ? "收起预警规则" : "配置阈值与时效规则"}
            </button>
            <button className="btn primary" onClick={handleScanNow} disabled={busy}>
              {busy ? "巡检中..." : "立即全量巡检"}
            </button>
          </div>
        </div>

        <div className="agent-workbench-hint" style={{ marginTop: 10, marginBottom: 0 }}>
          v2.1 衔接说明：对话助手中的「读取预警」工具为严格只读（绝不自动触发写入式巡检、暂缓或关闭预警）；需要执行全量巡检、暂缓、人工结案或一键补发时请在此工作台操作。
        </div>

        {/* KPI summary row */}
        <div
          data-agent-field="alert-kpi-row"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
            gap: 10,
            marginTop: 14,
          }}
        >
          <div className="panel" style={{ padding: 12, background: "var(--bg-subtle)" }}>
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>待处理预警总数</div>
            <div style={{ fontSize: 22, fontWeight: 700, marginTop: 4 }}>{summary?.badgeTotal ?? 0}</div>
          </div>
          <div className="panel" style={{ padding: 12, background: "#fef2f2", borderColor: "#fecaca" }}>
            <div style={{ fontSize: 12, color: "#991b1b" }}>严重 / 加急</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: "#dc2626", marginTop: 4 }}>
              {summary?.criticalCount ?? 0}
            </div>
          </div>
          <div className="panel" style={{ padding: 12, background: "#fffbeb", borderColor: "#fde68a" }}>
            <div style={{ fontSize: 12, color: "#92400e" }}>热销 / 常用低库存</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: "#d97706", marginTop: 4 }}>
              {summary?.lowStockCount ?? 0}
            </div>
          </div>
          <div className="panel" style={{ padding: 12, background: "#eff6ff", borderColor: "#bfdbfe" }}>
            <div style={{ fontSize: 12, color: "#1e40af" }}>加急 / 超时未处理订单</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: "#2563eb", marginTop: 4 }}>
              {summary?.orderSlaCount ?? 0}
            </div>
          </div>
          <div className="panel" style={{ padding: 12, background: "#f0fdf4", borderColor: "#bbf7d0" }}>
            <div style={{ fontSize: 12, color: "#166534" }}>到货唤醒待补发</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: "#16a34a", marginTop: 4 }}>
              {summary?.openWakeupCount ?? 0}
            </div>
          </div>
        </div>

        {notice && (
          <div
            style={{
              marginTop: 12,
              padding: "10px 12px",
              borderRadius: 8,
              background: "#ecfdf5",
              border: "1px solid #a7f3d0",
              color: "#065f46",
              fontSize: 13,
            }}
          >
            {notice}
          </div>
        )}
        {error && (
          <div
            style={{
              marginTop: 12,
              padding: "10px 12px",
              borderRadius: 8,
              background: "#fef2f2",
              border: "1px solid #fecaca",
              color: "#991b1b",
              fontSize: 13,
            }}
          >
            {error}
          </div>
        )}

        {/* Alert Rules Editor */}
        {showRules && ruleDraft && (
          <div
            style={{
              marginTop: 14,
              padding: 14,
              borderRadius: 10,
              background: "var(--bg-subtle)",
              border: "1px solid var(--border-subtle)",
            }}
          >
            <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 10 }}>主动预警阈值与处理时效规则</div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10 }}>
              <label style={{ fontSize: 12.5 }}>
                安全库存缓冲天数
                <input
                  type="number"
                  min={0}
                  max={60}
                  value={ruleDraft.safetyDays}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, safetyDays: Number(e.target.value) })}
                  style={{ width: "100%", marginTop: 4 }}
                />
              </label>
              <label style={{ fontSize: 12.5 }}>
                建议补货目标覆盖天数
                <input
                  type="number"
                  min={1}
                  max={120}
                  value={ruleDraft.restockTargetDays}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, restockTargetDays: Number(e.target.value) })}
                  style={{ width: "100%", marginTop: 4 }}
                />
              </label>
              <label style={{ fontSize: 12.5 }}>
                加急订单处理时限（小时）
                <input
                  type="number"
                  step={0.5}
                  min={0.5}
                  max={72}
                  value={ruleDraft.urgentSlaHours}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, urgentSlaHours: Number(e.target.value) })}
                  style={{ width: "100%", marginTop: 4 }}
                />
              </label>
              <label style={{ fontSize: 12.5 }}>
                待经理审批处理时限（小时）
                <input
                  type="number"
                  step={0.5}
                  min={0.5}
                  max={240}
                  value={ruleDraft.pendingApprovalSlaHours}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, pendingApprovalSlaHours: Number(e.target.value) })}
                  style={{ width: "100%", marginTop: 4 }}
                />
              </label>
              <label style={{ fontSize: 12.5 }}>
                常规未处理时限（小时）
                <input
                  type="number"
                  min={1}
                  max={720}
                  value={ruleDraft.normalSlaHours}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, normalSlaHours: Number(e.target.value) })}
                  style={{ width: "100%", marginTop: 4 }}
                />
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, paddingTop: 18 }}>
                <input
                  type="checkbox"
                  checked={ruleDraft.includeCWithMinStock}
                  onChange={(e) => setRuleDraft({ ...ruleDraft, includeCWithMinStock: e.target.checked })}
                />
                同时监控设了最低库存的 C 类慢动件
              </label>
            </div>
            <div style={{ marginTop: 10, display: "flex", justifyContent: "flex-end" }}>
              <button className="btn primary" onClick={handleSaveRules} disabled={busy}>
                保存规则并立即重新巡检
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Filter Tabs */}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {(
          [
            ["open", `全部未处理 (${summary?.openTotal ?? 0})`],
            ["low_stock", `热销/常用低库存 (${summary?.lowStockCount ?? 0})`],
            ["order_sla", `加急/超时订单 (${summary?.orderSlaCount ?? 0})`],
            ["backorder_overdue", `逾期补发 (${summary?.backorderOverdueCount ?? 0})`],
            ["wakeup", `到货唤醒待补发 (${summary?.openWakeupCount ?? 0})`],
            ["snoozed", `已暂缓 (${summary?.snoozedCount ?? 0})`],
            ["resolved", `已解决 (${summary?.resolvedCount ?? 0})`],
          ] as [FilterKey, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            className={filter === key ? "btn primary" : "btn"}
            style={{ fontSize: 12.5, padding: "6px 12px" }}
            onClick={() => setFilter(key)}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Wakeup Todos Tab */}
      {filter === "wakeup" ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {wakeupTodos.length === 0 ? (
            <div className="panel" style={{ padding: 24, textAlign: "center", color: "var(--text-muted)" }}>
              当前暂无到货唤醒的待补发欠货单。
            </div>
          ) : (
            wakeupTodos.map((todo) => {
              const cfg = reshipTracking[todo.id] || { carrier: "顺丰速运", tracking: "" };
              return (
                <div key={todo.id} className="panel" style={{ padding: 14, borderLeft: "4px solid #16a34a" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <strong>
                      [到货可补发] {todo.salesOrderId} · {todo.customerName} · {todo.productName}
                    </strong>
                    <span className="badge ok">待补 {todo.backorderQty} / 刚入库 {todo.restockedQty}</span>
                  </div>
                  <p style={{ margin: "6px 0 10px", fontSize: 13, color: "var(--text-muted)" }}>{todo.message}</p>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                    <input
                      placeholder="快递公司"
                      value={cfg.carrier}
                      onChange={(e) =>
                        setReshipTracking({ ...reshipTracking, [todo.id]: { ...cfg, carrier: e.target.value } })
                      }
                      style={{ width: 120 }}
                    />
                    <input
                      placeholder="补发快递单号（可选）"
                      value={cfg.tracking}
                      onChange={(e) =>
                        setReshipTracking({ ...reshipTracking, [todo.id]: { ...cfg, tracking: e.target.value } })
                      }
                      style={{ width: 200 }}
                    />
                    <button className="btn primary" onClick={() => handleReshipWakeup(todo.id)} disabled={busy}>
                      一键补发并生成装箱单
                    </button>
                    <button className="btn" onClick={() => onNavigateTab("fulfillment")}>
                      前往欠货补发池
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      ) : (
        /* Main Alerts List */
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {filteredAlerts.length === 0 ? (
            <div className="panel" style={{ padding: 24, textAlign: "center", color: "var(--text-muted)" }}>
              该分类下暂无预警记录。
            </div>
          ) : (
            filteredAlerts.map((alert) => {
              const p = alert.payload || {};
              const borderColor =
                alert.status === "resolved"
                  ? "#16a34a"
                  : alert.severity === "critical"
                    ? "#dc2626"
                    : "#d97706";
              const targetTab = (p.targetTab as WorkspaceTab | undefined) || "orders";

              return (
                <div
                  key={alert.id}
                  className="panel"
                  style={{ padding: 15, borderLeft: `4px solid ${borderColor}` }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <span
                        className={`badge ${
                          alert.status === "resolved"
                            ? "ok"
                            : alert.severity === "critical"
                              ? "danger"
                              : "warn"
                        }`}
                      >
                        {alert.status === "resolved"
                          ? "已解决"
                          : alert.status === "snoozed"
                            ? "已暂缓"
                            : alert.severity === "critical"
                              ? "严重/加急"
                              : "预警"}
                      </span>
                      <strong style={{ fontSize: 14.5 }}>{alert.title}</strong>
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      责任角色：{ROLE_LABELS[alert.targetRole] || formatRoleName(alert.targetRole)} · 预警编号 {alert.id}
                    </div>
                  </div>

                  <p style={{ margin: "8px 0", fontSize: 13.5, lineHeight: 1.5 }}>{alert.message}</p>

                  {alert.category === "low_stock" && (
                    <div
                      style={{
                        display: "flex",
                        gap: 14,
                        flexWrap: "wrap",
                        fontSize: 12.5,
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-subtle)",
                        marginBottom: 10,
                      }}
                    >
                      <span>ABC 等级：<strong>{String(p.abcClass || "-")}</strong>{p.isFrequentlyUsed ? "（常用件）" : ""}</span>
                      <span>现存：<strong>{String(p.stockQty || 0)}</strong></span>
                      <span>在途：<strong>{String(p.onOrderQty || 0)}</strong></span>
                      <span>已占：<strong>{String(p.committedQty || 0)}</strong></span>
                      <span>可用库存：<strong>{String(p.availableQty || 0)}</strong></span>
                      <span>安全阈值：<strong>{String(p.thresholdQty || 0)}</strong></span>
                      <span>可售天数：<strong>{String(p.daysOfCover || "-")} 天</strong></span>
                      <span>推荐供应商：<strong>{String(p.preferredSupplierName || "-")}</strong></span>
                    </div>
                  )}

                  {alert.linkedActionId && (
                    <div style={{ fontSize: 12.5, color: "#047857", marginBottom: 8 }}>
                      已关联自动草拟采购单：<strong>{alert.linkedActionId}</strong>（可在「中英销售单与采购单」工作台审单并导出）
                    </div>
                  )}

                  {alert.status === "snoozed" && (
                    <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginBottom: 8 }}>
                      暂缓至：{formatLocalDateTime(alert.snoozedUntil)} · 原因：{alert.snoozeReason}
                    </div>
                  )}

                  {alert.status === "resolved" && (
                    <div style={{ fontSize: 12.5, color: "#15803d" }}>
                      解除原因：{alert.resolvedReason}（处理人：{formatOperatorName(alert.resolvedBy || "system")} ·{" "}
                      {formatLocalDateTime(alert.resolvedAt)}）
                    </div>
                  )}

                  {alert.status !== "resolved" && (
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginTop: 8 }}>
                      {alert.category === "low_stock" && (
                        <>
                          <label style={{ fontSize: 12.5, display: "flex", alignItems: "center", gap: 6 }}>
                            补货数：
                            <input
                              type="number"
                              min={1}
                              value={poQtyOverrides[alert.id] ?? String(p.suggestedRestockQty || "50")}
                              onChange={(e) => setPoQtyOverrides({ ...poQtyOverrides, [alert.id]: e.target.value })}
                              style={{ width: 88 }}
                            />
                          </label>
                          <button className="btn primary" onClick={() => handleDraftPo(alert)} disabled={busy}>
                            一键让 Agent 草拟采购单
                          </button>
                        </>
                      )}

                      {alert.category !== "low_stock" && (
                        <button className="btn primary" onClick={() => onNavigateTab(targetTab)}>
                          一键前往处理
                        </button>
                      )}

                      <input
                        placeholder="暂缓理由（可选）"
                        value={snoozeReasons[alert.id] || ""}
                        onChange={(e) => setSnoozeReasons({ ...snoozeReasons, [alert.id]: e.target.value })}
                        style={{ width: 170, fontSize: 12.5 }}
                      />
                      <button className="btn" onClick={() => handleSnooze(alert, 24)} disabled={busy}>
                        暂缓 24h
                      </button>
                      <button className="btn" onClick={() => handleResolve(alert)} disabled={busy}>
                        标记已处理
                      </button>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </main>
  );
};
