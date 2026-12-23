import React, { useCallback, useEffect, useState } from "react";
import { apiClient } from "../api/client";
import { useSession } from "../state/session";
import type {
  AfterSalesRecord,
  BackorderRecord,
  OrderSummary,
  ParcelRecord,
  ShipmentRecord,
} from "../types/api";

interface QaMessage {
  id: string;
  role: "user" | "assistant" | "error";
  content: string;
}

const QA_SAMPLES = [
  "现在还有哪些未发完的欠货是准备后续补发的？",
  "12月3号客户A那一笔里面有什么物品当时是没发货的，是准备后续再发货的？",
  "查一下所有已登记的快递单号记录",
];

export const FulfillmentBackorderPanel: React.FC = () => {
  const { actor } = useSession();
  const [subTab, setSubTab] = useState<"ship" | "backorders" | "parcels">("ship");

  const [salesOrders, setSalesOrders] = useState<OrderSummary[]>([]);
  const [selectedSoId, setSelectedSoId] = useState("");
  const [backorders, setBackorders] = useState<BackorderRecord[]>([]);
  const [shipments, setShipments] = useState<ShipmentRecord[]>([]);
  const [parcels, setParcels] = useState<ParcelRecord[]>([]);
  const [afterSales, setAfterSales] = useState<AfterSalesRecord[]>([]);

  // Q&A + Reverse Tracking Lookup
  const [qaMessages, setQaMessages] = useState<QaMessage[]>([
    {
      id: "qa-welcome",
      role: "assistant",
      content:
        "我是运营台账精准问答助手（Tier-R 零幻觉直查）。\n您可以问：“12月3号客户A那一笔里有哪些货没发，准备后续补发？”、“查顺丰单号 SF1001888 是哪单的货？”，也可以直接说：“给 SAL-ORD-xxx 绑定顺丰单号 SF1001、SF1002”。",
    },
  ]);
  const [qaInput, setQaInput] = useState("");
  const [qaBusy, setQaBusy] = useState(false);

  const [lookupNo, setLookupNo] = useState("");
  const [lookupRes, setLookupRes] = useState<string>("");

  // Partial Shipment form
  const [shortageReason, setShortageReason] = useState("仓库现货不足，准备后续补货再发");
  const [expectedReshipDate, setExpectedReshipDate] = useState("");
  const [shipRemark, setShipRemark] = useState("");
  const [initCarrier, setInitCarrier] = useState("顺丰速运");
  const [initTracking, setInitTracking] = useState("");

  // Add multi-parcels form
  const [parcelCarrier, setParcelCarrier] = useState("顺丰速运");
  const [parcelTracking, setParcelTracking] = useState("");
  const [parcelSummary, setParcelSummary] = useState("");

  // After-sales form
  const [afsType, setAfsType] = useState<"free_reship" | "sales_return">("free_reship");
  const [afsProductId, setAfsProductId] = useState("");
  const [afsQty, setAfsQty] = useState("1");
  const [afsReason, setAfsReason] = useState("运输破损0元免费补发");
  const [afsTracking, setAfsTracking] = useState("");

  const [busy, setBusy] = useState(false);
  const [errMsg, setErrMsg] = useState("");
  const [okMsg, setOkMsg] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [soList, boList] = await Promise.all([
        apiClient.listOrders("sales_order", actor),
        apiClient.listBackorders(true, actor),
      ]);
      setSalesOrders(soList);
      setBackorders(boList);
      const targetId = selectedSoId || (soList[0]?.erpOrderId ?? "");
      if (targetId) {
        if (!selectedSoId) setSelectedSoId(targetId);
        const [shpList, pclList, afsList] = await Promise.all([
          apiClient.listShipments(targetId, actor),
          apiClient.listOrderParcels(targetId, actor),
          apiClient.listAfterSales(targetId, actor),
        ]);
        setShipments(shpList);
        setParcels(pclList);
        setAfterSales(afsList);
        const activeSo = soList.find((o) => o.erpOrderId === targetId);
        if (activeSo && !afsProductId && activeSo.payload.lines.length > 0) {
          setAfsProductId(activeSo.payload.lines[0].productId);
        }
      }
    } catch {
      // ignore while booting
    }
  }, [selectedSoId, afsProductId, actor]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const activeSo = salesOrders.find((o) => o.erpOrderId === selectedSoId) || null;

  const handleAskQA = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = qaInput.trim();
    if (!q || qaBusy) return;
    setQaInput("");
    setQaMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: q }]);
    setQaBusy(true);
    try {
      const res = await apiClient.askOperationalQA(q, actor);
      setQaMessages((prev) => [...prev, { id: `a-${Date.now()}`, role: "assistant", content: res.answer }]);
      if (res.intent === "bind_parcels") await refresh();
    } catch (err) {
      setQaMessages((prev) => [
        ...prev,
        { id: `e-${Date.now()}`, role: "error", content: err instanceof Error ? err.message : "查询失败" },
      ]);
    } finally {
      setQaBusy(false);
    }
  };

  const handleReverseLookup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!lookupNo.trim()) return;
    try {
      const res = await apiClient.lookupTracking(lookupNo.trim(), actor);
      if (res.count === 0) {
        setLookupRes(`未找到快递单号「${res.query}」对应的销售单。`);
      } else {
        setLookupRes(
          res.matches
            .map(
              (m) =>
                `${m.parcel.carrierName} ${m.parcel.trackingNo}（${m.parcel.parcelSeq}）→ ${m.salesOrder?.id || m.parcel.salesOrderId}（${m.salesOrder?.customerName || "-"}，下单日 ${m.salesOrder?.orderDate || "-"}）`,
            )
            .join("\n"),
        );
      }
    } catch (err) {
      setLookupRes(err instanceof Error ? err.message : "反查失败");
    }
  };

  const handlePartialShip = async () => {
    if (!selectedSoId) return;
    setBusy(true);
    setErrMsg("");
    setOkMsg("");
    try {
      const initParcels = initTracking.trim()
        ? initTracking
            .split(/[,，\s]+/)
            .filter(Boolean)
            .map((t) => ({ carrierName: initCarrier, trackingNo: t.trim() }))
        : [];
      const res = await apiClient.createPartialShipment(
        selectedSoId,
        {
          autoSplitByStock: true,
          shortageReason,
          expectedReshipDate,
          parcels: initParcels,
          remark: shipRemark,
        },
        actor,
      );
      setInitTracking("");
      setOkMsg(
        `已创建第 ${res.shipment.batchNo} 批发货单 ${res.shipment.id}（实发 ${res.shipment.items.length} 行，转入欠货池 ${res.openBackorders.length} 行，绑定快递 ${res.parcels.length} 个），随箱装箱单已生成！`,
      );
      await refresh();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "分批发货失败");
    } finally {
      setBusy(false);
    }
  };

  const handleAddParcel = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSoId || !parcelTracking.trim()) return;
    setBusy(true);
    setErrMsg("");
    setOkMsg("");
    try {
      const items = parcelTracking
        .split(/[,，\n]+/)
        .map((s) => s.trim())
        .filter(Boolean)
        .map((no) => ({
          carrierName: parcelCarrier,
          trackingNo: no,
          packedItemsSummary: parcelSummary.trim(),
        }));
      const created = await apiClient.addOrderParcels(selectedSoId, items, actor);
      setParcelTracking("");
      setParcelSummary("");
      setOkMsg(`已为 ${selectedSoId} 关联 ${created.length} 个快递单号（不会打印在销售单模板上）。`);
      await refresh();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "录入快递失败");
    } finally {
      setBusy(false);
    }
  };

  const handleCreateAfterSales = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedSoId || !afsProductId) return;
    setBusy(true);
    setErrMsg("");
    setOkMsg("");
    try {
      await apiClient.createAfterSales(
        selectedSoId,
        {
          recordType: afsType,
          productId: afsProductId,
          quantity: afsQty,
          reason: afsReason,
          carrierName: afsTracking.trim() ? parcelCarrier : "",
          trackingNo: afsTracking.trim(),
        },
        actor,
      );
      setAfsTracking("");
      setOkMsg("已登记售后记录并关联原销售单。");
      await refresh();
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "售后登记失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="workspace-split">
      {/* Left: Operational Q&A Chat + Reverse Tracking Lookup */}
      <section className="panel">
        <div className="panel-header">
          <h2>AI 欠货与物流精准问答</h2>
          <span className="badge ok">Tier-R 零幻觉直查</span>
        </div>

        <div className="panel-body">
          <div className="agent-workbench-hint">
            v2.1 衔接说明：对话助手支持只读核对欠货、已发批次与快递反查；实际分批发货扣库、快递绑定与售后登记属于受控业务操作，须在此原业务入口办理。
          </div>
          {/* Quick Reverse Tracking Lookup Bar */}
          <form onSubmit={handleReverseLookup} style={{ display: "flex", gap: 6, marginBottom: 12 }}>
            <input
              className="composer-input"
              placeholder="输入任意快递单号反查销售单（如 SF1001888001）..."
              value={lookupNo}
              onChange={(e) => setLookupNo(e.target.value)}
            />
            <button type="submit" className="btn">
              单号反查
            </button>
          </form>
          {lookupRes && (
            <div className="alert-box ok" style={{ marginBottom: 12, whiteSpace: "pre-wrap" }}>
              {lookupRes}
            </div>
          )}

          <div className="chat-feed">
            {qaMessages.map((m) => (
              <div key={m.id} className={`msg ${m.role}`}>
                {m.content}
              </div>
            ))}
          </div>
        </div>

        <form className="chat-composer" onSubmit={handleAskQA}>
          <div className="quick-chips">
            {QA_SAMPLES.map((s) => (
              <button key={s} type="button" className="chip-btn" onClick={() => setQaInput(s)}>
                {s.slice(0, 22)}...
              </button>
            ))}
          </div>
          <div className="composer-row">
            <input
              className="composer-input"
              placeholder="提问：几月几号哪笔单有什么货没发准备后续再发？或直接绑定快递号..."
              value={qaInput}
              onChange={(e) => setQaInput(e.target.value)}
            />
            <button type="submit" className="btn primary" disabled={qaBusy || !qaInput.trim()}>
              {qaBusy ? "查询中..." : "提问"}
            </button>
          </div>
        </form>
      </section>

      {/* Right: Partial Shipments / Backorder Pool / Multi-Parcels & After-Sales */}
      <section className="panel">
        <div className="panel-header">
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            <button type="button" className={`btn ${subTab === "ship" ? "primary" : ""}`} onClick={() => setSubTab("ship")}>
              分批发货与装箱单
            </button>
            <button type="button" className={`btn ${subTab === "backorders" ? "primary" : ""}`} onClick={() => setSubTab("backorders")}>
              欠货待补发池 ({backorders.length})
            </button>
            <button type="button" className={`btn ${subTab === "parcels" ? "primary" : ""}`} onClick={() => setSubTab("parcels")}>
              一单多快递 & 售后 ({parcels.length})
            </button>
          </div>
          <select
            className="role-select"
            value={selectedSoId}
            onChange={(e) => setSelectedSoId(e.target.value)}
          >
            {salesOrders.length === 0 ? (
              <option value="">暂无销售单（请先在「中英销售单与采购单」创建）</option>
            ) : (
              salesOrders.map((o) => (
                <option key={o.erpOrderId} value={o.erpOrderId}>
                  {o.erpOrderId} · {o.partnerName}
                </option>
              ))
            )}
          </select>
        </div>

        <div className="panel-body">
          {errMsg && <div className="alert-box err" style={{ marginBottom: 10 }}>{errMsg}</div>}
          {okMsg && <div className="alert-box ok" style={{ marginBottom: 10 }}>{okMsg}</div>}

          {subTab === "ship" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              {activeSo ? (
                <>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>商品（中英对照）</th>
                        <th className="num">下单数</th>
                        <th className="num">已发数</th>
                        <th className="num">剩余待发</th>
                        <th className="num">当前现货</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeSo.payload.lines.map((ln) => (
                        <tr key={ln.productId}>
                          <td>
                            <div>{ln.productName}</div>
                            <div className="sub-en">{ln.englishName}</div>
                          </td>
                          <td className="num">
                            {ln.quantity} {ln.uom}
                          </td>
                          <td className="num">{ln.shippedQty}</td>
                          <td className="num">
                            <strong>{ln.remainingQty}</strong>
                          </td>
                          <td className="num">{ln.stockQty || "-"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>

                  <div className="quick-drawer">
                    <strong>一键按现货拆批发货（缺货行自动转入「欠货待补发池」并生成随箱装箱单）</strong>
                    <div className="form-grid" style={{ marginTop: 10 }}>
                      <div className="field">
                        <label>欠货原因（供后续问答与装箱单展示）</label>
                        <input value={shortageReason} onChange={(e) => setShortageReason(e.target.value)} />
                      </div>
                      <div className="field">
                        <label>预计补发日期</label>
                        <input type="date" value={expectedReshipDate} onChange={(e) => setExpectedReshipDate(e.target.value)} />
                      </div>
                      <div className="field">
                        <label>快递公司（可选，不印销售单上）</label>
                        <input value={initCarrier} onChange={(e) => setInitCarrier(e.target.value)} />
                      </div>
                      <div className="field">
                        <label>本批快递单号（多个用逗号隔开）</label>
                        <input
                          value={initTracking}
                          onChange={(e) => setInitTracking(e.target.value)}
                          placeholder="如 SF1001, SF1002"
                        />
                      </div>
                    </div>
                    <div className="composer-row" style={{ marginTop: 10 }}>
                      <input
                        className="composer-input"
                        placeholder="本批发货备注（可选）"
                        value={shipRemark}
                        onChange={(e) => setShipRemark(e.target.value)}
                      />
                      <button type="button" className="btn primary" disabled={busy} onClick={() => void handlePartialShip()}>
                        {busy ? "处理中..." : "按现货拆批发货并生成装箱单"}
                      </button>
                    </div>
                  </div>

                  <div>
                    <strong style={{ fontSize: 13 }}>历史发货批次与随箱装箱单（{shipments.length}）</strong>
                    <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
                      {shipments.map((s) => (
                        <div key={s.id} className="meta-box" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                          <div>
                            <strong>
                              第 {s.batchNo} 批 · {s.id}
                            </strong>{" "}
                            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                              （{s.shipDate}，实发 {s.items.length} 行）
                            </span>
                          </div>
                          <div style={{ display: "flex", gap: 6 }}>
                            <a className="btn" href={`/api/v1/shipments/${s.id}/packing-list.xlsx`} download>
                              装箱单 .xlsx
                            </a>
                            <a className="btn primary" href={`/api/v1/shipments/${s.id}/packing-list.pdf`} download>
                              装箱单 .pdf
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              ) : (
                <div style={{ fontSize: 13.5, color: "var(--text-muted)" }}>
                  请先在左侧菜单「中英销售单与采购单」创建一笔销售订单，再回到这里体验分批发货与欠货补发池。
                </div>
              )}
            </div>
          )}

          {subTab === "backorders" && (
            <table className="data-table">
              <thead>
                <tr>
                  <th>销售单 / 下单日</th>
                  <th>客户</th>
                  <th>欠发商品</th>
                  <th className="num">已发 / 尚欠</th>
                  <th>预计补发与原因</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {backorders.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ color: "var(--text-muted)" }}>
                      当前无待补发欠货。
                    </td>
                  </tr>
                ) : (
                  backorders.map((bo) => (
                    <tr key={bo.id}>
                      <td>
                        <div>
                          <strong>{bo.salesOrderId}</strong>
                        </div>
                        <div className="sub-en">{bo.orderDate}</div>
                      </td>
                      <td>{bo.customerName}</td>
                      <td>
                        <div>{bo.productName}</div>
                        <div className="sub-en">{bo.productId}</div>
                      </td>
                      <td className="num">
                        {bo.shippedQty} / <strong style={{ color: "var(--danger)" }}>{bo.backorderQty}</strong> {bo.uom}
                      </td>
                      <td style={{ fontSize: 12 }}>
                        <div>预计：{bo.expectedReshipDate || "待定"}</div>
                        <div className="sub-en">{bo.shortageReason}</div>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn danger"
                          disabled={busy}
                          onClick={async () => {
                            setBusy(true);
                            try {
                              await apiClient.closeBackorder(bo.id, "客户确认取消剩余未发件", actor);
                              setOkMsg(`已关闭 ${bo.salesOrderId} 的 ${bo.productId} 剩余欠货。`);
                              await refresh();
                            } finally {
                              setBusy(false);
                            }
                          }}
                        >
                          取消余量
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          )}

          {subTab === "parcels" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <form onSubmit={handleAddParcel} className="quick-drawer">
                <strong>为销售单 {selectedSoId || "-"} 录入多个快递单号（仅库内关联，绝不印在销售单上）</strong>
                <div className="form-grid" style={{ marginTop: 8 }}>
                  <div className="field">
                    <label>快递/物流公司</label>
                    <select value={parcelCarrier} onChange={(e) => setParcelCarrier(e.target.value)}>
                      <option value="顺丰速运">顺丰速运</option>
                      <option value="德邦快递">德邦快递</option>
                      <option value="中通快递">中通快递</option>
                      <option value="跨越速运">跨越速运</option>
                      <option value="安能物流">安能物流</option>
                      <option value="公司自送">公司自送</option>
                    </select>
                  </div>
                  <div className="field">
                    <label>快递单号（多个用逗号或换行分隔）</label>
                    <input
                      value={parcelTracking}
                      onChange={(e) => setParcelTracking(e.target.value)}
                      placeholder="例如 SF1001888, SF1001889"
                      required
                    />
                  </div>
                </div>
                <div className="composer-row" style={{ marginTop: 8 }}>
                  <input
                    className="composer-input"
                    placeholder="本包裹内装物品摘要（可选，如：M8螺栓200件）"
                    value={parcelSummary}
                    onChange={(e) => setParcelSummary(e.target.value)}
                  />
                  <button type="submit" className="btn primary" disabled={busy || !selectedSoId}>
                    绑定快递号
                  </button>
                </div>
              </form>

              <table className="data-table">
                <thead>
                  <tr>
                    <th>快递公司</th>
                    <th>快递单号</th>
                    <th>件号</th>
                    <th>内装摘要</th>
                    <th>发货日</th>
                    <th>删</th>
                  </tr>
                </thead>
                <tbody>
                  {parcels.map((p) => (
                    <tr key={p.id}>
                      <td>{p.carrierName}</td>
                      <td>
                        <code>{p.trackingNo}</code>
                      </td>
                      <td>{p.parcelSeq}</td>
                      <td>{p.packedItemsSummary || "-"}</td>
                      <td>{p.shippedAt}</td>
                      <td>
                        <button
                          type="button"
                          className="btn danger"
                          style={{ padding: "3px 8px" }}
                          onClick={async () => {
                            await apiClient.deleteParcel(p.id);
                            await refresh();
                          }}
                        >
                          ×
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              {activeSo && (
                <form onSubmit={handleCreateAfterSales} className="mode-panel">
                  <strong>轻量售后登记（0 元补损件 / 售后退货，关联原销售单）</strong>
                  <div className="form-grid" style={{ marginTop: 8 }}>
                    <div className="field">
                      <label>售后类型</label>
                      <select value={afsType} onChange={(e) => setAfsType(e.target.value as "free_reship" | "sales_return")}>
                        <option value="free_reship">0 元售后补损件</option>
                        <option value="sales_return">客户售后退货</option>
                      </select>
                    </div>
                    <div className="field">
                      <label>原单商品</label>
                      <select value={afsProductId} onChange={(e) => setAfsProductId(e.target.value)}>
                        {activeSo.payload.lines.map((ln) => (
                          <option key={ln.productId} value={ln.productId}>
                            {ln.productName} ({ln.productId})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field">
                      <label>数量</label>
                      <input value={afsQty} onChange={(e) => setAfsQty(e.target.value)} />
                    </div>
                    <div className="field">
                      <label>补发快递单号（可选）</label>
                      <input value={afsTracking} onChange={(e) => setAfsTracking(e.target.value)} placeholder="如 ZTO556677" />
                    </div>
                  </div>
                  <div className="composer-row" style={{ marginTop: 8 }}>
                    <input className="composer-input" value={afsReason} onChange={(e) => setAfsReason(e.target.value)} />
                    <button type="submit" className="btn primary" disabled={busy}>
                      登记售后
                    </button>
                  </div>
                  {afterSales.length > 0 && (
                    <div style={{ marginTop: 8, fontSize: 12.5, color: "var(--text-secondary)" }}>
                      已登记售后（{afterSales.length} 条）：
                      {afterSales.map((a) => ` [${a.recordType === "free_reship" ? "0元补损" : "退货"} ${a.productName}×${a.quantity}]`).join("")}
                    </div>
                  )}
                </form>
              )}
            </div>
          )}
        </div>
      </section>
    </main>
  );
};
