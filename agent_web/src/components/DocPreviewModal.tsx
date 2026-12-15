import React, { useEffect, useState } from "react";
import { apiClient, resolveApiUrl } from "../api/client";
import { useSession } from "../state/session";
import type { DocLinkRef, DocumentFilePreviewData, DocumentFilesBundle } from "../types/api";

interface DocPreviewModalProps {
  target: DocLinkRef | null;
  onClose: () => void;
}

export const DocPreviewModal: React.FC<DocPreviewModalProps> = ({ target, onClose }) => {
  const { actor } = useSession();
  const [bundle, setBundle] = useState<DocumentFilesBundle | null>(null);
  const [activeKey, setActiveKey] = useState<string>("");
  const [previewData, setPreviewData] = useState<DocumentFilePreviewData | null>(null);
  const [sheetIdx, setSheetIdx] = useState(0);
  const [imgZoom, setImgZoom] = useState(1);
  const [imgRotate, setImgRotate] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!target) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [target, onClose]);

  useEffect(() => {
    if (!target) {
      setBundle(null);
      setPreviewData(null);
      setActiveKey("");
      setError("");
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError("");
    setBundle(null);
    setPreviewData(null);

    apiClient
      .listDocumentFiles(target.docType, target.docId, actor)
      .then((res) => {
        if (cancelled) return;
        setBundle(res);
        if (res.files.length > 0) {
          setActiveKey(res.files[0].fileKey);
        } else {
          setLoading(false);
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "加载单据文件失败");
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [target, actor]);

  useEffect(() => {
    if (!target || !bundle || !activeKey) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    setSheetIdx(0);
    setImgZoom(1);
    setImgRotate(0);

    apiClient
      .getDocumentFilePreview(bundle.docType, bundle.docId, activeKey, actor)
      .then((data) => {
        if (cancelled) return;
        setPreviewData(data);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "加载文件预览内容失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [target, bundle, activeKey, actor]);

  if (!target) return null;

  const activeFile = bundle?.files.find((f) => f.fileKey === activeKey) || null;
  const authQs = `operator=${encodeURIComponent(actor.operator)}&role=${encodeURIComponent(actor.role)}`;
  const streamSrc = activeFile
    ? resolveApiUrl(`${activeFile.streamUrl}${activeFile.streamUrl.includes("?") ? "&" : "?"}${authQs}`)
    : "";
  const downloadSrc = activeFile
    ? resolveApiUrl(`${activeFile.downloadUrl}${activeFile.downloadUrl.includes("?") ? "&" : "?"}${authQs}`)
    : "";

  const activeSheet = previewData?.sheets?.[sheetIdx] || previewData?.sheets?.[0];

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="preview-modal" onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="preview-modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h3 style={{ margin: 0, fontSize: 16 }}>
              {bundle ? bundle.title : `单据预览 · ${target.docId}`}
            </h3>
            {bundle?.partnerName && <span className="badge brand">{bundle.partnerName}</span>}
            {activeFile && (
              <span className="badge">
                {activeFile.filename} · {(activeFile.sizeBytes / 1024).toFixed(1)} KB
              </span>
            )}
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {activeFile && (
              <a className="btn" href={downloadSrc} download={activeFile.filename}>
                下载原文件
              </a>
            )}
            <button type="button" className="btn primary" onClick={onClose}>
              关闭窗口
            </button>
          </div>
        </div>

        {/* Multi-file switcher tabs */}
        {bundle && bundle.files.length > 0 && (
          <div className="preview-tabs">
            {bundle.files.map((f) => (
              <button
                key={f.fileKey}
                type="button"
                className={`btn ${activeKey === f.fileKey ? "primary" : ""}`}
                onClick={() => setActiveKey(f.fileKey)}
              >
                {f.label}
              </button>
            ))}
          </div>
        )}

        {/* Body */}
        <div className="preview-modal-body">
          {error && <div className="alert-box err">{error}</div>}
          {loading && !error && (
            <div style={{ padding: 40, textAlign: "center", color: "var(--text-muted)" }}>
              正在本地离线解析并渲染单据内容...
            </div>
          )}

          {!loading && !error && bundle && bundle.files.length === 0 && (
            <div style={{ padding: 40, textAlign: "center", color: "var(--text-muted)" }}>
              该单据暂无可在线预览的导出文件或附件。
            </div>
          )}

          {/* PDF inline preview */}
          {!loading && !error && previewData?.kind === "pdf" && streamSrc && (
            <iframe
              title={previewData.filename}
              src={streamSrc}
              style={{ width: "100%", height: "100%", minHeight: "64vh", border: "1px solid var(--border-subtle)", borderRadius: 8, background: "#fff" }}
            />
          )}

          {/* Excel / CSV multi-sheet preview */}
          {!loading && !error && previewData?.kind === "xlsx" && previewData.sheets && (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {previewData.sheets.length > 1 && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {previewData.sheets.map((sh, i) => (
                    <button
                      key={sh.name}
                      type="button"
                      className={`btn ${i === sheetIdx ? "primary" : ""}`}
                      onClick={() => setSheetIdx(i)}
                    >
                      工作表：{sh.name}
                    </button>
                  ))}
                </div>
              )}
              {activeSheet && (
                <div className="table-scroll" style={{ background: "#fff", maxHeight: "62vh", overflow: "auto" }}>
                  <table className="data-table excel-preview-table">
                    <tbody>
                      {activeSheet.rows.map((row, rIdx) => (
                        <tr key={rIdx} className={rIdx === 0 ? "excel-title-row" : ""}>
                          <td className="excel-row-no">{rIdx + 1}</td>
                          {row.map((cell, cIdx) => (
                            <td key={cIdx}>{cell}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {/* Word (.docx) structured offline preview */}
          {!loading && !error && previewData?.kind === "docx" && previewData.blocks && (
            <div className="docx-paper">
              {previewData.blocks.length === 0 ? (
                <div style={{ color: "var(--text-muted)" }}>Word 文档内容为空。</div>
              ) : (
                previewData.blocks.map((blk, idx) => {
                  if (blk.type === "heading") {
                    return (
                      <h3 key={idx} style={{ margin: "14px 0 8px", color: "var(--text-primary)" }}>
                        {blk.text}
                      </h3>
                    );
                  }
                  if (blk.type === "table" && blk.rows) {
                    return (
                      <div key={idx} className="table-scroll" style={{ margin: "12px 0" }}>
                        <table className="data-table">
                          <tbody>
                            {blk.rows.map((r, ri) => (
                              <tr key={ri} style={ri === 0 ? { background: "var(--bg-subtle)", fontWeight: 600 } : undefined}>
                                {r.map((cell, ci) => (
                                  <td key={ci}>{cell}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    );
                  }
                  return (
                    <p key={idx} style={{ margin: "6px 0", lineHeight: 1.7, fontSize: 13.5 }}>
                      {blk.text}
                    </p>
                  );
                })
              )}
            </div>
          )}

          {/* Image lightbox */}
          {!loading && !error && previewData?.kind === "image" && streamSrc && (
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 10 }}>
              <div style={{ display: "flex", gap: 8 }}>
                <button type="button" className="btn" onClick={() => setImgZoom((z) => Math.max(0.5, z - 0.25))}>
                  缩小
                </button>
                <span className="badge">{Math.round(imgZoom * 100)}%</span>
                <button type="button" className="btn" onClick={() => setImgZoom((z) => Math.min(2.5, z + 0.25))}>
                  放大
                </button>
                <button type="button" className="btn" onClick={() => setImgRotate((r) => (r + 90) % 360)}>
                  旋转 90°
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setImgZoom(1);
                    setImgRotate(0);
                  }}
                >
                  还原
                </button>
              </div>
              <div
                style={{
                  width: "100%",
                  maxHeight: "60vh",
                  overflow: "auto",
                  display: "flex",
                  justifyContent: "center",
                  padding: 16,
                  background: "#0f172a0a",
                  borderRadius: 8,
                }}
              >
                <img
                  src={streamSrc}
                  alt={previewData.filename}
                  style={{
                    maxWidth: "100%",
                    transform: `scale(${imgZoom}) rotate(${imgRotate}deg)`,
                    transformOrigin: "center center",
                    transition: "transform 0.15s ease",
                    borderRadius: 6,
                    boxShadow: "var(--shadow-md)",
                  }}
                />
              </div>
            </div>
          )}

          {/* Plain text preview */}
          {!loading && !error && previewData?.kind === "text" && (
            <pre
              style={{
                margin: 0,
                padding: 16,
                background: "#fff",
                border: "1px solid var(--border-subtle)",
                borderRadius: 8,
                fontSize: 13,
                lineHeight: 1.65,
                whiteSpace: "pre-wrap",
                maxHeight: "62vh",
                overflow: "auto",
              }}
            >
              {previewData.content || "（空文本）"}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
};
