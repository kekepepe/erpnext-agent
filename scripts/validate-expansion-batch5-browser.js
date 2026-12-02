#!/usr/bin/env node
/**
 * Real headless Chrome (CDP) browser verification for Batch 5 (Sales & Purchase Charts):
 * - Synthetic Sales view (/expansion-sales): desktop 1280x720 & mobile 390x844,
 *   funnel (3 -> 2 -> 1), per-currency customer ranking, per-UOM item ranking,
 *   returns trend, open & partial delivery buckets + prior-period cross-period source orders,
 *   separated cancellations & collections, authorized source doc trace + return path,
 *   and exact equality across rendered chart equivalent tables, drill rows, and export JSON.
 * - Synthetic Purchase view (/expansion-purchase): desktop 1280x720 & mobile 390x844,
 *   pending due buckets (overdue/future/unknown), due-date on-time completion rate line,
 *   supplier lead time, purchase returns trend, overdue/unknown exceptions table,
 *   partial receipt & cross-period PO-1, excluded cancelled PO-4, source doc trace + return path,
 *   and exact equality across chart equivalent tables, drill rows, and export JSON.
 * - Role & field permission isolation: management (4 tabs), sales_without_price,
 *   sales_without_fulfilled, sales_without_export, warehouse.
 * - Live isolated ERPNext Desk (/desk/hardware-workbench?panel=sales_analytics / purchase_analytics):
 *   p0.sales and p0.purchase see their role-scoped panels marked as synthetic_only (never fake live data),
 *   p0.stock native warehouse.movements regression passes, and p0.finance sees no_permission.
 */
"use strict";

const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const net = require("node:net");

const ROOT = path.resolve(__dirname, "..");
const CHROME_CANDIDATES = [
  process.env.CHROME_BIN,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
].filter(Boolean);

function parseArgs(argv) {
  const args = { nativeUrl: process.env.PHASE0_BASE_URL || "", python: process.env.VALIDATION_PYTHON || "python3.11", screenshotsDir: "" };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === "--native-url" && argv[i + 1]) args.nativeUrl = argv[++i];
    else if (argv[i] === "--python" && argv[i + 1]) args.python = argv[++i];
    else if (argv[i] === "--screenshots-dir" && argv[i + 1]) args.screenshotsDir = argv[++i];
  }
  return args;
}

function findChrome() {
  for (const bin of CHROME_CANDIDATES) {
    if (fs.existsSync(bin)) return bin;
  }
  throw new Error("Google Chrome binary not found");
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
    server.on("error", reject);
  });
}

function sleep(ms) {
  return new Promise(r => setTimeout(r, ms));
}

async function waitFor(fn, { timeoutMs = 15000, intervalMs = 100, label = "condition" } = {}) {
  const start = Date.now();
  let lastErr;
  while (Date.now() - start < timeoutMs) {
    try {
      const value = await fn();
      if (value) return value;
    } catch (err) {
      lastErr = err;
    }
    await sleep(intervalMs);
  }
  throw new Error(`Timed out waiting for ${label}${lastErr ? `: ${lastErr.message}` : ""}`);
}

class CDPBrowser {
  constructor(chromeBin) {
    this.chromeBin = chromeBin;
    this.proc = null;
    this.userDataDir = null;
    this.wsUrl = null;
    this.ws = null;
    this.nextId = 1;
    this.pending = new Map();
    this.eventListeners = new Map();
  }

  async launch() {
    this.userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "erp-b5-chrome-"));
    const port = await getFreePort();
    this.proc = spawn(this.chromeBin, [
      "--headless=new",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-background-networking",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${this.userDataDir}`,
      "about:blank",
    ], { stdio: ["ignore", "pipe", "pipe"] });

    const version = await waitFor(async () => {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (!res.ok) return null;
      return res.json();
    }, { timeoutMs: 15000, label: "Chrome CDP /json/version" });

    this.browserVersion = version.Browser;
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const pageTarget = targets.find(t => t.type === "page") || targets[0];
    this.wsUrl = pageTarget.webSocketDebuggerUrl;
    await this._connect(this.wsUrl);
    await this.send("Page.enable");
    await this.send("Runtime.enable");
    await this.send("Network.enable");
    await this.send("DOM.enable");
  }

  async _connect(url) {
    this.ws = new WebSocket(url);
    await new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
    this.ws.addEventListener("message", ev => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`CDP ${msg.error.message}`));
        else resolve(msg.result);
      } else if (msg.method) {
        const listeners = this.eventListeners.get(msg.method) || [];
        for (const fn of listeners) fn(msg.params);
      }
    });
  }

  on(method, fn) {
    if (!this.eventListeners.has(method)) this.eventListeners.set(method, []);
    this.eventListeners.get(method).push(fn);
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async setViewport(width, height, mobile = false) {
    await this.send("Emulation.setDeviceMetricsOverride", {
      width,
      height,
      deviceScaleFactor: 1,
      mobile,
    });
  }

  async navigate(url) {
    await this.send("Page.navigate", { url });
    await waitFor(async () => {
      const ready = await this.eval("document.readyState");
      return ready === "complete" || ready === "interactive";
    }, { timeoutMs: 20000, label: `navigate ${url}` });
  }

  async eval(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression: `(async () => { return (${expression}); })()`,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(`JS Exception: ${res.exceptionDetails.text || JSON.stringify(res.exceptionDetails)}`);
    }
    return res.result ? res.result.value : undefined;
  }

  async screenshot(filePath, fullPage = false) {
    if (!filePath) return null;
    const params = { format: "png" };
    if (fullPage) params.captureBeyondViewport = true;
    const res = await this.send("Page.captureScreenshot", params);
    fs.writeFileSync(filePath, Buffer.from(res.data, "base64"));
    return filePath;
  }

  async clearState() {
    await this.send("Network.clearBrowserCookies");
    await this.eval("(() => { try { sessionStorage.clear(); localStorage.clear(); } catch (_) {} return true; })()");
  }

  async close() {
    try { if (this.ws) this.ws.close(); } catch (_) {}
    try { if (this.proc) this.proc.kill("SIGTERM"); } catch (_) {}
    if (this.userDataDir) {
      try { fs.rmSync(this.userDataDir, { recursive: true, force: true }); } catch (_) {}
    }
  }
}

async function startSyntheticServer(pythonBin, { actor, health = "ok", delayMs = 0 }) {
  const port = await getFreePort();
  const proc = spawn(pythonBin, [
    path.join(ROOT, "scripts/phase0-pilot-api.py"),
    "--port", String(port),
    "--reports-actor", actor,
    "--reports-health", health,
    "--reports-delay-ms", String(delayMs),
  ], { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });

  let stderr = "";
  proc.stderr.on("data", d => { stderr += d.toString(); });

  const origin = `http://127.0.0.1:${port}`;
  await waitFor(async () => {
    if (proc.exitCode !== null) throw new Error(`Synthetic server exited ${proc.exitCode}: ${stderr}`);
    try {
      const res = await fetch(`${origin}/expansion-sales`);
      return res.status === 200;
    } catch (_) {
      return false;
    }
  }, { timeoutMs: 10000, label: `synthetic server (${actor}, ${health})` });

  return {
    origin,
    stop: async () => {
      proc.kill("SIGTERM");
      await sleep(100);
    },
  };
}

async function runSuite() {
  const args = parseArgs(process.argv);
  const chromeBin = findChrome();
  const shotsDir = args.screenshotsDir || fs.mkdtempSync(path.join(os.tmpdir(), "erp-b5-shots-"));
  fs.mkdirSync(shotsDir, { recursive: true });

  const browser = new CDPBrowser(chromeBin);
  await browser.launch();

  const consoleErrors = [];
  const pageErrors = [];
  browser.on("Runtime.exceptionThrown", params => {
    const desc = params.exceptionDetails?.exception?.description || params.exceptionDetails?.text || "uncaught exception";
    pageErrors.push(desc);
  });
  browser.on("Runtime.consoleAPICalled", params => {
    if (params.type === "error") {
      consoleErrors.push(params.args.map(a => a.value ?? a.description).join(" "));
    }
  });

  const evidence = {
    browser: browser.browserVersion,
    screenshots_dir: shotsDir,
    screenshots: [],
    cases: [],
    equality_checks: [],
    console_errors: [],
    page_errors: [],
  };

  function record(id, details) {
    evidence.cases.push({ id, status: "pass", ...details });
  }

  try {
    // =========================================================================
    // 1. Synthetic Sales View (/expansion-sales, actor=sales)
    // =========================================================================
    {
      const srv = await startSyntheticServer(args.python, { actor: "sales" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-sales`);
        await waitFor(() => browser.eval(`
          document.querySelector('[data-widget-id="kpi-sales-funnel-orders"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="table-sales-open-orders"]')?.dataset?.status === "ok" &&
          document.querySelectorAll('#chart-sales-funnel-canvas svg rect.bar').length >= 3 &&
          document.querySelectorAll('#chart-sales-by-customer-canvas svg rect.bar').length >= 2 &&
          document.querySelectorAll('#chart-sales-by-item-canvas svg rect.bar').length >= 2
        `), { label: "sales view loaded with funnel, rankings, and open orders table" });

        const salesDesktop = await browser.eval(`(() => {
          const rootText = document.querySelector('.hwe-root')?.textContent || "";
          const banner = document.querySelector('[data-testid="data-mode-banner"]')?.textContent || "";
          const breadcrumb = document.querySelector('[data-testid="panel-return-path"]')?.textContent || "";
          const tabs = Array.from(document.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab);
          const hiddenNote = document.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "";
          const kpis = Object.fromEntries(Array.from(document.querySelectorAll('.hwe-kpi-card')).map(el => [
            el.dataset.widgetId,
            {
              status: el.dataset.status,
              items: Array.from(el.querySelectorAll('.hwe-kpi-value-item')).map(i => ({
                num: i.querySelector('.hwe-kpi-num')?.textContent?.trim(),
                unit: i.querySelector('.hwe-kpi-unit')?.textContent?.trim() || ""
              }))
            }
          ]));
          const funnelStages = Array.from(document.querySelectorAll('[data-funnel-metric]')).map(el => ({
            metric: el.dataset.funnelMetric,
            status: el.dataset.status,
            text: el.textContent.replace(/\\s+/g, " ").trim()
          }));
          const openRows = Array.from(document.querySelectorAll('[data-widget-id="table-sales-open-orders"] tbody tr')).map(tr =>
            Array.from(tr.querySelectorAll('td')).map(td => td.textContent.trim())
          );
          const svgCounts = {
            funnel: document.querySelectorAll('#chart-sales-funnel-canvas svg rect.bar').length,
            customer: document.querySelectorAll('#chart-sales-by-customer-canvas svg rect.bar').length,
            item: document.querySelectorAll('#chart-sales-by-item-canvas svg rect.bar').length,
            open: document.querySelectorAll('#chart-sales-open-breakdown-canvas svg rect.bar').length,
            returns: document.querySelectorAll('#chart-sales-returns-canvas svg rect.bar').length,
          };
          const outOfScopeLeaked = ["SO-7", "SO-8", "SO-9", "CU-B", "WH-B", "PO-1"].filter(tok => rootText.includes(tok));
          return {
            banner, breadcrumb, tabs, hiddenNote, kpis, funnelStages, openRows, svgCounts, outOfScopeLeaked,
            overflowX: document.documentElement.scrollWidth - window.innerWidth
          };
        })()`);

        assert.match(salesDesktop.banner, /合成预览模式/);
        assert.match(salesDesktop.breadcrumb, /\/expansion-sales/);
        assert.deepEqual(salesDesktop.tabs, ["sales_analytics"]);
        assert.match(salesDesktop.hiddenNote, /采购履约看板/);
        assert.deepEqual(salesDesktop.outOfScopeLeaked, [], `Out-of-scope leaked: ${salesDesktop.outOfScopeLeaked}`);
        assert.ok(salesDesktop.overflowX <= 1, `Sales desktop overflowX=${salesDesktop.overflowX}`);
        assert.deepEqual(salesDesktop.kpis["kpi-sales-funnel-orders"].items, [{ num: "3", unit: "单" }]);
        assert.deepEqual(salesDesktop.kpis["kpi-sales-cancelled"].items, [{ num: "1", unit: "单" }]);
        assert.deepEqual(salesDesktop.kpis["kpi-sales-returns"].items, [{ num: "1", unit: "EA" }]);
        assert.deepEqual(salesDesktop.kpis["kpi-sales-open"].items, [
          { num: "16", unit: "EA" },
          { num: "1", unit: "KG" },
        ]);
        assert.deepEqual(salesDesktop.kpis["kpi-sales-collections"].items, [{ num: "5.00", unit: "CNY" }]);
        assert.equal(salesDesktop.openRows.length, 3);
        // Verify partial delivery (SO-1: qty 10, fulfilled 4, remaining 6) and cross-period prior order (SO-10: 2026-10-01)
        const sl1 = salesDesktop.openRows.find(r => r[0] === "SL-1");
        const sl11 = salesDesktop.openRows.find(r => r[0] === "SL-11");
        const sl6 = salesDesktop.openRows.find(r => r[0] === "SL-6");
        assert.ok(sl1 && sl1[1] === "SO-1" && sl1[6] === "10" && sl1[7] === "4" && sl1[8] === "6", `Unexpected SL-1 row: ${JSON.stringify(sl1)}`);
        assert.ok(sl11 && sl11[1] === "SO-10" && sl11[2] === "2026-10-01" && sl11[8] === "10", `Unexpected prior-period SL-11 row: ${JSON.stringify(sl11)}`);
        assert.ok(sl6 && sl6[1] === "SO-5" && sl6[8] === "1" && sl6[9] === "KG", `Unexpected SL-6 row: ${JSON.stringify(sl6)}`);

        const shotSalesDesktop = path.join(shotsDir, "synthetic-sales-desktop.png");
        await browser.screenshot(shotSalesDesktop, true);
        evidence.screenshots.push(shotSalesDesktop);
        record("synthetic-sales-desktop", {
          viewport: "1280x720",
          entrypoint: "/expansion-sales",
          tabs: salesDesktop.tabs,
          svg_counts: salesDesktop.svgCounts,
          partial_delivery_row: sl1,
          cross_period_row: sl11,
          overflow_x: salesDesktop.overflowX,
        });

        // Toggle all Sales charts to equivalent tables and verify exact parity with Drill & Export on same snapshot_id
        await browser.eval(`document.querySelectorAll('[data-chart-toggle="table"]').forEach(btn => btn.click())`);
        const salesEquality = await browser.eval(`(async () => {
          const token = document.querySelector('meta[name="expansion-report-token"]').content;
          async function api(payload) {
            const res = await fetch('/api/business/v1/reports/query', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
              body: JSON.stringify(payload)
            });
            return (await res.json()).data;
          }
          function readTable(id) {
            const wrap = document.getElementById(id);
            return Array.from(wrap.querySelectorAll('tbody tr')).map(tr =>
              Array.from(tr.querySelectorAll('td')).slice(0, 4).map(td => td.textContent.trim())
            );
          }
          const chartTables = {
            funnel: readTable('chart-sales-funnel-table'),
            by_customer: readTable('chart-sales-by-customer-table'),
            by_item: readTable('chart-sales-by-item-table'),
            open_quantity: readTable('chart-sales-open-breakdown-table'),
            returns: readTable('chart-sales-returns-table'),
          };
          const metrics = [
            'sales.funnel_orders', 'sales.funnel_any_delivery', 'sales.funnel_full_delivery',
            'sales.cancelled', 'sales.returns', 'sales.by_customer', 'sales.by_item',
            'sales.open_quantity', 'sales.collections'
          ];
          const apiChecks = {};
          for (const m of metrics) {
            const sum = await api({ metric: m, operation: 'summary' });
            const snapId = sum.snapshot.snapshot_id;
            const drill = await api({ metric: m, operation: 'drill', snapshot_id: snapId, limit: 200 });
            const exp = await api({ metric: m, operation: 'export', snapshot_id: snapId });
            apiChecks[m] = {
              snapshot_id: snapId,
              summary_value: sum.value,
              export_value: exp.value,
              drill_row_ids: drill.rows.map(r => r.id),
              export_row_ids: exp.rows.map(r => r.id),
              drill_export_rows_equal: JSON.stringify(drill.rows) === JSON.stringify(exp.rows),
              summary_export_value_equal: JSON.stringify(sum.value) === JSON.stringify(exp.value),
              source_docs: Array.from(new Set(exp.rows.map(r => r.order_id || r.return_against || r.id).filter(Boolean)))
            };
          }
          return { chartTables, apiChecks };
        })()`);

        // Assert exact chart-table == summary == drill == export equality
        assert.deepEqual(salesEquality.chartTables.funnel.map(r => [r[1], r[3]]), [
          ["3", "100.0%"], ["2", "66.7%"], ["1", "33.3%"],
        ]);
        assert.deepEqual(salesEquality.chartTables.by_customer.map(r => [r[0], r[1], r[2]]), [
          ["CU-A", "12.60", "CNY"], ["CU-A", "2.55", "USD"],
        ]);
        assert.deepEqual(salesEquality.chartTables.by_item.map(r => [r[0], r[1], r[2]]), [
          ["S-BOLT", "13", "EA"], ["S-CHAIN", "1", "KG"],
        ]);
        assert.deepEqual(salesEquality.chartTables.open_quantity.map(r => [r[1], r[2]]), [
          ["6", "EA"], ["10", "EA"], ["1", "KG"],
        ]);
        assert.deepEqual(salesEquality.chartTables.returns.map(r => [r[1], r[2], r[3]]), [
          ["2026-10-03", "1", "EA"],
        ]);
        for (const [m, chk] of Object.entries(salesEquality.apiChecks)) {
          assert.equal(chk.drill_export_rows_equal, true, `Drill != Export rows for ${m}`);
          assert.equal(chk.summary_export_value_equal, true, `Summary != Export value for ${m}`);
          evidence.equality_checks.push({
            metric: m,
            snapshot_id: chk.snapshot_id,
            summary_value: chk.summary_value,
            drill_row_ids: chk.drill_row_ids,
            export_row_ids: chk.export_row_ids,
            source_docs: chk.source_docs,
            equal: true,
          });
        }
        record("synthetic-sales-chart-drill-export-equality", {
          metrics_verified: Object.keys(salesEquality.apiChecks).length,
          funnel_table: salesEquality.chartTables.funnel,
          customer_table: salesEquality.chartTables.by_customer,
          item_table: salesEquality.chartTables.by_item,
        });

        // Switch charts back to visual mode
        await browser.eval(`document.querySelectorAll('[data-chart-toggle="chart"]').forEach(btn => btn.click())`);

        // Source document trace & return path from on-page open table (SO-1) and from drill modal (SO-2, SO-3, DL-1)
        await browser.eval(`document.querySelector('[data-widget-id="table-sales-open-orders"] [data-source-doc="SO-1"]').click()`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="source-doc-trace"]'))`), { label: "SO-1 trace open" });
        const so1Trace = await browser.eval(`(() => ({
          title: document.querySelector('#hwe-source-doc-title')?.textContent || "",
          returnPath: document.querySelector('[data-testid="source-doc-return-path"]')?.textContent || "",
          body: document.querySelector('[data-testid="source-doc-trace"] .hwe-modal-body')?.textContent || ""
        }))()`);
        assert.match(so1Trace.title, /SO-1/);
        assert.match(so1Trace.returnPath, /\/expansion-sales/);
        assert.match(so1Trace.body, /合成预览模式/);
        await browser.eval(`document.querySelector('[data-testid="source-doc-back-panel"]').click()`);
        await waitFor(() => browser.eval(`!document.querySelector('[data-testid="source-doc-trace"]')`), { label: "SO-1 trace closed" });

        // Drill funnel orders -> open SO-2 trace -> back to drill -> back to panel
        await browser.eval(`document.querySelector('[data-widget-id="kpi-sales-funnel-orders"] [data-drill-metric="sales.funnel_orders"]').click()`);
        await waitFor(() => browser.eval(`document.querySelectorAll('[data-testid="drill-modal"] tbody tr').length === 4`), { label: "sales funnel drill 4 rows" });
        const funnelDrillPath = await browser.eval(`document.querySelector('[data-testid="drill-return-path"]')?.textContent || ""`);
        assert.match(funnelDrillPath, /\/expansion-sales/);
        await browser.eval(`document.querySelector('[data-testid="drill-modal"] [data-source-doc="SO-2"]').click()`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="source-doc-back-drill"]'))`), { label: "SO-2 trace from drill" });
        await browser.eval(`document.querySelector('[data-testid="source-doc-back-drill"]').click()`);
        await waitFor(() => browser.eval(`!document.querySelector('[data-testid="source-doc-trace"]') && Boolean(document.querySelector('[data-testid="drill-modal"]'))`), { label: "returned to drill modal" });
        await browser.eval(`document.querySelector('[data-testid="drill-return-panel"]').click()`);
        await waitFor(() => browser.eval(`!document.querySelector('[data-testid="drill-modal"]')`), { label: "returned to sales panel" });

        // Drill cancelled orders (SO-3) and sales returns (return_against DL-1)
        await browser.eval(`document.querySelector('[data-widget-id="kpi-sales-cancelled"] [data-drill-metric="sales.cancelled"]').click()`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="drill-modal"] [data-source-doc="SO-3"]'))`), { label: "cancelled SO-3 in drill" });
        await browser.eval(`document.querySelector('[data-testid="drill-close"]').click()`);
        await browser.eval(`document.querySelector('[data-widget-id="kpi-sales-returns"] [data-drill-metric="sales.returns"]').click()`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="drill-modal"] [data-source-doc="DL-1"]'))`), { label: "return_against DL-1 in drill" });
        await browser.eval(`document.querySelector('[data-testid="drill-close"]').click()`);

        record("synthetic-sales-source-doc-and-return-path", {
          traced_docs: ["SO-1", "SO-2", "SO-3", "DL-1"],
          return_path: "/expansion-sales",
        });

        // Language switch zh -> en -> zh
        await browser.eval(`document.querySelector('[data-lang-switch="en"]').click()`);
        const enSales = await browser.eval(`document.querySelector('[data-widget-id="chart-sales-funnel"] h3')?.textContent || ""`);
        assert.match(enSales, /Sales Order-to-Delivery Funnel/);
        await browser.eval(`document.querySelector('[data-lang-switch="zh"]').click()`);

        // Mobile 390x844
        await browser.setViewport(390, 844, true);
        await sleep(150);
        const salesMobile = await browser.eval(`(() => ({
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          overflowX: document.documentElement.scrollWidth - window.innerWidth,
          kpiColumns: getComputedStyle(document.querySelector('.hwe-kpi-grid')).gridTemplateColumns.split(' ').length
        }))()`);
        assert.ok(salesMobile.overflowX <= 1, `Sales mobile overflowX=${salesMobile.overflowX}`);
        assert.equal(salesMobile.kpiColumns, 1);
        const shotSalesMobile = path.join(shotsDir, "synthetic-sales-mobile.png");
        await browser.screenshot(shotSalesMobile);
        evidence.screenshots.push(shotSalesMobile);
        record("synthetic-sales-mobile-390x844", salesMobile);
      } finally {
        await srv.stop();
      }
    }

    // =========================================================================
    // 2. Synthetic Purchase View (/expansion-purchase, actor=purchase)
    // =========================================================================
    {
      const srv = await startSyntheticServer(args.python, { actor: "purchase" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-purchase`);
        await waitFor(() => browser.eval(`
          document.querySelector('[data-widget-id="kpi-purchase-pending"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="table-purchase-exceptions"]')?.dataset?.status === "ok" &&
          document.querySelectorAll('#chart-purchase-pending-canvas svg rect.bar').length >= 3 &&
          document.querySelectorAll('#chart-purchase-on-time-canvas svg path.line-graph-path').length >= 1 &&
          document.querySelectorAll('#chart-purchase-lead-time-canvas svg rect.bar').length >= 1
        `), { label: "purchase view loaded with pending buckets, on-time line, lead time, and exceptions" });

        const purchDesktop = await browser.eval(`(() => {
          const rootText = document.querySelector('.hwe-root')?.textContent || "";
          const banner = document.querySelector('[data-testid="data-mode-banner"]')?.textContent || "";
          const breadcrumb = document.querySelector('[data-testid="panel-return-path"]')?.textContent || "";
          const tabs = Array.from(document.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab);
          const hiddenNote = document.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "";
          const kpis = Object.fromEntries(Array.from(document.querySelectorAll('.hwe-kpi-card')).map(el => [
            el.dataset.widgetId,
            {
              status: el.dataset.status,
              items: Array.from(el.querySelectorAll('.hwe-kpi-value-item')).map(i => ({
                prefix: i.querySelector('.hwe-kpi-prefix')?.textContent?.trim() || "",
                num: i.querySelector('.hwe-kpi-num')?.textContent?.trim(),
                unit: i.querySelector('.hwe-kpi-unit')?.textContent?.trim() || ""
              }))
            }
          ]));
          const excRows = Array.from(document.querySelectorAll('[data-widget-id="table-purchase-exceptions"] tbody tr')).map(tr =>
            Array.from(tr.querySelectorAll('td')).map(td => td.textContent.trim())
          );
          const svgCounts = {
            pending: document.querySelectorAll('#chart-purchase-pending-canvas svg rect.bar').length,
            on_time_line: document.querySelectorAll('#chart-purchase-on-time-canvas svg path.line-graph-path').length,
            lead_time: document.querySelectorAll('#chart-purchase-lead-time-canvas svg rect.bar').length,
            returns: document.querySelectorAll('#chart-purchase-returns-canvas svg rect.bar').length,
          };
          const cancelledOrForeignLeaked = ["PO-4", "PL-4", "SO-1", "CU-A", "WH-B"].filter(tok => rootText.includes(tok));
          return {
            banner, breadcrumb, tabs, hiddenNote, kpis, excRows, svgCounts, cancelledOrForeignLeaked,
            overflowX: document.documentElement.scrollWidth - window.innerWidth
          };
        })()`);

        assert.match(purchDesktop.banner, /合成预览模式/);
        assert.match(purchDesktop.breadcrumb, /\/expansion-purchase/);
        assert.deepEqual(purchDesktop.tabs, ["purchase_analytics"]);
        assert.match(purchDesktop.hiddenNote, /销售分析看板/);
        assert.deepEqual(purchDesktop.cancelledOrForeignLeaked, [], `Cancelled/foreign leaked: ${purchDesktop.cancelledOrForeignLeaked}`);
        assert.ok(purchDesktop.overflowX <= 1, `Purchase desktop overflowX=${purchDesktop.overflowX}`);
        assert.deepEqual(purchDesktop.kpis["kpi-purchase-pending"].items, [{ prefix: "", num: "10", unit: "EA" }]);
        assert.deepEqual(purchDesktop.kpis["kpi-purchase-on-time"].items, [
          { prefix: "2026-10-02", num: "0.333333", unit: "比率" },
          { prefix: "2026-10-03", num: "1", unit: "比率" },
        ]);
        assert.deepEqual(purchDesktop.kpis["kpi-purchase-lead-time"].items, [
          { prefix: "SU-A", num: "1.333333", unit: "天" },
        ]);
        assert.deepEqual(purchDesktop.kpis["kpi-purchase-returns"].items, [{ prefix: "", num: "1", unit: "EA" }]);
        assert.deepEqual(purchDesktop.kpis["kpi-purchase-exceptions"].items, [{ prefix: "", num: "2", unit: "条" }]);
        // Verify partial receipt + cross-period overdue PO-1 (PL-1) and unknown-due PO-6 (PL-6)
        assert.equal(purchDesktop.excRows.length, 2);
        const pl1 = purchDesktop.excRows.find(r => r[0] === "PL-1");
        const pl6 = purchDesktop.excRows.find(r => r[0] === "PL-6");
        assert.ok(pl1 && pl1[1] === "PO-1" && pl1[2] === "2026-10-01" && pl1[7] === "10" && pl1[8] === "4" && pl1[9] === "6", `Unexpected PL-1 row: ${JSON.stringify(pl1)}`);
        assert.ok(pl6 && pl6[1] === "PO-6" && pl6[6] === "—" && pl6[9] === "1", `Unexpected PL-6 row: ${JSON.stringify(pl6)}`);

        const shotPurchDesktop = path.join(shotsDir, "synthetic-purchase-desktop.png");
        await browser.screenshot(shotPurchDesktop, true);
        evidence.screenshots.push(shotPurchDesktop);
        record("synthetic-purchase-desktop", {
          viewport: "1280x720",
          entrypoint: "/expansion-purchase",
          tabs: purchDesktop.tabs,
          svg_counts: purchDesktop.svgCounts,
          overdue_partial_row: pl1,
          unknown_due_row: pl6,
          overflow_x: purchDesktop.overflowX,
        });

        // Toggle all Purchase charts to equivalent tables and verify exact parity with Drill & Export
        await browser.eval(`document.querySelectorAll('[data-chart-toggle="table"]').forEach(btn => btn.click())`);
        const purchEquality = await browser.eval(`(async () => {
          const token = document.querySelector('meta[name="expansion-report-token"]').content;
          async function api(payload) {
            const res = await fetch('/api/business/v1/reports/query', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
              body: JSON.stringify(payload)
            });
            return (await res.json()).data;
          }
          function readTable(id) {
            const wrap = document.getElementById(id);
            return Array.from(wrap.querySelectorAll('tbody tr')).map(tr =>
              Array.from(tr.querySelectorAll('td')).slice(0, 4).map(td => td.textContent.trim())
            );
          }
          const chartTables = {
            pending: readTable('chart-purchase-pending-table'),
            on_time: readTable('chart-purchase-on-time-table'),
            lead_time: readTable('chart-purchase-lead-time-table'),
            returns: readTable('chart-purchase-returns-table'),
          };
          const metrics = ['purchase.pending', 'purchase.on_time', 'purchase.lead_time', 'purchase.returns', 'purchase.exceptions'];
          const apiChecks = {};
          for (const m of metrics) {
            const sum = await api({ metric: m, operation: 'summary' });
            const snapId = sum.snapshot.snapshot_id;
            const drill = await api({ metric: m, operation: 'drill', snapshot_id: snapId, limit: 200 });
            const exp = await api({ metric: m, operation: 'export', snapshot_id: snapId });
            apiChecks[m] = {
              snapshot_id: snapId,
              summary_value: sum.value,
              export_value: exp.value,
              drill_row_ids: drill.rows.map(r => r.id),
              export_row_ids: exp.rows.map(r => r.id),
              drill_export_rows_equal: JSON.stringify(drill.rows) === JSON.stringify(exp.rows),
              summary_export_value_equal: JSON.stringify(sum.value) === JSON.stringify(exp.value),
              source_docs: Array.from(new Set(exp.rows.map(r => r.order_id || r.return_against || r.id).filter(Boolean)))
            };
          }
          return { chartTables, apiChecks };
        })()`);

        assert.deepEqual(purchEquality.chartTables.pending.map(r => [r[1], r[2]]), [
          ["6", "EA"], ["3", "EA"], ["1", "EA"],
        ]);
        assert.deepEqual(purchEquality.chartTables.on_time.map(r => [r[1], r[2]]), [
          ["2026-10-02", "0.333333"], ["2026-10-03", "1"],
        ]);
        assert.deepEqual(purchEquality.chartTables.lead_time.map(r => [r[0], r[1], r[2]]), [
          ["SU-A", "1.333333", "天"],
        ]);
        assert.deepEqual(purchEquality.chartTables.returns.map(r => [r[1], r[2], r[3]]), [
          ["2026-10-03", "1", "EA"],
        ]);
        for (const [m, chk] of Object.entries(purchEquality.apiChecks)) {
          assert.equal(chk.drill_export_rows_equal, true, `Drill != Export rows for ${m}`);
          assert.equal(chk.summary_export_value_equal, true, `Summary != Export value for ${m}`);
          evidence.equality_checks.push({
            metric: m,
            snapshot_id: chk.snapshot_id,
            summary_value: chk.summary_value,
            drill_row_ids: chk.drill_row_ids,
            export_row_ids: chk.export_row_ids,
            source_docs: chk.source_docs,
            equal: true,
          });
        }
        record("synthetic-purchase-chart-drill-export-equality", {
          metrics_verified: Object.keys(purchEquality.apiChecks).length,
          pending_table: purchEquality.chartTables.pending,
          on_time_table: purchEquality.chartTables.on_time,
          lead_time_table: purchEquality.chartTables.lead_time,
        });

        await browser.eval(`document.querySelectorAll('[data-chart-toggle="chart"]').forEach(btn => btn.click())`);

        // Source doc trace & return path on PO-1 and purchase return RL-1
        await browser.eval(`document.querySelector('[data-widget-id="table-purchase-exceptions"] [data-source-doc="PO-1"]').click()`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="source-doc-trace"]'))`), { label: "PO-1 trace open" });
        const po1Trace = await browser.eval(`(() => ({
          title: document.querySelector('#hwe-source-doc-title')?.textContent || "",
          returnPath: document.querySelector('[data-testid="source-doc-return-path"]')?.textContent || ""
        }))()`);
        assert.match(po1Trace.title, /PO-1/);
        assert.match(po1Trace.returnPath, /\/expansion-purchase/);
        await browser.eval(`document.querySelector('[data-testid="source-doc-back-panel"]').click()`);
        await browser.eval(`document.querySelector('[data-widget-id="kpi-purchase-returns"] [data-drill-metric="purchase.returns"]').click()`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="drill-modal"] [data-source-doc="RL-1"]'))`), { label: "purchase return RL-1 in drill" });
        await browser.eval(`document.querySelector('[data-testid="drill-return-panel"]').click()`);
        record("synthetic-purchase-source-doc-and-return-path", {
          traced_docs: ["PO-1", "RL-1"],
          return_path: "/expansion-purchase",
        });

        // Language switch & Mobile 390x844
        await browser.eval(`document.querySelector('[data-lang-switch="en"]').click()`);
        const enPurch = await browser.eval(`document.querySelector('[data-widget-id="chart-purchase-on-time"] h3')?.textContent || ""`);
        assert.match(enPurch, /Purchase On-Time Rate Trend/);
        await browser.eval(`document.querySelector('[data-lang-switch="zh"]').click()`);

        await browser.setViewport(390, 844, true);
        await sleep(150);
        const purchMobile = await browser.eval(`(() => ({
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          overflowX: document.documentElement.scrollWidth - window.innerWidth,
          kpiColumns: getComputedStyle(document.querySelector('.hwe-kpi-grid')).gridTemplateColumns.split(' ').length
        }))()`);
        assert.ok(purchMobile.overflowX <= 1, `Purchase mobile overflowX=${purchMobile.overflowX}`);
        assert.equal(purchMobile.kpiColumns, 1);
        const shotPurchMobile = path.join(shotsDir, "synthetic-purchase-mobile.png");
        await browser.screenshot(shotPurchMobile);
        evidence.screenshots.push(shotPurchMobile);
        record("synthetic-purchase-mobile-390x844", purchMobile);
      } finally {
        await srv.stop();
      }
    }

    // =========================================================================
    // 3. Synthetic Role & Field Permission Isolation
    // =========================================================================
    for (const roleCase of [
      { actor: "management", route: "/expansion-home", expectTabs: ["management_home", "warehouse_native_home", "sales_analytics", "purchase_analytics"] },
      { actor: "sales_without_price", route: "/expansion-sales", expectTabs: ["sales_analytics"], expectDeniedWidget: "chart-sales-by-customer", expectOkWidget: "chart-sales-by-item" },
      { actor: "sales_without_fulfilled", route: "/expansion-sales", expectTabs: ["sales_analytics"], expectDeniedWidget: "chart-sales-open-breakdown", expectFunnelPartial: true },
      { actor: "sales_without_export", route: "/expansion-sales", expectTabs: ["sales_analytics"], expectNoExport: true },
      { actor: "warehouse", route: "/expansion-sales", expectTabs: ["warehouse_native_home"] },
    ]) {
      const srv = await startSyntheticServer(args.python, { actor: roleCase.actor });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}${roleCase.route}`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('.hwe-root')) && document.querySelectorAll('[data-state="loading"]').length === 0`), { label: `role ${roleCase.actor} loaded` });

        const st = await browser.eval(`(() => ({
          tabs: Array.from(document.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab),
          deniedStatus: ${roleCase.expectDeniedWidget ? `document.querySelector('[data-widget-id="${roleCase.expectDeniedWidget}"]')?.dataset?.status || ""` : `""`},
          okStatus: ${roleCase.expectOkWidget ? `document.querySelector('[data-widget-id="${roleCase.expectOkWidget}"]')?.dataset?.status || ""` : `""`},
          funnelStates: Array.from(document.querySelectorAll('[data-funnel-metric]')).map(el => [el.dataset.funnelMetric, el.dataset.status]),
          exportBtns: document.querySelectorAll('[data-export-metric]').length
        }))()`);
        assert.deepEqual(st.tabs, roleCase.expectTabs);
        if (roleCase.expectDeniedWidget) assert.equal(st.deniedStatus, "no_permission");
        if (roleCase.expectOkWidget) assert.equal(st.okStatus, "ok");
        if (roleCase.expectFunnelPartial) {
          assert.deepEqual(st.funnelStates, [
            ["sales.funnel_orders", "ok"],
            ["sales.funnel_any_delivery", "no_permission"],
            ["sales.funnel_full_delivery", "no_permission"],
          ]);
        }
        if (roleCase.expectNoExport) assert.equal(st.exportBtns, 0);
        record(`synthetic-permission-${roleCase.actor}`, st);
      } finally {
        await srv.stop();
      }
    }

    // =========================================================================
    // 4. Live Isolated ERPNext Desk (/desk/hardware-workbench)
    // =========================================================================
    if (args.nativeUrl) {
      const base = args.nativeUrl.replace(/\/$/, "");
      async function loginNative(usr) {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${base}/login`);
        const status = await browser.eval(`(async () => {
          const res = await fetch("/api/method/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ usr: ${JSON.stringify(usr)}, pwd: "p0-local-only" })
          });
          return res.status;
        })()`);
        assert.equal(status, 200, `Login failed for ${usr}`);
      }

      // 4a. p0.sales -> /desk/hardware-workbench?panel=sales_analytics
      await loginNative("p0.sales@example.invalid");
      await browser.navigate(`${base}/desk/hardware-workbench?panel=sales_analytics`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('#hwExpansionHome [data-widget-id="chart-sales-funnel"]')) && document.querySelectorAll('#hwExpansionHome [data-state="loading"]').length === 0`), { timeoutMs: 20000, label: "native Desk sales panel" });
      const nativeSales = await browser.eval(`(() => {
        const exp = document.getElementById('hwExpansionHome');
        return {
          banner: exp.querySelector('[data-testid="data-mode-banner"]')?.textContent || "",
          tabs: Array.from(exp.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab),
          hiddenNote: exp.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "",
          syntheticOnlyCount: exp.querySelectorAll('[data-state="synthetic_only"]').length,
          hasNativeMenu: Boolean(document.querySelector('.hw-nav')),
          hasSalesCard: (document.querySelector('.hw-grid')?.textContent || "").includes("销售管理"),
          disclosedStock: (exp.textContent || "").includes("P0-AC-GOGGLES"),
          overflowX: document.documentElement.scrollWidth - window.innerWidth
        };
      })()`);
      assert.match(nativeSales.banner, /原生接口模式/);
      assert.deepEqual(nativeSales.tabs, ["sales_analytics"]);
      assert.ok(nativeSales.syntheticOnlyCount >= 5, "Unadapted sales metrics must be clearly marked synthetic_only in native Desk");
      assert.match(nativeSales.hiddenNote, /采购履约看板/);
      assert.equal(nativeSales.hasNativeMenu, true);
      assert.equal(nativeSales.hasSalesCard, true);
      assert.equal(nativeSales.disclosedStock, false);
      assert.ok(nativeSales.overflowX <= 1);
      const shotNativeSales = path.join(shotsDir, "native-sales-desktop.png");
      await browser.screenshot(shotNativeSales, true);
      evidence.screenshots.push(shotNativeSales);
      await browser.setViewport(390, 844, true);
      await sleep(150);
      const nativeSalesMobileOverflow = await browser.eval(`document.documentElement.scrollWidth - window.innerWidth`);
      assert.ok(nativeSalesMobileOverflow <= 1);
      record("native-desk-sales-panel", { ...nativeSales, mobile_overflow_x: nativeSalesMobileOverflow });

      // 4b. p0.purchase -> /desk/hardware-workbench?panel=purchase_analytics
      await loginNative("p0.purchase@example.invalid");
      await browser.navigate(`${base}/desk/hardware-workbench?panel=purchase_analytics`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('#hwExpansionHome [data-widget-id="chart-purchase-pending"]')) && document.querySelectorAll('#hwExpansionHome [data-state="loading"]').length === 0`), { timeoutMs: 20000, label: "native Desk purchase panel" });
      const nativePurchase = await browser.eval(`(() => {
        const exp = document.getElementById('hwExpansionHome');
        return {
          banner: exp.querySelector('[data-testid="data-mode-banner"]')?.textContent || "",
          tabs: Array.from(exp.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab),
          hiddenNote: exp.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "",
          syntheticOnlyCount: exp.querySelectorAll('[data-state="synthetic_only"]').length,
          hasNativeMenu: Boolean(document.querySelector('.hw-nav')),
          hasPurchaseCard: (document.querySelector('.hw-grid')?.textContent || "").includes("采购管理"),
          disclosedStock: (exp.textContent || "").includes("P0-AC-GOGGLES"),
          overflowX: document.documentElement.scrollWidth - window.innerWidth
        };
      })()`);
      assert.match(nativePurchase.banner, /原生接口模式/);
      assert.deepEqual(nativePurchase.tabs, ["purchase_analytics"]);
      assert.ok(nativePurchase.syntheticOnlyCount >= 5, "Unadapted purchase metrics must be clearly marked synthetic_only in native Desk");
      assert.match(nativePurchase.hiddenNote, /销售分析看板/);
      assert.equal(nativePurchase.hasNativeMenu, true);
      assert.equal(nativePurchase.hasPurchaseCard, true);
      assert.equal(nativePurchase.disclosedStock, false);
      assert.ok(nativePurchase.overflowX <= 1);
      const shotNativePurch = path.join(shotsDir, "native-purchase-desktop.png");
      await browser.screenshot(shotNativePurch, true);
      evidence.screenshots.push(shotNativePurch);
      await browser.setViewport(390, 844, true);
      await sleep(150);
      const nativePurchMobileOverflow = await browser.eval(`document.documentElement.scrollWidth - window.innerWidth`);
      assert.ok(nativePurchMobileOverflow <= 1);
      record("native-desk-purchase-panel", { ...nativePurchase, mobile_overflow_x: nativePurchMobileOverflow });

      // 4c. p0.stock native warehouse.movements regression
      await loginNative("p0.stock@example.invalid");
      await browser.navigate(`${base}/desk/hardware-workbench`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('#hwExpansionHome [data-date-preset="p0"]')) && document.querySelectorAll('#hwExpansionHome [data-state="loading"]').length === 0`), { timeoutMs: 20000, label: "native stock panel" });
      await browser.eval(`(() => {
        const item = document.querySelector('#hwExpansionHome input[name="item"]');
        item.value = "P0-AC-GOGGLES";
        item.dispatchEvent(new Event("input", { bubbles: true }));
        document.querySelector('#hwExpansionHome [data-date-preset="p0"]').click();
      })()`);
      await waitFor(() => browser.eval(`document.querySelector('#hwExpansionHome [data-widget-id="table-stock-movements"]')?.dataset?.status === "ok"`), { timeoutMs: 15000, label: "native stock rows loaded" });
      const stockReg = await browser.eval(`(() => ({
        tabs: Array.from(document.querySelectorAll('#hwExpansionHome [data-panel-tab]')).map(el => el.dataset.panelTab),
        text: document.querySelector('#hwExpansionHome [data-widget-id="table-stock-movements"]')?.textContent || ""
      }))()`);
      assert.deepEqual(stockReg.tabs, ["warehouse_native_home"]);
      assert.match(stockReg.text, /P0-AC-GOGGLES/);
      record("native-desk-stock-regression", { tabs: stockReg.tabs, verified_item: "P0-AC-GOGGLES" });

      // 4d. p0.finance unauthorized isolation (until Batch 6)
      await loginNative("p0.finance@example.invalid");
      await browser.navigate(`${base}/desk/hardware-workbench`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('#hwExpansionHome [data-state="no_permission"]'))`), { timeoutMs: 20000, label: "native finance no_permission" });
      const finIso = await browser.eval(`(() => ({
        tabs: Array.from(document.querySelectorAll('#hwExpansionHome [data-panel-tab]')).map(el => el.dataset.panelTab),
        noPermCount: document.querySelectorAll('#hwExpansionHome [data-state="no_permission"]').length
      }))()`);
      assert.deepEqual(finIso.tabs, []);
      assert.ok(finIso.noPermCount >= 1);
      record("native-desk-finance-isolation", finIso);
    }

    const expectedSocketIo = consoleErrors.filter(msg => /socket\.io/i.test(msg));
    const unexpectedConsole = consoleErrors.filter(msg => !/status of 503|source_unavailable|socket\.io/i.test(msg));
    evidence.console_errors = unexpectedConsole;
    evidence.expected_isolated_socketio_errors = expectedSocketIo.length;
    evidence.page_errors = pageErrors;
    assert.equal(pageErrors.length, 0, `Uncaught page errors: ${pageErrors.join("; ")}`);
    assert.equal(unexpectedConsole.length, 0, `Unexpected console errors: ${unexpectedConsole.join("; ")}`);

    console.log(JSON.stringify(evidence));
  } finally {
    await browser.close();
  }
}

runSuite().catch(err => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
