import React from "react";
import type { HealthResponse } from "../types/api";
import { DEMO_ACTORS, useSession } from "../state/session";

interface TopStatusBarProps {
  health: HealthResponse | null;
  onOpenModels: () => void;
}

export const TopStatusBar: React.FC<TopStatusBarProps> = ({ health, onOpenModels }) => {
  const { actor, setActorByOperator } = useSession();

  return (
    <header className="topbar">
      <div className="topbar-left">
        <span className={`badge ${health?.erp.connected ? "ok" : "warn"}`}>
          ERP 内核：{health ? `${health.erp.mode === "erpnext" ? "ERPNext v16" : "合成 L3 适配"}` : "检测中..."}
        </span>
        <button className={`badge ${health?.activeModel ? "brand" : "warn"}`} onClick={onOpenModels} style={{ cursor: "pointer" }}>
          {health?.activeModel
            ? `当前模型：${health.activeModel.name} (${health.activeModel.modelId})`
            : "未配置 BYOK 模型（点击添加 DeepSeek / MiniMax）"}
        </button>
      </div>

      <div className="topbar-right">
        <label htmlFor="role-switcher" style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
          本地演练身份：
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
      </div>
    </header>
  );
};
