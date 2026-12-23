import React, { useCallback, useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import type { EvolutionConfig, EvolutionOverviewData } from "../types/api";
import { formatLocalDateTime, formatOperatorName } from "../utils/zhLabels";

interface WorkflowWorkshopPanelProps {
  onWorkflowsChanged?: () => void;
  onTryPrompt?: (prompt: string) => void;
}

const BOSS_ROLES = new Set(["sales_manager", "purchase_manager", "director", "system_manager", "R1业务负责人", "R1销售经理", "R1采购经理", "System Manager"]);

export const WorkflowWorkshopPanel: React.FC<WorkflowWorkshopPanelProps> = ({
  onWorkflowsChanged,
  onTryPrompt,
}) => {
  const { actor } = useSession();
  const isBoss = BOSS_ROLES.has(actor.role);

  const [overview, setOverview] = useState<EvolutionOverviewData | null>(null);
  const [cfgDraft, setCfgDraft] = useState<EvolutionConfig | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [rejectReasons, setRejectReasons] = useState<Record<string, string>>({});
  const [showConfig, setShowConfig] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await apiClient.getEvolutionOverview(actor);
      setOverview(data);
      setCfgDraft(data.config);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载工作流工坊失败");
    }
  }, [actor]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleRunReflection = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await apiClient.runWeeklyReflection("manual", actor);
      setNotice(res.report.summary);
      await load();
      onWorkflowsChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "执行周日复盘失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveConfig = async () => {
    if (!cfgDraft) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiClient.updateEvolutionConfig(cfgDraft, actor);
      setCfgDraft(updated);
      setNotice("已保存每周周日高阈值自进化策略。");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存策略失败");
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async (candidateId: string, title: string) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await apiClient.approveWorkflowCandidate(candidateId, {}, actor);
      setNotice(`已批准转正「${title}」为企业级 L1 内置工作流（${res.workflow.id}，v${res.workflow.version}）！员工下次对话将直接命中。`);
      await load();
      onWorkflowsChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "批准转正失败");
    } finally {
      setBusy(false);
    }
  };

  const handleReject = async (candidateId: string) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const reason = rejectReasons[candidateId] || "非公司长期通用需求，员工用个人快捷指令即可";
      await apiClient.rejectWorkflowCandidate(candidateId, reason, actor);
      setNotice("已驳回该候选工作流并将其需求簇加入防打扰忽略池，后续周日复盘不再重复提议。");
      await load();
      onWorkflowsChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "驳回失败");
    } finally {
      setBusy(false);
    }
  };

  const handleToggle = async (workflowId: string, nextStatus: "active" | "disabled") => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiClient.toggleEvolvedWorkflow(workflowId, nextStatus, actor);
      setNotice(nextStatus === "active" ? "已重新启用该自进化 L1 工作流。" : "已停用该自进化 L1 工作流。");
      await load();
      onWorkflowsChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "切换状态失败");
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (workflowId: string) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await apiClient.rollbackEvolvedWorkflow(workflowId, actor);
      setNotice(
        res.rollbackMode === "disabled_from_v1"
          ? "该工作流当前为 v1，已安全回滚并停用。"
          : `已成功回滚至上一稳定版本（v${res.workflow.version}）。`,
      );
      await load();
      onWorkflowsChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "回滚失败");
    } finally {
      setBusy(false);
    }
  };

  const handleUnignore = async (clusterKey: string) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiClient.removeIgnoredCluster(clusterKey, actor);
      setNotice(`已将需求簇「${clusterKey}」移出忽略池，未来达标后可重新参与周日复盘。`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "移出忽略池失败");
    } finally {
      setBusy(false);
    }
  };

  const pendingCandidates = (overview?.candidates || []).filter((c) => c.status === "pending_boss");
  const latestReport = overview?.reports?.[0] || null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Top Banner */}
      <div className="panel" style={{ padding: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <h2 style={{ margin: 0, fontSize: 17 }}>自进化工作流工坊（每周周日高阈值复盘）</h2>
              <span className={`badge ${pendingCandidates.length > 0 ? "warn" : "ok"}`}>
                待老板审批：{pendingCandidates.length} 项
              </span>
              <span className="badge brand">已转正 L1：{overview?.activeEvolvedCount ?? 0} 项</span>
              {!isBoss && <span className="badge">当前身份只读（需经理/老板角色审批）</span>}
            </div>
            <p style={{ margin: "6px 0 0", fontSize: 12.8, color: "var(--text-secondary)", lineHeight: 1.55 }}>
              每周周日 {overview?.config.scheduleHour ?? 20}:00 自动汇总近 {overview?.config.lookbackDays ?? 30} 天员工真实执行轨迹。
              仅当某类需求达到高阈值（≥{overview?.config.minOccurrences ?? 5} 次成功，或 ≥{overview?.config.minDistinctUsers ?? 2} 位员工且 ≥{overview?.config.minMultiUserOccurrences ?? 3} 次，一致率 ≥{Math.round((overview?.config.minConsistency ?? 0.7) * 100)}%）时才提炼提案送老板审批；
              <strong> 若本周无达标高频需求则保持空周静默，绝不刷屏打扰。</strong>
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" className="btn" onClick={() => setShowConfig((v) => !v)}>
              {showConfig ? "收起高阈值配置" : "调整高阈值与定时"}
            </button>
            <button type="button" className="btn primary" disabled={busy} onClick={() => void handleRunReflection()}>
              {busy ? "复盘分析中..." : "立即执行一次周日复盘"}
            </button>
          </div>
        </div>

        <div className="agent-workbench-hint" style={{ marginTop: 10, marginBottom: 0 }}>
          v2.1 衔接说明：老板批准转正的企业操作模板会自动提供给对话助手的「读取企业操作模板」工具用于推荐步骤；停用或回滚后立即失效，绝不扩大岗位权限、绝不跳过人工确认或覆盖本轮「仅查询」限制。
        </div>

        {notice && (
          <div className="advisory-box" style={{ marginTop: 12, background: "var(--ok-bg)", borderColor: "#bbf7d0" }}>
            <strong style={{ color: "var(--ok)" }}>执行反馈：</strong> {notice}
          </div>
        )}
        {error && (
          <div className="advisory-box" style={{ marginTop: 12, background: "var(--danger-bg)", borderColor: "#fecaca" }}>
            <strong style={{ color: "var(--danger)" }}>提示：</strong> {error}
          </div>
        )}

        {latestReport && (
          <div
            style={{
              marginTop: 12,
              padding: "10px 12px",
              borderRadius: 10,
              background: latestReport.silentWeek ? "#f8fafc" : "#eff6ff",
              border: `1px solid ${latestReport.silentWeek ? "var(--border-subtle)" : "#bfdbfe"}`,
              fontSize: 12.6,
              color: "var(--text-secondary)",
            }}
          >
            <span className={`badge ${latestReport.silentWeek ? "" : "brand"}`} style={{ marginRight: 8 }}>
              {latestReport.silentWeek ? "最近复盘：空周静默" : `最近复盘：产出 ${latestReport.proposalsGenerated} 条提案`}
            </span>
            <span>{latestReport.summary}</span>
            <span style={{ marginLeft: 8, color: "var(--text-muted)" }}>
              （{formatLocalDateTime(latestReport.createdAt)} · 触发人：{formatOperatorName(latestReport.triggeredBy)}）
            </span>
          </div>
        )}
      </div>

      {/* High Threshold Configuration Drawer */}
      {showConfig && cfgDraft && (
        <div className="panel" style={{ padding: 16 }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 14.5 }}>高阈值过滤与周日定时策略（仅老板/经理可保存）</h3>
          <div className="meta-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
            <div className="meta-box">
              <div className="label">每周复盘时间（周日）</div>
              <input
                type="number"
                min={0}
                max={23}
                className="cell-input"
                value={cfgDraft.scheduleHour}
                onChange={(e) => setCfgDraft({ ...cfgDraft, scheduleHour: Number(e.target.value) })}
              />
            </div>
            <div className="meta-box">
              <div className="label">回看窗口（天）</div>
              <input
                type="number"
                min={7}
                max={180}
                className="cell-input"
                value={cfgDraft.lookbackDays}
                onChange={(e) => setCfgDraft({ ...cfgDraft, lookbackDays: Number(e.target.value) })}
              />
            </div>
            <div className="meta-box">
              <div className="label">累计最低成功次数</div>
              <input
                type="number"
                min={2}
                max={100}
                className="cell-input"
                value={cfgDraft.minOccurrences}
                onChange={(e) => setCfgDraft({ ...cfgDraft, minOccurrences: Number(e.target.value) })}
              />
            </div>
            <div className="meta-box">
              <div className="label">跨人共识人数阈值</div>
              <input
                type="number"
                min={1}
                max={20}
                className="cell-input"
                value={cfgDraft.minDistinctUsers}
                onChange={(e) => setCfgDraft({ ...cfgDraft, minDistinctUsers: Number(e.target.value) })}
              />
            </div>
            <div className="meta-box">
              <div className="label">跨人共识最低次数</div>
              <input
                type="number"
                min={2}
                max={100}
                className="cell-input"
                value={cfgDraft.minMultiUserOccurrences}
                onChange={(e) => setCfgDraft({ ...cfgDraft, minMultiUserOccurrences: Number(e.target.value) })}
              />
            </div>
            <div className="meta-box">
              <div className="label">步骤一致率下限（0.5-1）</div>
              <input
                type="number"
                step={0.05}
                min={0.5}
                max={1}
                className="cell-input"
                value={cfgDraft.minConsistency}
                onChange={(e) => setCfgDraft({ ...cfgDraft, minConsistency: Number(e.target.value) })}
              />
            </div>
          </div>
          <div style={{ marginTop: 10, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={cfgDraft.emptyWeekSilent}
                onChange={(e) => setCfgDraft({ ...cfgDraft, emptyWeekSilent: e.target.checked })}
              />
              空周静默模式（本周无达标高频需求时不产生任何提案或提醒）
            </label>
            <button type="button" className="btn primary" disabled={busy || !isBoss} onClick={() => void handleSaveConfig()}>
              保存高阈值配置
            </button>
          </div>
        </div>
      )}

      {/* Pending Boss Approval Candidates */}
      <div className="panel" style={{ padding: 16 }}>
        <h3 style={{ margin: "0 0 10px", fontSize: 15 }}>待老板审批的候选工作流提案（{pendingCandidates.length}）</h3>
        {pendingCandidates.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--text-muted)", padding: "8px 0" }}>
            当前没有待审批的候选工作流。系统坚持高阈值宁缺毋滥，员工平时高频自定义操作达标后，将在周日复盘时汇总呈现于此。
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {pendingCandidates.map((cand) => (
              <div
                key={cand.id}
                style={{
                  border: "1px solid #bfdbfe",
                  background: "#f8fbff",
                  borderRadius: 12,
                  padding: 14,
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <strong style={{ fontSize: 15 }}>{cand.title}</strong>
                      <span className="badge warn">待老板审批</span>
                      <span className={`badge ${cand.sandboxCheck.passed ? "ok" : "danger"}`}>
                        {cand.sandboxCheck.passed ? "沙盒白名单校验通过" : "沙盒拦截"}
                      </span>
                    </div>
                    <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--text-secondary)" }}>{cand.description}</p>
                  </div>
                  <span style={{ fontSize: 12, color: "var(--text-muted)" }}>编号：{cand.id}</span>
                </div>

                {/* Evidence metrics */}
                <div className="tag-strip">
                  <span className="meta-tag brand">近30天成功：{cand.evidence.occurrences30d} 次</span>
                  <span className="meta-tag ok">本周活跃：{cand.evidence.occurrences7d} 次</span>
                  <span className="meta-tag">覆盖员工：{cand.evidence.distinctUsers} 人</span>
                  <span className="meta-tag">工具链一致率：{Math.round((cand.evidence.consistencyRate || 0) * 100)}%</span>
                  <span className="meta-tag">正反馈率：{Math.round((cand.evidence.positiveRate || 0) * 100)}%</span>
                  <span className="meta-tag ok">预计每周省时：约 {cand.evidence.estimatedWeeklyMinutesSaved} 分钟</span>
                </div>

                {/* Step blueprint */}
                <div style={{ background: "#fff", border: "1px solid var(--border-subtle)", borderRadius: 8, padding: 10 }}>
                  <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 6 }}>
                    固化工具步骤链（受控白名单 · {cand.sandboxCheck.notes}）：
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                    {cand.stepTemplates.map((st, idx) => (
                      <React.Fragment key={st.stepNo}>
                        <span className="badge brand">
                          {st.stepNo}. {st.title}
                        </span>
                        {idx < cand.stepTemplates.length - 1 && <span style={{ color: "var(--text-muted)" }}>→</span>}
                      </React.Fragment>
                    ))}
                  </div>
                  {cand.evidence.samplePrompts?.length > 0 && (
                    <div style={{ marginTop: 8, fontSize: 12, color: "var(--text-secondary)" }}>
                      员工典型问法：{cand.evidence.samplePrompts.slice(0, 2).map((p) => `「${p}」`).join("、")}
                    </div>
                  )}
                </div>

                {/* Boss Actions */}
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn success"
                    disabled={busy || !isBoss}
                    onClick={() => void handleApprove(cand.id, cand.title)}
                  >
                    批准转正为内置 L1 工作流
                  </button>
                  <input
                    className="cell-input"
                    style={{ flex: 1, minWidth: 200 }}
                    placeholder="如需驳回，可填写原因（驳回后加入忽略池，不再重复打扰）"
                    value={rejectReasons[cand.id] || ""}
                    onChange={(e) => setRejectReasons((prev) => ({ ...prev, [cand.id]: e.target.value }))}
                  />
                  <button
                    type="button"
                    className="btn danger"
                    disabled={busy || !isBoss}
                    onClick={() => void handleReject(cand.id)}
                  >
                    驳回并加入忽略池
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Promoted Active/Disabled Evolved L1 Workflows */}
      <div className="panel" style={{ padding: 16 }}>
        <h3 style={{ margin: "0 0 10px", fontSize: 15 }}>
          已转正的企业级自进化 L1 工作流（{overview?.evolvedWorkflows.length ?? 0}）
        </h3>
        {!overview?.evolvedWorkflows.length ? (
          <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
            尚无已转正的自进化工作流。老板批准上方候选提案后，工作流将立即上线并在此统一管理版本与启停。
          </div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>工作流名称与标识</th>
                  <th>版本 / 状态</th>
                  <th>命中次数</th>
                  <th>批准人 / 时间</th>
                  <th>治理操作</th>
                </tr>
              </thead>
              <tbody>
                {overview.evolvedWorkflows.map((wf) => (
                  <tr key={wf.id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{wf.name}</div>
                      <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>{wf.description}</div>
                      <div className="tag-strip" style={{ marginTop: 4 }}>
                        {wf.triggerKeywords.slice(0, 6).map((kw) => (
                          <span key={kw} className="meta-tag">
                            {kw}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <span className="badge brand">v{wf.version}</span>
                        <span className={`badge ${wf.status === "active" ? "ok" : "warn"}`}>
                          {wf.status === "active" ? "已上线运行" : "已停用"}
                        </span>
                      </div>
                    </td>
                    <td>{wf.hitCount} 次</td>
                    <td style={{ fontSize: 12.2, color: "var(--text-secondary)" }}>
                      <div>{formatOperatorName(wf.approvedBy)}</div>
                      <div>{formatLocalDateTime(wf.approvedAt)}</div>
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        {onTryPrompt && wf.status === "active" && (
                          <button type="button" className="btn" onClick={() => onTryPrompt(wf.samplePrompt)}>
                            立即试跑
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn"
                          disabled={busy || !isBoss}
                          onClick={() => void handleToggle(wf.id, wf.status === "active" ? "disabled" : "active")}
                        >
                          {wf.status === "active" ? "停用" : "重新启用"}
                        </button>
                        <button
                          type="button"
                          className="btn danger"
                          disabled={busy || !isBoss}
                          onClick={() => void handleRollback(wf.id)}
                        >
                          版本回滚
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Weekly Reflection Reports + Ignored Clusters */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 14 }}>
        <div className="panel" style={{ padding: 16 }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 14.5 }}>每周周日复盘日志（最近 {overview?.reports.length ?? 0} 次）</h3>
          {!overview?.reports.length ? (
            <div style={{ fontSize: 12.8, color: "var(--text-muted)" }}>暂无复盘记录，可点击右上角「立即执行一次周日复盘」。</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {overview.reports.slice(0, 6).map((rp) => (
                <div key={rp.id} style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)", fontSize: 12.5 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 4 }}>
                    <span className={`badge ${rp.silentWeek ? "" : "brand"}`}>
                      {rp.silentWeek ? "空周静默" : `产出 ${rp.proposalsGenerated} 条提案`}
                    </span>
                    <span style={{ color: "var(--text-muted)" }}>{formatLocalDateTime(rp.createdAt)}</span>
                  </div>
                  <div style={{ color: "var(--text-secondary)", lineHeight: 1.5 }}>{rp.summary}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="panel" style={{ padding: 16 }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 14.5 }}>
            已驳回忽略需求池（{overview?.ignoredClusters.length ?? 0}）
          </h3>
          {!overview?.ignoredClusters.length ? (
            <div style={{ fontSize: 12.8, color: "var(--text-muted)" }}>
              暂无被驳回忽略的需求簇。老板驳回候选工作流后会自动进入此池，避免每周重复打扰。
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {overview.ignoredClusters.map((ig) => (
                <div
                  key={ig.clusterKey}
                  style={{
                    padding: 10,
                    borderRadius: 8,
                    border: "1px solid var(--border-subtle)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                  }}
                >
                  <div style={{ fontSize: 12.5 }}>
                    <strong>{ig.clusterKey}</strong>
                    <div style={{ color: "var(--text-secondary)", marginTop: 2 }}>{ig.reason}</div>
                  </div>
                  <button
                    type="button"
                    className="btn"
                    disabled={busy || !isBoss}
                    onClick={() => void handleUnignore(ig.clusterKey)}
                  >
                    移出忽略
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
