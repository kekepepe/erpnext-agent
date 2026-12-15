import React from "react";

export type WorkspaceTab =
  | "quotation"
  | "orders"
  | "fulfillment"
  | "screenshot"
  | "alerts"
  | "governance"
  | "models";

interface SidebarNavProps {
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
  alertBadgeCount?: number;
}

export const SidebarNav: React.FC<SidebarNavProps> = ({
  activeTab,
  onSelectTab,
  alertBadgeCount = 0,
}) => {
  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <h1>AI-Native ERP</h1>
        <p>v1.0 完整版 · 全六切片闭环</p>
      </div>

      <div>
        <div className="nav-group-label">核心业务工作区</div>
        <div className="nav-list">
          <button
            className={`nav-item ${activeTab === "quotation" ? "active" : ""}`}
            onClick={() => onSelectTab("quotation")}
          >
            <span>AI 询价报价工作台</span>
            <span className="nav-tag">B1+B2</span>
          </button>
          <button
            className={`nav-item ${activeTab === "orders" ? "active" : ""}`}
            onClick={() => onSelectTab("orders")}
          >
            <span>中英销售单与采购单</span>
            <span className="nav-tag">B3</span>
          </button>
          <button
            className={`nav-item ${activeTab === "fulfillment" ? "active" : ""}`}
            onClick={() => onSelectTab("fulfillment")}
          >
            <span>欠货补发池与多快递</span>
            <span className="nav-tag">B4</span>
          </button>
          <button
            className={`nav-item ${activeTab === "screenshot" ? "active" : ""}`}
            onClick={() => onSelectTab("screenshot")}
          >
            <span>淘宝截图转采购入库</span>
            <span className="nav-tag">B5</span>
          </button>
          <button
            className={`nav-item ${activeTab === "alerts" ? "active" : ""}`}
            onClick={() => onSelectTab("alerts")}
          >
            <span>主动预警提醒中心</span>
            <span
              className="nav-tag"
              style={
                alertBadgeCount > 0
                  ? { background: "#dc2626", color: "#fff", fontWeight: 700 }
                  : undefined
              }
            >
              {alertBadgeCount > 0 ? alertBadgeCount : "B6"}
            </span>
          </button>
        </div>
      </div>

      <div>
        <div className="nav-group-label">系统治理与模型</div>
        <div className="nav-list">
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
            <span>BYOK 模型与密钥</span>
            <span className="nav-tag">模型</span>
          </button>
        </div>
      </div>
    </aside>
  );
};
