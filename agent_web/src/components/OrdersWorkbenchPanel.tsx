import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import { formatAiAnalysisStatus, formatOperatorName, formatParseMode, formatRecommendationLabel } from "../utils/zhLabels";
import { DocLink } from "./DocLink";
import type {
  AmendmentPreview,
  DocLinkRef,
  OrderPartnerOption,
  OrderResult,
  OrderSummary,
  ProductOption,
} from "../types/api";

interface EditableOrderLine {
  productId: string;
  quantity: string;
  uom: string;
  rate: string;
  rawText: string;
  englishRequirement: string;
  remark: string;
}

const SAMPLE_SO_ENGLISH = `PO No: EN-PO-2026-991
Customer A
1. 304 Stainless Hex Socket Cap Bolt M8x30 - 200 pcs (Laser mark DIN912)
2. Cr-V Ratchet Combination Wrench 14mm - 15 pcs (Polybag packing)`;

const SAMPLE_PO_CHAT = "向温州恒固紧固件厂采购 500件 M8x30内六角螺栓 和 1000件 M8六角螺母";

function formatOrderMarginDisplay(val?: string | null): { text: string; isPending: boolean } {
  if (val === null || val === undefined) return { text: "待核实", isPending: true };
  const s = String(val).trim();
  if (!s || s.toLowerCase() === "null" || s.toLowerCase() === "undefined") {
    return { text: "待核实", isPending: true };
  }
  return { text: s.endsWith("%") ? s : `${s}%`, isPending: false };
}

interface OrdersWorkbenchPanelProps {
  initialOrderType?: "sales_order" | "purchase_order";
  initialOrderId?: string;
  onPreviewDoc?: (ref: DocLinkRef) => void;
}

export const OrdersWorkbenchPanel: React.FC<OrdersWorkbenchPanelProps> = ({
  initialOrderType,
  initialOrderId,
  onPreviewDoc,
}) => {
  const { actor } = useSession();
  const [orderType, setOrderType] = useState<"sales_order" | "purchase_order">(initialOrderType || "sales_order");
  const [partners, setPartners] = useState<OrderPartnerOption[]>([]);
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [orders, setOrders] = useState<OrderSummary[]>([]);

  const [partnerId, setPartnerId] = useState("");
  const [approvalMode, setApprovalMode] = useState(0);
  const [message, setMessage] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [active, setActive] = useState<OrderResult | null>(null);

  // Inline editable state
  const [editPartnerId, setEditPartnerId] = useState("");
  const [editPoNo, setEditPoNo] = useState("");
  const [editDeliveryDate, setEditDeliveryDate] = useState("");
  const [editRemarks, setEditRemarks] = useState("");
  const [editLines, setEditLines] = useState<EditableOrderLine[]>([]);
  const [dirty, setDirty] = useState(false);

  // Approval notes
  const [actionNote, setActionNote] = useState("");
  const [rejectReason, setRejectReason] = useState("");

  // Customer Amendment Diff state
  const [amendOpen, setAmendOpen] = useState(false);
  const [amendReason, setAmendReason] = useState("");
  const [amendLines, setAmendLines] = useState<EditableOrderLine[]>([]);
  const [amendPreview, setAmendPreview] = useState<AmendmentPreview | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [opts, list] = await Promise.all([
        apiClient.getOrderOptions(orderType, actor),
        apiClient.listOrders(orderType, actor),
      ]);
      setPartners(opts.partners);
      setProducts(opts.products);
      setOrders(list);
    } catch {
      // Ignore while booting
    }
  }, [orderType, actor]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!initialOrderId) return;
    apiClient
      .getOrderDetail(initialOrderId)
      .then((detail) => setActive(detail))
      .catch(() => {});
  }, [initialOrderId]);

  useEffect(() => {
    if (!active) return;
    const o = active.order;
    setEditPartnerId(o.partnerId);
    setEditPoNo(o.externalPoNo || "");
    setEditDeliveryDate(o.deliveryDate || "");
    setEditRemarks(o.remarks || "");
    const mapped = o.lines.map((ln) => ({
      productId: ln.productId,
      quantity: ln.quantity,
      uom: ln.uom,
      rate: ln.rate,
      rawText: ln.rawText || "",
      englishRequirement: ln.englishRequirement || "",
      remark: ln.remark || "",
    }));
    setEditLines(mapped);
    setAmendLines(mapped);
    setAmendPreview(null);
    setDirty(false);
  }, [active]);

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const idem = `ord-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      const res = file
        ? await apiClient.uploadOrderFile(file, orderType, message, partnerId, approvalMode, actor, idem)
        : await apiClient.createOrderFromChat(
            { orderType, message, partnerId: partnerId || undefined, approvalMode },
            actor,
            idem,
          );
      setActive(res);
      setNotice(res.assistantReply);
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "订单解析失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveProfile = async () => {
    if (!active?.suggestedProfile) return;
    setBusy(true);
    setError("");
    try {
      const saved = await apiClient.upsertOrderProfile(
        {
          customerId: active.order.partnerId,
          name: `${active.order.partnerName} 来单固定模板`,
          headerRowHint: active.suggestedProfile.headerRowHint,
          columnMap: active.suggestedProfile.columnMap,
        },
        actor,
      );
      setNotice(`已保存客户来单解析模板「${saved.name}」（${saved.id}），下次上传同客户文件将直接精确命中！`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存模板失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDraft = async () => {
    if (!active) return;
    setBusy(true);
    setError("");
    try {
      const updated = await apiClient.updateOrderDraft(
        active.erpOrderId,
        {
          revision: active.order.revision,
          partnerId: editPartnerId,
          externalPoNo: editPoNo,
          deliveryDate: editDeliveryDate,
          remarks: editRemarks,
          approvalMode: active.approvalMode,
          lines: editLines,
        },
        actor,
      );
      setActive(updated);
      setNotice(`已保存手动修改（版本 v${updated.order.revision}，新合计 ¥${updated.order.grandTotal}）。`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存修改失败");
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewAmend = async () => {
    if (!active) return;
    setBusy(true);
    setError("");
    try {
      const prev = await apiClient.previewOrderAmendment(active.erpOrderId, {
        reason: amendReason || "客户邮件改单",
        lines: amendLines.map((l) => ({ productId: l.productId, quantity: l.quantity, uom: l.uom, rate: l.rate })),
      });
      setAmendPreview(prev);
    } catch (err) {
      setError(err instanceof Error ? err.message : "改单 Diff 预览失败");
    } finally {
      setBusy(false);
    }
  };

  const handleApplyAmend = async () => {
    if (!active) return;
    setBusy(true);
    setError("");
    try {
      const updated = await apiClient.applyOrderAmendment(
        active.erpOrderId,
        {
          reason: amendReason || "客户改单确认",
          lines: amendLines.map((l) => ({ productId: l.productId, quantity: l.quantity, uom: l.uom, rate: l.rate })),
        },
        actor,
      );
      setActive(updated);
      setAmendOpen(false);
      setAmendPreview(null);
      setNotice(`客户改单已留痕生效（当前版本 v${updated.order.revision}，新合计 ¥${updated.order.grandTotal}）。`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "执行改单失败");
    } finally {
      setBusy(false);
    }
  };

  const isSo = orderType === "sales_order";
  const stage = active?.stage || active?.order.status || "draft";
  const isDraft = stage === "draft";
  const isPendingMgr = stage === "pending_manager";
  const isConfirmed = stage === "confirmed";

  return (
    <main className="workspace-split">
      {/* Left: Multi-format PO Upload / Chat + Recent Orders */}
      <section className="panel">
        <div className="panel-header">
          <div style={{ display: "flex", gap: 6 }}>
            <button
              type="button"
              className={`btn ${isSo ? "primary" : ""}`}
              onClick={() => {
                setOrderType("sales_order");
                setActive(null);
                setError("");
                setNotice("");
              }}
            >
              中英对照销售单 (SO)
            </button>
            <button
              type="button"
              className={`btn ${!isSo ? "primary" : ""}`}
              onClick={() => {
                setOrderType("purchase_order");
                setActive(null);
                setError("");
                setNotice("");
              }}
            >
              采购订单 (PO)
            </button>
          </div>
          <span className="badge brand">{isSo ? "多格式/纯英文来单→中英固定单" : "同构对话起草"}</span>
        </div>

        <div className="panel-body" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="agent-workbench-hint">
            提示：英文原单中英品名核对与采销草稿确认同样支持在「AI 对话中枢」内完成回读落草稿，正式审批与提交保留在原业务流程。
          </div>
          <form onSubmit={handleGenerate} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="form-grid">
              <div className="field">
                <label>{isSo ? "客户（可自动识别）" : "供应商"}</label>
                <select value={partnerId} onChange={(e) => setPartnerId(e.target.value)}>
                  <option value="">自动识别</option>
                  {partners.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>审批方式</label>
                <select value={approvalMode} onChange={(e) => setApprovalMode(Number(e.target.value))}>
                  <option value={0}>智能路由（推荐）</option>
                  <option value={1}>模式 1：纯人工确认</option>
                  <option value={2}>模式 2：Agent 建议</option>
                  <option value={3}>模式 3：Agent 辅助决策</option>
                </select>
              </div>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <input
                ref={fileRef}
                type="file"
                accept=".docx,.xlsx,.csv,.pdf,.txt"
                style={{ display: "none" }}
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
              <button type="button" className="btn" onClick={() => fileRef.current?.click()}>
                上传多格式/英文来单 (.docx/.xlsx/.csv/.pdf/.txt)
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

            <div className="quick-chips">
              <button
                type="button"
                className="chip-btn"
                onClick={() => setMessage(isSo ? SAMPLE_SO_ENGLISH : SAMPLE_PO_CHAT)}
              >
                填入{isSo ? "纯英文邮件 PO 样例" : "采购单对话样例"}
              </button>
            </div>

            <textarea
              className="composer-input"
              rows={5}
              placeholder={
                isSo
                  ? "直接粘贴客户发来的纯英文/中文邮件采购单正文，或上方上传不同客户的 Excel/PDF/CSV 原单..."
                  : "输入采购需求，例如：向温州恒固紧固件厂采购 500件 M8x30内六角螺栓..."
              }
              value={message}
              onChange={(e) => setMessage(e.target.value)}
            />
            <button type="submit" className="btn primary" disabled={busy || (!message.trim() && !file)}>
              {busy ? "正在识别与匹配库存 SKU..." : isSo ? "生成固定中英对照销售单" : "生成采购订单草稿"}
            </button>
          </form>

          {error && <div className="alert-box err">{error}</div>}
          {notice && <div className="alert-box ok" style={{ whiteSpace: "pre-wrap" }}>{notice}</div>}

          <div>
            <div style={{ fontSize: 12.5, fontWeight: 600, color: "var(--text-secondary)", marginBottom: 6 }}>
              最近{isSo ? "销售订单" : "采购订单"}（{orders.length}）
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {orders.slice(0, 10).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="btn"
                  style={{ justifyContent: "space-between" }}
                  onClick={async () => {
                    setError("");
                    setNotice("");
                    setActive(await apiClient.getOrderDetail(item.erpOrderId));
                  }}
                >
                  <span>
                    {item.erpOrderId} · {item.partnerName} {item.externalPoNo ? `(${item.externalPoNo})` : ""}
                  </span>
                  <span className={`badge ${item.status === "confirmed" ? "ok" : "warn"}`}>
                    {item.status} · ¥{item.payload.grandTotal}
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Right: Bilingual Fixed Order Workspace + Amendment Diff + Approval */}
      <section className="panel">
        <div className="panel-header" data-agent-field="order-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <h2 style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              {active ? (
                <>
                  {active.order.orderType === "sales_order" ? "固定中英销售单" : "采购订单"}{" "}
                  {onPreviewDoc ? (
                    <DocLink docId={active.erpOrderId} docType={active.order.orderType} onPreview={onPreviewDoc} />
                  ) : (
                    active.erpOrderId
                  )}
                </>
              ) : (
                "固定格式订单工作区"
              )}
            </h2>
            {active && <span className="badge brand">v{active.order.revision}</span>}
            {active && <span className="badge">解析：{formatParseMode(active.parseMode)}</span>}
          </div>
          {active && (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {onPreviewDoc && (
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    onPreviewDoc({ docType: active.order.orderType, docId: active.erpOrderId, label: active.erpOrderId })
                  }
                >
                  在线预览 PDF/表格/原单
                </button>
              )}
              {active.sourceAttachmentUrl && (
                <a className="btn" href={active.sourceAttachmentUrl} download={active.sourceFilename || "source_po"}>
                  原单附件
                </a>
              )}
              <a className="btn" href={active.exportUrl} download={`${active.erpOrderId}.xlsx`}>
                下载 .xlsx
              </a>
              <a className="btn primary" href={active.exportPdfUrl} download={`${active.erpOrderId}.pdf`}>
                下载 .pdf
              </a>
            </div>
          )}
        </div>

        <div className="panel-body">
          {!active ? (
            <p style={{ fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.75 }}>
              在左侧上传不同客户的 Excel / CSV / PDF 采购单或粘贴纯英文邮件订单，系统将自动：
              <br />
              1. 优先命中客户专属格式模板 Profile，新格式自动识别并支持一键沉淀；
              <br />
              2. 将纯英文描述精准匹配为库存标准 SKU，输出<strong>固定中英对照品名列</strong>（保留英文特殊要求，绝不打印快递单号）；
              <br />
              3. 支持草稿人工编辑、客户改单逐行 Diff（严格锁定已发数量）、三模式与可配置两阶段审批。
            </p>
          ) : (
            <>
              {(active.draftSaveResult || active.aiAnalysisResult) && (
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))", gap: 10, marginBottom: 12 }}>
                  {active.draftSaveResult && (
                    <div className={`alert-box ${active.draftSaveResult.saved ? "ok" : "err"}`} style={{ margin: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 4 }}>
                        <strong>ERP 草稿保存状态</strong>
                        <span className={`badge ${active.draftSaveResult.saved ? "ok" : "danger"}`}>
                          {active.draftSaveResult.saved ? "已保存" : "未保存"}
                        </span>
                      </div>
                      <div style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                        <div>
                          单号：<strong>{active.draftSaveResult.erpDocId || active.erpOrderId}</strong>
                          {active.draftSaveResult.readBackVerified ? "（ERP 回读确认）" : ""}
                        </div>
                        {active.draftSaveResult.message && <div>{active.draftSaveResult.message}</div>}
                      </div>
                    </div>
                  )}
                  {active.aiAnalysisResult && (
                    <div
                      className={`alert-box ${
                        active.aiAnalysisResult.status === "completed" && !active.aiAnalysisResult.pendingVerification
                          ? "ok"
                          : "warn"
                      }`}
                      style={{ margin: 0 }}
                    >
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, marginBottom: 4 }}>
                        <strong>AI 风险分析状态</strong>
                        <span
                          className={`badge ${
                            active.aiAnalysisResult.status === "completed" && !active.aiAnalysisResult.pendingVerification
                              ? "ok"
                              : "warn"
                          }`}
                        >
                          {formatAiAnalysisStatus(active.aiAnalysisResult.status)}
                        </span>
                      </div>
                      <div style={{ fontSize: 12.5, lineHeight: 1.55 }}>
                        {active.aiAnalysisResult.status === "failed" ? (
                          <strong>ERP 草稿已保存，请勿重复创建；AI 分析暂不可用，请人工核对单据</strong>
                        ) : active.aiAnalysisResult.message ? (
                          <div>{active.aiAnalysisResult.message}</div>
                        ) : active.aiAnalysisResult.pendingVerification || active.aiAnalysisResult.status === "pending_verification" ? (
                          <div>部分关键依据缺失，AI 结论已标为「待人工核实」，请人工核对单据。</div>
                        ) : (
                          <div>已完成单据风险分析。</div>
                        )}
                        {active.aiAnalysisResult.missingEvidence && active.aiAnalysisResult.missingEvidence.length > 0 && (
                          <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                            待核实依据：{active.aiAnalysisResult.missingEvidence.join("、")}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {active.suggestedProfile && active.orderType === "sales_order" && (
                <div className="alert-box warn" style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <span>识别到新客户表格版式，可一键保存为该客户专属解析模板（Profile），下次秒级精确解析。</span>
                  <button type="button" className="btn primary" disabled={busy} onClick={() => void handleSaveProfile()}>
                    保存客户模板
                  </button>
                </div>
              )}

              <div className="meta-grid">
                <div className="meta-box" data-agent-field="order-partner">
                  <div className="label">{active.orderType === "sales_order" ? "客户" : "供应商"}</div>
                  <div className="value">{active.order.partnerName}</div>
                </div>
                <div className="meta-box">
                  <div className="label">客户/外部单号</div>
                  {isDraft ? (
                    <input
                      className="inline-input"
                      value={editPoNo}
                      onChange={(e) => {
                        setEditPoNo(e.target.value);
                        setDirty(true);
                      }}
                    />
                  ) : (
                    <div className="value">{active.order.externalPoNo || "-"}</div>
                  )}
                </div>
                <div className="meta-box">
                  <div className="label">订单合计（{active.order.currency}）</div>
                  <div className="value" style={{ color: "var(--brand)" }}>
                    ¥ {active.order.grandTotal}
                  </div>
                </div>
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <strong style={{ fontSize: 13 }}>
                  明细行（强制中英对照标准库存品名）
                </strong>
                <div style={{ display: "flex", gap: 6 }}>
                  {active.orderType === "sales_order" && (
                    <button type="button" className="btn" onClick={() => setAmendOpen((v) => !v)}>
                      {amendOpen ? "收起改单 Diff" : "客户改单 Diff（锁定已发量）"}
                    </button>
                  )}
                  {isDraft && (
                    <button type="button" className="btn primary" disabled={busy || !dirty} onClick={() => void handleSaveDraft()}>
                      保存修改
                    </button>
                  )}
                </div>
              </div>

              <div className="table-scroll">
                <table className="data-table" style={{ minWidth: 620 }}>
                  <thead>
                    <tr>
                      <th style={{ width: 32 }}>#</th>
                      <th style={{ minWidth: 220 }}>商品名（中英对照）</th>
                      <th style={{ minWidth: 110 }}>规格型号</th>
                      <th className="num" style={{ width: 92 }}>数量 / 已发</th>
                      <th className="num" style={{ width: 92 }}>单价</th>
                      <th className="num" style={{ width: 96 }}>小计</th>
                      <th style={{ minWidth: 120 }}>英文特殊要求</th>
                    </tr>
                  </thead>
                  <tbody>
                    {editLines.map((ln, idx) => {
                      const srv = active.order.lines[idx];
                      return (
                        <tr key={idx}>
                          <td>{idx + 1}</td>
                          <td data-agent-field={`order-line-${idx}-product`}>
                            {isDraft ? (
                              <select
                                className="inline-input"
                                value={ln.productId}
                                onChange={(e) => {
                                  setEditLines((prev) =>
                                    prev.map((x, i) => (i === idx ? { ...x, productId: e.target.value } : x)),
                                  );
                                  setDirty(true);
                                }}
                              >
                                {products.map((p) => (
                                  <option key={p.id} value={p.id}>
                                    {p.label} / {p.englishName}
                                  </option>
                                ))}
                              </select>
                            ) : (
                              <>
                                <div>{srv?.productName}</div>
                                <div className="sub-en">{srv?.englishName}</div>
                              </>
                            )}
                          </td>
                          <td>{srv ? `${srv.specification} / ${srv.model}` : "-"}</td>
                          <td className="num">
                            {isDraft ? (
                              <input
                                className="inline-input num"
                                style={{ width: 72 }}
                                value={ln.quantity}
                                onChange={(e) => {
                                  setEditLines((prev) =>
                                    prev.map((x, i) => (i === idx ? { ...x, quantity: e.target.value } : x)),
                                  );
                                  setDirty(true);
                                }}
                              />
                            ) : (
                              `${ln.quantity} ${ln.uom}`
                            )}
                            {srv && Number(srv.shippedQty) > 0 && (
                              <div className="sub-en">已发 {srv.shippedQty}</div>
                            )}
                          </td>
                          <td className="num">
                            {isDraft ? (
                              <input
                                className="inline-input num"
                                style={{ width: 78 }}
                                value={ln.rate}
                                onChange={(e) => {
                                  setEditLines((prev) =>
                                    prev.map((x, i) => (i === idx ? { ...x, rate: e.target.value } : x)),
                                  );
                                  setDirty(true);
                                }}
                              />
                            ) : (
                              `¥${ln.rate}`
                            )}
                          </td>
                          <td className="num">
                            <strong>¥{srv?.amount || "-"}</strong>
                          </td>
                          <td style={{ fontSize: 12 }}>{srv?.englishRequirement || ln.englishRequirement || "-"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {/* Customer Amendment Diff Drawer */}
              {amendOpen && (
                <div className="quick-drawer" style={{ marginTop: 14 }}>
                  <strong>客户改单逐行 Diff 对比（自动锁定已发数量，防止新数量 &lt; 已发数或误删已发行）</strong>
                  <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 6 }}>
                    {amendLines.map((ln, idx) => (
                      <div key={idx} style={{ display: "flex", gap: 6, alignItems: "center" }}>
                        <select
                          className="inline-input"
                          style={{ flex: 2 }}
                          value={ln.productId}
                          onChange={(e) =>
                            setAmendLines((prev) => prev.map((x, i) => (i === idx ? { ...x, productId: e.target.value } : x)))
                          }
                        >
                          {products.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.label} ({p.id})
                            </option>
                          ))}
                        </select>
                        <input
                          className="inline-input num"
                          style={{ width: 80 }}
                          value={ln.quantity}
                          onChange={(e) =>
                            setAmendLines((prev) => prev.map((x, i) => (i === idx ? { ...x, quantity: e.target.value } : x)))
                          }
                        />
                        <input
                          className="inline-input num"
                          style={{ width: 80 }}
                          value={ln.rate}
                          onChange={(e) =>
                            setAmendLines((prev) => prev.map((x, i) => (i === idx ? { ...x, rate: e.target.value } : x)))
                          }
                        />
                        <button
                          type="button"
                          className="btn danger"
                          disabled={amendLines.length <= 1}
                          onClick={() => setAmendLines((prev) => prev.filter((_, i) => i !== idx))}
                        >
                          删
                        </button>
                      </div>
                    ))}
                    <div className="composer-row" style={{ marginTop: 4 }}>
                      <input
                        className="composer-input"
                        placeholder="填写客户改单原因（如：客户邮件要求螺栓减至80件）"
                        value={amendReason}
                        onChange={(e) => setAmendReason(e.target.value)}
                      />
                      <button type="button" className="btn" onClick={() => void handlePreviewAmend()}>
                        预览改单 Diff
                      </button>
                    </div>

                    {amendPreview && (
                      <div className={`alert-box ${amendPreview.canApply ? "ok" : "err"}`}>
                        {amendPreview.blocked.length > 0 ? (
                          <div>
                            <strong>改单被拦截（已发量保护）：</strong>
                            {amendPreview.blocked.map((b, i) => (
                              <div key={i}>• {b.message}</div>
                            ))}
                          </div>
                        ) : (
                          <div>
                            <strong>校验通过：</strong>修改 {amendPreview.modified.length} 项、新增 {amendPreview.added.length} 项、删除{" "}
                            {amendPreview.removed.length} 项。
                            <button
                              type="button"
                              className="btn success"
                              style={{ marginLeft: 10 }}
                              disabled={busy}
                              onClick={() => void handleApplyAmend()}
                            >
                              确认执行改单留痕
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* AI Risk Advisory Card (V22-REQ-03: Honest Pending Verification & Null-Safe Margin) */}
              {active.advisory && (() => {
                const adv = active.advisory;
                const isPendingVerif =
                  adv.recommendation === "PENDING_VERIFICATION" ||
                  Boolean(adv.pendingVerification) ||
                  active.aiAnalysisResult?.status === "pending_verification";
                const badgeTone = isPendingVerif
                  ? "warn"
                  : adv.recommendation === "APPROVE"
                    ? "ok"
                    : adv.recommendation === "REJECT"
                      ? "danger"
                      : "warn";
                const recLabel = adv.recommendationLabel || formatRecommendationLabel(adv.recommendation);
                const margin = formatOrderMarginDisplay(adv.estimatedMarginPct);
                const showMargin = active.orderType === "sales_order" || adv.estimatedMarginPct !== undefined;
                return (
                  <div className="advisory-card" style={{ marginTop: 14 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <span className={`badge ${badgeTone}`}>
                        AI 风险分析：{recLabel}
                      </span>
                      {showMargin && (
                        <span style={{ fontSize: 12.5, color: "var(--text-secondary)", display: "inline-flex", alignItems: "center", gap: 6 }}>
                          预估整单毛利率：
                          {margin.isPending ? (
                            <span className="badge warn">待核实</span>
                          ) : (
                            <strong>{margin.text}</strong>
                          )}
                        </span>
                      )}
                    </div>
                    {adv.summary && <p style={{ margin: "8px 0", fontSize: 13 }}>{adv.summary}</p>}
                    {adv.missingEvidence && adv.missingEvidence.length > 0 && (
                      <div style={{ fontSize: 12.2, color: "var(--warn)", marginBottom: 6 }}>
                        缺失依据（待人工核实）：{adv.missingEvidence.join("、")}
                      </div>
                    )}
                    {(adv.checks || []).length > 0 && (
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
                    )}
                    {(active.decisionOptions || []).length > 0 && active.approvalMode === 3 && (
                      <div className="decision-grid" style={{ marginTop: 10 }}>
                        {active.decisionOptions.map((opt) => {
                          const optMargin = formatOrderMarginDisplay(opt.estimatedMarginPct);
                          return (
                            <div key={opt.id} className="decision-card">
                              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                                <strong style={{ fontSize: 13 }}>{opt.title}</strong>
                                <span className={`badge ${opt.recommended ? (isPendingVerif ? "warn" : "ok") : ""}`}>{opt.tag}</span>
                              </div>
                              <div style={{ fontSize: 13, margin: "6px 0", display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                                <span>合计 <strong>¥{opt.grandTotal}</strong></span>
                                <span>· 预估毛利</span>
                                {optMargin.isPending ? <span className="badge warn">待核实</span> : <strong>{optMargin.text}</strong>}
                              </div>
                              <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                                <div>交期：{opt.deliveryImpact}</div>
                                <div>风险：{opt.riskNote}</div>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })()}

              {/* Configurable 2-stage / 1-stage Approval Footer */}
              <div className={`approval-bar ${isConfirmed ? "confirmed" : ""}`} data-agent-field="order-confirm-bar">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>
                    {active.approvalModeLabel} · {active.requireManagerApproval ? "两阶段（经办提交→经理确认）" : "单人自确认模式"}
                  </strong>
                  <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>当前身份：{actor.label}</span>
                </div>

                {isConfirmed ? (
                  <div style={{ fontSize: 13 }}>
                    已由 <strong>{formatOperatorName(active.confirmedBy)}</strong> 正式确认定稿。
                  </div>
                ) : isDraft ? (
                  <div className="composer-row">
                    <input
                      className="composer-input"
                      placeholder="填写提交或确认说明（可选）"
                      value={actionNote}
                      onChange={(e) => setActionNote(e.target.value)}
                    />
                    {active.requireManagerApproval ? (
                      <button
                        type="button"
                        className="btn primary"
                        disabled={busy || dirty}
                        onClick={async () => {
                          setBusy(true);
                          setError("");
                          try {
                            setActive(await apiClient.submitOrder(active.erpOrderId, actionNote, actor));
                            await refresh();
                          } catch (err) {
                            setError(err instanceof Error ? err.message : "提交失败");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        核对无误，提交经理审批
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn success"
                        disabled={busy || dirty}
                        onClick={async () => {
                          setBusy(true);
                          setError("");
                          try {
                            setActive(await apiClient.confirmOrder(active.erpOrderId, actionNote, actor));
                            await refresh();
                          } catch (err) {
                            setError(err instanceof Error ? err.message : "确认失败");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        人工直接确认定稿
                      </button>
                    )}
                  </div>
                ) : isPendingMgr ? (
                  <div className="composer-row">
                    <input
                      className="composer-input"
                      placeholder="经理审批备注或退回原因"
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn danger"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        setError("");
                        try {
                          setActive(await apiClient.rejectOrder(active.erpOrderId, rejectReason, actor));
                          await refresh();
                        } catch (err) {
                          setError(err instanceof Error ? err.message : "退回失败");
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      退回修改
                    </button>
                    <button
                      type="button"
                      className="btn success"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        setError("");
                        try {
                          setActive(await apiClient.confirmOrder(active.erpOrderId, rejectReason, actor));
                          await refresh();
                        } catch (err) {
                          setError(err instanceof Error ? err.message : "确认失败");
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      经理批准确认
                    </button>
                  </div>
                ) : null}
              </div>
            </>
          )}
        </div>
      </section>
    </main>
  );
};
