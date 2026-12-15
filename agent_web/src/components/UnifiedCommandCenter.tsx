import React, { useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import type {
  ChatQuotationResult,
  CustomerOption,
  DocLinkRef,
  DynamicPlanRecord,
  PersonalShortcutRecord,
  ProductOption,
  QuotationRecordSummary,
  UnmatchedInquiryItem,
  V2WorkflowInfo,
  VisualActionPlan,
} from "../types/api";
import { AlertCenterPanel } from "./AlertCenterPanel";
import { ApprovalGovernancePanel } from "./ApprovalGovernancePanel";
import { ComputerUsePanel } from "./ComputerUsePanel";
import { RichTextWithDocLinks } from "./DocLink";
import { DynamicPlanPanel } from "./DynamicPlanPanel";
import { FulfillmentBackorderPanel } from "./FulfillmentBackorderPanel";
import { GhostCursorOverlay } from "./GhostCursorOverlay";
import { ModelCenterPanel } from "./ModelCenterPanel";
import { OrdersWorkbenchPanel } from "./OrdersWorkbenchPanel";
import { QuotationArtifactCard } from "./QuotationArtifactCard";
import { ScreenshotPurchasePanel } from "./ScreenshotPurchasePanel";
import type { WorkspaceTab } from "./SidebarNav";
import { WorkflowWorkshopPanel } from "./WorkflowWorkshopPanel";

interface CommandMessage {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
  workflowName?: string;
}

interface CanvasTabEntry {
  id: string;
  widget: string;
  title: string;
  props: Record<string, unknown>;
}

interface UnifiedCommandCenterProps {
  customers: CustomerOption[];
  products: ProductOption[];
  quotationHistory: QuotationRecordSummary[];
  activeQuotation: ChatQuotationResult | null;
  onSetActiveQuotation: React.Dispatch<React.SetStateAction<ChatQuotationResult | null>>;
  actionBusy: boolean;
  actionError: string;
  onSelectQuotationHistory: (item: QuotationRecordSummary) => Promise<void>;
  onSaveQuotationEdits: (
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
  ) => Promise<void>;
  onSwitchQuotationModeOrOption: (quotationId: string, approvalMode?: number, selectedOptionId?: string) => Promise<void>;
  onSubmitQuotationToManager: (quotationId: string, note: string) => Promise<void>;
  onRejectQuotationToDraft: (quotationId: string, reason: string) => Promise<void>;
  onConfirmQuotationFinal: (quotationId: string, note: string) => Promise<void>;
  onQuickProductCreated: (product: ProductOption, rawItem: UnmatchedInquiryItem | null) => Promise<void>;
  onRefreshGlobal: () => Promise<void>;
  onPreviewDoc: (ref: DocLinkRef) => void;
  onNavigateTab: (tab: WorkspaceTab) => void;
}

const QUICK_EXAMPLES = [
  "给客户A报价 100件 M8x30内六角螺栓，10把 14mm梅花扳手",
  "客户A下单 150把 14mm梅花扳手，生成中英对照销售单",
  "查一下最近哪些订单有欠货准备后续再发",
  "立即执行一次热销低库存和超时订单巡检",
];

export const UnifiedCommandCenter: React.FC<UnifiedCommandCenterProps> = ({
  customers,
  products,
  quotationHistory,
  activeQuotation,
  onSetActiveQuotation,
  actionBusy,
  actionError,
  onSelectQuotationHistory,
  onSaveQuotationEdits,
  onSwitchQuotationModeOrOption,
  onSubmitQuotationToManager,
  onRejectQuotationToDraft,
  onConfirmQuotationFinal,
  onQuickProductCreated,
  onRefreshGlobal,
  onPreviewDoc,
  onNavigateTab,
}) => {
  const { actor } = useSession();
  const [workflows, setWorkflows] = useState<V2WorkflowInfo[]>([]);
  const [messages, setMessages] = useState<CommandMessage[]>([
    {
      id: "v2-welcome",
      role: "assistant",
      workflowName: "智能对话中枢",
      content:
        "欢迎使用智能企业 ERP v2.0 统一对话中枢！\n无需在多个菜单间来回切换：直接告诉我您要做什么（报价、英文/Word/PDF 客户采购单转中英销售单、分批发货与多快递问答、上传淘宝采购截图入库、热销低库存巡检），我会自动在右侧唤出对应的动态工作台。\n对话中出现的所有单据号都是超链接，点击即可弹窗直接预览 PDF / Excel / Word / 截图原件。",
    },
  ]);
  const [input, setInput] = useState("");
  const [approvalMode, setApprovalMode] = useState(0);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [chatBusy, setChatBusy] = useState(false);
  const [wideCanvas, setWideCanvas] = useState(false);
  const [ghostEnabled, setGhostEnabled] = useState(true);
  const [activeVisualPlan, setActiveVisualPlan] = useState<VisualActionPlan | null>(null);
  const [activeDynamicPlan, setActiveDynamicPlan] = useState<DynamicPlanRecord | null>(null);
  const [shortcuts, setShortcuts] = useState<PersonalShortcutRecord[]>([]);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [canvasTabs, setCanvasTabs] = useState<CanvasTabEntry[]>([
    { id: "welcome", widget: "welcome", title: "工作台总览", props: {} },
  ]);
  const [activeCanvasId, setActiveCanvasId] = useState<string>("welcome");

  const loadShortcuts = () => {
    apiClient
      .listPersonalShortcuts(actor)
      .then(setShortcuts)
      .catch(() => {});
  };

  useEffect(() => {
    apiClient
      .listV2Workflows()
      .then(setWorkflows)
      .catch(() => {});
    loadShortcuts();
  }, [actor]);

  const openCanvas = (widget: string, title: string, props: Record<string, unknown> = {}) => {
    if (widget === "keep") return;
    const tabId = `${widget}:${String(props.quotationId || props.orderId || props.recordId || props.orderType || "main")}`;
    setCanvasTabs((prev) => {
      const exists = prev.find((t) => t.id === tabId);
      if (exists) {
        return prev.map((t) => (t.id === tabId ? { ...t, title, props } : t));
      }
      const next = prev.filter((t) => t.id !== "welcome");
      return [...next.slice(-5), { id: tabId, widget, title, props }];
    });
    setActiveCanvasId(tabId);
  };

  const dispatchMessage = async (textToSend: string, fileToSend: File | null) => {
    const userDisplay = fileToSend
      ? `[上传文件：${fileToSend.name}]${textToSend ? ` ${textToSend}` : ""}`
      : textToSend;
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: userDisplay }]);
    setChatBusy(true);

    try {
      const idemKey = `v2-web-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const res = await apiClient.dispatchV2Chat(
        { message: textToSend, approvalMode, file: fileToSend },
        actor,
        idemKey,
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

      // Sync active quotation state if router produced a quotation result
      if (res.canvas.widget === "quotation" && res.data && (res.data as { erpQuotationId?: string }).erpQuotationId) {
        onSetActiveQuotation(res.data as unknown as ChatQuotationResult);
      }
      if (res.canvas.widget === "dynamic_plan" && res.data && (res.data as { id?: string }).id) {
        setActiveDynamicPlan(res.data as unknown as DynamicPlanRecord);
      }

      if (res.previewDoc) {
        onPreviewDoc(res.previewDoc);
      }

      if (res.canvas && res.canvas.widget && res.canvas.widget !== "keep") {
        openCanvas(res.canvas.widget, res.canvas.title || res.workflowName, res.canvas.props || {});
      }

      if (ghostEnabled && res.visualPlan && res.visualPlan.steps.length > 0) {
        setActiveVisualPlan(res.visualPlan);
      }

      await onRefreshGlobal();
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "error",
          content: err instanceof Error ? err.message : "指令处理失败",
        },
      ]);
    } finally {
      setChatBusy(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (chatBusy) return;
    const trimmed = input.trim();
    if (!trimmed && !selectedFile) return;
    const f = selectedFile;
    setInput("");
    setSelectedFile(null);
    if (fileRef.current) fileRef.current.value = "";
    await dispatchMessage(trimmed, f);
  };

  const currentCanvas = canvasTabs.find((t) => t.id === activeCanvasId) || canvasTabs[0];

  return (
    <main className={`workspace-split ${wideCanvas ? "expanded-artifact" : ""}`}>
      {/* Left: Single Continuous AI Conversation */}
      {!wideCanvas && (
        <section className="panel">
          <div className="panel-header">
            <h2>智能助手对话中枢</h2>
            <select
              className="role-select"
              aria-label="审批方式"
              value={approvalMode}
              onChange={(e) => setApprovalMode(Number(e.target.value))}
            >
              <option value={0}>审批模式：智能路由（推荐）</option>
              <option value={1}>模式 1：纯人工确认</option>
              <option value={2}>模式 2：助手建议 + 人工确认</option>
              <option value={3}>模式 3：多方案决策 + 人工确认</option>
            </select>
          </div>

          <div className="panel-body">
            <div className="chat-feed">
              {messages.map((m) => (
                <div key={m.id} className={`msg ${m.role}`}>
                  {m.workflowName && m.role === "assistant" && (
                    <div style={{ marginBottom: 4 }}>
                      <span className="meta-tag brand">命中工作流：{m.workflowName}</span>
                    </div>
                  )}
                  <RichTextWithDocLinks text={m.content} onPreview={onPreviewDoc} />
                </div>
              ))}
              {chatBusy && (
                <div className="msg assistant">正在分析语义、匹配内置工作流并准备右侧工作台...</div>
              )}
            </div>
          </div>

          <form className="chat-composer" onSubmit={handleSubmit}>
            <div className="quick-chips">
              {QUICK_EXAMPLES.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  className="chip-btn"
                  disabled={chatBusy}
                  onClick={() => void dispatchMessage(sample, null)}
                >
                  {sample.slice(0, 20)}...
                </button>
              ))}
              {shortcuts.map((sc) => (
                <button
                  key={sc.id}
                  type="button"
                  className="chip-btn"
                  style={{ borderColor: "var(--ok)", color: "var(--ok)" }}
                  disabled={chatBusy}
                  title={`我的快捷指令（已用 ${sc.useCount} 次）：${sc.promptTemplate}`}
                  onClick={() => void dispatchMessage(sc.promptTemplate, null)}
                >
                  ★ {sc.title}
                </button>
              ))}
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <input
                ref={fileRef}
                type="file"
                accept=".docx,.xlsx,.csv,.pdf,.txt,.png,.jpg,.jpeg,.webp"
                style={{ display: "none" }}
                onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
              />
              <button type="button" className="btn" disabled={chatBusy} onClick={() => fileRef.current?.click()}>
                上传订单文件 / 淘宝截图
              </button>
              {selectedFile && (
                <>
                  <span className="badge brand">已选：{selectedFile.name}</span>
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
                placeholder="直接说出需求，例如：给客户A报价 100件 M8x30螺栓；或上传 Word/PDF/Excel 来单与淘宝截图..."
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void handleSubmit(e);
                  }
                }}
              />
              <button type="submit" className="btn primary" disabled={chatBusy || (!input.trim() && !selectedFile)}>
                {chatBusy ? "处理中..." : "发送"}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Right: Dynamic Canvas mounting any workflow workbench on demand */}
      <section className="panel" style={{ overflow: "hidden" }}>
        <div className="canvas-tab-bar">
          {wideCanvas && (
            <button type="button" className="btn" onClick={() => setWideCanvas(false)}>
              展开左侧对话
            </button>
          )}
          <span style={{ fontSize: 12, color: "var(--text-muted)", whiteSpace: "nowrap" }}>动态画布：</span>
          {canvasTabs.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`canvas-tab-pill ${currentCanvas?.id === t.id ? "active" : ""}`}
              onClick={() => setActiveCanvasId(t.id)}
            >
              {t.title}
            </button>
          ))}
          <div style={{ flex: 1 }} />
          <button
            type="button"
            className={`btn ${ghostEnabled ? "primary" : ""}`}
            style={{ padding: "4px 10px", fontSize: 12 }}
            onClick={() => setGhostEnabled((v) => !v)}
            title="开启后，助手每次操作均会用独立虚拟鼠标逐步定位并展示填表过程（绝不影响您的真实鼠标）"
          >
            {ghostEnabled ? "虚拟鼠标演示：开" : "虚拟鼠标演示：关"}
          </button>
          {!wideCanvas && (
            <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={() => setWideCanvas(true)}>
              宽屏专注画布
            </button>
          )}
        </div>

        <div style={{ flex: 1, minHeight: 0, overflowY: "auto", display: "flex", flexDirection: "column" }}>
          {currentCanvas?.widget === "welcome" && (
            <div className="panel-body">
              <h2 style={{ margin: "0 0 6px", fontSize: 17 }}>动态工作台画布（按对话意图自动唤出）</h2>
              <p style={{ margin: 0, fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.65 }}>
                在左侧任意输入业务需求或上传 Word / PDF / Excel / 淘宝截图，系统会自动识别工作流并在此处展开对应的可编辑表格与审批面板。您也可以点击下方内置工作流卡片立即体验：
              </p>
              <div className="welcome-grid">
                {workflows.map((wf) => (
                  <button
                    key={wf.id}
                    type="button"
                    className="welcome-card"
                    onClick={() => {
                      if (wf.widget === "preview" && quotationHistory.length > 0) {
                        onPreviewDoc({
                          docType: "quotation",
                          docId: quotationHistory[0].erpQuotationId,
                          label: quotationHistory[0].erpQuotationId,
                        });
                      } else {
                        void dispatchMessage(wf.samplePrompt, null);
                      }
                    }}
                  >
                    <div>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                        <strong style={{ fontSize: 13.5, color: "var(--text-primary)" }}>{wf.name}</strong>
                        <span className="badge brand">{wf.category}</span>
                      </div>
                      <p style={{ margin: "6px 0 0", fontSize: 12.2, color: "var(--text-secondary)", lineHeight: 1.5 }}>
                        {wf.description}
                      </p>
                    </div>
                    <span style={{ fontSize: 12, color: "var(--brand)", fontWeight: 500 }}>
                      点击示例直接唤出 →
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {currentCanvas?.widget === "quotation" && (
            <QuotationArtifactCard
              activeResult={activeQuotation}
              history={quotationHistory}
              customers={customers}
              products={products}
              actionBusy={actionBusy}
              actionError={actionError}
              isWide={wideCanvas}
              onToggleWide={() => setWideCanvas((v) => !v)}
              onPreviewDoc={onPreviewDoc}
              onSelectHistory={onSelectQuotationHistory}
              onSaveEdits={onSaveQuotationEdits}
              onSwitchModeOrOption={onSwitchQuotationModeOrOption}
              onSubmitToManager={onSubmitQuotationToManager}
              onRejectToDraft={onRejectQuotationToDraft}
              onConfirmFinal={onConfirmQuotationFinal}
              onQuickProductCreated={onQuickProductCreated}
            />
          )}

          {currentCanvas?.widget === "orders" && (
            <OrdersWorkbenchPanel
              key={`${String(currentCanvas.props.orderType || "sales_order")}-${String(currentCanvas.props.orderId || "")}`}
              initialOrderType={(currentCanvas.props.orderType as "sales_order" | "purchase_order") || "sales_order"}
              initialOrderId={String(currentCanvas.props.orderId || "")}
              onPreviewDoc={onPreviewDoc}
            />
          )}

          {currentCanvas?.widget === "fulfillment" && <FulfillmentBackorderPanel />}

          {currentCanvas?.widget === "screenshot" && <ScreenshotPurchasePanel />}

          {currentCanvas?.widget === "alerts" && (
            <AlertCenterPanel onNavigateTab={onNavigateTab} onChanged={onRefreshGlobal} />
          )}

          {currentCanvas?.widget === "governance" && (
            <div style={{ padding: 16 }}>
              <ApprovalGovernancePanel
                customers={customers}
                products={products}
                onPolicyChanged={onRefreshGlobal}
              />
            </div>
          )}

          {currentCanvas?.widget === "dynamic_plan" && (
            <DynamicPlanPanel
              key={String(currentCanvas.props.intentId || activeDynamicPlan?.id || "dyn")}
              initialRecord={activeDynamicPlan}
              intentId={String(currentCanvas.props.intentId || "")}
              onPreviewDoc={onPreviewDoc}
              onShortcutSaved={loadShortcuts}
            />
          )}

          {currentCanvas?.widget === "evolution" && (
            <div style={{ padding: 16 }}>
              <WorkflowWorkshopPanel
                onWorkflowsChanged={() => {
                  apiClient.listV2Workflows().then(setWorkflows).catch(() => {});
                  void onRefreshGlobal();
                }}
                onTryPrompt={(p) => void dispatchMessage(p, null)}
              />
            </div>
          )}

          {currentCanvas?.widget === "computer_use" && (
            <div style={{ padding: 16 }}>
              <ComputerUsePanel
                key={String(currentCanvas.props.taskId || "cu")}
                initialTaskId={String(currentCanvas.props.taskId || "")}
                onPreviewDoc={onPreviewDoc}
              />
            </div>
          )}

          {currentCanvas?.widget === "models" && (
            <div style={{ padding: 16 }}>
              <ModelCenterPanel onChanged={onRefreshGlobal} />
            </div>
          )}
        </div>
      </section>
      <GhostCursorOverlay plan={activeVisualPlan} onDismiss={() => setActiveVisualPlan(null)} />
    </main>
  );
};
