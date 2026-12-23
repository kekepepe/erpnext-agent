import React, { useMemo, useState } from "react";
import { apiClient } from "../../api/client";
import { useSession } from "../../state/session";
import type {
  AgentExportArtifact,
  AgentResultColumn,
  AgentSourceRef,
  AgentStructuredResult,
  DocLinkRef,
} from "../../types/api";
import {
  formatAgentToolStatus,
  formatDataSourceBadge,
  formatDocstatusBasis,
  formatDocTypeLabel,
  formatReportNameLabel,
  formatResultKind,
  formatResultMetricLabel,
  formatResultMetricValue,
  formatWorkingLineStatus,
} from "../../utils/zhLabels";
import { DocLink, RichTextWithDocLinks } from "../DocLink";

type StructuredResultWithBasis = AgentStructuredResult & {
  docstatusBasis?: string;
  docstatus_basis?: string;
};

interface AgentResultTableCardProps {
  result: AgentStructuredResult;
  exports?: AgentExportArtifact[];
  sources?: AgentSourceRef[];
  compact?: boolean;
  onClose?: () => void;
  onPreviewDoc: (ref: DocLinkRef) => void;
}

const DOC_ID_RE = /^(?:SAL-QTN|SAL-ORD|PUR-ORD|TB|SHP|CU)-[A-Za-z0-9-]+$/i;
const DOC_ID_EMBED_RE = /(?:SAL-QTN|SAL-ORD|PUR-ORD|TB|SHP|CU)-[A-Za-z0-9-]+/i;
const NUMERIC_STOCK_KEYS = new Set([
  "stockQty",
  "availableQty",
  "reservedQty",
  "inTransitQty",
  "shortageQty",
  "backorderQty",
  "demandQty",
  "orderedQty",
  "shippedQty",
  "fulfillableQty",
]);

function isShortageCol(key: string): boolean {
  return key.toLowerCase().includes("shortage");
}

function renderStatusPill(raw: unknown): React.ReactNode {
  const s = String(raw || "").trim().toLowerCase();
  if (!s) return "—";
  if (s === "ok" || s === "fulfillable" || s === "matched" || s === "sufficient" || s === "complete") {
    return <span className="meta-tag ok">{s === "fulfillable" || s === "sufficient" ? "可补齐" : formatWorkingLineStatus(s)}</span>;
  }
  if (s === "submitted" || s === "1") {
    return <span className="meta-tag ok">已提交</span>;
  }
  if (s === "completed") {
    return <span className="meta-tag ok">已完成</span>;
  }
  if (s === "closed") {
    return <span className="meta-tag ok">已结案</span>;
  }
  if (s === "paid") {
    return <span className="meta-tag ok">已收付</span>;
  }
  if (s === "draft" || s === "0") {
    return <span className="meta-tag warn">草稿</span>;
  }
  if (s === "open") {
    return <span className="meta-tag warn">进行中</span>;
  }
  if (s === "unpaid") {
    return <span className="meta-tag warn">未结清</span>;
  }
  if (s === "to deliver and bill") {
    return <span className="meta-tag warn">待发货且待开票</span>;
  }
  if (s === "to deliver") {
    return <span className="meta-tag warn">待发货</span>;
  }
  if (s === "to bill") {
    return <span className="meta-tag warn">待开票</span>;
  }
  if (s === "to receive and bill") {
    return <span className="meta-tag warn">待入库且待开票</span>;
  }
  if (s === "to receive") {
    return <span className="meta-tag warn">待入库</span>;
  }
  if (s === "cancelled" || s === "2") {
    return <span className="meta-tag danger">已撤销</span>;
  }
  if (s === "overdue") {
    return <span className="meta-tag danger">已逾期</span>;
  }
  if (s === "return" || s === "return issued") {
    return <span className="meta-tag danger">退货单</span>;
  }
  if (s === "shortage" || s === "insufficient") {
    return <span className="meta-tag danger">存在缺口</span>;
  }
  if (s === "unavailable" || s === "denied" || s === "forbidden" || s === "failed" || s === "error") {
    return <span className="meta-tag danger">{formatAgentToolStatus(s)}</span>;
  }
  if (s === "pending" || s === "partial" || s === "ambiguous" || s === "unknown") {
    return (
      <span className="meta-tag warn">
        {s === "unknown" ? "未知" : s === "partial" ? "部分完成" : formatWorkingLineStatus(s)}
      </span>
    );
  }
  return <span className="meta-tag">{/[\u4e00-\u9fff]/.test(String(raw)) ? String(raw) : "状态已记录"}</span>;
}

function renderCellContent(
  col: AgentResultColumn,
  value: unknown,
  onPreviewDoc: (ref: DocLinkRef) => void,
): React.ReactNode {
  // Explicitly mark null/undefined numeric/stock fields as "未知" — NEVER substitute 0!
  if (value === null || value === undefined || value === "") {
    if (col.kind === "number" || col.kind === "money" || NUMERIC_STOCK_KEYS.has(col.key)) {
      return <span className="meta-tag warn">未知</span>;
    }
    return <span style={{ color: "var(--text-muted)" }}>—</span>;
  }

  if (col.key === "docstatus") {
    return renderStatusPill(value);
  }

  if (col.key === "docstatusBasis" || col.key === "docstatus_basis") {
    return formatDocstatusBasis(value);
  }

  if (col.key === "isReturn" || col.key === "is_return") {
    const isRet = value === true || value === 1 || String(value).toLowerCase() === "true" || String(value) === "1";
    return isRet ? <span className="meta-tag warn">退货</span> : "正常";
  }

  if (col.key === "doctype" && typeof value === "string") {
    return formatDocTypeLabel(value);
  }

  if ((col.key === "reportName" || col.key === "report_name") && typeof value === "string") {
    return formatReportNameLabel(value);
  }

  if (col.kind === "status" || col.kind === "badge") {
    return renderStatusPill(value);
  }

  if (typeof value === "boolean") {
    return value ? "是" : "否";
  }

  if (typeof value === "string") {
    const trimmed = value.trim();
    if (col.kind === "doc_link" || DOC_ID_RE.test(trimmed)) {
      return <DocLink docId={trimmed.toUpperCase()} onPreview={onPreviewDoc} />;
    }
    if (DOC_ID_EMBED_RE.test(trimmed)) {
      return <RichTextWithDocLinks text={trimmed} onPreview={onPreviewDoc} />;
    }
    if (trimmed.toLowerCase() === "unknown" || trimmed.toLowerCase() === "unavailable") {
      return <span className="meta-tag warn">{trimmed.toLowerCase() === "unknown" ? "未知" : "服务不可用"}</span>;
    }
  }

  if (isShortageCol(col.key)) {
    const num = Number(value);
    if (Number.isFinite(num) && num > 0) {
      return <span className="agent-shortage-val">{String(value)}</span>;
    }
    if (Number.isFinite(num) && num === 0) {
      return <span className="meta-tag ok">0（可补齐）</span>;
    }
  }

  if (col.kind === "money") {
    return <span style={{ fontFamily: "var(--font-mono)", fontWeight: 600 }}>{String(value)}</span>;
  }

  if (typeof value === "object") {
    return Array.isArray(value) ? value.map(String).join("、") : JSON.stringify(value);
  }

  return String(value);
}

export const AgentResultTableCard: React.FC<AgentResultTableCardProps> = ({
  result,
  exports: extraExports = [],
  sources = [],
  compact = false,
  onClose,
  onPreviewDoc,
}) => {
  const { actor } = useSession();
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadMsg, setDownloadMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const extResult = result as StructuredResultWithBasis;
  const sourceBadge = formatDataSourceBadge(result.source, result.sourceLabel);
  const resultKindLabel = formatResultKind(result.kind);
  const rawDocstatusBasis =
    extResult.docstatusBasis ??
    extResult.docstatus_basis ??
    result.summary?.docstatusBasis ??
    result.summary?.docstatus_basis;
  const docstatusBasisLabel = formatDocstatusBasis(rawDocstatusBasis);
  const isPartialResult = result.complete === false || result.hasMore === true;
  const warnings = result.warnings || [];

  const mergedExports = useMemo(() => {
    const map = new Map<string, AgentExportArtifact>();
    for (const item of [...(result.exports || []), ...extraExports]) {
      if (!item?.downloadUrl) continue;
      map.set(item.exportId || item.downloadUrl, item);
    }
    return Array.from(map.values());
  }, [result.exports, extraExports]);

  const summaryEntries = useMemo(() => {
    if (!result.summary || typeof result.summary !== "object") return [];
    return Object.entries(result.summary).filter(([k, v]) => {
      if (v === null || v === undefined || v === "" || typeof v === "object") return false;
      if ((k === "docstatusBasis" || k === "docstatus_basis") && docstatusBasisLabel) return false;
      return true;
    });
  }, [result.summary, docstatusBasisLabel]);

  const handleDownload = async (artifact: AgentExportArtifact) => {
    setDownloadingId(artifact.exportId);
    setDownloadMsg(null);
    try {
      const res = await apiClient.downloadAgentExport(artifact.downloadUrl, artifact.filename, actor);
      setDownloadMsg({
        type: "ok",
        text: `已开始下载授权文件：${res.filename}（未对外发送）。`,
      });
    } catch (err) {
      setDownloadMsg({
        type: "err",
        text: err instanceof Error ? err.message : "下载导出文件失败，请确认当前账号导出权限。",
      });
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <section className={`panel agent-result-canvas ${compact ? "compact" : ""}`}>
      <div className="panel-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
          <span className={`badge ${sourceBadge.tone}`} style={{ fontWeight: 700 }}>
            {sourceBadge.label}
          </span>
          <span className="meta-tag">{resultKindLabel}</span>
          <h2 style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {result.title || resultKindLabel || "跨业务核对明细"}
          </h2>
        </div>
        {onClose && (
          <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={onClose}>
            收起画布
          </button>
        )}
      </div>

      <div className="panel-body" style={{ display: "grid", gap: 12, alignContent: "start" }}>
        {/* 覆盖范围、查询时点与分页完整度提示条 */}
        <div className="agent-result-meta-strip">
          <span>
            <strong>覆盖范围：</strong>
            {result.coverage || "当前账号授权范围内记录"}
          </span>
          {docstatusBasisLabel && (
            <span>
              <strong>单据状态口径：</strong>
              {docstatusBasisLabel}
            </span>
          )}
          {result.asOf && (
            <span>
              <strong>查询时点：</strong>
              {result.asOf}
            </span>
          )}
          <span>
            <strong>当前行数：</strong>
            {result.rows.length} 行
            {typeof result.total === "number" && result.total > result.rows.length
              ? `（共 ${result.total} 行，第 ${result.page || 1} 页）`
              : ""}
          </span>
        </div>

        {isPartialResult && (
          <div className="alert-box warn">
            <strong>分页 / 部分结果提示：</strong>
            当前为分页或部分数据（非全量记录），请按筛选条件缩小范围或翻页核对后再做汇总决策。
          </div>
        )}

        {/* 缺失/降级告警栏 */}
        {warnings.length > 0 && (
          <div className="alert-box warn">
            <strong>数据完整性提示（已如实标注缺失项，未用零值替代）：</strong>
            <ul style={{ margin: "6px 0 0", paddingLeft: 18, lineHeight: 1.55 }}>
              {warnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        {/* 统计摘要 KPI 卡 */}
        {summaryEntries.length > 0 && (
          <div className="agent-result-summary-grid">
            {summaryEntries.map(([k, v]) => (
              <div key={k} className="meta-box">
                <div className="label">{formatResultMetricLabel(k)}</div>
                <div className="value">{formatResultMetricValue(k, v)}</div>
              </div>
            ))}
          </div>
        )}

        {/* 受限导出下载栏 */}
        {mergedExports.length > 0 && (
          <div className="agent-export-bar">
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {mergedExports.map((art) => {
                const isPdf = (art.format || "").toLowerCase() === "pdf";
                const busy = downloadingId === art.exportId;
                return (
                  <button
                    key={art.exportId}
                    type="button"
                    className="btn primary"
                    disabled={busy}
                    onClick={() => void handleDownload(art)}
                  >
                    {busy
                      ? "正在校验权限并下载..."
                      : isPdf
                        ? `下载 PDF（${art.filename}）`
                        : `下载 Excel（${art.filename}）`}
                  </button>
                );
              })}
              <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                文件仅限本人授权下载，未对外发送
              </span>
            </div>
            {downloadMsg && (
              <div className={`alert-box ${downloadMsg.type}`} style={{ marginTop: 8 }}>
                {downloadMsg.text}
              </div>
            )}
          </div>
        )}

        {/* 跨业务明细数据表 */}
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                {result.columns.map((col) => (
                  <th
                    key={col.key}
                    className={col.align === "right" || col.kind === "number" || col.kind === "money" ? "num" : undefined}
                  >
                    {col.label || formatResultMetricLabel(col.key)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, rowIdx) => (
                <tr key={String(row.rowId || row.id || rowIdx)}>
                  {result.columns.map((col) => {
                    const isNum = col.align === "right" || col.kind === "number" || col.kind === "money";
                    return (
                      <td key={col.key} className={isNum ? "num" : undefined}>
                        {renderCellContent(col, row[col.key], onPreviewDoc)}
                      </td>
                    );
                  })}
                </tr>
              ))}
              {result.rows.length === 0 && (
                <tr>
                  <td
                    colSpan={Math.max(1, result.columns.length)}
                    style={{ textAlign: "center", color: "var(--text-muted)", padding: 20 }}
                  >
                    当前筛选范围内无匹配记录（已如实返回空结果）。
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* 关联单据来源 */}
        {sources.length > 0 && (
          <div className="agent-sub-box">
            <div className="agent-sub-box-title">关联原单与查询来源（点击单号离线预览）</div>
            <div className="tag-strip" style={{ marginTop: 4 }}>
              {sources.map((src, idx) =>
                src.docId ? (
                  <DocLink
                    key={`${src.docId}-${idx}`}
                    docId={src.docId}
                    docType={src.docType}
                    label={`${src.label}${src.asOf ? ` · ${src.asOf}` : ""}`}
                    onPreview={onPreviewDoc}
                  />
                ) : (
                  <span key={`${src.label}-${idx}`} className="meta-tag">
                    {src.label}
                    {src.asOf ? ` · ${src.asOf}` : ""}
                  </span>
                ),
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
};
