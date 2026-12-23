import React from "react";
import type {
  AgentAttachmentRef,
  AgentSourceRef,
  AgentWorkingQuote,
  DocLinkRef,
} from "../../types/api";
import { formatFieldLabel, formatWorkingLineStatus } from "../../utils/zhLabels";
import { DocLink } from "../DocLink";

interface AgentWorkingQuoteCardProps {
  quote: AgentWorkingQuote;
  sources?: AgentSourceRef[];
  attachments?: AgentAttachmentRef[];
  compact?: boolean;
  onClose?: () => void;
  onPreviewDoc: (ref: DocLinkRef) => void;
}

function lineStatusTone(status?: string): string {
  const norm = (status || "").toLowerCase();
  if (norm === "matched") return "ok";
  if (norm === "ambiguous" || norm === "pending") return "warn";
  if (norm === "unmatched") return "danger";
  return "";
}

function formatMoney(val: string | number | null | undefined, currency?: string): string {
  if (val === null || val === undefined || val === "") return "—";
  const prefix = currency === "USD" ? "$" : "¥";
  return `${prefix}${val}`;
}

export const AgentWorkingQuoteCard: React.FC<AgentWorkingQuoteCardProps> = ({
  quote,
  sources = [],
  attachments = [],
  compact = false,
  onClose,
  onPreviewDoc,
}) => {
  const currency = quote.currency || "CNY";
  const diffs = quote.diffs || [];
  const unmatched = quote.unmatchedLines || [];

  return (
    <section className={`panel agent-quote-canvas ${compact ? "compact" : ""}`}>
      <div className="panel-header agent-quote-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span className="badge warn" style={{ fontWeight: 700 }}>
            试算工作稿 · 未写入 ERP
          </span>
          <h2>报价试算明细（v{quote.version || 1}）</h2>
          {quote.readOnlyConstraint && <span className="badge brand">仅查询模式生效</span>}
        </div>
        {onClose && (
          <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={onClose}>
            收起画布
          </button>
        )}
      </div>

      <div className="panel-body" style={{ display: "grid", gap: 14, alignContent: "start" }}>
        {/* 头部业务摘要 */}
        <div className="meta-grid" style={{ marginBottom: 0 }}>
          <div className="meta-box">
            <div className="label">往来客户</div>
            <div className="value">{quote.customerName || quote.customerId || "待确认客户"}</div>
            {quote.tierLabel && <div className="sub-en">客户档位：{quote.tierLabel}</div>}
          </div>
          <div className="meta-box">
            <div className="label">适用价目表</div>
            <div className="value">{quote.priceList || "默认授权价目表"}</div>
            {quote.warehouse && <div className="sub-en">核对仓库：{quote.warehouse}</div>}
          </div>
          <div className="meta-box">
            <div className="label">取价 / 库存时点</div>
            <div className="value" style={{ fontSize: 12.8 }}>
              {quote.asOf || "本次实时查询"}
            </div>
            <div className="sub-en">状态：仅会话内试算，未占 ERP 单号</div>
          </div>
          <div className="meta-box">
            <div className="label">试算合计</div>
            <div className="value" style={{ color: "var(--brand)", fontSize: 16 }}>
              {formatMoney(quote.grandTotal, currency)}
            </div>
            {(quote.previousGrandTotal !== undefined && quote.previousGrandTotal !== null) ||
            (quote.deltaGrandTotal !== undefined && quote.deltaGrandTotal !== null) ? (
              <div className="sub-en" style={{ color: "#b45309", fontWeight: 600 }}>
                {quote.previousGrandTotal !== undefined && quote.previousGrandTotal !== null
                  ? `原合计 ${formatMoney(quote.previousGrandTotal, currency)}`
                  : ""}
                {quote.deltaGrandTotal !== undefined && quote.deltaGrandTotal !== null
                  ? ` · 差额 ${String(quote.deltaGrandTotal).startsWith("-") ? "" : "+"}${formatMoney(quote.deltaGrandTotal, currency)}`
                  : ""}
              </div>
            ) : null}
          </div>
        </div>

        {/* 前后版本差异高亮条 */}
        {diffs.length > 0 && (
          <div className="diff-box" style={{ marginTop: 0 }}>
            <strong>本轮调整差异（相对上一试算版本）：</strong>
            <ul>
              {diffs.map((d, idx) => (
                <li key={`${d.rowId || idx}-${d.field}`}>
                  {d.lineNo ? `第 ${d.lineNo} 行 · ` : ""}
                  <strong>{d.label || formatFieldLabel(d.field)}：</strong>
                  <span style={{ textDecoration: "line-through", color: "var(--text-muted)" }}>
                    {d.before ?? "空"}
                  </span>
                  {" → "}
                  <strong style={{ color: "var(--brand)" }}>{d.after ?? "空"}</strong>
                  {d.deltaAmount !== undefined && d.deltaAmount !== null && (
                    <span style={{ marginLeft: 6, color: "#b45309" }}>
                      （金额差额 {String(d.deltaAmount).startsWith("-") ? "" : "+"}
                      {formatMoney(d.deltaAmount, currency)}）
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* 逐行试算明细表 */}
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>行号</th>
                <th>商品与规格</th>
                <th className="num">数量 / 单位</th>
                <th className="num">单价与取价依据</th>
                <th className="num">行小计</th>
                <th>现货与状态</th>
              </tr>
            </thead>
            <tbody>
              {quote.lines.map((line) => {
                const isChanged = diffs.some(
                  (d) => (d.rowId && d.rowId === line.rowId) || (d.lineNo && d.lineNo === line.lineNo),
                );
                const shortageNum = Number(line.shortageQty ?? 0);
                return (
                  <tr
                    key={line.rowId || line.lineNo}
                    className={isChanged ? "agent-quote-changed-row" : undefined}
                  >
                    <td style={{ whiteSpace: "nowrap" }}>
                      <strong>#{line.lineNo}</strong>
                      {line.sourceLocation && <div className="sub-en">{line.sourceLocation}</div>}
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>
                        {line.productName || line.rawText || "待确认商品"}
                      </div>
                      {line.englishName && <div className="sub-en">{line.englishName}</div>}
                      <div className="sub-en">
                        {[line.productId, line.specification, line.model].filter(Boolean).join(" · ")}
                      </div>
                      {line.rawText && line.productName && line.rawText !== line.productName && (
                        <div className="sub-en">原文：{line.rawText}</div>
                      )}
                      {line.warning && (
                        <div style={{ fontSize: 11.5, color: "#b45309", marginTop: 3 }}>⚠ {line.warning}</div>
                      )}
                    </td>
                    <td className="num" style={{ whiteSpace: "nowrap" }}>
                      <div>
                        <strong>{line.quantity}</strong> {line.uom}
                      </div>
                      {line.conversionFactor && line.stockUom && (
                        <div className="sub-en">
                          1 {line.uom} = {line.conversionFactor} {line.stockUom}
                        </div>
                      )}
                    </td>
                    <td className="num">
                      <div style={{ fontWeight: 600 }}>{formatMoney(line.unitPrice, line.currency || currency)}</div>
                      {(line.priceSource || line.priceBasis || line.priceList) && (
                        <div className="sub-en" style={{ textAlign: "right" }}>
                          {line.priceBasis || line.priceSource || line.priceList}
                        </div>
                      )}
                    </td>
                    <td className="num" style={{ fontWeight: 600 }}>
                      {formatMoney(line.amount, line.currency || currency)}
                    </td>
                    <td>
                      <div style={{ display: "flex", flexDirection: "column", gap: 4, alignItems: "flex-start" }}>
                        <span className={`meta-tag ${lineStatusTone(line.status)}`}>
                          {formatWorkingLineStatus(line.status)}
                        </span>
                        {line.availableQty !== undefined && line.availableQty !== null ? (
                          <span className={`meta-tag ${shortageNum > 0 ? "danger" : "ok"}`}>
                            可用 {line.availableQty}
                            {shortageNum > 0 ? ` · 缺口 ${line.shortageQty}` : " · 现货充足"}
                          </span>
                        ) : line.stockQty !== undefined && line.stockQty !== null ? (
                          <span className="meta-tag">库存 {line.stockQty}</span>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                );
              })}
              {quote.lines.length === 0 && (
                <tr>
                  <td colSpan={6} style={{ textAlign: "center", color: "var(--text-muted)", padding: 18 }}>
                    当前试算工作稿暂无已匹配明细行。
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* 未匹配行提醒 */}
        {unmatched.length > 0 && (
          <div className="alert-box warn">
            <strong>以下 {unmatched.length} 行尚未匹配到标准商品（未自动建品或写入别名）：</strong>
            <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
              {unmatched.map((u, idx) => (
                <li key={u.rowId || idx}>
                  {u.lineNo ? `第 ${u.lineNo} 行：` : ""}
                  {u.rawText || u.productName}（{u.quantity} {u.uom}）
                  {u.warning ? ` — ${u.warning}` : ""}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* 说明备注 */}
        {quote.notes && quote.notes.length > 0 && (
          <div style={{ fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
            {quote.notes.map((n, i) => (
              <div key={i}>• {n}</div>
            ))}
          </div>
        )}

        {/* 引用来源与附件直达预览 */}
        {(sources.length > 0 || attachments.length > 0) && (
          <div className="agent-sub-box">
            <div className="agent-sub-box-title">依据来源与会话附件（点击单号离线预览）</div>
            <div className="tag-strip" style={{ marginTop: 4 }}>
              {sources.map((src, idx) =>
                src.docId ? (
                  <DocLink
                    key={`${src.docId}-${idx}`}
                    docId={src.docId}
                    docType={src.docType}
                    label={`${src.label}${src.location ? ` (${src.location})` : ""}`}
                    onPreview={onPreviewDoc}
                  />
                ) : (
                  <span key={`${src.label}-${idx}`} className="meta-tag">
                    {src.label}
                    {src.location ? ` · ${src.location}` : ""}
                  </span>
                ),
              )}
              {attachments.map((att) => (
                <span key={att.id} className="meta-tag brand">
                  📎 {att.filename}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
};
