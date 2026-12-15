import React from "react";

export type WorkspaceTab = "quotation" | "orders" | "fulfillment" | "screenshot" | "governance" | "models";

interface SidebarNavProps {
  activeTab: WorkspaceTab;
  onSelectTab: (tab: WorkspaceTab) => void;
}

export const SidebarNav: React.FC<SidebarNavProps> = ({ activeTab, onSelectTab }) => {
  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <h1>AI-Native ERP</h1>
        <p>v1.0 Batch 5 · 淘宝截图入库唤醒</p>
      </div>

      <div>
        <div className="nav-group-label">已上线工作区</div>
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
            className={`nav-item ${activeTab === "governance" ? "active" : ""}`}
            onClick={() => onSelectTab("governance")}
          >
            <span>审批策略与别名库</span>
            <span className="nav-tag">B2</span>
          </button>
          <button
            className={`nav-item ${activeTab === "models" ? "active" : ""}`}
            onClick={() => onSelectTab("models")}
          >
            <span>BYOK 模型与密钥</span>
            <span className="nav-tag">B1</span>
          </button>
        </div>
      </div>

      <div>
        <div className="nav-group-label">后续切片（已锁定路线）</div>
        <div className="nav-list">
          <button className="nav-item" disabled>
            <span>主动预警提醒中心</span>
            <span className="nav-tag">B6</span>
          </button>
        </div>
      </div>
    </aside>
  );
};
