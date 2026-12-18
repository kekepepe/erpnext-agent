import { useCallback, useEffect, useState } from "react";
import { apiClient } from "./api/client";
import { AlertCenterPanel } from "./components/AlertCenterPanel";
import { ApprovalGovernancePanel } from "./components/ApprovalGovernancePanel";
import { ChatPane, type ChatMessage } from "./components/ChatPane";
import { ComputerUsePanel } from "./components/ComputerUsePanel";
import { DocPreviewModal } from "./components/DocPreviewModal";
import { FloatingDrawerView } from "./components/FloatingDrawerView";
import { FloatingOrb } from "./components/FloatingOrb";
import { FulfillmentBackorderPanel } from "./components/FulfillmentBackorderPanel";
import { ModelCenterPanel } from "./components/ModelCenterPanel";
import { OrdersWorkbenchPanel } from "./components/OrdersWorkbenchPanel";
import { QuotationArtifactCard } from "./components/QuotationArtifactCard";
import { ScreenshotPurchasePanel } from "./components/ScreenshotPurchasePanel";
import { SidebarNav, type WorkspaceTab } from "./components/SidebarNav";
import { TopStatusBar } from "./components/TopStatusBar";
import { UnifiedCommandCenter } from "./components/UnifiedCommandCenter";
import { WorkflowWorkshopPanel } from "./components/WorkflowWorkshopPanel";
import { useSession } from "./state/session";
import { formatOperatorName } from "./utils/zhLabels";
import type {
  AuthWhoAmI,
  ChatQuotationResult,
  CustomerOption,
  DocLinkRef,
  ErpPageContext,
  HealthResponse,
  ProductOption,
  QuotationRecordSummary,
  UnmatchedInquiryItem,
} from "./types/api";

function detectEmbedMode(): "none" | "main" | "drawer" {
  if (typeof window === "undefined") return "none";
  const raw = (new URLSearchParams(window.location.search).get("embed") || "").toLowerCase();
  if (raw === "main" || raw === "1") return "main";
  if (raw === "drawer") return "drawer";
  return "none";
}

export default function App() {
  const { actor } = useSession();
  const embedMode = detectEmbedMode();
  const [tab, setTab] = useState<WorkspaceTab>("command");
  const [previewDoc, setPreviewDoc] = useState<DocLinkRef | null>(null);
  const [authInfo, setAuthInfo] = useState<AuthWhoAmI | null>(null);
  const [erpContext, setErpContext] = useState<ErpPageContext | null>(null);
  const [localDrawerOpen, setLocalDrawerOpen] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [customers, setCustomers] = useState<CustomerOption[]>([]);
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "欢迎进入 AI-Native 企业 ERP 工作台（v1.0 完整版）。\n可直接输入文字询价或上传 .xlsx / .csv / .txt 询价单；右侧支持全字段手动修改、行内快捷建品、模式 1/2/3 切换与「经办提交 → 经理确认/退回」流；左侧可切换中英销售单/采购单、欠货补发池与多快递、淘宝截图转入库与主动预警提醒中心。",
    },
  ]);
  const [chatBusy, setChatBusy] = useState(false);
  const [activeResult, setActiveResult] = useState<ChatQuotationResult | null>(null);
  const [history, setHistory] = useState<QuotationRecordSummary[]>([]);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [quoteWide, setQuoteWide] = useState(false);
  const [pendingEvolutionCount, setPendingEvolutionCount] = useState(0);

  const refreshState = useCallback(async () => {
    try {
      const [h, who, list, opts, evo] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getAuthWhoAmI(actor).catch(() => null),
        apiClient.listQuotations(),
        apiClient.getQuotationOptions(actor),
        apiClient.getEvolutionOverview().catch(() => null),
      ]);
      setHealth(h);
      if (who) setAuthInfo(who);
      setHistory(list);
      setCustomers(opts.customers);
      setProducts(opts.products);
      if (evo) setPendingEvolutionCount(evo.pendingBossCount);
    } catch {
      // Backend might still be booting
    }
  }, [actor]);

  useEffect(() => {
    void refreshState();
  }, [refreshState]);

  useEffect(() => {
    if (embedMode === "none") return;
    const onMsg = (evt: MessageEvent) => {
      if (evt.origin !== window.location.origin) return;
      if (evt.data && evt.data.type === "erp:context" && evt.data.data) {
        setErpContext(evt.data.data as ErpPageContext);
      }
      if (evt.data && evt.data.type === "erp:select_tab" && evt.data.tab) {
        setTab(evt.data.tab as WorkspaceTab);
      }
    };
    window.addEventListener("message", onMsg);
    try {
      window.parent?.postMessage({ type: "erp:get_context" }, window.location.origin);
    } catch {
      // Ignore standalone cross-origin
    }
    return () => window.removeEventListener("message", onMsg);
  }, [embedMode]);

  const handleSendChat = async (text: string, approvalMode: number) => {
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: text }]);
    setChatBusy(true);
    setActionError("");
    try {
      const idemKey = `web-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = await apiClient.sendQuotationChat(text, approvalMode, actor, idemKey);
      setActiveResult(res);
      setMessages((prev) => [...prev, { id: `a-${Date.now()}`, role: "assistant", content: res.assistantReply }]);
      await refreshState();
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { id: `e-${Date.now()}`, role: "error", content: err instanceof Error ? err.message : "生成报价失败" },
      ]);
    } finally {
      setChatBusy(false);
    }
  };

  const handleUploadFile = async (file: File, note: string, customerId: string, approvalMode: number) => {
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: "user", content: `[上传询价文件] ${file.name}${note ? ` — ${note}` : ""}` },
    ]);
    setChatBusy(true);
    setActionError("");
    try {
      const idemKey = `file-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = await apiClient.uploadInquiryFile(file, note, customerId, approvalMode, actor, idemKey);
      setActiveResult(res);
      setMessages((prev) => [...prev, { id: `a-${Date.now()}`, role: "assistant", content: res.assistantReply }]);
      await refreshState();
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { id: `e-${Date.now()}`, role: "error", content: err instanceof Error ? err.message : "文件解析报价失败" },
      ]);
    } finally {
      setChatBusy(false);
    }
  };

  const handleSelectHistory = async (item: QuotationRecordSummary) => {
    setActionError("");
    try {
      const detail = await apiClient.getQuotationDetail(item.erpQuotationId);
      setActiveResult(detail);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "加载报价详情失败");
    }
  };

  const handleSaveEdits = async (
    quotationId: string,
    payload: {
      revision?: number;
      customerId: string;
      transactionDate: string;
      validTill: string;
      remarks: string;
      approvalMode: number;
      lines: {
        productId: string;
        quantity: string;
        uom: string;
        rate: string;
        priceSource?: string;
        rawText?: string;
        remark?: string;
      }[];
    },
  ) => {
    setActionBusy(true);
    setActionError("");
    try {
      const updated = await apiClient.updateQuotationDraft(quotationId, payload, actor);
      setActiveResult((prev) => ({
        ...updated,
        unmatchedItems: prev?.unmatchedItems || [],
      }));
      setMessages((prev) => [
        ...prev,
        {
          id: `s-${Date.now()}`,
          role: "assistant",
          content: `已保存对报价单 ${updated.erpQuotationId} 的人工修改（版本 v${updated.quotation.revision}，新合计 ¥${updated.quotation.grandTotal}），改动 Diff 与别名已同步更新。`,
        },
      ]);
      await refreshState();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "保存修改失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleSwitchModeOrOption = async (quotationId: string, approvalMode?: number, selectedOptionId?: string) => {
    setActionBusy(true);
    setActionError("");
    try {
      const updated = await apiClient.switchApprovalModeOrOption(
        quotationId,
        { approvalMode, selectedOptionId },
        actor,
      );
      setActiveResult((prev) => ({
        ...updated,
        unmatchedItems: prev?.unmatchedItems || [],
      }));
      if (selectedOptionId) {
        setMessages((prev) => [
          ...prev,
          {
            id: `opt-${Date.now()}`,
            role: "assistant",
            content: `已将模式 3 决策方案（${selectedOptionId}）套用至报价草稿 ${updated.erpQuotationId}，最新合计 ¥${updated.quotation.grandTotal}。`,
          },
        ]);
      }
      await refreshState();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "切换审批模式或套用方案失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleSubmitToManager = async (quotationId: string, note: string) => {
    setActionBusy(true);
    setActionError("");
    try {
      const updated = await apiClient.submitQuotationForManager(quotationId, note, actor);
      setActiveResult(updated);
      setMessages((prev) => [
        ...prev,
        {
          id: `sub-${Date.now()}`,
          role: "assistant",
          content: `报价单 ${updated.erpQuotationId} 已由经办人 ${actor.operator} 核对并提交经理复核（草稿已锁定）。`,
        },
      ]);
      await refreshState();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "提交经理审批失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleRejectToDraft = async (quotationId: string, reason: string) => {
    setActionBusy(true);
    setActionError("");
    try {
      const updated = await apiClient.rejectQuotationToDraft(quotationId, reason, actor);
      setActiveResult(updated);
      setMessages((prev) => [
        ...prev,
        {
          id: `rej-${Date.now()}`,
          role: "assistant",
          content: `经理 ${actor.operator} 已将报价单 ${updated.erpQuotationId} 退回草稿修改（原因：${updated.rejectReason}）。`,
        },
      ]);
      await refreshState();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "退回草稿失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleConfirmFinal = async (quotationId: string, note: string) => {
    setActionBusy(true);
    setActionError("");
    try {
      const updated = await apiClient.confirmQuotation(quotationId, note, actor, true);
      setActiveResult(updated);
      setMessages((prev) => [
        ...prev,
        {
          id: `cnf-${Date.now()}`,
          role: "assistant",
          content: `报价单 ${updated.erpQuotationId} 已由 ${formatOperatorName(updated.confirmedBy)} 正式确认定稿，固定模板表格与 PDF 已更新。`,
        },
      ]);
      await refreshState();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "审批确认失败");
    } finally {
      setActionBusy(false);
    }
  };

  const handleQuickProductCreated = async (product: ProductOption, rawItem: UnmatchedInquiryItem | null) => {
    setActiveResult((prev) =>
      prev
        ? {
            ...prev,
            unmatchedItems: rawItem
              ? prev.unmatchedItems.filter((u) => u.rawText !== rawItem.rawText)
              : prev.unmatchedItems,
          }
        : null,
    );
    setMessages((prev) => [
      ...prev,
      {
        id: `qp-${Date.now()}`,
        role: "assistant",
        content: `快捷建品成功：${product.label}（${product.id}）已入库并加入当前草稿行，请点击「保存修改并重算」。`,
      },
    ]);
    await refreshState();
  };

  if (embedMode === "drawer") {
    return (
      <div style={{ height: "100%", display: "flex", flexDirection: "column" }}>
        <FloatingDrawerView
          authInfo={authInfo}
          erpContext={erpContext}
          onPreviewDoc={setPreviewDoc}
          onExpandToMain={() => {
            try {
              window.parent?.postMessage({ type: "erp:expand_main" }, window.location.origin);
            } catch {
              setTab("command");
            }
          }}
        />
        <DocPreviewModal target={previewDoc} onClose={() => setPreviewDoc(null)} />
      </div>
    );
  }

  return (
    <div
      className="app-shell"
      style={embedMode === "main" ? { gridTemplateColumns: "1fr" } : undefined}
    >
      {embedMode !== "main" && (
        <SidebarNav
          activeTab={tab}
          onSelectTab={setTab}
          alertBadgeCount={health?.alertSummary?.badgeTotal ?? 0}
          pendingEvolutionCount={pendingEvolutionCount}
        />
      )}
      <div className="main-column">
        <TopStatusBar
          health={health}
          authInfo={authInfo}
          erpContext={erpContext}
          activeTab={tab}
          embedMode={embedMode}
          pendingEvolutionCount={pendingEvolutionCount}
          onSelectTab={setTab}
          onOpenModels={() => setTab("models")}
          onOpenGovernance={() => setTab("governance")}
          onOpenAlerts={() => setTab("alerts")}
        />
        {tab === "command" ? (
          <UnifiedCommandCenter
            customers={customers}
            products={products}
            quotationHistory={history}
            activeQuotation={activeResult}
            onSetActiveQuotation={setActiveResult}
            actionBusy={actionBusy}
            actionError={actionError}
            onSelectQuotationHistory={handleSelectHistory}
            onSaveQuotationEdits={handleSaveEdits}
            onSwitchQuotationModeOrOption={handleSwitchModeOrOption}
            onSubmitQuotationToManager={handleSubmitToManager}
            onRejectQuotationToDraft={handleRejectToDraft}
            onConfirmQuotationFinal={handleConfirmFinal}
            onQuickProductCreated={handleQuickProductCreated}
            onRefreshGlobal={refreshState}
            onPreviewDoc={setPreviewDoc}
            onNavigateTab={setTab}
          />
        ) : tab === "quotation" ? (
          <main className={`workspace-split ${quoteWide ? "expanded-artifact" : ""}`}>
            {!quoteWide && (
              <ChatPane
                messages={messages}
                customers={customers}
                busy={chatBusy}
                onSend={handleSendChat}
                onUploadFile={handleUploadFile}
              />
            )}
            <QuotationArtifactCard
              activeResult={activeResult}
              history={history}
              customers={customers}
              products={products}
              actionBusy={actionBusy}
              actionError={actionError}
              isWide={quoteWide}
              onToggleWide={() => setQuoteWide((v) => !v)}
              onPreviewDoc={setPreviewDoc}
              onSelectHistory={handleSelectHistory}
              onSaveEdits={handleSaveEdits}
              onSwitchModeOrOption={handleSwitchModeOrOption}
              onSubmitToManager={handleSubmitToManager}
              onRejectToDraft={handleRejectToDraft}
              onConfirmFinal={handleConfirmFinal}
              onQuickProductCreated={handleQuickProductCreated}
            />
          </main>
        ) : tab === "orders" ? (
          <OrdersWorkbenchPanel onPreviewDoc={setPreviewDoc} />
        ) : tab === "fulfillment" ? (
          <FulfillmentBackorderPanel />
        ) : tab === "screenshot" ? (
          <ScreenshotPurchasePanel />
        ) : tab === "alerts" ? (
          <AlertCenterPanel onNavigateTab={setTab} onChanged={refreshState} />
        ) : tab === "evolution" ? (
          <main className="workspace-single">
            <WorkflowWorkshopPanel
              onWorkflowsChanged={() => void refreshState()}
              onTryPrompt={() => setTab("command")}
            />
          </main>
        ) : tab === "computer_use" ? (
          <main className="workspace-single">
            <ComputerUsePanel onPreviewDoc={setPreviewDoc} />
          </main>
        ) : tab === "governance" ? (
          <main className="workspace-single">
            <ApprovalGovernancePanel
              customers={customers}
              products={products}
              onPolicyChanged={refreshState}
            />
          </main>
        ) : (
          <main className="workspace-single">
            <ModelCenterPanel onChanged={refreshState} />
          </main>
        )}
      </div>
      {/* Standalone draggable edge-docking floating assistant orb when viewing individual business tabs */}
      {embedMode === "none" && tab !== "command" && !localDrawerOpen && (
        <FloatingOrb
          badgeCount={health?.alertSummary?.badgeTotal ?? 0}
          onOpenDrawer={() => setLocalDrawerOpen(true)}
        />
      )}
      {embedMode === "none" && localDrawerOpen && (
        <div
          style={{
            position: "fixed",
            top: 0,
            right: 0,
            bottom: 0,
            width: "min(500px, 94vw)",
            zIndex: 950,
            background: "#fff",
            borderLeft: "1px solid var(--border-subtle)",
            boxShadow: "-10px 0 32px rgba(15, 23, 42, 0.18)",
            display: "flex",
            flexDirection: "column",
          }}
        >
          <div
            style={{
              padding: "10px 14px",
              background: "var(--bg-sidebar)",
              color: "#fff",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            <strong>✦ 常驻悬浮智能助手</strong>
            <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => setLocalDrawerOpen(false)}>
              收起
            </button>
          </div>
          <div style={{ flex: 1, minHeight: 0 }}>
            <FloatingDrawerView
              authInfo={authInfo}
              erpContext={erpContext}
              onPreviewDoc={setPreviewDoc}
              onExpandToMain={() => {
                setLocalDrawerOpen(false);
                setTab("command");
              }}
            />
          </div>
        </div>
      )}
      <DocPreviewModal target={previewDoc} onClose={() => setPreviewDoc(null)} />
    </div>
  );
}
