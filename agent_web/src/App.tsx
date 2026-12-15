import { useCallback, useEffect, useState } from "react";
import { apiClient } from "./api/client";
import { ChatPane, type ChatMessage } from "./components/ChatPane";
import { ModelCenterPanel } from "./components/ModelCenterPanel";
import { QuotationArtifactCard } from "./components/QuotationArtifactCard";
import { SidebarNav, type WorkspaceTab } from "./components/SidebarNav";
import { TopStatusBar } from "./components/TopStatusBar";
import { useSession } from "./state/session";
import type { ChatQuotationResult, HealthResponse, QuotationRecordSummary } from "./types/api";

export default function App() {
  const { actor } = useSession();
  const [tab, setTab] = useState<WorkspaceTab>("quotation");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "欢迎进入 AI-Native 企业 ERP 工作台（Batch 1 最小闭环）。\n可直接输入客户询价（例如：给客户A报价 100件 M8x30 内六角螺栓，10把 14mm 梅花扳手），我将自动匹配客户等级取价、生成 ERP 草稿并输出固定模板 .xlsx 报价单。",
    },
  ]);
  const [chatBusy, setChatBusy] = useState(false);
  const [activeResult, setActiveResult] = useState<ChatQuotationResult | null>(null);
  const [history, setHistory] = useState<QuotationRecordSummary[]>([]);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmError, setConfirmError] = useState("");

  const refreshState = useCallback(async () => {
    try {
      const [h, list] = await Promise.all([apiClient.getHealth(), apiClient.listQuotations()]);
      setHealth(h);
      setHistory(list);
    } catch {
      // Backend might still be booting
    }
  }, []);

  useEffect(() => {
    void refreshState();
  }, [refreshState]);

  const handleSendChat = async (text: string) => {
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: "user", content: text };
    setMessages((prev) => [...prev, userMsg]);
    setChatBusy(true);
    setConfirmError("");
    try {
      const idemKey = `web-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = await apiClient.sendQuotationChat(text, actor, idemKey);
      setActiveResult(res);
      setMessages((prev) => [
        ...prev,
        { id: `a-${Date.now()}`, role: "assistant", content: res.assistantReply },
      ]);
      await refreshState();
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "error",
          content: err instanceof Error ? err.message : "生成报价失败",
        },
      ]);
    } finally {
      setChatBusy(false);
    }
  };

  const handleSelectHistory = (item: QuotationRecordSummary) => {
    setConfirmError("");
    setActiveResult({
      recordId: item.id,
      erpQuotationId: item.erpQuotationId,
      erpMode: health?.erp.mode || "synthetic",
      parseMode: item.parseMode,
      llmMeta: {},
      fallbackNotice: "",
      approvalMode: item.approvalMode,
      approvalModeLabel: "模式 1：纯人工确认",
      warnings: [],
      assistantReply: "",
      quotation: item.payload,
      exportUrl: `/api/v1/quotations/${encodeURIComponent(item.erpQuotationId)}/export.xlsx`,
    });
  };

  const handleConfirmMode1 = async (quotationId: string, note: string) => {
    setConfirmBusy(true);
    setConfirmError("");
    try {
      const res = await apiClient.confirmQuotationMode1(quotationId, note, actor);
      setActiveResult((prev) =>
        prev
          ? {
              ...prev,
              quotation: res.quotation,
              exportUrl: res.exportUrl,
            }
          : null,
      );
      setMessages((prev) => [
        ...prev,
        {
          id: `c-${Date.now()}`,
          role: "assistant",
          content: `报价单 ${res.erpQuotationId} 已由 ${res.confirmedBy} 完成模式 1 人工确认，固定模板 .xlsx 已同步更新。`,
        },
      ]);
      await refreshState();
    } catch (err) {
      setConfirmError(err instanceof Error ? err.message : "审批确认失败");
    } finally {
      setConfirmBusy(false);
    }
  };

  return (
    <div className="app-shell">
      <SidebarNav activeTab={tab} onSelectTab={setTab} />
      <div className="main-column">
        <TopStatusBar health={health} onOpenModels={() => setTab("models")} />
        {tab === "quotation" ? (
          <main className="workspace-split">
            <ChatPane messages={messages} busy={chatBusy} onSend={handleSendChat} />
            <QuotationArtifactCard
              activeResult={activeResult}
              history={history}
              confirmBusy={confirmBusy}
              confirmError={confirmError}
              onSelectHistory={handleSelectHistory}
              onConfirmMode1={handleConfirmMode1}
            />
          </main>
        ) : (
          <main className="workspace-single">
            <ModelCenterPanel onChanged={refreshState} />
          </main>
        )}
      </div>
    </div>
  );
}
