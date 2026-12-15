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
  | "models";

interface SidebarNavProps {
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
  alertBadgeCount?: number;
  pendingEvolutionCount?: number;
}

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activeTab,
  onSelectTab,
  alertBadgeCount = 0,
  pendingEvolutionCount = 0,
}) => {
  return (
    <aside className="sidebar" style={{ justifyContent: "space-between" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div className="sidebar-brand">
          <h1>智能企业 ERP</h1>
          <p>v2.0 统一工作台 · 对话中枢</p>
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

      {/* Bottom dedicated Intelligent Assistant Zone (mirrors v2 ERPNext left-bottom section) */}
      <div style={{ borderTop: "1px solid rgba(148, 163, 184, 0.22)", paddingTop: 14 }}>
        <div className="nav-group-label">智能助手与系统治理</div>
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
            <span>★ AI 对话中枢</span>
            <span className="nav-tag" style={{ background: "#2563eb", color: "#fff" }}>
              统一
            </span>
          </button>
          <button
            className={`nav-item ${activeTab === "evolution" ? "active" : ""}`}
            onClick={() => onSelectTab("evolution")}
          >
            <span>工作流自进化工坊</span>
            <span
              className="nav-tag"
              style={
                pendingEvolutionCount > 0
                  ? { background: "#d97706", color: "#fff", fontWeight: 700 }
                  : undefined
              }
            >
              {pendingEvolutionCount > 0 ? pendingEvolutionCount : "进化"}
            </span>
          </button>
          <button
            className={`nav-item ${activeTab === "computer_use" ? "active" : ""}`}
            onClick={() => onSelectTab("computer_use")}
          >
            <span>受控浏览器兜底</span>
            <span className="nav-tag">沙盒</span>
          </button>
          <button
            className={`nav-item ${activeTab === "governance" ? "active" : ""}`}
            onClick={() => onSelectTab("governance")}
          >
            <span>审批策略与别名库</span>
            <span className="nav-tag">治理</span>
          </button>
          <button
            className={`nav-item ${activeTab === "models" ? "active" : ""}`}
            onClick={() => onSelectTab("models")}
          >
            <span>自有模型与密钥</span>
            <span className="nav-tag">模型</span>
          </button>
        </div>
      </div>
    </aside>
  );
};
