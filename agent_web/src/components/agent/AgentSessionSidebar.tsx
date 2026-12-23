import React, { useState } from "react";
import type { AgentSessionSummary } from "../../types/api";
import { formatAgentRunStatus, formatLocalDateTime } from "../../utils/zhLabels";

interface AgentSessionSidebarProps {
  sessions: AgentSessionSummary[];
  activeSessionId: string | null;
  collapsed: boolean;
  loading?: boolean;
  deletingSessionId?: string | null;
  onToggleCollapse: () => void;
  onNewSession: () => void;
  onSelectSession: (sessionId: string) => void;
  onDeleteSession?: (sessionId: string) => Promise<void> | void;
}

export const AgentSessionSidebar: React.FC<AgentSessionSidebarProps> = ({
  sessions,
  activeSessionId,
  collapsed,
  loading = false,
  deletingSessionId = null,
  onToggleCollapse,
  onNewSession,
  onSelectSession,
  onDeleteSession,
}) => {
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  if (collapsed) {
    return (
      <aside className="agent-session-rail collapsed" aria-label="会话栏（已收起）">
        <button
          type="button"
          className="btn"
          style={{ padding: "6px 8px", fontSize: 12 }}
          onClick={onToggleCollapse}
          title="展开历史会话栏"
        >
          ☰
        </button>
        <button
          type="button"
          className="btn primary"
          style={{ padding: "6px 8px", fontSize: 13 }}
          onClick={onNewSession}
          title="新建会话"
        >
          ＋
        </button>
      </aside>
    );
  }

  return (
    <aside className="agent-session-rail" aria-label="历史会话">
      <div className="agent-session-rail-header">
        <strong style={{ fontSize: 13.5 }}>对话会话</strong>
        <button
          type="button"
          className="btn"
          style={{ padding: "3px 8px", fontSize: 11.5 }}
          onClick={onToggleCollapse}
          title="收起会话栏"
        >
          收起
        </button>
      </div>

      <div style={{ padding: "10px 10px 6px" }}>
        <button
          type="button"
          className="btn primary"
          style={{ width: "100%", justifyContent: "center" }}
          onClick={onNewSession}
        >
          ＋ 新建会话
        </button>
      </div>

      <div className="agent-session-list">
        {loading && sessions.length === 0 ? (
          <div className="agent-session-empty">正在读取本人历史会话...</div>
        ) : sessions.length === 0 ? (
          <div className="agent-session-empty">暂无历史会话，直接发送第一条需求即可自动创建。</div>
        ) : (
          sessions.map((item) => {
            const active = item.sessionId === activeSessionId;
            const confirming = confirmDeleteId === item.sessionId;
            const deleting = deletingSessionId === item.sessionId;
            return (
              <div
                key={item.sessionId}
                className={`agent-session-item ${active ? "active" : ""}`}
              >
                <button
                  type="button"
                  className="agent-session-select"
                  onClick={() => {
                    if (confirming) setConfirmDeleteId(null);
                    onSelectSession(item.sessionId);
                  }}
                >
                  <div className="agent-session-title">{item.title || "未命名会话"}</div>
                  <div className="agent-session-meta">
                    <span>{formatLocalDateTime(item.updatedAt).slice(5, 16)}</span>
                    <div style={{ display: "inline-flex", gap: 4, flexWrap: "wrap" }}>
                      {(item.readOnly || item.constraints?.readOnly) && <span className="meta-tag warn">仅查询</span>}
                      {item.hasWorkingQuote && <span className="meta-tag brand">工作稿</span>}
                      {item.lastRunStatus && (
                        <span className="meta-tag">{formatAgentRunStatus(item.lastRunStatus)}</span>
                      )}
                    </div>
                  </div>
                </button>

                {onDeleteSession && (
                  <div
                    className="agent-session-actions"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {confirming ? (
                      <>
                        <button
                          type="button"
                          className="agent-session-del-confirm"
                          disabled={deleting}
                          aria-label={`确认删除会话 ${item.title || "未命名会话"}`}
                          onClick={async (e) => {
                            e.stopPropagation();
                            setConfirmDeleteId(null);
                            await onDeleteSession(item.sessionId);
                          }}
                        >
                          {deleting ? "删..." : "确认"}
                        </button>
                        <button
                          type="button"
                          className="agent-session-del-cancel"
                          disabled={deleting}
                          aria-label="取消删除"
                          onClick={(e) => {
                            e.stopPropagation();
                            setConfirmDeleteId(null);
                          }}
                        >
                          取消
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className="agent-session-del-btn"
                        disabled={deleting}
                        title="删除此条聊天记录（不影响已保存的 ERP 单据与操作记忆）"
                        aria-label={`删除会话 ${item.title || "未命名会话"}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setConfirmDeleteId(item.sessionId);
                        }}
                      >
                        {deleting ? "..." : "删除"}
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
