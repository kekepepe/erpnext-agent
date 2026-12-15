import React from "react";
import type { AuthWhoAmI, ErpPageContext, HealthResponse } from "../types/api";
import { DEMO_ACTORS, useSession } from "../state/session";
import { formatRoleName } from "../utils/zhLabels";

interface TopStatusBarProps {
  health: HealthResponse | null;
  authInfo?: AuthWhoAmI | null;
  erpContext?: ErpPageContext | null;
  onOpenModels: () => void;
  onOpenGovernance: () => void;
  onOpenAlerts: () => void;
}

export const TopStatusBar: React.FC<TopStatusBarProps> = ({
  health,
  authInfo,
  erpContext,
  onOpenModels,
  onOpenGovernance,
  onOpenAlerts,
}) => {
  const { actor, setActorByOperator } = useSession();
  const requireMgr = health?.approvalPolicy?.requireManagerApproval ?? true;
  const alertTotal = health?.alertSummary?.badgeTotal ?? 0;
  const criticalCount = health?.alertSummary?.criticalCount ?? 0;
  const allowSwitch = authInfo ? authInfo.allowRoleSwitch : true;
  const ctxLabel =
    erpContext && (erpContext.doctype || erpContext.docname)
      ? `${erpContext.doctype}${erpContext.docname ? ` · ${erpContext.docname}` : ""}`
      : "";

  return (
    <header className="topbar">
      <div className="topbar-left">
        <span className={`badge ${health?.erp.connected ? "ok" : "warn"}`}>
          ERP 内核：{health ? (health.erp.mode === "erpnext" ? "ERPNext v16" : "合成 L3 适配") : "检测中..."}
        </span>
        <button className={`badge ${requireMgr ? "brand" : "ok"}`} onClick={onOpenGovernance} style={{ cursor: "pointer" }}>
          审批策略：{requireMgr ? "两阶段（经办提交→经理复核）" : "单人自确认模式"}
        </button>
        <button className={`badge ${health?.activeModel ? "brand" : "warn"}`} onClick={onOpenModels} style={{ cursor: "pointer" }}>
          {health?.activeModel
            ? `模型：${health.activeModel.name} (${health.activeModel.modelId})`
            : "未配置大模型（点击添加）"}
        </button>
        <button
          className={`badge ${criticalCount > 0 ? "danger" : alertTotal > 0 ? "warn" : "ok"}`}
          onClick={onOpenAlerts}
          style={{ cursor: "pointer" }}
        >
          主动预警：{alertTotal > 0 ? `${alertTotal} 条待处理${criticalCount > 0 ? `（含 ${criticalCount} 加急/严重）` : ""}` : "全部正常"}
        </button>
        {ctxLabel && <span className="badge brand">ERP 上下文：{ctxLabel}</span>}
      </div>

      <div className="topbar-right">
        {allowSwitch ? (
          <>
            <label htmlFor="role-switcher" style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
              演练身份：
            </label>
            <select
              id="role-switcher"
              className="role-select"
              value={actor.operator}
              onChange={(e) => setActorByOperator(e.target.value)}
            >
              {DEMO_ACTORS.map((item) => (
                <option key={item.operator} value={item.operator}>
                  {item.label}
                </option>
              ))}
            </select>
          </>
        ) : (
          <span className="badge ok">
            当前登录：{authInfo?.displayName || authInfo?.operator}（{formatRoleName(authInfo?.role)} · 真实权限）
          </span>
        )}
      </div>
    </header>
  );
};
