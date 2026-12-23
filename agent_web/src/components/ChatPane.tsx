import React, { useRef, useState } from "react";
import type { CustomerOption } from "../types/api";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
}

interface ChatPaneProps {
  messages: ChatMessage[];
  customers: CustomerOption[];
  busy: boolean;
  onSend: (text: string, approvalMode: number) => Promise<void>;
  onUploadFile: (file: File, note: string, customerId: string, approvalMode: number) => Promise<void>;
}

const SAMPLE_PROMPTS = [
  "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手",
  "给客户A报价 2盒 M8x30内六角螺栓 和 120把 14mm梅花扳手",
  "客户B询价 200件 M8六角螺母 和 30支 6.0mm含钴麻花钻头",
];

export const ChatPane: React.FC<ChatPaneProps> = ({ messages, customers, busy, onSend, onUploadFile }) => {
  const [input, setInput] = useState("");
  const [approvalMode, setApprovalMode] = useState<number>(0); // 0 = auto route
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploadCustomer, setUploadCustomer] = useState<string>("");
  const fileRef = useRef<HTMLInputElement | null>(null);
  const isComposingRef = useRef<boolean>(false);
  const lastCompositionEndRef = useRef<number>(0);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (selectedFile) {
      const f = selectedFile;
      const note = input.trim();
      setSelectedFile(null);
      setInput("");
      if (fileRef.current) fileRef.current.value = "";
      await onUploadFile(f, note, uploadCustomer, approvalMode);
      return;
    }
    const trimmed = input.trim();
    if (!trimmed) return;
    setInput("");
    await onSend(trimmed, approvalMode);
  };

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>AI 报价对话助手</h2>
        <select
          className="role-select"
          aria-label="审批方式"
          value={approvalMode}
          onChange={(e) => setApprovalMode(Number(e.target.value))}
        >
          <option value={0}>审批模式：智能路由（推荐）</option>
          <option value={1}>模式 1：纯人工确认</option>
          <option value={2}>模式 2：Agent 建议 + 人工确认</option>
          <option value={3}>模式 3：Agent 辅助决策 + 人工确认</option>
        </select>
      </div>

      <div className="panel-body">
        <div className="chat-feed">
          {messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              {m.content}
            </div>
          ))}
          {busy && <div className="msg assistant">正在解析询价内容、匹配 SKU 与别名库并核算档位价...</div>}
        </div>
      </div>

      <form className="chat-composer" onSubmit={handleSubmit}>
        <div className="quick-chips">
          {SAMPLE_PROMPTS.map((sample) => (
            <button
              key={sample}
              type="button"
              className="chip-btn"
              disabled={busy}
              onClick={() => setInput(sample)}
            >
              {sample.slice(0, 24)}...
            </button>
          ))}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <input
            ref={fileRef}
            type="file"
            accept=".xlsx,.csv,.txt"
            style={{ display: "none" }}
            onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
          />
          <button type="button" className="btn" disabled={busy} onClick={() => fileRef.current?.click()}>
            上传询价文件 (.xlsx/.csv/.txt)
          </button>
          {selectedFile && (
            <>
              <span className="badge brand">已选文件：{selectedFile.name}</span>
              <select
                className="role-select"
                value={uploadCustomer}
                onChange={(e) => setUploadCustomer(e.target.value)}
              >
                <option value="">自动识别客户</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn danger"
                onClick={() => {
                  setSelectedFile(null);
                  if (fileRef.current) fileRef.current.value = "";
                }}
              >
                清除
              </button>
            </>
          )}
        </div>

        <div className="composer-row">
          <textarea
            className="composer-input"
            rows={2}
            placeholder={
              selectedFile
                ? "可补充备注（如指定客户A），点击右侧按钮解析上传的询价文件..."
                : "输入客户询价（支持按件/盒/箱等单位），或上方上传询价表格..."
            }
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onCompositionStart={() => {
              isComposingRef.current = true;
            }}
            onCompositionEnd={() => {
              isComposingRef.current = false;
              lastCompositionEndRef.current = Date.now();
            }}
            onKeyDown={(e) => {
              const nativeEvt = e.nativeEvent as KeyboardEvent;
              const imeActive =
                nativeEvt.isComposing ||
                nativeEvt.keyCode === 229 ||
                e.key === "Process" ||
                isComposingRef.current ||
                Date.now() - lastCompositionEndRef.current < 250;
              if (imeActive) return;
              if (e.key === "Enter" && !e.shiftKey && !e.altKey) {
                e.preventDefault();
                void handleSubmit(e);
              }
            }}
          />
          <button className="btn primary" type="submit" disabled={busy || (!input.trim() && !selectedFile)}>
            {busy ? "处理中..." : selectedFile ? "解析文件报价" : "生成报价"}
          </button>
        </div>
      </form>
    </section>
  );
};
