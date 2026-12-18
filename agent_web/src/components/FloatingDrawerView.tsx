import React, { useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import type { AuthWhoAmI, DocLinkRef, ErpPageContext } from "../types/api";
import { formatActorDisplay } from "../utils/zhLabels";
import { RichTextWithDocLinks } from "./DocLink";

interface DrawerMsg {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
  workflowName?: string;
}

interface FloatingDrawerViewProps {
  authInfo: AuthWhoAmI | null;
  erpContext: ErpPageContext | null;
  onPreviewDoc: (ref: DocLinkRef) => void;
  onExpandToMain: () => void;
}

const DRAWER_CHIPS = [
  "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手",
  "查一下最近哪些订单有欠货准备后续再发",
  "立即执行一次热销低库存和超时订单巡检",
];

export const FloatingDrawerView: React.FC<FloatingDrawerViewProps> = ({
  authInfo,
  erpContext,
  onPreviewDoc,
  onExpandToMain,
}) => {
  const { actor } = useSession();
  const [messages, setMessages] = useState<DrawerMsg[]>([
    {
      id: "drawer-init",
      role: "assistant",
      workflowName: "悬浮智能助手",
      content:
        "您好！我是常驻悬浮智能助手。直接说出需求或上传 Word/PDF/Excel/淘宝截图，我会自动识别工作流；对话中的单据号均可点击弹窗预览，也可随时点右上角在智能对话中枢中展开完整工作台。",
    },
  ]);
  const [input, setInput] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onVisualState = (evt: MessageEvent) => {
      if (evt.origin !== window.location.origin) return;
      if (evt.data?.type !== "erp:visual_state" || !evt.data.data) return;
      const st = evt.data.data as { failed?: boolean; error?: string; awaitingConfirm?: boolean };
      if (st.failed && st.error) {
        setMessages((prev) => [
          ...prev,
          {
            id: `vf-${Date.now()}`,
            role: "error",
            content: `⚠ ERP 页面联动执行中止：${st.error}（未自动完成，请检查页面状态或在对话中枢中核对单据）。`,
          },
        ]);
      } else if (st.awaitingConfirm) {
        setMessages((prev) => [
          ...prev,
          {
            id: `vc-${Date.now()}`,
            role: "assistant",
            workflowName: "虚拟鼠标状态",
            content: "左侧 ERP 表单已填入草稿明细，虚拟鼠标已停在保存/提交按钮旁等待您核对后手工确认。",
          },
        ]);
      }
    };
    window.addEventListener("message", onVisualState);
    return () => window.removeEventListener("message", onVisualState);
  }, []);

  const send = async (text: string, uploadFile: File | null) => {
    const label = uploadFile ? `[上传：${uploadFile.name}]${text ? ` ${text}` : ""}` : text;
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: label }]);
    setBusy(true);
    try {
      const res = await apiClient.dispatchV2Chat(
        { message: text, approvalMode: 0, file: uploadFile },
        actor,
        `v2-drawer-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      );
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          workflowName: res.workflowName,
          content: res.reply,
        },
      ]);
      if (res.previewDoc) onPreviewDoc(res.previewDoc);
      if (res.visualPlan && res.visualPlan.steps.length > 0) {
        try {
          window.parent?.postMessage({ type: "erp:run_visual_plan", plan: res.visualPlan }, window.location.origin);
        } catch {
          // Ignore standalone mode without ERPNext parent
        }
      }
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "error",
          content: err instanceof Error ? err.message : "处理失败",
        },
      ]);
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const trimmed = input.trim();
    if (!trimmed && !file) return;
    const f = file;
    setInput("");
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
    await send(trimmed, f);
  };

  const ctxLabel =
    erpContext && (erpContext.doctype || erpContext.docname)
      ? `${erpContext.doctype}${erpContext.docname ? ` · ${erpContext.docname}` : ""}`
      : "";

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", background: "var(--bg-surface)" }}>
      <div
        style={{
          padding: "10px 14px",
          borderBottom: "1px solid var(--border-subtle)",
          background: "var(--bg-subtle)",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <span className="badge brand">
            {authInfo?.authMode === "erpnext_session"
              ? `真实会话：${authInfo.displayName}`
              : formatActorDisplay(actor.operator, actor.role)}
          </span>
          {ctxLabel && <span className="badge ok">当前页面：{ctxLabel}</span>}
        </div>
        <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={onExpandToMain}>
          展开完整工作台
        </button>
      </div>

      <div className="panel-body">
        <div className="chat-feed">
          {messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              {m.workflowName && m.role === "assistant" && (
                <div style={{ marginBottom: 4 }}>
                  <span className="meta-tag brand">{m.workflowName}</span>
                </div>
              )}
              <RichTextWithDocLinks text={m.content} onPreview={onPreviewDoc} />
            </div>
          ))}
          {busy && <div className="msg assistant">正在分析语义并调度工作流...</div>}
        </div>
      </div>

      <form className="chat-composer" onSubmit={handleSubmit}>
        <div className="quick-chips">
          {DRAWER_CHIPS.map((c) => (
            <button key={c} type="button" className="chip-btn" disabled={busy} onClick={() => void send(c, null)}>
              {c.slice(0, 18)}...
            </button>
          ))}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <input
            ref={fileRef}
            type="file"
            accept=".docx,.xlsx,.csv,.pdf,.txt,.png,.jpg,.jpeg,.webp"
            style={{ display: "none" }}
            onChange={(e) => setFile(e.target.files?.[0] || null)}
          />
          <button type="button" className="btn" disabled={busy} onClick={() => fileRef.current?.click()}>
            上传文件 / 截图
          </button>
          {file && (
            <>
              <span className="badge brand">{file.name}</span>
              <button type="button" className="btn danger" onClick={() => setFile(null)}>
                清除
              </button>
            </>
          )}
        </div>
        <div className="composer-row">
          <textarea
            className="composer-input"
            rows={2}
            placeholder="直接输入需求，例如：给客户A报价 100件 M8x30螺栓..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void handleSubmit(e);
              }
            }}
          />
          <button type="submit" className="btn primary" disabled={busy || (!input.trim() && !file)}>
            发送
          </button>
        </div>
      </form>
    </div>
  );
};
