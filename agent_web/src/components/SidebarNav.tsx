import React from "react";

export type WorkspaceTab =
  | "command"
  | "quotation"
  | "orders"
  | "fulfillment"
  | "screenshot"
  | "alerts"
  | "evolution"
  | "computer_use"
  | "governance"
  | "agent_permissions"
  | "models";

interface SidebarNavProps {
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
  onOpenSettings: () => void;
  settingsOpen?: boolean;
  alertBadgeCount?: number;
  pendingEvolutionCount?: number;
}

const GOVERNANCE_TABS: ReadonlySet<WorkspaceTab> = new Set([
  "agent_permissions",
  "models",
  "governance",
  "evolution",
  "computer_use",
]);

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activeTab,
  onSelectTab,
  onOpenSettings,
  settingsOpen = false,
  alertBadgeCount = 0,
  pendingEvolutionCount = 0,
}) => {
  const settingsActive = settingsOpen || GOVERNANCE_TABS.has(activeTab);

  return (
    <aside className="sidebar" style={{ justifyContent: "space-between" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="sidebar-brand">
          <h1>智能企业 ERP</h1>
          <p>v2.1 统一工作台 · 对话中枢</p>
        </div>

        <div>
          <div className="nav-group-label">快捷业务直达</div>
          <div className="nav-list">
            <button
              className={`nav-item ${activeTab === "quotation" ? "active" : ""}`}
              onClick={() => onSelectTab("quotation")}
            >
              <span>询价报价管理</span>
              <span className="nav-tag">报价</span>
            </button>
            <button
              className={`nav-item ${activeTab === "orders" ? "active" : ""}`}
              onClick={() => onSelectTab("orders")}
            >
              <span>中英销售与采购</span>
              <span className="nav-tag">采销</span>
            </button>
            <button
              className={`nav-item ${activeTab === "fulfillment" ? "active" : ""}`}
              onClick={() => onSelectTab("fulfillment")}
            >
              <span>欠货补发与快递</span>
              <span className="nav-tag">发货</span>
            </button>
            <button
              className={`nav-item ${activeTab === "screenshot" ? "active" : ""}`}
              onClick={() => onSelectTab("screenshot")}
            >
              <span>淘宝截图转入库</span>
              <span className="nav-tag">截图</span>
            </button>
            <button
              className={`nav-item ${activeTab === "alerts" ? "active" : ""}`}
              onClick={() => onSelectTab("alerts")}
            >
              <span>主动预警提醒</span>
              <span
                className="nav-tag"
                style={
                  alertBadgeCount > 0
                    ? { background: "#dc2626", color: "#fff", fontWeight: 700 }
                    : undefined
                }
              >
                {alertBadgeCount > 0 ? alertBadgeCount : "预警"}
              </span>
            </button>
          </div>
        </div>
      </div>

      {/* Bottom concise Intelligent Assistant & Settings Zone */}
      <div style={{ borderTop: "1px solid rgba(148, 163, 184, 0.22)", paddingTop: 14 }}>
        <div className="nav-list">
          <button
            className={`nav-item ${activeTab === "command" ? "active" : ""}`}
            onClick={() => onSelectTab("command")}
            style={
              activeTab === "command"
                ? { boxShadow: "0 0 0 1px rgba(147, 197, 253, 0.5)" }
                : { background: "rgba(37, 99, 235, 0.16)" }
            }
          >
            <span>★ 智能对话中枢</span>
            <span className="nav-tag" style={{ background: "#2563eb", color: "#fff" }}>
              统一
            </span>
          </button>
          <button
            className={`nav-item ${settingsActive ? "active" : ""}`}
            onClick={onOpenSettings}
          >
            <span>⚙ 系统设置与治理</span>
            {pendingEvolutionCount > 0 && (
              <span
                className="nav-tag"
                style={{ background: "#d97706", color: "#fff", fontWeight: 700 }}
              >
                {pendingEvolutionCount}
              </span>
            )}
          </button>
        </div>
      </div>
    </aside>
  );
};
