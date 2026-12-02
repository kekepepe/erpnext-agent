#!/usr/bin/env node
/**
 * Real headless Chrome (CDP) browser verification for Batch 6 (Inventory & Finance Dashboards):
 * - Synthetic Inventory View (/expansion-inventory, actor=warehouse):
 *   multi-warehouse stock bar chart (on_hand/inbound/committed split by stock UOM EA vs KG,
 *   zero balance valid), WH-B pre-aggregation isolation + 403 cross-warehouse check,
 *   authorized cost detail table (valuation_rate & stock_value), low-stock heatmap (out: 0 KG),
 *   aging table with explicit age_reason (AGE_SOURCE_UNCONFIRMED / NO_STOCK, null age_bucket),
 *   signed stock movements trend & ledger, source doc trace + return path,
 *   same-snapshot equality across chart tables / drill / export for all 6 warehouse.* metrics,
 *   zh/en toggle, desktop 1280x720 & mobile 390x844.
 * - Synthetic Multi-Warehouse Expansion (warehouse_expanded) & Cost Redaction (warehouse_without_cost):
 *   multi-warehouse WH-A + WH-B comparison; cost fields redacted in UI and omitted in drill/export API.
 * - Synthetic Finance View (/expansion-finance, actor=finance):
 *   AR/AP aging stacked/grouped chart separated by currency (CNY vs USD) with negative AP credit (-0.30),
 *   AR/AP due calendar inclusive of cutoff day (2026-10-03) and excluding future AP (2026-10-05),
 *   channel settlement discrepancies (amount_mismatch 0.10 & missing_link null difference),
 *   4 Q6 pending_confirmation governance cards with Q6_FINANCE_APPROVAL_REQUIRED,
 *   cutoff date & native report basis labels, same-snapshot equality across chart tables / drill / export
 *   for all 5 active finance.* metrics + 4 Q6 checks, zh/en toggle, desktop 1280x720 & mobile 390x844.
 * - Synthetic Finance Permission Isolation & Batch 4/5 Regression:
 *   finance_without_export, finance_without_outstanding, sales auth-before-Q6, management 5-tab regression,
 *   and quick Sales/Purchase view regression.
 * - Live Isolated ERPNext Desk (/desk/hardware-workbench):
 *   p0.stock on ?panel=inventory_analytics (live native warehouse.movements + synthetic_only stock_snapshot),
 *   p0.finance on ?panel=finance_analytics (synthetic_only AR/AP with native basis + Q6 pending_confirmation),
 *   and p0.sales isolation regression.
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
    this.userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "erp-b6-chrome-"));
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
      const res = await fetch(`${origin}/expansion-inventory`);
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
  const shotsDir = args.screenshotsDir || fs.mkdtempSync(path.join(os.tmpdir(), "erp-b6-shots-"));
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
    warehouse_isolation: {},
    finance_source_checks: {},
    console_errors: [],
    page_errors: [],
  };

  function record(id, details) {
    evidence.cases.push({ id, status: "pass", ...details });
  }

  try {
    // =========================================================================
    // 1. Synthetic Inventory View (/expansion-inventory, actor=warehouse)
    // =========================================================================
    {
      const srv = await startSyntheticServer(args.python, { actor: "warehouse" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-inventory`);
        await waitFor(() => browser.eval(`
          document.querySelector('[data-widget-id="kpi-warehouse-on-hand"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="table-warehouse-stock-cost"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="heatmap-warehouse-low-stock"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="table-warehouse-age"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="table-inventory-movements"]')?.dataset?.status === "ok" &&
          document.querySelectorAll('#chart-warehouse-compare-canvas svg').length >= 2 &&
          document.querySelectorAll('#chart-inventory-movements-canvas svg rect.bar').length >= 1
        `), { label: "inventory view loaded with multi-warehouse compare, cost table, heatmap, aging, and movements" });

        const invDesktop = await browser.eval(`(() => {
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
          const unitGroups = Array.from(document.querySelectorAll('#chart-warehouse-compare-canvas [data-unit-group]')).map(el => el.dataset.unitGroup);
          const costRows = Array.from(document.querySelectorAll('[data-widget-id="table-warehouse-stock-cost"] tbody tr')).map(tr =>
            Array.from(tr.querySelectorAll('td')).map(td => td.textContent.trim())
          );
          const heatmapCells = Array.from(document.querySelectorAll('[data-widget-id="heatmap-warehouse-low-stock"] [data-stock-state]')).map(td => ({
            rowId: td.dataset.rowId,
            state: td.dataset.stockState,
            text: td.textContent.replace(/\\s+/g, " ").trim()
          }));
          const ageRows = Array.from(document.querySelectorAll('[data-widget-id="table-warehouse-age"] tbody tr')).map(tr =>
            Array.from(tr.querySelectorAll('td')).map(td => td.textContent.trim())
          );
          const moveRows = Array.from(document.querySelectorAll('[data-widget-id="table-inventory-movements"] tbody tr')).map(tr =>
            Array.from(tr.querySelectorAll('td')).map(td => td.textContent.trim())
          );
          const outOfScopeLeaked = ["WH-B", "ST-3", "544.50", "AR-1", "AP-1", "REC-1"].filter(tok => rootText.includes(tok));
          const hasCutoffDate = rootText.includes("2026-10-03");
          const hasStockBalanceBasis = rootText.includes("Stock Balance");
          const hasStockLedgerBasis = rootText.includes("Stock Ledger");
          return {
            banner, breadcrumb, tabs, hiddenNote, kpis, unitGroups, costRows, heatmapCells, ageRows, moveRows,
            outOfScopeLeaked, hasCutoffDate, hasStockBalanceBasis, hasStockLedgerBasis,
            overflowX: document.documentElement.scrollWidth - window.innerWidth
          };
        })()`);

        assert.match(invDesktop.banner, /合成预览模式/);
        assert.match(invDesktop.breadcrumb, /\/expansion-inventory/);
        assert.deepEqual(invDesktop.tabs, ["warehouse_native_home", "inventory_analytics"]);
        assert.match(invDesktop.hiddenNote, /财务与对账看板/);
        assert.deepEqual(invDesktop.outOfScopeLeaked, [], `Out-of-scope leaked: ${invDesktop.outOfScopeLeaked}`);
        assert.equal(invDesktop.hasCutoffDate, true);
        assert.equal(invDesktop.hasStockBalanceBasis, true);
        assert.equal(invDesktop.hasStockLedgerBasis, true);
        assert.ok(invDesktop.overflowX <= 1, `Inventory desktop overflowX=${invDesktop.overflowX}`);
        assert.deepEqual(invDesktop.unitGroups, ["EA", "KG"]);
        assert.deepEqual(invDesktop.kpis["kpi-warehouse-on-hand"].items, [{ num: "12", unit: "EA" }, { num: "0", unit: "KG" }]);
        assert.deepEqual(invDesktop.kpis["kpi-warehouse-inbound"].items, [{ num: "6", unit: "EA" }, { num: "0", unit: "KG" }]);
        assert.deepEqual(invDesktop.kpis["kpi-warehouse-committed"].items, [{ num: "4", unit: "EA" }, { num: "0", unit: "KG" }]);
        assert.deepEqual(invDesktop.kpis["kpi-warehouse-low-stock"].items, [{ num: "1", unit: "条" }]);
        assert.deepEqual(invDesktop.kpis["kpi-inventory-movements"].items, [{ num: "2", unit: "条" }]);
        // Authorized cost columns visible for warehouse actor
        assert.equal(invDesktop.costRows.length, 2);
        const st1 = invDesktop.costRows.find(r => r[0] === "ST-1");
        const st2 = invDesktop.costRows.find(r => r[0] === "ST-2");
        assert.ok(st1 && st1[1] === "WH-A" && st1[4] === "12" && st1[7] === "5.50" && st1[8] === "66.00" && st1[9] === "CNY", `Unexpected ST-1 cost row: ${JSON.stringify(st1)}`);
        assert.ok(st2 && st2[1] === "WH-A" && st2[4] === "0" && st2[3] === "KG" && st2[7] === "18.00" && st2[8] === "0.00", `Unexpected ST-2 cost row: ${JSON.stringify(st2)}`);
        // Low-stock heatmap shows ST-2 out-of-stock with valid 0 KG
        assert.equal(invDesktop.heatmapCells.length, 1);
        assert.equal(invDesktop.heatmapCells[0].rowId, "ST-2");
        assert.equal(invDesktop.heatmapCells[0].state, "out");
        assert.match(invDesktop.heatmapCells[0].text, /0 KG/);
        // Aging table shows explicit reasons and null bucket
        assert.equal(invDesktop.ageRows.length, 2);
        assert.match(invDesktop.ageRows[0][5], /未确认/);
        assert.match(invDesktop.ageRows[0][7], /AGE_SOURCE_UNCONFIRMED/);
        assert.match(invDesktop.ageRows[1][7], /NO_STOCK/);
        // Signed movements
        assert.deepEqual(invDesktop.moveRows.map(r => [r[0], r[4], r[5], r[7]]), [
          ["SLG-1", "-4", "EA", "SYN-DN-1"],
          ["SLG-2", "1", "EA", "SYN-DN-RETURN-1"],
        ]);

        const shotInvDesktop = path.join(shotsDir, "synthetic-inventory-desktop.png");
        await browser.screenshot(shotInvDesktop, true);
        evidence.screenshots.push(shotInvDesktop);
        record("synthetic-inventory-desktop", {
          viewport: "1280x720",
          entrypoint: "/expansion-inventory",
          tabs: invDesktop.tabs,
          unit_groups: invDesktop.unitGroups,
          authorized_cost_rows: invDesktop.costRows,
          heatmap_cells: invDesktop.heatmapCells,
          aging_rows: invDesktop.ageRows,
          overflow_x: invDesktop.overflowX,
        });

        // Toggle charts to equivalent tables and verify same-snapshot equality across chart/drill/export + cross-warehouse 403
        await browser.eval(`document.querySelectorAll('[data-chart-toggle="table"]').forEach(btn => btn.click())`);
        const invEquality = await browser.eval(`(async () => {
          const token = document.querySelector('meta[name="expansion-report-token"]').content;
          async function api(payload) {
            const res = await fetch('/api/business/v1/reports/query', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
              body: JSON.stringify(payload)
            });
            return { httpStatus: res.status, data: (await res.json()).data };
          }
          function readTable(id) {
            const wrap = document.getElementById(id);
            return Array.from(wrap.querySelectorAll('tbody tr')).map(tr =>
              Array.from(tr.querySelectorAll('td')).slice(0, 4).map(td => td.textContent.trim())
            );
          }
          const chartTables = {
            compare: readTable('chart-warehouse-compare-table'),
            heatmap: readTable('heatmap-warehouse-low-stock-table'),
            movements: readTable('chart-inventory-movements-table'),
          };
          const crossWh = await api({ metric: 'warehouse.on_hand', operation: 'summary', filters: { warehouse: 'WH-B' } });
          const metrics = ['warehouse.on_hand', 'warehouse.inbound', 'warehouse.committed', 'warehouse.low_stock', 'warehouse.age', 'warehouse.movements'];
          const apiChecks = {};
          for (const m of metrics) {
            const sum = (await api({ metric: m, operation: 'summary' })).data;
            const snapId = sum.snapshot.snapshot_id;
            const drill = (await api({ metric: m, operation: 'drill', snapshot_id: snapId, limit: 200 })).data;
            const exp = (await api({ metric: m, operation: 'export', snapshot_id: snapId })).data;
            const warehouses = Array.from(new Set(exp.rows.map(r => r.warehouse).filter(Boolean)));
            const uoms = Array.from(new Set(exp.rows.map(r => r.uom).filter(Boolean))).sort();
            apiChecks[m] = {
              snapshot_id: snapId,
              cutoff_date: sum.snapshot.cutoff_date,
              summary_value: sum.value,
              drill_row_ids: drill.rows.map(r => r.id),
              export_row_ids: exp.rows.map(r => r.id),
              warehouses,
              uoms,
              drill_export_rows_equal: JSON.stringify(drill.rows) === JSON.stringify(exp.rows),
              summary_export_value_equal: JSON.stringify(sum.value) === JSON.stringify(exp.value),
              cutoff_consistent: sum.snapshot.cutoff_date === drill.snapshot.cutoff_date && drill.snapshot.cutoff_date === exp.snapshot.cutoff_date,
            };
          }
          return { chartTables, crossWh, apiChecks };
        })()`);

        assert.equal(invEquality.crossWh.httpStatus, 403);
        assert.equal(invEquality.crossWh.data.status, "no_permission");
        assert.deepEqual(invEquality.chartTables.compare.map(r => [r[0], r[1], r[2], r[3]]), [
          ["账面库存", "WH-A", "12", "EA"],
          ["待收数量", "WH-A", "6", "EA"],
          ["已承诺待发", "WH-A", "4", "EA"],
          ["账面库存", "WH-A", "0", "KG"],
          ["待收数量", "WH-A", "0", "KG"],
          ["已承诺待发", "WH-A", "0", "KG"],
        ]);
        assert.deepEqual(invEquality.chartTables.heatmap, [["ST-2", "WH-A", "S-CHAIN", "0"]]);
        assert.deepEqual(invEquality.chartTables.movements, [["流水净变动 (EA)", "2026-10-03", "-3", "EA"]]);
        for (const [m, chk] of Object.entries(invEquality.apiChecks)) {
          assert.equal(chk.drill_export_rows_equal, true, `Drill != Export rows for ${m}`);
          assert.equal(chk.summary_export_value_equal, true, `Summary != Export value for ${m}`);
          assert.equal(chk.cutoff_consistent, true, `Cutoff mismatch for ${m}`);
          assert.equal(chk.cutoff_date, "2026-10-03");
          assert.deepEqual(chk.warehouses, ["WH-A"], `Warehouse scope leak for ${m}: ${chk.warehouses}`);
          evidence.equality_checks.push({
            metric: m,
            snapshot_id: chk.snapshot_id,
            cutoff_date: chk.cutoff_date,
            summary_value: chk.summary_value,
            drill_row_ids: chk.drill_row_ids,
            export_row_ids: chk.export_row_ids,
            warehouses: chk.warehouses,
            uoms: chk.uoms,
            equal: true,
          });
        }
        evidence.warehouse_isolation.synthetic_wh_a_only = {
          authorized_warehouses: ["WH-A"],
          cross_warehouse_wh_b_http: invEquality.crossWh.httpStatus,
          cross_warehouse_wh_b_status: invEquality.crossWh.data.status,
          wh_b_leaked_in_dom: false,
        };
        record("synthetic-inventory-chart-drill-export-equality", {
          metrics_verified: Object.keys(invEquality.apiChecks).length,
          compare_table: invEquality.chartTables.compare,
          heatmap_table: invEquality.chartTables.heatmap,
          cross_wh_b_http: invEquality.crossWh.httpStatus,
        });

        await browser.eval(`document.querySelectorAll('[data-chart-toggle="chart"]').forEach(btn => btn.click())`);

        // Source doc trace & return path from stock movements voucher SYN-DN-1
        await browser.eval(`document.querySelector('[data-widget-id="table-inventory-movements"] [data-source-doc="SYN-DN-1"]').click()`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="source-doc-trace"]'))`), { label: "SYN-DN-1 trace open" });
        const dnTrace = await browser.eval(`(() => ({
          title: document.querySelector('#hwe-source-doc-title')?.textContent || "",
          returnPath: document.querySelector('[data-testid="source-doc-return-path"]')?.textContent || ""
        }))()`);
        assert.match(dnTrace.title, /SYN-DN-1/);
        assert.match(dnTrace.returnPath, /\/expansion-inventory/);
        await browser.eval(`document.querySelector('[data-testid="source-doc-back-panel"]').click()`);
        await waitFor(() => browser.eval(`!document.querySelector('[data-testid="source-doc-trace"]')`), { label: "SYN-DN-1 trace closed" });

        // Language switch zh -> en -> zh
        await browser.eval(`document.querySelector('[data-lang-switch="en"]').click()`);
        const enInv = await browser.eval(`document.querySelector('[data-widget-id="chart-warehouse-compare"] h3')?.textContent || ""`);
        assert.match(enInv, /Warehouse Stock Comparison/);
        await browser.eval(`document.querySelector('[data-lang-switch="zh"]').click()`);

        // Mobile 390x844
        await browser.setViewport(390, 844, true);
        await sleep(150);
        const invMobile = await browser.eval(`(() => ({
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          overflowX: document.documentElement.scrollWidth - window.innerWidth,
          kpiColumns: getComputedStyle(document.querySelector('.hwe-kpi-grid')).gridTemplateColumns.split(' ').length
        }))()`);
        assert.ok(invMobile.overflowX <= 1, `Inventory mobile overflowX=${invMobile.overflowX}`);
        assert.equal(invMobile.kpiColumns, 1);
        const shotInvMobile = path.join(shotsDir, "synthetic-inventory-mobile.png");
        await browser.screenshot(shotInvMobile);
        evidence.screenshots.push(shotInvMobile);
        record("synthetic-inventory-mobile-390x844", invMobile);
      } finally {
        await srv.stop();
      }
    }

    // =========================================================================
    // 2. Multi-Warehouse Expanded & Cost Field Redaction Isolation
    // =========================================================================
    {
      // 2a. warehouse_expanded sees WH-A and WH-B
      const srvExp = await startSyntheticServer(args.python, { actor: "warehouse_expanded" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srvExp.origin}/expansion-inventory`);
        await waitFor(() => browser.eval(`
          document.querySelector('[data-widget-id="table-warehouse-stock-cost"]')?.dataset?.status === "ok" &&
          document.querySelectorAll('[data-widget-id="table-warehouse-stock-cost"] tbody tr').length === 3
        `), { label: "warehouse_expanded 3 rows loaded" });
        const multiWh = await browser.eval(`(() => ({
          warehouses: Array.from(document.querySelectorAll('[data-widget-id="table-warehouse-stock-cost"] tbody tr')).map(tr => tr.children[1].textContent.trim()),
          kpiOnHand: Array.from(document.querySelectorAll('[data-widget-id="kpi-warehouse-on-hand"] .hwe-kpi-value-item')).map(i => i.textContent.trim())
        }))()`);
        assert.deepEqual(multiWh.warehouses, ["WH-A", "WH-A", "WH-B"]);
        assert.deepEqual(multiWh.kpiOnHand, ["111EA", "0KG"]);
        evidence.warehouse_isolation.synthetic_wh_expanded = multiWh;
        record("synthetic-inventory-multi-warehouse-expanded", multiWh);
      } finally {
        await srvExp.stop();
      }

      // 2b. warehouse_without_cost redacts valuation_rate and stock_value in UI, drill, and export
      const srvNoCost = await startSyntheticServer(args.python, { actor: "warehouse_without_cost" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srvNoCost.origin}/expansion-inventory`);
        await waitFor(() => browser.eval(`
          document.querySelector('[data-widget-id="table-warehouse-stock-cost"]')?.dataset?.status === "ok" &&
          document.querySelectorAll('[data-widget-id="table-warehouse-stock-cost"] .hwe-redacted').length >= 4
        `), { label: "warehouse_without_cost redacted cost cells" });
        const costIsolation = await browser.eval(`(async () => {
          const rootText = document.querySelector('.hwe-root')?.textContent || "";
          const redactedCount = document.querySelectorAll('[data-widget-id="table-warehouse-stock-cost"] .hwe-redacted').length;
          const token = document.querySelector('meta[name="expansion-report-token"]').content;
          async function api(payload) {
            const res = await fetch('/api/business/v1/reports/query', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
              body: JSON.stringify(payload)
            });
            return (await res.json()).data;
          }
          const sum = await api({ metric: 'warehouse.on_hand', operation: 'summary' });
          const drill = await api({ metric: 'warehouse.on_hand', operation: 'drill', snapshot_id: sum.snapshot.snapshot_id });
          const exp = await api({ metric: 'warehouse.on_hand', operation: 'export', snapshot_id: sum.snapshot.snapshot_id });
          const leakedInDom = ["5.50", "66.00", "18.00", "544.50"].filter(v => rootText.includes(v));
          const costKeysInDrill = drill.rows.some(r => "valuation_rate" in r || "stock_value" in r);
          const costKeysInExport = exp.rows.some(r => "valuation_rate" in r || "stock_value" in r);
          return { redactedCount, leakedInDom, costKeysInDrill, costKeysInExport };
        })()`);
        assert.equal(costIsolation.redactedCount, 4);
        assert.deepEqual(costIsolation.leakedInDom, []);
        assert.equal(costIsolation.costKeysInDrill, false);
        assert.equal(costIsolation.costKeysInExport, false);
        evidence.warehouse_isolation.cost_permission_redaction = costIsolation;
        record("synthetic-inventory-cost-permission-redaction", costIsolation);
      } finally {
        await srvNoCost.stop();
      }
    }

    // =========================================================================
    // 3. Synthetic Finance View (/expansion-finance, actor=finance)
    // =========================================================================
    {
      const srv = await startSyntheticServer(args.python, { actor: "finance" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-finance`);
        await waitFor(() => browser.eval(`
          document.querySelector('[data-widget-id="kpi-finance-ar-age"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="kpi-finance-ap-due"]')?.dataset?.status === "ok" &&
          document.querySelector('[data-widget-id="table-finance-discrepancies"]')?.dataset?.status === "ok" &&
          document.querySelectorAll('#chart-finance-ageing-canvas svg').length >= 2 &&
          document.querySelectorAll('[data-q6-metric][data-status="pending_confirmation"]').length === 4
        `), { label: "finance view loaded with AR/AP aging, due calendar, discrepancies, and Q6 pending cards" });

        const finDesktop = await browser.eval(`(() => {
          const rootText = document.querySelector('.hwe-root')?.textContent || "";
          const banner = document.querySelector('[data-testid="data-mode-banner"]')?.textContent || "";
          const breadcrumb = document.querySelector('[data-testid="panel-return-path"]')?.textContent || "";
          const tabs = Array.from(document.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab);
          const hiddenNote = document.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "";
          const scopeNotice = document.querySelector('[data-testid="panel-scope-notice"]')?.textContent || "";
          const hasWarehouseFilter = Boolean(document.querySelector('select[name="warehouse"]'));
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
          const currencyGroups = Array.from(document.querySelectorAll('#chart-finance-ageing-canvas [data-unit-group]')).map(el => el.dataset.unitGroup);
          const dueCards = Array.from(document.querySelectorAll('[data-widget-id="calendar-finance-due"] .hwe-due-day-card[data-due-date]')).map(card => ({
            dueDate: card.dataset.dueDate,
            dueStatus: card.dataset.dueStatus,
            text: card.textContent.replace(/\\s+/g, " ").trim()
          }));
          const discRows = Array.from(document.querySelectorAll('[data-widget-id="table-finance-discrepancies"] tbody tr')).map(tr =>
            Array.from(tr.querySelectorAll('td')).map(td => td.textContent.trim())
          );
          const q6Cards = Array.from(document.querySelectorAll('[data-q6-metric]')).map(card => ({
            metric: card.dataset.q6Metric,
            status: card.dataset.status,
            reason: card.querySelector('.hwe-reason-code')?.textContent?.trim() || ""
          }));
          const hasNativeBases = ["Accounts Receivable", "Accounts Payable", "General Ledger"].every(s => rootText.includes(s));
          const hasCutoffDate = rootText.includes("2026-10-03");
          const futureDueExcluded = !document.querySelector('[data-widget-id="calendar-finance-due"]')?.textContent?.includes("2026-10-05");
          return {
            banner, breadcrumb, tabs, hiddenNote, scopeNotice, hasWarehouseFilter, kpis, currencyGroups,
            dueCards, discRows, q6Cards, hasNativeBases, hasCutoffDate, futureDueExcluded,
            overflowX: document.documentElement.scrollWidth - window.innerWidth
          };
        })()`);

        assert.match(finDesktop.banner, /合成预览模式/);
        assert.match(finDesktop.breadcrumb, /\/expansion-finance/);
        assert.deepEqual(finDesktop.tabs, ["finance_analytics"]);
        assert.match(finDesktop.hiddenNote, /库存看板/);
        assert.match(finDesktop.scopeNotice, /Accounts Receivable/);
        assert.equal(finDesktop.hasWarehouseFilter, false, "Finance panel must not expose warehouse attribution filter");
        assert.equal(finDesktop.hasNativeBases, true);
        assert.equal(finDesktop.hasCutoffDate, true);
        assert.equal(finDesktop.futureDueExcluded, true);
        assert.ok(finDesktop.overflowX <= 1, `Finance desktop overflowX=${finDesktop.overflowX}`);
        assert.deepEqual(finDesktop.currencyGroups, ["CNY", "USD"]);
        assert.deepEqual(finDesktop.kpis["kpi-finance-ar-age"].items, [{ num: "14.30", unit: "CNY" }, { num: "1.30", unit: "USD" }]);
        assert.deepEqual(finDesktop.kpis["kpi-finance-ar-due"].items, [{ num: "14.30", unit: "CNY" }, { num: "1.30", unit: "USD" }]);
        assert.deepEqual(finDesktop.kpis["kpi-finance-ap-age"].items, [{ num: "6.45", unit: "CNY" }]);
        assert.deepEqual(finDesktop.kpis["kpi-finance-ap-due"].items, [{ num: "-0.30", unit: "CNY" }]);
        assert.deepEqual(finDesktop.kpis["kpi-finance-discrepancies"].items, [{ num: "2", unit: "条" }]);
        // Due calendar dates: 2026-08-23 (overdue, -0.30 CNY), 2026-10-02 (overdue, 12.30 CNY / 1.30 USD), 2026-10-03 (cutoff_day, 2.00 CNY)
        assert.deepEqual(finDesktop.dueCards.map(c => [c.dueDate, c.dueStatus]), [
          ["2026-08-23", "overdue"],
          ["2026-10-02", "overdue"],
          ["2026-10-03", "cutoff_day"],
        ]);
        // Reconciliation discrepancies: REC-1 = 0.10 amount_mismatch; REC-2 = null missing_link
        assert.equal(finDesktop.discRows.length, 2);
        assert.equal(finDesktop.discRows[0][0], "REC-1");
        assert.equal(finDesktop.discRows[0][5], "0.10");
        assert.match(finDesktop.discRows[0][6], /amount_mismatch/);
        assert.equal(finDesktop.discRows[1][0], "REC-2");
        assert.match(finDesktop.discRows[1][5], /空差额/);
        assert.match(finDesktop.discRows[1][6], /missing_link/);
        // All 4 Q6 cards show pending_confirmation + Q6_FINANCE_APPROVAL_REQUIRED
        assert.equal(finDesktop.q6Cards.length, 4);
        for (const q6 of finDesktop.q6Cards) {
          assert.equal(q6.status, "pending_confirmation");
          assert.match(q6.reason, /Q6_FINANCE_APPROVAL_REQUIRED/);
        }

        const shotFinDesktop = path.join(shotsDir, "synthetic-finance-desktop.png");
        await browser.screenshot(shotFinDesktop, true);
        evidence.screenshots.push(shotFinDesktop);
        record("synthetic-finance-desktop", {
          viewport: "1280x720",
          entrypoint: "/expansion-finance",
          tabs: finDesktop.tabs,
          currency_groups: finDesktop.currencyGroups,
          due_cards: finDesktop.dueCards.map(c => [c.dueDate, c.dueStatus]),
          discrepancy_rows: finDesktop.discRows,
          q6_cards: finDesktop.q6Cards,
          overflow_x: finDesktop.overflowX,
        });

        // Toggle charts to equivalent tables and verify same-snapshot equality across chart/drill/export for all 5 active finance.* + 4 Q6 metrics
        await browser.eval(`document.querySelectorAll('[data-chart-toggle="table"]').forEach(btn => btn.click())`);
        const finEquality = await browser.eval(`(async () => {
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
              Array.from(tr.querySelectorAll('td')).slice(0, 5).map(td => td.textContent.trim())
            );
          }
          const chartTables = {
            ageing: readTable('chart-finance-ageing-table'),
            calendar: readTable('calendar-finance-due-table'),
          };
          const activeMetrics = ['finance.ar_age', 'finance.ar_due', 'finance.ap_age', 'finance.ap_due', 'finance.discrepancies'];
          const apiChecks = {};
          for (const m of activeMetrics) {
            const sum = await api({ metric: m, operation: 'summary' });
            const snapId = sum.snapshot.snapshot_id;
            const drill = await api({ metric: m, operation: 'drill', snapshot_id: snapId, limit: 200 });
            const exp = await api({ metric: m, operation: 'export', snapshot_id: snapId });
            apiChecks[m] = {
              snapshot_id: snapId,
              cutoff_date: sum.snapshot.cutoff_date,
              source: sum.snapshot.source,
              summary_value: sum.value,
              drill_row_ids: drill.rows.map(r => r.id),
              export_row_ids: exp.rows.map(r => r.id),
              drill_export_rows_equal: JSON.stringify(drill.rows) === JSON.stringify(exp.rows),
              summary_export_value_equal: JSON.stringify(sum.value) === JSON.stringify(exp.value),
              cutoff_consistent: sum.snapshot.cutoff_date === drill.snapshot.cutoff_date && drill.snapshot.cutoff_date === exp.snapshot.cutoff_date,
            };
          }
          const q6Metrics = ['finance.gross_margin', 'finance.freight_cost', 'finance.budget', 'finance.tax'];
          const q6Checks = {};
          for (const m of q6Metrics) {
            const res = await api({ metric: m, operation: 'summary' });
            q6Checks[m] = { status: res.status, value: res.value, reason: res.reason };
          }
          return { chartTables, apiChecks, q6Checks };
        })()`);

        assert.deepEqual(finEquality.chartTables.ageing.map(r => [r[0], r[2], r[3]]), [
          ["应收未结 (AR)", "2.00", "CNY"],
          ["应收未结 (AR)", "12.30", "CNY"],
          ["应付未结 (AP)", "6.75", "CNY"],
          ["应付未结 (AP)", "-0.30", "CNY"],
          ["应收未结 (AR)", "1.30", "USD"],
        ]);
        assert.deepEqual(finEquality.chartTables.calendar.map(r => [r[0], r[1], r[3], r[4]]), [
          ["应付到期 (AP)", "2026-08-23", "-0.30", "CNY"],
          ["应收到期 (AR)", "2026-10-02", "12.30", "CNY"],
          ["应收到期 (AR)", "2026-10-02", "1.30", "USD"],
          ["应收到期 (AR)", "2026-10-03", "2.00", "CNY"],
        ]);
        for (const [m, chk] of Object.entries(finEquality.apiChecks)) {
          assert.equal(chk.drill_export_rows_equal, true, `Drill != Export rows for ${m}`);
          assert.equal(chk.summary_export_value_equal, true, `Summary != Export value for ${m}`);
          assert.equal(chk.cutoff_consistent, true, `Cutoff mismatch for ${m}`);
          assert.equal(chk.cutoff_date, "2026-10-03");
          evidence.equality_checks.push({
            metric: m,
            snapshot_id: chk.snapshot_id,
            cutoff_date: chk.cutoff_date,
            source: chk.source,
            summary_value: chk.summary_value,
            drill_row_ids: chk.drill_row_ids,
            export_row_ids: chk.export_row_ids,
            equal: true,
          });
        }
        for (const [m, chk] of Object.entries(finEquality.q6Checks)) {
          assert.equal(chk.status, "pending_confirmation");
          assert.equal(chk.value, null);
          assert.equal(chk.reason, "Q6_FINANCE_APPROVAL_REQUIRED");
        }
        evidence.finance_source_checks.synthetic = {
          cutoff_date: "2026-10-03",
          active_metrics: Object.keys(finEquality.apiChecks),
          q6_pending: finEquality.q6Checks,
          negative_ap_credit_preserved: "-0.30",
          future_ap_excluded: true,
          missing_link_null_difference_preserved: true,
        };
        record("synthetic-finance-chart-drill-export-equality", {
          active_metrics_verified: Object.keys(finEquality.apiChecks).length,
          q6_metrics_verified: Object.keys(finEquality.q6Checks).length,
          ageing_table: finEquality.chartTables.ageing,
          calendar_table: finEquality.chartTables.calendar,
        });

        await browser.eval(`document.querySelectorAll('[data-chart-toggle="chart"]').forEach(btn => btn.click())`);

        // Drill modal on finance.ap_age verifies cutoff_date & negative credit -0.30
        await browser.eval(`document.querySelector('[data-widget-id="kpi-finance-ap-age"] [data-drill-metric="finance.ap_age"]').click()`);
        await waitFor(() => browser.eval(`document.querySelectorAll('[data-testid="drill-modal"] tbody tr').length === 2`), { label: "AP aging drill 2 rows" });
        const apDrill = await browser.eval(`(() => ({
          returnPath: document.querySelector('[data-testid="drill-return-path"]')?.textContent || "",
          meta: document.querySelector('[data-testid="drill-modal"] .hwe-modal-meta')?.textContent || "",
          body: document.querySelector('[data-testid="drill-modal"] .hwe-modal-body')?.textContent || ""
        }))()`);
        assert.match(apDrill.returnPath, /\/expansion-finance/);
        assert.match(apDrill.meta, /2026-10-03/);
        assert.match(apDrill.body, /-0\.30/);
        await browser.eval(`document.querySelector('[data-testid="drill-return-panel"]').click()`);
        await waitFor(() => browser.eval(`!document.querySelector('[data-testid="drill-modal"]')`), { label: "AP drill closed" });

        // Language switch zh -> en -> zh
        await browser.eval(`document.querySelector('[data-lang-switch="en"]').click()`);
        const enFin = await browser.eval(`document.querySelector('[data-widget-id="chart-finance-ageing"] h3')?.textContent || ""`);
        assert.match(enFin, /AR \/ AP Aging Breakdown/);
        await browser.eval(`document.querySelector('[data-lang-switch="zh"]').click()`);

        // Mobile 390x844
        await browser.setViewport(390, 844, true);
        await sleep(150);
        const finMobile = await browser.eval(`(() => ({
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          overflowX: document.documentElement.scrollWidth - window.innerWidth,
          kpiColumns: getComputedStyle(document.querySelector('.hwe-kpi-grid')).gridTemplateColumns.split(' ').length,
          q6Columns: getComputedStyle(document.querySelector('.hwe-q6-grid')).gridTemplateColumns.split(' ').length
        }))()`);
        assert.ok(finMobile.overflowX <= 1, `Finance mobile overflowX=${finMobile.overflowX}`);
        assert.equal(finMobile.kpiColumns, 1);
        assert.equal(finMobile.q6Columns, 1);
        const shotFinMobile = path.join(shotsDir, "synthetic-finance-mobile.png");
        await browser.screenshot(shotFinMobile);
        evidence.screenshots.push(shotFinMobile);
        record("synthetic-finance-mobile-390x844", finMobile);
      } finally {
        await srv.stop();
      }
    }

    // =========================================================================
    // 4. Synthetic Permission Isolation & Batch 4/5 Regression
    // =========================================================================
    for (const roleCase of [
      { actor: "finance_without_export", route: "/expansion-finance", expectTabs: ["finance_analytics"], expectNoExport: true },
      { actor: "finance_without_outstanding", route: "/expansion-finance", expectTabs: ["finance_analytics"], expectDeniedWidget: "chart-finance-ageing", expectOkWidget: "table-finance-discrepancies" },
      { actor: "sales", route: "/expansion-finance", expectTabs: ["sales_analytics"], checkAuthBeforeQ6: true },
      { actor: "management", route: "/expansion-home", expectTabs: ["management_home", "warehouse_native_home", "sales_analytics", "purchase_analytics", "inventory_analytics"], expectOkWidget: "kpi-sales-drafts" },
      { actor: "purchase", route: "/expansion-purchase", expectTabs: ["purchase_analytics"], expectOkWidget: "kpi-purchase-pending" },
    ]) {
      const srv = await startSyntheticServer(args.python, { actor: roleCase.actor });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}${roleCase.route}`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('.hwe-root')) && document.querySelectorAll('[data-state="loading"]').length === 0`), { label: `role ${roleCase.actor} loaded` });

        const st = await browser.eval(`(async () => {
          let q6AuthStatus = null;
          if (${Boolean(roleCase.checkAuthBeforeQ6)}) {
            const token = document.querySelector('meta[name="expansion-report-token"]').content;
            const res = await fetch('/api/business/v1/reports/query', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
              body: JSON.stringify({ metric: 'finance.gross_margin', operation: 'summary' })
            });
            q6AuthStatus = { http: res.status, status: (await res.json()).data.status };
          }
          return {
            tabs: Array.from(document.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab),
            deniedStatus: ${roleCase.expectDeniedWidget ? `document.querySelector('[data-widget-id="${roleCase.expectDeniedWidget}"]')?.dataset?.status || ""` : `""`},
            okStatus: ${roleCase.expectOkWidget ? `document.querySelector('[data-widget-id="${roleCase.expectOkWidget}"]')?.dataset?.status || ""` : `""`},
            exportBtns: document.querySelectorAll('[data-export-metric]').length,
            q6AuthStatus
          };
        })()`);
        assert.deepEqual(st.tabs, roleCase.expectTabs);
        if (roleCase.expectDeniedWidget) assert.equal(st.deniedStatus, "no_permission");
        if (roleCase.expectOkWidget) assert.equal(st.okStatus, "ok");
        if (roleCase.expectNoExport) assert.equal(st.exportBtns, 0);
        if (roleCase.checkAuthBeforeQ6) {
          assert.deepEqual(st.q6AuthStatus, { http: 403, status: "no_permission" });
        }
        record(`synthetic-role-and-regression-${roleCase.actor}`, st);
      } finally {
        await srv.stop();
      }
    }

    // =========================================================================
    // 5. Live Isolated ERPNext Desk (/desk/hardware-workbench)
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

      // 5a. p0.stock -> /desk/hardware-workbench?panel=inventory_analytics
      await loginNative("p0.stock@example.invalid");
      await browser.navigate(`${base}/desk/hardware-workbench?panel=inventory_analytics`);
      await waitFor(() => browser.eval(`
        Boolean(document.querySelector('#hwExpansionHome [data-date-preset="p0"]')) &&
        Boolean(document.querySelector('#hwExpansionHome [data-widget-id="chart-warehouse-compare"]')) &&
        document.querySelectorAll('#hwExpansionHome [data-state="loading"]').length === 0
      `), { timeoutMs: 20000, label: "native Desk inventory panel loaded" });
      await browser.eval(`(() => {
        const item = document.querySelector('#hwExpansionHome input[name="item"]');
        item.value = "P0-AC-GOGGLES";
        item.dispatchEvent(new Event("input", { bubbles: true }));
        document.querySelector('#hwExpansionHome [data-date-preset="p0"]').click();
      })()`);
      await waitFor(() => browser.eval(`document.querySelector('#hwExpansionHome [data-widget-id="table-inventory-movements"]')?.dataset?.status === "ok"`), { timeoutMs: 15000, label: "native inventory movements loaded" });

      const nativeInv = await browser.eval(`(() => {
        const exp = document.getElementById('hwExpansionHome');
        return {
          banner: exp.querySelector('[data-testid="data-mode-banner"]')?.textContent || "",
          tabs: Array.from(exp.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab),
          hiddenNote: exp.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "",
          nativeTagCount: exp.querySelectorAll('.hwe-source-native').length,
          syntheticOnlyCount: exp.querySelectorAll('[data-state="synthetic_only"]').length,
          movementsText: exp.querySelector('[data-widget-id="table-inventory-movements"]')?.textContent || "",
          compareStatus: exp.querySelector('[data-widget-id="chart-warehouse-compare"]')?.dataset?.status || "",
          hasNativeMenu: Boolean(document.querySelector('.hw-nav')),
          overflowX: document.documentElement.scrollWidth - window.innerWidth
        };
      })()`);
      assert.match(nativeInv.banner, /原生接口模式/);
      assert.deepEqual(nativeInv.tabs, ["warehouse_native_home", "inventory_analytics"]);
      assert.match(nativeInv.hiddenNote, /财务与对账看板/);
      assert.ok(nativeInv.nativeTagCount >= 1, "Live warehouse.movements must show Native Data tag");
      assert.equal(nativeInv.compareStatus, "synthetic_only");
      assert.ok(nativeInv.syntheticOnlyCount >= 5, "Unadapted stock_snapshot widgets must be marked synthetic_only");
      assert.match(nativeInv.movementsText, /P0-AC-GOGGLES/);
      assert.equal(nativeInv.hasNativeMenu, true);
      assert.ok(nativeInv.overflowX <= 1);
      const shotNativeInv = path.join(shotsDir, "native-inventory-desktop.png");
      await browser.screenshot(shotNativeInv, true);
      evidence.screenshots.push(shotNativeInv);
      await browser.setViewport(390, 844, true);
      await sleep(150);
      const nativeInvMobileOverflow = await browser.eval(`document.documentElement.scrollWidth - window.innerWidth`);
      assert.ok(nativeInvMobileOverflow <= 1);
      record("native-desk-inventory-panel", {
        banner: nativeInv.banner,
        tabs: nativeInv.tabs,
        native_tag_count: nativeInv.nativeTagCount,
        synthetic_only_count: nativeInv.syntheticOnlyCount,
        verified_item: "P0-AC-GOGGLES",
        overflow_x: nativeInv.overflowX,
        mobile_overflow_x: nativeInvMobileOverflow,
      });

      // 5b. p0.finance -> /desk/hardware-workbench?panel=finance_analytics
      await loginNative("p0.finance@example.invalid");
      await browser.navigate(`${base}/desk/hardware-workbench?panel=finance_analytics`);
      await waitFor(() => browser.eval(`
        Boolean(document.querySelector('#hwExpansionHome [data-widget-id="grid-finance-q6"]')) &&
        document.querySelectorAll('#hwExpansionHome [data-q6-metric][data-status="pending_confirmation"]').length === 4 &&
        document.querySelectorAll('#hwExpansionHome [data-state="loading"]').length === 0
      `), { timeoutMs: 20000, label: "native Desk finance panel loaded" });

      const nativeFin = await browser.eval(`(() => {
        const exp = document.getElementById('hwExpansionHome');
        return {
          banner: exp.querySelector('[data-testid="data-mode-banner"]')?.textContent || "",
          tabs: Array.from(exp.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab),
          hiddenNote: exp.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "",
          syntheticOnlyCount: exp.querySelectorAll('[data-state="synthetic_only"]').length,
          q6PendingCount: exp.querySelectorAll('[data-q6-metric][data-status="pending_confirmation"]').length,
          q6Reasons: Array.from(exp.querySelectorAll('[data-q6-metric] .hwe-reason-code')).map(el => el.textContent.trim()),
          hasNativeBases: ["Accounts Receivable", "Accounts Payable", "General Ledger"].every(s => (exp.textContent || "").includes(s)),
          hasNativeMenu: Boolean(document.querySelector('.hw-nav')),
          disclosedStock: (exp.textContent || "").includes("P0-AC-GOGGLES"),
          overflowX: document.documentElement.scrollWidth - window.innerWidth
        };
      })()`);
      assert.match(nativeFin.banner, /原生接口模式/);
      assert.deepEqual(nativeFin.tabs, ["finance_analytics"]);
      assert.match(nativeFin.hiddenNote, /库存看板/);
      assert.ok(nativeFin.syntheticOnlyCount >= 5);
      assert.equal(nativeFin.q6PendingCount, 4);
      assert.ok(nativeFin.q6Reasons.every(r => r.includes("Q6_FINANCE_APPROVAL_REQUIRED")));
      assert.equal(nativeFin.hasNativeBases, true);
      assert.equal(nativeFin.hasNativeMenu, true);
      assert.equal(nativeFin.disclosedStock, false);
      assert.ok(nativeFin.overflowX <= 1);
      const shotNativeFin = path.join(shotsDir, "native-finance-desktop.png");
      await browser.screenshot(shotNativeFin, true);
      evidence.screenshots.push(shotNativeFin);
      await browser.setViewport(390, 844, true);
      await sleep(150);
      const nativeFinMobileOverflow = await browser.eval(`document.documentElement.scrollWidth - window.innerWidth`);
      assert.ok(nativeFinMobileOverflow <= 1);
      evidence.finance_source_checks.native_desk = {
        tabs: nativeFin.tabs,
        synthetic_only_count: nativeFin.syntheticOnlyCount,
        q6_pending_count: nativeFin.q6PendingCount,
        has_native_bases: nativeFin.hasNativeBases,
        disclosed_stock: nativeFin.disclosedStock,
      };
      record("native-desk-finance-panel", { ...nativeFin, mobile_overflow_x: nativeFinMobileOverflow });

      // 5c. p0.sales isolation regression (cannot see inventory or finance panels)
      await loginNative("p0.sales@example.invalid");
      await browser.navigate(`${base}/desk/hardware-workbench?panel=finance_analytics`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('#hwExpansionHome [data-panel-tab="sales_analytics"]')) && document.querySelectorAll('#hwExpansionHome [data-state="loading"]').length === 0`), { timeoutMs: 20000, label: "native Desk sales fallback" });
      const salesIso = await browser.eval(`(() => ({
        tabs: Array.from(document.querySelectorAll('#hwExpansionHome [data-panel-tab]')).map(el => el.dataset.panelTab),
        disclosedFinance: Boolean(document.querySelector('#hwExpansionHome [data-q6-metric]'))
      }))()`);
      assert.deepEqual(salesIso.tabs, ["sales_analytics"]);
      assert.equal(salesIso.disclosedFinance, false);
      record("native-desk-sales-isolation-regression", salesIso);
    }

    const expectedSocketIo = consoleErrors.filter(msg => /socket\.io/i.test(msg));
    const unexpectedConsole = consoleErrors.filter(msg => !/status of 503|status of 403|source_unavailable|socket\.io/i.test(msg));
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
