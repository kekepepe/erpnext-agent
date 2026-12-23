import React from "react";
import type {
  AgentPendingConfirmation,
  AgentWorkingDraft,
  AgentWriteVerification,
  DocLinkRef,
} from "../../types/api";
import {
  formatConfirmationStatus,
  formatDraftDocType,
  formatFieldLabel,
  formatLocalDateTime,
  formatWorkingLineStatus,
} from "../../utils/zhLabels";
import { DocLink } from "../DocLink";

interface AgentDraftConfirmCardProps {
  draft?: AgentWorkingDraft | null;
  confirmation?: AgentPendingConfirmation | null;
  writeVerification?: AgentWriteVerification | null;
  compact?: boolean;
  decisionBusy?: boolean;
  verifyBusy?: boolean;
  decisionError?: string;
  decisionNotice?: string;
  onDecide?: (confirmationId: string, decision: "confirm" | "cancel") => void;
  onContinueEdit?: () => void;
  onVerifyBilingual?: (payload: { rowIds: string[]; bilingualConfirmed: boolean }) => void;
  onClose?: () => void;
  onPreviewDoc: (ref: DocLinkRef) => void;
}

function formatAnyValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "空";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export const AgentDraftConfirmCard: React.FC<AgentDraftConfirmCardProps> = ({
  draft,
  confirmation,
  writeVerification,
  compact = false,
  decisionBusy = false,
  verifyBusy = false,
  decisionError = "",
  decisionNotice = "",
  onDecide,
  onContinueEdit,
  onVerifyBilingual,
  onClose,
  onPreviewDoc,
}) => {
  // Strict honesty invariant (PRD 6.6 #4): NEVER show saved success without real verified read-back!
  const isVerifiedSaved = Boolean(
    writeVerification && writeVerification.verified === true && Boolean(writeVerification.docId?.trim()),
  );
  const isPendingVerification = Boolean(
    confirmation?.status === "pending_verification" ||
      (writeVerification && writeVerification.verified === false),
  );
  const isAwaitingConfirm = Boolean(confirmation && confirmation.status === "pending" && !isVerifiedSaved);
  const isInactiveConfirm = Boolean(
    confirmation && ["cancelled", "expired", "invalidated"].includes(confirmation.status),
  );

  const docType = confirmation?.docType || draft?.docType || writeVerification?.docType || "quotation";
  const docTypeLabel = formatDraftDocType(docType, confirmation?.docTypeLabel || draft?.docTypeLabel);
  const actionLabel =
    (confirmation?.action || draft?.action || "").includes("update") ? "更新业务草稿" : "新建业务草稿";

  const bilingual = draft?.bilingualReview || null;
  const bilingualBlocked = Boolean(bilingual && bilingual.required && !bilingual.verified);

  const screenshot = draft?.screenshotCheck || null;
  const screenshotBlocked = Boolean(screenshot && (!screenshot.mathBalanced || screenshot.duplicateBlocked));

  const validationIssues = draft?.validation?.issues || [];
  const validationWarnings = [
    ...(draft?.validation?.warnings || []),
    ...(confirmation?.warnings || []),
  ];
  const validationBlocked = Boolean(
    (draft?.validation && draft.validation.valid === false) ||
      validationIssues.length > 0 ||
      confirmation?.validationPassed === false,
  );

  const confirmDisabled = decisionBusy || bilingualBlocked || screenshotBlocked || validationBlocked;
  const differences = confirmation?.differences || draft?.differences || [];
  const lines = confirmation?.lines || draft?.lines || [];
  const partnerName = confirmation?.partnerName || draft?.partnerName || "待确认往来单位";
  const currency = confirmation?.currency || draft?.currency || "CNY";
  const grandTotal = writeVerification?.grandTotal || confirmation?.grandTotal || draft?.grandTotal;

  return (
    <section
      className={`panel agent-draft-canvas ${compact ? "compact" : ""} ${
        isVerifiedSaved
          ? "state-verified"
          : isPendingVerification
            ? "state-unverified"
            : isAwaitingConfirm
              ? "state-pending"
              : ""
      }`}
    >
      <div className="panel-header agent-draft-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {isVerifiedSaved ? (
            <span className="badge ok" style={{ fontWeight: 700 }}>
              已保存草稿 · 已通过 ERP 原生回读核验
            </span>
          ) : isPendingVerification ? (
            <span className="badge danger" style={{ fontWeight: 700 }}>
              写入结果待核实（禁止自动重试）
            </span>
          ) : isAwaitingConfirm ? (
            <>
              <span className="badge warn" style={{ fontWeight: 700 }}>
                等待你确认保存草稿
              </span>
              <span className="meta-tag warn">临时草稿 · 未写入 ERP</span>
            </>
          ) : isInactiveConfirm ? (
            <span className="badge">{formatConfirmationStatus(confirmation?.status)}</span>
          ) : (
            <span className="badge warn" style={{ fontWeight: 700 }}>
              临时草稿 · 未写入 ERP
            </span>
          )}
          <h2>
            {actionLabel} · {docTypeLabel}
          </h2>
        </div>
        {onClose && (
          <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: 12 }} onClick={onClose}>
            收起画布
          </button>
        )}
      </div>

      <div className="panel-body" style={{ display: "grid", gap: 12, alignContent: "start" }}>
        {/* 1. 回读核验成功回执 */}
        {isVerifiedSaved && writeVerification && (
          <div className="agent-verified-card">
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span className="badge ok">ERP 原生回读一致</span>
              <DocLink
                docId={writeVerification.docId}
                docType={writeVerification.docType}
                onPreview={onPreviewDoc}
              />
              {writeVerification.version !== undefined && (
                <span className="meta-tag">版本 v{writeVerification.version}</span>
              )}
              {writeVerification.lineCount !== undefined && (
                <span className="meta-tag">{writeVerification.lineCount} 行明细</span>
              )}
            </div>
            <div style={{ fontSize: 12.6, color: "var(--text-primary)", marginTop: 6 }}>
              {writeVerification.summary}
            </div>
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
              当前单据处于 ERP 草稿态（未正式提交、未扣减库存、未财务过账）。正式审批与提交请在原 ERP 业务入口办理。
            </div>
          </div>
        )}

        {/* 2. 写入待核实红警 */}
        {isPendingVerification && (
          <div className="alert-box err">
            <strong>写入结果待核实（请先查原单，禁止自动重试）：</strong>
            <div style={{ marginTop: 4 }}>
              {writeVerification?.summary ||
                "本次写入请求未收到完整的 ERP 原生回读确认，系统已拦截自动重试以防重复建单。请先到 ERP 列表核对单据后再决定下一步。"}
            </div>
          </div>
        )}

        {/* 3. 旧确认已失效/已取消/已过期 */}
        {isInactiveConfirm && confirmation && (
          <div className="alert-box warn">
            <strong>{formatConfirmationStatus(confirmation.status)}：</strong>
            {confirmation.status === "invalidated"
              ? "你在对话中修改了单据内容，此旧确认已自动失效，零业务写入。如需保存请核对最新草稿后重新确认。"
              : confirmation.status === "cancelled"
                ? "你已取消本次保存操作，ERP 零写入，草稿仍保留在当前会话内供继续修改。"
                : "本次确认已超过有效期，未执行任何写入，请重新发起确认。"}
          </div>
        )}

        {/* 4. 拟执行目标与影响摘要 */}
        <div className="meta-grid" style={{ marginBottom: 0 }}>
          <div className="meta-box">
            <div className="label">往来单位</div>
            <div className="value">{partnerName}</div>
            {(confirmation?.targetDocId || draft?.targetDocId) && (
              <div className="sub-en">目标单号：{confirmation?.targetDocId || draft?.targetDocId}</div>
            )}
          </div>
          <div className="meta-box">
            <div className="label">草稿版本</div>
            <div className="value">
              v{confirmation?.draftVersion ?? draft?.version ?? 1}
              {confirmation?.targetVersion != null && confirmation?.targetVersion !== ""
                ? `（原单 v${confirmation.targetVersion}）`
                : ""}
            </div>
            {confirmation?.expiresAt && isAwaitingConfirm && (
              <div className="sub-en">有效期至：{formatLocalDateTime(confirmation.expiresAt)}</div>
            )}
          </div>
          <div className="meta-box">
            <div className="label">草稿合计</div>
            <div className="value" style={{ color: "var(--brand)" }}>
              {grandTotal ? `${currency === "USD" ? "$" : "¥"}${grandTotal}` : "待核算"}
            </div>
            <div className="sub-en">仅保存草稿（docstatus=0）</div>
          </div>
        </div>

        {(confirmation?.summary || confirmation?.impactSummary) && (
          <div className="agent-sub-box">
            <div className="agent-sub-box-title">拟执行动作与业务影响</div>
            {confirmation.summary && <div style={{ fontSize: 12.6 }}>{confirmation.summary}</div>}
            {confirmation.impactSummary && (
              <div style={{ fontSize: 12.2, color: "var(--text-secondary)" }}>
                影响范围：{confirmation.impactSummary}
              </div>
            )}
          </div>
        )}

        {/* 5. DEC-019 英文原单人工核对区 */}
        {bilingual && bilingual.required && (
          <div className={`agent-bilingual-box ${bilingual.verified ? "verified" : ""}`}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
              <div>
                <strong>英文原单标准中文品名核对（DEC-019）</strong>
                <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                  {bilingual.verified
                    ? "已完成人工核对确认，允许进入草稿保存确认流程。"
                    : "英文来单必须经人工核对标准中文品名后，才可生成中英对照单并保存草稿。"}
                </div>
              </div>
              {bilingual.verified ? (
                <span className="badge ok">已人工核对通过</span>
              ) : (
                <button
                  type="button"
                  className="btn primary"
                  disabled={verifyBusy || !onVerifyBilingual}
                  onClick={() =>
                    onVerifyBilingual?.({
                      rowIds: bilingual.rows.map((r) => r.rowId),
                      bilingualConfirmed: true,
                    })
                  }
                >
                  {verifyBusy ? "正在记录核对..." : "确认中英匹配无误"}
                </button>
              )}
            </div>
            {bilingual.rows.length > 0 && (
              <div className="table-scroll" style={{ marginTop: 8 }}>
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>英文原文</th>
                      <th>标准中文品名 / SKU</th>
                      <th>英文标准品名</th>
                      <th className="num">数量/单位</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bilingual.rows.map((r) => (
                      <tr key={r.rowId}>
                        <td>{r.rawText}</td>
                        <td>
                          <strong>{r.productName || "待匹配"}</strong>
                          {r.productId && <div className="sub-en">{r.productId}</div>}
                        </td>
                        <td>{r.englishName || "—"}</td>
                        <td className="num">
                          {r.quantity || "—"} {r.uom || ""}
                        </td>
                        <td>
                          <span className={`meta-tag ${r.status === "matched" ? "ok" : "warn"}`}>
                            {formatWorkingLineStatus(r.status)}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* 6. 采购截图平账与防重核验区 */}
        {screenshot && (
          <div className={`agent-screenshot-box ${screenshotBlocked ? "blocked" : "ok"}`}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
              <strong>
                采购截图核验 · {screenshot.platform}
                {screenshot.shopName ? `（${screenshot.shopName}）` : ""}
              </strong>
              <span className={`badge ${screenshotBlocked ? "danger" : "ok"}`}>
                {screenshot.duplicateBlocked
                  ? "平台单号重复拦截"
                  : !screenshot.mathBalanced
                    ? `平账不齐（差额 ¥${screenshot.mathDiff}）`
                    : "算术平账通过 · 防重通过"}
              </span>
            </div>
            <div className="agent-result-meta-strip" style={{ marginTop: 8 }}>
              <span>平台单号：{screenshot.externalOrderNo || "未识别"}</span>
              <span>货款：¥{screenshot.subtotalAmount}</span>
              <span>运费：¥{screenshot.freightAmount}</span>
              <span>优惠：-¥{screenshot.discountAmount}</span>
              <span>
                <strong>实付：¥{screenshot.paidAmount}</strong>
              </span>
            </div>
            {screenshotBlocked && (
              <div style={{ fontSize: 12.3, color: "var(--danger)", marginTop: 6, fontWeight: 600 }}>
                {screenshot.warning ||
                  (screenshot.duplicateBlocked
                    ? "该平台订单号已登记过采购草稿，系统已阻断重复落单。"
                    : `货款 + 运费 - 优惠 与实付存在差额 ¥${screenshot.mathDiff}，请核对修正后再确认保存。`)}
              </div>
            )}
          </div>
        )}

        {/* 7. 阻断性校验问题与告警 */}
        {validationIssues.length > 0 && (
          <div className="alert-box err">
            <strong>以下校验阻断未通过（已禁止保存草稿）：</strong>
            <ul style={{ margin: "5px 0 0", paddingLeft: 18 }}>
              {validationIssues.map((iss, idx) => (
                <li key={idx}>{iss}</li>
              ))}
            </ul>
          </div>
        )}
        {validationWarnings.length > 0 && (
          <div className="alert-box warn">
            <strong>风险提示：</strong>
            <ul style={{ margin: "5px 0 0", paddingLeft: 18 }}>
              {validationWarnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        {/* 8. 字段前后差异表 */}
        {differences.length > 0 && (
          <div className="diff-box" style={{ marginTop: 0 }}>
            <strong>拟写入字段变更差异：</strong>
            <ul>
              {differences.map((d, idx) => (
                <li key={`${d.rowId || idx}-${d.field}`}>
                  {d.lineNo ? `第 ${d.lineNo} 行 · ` : ""}
                  <strong>{d.label || formatFieldLabel(d.field)}：</strong>
                  <span style={{ textDecoration: "line-through", color: "var(--text-muted)" }}>
                    {formatAnyValue(d.before)}
                  </span>
                  {" → "}
                  <strong style={{ color: "var(--brand)" }}>{formatAnyValue(d.after)}</strong>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* 9. 草稿明细行预览 */}
        {lines.length > 0 && (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>商品</th>
                  <th className="num">数量 / 单位</th>
                  <th className="num">单价</th>
                  <th className="num">小计</th>
                </tr>
              </thead>
              <tbody>
                {lines.map((line, idx) => (
                  <tr key={String(line.rowId || line.productId || idx)}>
                    <td>{String(line.lineNo ?? idx + 1)}</td>
                    <td>
                      <strong>{String(line.productName || line.label || line.productId || "待确认商品")}</strong>
                      {Boolean(line.englishName) && <div className="sub-en">{String(line.englishName)}</div>}
                      {Boolean(line.productId) && <div className="sub-en">{String(line.productId)}</div>}
                    </td>
                    <td className="num">
                      {String(line.quantity ?? "—")} {String(line.uom ?? "")}
                    </td>
                    <td className="num">{line.rate !== undefined ? `${currency === "USD" ? "$" : "¥"}${line.rate}` : "—"}</td>
                    <td className="num" style={{ fontWeight: 600 }}>
                      {line.amount !== undefined ? `${currency === "USD" ? "$" : "¥"}${line.amount}` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* 10. 确认决策操作栏（窄屏与主窗口均清晰可点） */}
        {isAwaitingConfirm && confirmation && (
          <div className="agent-confirm-gate">
            <div style={{ fontSize: 12.2, color: "#92400e", lineHeight: 1.55 }}>
              请核对上述明细与变更差异。本次确认仅针对当前版本（v{confirmation.draftVersion}）的单一保存动作，不连带批准后续操作或正式提交；模型回复文字或附件中的“同意”不会自动触发确认。
            </div>
            <div className="agent-confirm-actions">
              <button
                type="button"
                className="btn primary"
                disabled={confirmDisabled || !onDecide}
                onClick={() => onDecide?.(confirmation.confirmationId, "confirm")}
              >
                {decisionBusy ? "正在保存并回读核验..." : "确认保存草稿"}
              </button>
              {onContinueEdit && (
                <button
                  type="button"
                  className="btn"
                  disabled={decisionBusy}
                  onClick={onContinueEdit}
                >
                  继续修改
                </button>
              )}
              <button
                type="button"
                className="btn danger"
                disabled={decisionBusy || !onDecide}
                onClick={() => onDecide?.(confirmation.confirmationId, "cancel")}
              >
                取消
              </button>
            </div>
            {confirmDisabled && !decisionBusy && (
              <div style={{ fontSize: 12, color: "var(--danger)" }}>
                {bilingualBlocked
                  ? "请先点击上方「确认中英匹配无误」后再保存草稿。"
                  : screenshotBlocked
                    ? "采购截图未通过平账或防重校验，无法确认保存。"
                    : "存在阻断性校验错误，请继续修改后再保存。"}
              </div>
            )}
          </div>
        )}

        {decisionNotice && <div className="alert-box ok">{decisionNotice}</div>}
        {decisionError && <div className="alert-box err">{decisionError}</div>}
      </div>
    </section>
  );
};
