import React, { useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import { formatAiAnalysisStatus, formatOperatorName, formatRecommendationLabel } from "../utils/zhLabels";
import { DocLink } from "./DocLink";
import type {
  ChatQuotationResult,
  CustomerOption,
  DocLinkRef,
  ProductOption,
  QuotationRecordSummary,
  UnmatchedInquiryItem,
} from "../types/api";

interface EditableLine {
  productId: string;
  quantity: string;
  uom: string;
  rate: string;
  priceSource: string;
  rawText: string;
  remark: string;
}

interface QuotationArtifactCardProps {
  activeResult: ChatQuotationResult | null;
  history: QuotationRecordSummary[];
  customers: CustomerOption[];
  products: ProductOption[];
  actionBusy: boolean;
  actionError: string;
  onSelectHistory: (item: QuotationRecordSummary) => Promise<void>;
  onSaveEdits: (
    quotationId: string,
    payload: {
      revision?: number;
      customerId: string;
      transactionDate: string;
      validTill: string;
      remarks: string;
      approvalMode: number;
      lines: EditableLine[];
    },
  ) => Promise<void>;
  onSwitchModeOrOption: (quotationId: string, approvalMode?: number, selectedOptionId?: string) => Promise<void>;
  onSubmitToManager: (quotationId: string, note: string) => Promise<void>;
  onRejectToDraft: (quotationId: string, reason: string) => Promise<void>;
  onConfirmFinal: (quotationId: string, note: string) => Promise<void>;
  onQuickProductCreated: (product: ProductOption, rawItem: UnmatchedInquiryItem | null) => Promise<void>;
  isWide?: boolean;
  onToggleWide?: () => void;
  onPreviewDoc?: (ref: DocLinkRef) => void;
}

const STAGE_LABELS: Record<string, { text: string; tone: string }> = {
  draft: { text: "草稿 · 可人工编辑", tone: "warn" },
  pending_manager: { text: "待经理复核（已锁定）", tone: "brand" },
  confirmed: { text: "已正式确认", tone: "ok" },
};

function formatMarginPctDisplay(val?: string | null): { text: string; isPending: boolean } {
  if (val === null || val === undefined) return { text: "待核实", isPending: true };
  const s = String(val).trim();
  if (!s || s.toLowerCase() === "null" || s.toLowerCase() === "undefined") {
    return { text: "待核实", isPending: true };
  }
  return { text: s.endsWith("%") ? s : `${s}%`, isPending: false };
}

export const QuotationArtifactCard: React.FC<QuotationArtifactCardProps> = ({
  activeResult,
  history,
  customers,
  products,
  actionBusy,
  actionError,
  onSelectHistory,
  onSaveEdits,
  onSwitchModeOrOption,
  onSubmitToManager,
  onRejectToDraft,
  onConfirmFinal,
  onQuickProductCreated,
  isWide = false,
  onToggleWide,
  onPreviewDoc,
}) => {
  const { actor } = useSession();

  const [customerId, setCustomerId] = useState("");
  const [txDate, setTxDate] = useState("");
  const [validTill, setValidTill] = useState("");
  const [remarks, setRemarks] = useState("");
  const [lines, setLines] = useState<EditableLine[]>([]);
  const [dirty, setDirty] = useState(false);

  const [actionNote, setActionNote] = useState("");
  const [rejectReason, setRejectReason] = useState("");

  // Inline quick product creation drawer state
  const [quickTarget, setQuickTarget] = useState<UnmatchedInquiryItem | null>(null);
  const [showQuickDrawer, setShowQuickDrawer] = useState(false);
  const [qpId, setQpId] = useState("");
  const [qpLabel, setQpLabel] = useState("");
  const [qpEn, setQpEn] = useState("");
  const [qpSpec, setQpSpec] = useState("");
  const [qpModel, setQpModel] = useState("");
  const [qpUom, setQpUom] = useState("件");
  const [qpPrice, setQpPrice] = useState("10.00");
  const [qpMinSale, setQpMinSale] = useState("8.00");
  const [qpErr, setQpErr] = useState("");
  const [qpBusy, setQpBusy] = useState(false);

  useEffect(() => {
    if (!activeResult) return;
    const q = activeResult.quotation;
    setCustomerId(q.customerId);
    setTxDate(q.transactionDate);
    setValidTill(q.validTill || "");
    setRemarks(q.remarks || "");
    setLines(
      q.lines.map((ln) => ({
        productId: ln.productId,
        quantity: ln.quantity,
        uom: ln.uom,
        rate: ln.rate,
        priceSource: ln.priceSource || "",
        rawText: ln.rawText || "",
        remark: ln.remark || "",
      })),
    );
    setDirty(false);
    setActionNote("");
    setRejectReason("");
  }, [activeResult]);

  if (!activeResult) {
    return (
      <section className="panel">
        <div className="panel-header">
          <h2>固定模板报价单工作区（可人工编辑 + 三模式审批）</h2>
          <span className="badge">待生成</span>
        </div>
        <div className="panel-body">
          <p style={{ color: "var(--text-secondary)", fontSize: 13.5, lineHeight: 1.75 }}>
            在左侧输入文字询价或上传 `.xlsx / .csv / .txt` 询价表，系统将完成：
            <br />
            1. <strong>三层 SKU 匹配与别名记忆</strong>（精确型号 → 客户别名库 → Top-3 候选）；
            <br />
            2. <strong>确定性取价与多单位换算校验</strong>（支持按件/盒/箱自动折算与底价红线拦截）；
            <br />
            3. <strong>草稿全字段人工手动编辑 + Diff 留痕</strong>（改完可自动回写别名库）；
            <br />
            4. <strong>模式 1 纯人工 / 模式 2 Agent 建议 / 模式 3 Agent 多方案辅助决策</strong> + 可配置「经办提交→经理确认」流；
            <br />
            5. 一键导出固定模板 <strong>.xlsx</strong> 与正式中文 <strong>.pdf</strong> 报价单。
          </p>
          {history.length > 0 && (
            <div style={{ marginTop: 18 }}>
              <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 8, color: "var(--text-secondary)" }}>
                最近报价单（点击进入核对/编辑/审批）
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {history.slice(0, 8).map((item) => {
                  const st = STAGE_LABELS[item.status] || { text: item.status, tone: "" };
                  return (
                    <button
                      key={item.id}
                      className="btn"
                      style={{ justifyContent: "space-between" }}
                      onClick={() => void onSelectHistory(item)}
                    >
                      <span>
                        {item.erpQuotationId} · {item.customerName} · 模式{item.approvalMode}
                      </span>
                      <span className={`badge ${st.tone}`}>
                        {st.text} · ¥{item.payload.grandTotal}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </section>
    );
  }

  const q = activeResult.quotation;
  const stage = activeResult.stage || q.status;
  const isDraft = stage === "draft";
  const isPendingMgr = stage === "pending_manager";
  const isConfirmed = stage === "confirmed";
  const requireMgr = activeResult.requireManagerApproval;
  const stageMeta = STAGE_LABELS[stage] || { text: stage, tone: "" };

  const updateLineField = (idx: number, patch: Partial<EditableLine>) => {
    setLines((prev) => prev.map((ln, i) => (i === idx ? { ...ln, ...patch } : ln)));
    setDirty(true);
  };

  const handleProductOrUomChange = async (idx: number, nextProductId: string, nextUom: string) => {
    const prod = products.find((p) => p.id === nextProductId);
    const effUom = nextUom || prod?.uom || "件";
    updateLineField(idx, { productId: nextProductId, uom: effUom });
    try {
      const quote = await apiClient.lookupPriceQuote(
        {
          customerId: customerId || q.customerId,
          productId: nextProductId,
          quantity: lines[idx]?.quantity || "1",
          uom: effUom,
        },
        actor,
      );
      updateLineField(idx, {
        productId: nextProductId,
        uom: quote.uom || effUom,
        rate: quote.selected.rate,
        priceSource: quote.selected.sourceLabel,
      });
    } catch {
      // Keep manual input editable even if lookup fails
    }
  };

  const handleAddRow = () => {
    const firstProd = products[0];
    if (!firstProd) return;
    setLines((prev) => [
      ...prev,
      {
        productId: firstProd.id,
        quantity: "10",
        uom: firstProd.uom,
        rate: firstProd.minimumSale || "1.00",
        priceSource: "手工新增行",
        rawText: "",
        remark: "",
      },
    ]);
    setDirty(true);
  };

  const handleDeleteRow = (idx: number) => {
    if (lines.length <= 1) return;
    setLines((prev) => prev.filter((_, i) => i !== idx));
    setDirty(true);
  };

  const handleSaveClick = async () => {
    await onSaveEdits(q.id, {
      revision: q.revision,
      customerId,
      transactionDate: txDate,
      validTill,
      remarks,
      approvalMode: activeResult.approvalMode,
      lines,
    });
    setDirty(false);
  };

  const openQuickCreate = (raw: UnmatchedInquiryItem | null) => {
    setQuickTarget(raw);
    setQpId(`HW-NEW-${Math.floor(100 + Math.random() * 900)}`);
    setQpLabel(raw?.rawText || "");
    setQpEn("");
    setQpSpec("");
    setQpModel("");
    setQpUom(raw?.uom || "件");
    setQpPrice("10.00");
    setQpMinSale("8.00");
    setQpErr("");
    setShowQuickDrawer(true);
  };

  const handleQuickCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setQpBusy(true);
    setQpErr("");
    try {
      const created = await apiClient.quickCreateProduct(
        {
          id: qpId.trim(),
          label: qpLabel.trim(),
          englishName: qpEn.trim(),
          specification: qpSpec.trim(),
          model: qpModel.trim(),
          uom: qpUom.trim() || "件",
          tier2Price: qpPrice.trim(),
          minimumSale: qpMinSale.trim(),
          bindAliasRawText: quickTarget?.rawText || undefined,
          bindCustomerId: customerId || q.customerId,
        },
        actor,
      );
      // Immediately append to editable lines so clerk can save into the draft
      const nextLines: EditableLine[] = [
        ...lines,
        {
          productId: created.product.id,
          quantity: quickTarget?.quantity || "10",
          uom: created.product.uom,
          rate: qpPrice.trim(),
          priceSource: "快捷建品二档价",
          rawText: quickTarget?.rawText || qpLabel.trim(),
          remark: quickTarget?.remark || "行内快捷建品",
        },
      ];
      setLines(nextLines);
      setDirty(true);
      setShowQuickDrawer(false);
      await onQuickProductCreated(created.product, quickTarget);
    } catch (err) {
      setQpErr(err instanceof Error ? err.message : "快捷建品失败");
    } finally {
      setQpBusy(false);
    }
  };

  return (
    <section className="panel">
      <div className="panel-header" data-agent-field="quotation-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <h2 style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            报价单{" "}
            {onPreviewDoc ? (
              <DocLink docId={q.id} docType="quotation" onPreview={onPreviewDoc} />
            ) : (
              q.id
            )}
          </h2>
          <span className={`badge ${stageMeta.tone}`}>{stageMeta.text}</span>
          <span className="badge">版本 v{q.revision || 1}</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {onPreviewDoc && (
            <button
              type="button"
              className="btn"
              onClick={() => onPreviewDoc({ docType: "quotation", docId: q.id, label: q.id })}
            >
              在线预览 PDF/表格
            </button>
          )}
          {onToggleWide && (
            <button type="button" className="btn" onClick={onToggleWide}>
              {isWide ? "恢复对话分栏" : "宽屏专注编辑"}
            </button>
          )}
          <a className="btn" href={activeResult.exportUrl} download={`${q.id}.xlsx`}>
            下载 .xlsx
          </a>
          <a className="btn primary" href={activeResult.exportPdfUrl} download={`${q.id}.pdf`}>
            下载正式 .pdf
          </a>
        </div>
      </div>

      <div className="panel-body">
        <div className="agent-workbench-hint">
          提示：在「AI 对话中枢」中可先做零写入试算与人工确认保存草稿，再回到此处执行完整行内编辑、经理复核与正式定稿。
        </div>
        {(activeResult.draftSaveResult || activeResult.aiAnalysisResult) && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 10, marginBottom: 12 }}>
            {activeResult.draftSaveResult && (
              <div className={`alert-box ${activeResult.draftSaveResult.saved ? "ok" : "err"}`} style={{ margin: 0 }}>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 4 }}>
                  <strong>ERP 草稿保存状态</strong>
                  <span className={`badge ${activeResult.draftSaveResult.saved ? "ok" : "danger"}`}>
                    {activeResult.draftSaveResult.saved ? "已保存" : "未保存"}
                  </span>
                </div>
                <div style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                  <div>
                    单号：<strong>{activeResult.draftSaveResult.erpDocId || q.id}</strong>
                    {activeResult.draftSaveResult.readBackVerified ? "（ERP 回读确认）" : ""}
                  </div>
                  {activeResult.draftSaveResult.message && <div>{activeResult.draftSaveResult.message}</div>}
                </div>
              </div>
            )}
            {activeResult.aiAnalysisResult && (
              <div
                className={`alert-box ${
                  activeResult.aiAnalysisResult.status === "completed" && !activeResult.aiAnalysisResult.pendingVerification
                    ? "ok"
                    : "warn"
                }`}
                style={{ margin: 0 }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 4 }}>
                  <strong>AI 风险分析状态</strong>
                  <span
                    className={`badge ${
                      activeResult.aiAnalysisResult.status === "completed" && !activeResult.aiAnalysisResult.pendingVerification
                        ? "ok"
                        : "warn"
                    }`}
                  >
                    {formatAiAnalysisStatus(activeResult.aiAnalysisResult.status)}
                  </span>
                </div>
                <div style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                  {activeResult.aiAnalysisResult.status === "failed" ? (
                    <strong>ERP 草稿已保存，请勿重复创建；AI 分析暂不可用，请人工核对单据</strong>
                  ) : activeResult.aiAnalysisResult.message ? (
                    <div>{activeResult.aiAnalysisResult.message}</div>
                  ) : activeResult.aiAnalysisResult.pendingVerification || activeResult.aiAnalysisResult.status === "pending_verification" ? (
                    <div>部分关键业务依据缺失，AI 结论已标记为「待人工核实」，请人工核对后再决定。</div>
                  ) : (
                    <div>已完成价格、库存与毛利风控核验。</div>
                  )}
                  {activeResult.aiAnalysisResult.missingEvidence && activeResult.aiAnalysisResult.missingEvidence.length > 0 && (
                    <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                      待核实依据：{activeResult.aiAnalysisResult.missingEvidence.join("、")}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
        {activeResult.rejectReason && isDraft && (
          <div className="alert-box err" style={{ marginBottom: 12 }}>
            <strong>经理退回意见：</strong>
            {activeResult.rejectReason}（草稿已解锁，请修改后重新提交）
          </div>
        )}

        {/* Unmatched items quick-create callout */}
        {activeResult.unmatchedItems && activeResult.unmatchedItems.length > 0 && isDraft && (
          <div className="alert-box warn" style={{ marginBottom: 12 }}>
            <div style={{ fontWeight: 600, marginBottom: 6 }}>
              检测到 {activeResult.unmatchedItems.length} 项库存未建档商品：
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {activeResult.unmatchedItems.map((u, i) => (
                <div key={i} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <span>
                    「{u.rawText}」 × {u.quantity} {u.uom}
                  </span>
                  <button type="button" className="btn" onClick={() => openQuickCreate(u)}>
                    + 行内快捷建品并加入报价
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Inline Quick Product Creation Drawer */}
        {showQuickDrawer && isDraft && (
          <form className="quick-drawer" onSubmit={handleQuickCreateSubmit}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
              <strong>+ 行内快捷建品（保存后立即入库并自动绑定别名）</strong>
              <button type="button" className="btn" onClick={() => setShowQuickDrawer(false)}>
                收起
              </button>
            </div>
            <div className="form-grid">
              <div className="field">
                <label>商品编号 *</label>
                <input value={qpId} onChange={(e) => setQpId(e.target.value)} required />
              </div>
              <div className="field">
                <label>标准中文品名 *</label>
                <input value={qpLabel} onChange={(e) => setQpLabel(e.target.value)} required />
              </div>
              <div className="field">
                <label>英文品名</label>
                <input value={qpEn} onChange={(e) => setQpEn(e.target.value)} placeholder="如 Titanium Washer M10" />
              </div>
              <div className="field">
                <label>规格 / 型号</label>
                <div style={{ display: "flex", gap: 6 }}>
                  <input value={qpSpec} onChange={(e) => setQpSpec(e.target.value)} placeholder="规格" style={{ flex: 1 }} />
                  <input value={qpModel} onChange={(e) => setQpModel(e.target.value)} placeholder="型号" style={{ flex: 1 }} />
                </div>
              </div>
              <div className="field">
                <label>库存单位 / 二档参考价</label>
                <div style={{ display: "flex", gap: 6 }}>
                  <input value={qpUom} onChange={(e) => setQpUom(e.target.value)} style={{ width: 70 }} />
                  <input value={qpPrice} onChange={(e) => setQpPrice(e.target.value)} placeholder="二档价" style={{ flex: 1 }} />
                </div>
              </div>
              <div className="field">
                <label>最低售价参考</label>
                <input value={qpMinSale} onChange={(e) => setQpMinSale(e.target.value)} />
              </div>
            </div>
            {qpErr && <div className="alert-box err" style={{ marginTop: 8 }}>{qpErr}</div>}
            <div style={{ marginTop: 10, display: "flex", gap: 8 }}>
              <button type="submit" className="btn primary" disabled={qpBusy}>
                {qpBusy ? "建档中..." : "建品并添加到当前报价行"}
              </button>
            </div>
          </form>
        )}

        {/* Editable Header Metadata */}
        <div className="meta-grid">
          <div className="meta-box" data-agent-field="quotation-customer">
            <div className="label">客户（可切换）</div>
            {isDraft ? (
              <select
                className="inline-input"
                value={customerId}
                onChange={(e) => {
                  setCustomerId(e.target.value);
                  setDirty(true);
                }}
              >
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            ) : (
              <div className="value">{q.customerName}</div>
            )}
          </div>
          <div className="meta-box">
            <div className="label">命中价格档位</div>
            <div className="value">{q.priceList || "默认价目表"}</div>
          </div>
          <div className="meta-box" data-agent-field="quotation-total">
            <div className="label">报价合计（{q.currency}）</div>
            <div className="value" style={{ color: "var(--brand)" }}>
              ¥ {q.grandTotal} {dirty && <span style={{ fontSize: 11, color: "var(--warn)" }}>(有未保存改动)</span>}
            </div>
          </div>
          <div className="meta-box">
            <div className="label">报价日期</div>
            {isDraft ? (
              <input
                type="date"
                className="inline-input"
                value={txDate}
                onChange={(e) => {
                  setTxDate(e.target.value);
                  setDirty(true);
                }}
              />
            ) : (
              <div className="value">{q.transactionDate}</div>
            )}
          </div>
          <div className="meta-box">
            <div className="label">有效期至</div>
            {isDraft ? (
              <input
                type="date"
                className="inline-input"
                value={validTill}
                onChange={(e) => {
                  setValidTill(e.target.value);
                  setDirty(true);
                }}
              />
            ) : (
              <div className="value">{q.validTill || "-"}</div>
            )}
          </div>
          <div className="meta-box">
            <div className="label">制单 / 提交 / 确认</div>
            <div className="value" style={{ fontSize: 12 }}>
              {formatOperatorName(q.createdBy)} / {activeResult.submittedBy ? formatOperatorName(activeResult.submittedBy) : "-"} /{" "}
              {q.confirmedBy ? formatOperatorName(q.confirmedBy) : "待确认"}
            </div>
          </div>
        </div>

        {/* Editable Lines Table */}
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 8,
            marginBottom: 8,
          }}
        >
          <strong style={{ fontSize: 13.5 }}>报价明细（{isDraft ? "可直接人工修改任意字段" : "当前状态已锁定"}）</strong>
          {isDraft && (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button type="button" className="btn" onClick={() => openQuickCreate(null)}>
                + 快捷建品
              </button>
              <button type="button" className="btn" onClick={handleAddRow}>
                + 新增行
              </button>
              <button type="button" className="btn primary" disabled={actionBusy || !dirty} onClick={() => void handleSaveClick()}>
                {actionBusy ? "保存中..." : "保存修改并重算"}
              </button>
            </div>
          )}
        </div>

        <div className="table-scroll">
          <table className="data-table" style={{ minWidth: 620 }}>
            <thead>
              <tr>
                <th style={{ width: 34 }}>#</th>
                <th style={{ minWidth: 260 }}>商品（中英对照）与价格来源 / 风险</th>
                <th style={{ width: 84 }} className="num">数量</th>
                <th style={{ width: 78 }}>单位</th>
                <th style={{ width: 96 }} className="num">单价</th>
                <th style={{ width: 100 }} className="num">小计</th>
                {isDraft && <th style={{ width: 44, textAlign: "center" }}>删</th>}
              </tr>
            </thead>
            <tbody>
              {lines.map((ln, idx) => {
                const srvLine = q.lines[idx];
                const prod = products.find((p) => p.id === ln.productId);
                const uomChoices = Object.keys(prod?.uomConversions || { [prod?.uom || ln.uom || "件"]: "1" });
                return (
                  <tr key={idx}>
                    <td style={{ color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>{idx + 1}</td>
                    <td data-agent-field={`quotation-line-${idx}-product`}>
                      {isDraft ? (
                        <select
                          className="inline-input"
                          value={ln.productId}
                          onChange={(e) => void handleProductOrUomChange(idx, e.target.value, ln.uom)}
                        >
                          {products.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.label} ({p.id})
                            </option>
                          ))}
                        </select>
                      ) : (
                        <div style={{ fontWeight: 500 }}>{srvLine?.productName || ln.productId}</div>
                      )}
                      {srvLine?.englishName && <div className="sub-en">{srvLine.englishName}</div>}
                      {ln.rawText && <div className="sub-en">原询价：{ln.rawText}</div>}
                      {/* Horizontal price source & risk tags — never squeezed into a narrow vertical column */}
                      <div className="tag-strip">
                        <span className="meta-tag brand">
                          来源：{srvLine?.priceSource || ln.priceSource || "档位价"}
                        </span>
                        {srvLine?.belowMinimumSale && (
                          <span className="meta-tag danger">破底价（参考 ¥{srvLine.minimumSaleRate}）</span>
                        )}
                        {srvLine?.stockShortage && (
                          <span className="meta-tag warn">现货不足（现存 {srvLine.stockQty}）</span>
                        )}
                        {srvLine?.matchSource === "alias_memory" && (
                          <span className="meta-tag ok">别名库命中</span>
                        )}
                        {srvLine?.uomWarning && <span className="meta-tag danger">单位换算待核对</span>}
                      </div>
                    </td>
                    <td>
                      {isDraft ? (
                        <input
                          className="inline-input num"
                          value={ln.quantity}
                          onChange={(e) => updateLineField(idx, { quantity: e.target.value })}
                        />
                      ) : (
                        <div style={{ textAlign: "right", fontFamily: "var(--font-mono)" }}>{ln.quantity}</div>
                      )}
                    </td>
                    <td>
                      {isDraft ? (
                        <select
                          className="inline-input"
                          value={uomChoices.includes(ln.uom) ? ln.uom : uomChoices[0]}
                          onChange={(e) => void handleProductOrUomChange(idx, ln.productId, e.target.value)}
                        >
                          {uomChoices.map((u) => (
                            <option key={u} value={u}>
                              {u}
                            </option>
                          ))}
                        </select>
                      ) : (
                        ln.uom
                      )}
                      {srvLine?.conversionFactor && srvLine.conversionFactor !== "1" && (
                        <div className="sub-en">
                          1{srvLine.uom}={srvLine.conversionFactor}
                          {srvLine.stockUom}
                        </div>
                      )}
                    </td>
                    <td data-agent-field={`quotation-line-${idx}-rate`}>
                      {isDraft ? (
                        <input
                          className="inline-input num"
                          value={ln.rate}
                          onChange={(e) => updateLineField(idx, { rate: e.target.value, priceSource: "人工手工改价" })}
                        />
                      ) : (
                        <div style={{ textAlign: "right", fontFamily: "var(--font-mono)" }}>¥{ln.rate}</div>
                      )}
                    </td>
                    <td className="num">
                      <strong>¥{srvLine?.amount || "-"}</strong>
                    </td>
                    {isDraft && (
                      <td style={{ textAlign: "center" }}>
                        <button
                          type="button"
                          className="btn danger"
                          style={{ padding: "4px 8px" }}
                          disabled={lines.length <= 1}
                          onClick={() => handleDeleteRow(idx)}
                        >
                          ×
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {/* Human Diff Audit Summary */}
        {activeResult.humanDiff && activeResult.humanDiff.length > 0 && (
          <div className="diff-box">
            <strong>人工修改留痕（对比 AI 初始草稿，共 {activeResult.humanDiff.length} 项改动）：</strong>
            <ul>
              {activeResult.humanDiff.map((d, i) => (
                <li key={i}>
                  {d.label}：{d.before ? <del>{d.before}</del> : "（无）"} → <strong>{d.after || "（已删）"}</strong>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Three-Mode Approval Panel */}
        <div className="mode-panel">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <strong>审批模式切换（三模式人机协同）</strong>
            <div style={{ display: "flex", gap: 6 }}>
              {([1, 2, 3] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  className={`btn ${activeResult.approvalMode === m ? "primary" : ""}`}
                  disabled={actionBusy || isConfirmed}
                  onClick={() => void onSwitchModeOrOption(q.id, m)}
                >
                  {m === 1 ? "模式1 纯人工" : m === 2 ? "模式2 Agent建议" : "模式3 Agent辅助决策"}
                </button>
              ))}
            </div>
          </div>

          {activeResult.approvalMode === 1 && (
            <div style={{ fontSize: 13, color: "var(--text-secondary)", marginTop: 10 }}>
              <strong>模式 1（纯人工确认）：</strong>Agent 仅完成结构化整理与确定性金额核算，不输出通过/驳回倾向，请人工完整核对原询价与明细后决定。
            </div>
          )}

          {activeResult.approvalMode === 2 && activeResult.aiAnalysisResult?.status === "failed" && !activeResult.advisory && (
            <div className="alert-box warn" style={{ marginTop: 10 }}>
              <strong>ERP 草稿已保存，请勿重复创建；AI 分析暂不可用，请人工核对单据</strong>
            </div>
          )}

          {activeResult.approvalMode === 2 && activeResult.advisory && (() => {
            const adv = activeResult.advisory;
            const isPendingVerif =
              adv.recommendation === "PENDING_VERIFICATION" ||
              Boolean(adv.pendingVerification) ||
              activeResult.aiAnalysisResult?.status === "pending_verification";
            const badgeTone = isPendingVerif
              ? "warn"
              : adv.recommendation === "APPROVE"
                ? "ok"
                : adv.recommendation === "REJECT"
                  ? "danger"
                  : "warn";
            const recLabel = adv.recommendationLabel || formatRecommendationLabel(adv.recommendation);
            const margin = formatMarginPctDisplay(adv.estimatedMarginPct);
            return (
              <div className="advisory-card">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span className={`badge ${badgeTone}`}>
                    Agent 建议：{recLabel}
                  </span>
                  <span style={{ fontSize: 12.5, color: "var(--text-secondary)", display: "inline-flex", alignItems: "center", gap: 6 }}>
                    预估整单毛利率：
                    {margin.isPending ? (
                      <span className="badge warn">待核实</span>
                    ) : (
                      <strong>{margin.text}</strong>
                    )}
                  </span>
                </div>
                {adv.summary && <p style={{ margin: "8px 0", fontSize: 13 }}>{adv.summary}</p>}
                {adv.missingEvidence && adv.missingEvidence.length > 0 && (
                  <div style={{ fontSize: 12.2, color: "var(--warn)", marginBottom: 6 }}>
                    缺失依据（待人工核实）：{adv.missingEvidence.join("、")}
                  </div>
                )}
                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  {(adv.checks || []).map((ck) => (
                    <div key={ck.code} style={{ fontSize: 12.5 }}>
                      <span className={`badge ${ck.level}`} style={{ marginRight: 6 }}>
                        {ck.title}
                      </span>
                      <span style={{ color: "var(--text-secondary)" }}>{ck.detail}</span>
                    </div>
                  ))}
                </div>
              </div>
            );
          })()}

          {activeResult.approvalMode === 3 && (
            <>
              <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 8 }}>
                以下方案价格均基于基准草稿锁定计算，反复切换方案仅在固定方案间切换、绝不叠加折上折；如需重新基准化，请手工改价后点击「保存修改并重算」。
              </div>
              <div className="decision-grid">
                {(activeResult.decisionOptions || []).map((opt) => {
                  const chosen = activeResult.selectedOptionId === opt.id;
                  const margin = formatMarginPctDisplay(opt.estimatedMarginPct);
                  const isPending =
                    activeResult.advisory?.recommendation === "PENDING_VERIFICATION" ||
                    activeResult.aiAnalysisResult?.status === "pending_verification";
                  return (
                    <div key={opt.id} className={`decision-card ${chosen ? "selected" : ""}`}>
                      <div>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                          <strong style={{ fontSize: 13.5, lineHeight: 1.4 }}>{opt.title}</strong>
                          <span className={`badge ${opt.recommended ? (isPending ? "warn" : "ok") : ""}`}>{opt.tag}</span>
                        </div>
                        <div style={{ fontSize: 13.5, margin: "8px 0", display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          <span>
                            合计 <strong style={{ color: "var(--brand)" }}>¥{opt.grandTotal}</strong>
                          </span>
                          <span>· 预估毛利</span>
                          {margin.isPending ? (
                            <span className="badge warn">待核实</span>
                          ) : (
                            <strong>{margin.text}</strong>
                          )}
                        </div>
                        <div style={{ fontSize: 12.2, color: "var(--text-secondary)", lineHeight: 1.55 }}>
                          <div>交期：{opt.deliveryImpact}</div>
                          <div>风险：{opt.riskNote}</div>
                        </div>
                      </div>
                      {isDraft && (
                        <button
                          type="button"
                          className={`btn ${chosen ? "success" : "primary"}`}
                          style={{ width: "100%", justifyContent: "center" }}
                          disabled={actionBusy || chosen}
                          onClick={() => void onSwitchModeOrOption(q.id, 3, opt.id)}
                        >
                          {chosen ? "✓ 已套用此方案" : "套用此方案至草稿"}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>

        {/* Configurable Two-Stage / Single-Stage Confirmation Footer */}
        <div className={`approval-bar ${isConfirmed ? "confirmed" : ""}`} data-agent-field="quotation-confirm-bar">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <strong>
              {requireMgr
                ? "当前流程：两阶段确认（经办人工核对修改 → 提交经理复核确认）"
                : "当前流程：单人自确认模式（人工核对后直接定稿）"}
            </strong>
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>当前身份：{actor.label}</span>
          </div>

          {actionError && <div className="alert-box err">{actionError}</div>}

          {isConfirmed ? (
            <div style={{ fontSize: 13 }}>
              已由 <strong>{formatOperatorName(q.confirmedBy)}</strong> 正式确认，固定模板表格与 PDF 已更新签字信息。
              {q.confirmNote ? `（备注：${q.confirmNote}）` : ""}
            </div>
          ) : isDraft ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {dirty && (
                <div style={{ fontSize: 12.5, color: "var(--warn)" }}>
                  您有尚未保存的手动编辑改动，请先点击上方「保存修改并重算」后再提交。
                </div>
              )}
              <div className="composer-row">
                <input
                  className="composer-input"
                  placeholder={requireMgr ? "填写提交给经理的说明（可选）" : "填写确认定稿备注（可选）"}
                  value={actionNote}
                  onChange={(e) => setActionNote(e.target.value)}
                />
                {requireMgr ? (
                  <button
                    type="button"
                    className="btn primary"
                    disabled={actionBusy || dirty}
                    onClick={() => void onSubmitToManager(q.id, actionNote)}
                  >
                    {actionBusy ? "提交中..." : "核对无误，提交经理审批"}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="btn success"
                    disabled={actionBusy || dirty}
                    onClick={() => void onConfirmFinal(q.id, actionNote)}
                  >
                    {actionBusy ? "确认中..." : "人工直接确认定稿"}
                  </button>
                )}
              </div>
            </div>
          ) : isPendingMgr ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                已由经办人 <strong>{formatOperatorName(activeResult.submittedBy || q.createdBy)}</strong> 核对提交。请切换右上角身份为「销售经理」执行批准确认或退回修改。
              </div>
              <div className="composer-row">
                <input
                  className="composer-input"
                  placeholder="经理审批备注（同意备注或退回修改意见）"
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                />
                <button
                  type="button"
                  className="btn danger"
                  disabled={actionBusy}
                  onClick={() => void onRejectToDraft(q.id, rejectReason)}
                >
                  退回经办修改
                </button>
                <button
                  type="button"
                  className="btn success"
                  disabled={actionBusy}
                  onClick={() => void onConfirmFinal(q.id, rejectReason)}
                >
                  {actionBusy ? "确认中..." : "经理批准确认"}
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </section>
  );
};
