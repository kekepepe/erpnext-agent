/* Offline unit tests for Batch 4 expansion dashboard modules (i18n, report_client, charts, panel_registry, dashboard). */
const assert = require("node:assert/strict");
const { describe, it } = require("node:test");
const path = require("node:path");

const EXP_DIR = path.resolve(__dirname, "../apps/erpnext_zh/erpnext_zh/public/expansion");
const i18n = require(path.join(EXP_DIR, "i18n.js"));
const reports = require(path.join(EXP_DIR, "report_client.js"));
const realtime = require(path.join(EXP_DIR, "realtime_client.js"));
const charts = require(path.join(EXP_DIR, "charts.js"));
const registry = require(path.join(EXP_DIR, "panel_registry.js"));
const dashboard = require(path.join(EXP_DIR, "dashboard.js"));

describe("expansion i18n", () => {
  it("defaults to zh and supports en toggle without mutating business identifiers", () => {
    assert.equal(i18n.normalizeLang("zh-CN"), "zh");
    assert.equal(i18n.normalizeLang("en-US"), "en");
    assert.equal(i18n.t("zh", "mode.native.badge"), "原生接口模式");
    assert.equal(i18n.t("en", "mode.native.badge"), "Native API Mode");
    assert.equal(i18n.t("en", "UNKNOWN_CODE_S_BOLT", "S-BOLT"), "S-BOLT");
  });
});

describe("expansion report_client", () => {
  it("adds exact decimal strings without float drift and preserves signs", () => {
    assert.equal(reports.addExactDecimals(["12.10", "0.20"]), "12.30");
    assert.equal(reports.addExactDecimals(["0.1", "0.2"]), "0.3");
    assert.equal(reports.addExactDecimals(["-4", "1"]), "-3");
    assert.equal(reports.addExactDecimals(["0", "0"]), "0");
    assert.equal(reports.addExactDecimals(["invalid"]), null);
  });

  it("summarizes grouped values without merging different units or currencies", () => {
    const grouped = [
      { dimensions: { business_date: "2026-10-02", uom: "EA" }, value: "3" },
      { dimensions: { business_date: "2026-10-03", uom: "EA" }, value: "4" },
      { dimensions: { business_date: "2026-10-03", uom: "KG" }, value: "1.25" },
    ];
    assert.deepEqual(reports.summarizeGroupedValue(grouped, "uom"), [
      { unit: "EA", value: "7" },
      { unit: "KG", value: "1.25" },
    ]);
  });

  it("handles ok, 403 no_permission, 503 source_unavailable, 400 error, and network failure", async () => {
    const sent = [];
    const responses = [
      { status: 200, body: { data: { status: "ok", value: "1", rows: [], snapshot: { snapshot_id: "a".repeat(32) } } } },
      { status: 403, body: { data: { status: "no_permission", value: null, rows: [], snapshot: null, reason: "SNAPSHOT_REFRESH_REQUIRED" } } },
      { status: 503, body: { data: { status: "source_unavailable", value: null, rows: [], snapshot: null, reason: "SOURCE_UNCONFIRMED" } } },
      { status: 400, body: { error: { code: "INVALID_REPORT_QUERY", message: "bad dates" } } },
    ];
    let idx = 0;
    const mockFetch = async (_url, init) => {
      sent.push({ headers: init.headers, body: JSON.parse(init.body) });
      if (idx >= responses.length) throw new Error("socket hang up");
      const r = responses[idx++];
      return { status: r.status, json: async () => r.body };
    };
    const client = reports.createClient({
      endpoint: "/api/business/v1/reports/query",
      bearerToken: "tok-123",
      csrfToken: "csrf-xyz",
      fetch: mockFetch,
    });

    const r1 = await client.querySummary({
      metric: "management.exceptions",
      from_date: "2026-10-02",
      to_date: "2026-10-03",
      filters: { company: "C1", warehouse: "WH-A", item: "SHOULD-DROP" },
      allowedDimensions: ["company", "warehouse"],
    });
    assert.equal(r1.status, "ok");
    assert.deepEqual(sent[0].body.filters, { company: "C1", warehouse: "WH-A" });
    assert.equal(sent[0].headers.Authorization, "Bearer tok-123");
    assert.equal(sent[0].headers["X-Frappe-CSRF-Token"], "csrf-xyz");

    const r2 = await client.queryDrill({ metric: "management.sales_orders", snapshot_id: "a".repeat(32) });
    assert.equal(r2.status, "no_permission");
    assert.equal(r2.reason, "SNAPSHOT_REFRESH_REQUIRED");

    const r3 = await client.querySummary({ metric: "management.sales_drafts" });
    assert.equal(r3.status, "source_unavailable");

    const r4 = await client.querySummary({ metric: "management.sales_drafts" });
    assert.equal(r4.status, "error");
    assert.equal(r4.reason, "INVALID_REPORT_QUERY");

    const r5 = await client.querySummary({ metric: "management.sales_drafts" });
    assert.equal(r5.status, "source_unavailable");
    assert.equal(r5.error.code, "NETWORK_ERROR");
  });
});

describe("expansion charts series model", () => {
  it("separates multi-unit series and builds exact equivalent table rows", () => {
    const model = charts.buildSeriesModel([
      {
        metric: "management.sales_orders",
        labelKey: "series.orders",
        chartType: "bar",
        unitFallback: "unit.count",
        result: {
          status: "ok",
          value: [
            { dimensions: { business_date: "2026-10-02" }, value: "1" },
            { dimensions: { business_date: "2026-10-03" }, value: "2" },
          ],
          snapshot: { snapshot_id: "1".repeat(32) },
        },
      },
      {
        metric: "management.delivered",
        labelKey: "series.delivered",
        chartType: "line",
        result: {
          status: "ok",
          value: [
            { dimensions: { business_date: "2026-10-03", uom: "EA" }, value: "4" },
            { dimensions: { business_date: "2026-10-03", uom: "KG" }, value: "1.5" },
          ],
          snapshot: { snapshot_id: "2".repeat(32) },
        },
      },
    ], "zh");

    assert.deepEqual(model.labels, ["2026-10-02", "2026-10-03"]);
    assert.equal(model.datasets.length, 3);
    assert.equal(model.datasets[0].unit, "单");
    assert.equal(model.datasets[1].unit, "EA");
    assert.equal(model.datasets[2].unit, "KG");
    assert.deepEqual(model.datasets[0].exactValues, ["1", "2"]);
    assert.deepEqual(model.datasets[1].exactValues, ["0", "4"]);
    assert.deepEqual(model.datasets[2].exactValues, ["0", "1.5"]);
    assert.equal(model.tableRows.length, 4);
  });

  it("derives exact signed stock movement series from row-based responses", () => {
    const model = charts.buildSeriesModel([
      {
        metric: "warehouse.movements",
        labelKey: "series.movements",
        chartType: "bar",
        deriveFromRows: true,
        result: {
          status: "ok",
          rows: [
            { id: "SLG-1", business_date: "2026-10-03", uom: "EA", qty: "-4" },
            { id: "SLG-2", business_date: "2026-10-03", uom: "EA", qty: "1" },
          ],
          snapshot: { snapshot_id: "3".repeat(32) },
        },
      },
    ], "zh");
    assert.deepEqual(model.labels, ["2026-10-03"]);
    assert.deepEqual(model.datasets[0].exactValues, ["-3"]);
  });
  it("builds cohorted sales funnel model with conversion ratios and partial permission handling", () => {
    const snap = id => ({ snapshot_id: id.repeat(32) });
    const full = charts.buildFunnelModel([
      { metric: "sales.funnel_orders", labelKey: "funnel.stage.orders", unitFallback: "unit.count", result: { status: "ok", value: "3", snapshot: snap("a") } },
      { metric: "sales.funnel_any_delivery", labelKey: "funnel.stage.any_delivery", unitFallback: "unit.count", result: { status: "ok", value: "2", snapshot: snap("b") } },
      { metric: "sales.funnel_full_delivery", labelKey: "funnel.stage.full_delivery", unitFallback: "unit.count", result: { status: "ok", value: "1", snapshot: snap("c") } },
    ], "zh");
    assert.deepEqual(full.chartValues, [3, 2, 1]);
    assert.deepEqual(full.tableRows.map(r => [r.value, r.conversion]), [
      ["3", "100.0%"],
      ["2", "66.7%"],
      ["1", "33.3%"],
    ]);

    const partialPerm = charts.buildFunnelModel([
      { metric: "sales.funnel_orders", labelKey: "funnel.stage.orders", unitFallback: "unit.count", result: { status: "ok", value: "3", snapshot: snap("a") } },
      { metric: "sales.funnel_any_delivery", labelKey: "funnel.stage.any_delivery", unitFallback: "unit.count", result: { status: "no_permission", value: null, snapshot: null } },
    ], "zh");
    assert.deepEqual(partialPerm.chartValues, [3]);
    assert.equal(partialPerm.stages[1].status, "no_permission");
    assert.equal(partialPerm.tableRows[1].value, "—");
  });

  it("builds unit/currency-separated category models for rankings and due buckets", () => {
    const cust = charts.buildCategoryModel({
      metric: "sales.by_customer",
      categoryKey: "customer",
      unitKey: "currency",
      result: {
        status: "ok",
        value: [
          { dimensions: { customer: "CU-A", currency: "CNY" }, value: "12.60" },
          { dimensions: { customer: "CU-A", currency: "USD" }, value: "2.55" },
        ],
        snapshot: { snapshot_id: "4".repeat(32) },
      },
    }, "zh");
    assert.equal(cust.groups.length, 2);
    assert.equal(cust.groups[0].unit, "CNY");
    assert.deepEqual(cust.groups[0].exactValues, ["12.60"]);
    assert.equal(cust.groups[1].unit, "USD");
    assert.deepEqual(cust.groups[1].exactValues, ["2.55"]);

    const pending = charts.buildCategoryModel({
      metric: "purchase.pending",
      categoryKey: "due_bucket",
      unitKey: "uom",
      categoryOrder: ["overdue", "today", "future", "unknown"],
      labelPrefix: "due_bucket.",
      result: {
        status: "ok",
        value: [
          { dimensions: { due_bucket: "future", uom: "EA" }, value: "3" },
          { dimensions: { due_bucket: "overdue", uom: "EA" }, value: "6" },
          { dimensions: { due_bucket: "unknown", uom: "EA" }, value: "1" },
        ],
        snapshot: { snapshot_id: "5".repeat(32) },
      },
    }, "zh");
    assert.equal(pending.groups.length, 1);
    assert.deepEqual(pending.groups[0].rawKeys, ["overdue", "future", "unknown"]);
    assert.deepEqual(pending.groups[0].exactValues, ["6", "3", "1"]);
  });

  it("builds multi-metric warehouse compare and AR/AP aging models strictly separated by UOM/currency", () => {
    const snap = id => ({ snapshot_id: id.repeat(32), cutoff_date: "2026-10-03" });
    const whModel = charts.buildMultiMetricCategoryModel({
      categoryKey: "warehouse",
      unitKey: "uom",
      series: [
        {
          metric: "warehouse.on_hand",
          labelKey: "series.on_hand",
          color: "#2765d7",
          result: {
            status: "ok",
            value: [
              { dimensions: { warehouse: "WH-A", uom: "EA" }, value: "12" },
              { dimensions: { warehouse: "WH-A", uom: "KG" }, value: "0" },
              { dimensions: { warehouse: "WH-B", uom: "EA" }, value: "99" },
            ],
            snapshot: snap("a"),
          },
        },
        {
          metric: "warehouse.inbound",
          labelKey: "series.inbound",
          color: "#0f766e",
          result: {
            status: "ok",
            value: [
              { dimensions: { warehouse: "WH-A", uom: "EA" }, value: "6" },
              { dimensions: { warehouse: "WH-A", uom: "KG" }, value: "0" },
            ],
            snapshot: snap("b"),
          },
        },
      ],
    }, "zh");
    assert.deepEqual(whModel.groups.map(g => g.unit), ["EA", "KG"]);
    assert.deepEqual(whModel.groups[0].rawKeys, ["WH-A", "WH-B"]);
    assert.deepEqual(whModel.groups[0].datasets[0].exactValues, ["12", "99"]);
    assert.deepEqual(whModel.groups[1].datasets[0].exactValues, ["0"]);

    const finModel = charts.buildMultiMetricCategoryModel({
      categoryKey: "age_bucket",
      unitKey: "currency",
      categoryOrder: ["current", "1-30", "31-60"],
      labelPrefix: "age_bucket.",
      series: [
        {
          metric: "finance.ar_age",
          labelKey: "series.ar_age",
          color: "#2765d7",
          result: {
            status: "ok",
            value: [
              { dimensions: { age_bucket: "1-30", currency: "CNY" }, value: "12.30" },
              { dimensions: { age_bucket: "1-30", currency: "USD" }, value: "1.30" },
              { dimensions: { age_bucket: "current", currency: "CNY" }, value: "2.00" },
            ],
            snapshot: snap("c"),
          },
        },
        {
          metric: "finance.ap_age",
          labelKey: "series.ap_age",
          color: "#d97706",
          result: {
            status: "ok",
            value: [
              { dimensions: { age_bucket: "31-60", currency: "CNY" }, value: "-0.30" },
              { dimensions: { age_bucket: "current", currency: "CNY" }, value: "6.75" },
            ],
            snapshot: snap("d"),
          },
        },
      ],
    }, "zh");
    assert.deepEqual(finModel.groups.map(g => g.unit), ["CNY", "USD"]);
    assert.deepEqual(finModel.groups[0].rawKeys, ["current", "1-30", "31-60"]);
    assert.deepEqual(finModel.groups[0].datasets[0].exactValues, ["2.00", "12.30", "0"]);
    assert.deepEqual(finModel.groups[0].datasets[1].exactValues, ["6.75", "0", "-0.30"]);
    assert.deepEqual(finModel.groups[1].datasets[0].exactValues, ["1.30"]);
  });

  it("builds low-stock heatmap and AR/AP due-date calendar models preserving zero and credit signs", () => {
    const heat = charts.buildStockHeatmapModel({
      status: "ok",
      rows: [
        { id: "ST-2", warehouse: "WH-A", item: "S-CHAIN", on_hand: "0", inbound: "0", committed: "0", uom: "KG", stock_state: "out" },
      ],
    }, "zh");
    assert.deepEqual(heat.warehouses, ["WH-A"]);
    assert.deepEqual(heat.items, ["S-CHAIN"]);
    assert.equal(heat.rows[0].on_hand, "0");
    assert.equal(heat.rows[0].stock_state, "out");

    const snap = { snapshot_id: "e".repeat(32), cutoff_date: "2026-10-03" };
    const cal = charts.buildDueCalendarModel([
      {
        metric: "finance.ar_due",
        labelKey: "series.ar_due",
        color: "#2765d7",
        result: {
          status: "ok",
          value: [
            { dimensions: { due_date: "2026-10-02", currency: "CNY" }, value: "12.30" },
            { dimensions: { due_date: "2026-10-02", currency: "USD" }, value: "1.30" },
            { dimensions: { due_date: "2026-10-03", currency: "CNY" }, value: "2.00" },
          ],
          snapshot: snap,
        },
      },
      {
        metric: "finance.ap_due",
        labelKey: "series.ap_due",
        color: "#d97706",
        result: {
          status: "ok",
          value: [
            { dimensions: { due_date: "2026-08-23", currency: "CNY" }, value: "-0.30" },
          ],
          snapshot: snap,
        },
      },
    ], "zh");
    assert.equal(cal.cutoffDate, "2026-10-03");
    assert.deepEqual(cal.dates.map(d => [d.dueDate, d.dueStatusKey]), [
      ["2026-08-23", "overdue"],
      ["2026-10-02", "overdue"],
      ["2026-10-03", "cutoff_day"],
    ]);
    assert.equal(cal.tableRows[0].value, "-0.30");
  });
});

describe("expansion panel_registry extensibility and role visibility", () => {
  it("filters default panels by authorized domains and supports declarative registration", () => {
    const mgmtVis = registry.getVisiblePanels({ allowed_domains: ["management", "sales", "purchase", "warehouse"] });
    assert.deepEqual(mgmtVis.visible.map(p => p.id), [
      "management_home",
      "warehouse_native_home",
      "sales_analytics",
      "purchase_analytics",
      "inventory_analytics",
    ]);
    assert.deepEqual(mgmtVis.hidden.map(p => p.id), ["finance_analytics"]);

    const whVis = registry.getVisiblePanels({ allowed_domains: ["warehouse"] });
    assert.deepEqual(whVis.visible.map(p => p.id), ["warehouse_native_home", "inventory_analytics"]);
    assert.deepEqual(whVis.hidden.map(p => p.id), ["management_home", "sales_analytics", "purchase_analytics", "finance_analytics"]);

    const salesVis = registry.getVisiblePanels({ allowed_domains: ["sales"] });
    assert.deepEqual(salesVis.visible.map(p => p.id), ["sales_analytics"]);

    const purchaseVis = registry.getVisiblePanels({ allowed_domains: ["purchase"] });
    assert.deepEqual(purchaseVis.visible.map(p => p.id), ["purchase_analytics"]);

    const finVis = registry.getVisiblePanels({ allowed_domains: ["finance"] });
    assert.deepEqual(finVis.visible.map(p => p.id), ["finance_analytics"]);

    // Verify declarative registration for future batches (e.g. Batch 8 realtime panel)
    registry.registerPanel({
      id: "realtime_batch8_probe",
      domain: "commerce",
      order: 80,
      requiredDomains: ["commerce"],
      widgets: [{ id: "kpi-commerce", type: "kpi", metric: "commerce.pending_acceptance" }],
    });
    try {
      const comAfter = registry.getVisiblePanels({ allowed_domains: ["commerce"] });
      assert.deepEqual(comAfter.visible.map(p => p.id), ["realtime_batch8_probe"]);
      const finStill = registry.getVisiblePanels({ allowed_domains: ["finance"] });
      assert.deepEqual(finStill.visible.map(p => p.id), ["finance_analytics"]);
    } finally {
      registry.unregisterPanel("realtime_batch8_probe");
    }
  });
});

describe("expansion dashboard helpers", () => {
  it("formats KPI values (including per-group ratios/averages), resolves source docs, and computes return paths", () => {
    const display = dashboard.formatKpiDisplay(
      { metric: "management.sales_drafts", unitFallback: "unit.count" },
      { status: "ok", value: "1" },
      "zh"
    );
    assert.deepEqual(display, [{ value: "1", unit: "单" }]);

    const onTimeDisplay = dashboard.formatKpiDisplay(
      { metric: "purchase.on_time", kpiMode: "per_group", dimensionKey: "due_date", unitFallback: "unit.ratio" },
      {
        status: "ok",
        value: [
          { dimensions: { due_date: "2026-10-02" }, value: "0.333333" },
          { dimensions: { due_date: "2026-10-03" }, value: "1" },
        ],
      },
      "zh"
    );
    assert.deepEqual(onTimeDisplay, [
      { prefix: "2026-10-02", value: "0.333333", unit: "比率" },
      { prefix: "2026-10-03", value: "1", unit: "比率" },
    ]);

    assert.deepEqual(dashboard.resolveSourceDocument("sales.open_quantity", { order_id: "SO-1" }, "order_id"), {
      doctype: "Sales Order",
      docname: "SO-1",
    });
    assert.deepEqual(dashboard.resolveSourceDocument("purchase.exceptions", { order_id: "PO-1" }, "order_id"), {
      doctype: "Purchase Order",
      docname: "PO-1",
    });
    assert.deepEqual(dashboard.resolveSourceDocument("sales.returns", { return_against: "DL-1" }, "return_against"), {
      doctype: "Delivery Note",
      docname: "DL-1",
    });
    assert.deepEqual(dashboard.resolveSourceDocument("purchase.returns", { return_against: "RL-1" }, "return_against"), {
      doctype: "Purchase Receipt",
      docname: "RL-1",
    });
    assert.equal(dashboard.getPanelReturnPath({ id: "sales_analytics", routePath: "/expansion-sales" }, "synthetic"), "/expansion-sales");
    assert.equal(dashboard.getPanelReturnPath({ id: "purchase_analytics", routePath: "/expansion-purchase" }, "native"), "/desk/hardware-workbench?panel=purchase_analytics");
    assert.equal(dashboard.getPanelReturnPath({ id: "realtime_workbench", routePath: "/expansion-realtime" }, "synthetic"), "/expansion-realtime");
    assert.equal(dashboard.slugifyDoctype("Stock Entry"), "stock-entry");
    assert.equal(dashboard.slugifyDoctype("Delivery Note"), "delivery-note");
  });
});

describe("expansion realtime_client & panel feature flag (Batch 8)", () => {
  it("gates realtime_workbench on realtime_enabled and isolates finance role", () => {
    const offVis = registry.getVisiblePanels({ allowed_domains: ["warehouse"], realtime_enabled: false });
    assert.deepEqual(offVis.visible.map(p => p.id), ["warehouse_native_home", "inventory_analytics"]);

    const whOn = registry.getVisiblePanels({ allowed_domains: ["warehouse"], realtime_enabled: true });
    assert.deepEqual(whOn.visible.map(p => p.id), ["warehouse_native_home", "inventory_analytics", "realtime_workbench"]);

    const comOn = registry.getVisiblePanels({ allowed_domains: ["commerce"], realtime_enabled: true });
    assert.deepEqual(comOn.visible.map(p => p.id), ["realtime_workbench"]);

    const finOn = registry.getVisiblePanels({ allowed_domains: ["finance"], realtime_enabled: true });
    assert.deepEqual(finOn.visible.map(p => p.id), ["finance_analytics"]);
    assert.ok(finOn.hidden.some(p => p.id === "realtime_workbench"));
  });

  it("builds deduplicated per-(source, scope) streams respecting allowed_domains and filters", () => {
    const panel = registry.listPanels().find(p => p.id === "realtime_workbench");
    const mgmtStreams = realtime.buildRealtimeStreams(panel, {
      allowed_domains: ["management", "sales", "purchase", "warehouse"],
      realtime_sources: ["sales_order", "stock_ledger"],
      scope: { company: ["C1"], warehouse: ["WH-A"], customer: ["CU-A"] }
    }, { company: "C1" });
    assert.equal(mgmtStreams.length, 2);
    assert.deepEqual(mgmtStreams.map(s => s.source), ["sales_order", "stock_ledger"]);

    const nativeStockStreams = realtime.buildRealtimeStreams(panel, {
      allowed_domains: ["warehouse"],
      realtime_sources: ["stock_ledger"],
      scope: { company: ["P0 Co"], warehouse: ["W1", "W2"] }
    }, { company: "P0 Co", warehouse: "W1" });
    assert.equal(nativeStockStreams.length, 1);
    assert.deepEqual(nativeStockStreams[0].scope, { company: "P0 Co", warehouse: "W1" });
  });

  it("handles ready, refresh, 503 disconnect/delay/reconnect, and 403 revocation reclamation", async () => {
    let clockMs = 1_700_000_000_000;
    const queue = [
      { status: 200, body: { data: { state: "ready", cursor: "c1", poll_after_seconds: 30, stale_after_seconds: 60 } } },
      { status: 200, body: { data: { state: "refresh", cursor: "c2", poll_after_seconds: 30, stale_after_seconds: 60 } } },
      { status: 503, body: { error: { code: "REALTIME_SOURCE_UNAVAILABLE" } } },
      { status: 200, body: { data: { state: "resync", cursor: "c3", poll_after_seconds: 30, stale_after_seconds: 60 } } },
      { status: 403, body: { error: { code: "REALTIME_FORBIDDEN" } } },
    ];
    let idx = 0;
    const mockFetch = async () => {
      const next = queue[Math.min(idx++, queue.length - 1)];
      return { status: next.status, json: async () => next.body };
    };
    const rtClient = realtime.createRealtimeClient({ fetch: mockFetch, bearerToken: "tok" });
    let snapCalls = 0;
    let revokedCode = null;
    const timers = new Map();
    let nextTimer = 1;
    const mgr = realtime.createSubscriptionManager({
      client: rtClient,
      streams: [{ key: "stock_ledger|{}", metric: "warehouse.movements", source: "stock_ledger", scope: { company: "C1", warehouse: "WH-A" } }],
      now: () => clockMs,
      setTimeout: (fn, ms) => { const id = nextTimer++; timers.set(id, { fn, ms }); return id; },
      clearTimeout: id => { timers.delete(id); },
      document: null,
      window: null,
      loopDelayMs: 10,
      onSnapshotRequired: async () => { snapCalls += 1; return { ok: true }; },
      onRevoked: code => { revokedCode = code; },
    });

    const flush = () => new Promise(r => setImmediate(r));
    await mgr.start();
    await flush();
    // ready processed -> snapshot #1 confirmed -> scheduled loop timer for next step
    assert.equal(snapCalls, 1);
    assert.equal(mgr.getStatus().connectionState, "connected");
    assert.equal(mgr.getStatus().freshnessState, "fresh");

    // Trigger loop step -> refresh -> snapshot #2 confirmed
    const loopTimer1 = Array.from(timers.entries()).find(([, t]) => t.ms === 10);
    timers.delete(loopTimer1[0]);
    await loopTimer1[1].fn();
    await flush();
    assert.equal(snapCalls, 2);
    assert.equal(mgr.getStatus().connectionState, "connected");

    // Trigger loop step -> 503 -> degraded_polling retaining snapshot
    const loopTimer2 = Array.from(timers.entries()).find(([, t]) => t.ms === 10);
    timers.delete(loopTimer2[0]);
    await loopTimer2[1].fn();
    await flush();
    assert.equal(mgr.getStatus().connectionState, "degraded_polling");
    assert.equal(mgr.getStatus().retainedSnapshot, true);

    // Advance clock > 60s -> freshness becomes delayed
    clockMs += 65_000;
    assert.equal(mgr.evaluateFreshness(), "delayed");
    assert.equal(mgr.getStatus().freshnessState, "delayed");

    // Reconnect -> resync -> snapshot #3 confirmed -> then immediate next step hits 403 -> revoked
    const ok = await mgr.reconnect();
    await flush();
    assert.equal(ok, true);
    assert.equal(snapCalls, 3);
    assert.equal(revokedCode, "REALTIME_FORBIDDEN");
    assert.equal(mgr.getStatus().connectionState, "revoked");
    assert.equal(mgr.getStatus().freshnessState, "cleared");
    mgr.stop();
  });
});
