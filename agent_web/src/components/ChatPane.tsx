import React, { useState } from "react";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
}

interface ChatPaneProps {
  messages: ChatMessage[];
  busy: boolean;
  onSend: (text: string) => Promise<void>;
}

const SAMPLE_PROMPTS = [
  "给客户A报价：100件304不锈钢内六角螺栓M8x30，10把14mm梅花扳手",
  "客户B询价 200件 M8六角螺母 和 30支 6.0mm含钴麻花钻头",
  "Customer A needs a quote for 50 pcs M8x30 bolt and 20 pcs M8 nut",
];

export const ChatPane: React.FC<ChatPaneProps> = ({ messages, busy, onSend }) => {
  const [input, setInput] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy) return;
    setInput("");
    await onSend(trimmed);
  };

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>AI 报价对话助手</h2>
        <span className="badge brand">输入询价 → 自动匹配等级取价</span>
      </div>

      <div className="panel-body">
        <div className="chat-feed">
          {messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              {m.content}
            </div>
          ))}
          {busy && <div className="msg assistant">正在解析客户询价并调用 L3 取价引擎...</div>}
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
              {sample.slice(0, 26)}...
            </button>
          ))}
        </div>
        <div className="composer-row">
          <textarea
            className="composer-input"
            rows={2}
            placeholder="输入客户询价内容，例如：给客户A报价 100件 M8x30 内六角螺栓、10把 14mm 梅花扳手..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void handleSubmit(e);
              }
            }}
          />
          <button className="btn primary" type="submit" disabled={busy || !input.trim()}>
            {busy ? "处理中..." : "生成报价"}
          </button>
        </div>
      </form>
    </section>
  );
};
