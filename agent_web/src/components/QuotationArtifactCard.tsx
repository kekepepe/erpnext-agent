import React, { useState } from "react";
import type { ChatQuotationResult, QuotationRecordSummary } from "../types/api";
import { useSession } from "../state/session";

interface QuotationArtifactCardProps {
  activeResult: ChatQuotationResult | null;
  history: QuotationRecordSummary[];
  confirmBusy: boolean;
  confirmError: string;
  onSelectHistory: (item: QuotationRecordSummary) => void;
  onConfirmMode1: (quotationId: string, note: string) => Promise<void>;
}

export const QuotationArtifactCard: React.FC<QuotationArtifactCardProps> = ({
  activeResult,
  history,
  confirmBusy,
  confirmError,
  onSelectHistory,
  onConfirmMode1,
}) => {
  const { actor } = useSession();
  const [note, setNote] = useState("");

  if (!activeResult) {
    return (
      <section className="panel">
        <div className="panel-header">
          <h2>固定模板报价单工作区</h2>
          <span className="badge">待生成</span>
        </div>
        <div className="panel-body">
          <p style={{ color: "var(--text-secondary)", fontSize: 13.5, lineHeight: 1.7 }}>
            在左侧对话框输入或点击一条快捷询价样例，系统将自动完成：
            <br />
            1. 识别客户等级（如客户 A 二级档位）与商品明细；
            <br />
            2. 调用 L3 确定性取价引擎匹配档位价 / 客户专价（AI 不做算术）；
            <br />
            3. 生成 ERP 报价草稿与固定模板 `.xlsx` 报价单；
            <br />
            4. 走 <strong>模式 1（纯人工确认）</strong> 并强制校验「创建人 ≠ 审批人」。
          </p>
          {history.length > 0 && (
            <div style={{ marginTop: 18 }}>
              <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 8, color: "var(--text-secondary)" }}>
                最近生成的报价单
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {history.slice(0, 6).map((item) => (
                  <button
                    key={item.id}
                    className="btn"
                    style={{ justifyContent: "space-between" }}
                    onClick={() => onSelectHistory(item)}
                  >
                    <span>
                      {item.erpQuotationId} · {item.customerName}
                    </span>
                    <span className={`badge ${item.status === "confirmed" ? "ok" : "warn"}`}>
                      {item.status === "confirmed" ? "已确认" : "草稿"} · ¥{item.payload.grandTotal}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>
    );
  }

  const q = activeResult.quotation;
  const isConfirmed = q.status === "confirmed";

  return (
    <section className="panel">
      <div className="panel-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <h2>报价单 {q.id}</h2>
          <span className={`badge ${isConfirmed ? "ok" : "warn"}`}>
            {isConfirmed ? "已人工确认" : "草稿 · 待人工确认"}
          </span>
          <span className="badge">
            解析：{activeResult.parseMode === "llm_byok" ? "BYOK 模型" : "本地规则回退"}
          </span>
        </div>
        <a className="btn primary" href={activeResult.exportUrl} download={`${q.id}.xlsx`}>
          下载固定模板 .xlsx
        </a>
      </div>

      <div className="panel-body">
        <div className="meta-grid">
          <div className="meta-box">
            <div className="label">客户名称</div>
            <div className="value">{q.customerName}</div>
          </div>
          <div className="meta-box">
            <div className="label">命中价格档位</div>
            <div className="value">{q.priceList || "默认价目表"}</div>
          </div>
          <div className="meta-box">
            <div className="label">报价合计（{q.currency}）</div>
            <div className="value" style={{ color: "var(--brand)" }}>
              ¥ {q.grandTotal}
            </div>
          </div>
          <div className="meta-box">
            <div className="label">报价日期 / 有效期</div>
            <div className="value">
              {q.transactionDate} ~ {q.validTill || "-"}
            </div>
          </div>
          <div className="meta-box">
            <div className="label">制单人</div>
            <div className="value">{q.createdBy}</div>
          </div>
          <div className="meta-box">
            <div className="label">审批确认人</div>
            <div className="value">{q.confirmedBy || "待确认"}</div>
          </div>
        </div>

        <table className="data-table">
          <thead>
            <tr>
              <th>#</th>
              <th>商品（中英对照）</th>
              <th>规格型号</th>
              <th className="num">数量</th>
              <th className="num">单价</th>
              <th className="num">金额</th>
              <th>取价依据</th>
            </tr>
          </thead>
          <tbody>
            {q.lines.map((line) => (
              <tr key={`${line.productId}-${line.lineNo}`}>
                <td>{line.lineNo}</td>
                <td>
                  <div>{line.productName}</div>
                  {line.englishName && <div className="sub-en">{line.englishName}</div>}
                </td>
                <td>
                  {line.specification} / {line.model}
                </td>
                <td className="num">
                  {line.quantity} {line.uom}
                </td>
                <td className="num">¥{line.rate}</td>
                <td className="num">
                  <strong>¥{line.amount}</strong>
                </td>
                <td>
                  <span className="badge">{line.priceSource || "档位价"}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <div className={`approval-bar ${isConfirmed ? "confirmed" : ""}`}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <strong>审批方式：{activeResult.approvalModeLabel || "模式 1：纯人工确认"}</strong>
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              当前操作身份：{actor.label}
            </span>
          </div>

          {isConfirmed ? (
            <div style={{ fontSize: 13 }}>
              已由 <strong>{q.confirmedBy}</strong> 人工确认，固定模板 `.xlsx` 已更新签字人信息。
              {q.confirmNote ? `（备注：${q.confirmNote}）` : ""}
            </div>
          ) : (
            <>
              <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                安全护栏：制单人（{q.createdBy}）不可审批自己的单据。请在右上角切换为「销售经理」后点击确认。
              </div>
              {confirmError && <div className="alert-box err">{confirmError}</div>}
              <div className="composer-row">
                <input
                  className="composer-input"
                  placeholder="填写人工确认备注（可选，例如：核对客户A二档价与专价无误）"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
                <button
                  className="btn success"
                  disabled={confirmBusy}
                  onClick={() => void onConfirmMode1(q.id, note)}
                >
                  {confirmBusy ? "提交确认中..." : "人工确认报价单"}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  );
};
