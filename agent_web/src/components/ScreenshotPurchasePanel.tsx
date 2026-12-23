import React, { useCallback, useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import { formatOperatorName, formatParseMode } from "../utils/zhLabels";
import type { ProductOption, ScreenshotPurchaseRecord, WakeupTodoRecord } from "../types/api";

const SAMPLE_TAOBAO_TEXT = `淘宝订单详情
店铺: 精工五金旗舰店
订单编号: 3988776655449901
包邮加厚铬钒钢棘轮梅花扳手14mm 18.00 x 70
运费: 10.00
优惠: 20.00
实付款: 1250.00`;

export const ScreenshotPurchasePanel: React.FC = () => {
  const { actor } = useSession();
  const [products, setProducts] = useState<ProductOption[]>([]);
  const [records, setRecords] = useState<ScreenshotPurchaseRecord[]>([]);
  const [wakeups, setWakeups] = useState<WakeupTodoRecord[]>([]);

  const [file, setFile] = useState<File | null>(null);
  const [fallbackText, setFallbackText] = useState("");
  const [targetMode, setTargetMode] = useState<"po_only" | "po_and_receipt">("po_and_receipt");
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [active, setActive] = useState<ScreenshotPurchaseRecord | null>(null);
  const [editShop, setEditShop] = useState("");
  const [editOrderNo, setEditOrderNo] = useState("");
  const [editFreight, setEditFreight] = useState("0.00");
  const [editDiscount, setEditDiscount] = useState("0.00");
  const [editPaid, setEditPaid] = useState("0.00");
  const [editLines, setEditLines] = useState<
    { rawTitle: string; productId: string; uom: string; quantity: string; unitPrice: string }[]
  >([]);
  const [dirty, setDirty] = useState(false);

  const [confirmNote, setConfirmNote] = useState("");
  const [reshipTracking, setReshipTracking] = useState("");
  const [busy, setBusy] = useState(false);
  const [errMsg, setErrMsg] = useState("");
  const [okMsg, setOkMsg] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [opts, recs, todos] = await Promise.all([
        apiClient.getOrderOptions("purchase_order", actor),
        apiClient.listScreenshotPurchases(actor),
        apiClient.listWakeupTodos(true, actor),
      ]);
      setProducts(opts.products);
      setRecords(recs);
      setWakeups(todos);
    } catch {
      // ignore while booting
    }
  }, [actor]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!active) return;
    setEditShop(active.shopName || "");
    setEditOrderNo(active.externalOrderNo || "");
    setEditFreight(active.freightAmount || "0.00");
    setEditDiscount(active.discountAmount || "0.00");
    setEditPaid(active.paidAmount || "0.00");
    setEditLines(
      active.lines.map((l) => ({
        rawTitle: l.rawTitle,
        productId: l.productId,
        uom: l.uom,
        quantity: l.quantity,
        unitPrice: l.unitPrice,
      })),
    );
    setDirty(false);
  }, [active]);

  const handleIngest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy || (!file && !fallbackText.trim())) return;
    setBusy(true);
    setErrMsg("");
    setOkMsg("");
    try {
      const created = await apiClient.ingestScreenshotPurchase(file, fallbackText, targetMode, actor);
      setActive(created);
      setFile(null);
      setFallbackText("");
      if (fileRef.current) fileRef.current.value = "";
      setOkMsg(
        `已完成截图识别（通道：${formatParseMode(created.parseTrack)}，平台单号：${created.externalOrderNo}）。` +
          (created.mathBalanced ? "算术平账核验通过。" : "检测到算术差额，已标红请人工核对！"),
      );
      await refresh();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "截图识别失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSave = async () => {
    if (!active) return;
    setBusy(true);
    setErrMsg("");
    try {
      const updated = await apiClient.updateScreenshotPurchase(
        active.id,
        {
          shopName: editShop,
          externalOrderNo: editOrderNo,
          freightAmount: editFreight,
          discountAmount: editDiscount,
          paidAmount: editPaid,
          lines: editLines,
        },
        actor,
      );
      setActive(updated);
      setOkMsg(updated.mathBalanced ? "修改已保存且算术已平账！" : updated.mathWarning);
      await refresh();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "保存修改失败");
    } finally {
      setBusy(false);
    }
  };

  const isDraft = active?.status === "draft";
  const isPending = active?.status === "pending_manager";
  const isDone = active?.status === "confirmed_received";

  return (
    <main className="workspace-split">
      {/* Left: Upload Taobao/1688 Screenshot + Wakeup Todos */}
      <section className="panel">
        <div className="panel-header">
          <h2>淘宝 / 1688 采购截图转入库</h2>
          <span className="badge ok">本地文字识别 + 大模型双轨</span>
        </div>

        <div className="panel-body" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {wakeups.length > 0 && (
            <div className="alert-box warn">
              <strong>🔔 到货自动唤醒欠货待补发（{wakeups.length} 项）：</strong>
              <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 8 }}>
                {wakeups.map((w) => (
                  <div key={w.id} style={{ background: "#fff", padding: 10, borderRadius: 8, border: "1px solid #fde68a" }}>
                    <div style={{ fontSize: 12.5, lineHeight: 1.5 }}>{w.message}</div>
                    <div className="composer-row" style={{ marginTop: 6 }}>
                      <input
                        className="inline-input"
                        placeholder="补发快递单号（可选，如 SF_RESHIP_01）"
                        value={reshipTracking}
                        onChange={(e) => setReshipTracking(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn success"
                        disabled={busy}
                        onClick={async () => {
                          setBusy(true);
                          setErrMsg("");
                          try {
                            await apiClient.reshipFromWakeupTodo(w.id, "顺丰速运", reshipTracking, actor);
                            setReshipTracking("");
                            setOkMsg(`已为 ${w.salesOrderId} 一键生成补发出库单与装箱单！`);
                            await refresh();
                          } catch (err) {
                            setErrMsg(err instanceof Error ? err.message : "一键补发失败");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        一键生成补发单
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="agent-workbench-hint">
            提示：采购截图的算术平账与平台单号防重校验也可直接在「AI 对话中枢」上传核对，核验无误并人工确认后方落盘草稿。
          </div>
          <form onSubmit={handleIngest} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="field">
              <label>处理目标</label>
              <select value={targetMode} onChange={(e) => setTargetMode(e.target.value as "po_only" | "po_and_receipt")}>
                <option value="po_and_receipt">货已到：生成采购单 + 直接入库（自动唤醒欠货池）</option>
                <option value="po_only">已下单未到货：仅生成采购单草稿</option>
              </select>
            </div>

            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <input
                ref={fileRef}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                style={{ display: "none" }}
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
              <button type="button" className="btn primary" onClick={() => fileRef.current?.click()}>
                上传淘宝 / 1688 截图 (.png/.jpg)
              </button>
              {file && (
                <>
                  <span className="badge brand">{file.name}</span>
                  <button type="button" className="btn danger" onClick={() => setFile(null)}>
                    清除
                  </button>
                </>
              )}
              <button type="button" className="chip-btn" onClick={() => setFallbackText(SAMPLE_TAOBAO_TEXT)}>
                填入淘宝订单样例文本
              </button>
            </div>

            <textarea
              className="composer-input"
              rows={4}
              placeholder="可选：若暂未截屏，也可直接粘贴淘宝/1688 订单文字进行联调演练..."
              value={fallbackText}
              onChange={(e) => setFallbackText(e.target.value)}
            />

            <button type="submit" className="btn primary" disabled={busy || (!file && !fallbackText.trim())}>
              {busy ? "正在 OCR 识别、防重与算术平账核验..." : "解析截图并生成采购/入库草稿"}
            </button>
          </form>

          {errMsg && <div className="alert-box err">{errMsg}</div>}
          {okMsg && <div className="alert-box ok">{okMsg}</div>}

          <div>
            <strong style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>最近截图采购记录（{records.length}）</strong>
            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}>
              {records.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  className="btn"
                  style={{ justifyContent: "space-between" }}
                  onClick={() => {
                    setErrMsg("");
                    setOkMsg("");
                    setActive(r);
                  }}
                >
                  <span>
                    [{r.platform}] {r.externalOrderNo} · {r.shopName || "零星店铺"}
                  </span>
                  <span className={`badge ${r.status === "confirmed_received" ? "ok" : r.mathBalanced ? "warn" : "danger"}`}>
                    {r.status} · ¥{r.paidAmount}
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Right: Structured Verification, Math Balance Check, Original Image & Approval */}
      <section className="panel">
        <div className="panel-header">
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <h2>{active ? `电商采购单 ${active.id}` : "截图核对与入库工作区"}</h2>
            {active && (
              <span className={`badge ${active.mathBalanced ? "ok" : "danger"}`}>
                {active.mathBalanced ? "算术已平账" : `差额 ¥${active.mathDiff}`}
              </span>
            )}
          </div>
          {active?.imageUrl && (
            <a className="btn" href={active.imageUrl} target="_blank" rel="noreferrer">
              查看原图凭证
            </a>
          )}
        </div>

        <div className="panel-body">
          {!active ? (
            <p style={{ fontSize: 13.5, color: "var(--text-secondary)", lineHeight: 1.75 }}>
              发一张淘宝 / 1688 / 京东 / 拼多多采购截图，系统自动完成：
              <br />
              1. <strong>本地文字识别版面提取 + 自有大模型/规则抽取</strong>（不依赖付费视觉接口）；
              <br />
              2. <strong>平台订单号全局防重</strong>（重复上传同一订单直接 409 拦截）；
              <br />
              3. <strong>算术平账自检</strong>（明细小计 + 运费 − 优惠 == 实付款，不平标红阻断入库）；
              <br />
              4. 统一归入「淘宝/1688 零星采购总户」并备注店铺名、永久挂接原图；
              <br />
              5. 审批入库后<strong>自动扫描欠货补发池并唤醒补发待办</strong>！
            </p>
          ) : (
            <>
              {!active.mathBalanced && (
                <div className="alert-box err" style={{ marginBottom: 12 }}>
                  <strong>算术核验未通过：</strong>
                  {active.mathWarning}
                </div>
              )}

              {active.wokenBackorders && active.wokenBackorders.length > 0 && (
                <div className="alert-box ok" style={{ marginBottom: 12 }}>
                  <strong>入库已自动唤醒 {active.wokenBackorders.length} 笔欠货销售单：</strong>
                  {active.wokenBackorders.map((w) => (
                    <div key={w.id} style={{ marginTop: 4 }}>
                      • {w.message}
                    </div>
                  ))}
                </div>
              )}

              <div className="meta-grid">
                <div className="meta-box">
                  <div className="label">平台订单号（防重键）</div>
                  {isDraft ? (
                    <input
                      className="inline-input"
                      value={editOrderNo}
                      onChange={(e) => {
                        setEditOrderNo(e.target.value);
                        setDirty(true);
                      }}
                    />
                  ) : (
                    <div className="value">{active.externalOrderNo}</div>
                  )}
                </div>
                <div className="meta-box">
                  <div className="label">实际店铺名（归入 {active.supplierId}）</div>
                  {isDraft ? (
                    <input
                      className="inline-input"
                      value={editShop}
                      onChange={(e) => {
                        setEditShop(e.target.value);
                        setDirty(true);
                      }}
                    />
                  ) : (
                    <div className="value">{active.shopName || "-"}</div>
                  )}
                </div>
                <div className="meta-box">
                  <div className="label">关联单据（PO / 入库单）</div>
                  <div className="value" style={{ fontSize: 12 }}>
                    {active.linkedPoId || "待确认"} / {active.receiptId || "-"}
                  </div>
                </div>
                <div className="meta-box">
                  <div className="label">运费 (¥)</div>
                  {isDraft ? (
                    <input
                      className="inline-input num"
                      value={editFreight}
                      onChange={(e) => {
                        setEditFreight(e.target.value);
                        setDirty(true);
                      }}
                    />
                  ) : (
                    <div className="value">¥{active.freightAmount}</div>
                  )}
                </div>
                <div className="meta-box">
                  <div className="label">满减/优惠 (¥)</div>
                  {isDraft ? (
                    <input
                      className="inline-input num"
                      value={editDiscount}
                      onChange={(e) => {
                        setEditDiscount(e.target.value);
                        setDirty(true);
                      }}
                    />
                  ) : (
                    <div className="value">- ¥{active.discountAmount}</div>
                  )}
                </div>
                <div className="meta-box">
                  <div className="label">实付款 (¥)</div>
                  {isDraft ? (
                    <input
                      className="inline-input num"
                      value={editPaid}
                      onChange={(e) => {
                        setEditPaid(e.target.value);
                        setDirty(true);
                      }}
                    />
                  ) : (
                    <div className="value" style={{ color: "var(--brand)" }}>
                      ¥{active.paidAmount}
                    </div>
                  )}
                </div>
              </div>

              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <strong style={{ fontSize: 13 }}>商品明细匹配（明细小计 ¥{active.subtotalAmount}）</strong>
                {isDraft && (
                  <button type="button" className="btn primary" disabled={busy || !dirty} onClick={() => void handleSave()}>
                    保存修改并重验平账
                  </button>
                )}
              </div>

              <table className="data-table">
                <thead>
                  <tr>
                    <th>电商原始标题</th>
                    <th>匹配库存标准 SKU</th>
                    <th className="num">数量</th>
                    <th className="num">单价 (¥)</th>
                  </tr>
                </thead>
                <tbody>
                  {editLines.map((ln, idx) => (
                    <tr key={idx}>
                      <td style={{ fontSize: 12 }}>{ln.rawTitle}</td>
                      <td>
                        {isDraft ? (
                          <select
                            className="inline-input"
                            value={ln.productId}
                            onChange={(e) => {
                              setEditLines((prev) => prev.map((x, i) => (i === idx ? { ...x, productId: e.target.value } : x)));
                              setDirty(true);
                            }}
                          >
                            <option value="">-- 请选择标准 SKU --</option>
                            {products.map((p) => (
                              <option key={p.id} value={p.id}>
                                {p.label} ({p.id})
                              </option>
                            ))}
                          </select>
                        ) : (
                          ln.productId
                        )}
                      </td>
                      <td className="num">
                        {isDraft ? (
                          <input
                            className="inline-input num"
                            style={{ width: 70 }}
                            value={ln.quantity}
                            onChange={(e) => {
                              setEditLines((prev) => prev.map((x, i) => (i === idx ? { ...x, quantity: e.target.value } : x)));
                              setDirty(true);
                            }}
                          />
                        ) : (
                          ln.quantity
                        )}
                      </td>
                      <td className="num">
                        {isDraft ? (
                          <input
                            className="inline-input num"
                            style={{ width: 80 }}
                            value={ln.unitPrice}
                            onChange={(e) => {
                              setEditLines((prev) => prev.map((x, i) => (i === idx ? { ...x, unitPrice: e.target.value } : x)));
                              setDirty(true);
                            }}
                          />
                        ) : (
                          `¥${ln.unitPrice}`
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className={`approval-bar ${isDone ? "confirmed" : ""}`}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>
                    {active.requireManagerApproval ? "两阶段审批入库（经办核对提交 → 经理确认入库）" : "单人自确认入库"}
                  </strong>
                  <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>当前身份：{actor.label}</span>
                </div>

                {isDone ? (
                  <div style={{ fontSize: 13 }}>
                    已由 <strong>{formatOperatorName(active.confirmedBy)}</strong> 确认过账（采购单 {active.linkedPoId}，入库单 {active.receiptId || "仅采购"}）。
                  </div>
                ) : isDraft ? (
                  <div className="composer-row">
                    <input
                      className="composer-input"
                      placeholder="填写核对备注（可选）"
                      value={confirmNote}
                      onChange={(e) => setConfirmNote(e.target.value)}
                    />
                    {active.requireManagerApproval ? (
                      <button
                        type="button"
                        className="btn primary"
                        disabled={busy || dirty || !active.mathBalanced}
                        onClick={async () => {
                          setBusy(true);
                          setErrMsg("");
                          try {
                            setActive(await apiClient.submitScreenshotPurchase(active.id, actor));
                            await refresh();
                          } catch (err) {
                            setErrMsg(err instanceof Error ? err.message : "提交失败");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        核对无误，提交经理审批入库
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn success"
                        disabled={busy || dirty || !active.mathBalanced}
                        onClick={async () => {
                          setBusy(true);
                          setErrMsg("");
                          try {
                            setActive(await apiClient.confirmScreenshotPurchase(active.id, confirmNote, actor));
                            await refresh();
                          } catch (err) {
                            setErrMsg(err instanceof Error ? err.message : "确认入库失败");
                          } finally {
                            setBusy(false);
                          }
                        }}
                      >
                        直接确认采购并入库
                      </button>
                    )}
                  </div>
                ) : isPending ? (
                  <div className="composer-row">
                    <input
                      className="composer-input"
                      placeholder="经理审批备注或退回原因"
                      value={confirmNote}
                      onChange={(e) => setConfirmNote(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn danger"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        setErrMsg("");
                        try {
                          setActive(await apiClient.rejectScreenshotPurchase(active.id, confirmNote, actor));
                          await refresh();
                        } catch (err) {
                          setErrMsg(err instanceof Error ? err.message : "退回失败");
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
                        setErrMsg("");
                        try {
                          setActive(await apiClient.confirmScreenshotPurchase(active.id, confirmNote, actor));
                          await refresh();
                        } catch (err) {
                          setErrMsg(err instanceof Error ? err.message : "入库确认失败");
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      经理批准入库（并唤醒欠货）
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
