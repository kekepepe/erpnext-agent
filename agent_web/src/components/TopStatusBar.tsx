import React from "react";
import type { AuthWhoAmI } from "../types/api";
import { DEMO_ACTORS, useSession } from "../state/session";
import { formatWorkspaceTabTitle } from "../utils/zhLabels";
import type { WorkspaceTab } from "./SidebarNav";

interface TopStatusBarProps {
  authInfo?: AuthWhoAmI | null;
  activeTab?: WorkspaceTab;
  embedMode?: "none" | "main";
  onSelectTab?: (tab: WorkspaceTab) => void;
  onOpenSettings?: () => void;
}

export const TopStatusBar: React.FC<TopStatusBarProps> = ({
  authInfo,
  activeTab = "command",
  embedMode = "none",
  onSelectTab,
  onOpenSettings,
}) => {
  const { actor, setActorByOperator } = useSession();
  const allowSwitch = authInfo ? authInfo.allowRoleSwitch : true;

  // Embedded main window on conversation home: completely omit topbar for a focused chat surface
  if (embedMode === "main" && activeTab === "command") {
    return null;
  }

  // Embedded main window on any governance/settings subpage: show only a minimal return bar
  if (embedMode === "main") {
    return (
      <header className="topbar">
        <div className="topbar-left">
          {onSelectTab && (
            <button
              type="button"
              className="btn primary"
              style={{ padding: "4px 12px", fontSize: 12.5, borderRadius: 99 }}
              onClick={() => onSelectTab("command")}
            >
              ← 返回智能对话中枢
            </button>
          )}
          <span className="topbar-subpage-title">{formatWorkspaceTabTitle(activeTab)}</span>
        </div>
      </header>
    );
  }

  // Standalone 8096 entry: keep only minimal return button (when on subpage), settings modal trigger & demo switcher
  return (
    <header className="topbar">
      <div className="topbar-left">
        {onSelectTab && activeTab !== "command" && (
          <>
            <button
              type="button"
              className="btn primary"
              style={{ padding: "4px 12px", fontSize: 12.5, borderRadius: 99 }}
              onClick={() => onSelectTab("command")}
            >
              ← 返回智能对话中枢
            </button>
            <span className="topbar-subpage-title">{formatWorkspaceTabTitle(activeTab)}</span>
          </>
        )}
      </div>

      <div className="topbar-right">
        {onOpenSettings && (
          <button
            type="button"
            className="btn"
            style={{ padding: "5px 11px", fontSize: 12.5 }}
            onClick={onOpenSettings}
          >
            ⚙ 设置与系统状态
          </button>
        )}
        {allowSwitch && (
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
        )}
      </div>
    </header>
  );
};
