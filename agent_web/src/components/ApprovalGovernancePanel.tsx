import React, { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import type { AuditLogRecord, CustomerOption, ProductOption, SkuAliasRecord } from "../types/api";
import {
  formatActorDisplay,
  formatAuditAction,
  formatAuditResult,
  formatAuditTarget,
  formatLocalDateTime,
  formatOperatorName,
} from "../utils/zhLabels";

interface ApprovalGovernancePanelProps {
  customers: CustomerOption[];
  products: ProductOption[];
  onPolicyChanged: () => Promise<void>;
  onOpenAgentPermissions?: () => void;
}

export const ApprovalGovernancePanel: React.FC<ApprovalGovernancePanelProps> = ({
  customers,
  products,
  onPolicyChanged,
  onOpenAgentPermissions,
}) => {
  const { actor } = useSession();
  const [requireMgr, setRequireMgr] = useState(true);
  const [aliases, setAliases] = useState<SkuAliasRecord[]>([]);
  const [logs, setLogs] = useState<AuditLogRecord[]>([]);
  const [rawText, setRawText] = useState("");
  const [productId, setProductId] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const loadAll = async () => {
    const [pol, al, lg] = await Promise.all([
      apiClient.getApprovalPolicy(actor),
      apiClient.listAliases(actor),
      apiClient.listAuditLogs(actor),
    ]);
    setRequireMgr(pol.requireManagerApproval);
    setAliases(al);
    setLogs(lg);
    if (!productId && products.length > 0) setProductId(products[0].id);
  };

  useEffect(() => {
    void loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [products, actor]);

  const handleTogglePolicy = async (nextVal: boolean) => {
    setMsg(null);
    try {
      const updated = await apiClient.updateApprovalPolicy(nextVal, actor);
      setRequireMgr(updated.requireManagerApproval);
      await onPolicyChanged();
      setMsg({
        type: "ok",
        text: updated.requireManagerApproval
          ? "已切换为「两阶段审批」：经办人工编辑提交 → 经理复核确认/退回。"
          : "已切换为「单人自确认模式」：经办人工核对无误后可直接确认定稿，无需经理二次审批。",
      });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "策略更新失败" });
    }
  };

  const handleAddAlias = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rawText.trim() || !productId) return;
    setMsg(null);
    try {
      await apiClient.upsertAlias({ rawText: rawText.trim(), productId, customerId }, actor);
      setRawText("");
      await loadAll();
      setMsg({ type: "ok", text: "SKU 别名已写入记忆库，下次同款询价将优先精确命中。" });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "新增别名失败" });
    }
  };

  const handleDeleteAlias = async (id: number) => {
    await apiClient.deleteAlias(id, actor);
    await loadAll();
  };

  return (
    <div style={{ display: "grid", gap: 18, maxWidth: 1080 }}>
      {onOpenAgentPermissions && (
        <section className="panel">
          <div className="panel-header">
            <div>
              <h2>Agent 权限与自动化设置（v2.1 岗位工具与数据范围治理）</h2>
              <div style={{ fontSize: 12.5, color: "var(--text-muted)", marginTop: 3 }}>
                按岗位查看和配置 34 项受控工具、导出开关、脱敏模型传递、仓库范围、敏感字段屏蔽及变更审计记录。
              </div>
            </div>
            <button type="button" className="btn primary" onClick={onOpenAgentPermissions}>
              前往 Agent 权限与自动化设置 →
            </button>
          </div>
        </section>
      )}
      <section className="panel">
        <div className="panel-header">
          <h2>审批流策略开关（经理复核 ↔ 单人自确认）</h2>
          <span className={`badge ${requireMgr ? "brand" : "ok"}`}>
            {requireMgr ? "当前：两阶段（经办提交→经理确认）" : "当前：单人自确认定稿"}
          </span>
        </div>
        <div className="panel-body">
          <p style={{ marginTop: 0, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.65 }}>
            先按「Agent 生成 → 经办手动编辑核对 → 提交经理确认」运行；后续若业务放开只需经办自己确认定稿，在此一键切换即可，无需改代码。
          </p>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button
              type="button"
              className={`btn ${requireMgr ? "primary" : ""}`}
              onClick={() => void handleTogglePolicy(true)}
            >
              启用两阶段（经办提交 → 经理复核）
            </button>
            <button
              type="button"
              className={`btn ${!requireMgr ? "success" : ""}`}
              onClick={() => void handleTogglePolicy(false)}
            >
              切换单人自确认（无需经理二次审批）
            </button>
          </div>
          {msg && <div className={`alert-box ${msg.type}`} style={{ marginTop: 12 }}>{msg.text}</div>}
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>SKU 别名记忆库（越用越准飞轮）</h2>
          <span className="badge">{aliases.length} 条已沉淀别名</span>
        </div>
        <div className="panel-body">
          <form onSubmit={handleAddAlias} style={{ display: "flex", gap: 8, marginBottom: 14, flexWrap: "wrap" }}>
            <input
              className="composer-input"
              style={{ flex: 2, minWidth: 220 }}
              placeholder="客户/英文原始叫法（如 客户定制暗黑六角螺丝 M8*30）"
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              required
            />
            <select className="role-select" value={productId} onChange={(e) => setProductId(e.target.value)}>
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label} ({p.id})
                </option>
              ))}
            </select>
            <select className="role-select" value={customerId} onChange={(e) => setCustomerId(e.target.value)}>
              <option value="">全局适用</option>
              {customers.map((c) => (
                <option key={c.id} value={c.id}>
                  仅 {c.label}
                </option>
              ))}
            </select>
            <button type="submit" className="btn primary">
              添加别名
            </button>
          </form>

          {aliases.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>
              暂无别名记录。人工在报价单中保存修改或提交确认时，系统会自动把原始询价叫法沉淀到这里。
            </div>
          ) : (
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>原始描述</th>
                    <th>映射标准商品</th>
                    <th>适用客户</th>
                    <th>确认次数</th>
                    <th>最近确认人</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {aliases.map((al) => {
                    const matchedProd = products.find((p) => p.id === al.productId);
                    const matchedCust = customers.find((c) => c.id === al.customerId);
                    return (
                      <tr key={al.id}>
                        <td>{al.rawText}</td>
                        <td>
                          <div>{matchedProd ? matchedProd.label : al.productId}</div>
                          {matchedProd && <div className="sub-en">{al.productId}</div>}
                        </td>
                        <td>{al.customerId ? matchedCust?.label || al.customerId : "全局适用"}</td>
                        <td>{al.confirmCount}</td>
                        <td>{formatOperatorName(al.lastConfirmedBy)}</td>
                        <td>
                          <button type="button" className="btn danger" onClick={() => void handleDeleteAlias(al.id)}>
                            删除
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2>最近操作与审批审计日志</h2>
          <span className="badge">{logs.length} 条</span>
        </div>
        <div className="panel-body">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>操作时间</th>
                  <th>操作人 / 角色</th>
                  <th>操作动作</th>
                  <th>目标单据</th>
                  <th>结果</th>
                </tr>
              </thead>
              <tbody>
                {logs.slice(0, 20).map((lg) => {
                  const res = formatAuditResult(lg.status);
                  return (
                    <tr key={lg.id}>
                      <td style={{ fontSize: 12, whiteSpace: "nowrap" }}>{formatLocalDateTime(lg.createdAt)}</td>
                      <td style={{ whiteSpace: "nowrap" }}>{formatActorDisplay(lg.operator, lg.role)}</td>
                      <td>{formatAuditAction(lg.action)}</td>
                      <td>{formatAuditTarget(lg.targetType, lg.targetId)}</td>
                      <td>
                        <span className={`badge ${res.tone}`}>{res.text}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </div>
  );
};
