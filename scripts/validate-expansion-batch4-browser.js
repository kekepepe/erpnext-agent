#!/usr/bin/env node
/**
 * Real headless Chrome (CDP) browser verification for Batch 4:
 * - Synthetic preview (/expansion-home): desktop 1280x720, mobile 390x844,
 *   KPIs, frappe-charts SVG, equivalent accessible data table, exceptions table,
 *   drill-down + export, language switch (zh <-> en), loading, empty, delayed,
 *   source_unavailable failure + retry, role visibility (warehouse, sales),
 *   and field redaction (management_redacted).
 * - Live isolated ERPNext Desk (/desk/hardware-workbench): desktop 1280x720 &
 *   mobile 390x844 for authorized Stock User (native Stock Ledger Entry rows,
 *   chart, equivalent table, drill-down, export, language switch, native menu intact)
 *   and unauthorized Sales User (no_permission, zero stock disclosure, native sales menu intact).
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
    this.userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "erp-b4-chrome-"));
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

    this.debugPort = port;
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

  let stdout = "";
  let stderr = "";
  proc.stdout.on("data", d => { stdout += d.toString(); });
  proc.stderr.on("data", d => { stderr += d.toString(); });

  const origin = `http://127.0.0.1:${port}`;
  await waitFor(async () => {
    if (proc.exitCode !== null) throw new Error(`Synthetic server exited ${proc.exitCode}: ${stderr}`);
    try {
      const res = await fetch(`${origin}/expansion-home`);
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
  const shotsDir = args.screenshotsDir || fs.mkdtempSync(path.join(os.tmpdir(), "erp-b4-shots-"));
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
    console_errors: [],
    page_errors: [],
  };

  function record(id, details) {
    evidence.cases.push({ id, status: "pass", ...details });
  }

  try {
    // 1. Synthetic management desktop 1280x720 + KPIs + chart + equiv table + drill + export + lang switch + empty
    {
      const srv = await startSyntheticServer(args.python, { actor: "management" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-home`);
        await waitFor(() => browser.eval(`document.querySelector('[data-widget-id="kpi-sales-drafts"]')?.dataset?.status === "ok" && Array.from(document.querySelectorAll('#chart-orders-delivery-canvas svg rect.bar, #chart-orders-delivery-canvas svg path.line-graph-path')).filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; }).length >= 2`), { label: "management KPIs and chart bars/line painted" });

        const desktopState = await browser.eval(`(() => {
          const banner = document.querySelector('[data-testid="data-mode-banner"]')?.textContent || "";
          const kpis = Array.from(document.querySelectorAll('.hwe-kpi-card')).map(el => ({
            id: el.dataset.widgetId,
            status: el.dataset.status,
            nums: Array.from(el.querySelectorAll('.hwe-kpi-num')).map(n => n.textContent.trim()),
            units: Array.from(el.querySelectorAll('.hwe-kpi-unit')).map(u => u.textContent.trim())
          }));
          const svg = document.querySelector('#chart-orders-delivery-canvas svg');
          const svgRect = svg ? svg.getBoundingClientRect() : null;
          const plottedShapes = svg ? Array.from(svg.querySelectorAll('rect.bar, path.line-graph-path, circle')).filter(el => {
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
          }).length : 0;
          const excText = document.querySelector('[data-widget-id="table-exceptions"]')?.textContent || "";
          return {
            banner,
            kpis,
            hasChartSvg: Boolean(svg && svgRect && svgRect.width > 100 && svgRect.height > 100 && plottedShapes >= 2),
            plottedShapes,
            excText,
            overflowX: document.documentElement.scrollWidth - window.innerWidth
          };
        })()`);

        assert.match(desktopState.banner, /合成预览模式/);
        assert.equal(desktopState.hasChartSvg, true, "frappe-charts SVG must render");
        assert.ok(desktopState.overflowX <= 1, `Desktop overflowX=${desktopState.overflowX}`);
        const kpiMap = Object.fromEntries(desktopState.kpis.map(k => [k.id, k]));
        assert.deepEqual(kpiMap["kpi-sales-drafts"].nums, ["1"]);
        assert.deepEqual(kpiMap["kpi-sales-orders"].nums, ["3"]);
        assert.deepEqual(kpiMap["kpi-delivered"].nums, ["4"]);
        assert.deepEqual(kpiMap["kpi-delivered"].units, ["EA"]);
        assert.deepEqual(kpiMap["kpi-exceptions"].nums, ["1"]);
        assert.match(desktopState.excText, /EX-1/);
        assert.match(desktopState.excText, /部分发货待跟进/);

        const shotDesktop = path.join(shotsDir, "synthetic-management-desktop.png");
        await browser.screenshot(shotDesktop, true);
        evidence.screenshots.push(shotDesktop);
        record("synthetic-management-desktop-kpis-chart", {
          viewport: "1280x720",
          kpis: desktopState.kpis,
          chart_svg: desktopState.hasChartSvg,
          overflow_x: desktopState.overflowX,
        });

        // Toggle to accessible equivalent data table
        await browser.eval(`document.querySelector('[data-chart-toggle="table"]').click()`);
        const equivTable = await browser.eval(`(() => {
          const wrap = document.getElementById('chart-orders-delivery-table');
          const rows = Array.from(wrap.querySelectorAll('tbody tr')).map(tr =>
            Array.from(tr.querySelectorAll('td')).slice(0, 4).map(td => td.textContent.trim())
          );
          return { visible: !wrap.hidden, rows };
        })()`);
        assert.equal(equivTable.visible, true);
        assert.equal(equivTable.rows.length, 3);
        assert.ok(equivTable.rows.some(r => r[1] === "2026-10-02" && r[2] === "1"));
        assert.ok(equivTable.rows.some(r => r[1] === "2026-10-03" && r[2] === "2"));
        assert.ok(equivTable.rows.some(r => r[1] === "2026-10-03" && r[2] === "4" && r[3] === "EA"));
        record("synthetic-chart-equivalent-table", { rows: equivTable.rows });

        // Drill-down modal + export + Escape close
        await browser.eval(`document.querySelector('[data-widget-id="kpi-sales-orders"] [data-drill-metric="management.sales_orders"]').click()`);
        await waitFor(() => browser.eval(`document.querySelectorAll('[data-testid="drill-modal"] tbody tr').length === 4`), { label: "drill modal 4 rows" });
        await browser.eval(`document.querySelector('[data-testid="drill-export"]').click()`);
        await waitFor(() => browser.eval(`(document.querySelector('[data-testid="drill-modal"] .hwe-inline-ok')?.textContent || "").includes("导出")`), { label: "drill export ok" });
        const drillInfo = await browser.eval(`(() => {
          const modal = document.querySelector('[data-testid="drill-modal"]');
          const ids = Array.from(modal.querySelectorAll('tbody tr')).map(tr => tr.cells[0].textContent.trim());
          const snapshotId = modal.querySelector('.hwe-modal-head code')?.textContent?.trim();
          return { snapshotId, ids };
        })()`);
        assert.deepEqual(drillInfo.ids, ["SL-1", "SL-2", "SL-3", "SL-6"]);
        assert.match(drillInfo.snapshotId, /^[0-9a-f]{32}$/);
        await browser.eval(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))`);
        await waitFor(() => browser.eval(`!document.querySelector('[data-testid="drill-modal"]')`), { label: "drill modal closed on Escape" });
        record("synthetic-drill-and-export", { snapshot_id: drillInfo.snapshotId, row_ids: drillInfo.ids });

        // Language switch zh -> en -> zh
        await browser.eval(`document.querySelector('[data-lang-switch="en"]').click()`);
        const enCheck = await browser.eval(`(() => ({
          lang: document.querySelector('.hwe-root')?.dataset?.lang,
          title: document.querySelector('.hwe-title-box h2')?.textContent,
          banner: document.querySelector('[data-testid="data-mode-banner"]')?.textContent,
          excText: document.querySelector('[data-widget-id="table-exceptions"]')?.textContent
        }))()`);
        assert.equal(enCheck.lang, "en");
        assert.match(enCheck.title, /Executive Home/);
        assert.match(enCheck.banner, /Synthetic Preview Mode/);
        assert.match(enCheck.excText, /EX-1/);
        assert.match(enCheck.excText, /Partial delivery follow-up/);
        assert.ok(!enCheck.excText.includes("No Permission"), "management actor must not have redacted cells");
        await browser.eval(`document.querySelector('[data-lang-switch="zh"]').click()`);
        const zhBack = await browser.eval(`document.querySelector('.hwe-title-box h2')?.textContent`);
        assert.match(zhBack, /经营首页/);
        record("synthetic-language-switch", { en_title: enCheck.title, zh_title: zhBack });

        // Shared filter -> authorized empty state (S-ABSENT)
        await browser.eval(`(() => {
          const input = document.querySelector('input[name="item"]');
          input.value = "S-ABSENT";
          input.dispatchEvent(new Event("input", { bubbles: true }));
          document.querySelector('[data-testid="filter-apply"]').click();
        })()`);
        await waitFor(() => browser.eval(`document.querySelector('[data-widget-id="kpi-sales-orders"]')?.dataset?.status === "empty"`), { label: "empty state after S-ABSENT filter" });
        const emptyText = await browser.eval(`document.querySelector('[data-widget-id="kpi-sales-orders"]')?.textContent`);
        assert.match(emptyText, /暂无匹配记录/);
        await browser.eval(`document.querySelector('[data-testid="filter-reset"]').click()`);
        await waitFor(() => browser.eval(`document.querySelector('[data-widget-id="kpi-sales-orders"]')?.dataset?.status === "ok"`), { label: "reset restored ok state" });
        record("synthetic-empty-state-and-reset", { filter_item: "S-ABSENT", status: "empty" });

        // Mobile 390x844
        await browser.setViewport(390, 844, true);
        await sleep(150);
        const mobileCheck = await browser.eval(`(() => ({
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          overflowX: document.documentElement.scrollWidth - window.innerWidth,
          kpiColumns: getComputedStyle(document.querySelector('.hwe-kpi-grid')).gridTemplateColumns.split(' ').length
        }))()`);
        assert.ok(mobileCheck.overflowX <= 1, `Mobile overflowX=${mobileCheck.overflowX}`);
        assert.equal(mobileCheck.kpiColumns, 1);
        const shotMobile = path.join(shotsDir, "synthetic-management-mobile.png");
        await browser.screenshot(shotMobile);
        evidence.screenshots.push(shotMobile);
        record("synthetic-management-mobile-390x844", mobileCheck);
      } finally {
        await srv.stop();
      }
    }

    // 2. Loading state (artificial server delay)
    {
      const srv = await startSyntheticServer(args.python, { actor: "management", delayMs: 450 });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-home`);
        const sawLoading = await waitFor(() => browser.eval(`document.querySelectorAll('[data-state="loading"]').length >= 4`), { timeoutMs: 5000, intervalMs: 25, label: "loading state" });
        assert.equal(sawLoading, true);
        await waitFor(() => browser.eval(`document.querySelector('[data-widget-id="kpi-sales-drafts"]')?.dataset?.status === "ok"`), { timeoutMs: 8000, label: "loaded after delay" });
        record("synthetic-loading-state", { observed_loading_cards: true, transitioned_to_ok: true });
      } finally {
        await srv.stop();
      }
    }

    // 3. Role visibility (warehouse, sales) and field redaction (management_redacted)
    for (const roleCase of [
      { actor: "warehouse", expectVisible: ["warehouse_native_home"], expectHidden: "经营首页", expectRow: "SLG-1" },
      { actor: "sales", expectVisible: [], expectHidden: "经营首页", expectState: "no_permission" },
      { actor: "management_redacted", expectVisible: ["management_home", "warehouse_native_home"], expectRedacted: true },
    ]) {
      const srv = await startSyntheticServer(args.python, { actor: roleCase.actor });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-home`);
        await waitFor(() => browser.eval(`Boolean(document.querySelector('.hwe-root'))`), { label: `root rendered for ${roleCase.actor}` });
        if (roleCase.expectVisible.length) {
          await waitFor(() => browser.eval(`document.querySelectorAll('[data-state="loading"]').length === 0`), { label: `loaded for ${roleCase.actor}` });
        }
        const state = await browser.eval(`(() => ({
          tabs: Array.from(document.querySelectorAll('[data-panel-tab]')).map(el => el.dataset.panelTab),
          hiddenNote: document.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "",
          noPermCount: document.querySelectorAll('[data-state="no_permission"]').length,
          bodyText: document.querySelector('.hwe-root')?.textContent || "",
          redactedCount: document.querySelectorAll('.hwe-redacted').length
        }))()`);
        assert.deepEqual(state.tabs, roleCase.expectVisible);
        if (roleCase.expectHidden) assert.match(state.hiddenNote, new RegExp(roleCase.expectHidden));
        if (roleCase.expectRow) assert.match(state.bodyText, new RegExp(roleCase.expectRow));
        if (roleCase.expectState === "no_permission") assert.ok(state.noPermCount >= 1);
        if (roleCase.expectRedacted) assert.ok(state.redactedCount >= 1);
        record(`synthetic-role-${roleCase.actor}`, {
          tabs: state.tabs,
          no_permission_blocks: state.noPermCount,
          redacted_cells: state.redactedCount,
        });
      } finally {
        await srv.stop();
      }
    }

    // 4. Delayed state & Source Unavailable failure state
    {
      const srv = await startSyntheticServer(args.python, { actor: "management", health: "delayed" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-home`);
        await waitFor(() => browser.eval(`document.querySelector('[data-widget-id="kpi-sales-drafts"]')?.dataset?.status === "delayed"`), { label: "delayed status" });
        const delayed = await browser.eval(`(() => ({
          badges: document.querySelectorAll('.hwe-delayed-badge').length,
          text: document.querySelector('[data-widget-id="kpi-sales-drafts"]')?.textContent || ""
        }))()`);
        assert.ok(delayed.badges >= 4);
        assert.match(delayed.text, /SOURCE_REFRESH_UNCONFIRMED/);
        assert.match(delayed.text, /1/);
        record("synthetic-delayed-state", { delayed_badges: delayed.badges });
      } finally {
        await srv.stop();
      }
    }
    {
      const srv = await startSyntheticServer(args.python, { actor: "management", health: "source_unavailable" });
      try {
        await browser.clearState();
        await browser.setViewport(1280, 720, false);
        await browser.navigate(`${srv.origin}/expansion-home`);
        await waitFor(() => browser.eval(`document.querySelector('[data-widget-id="kpi-sales-drafts"]')?.dataset?.status === "source_unavailable"`), { label: "source_unavailable status" });
        const failed = await browser.eval(`(() => ({
          alerts: document.querySelectorAll('[data-state="source_unavailable"]').length,
          hasRetry: Boolean(document.querySelector('[data-state="source_unavailable"] button')),
          text: document.querySelector('[data-widget-id="kpi-sales-drafts"]')?.textContent || ""
        }))()`);
        assert.ok(failed.alerts >= 4);
        assert.equal(failed.hasRetry, true);
        assert.match(failed.text, /SOURCE_UNCONFIRMED/);
        record("synthetic-failure-state", { unavailable_cards: failed.alerts, has_retry_button: failed.hasRetry });
      } finally {
        await srv.stop();
      }
    }

    // 5. Live isolated ERPNext Desk (/desk/hardware-workbench)
    if (args.nativeUrl) {
      const base = args.nativeUrl.replace(/\/$/, "");
      // 5a. Authorized Stock User (p0.stock@example.invalid)
      await browser.clearState();
      await browser.setViewport(1280, 720, false);
      await browser.navigate(`${base}/login`);
      const loginOk = await browser.eval(`(async () => {
        const res = await fetch("/api/method/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ usr: "p0.stock@example.invalid", pwd: "p0-local-only" })
        });
        return res.status;
      })()`);
      assert.equal(loginOk, 200, "p0.stock login must succeed");
      await browser.navigate(`${base}/desk/hardware-workbench`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('#hwExpansionHome [data-testid="data-mode-banner"]') && document.querySelectorAll('#hwExpansionHome [data-state="loading"]').length === 0)`), { timeoutMs: 20000, label: "native Desk workbench loaded" });

      // Click demo-period preset to fetch real P0 Stock Ledger Entries
      await browser.eval(`(() => {
        const item = document.querySelector('#hwExpansionHome input[name="item"]');
        item.value = "P0-AC-GOGGLES";
        item.dispatchEvent(new Event("input", { bubbles: true }));
        document.querySelector('#hwExpansionHome [data-date-preset="p0"]').click();
      })()`);
      await waitFor(() => browser.eval(`document.querySelector('#hwExpansionHome [data-widget-id="table-stock-movements"]')?.dataset?.status === "ok"`), { timeoutMs: 15000, label: "native warehouse.movements loaded" });

      const nativeDesktop = await browser.eval(`(() => {
        const exp = document.getElementById('hwExpansionHome');
        const banner = exp.querySelector('[data-testid="data-mode-banner"]')?.textContent || "";
        const tableText = exp.querySelector('[data-widget-id="table-stock-movements"]')?.textContent || "";
        const svg = exp.querySelector('#chart-stock-movements-canvas svg');
        const svgRect = svg ? svg.getBoundingClientRect() : null;
        return {
          banner,
          hasNativeMenu: Boolean(document.querySelector('.hw-nav')),
          hasWorkbenchCards: document.querySelectorAll('.hw-grid .hw-card').length > 0,
          hasChartSvg: Boolean(svg && svgRect && svgRect.width > 100),
          hasNativeTag: tableText.includes("erpnext:Stock Ledger Entry"),
          hasTransferMinus3: tableText.includes("-3"),
          hasTransferPlus3: tableText.includes("3"),
          hasGoggles: tableText.includes("P0-AC-GOGGLES"),
          hiddenNote: exp.querySelector('[data-testid="hidden-panels-note"]')?.textContent || "",
          overflowX: document.documentElement.scrollWidth - window.innerWidth
        };
      })()`);
      assert.match(nativeDesktop.banner, /原生接口模式/);
      assert.equal(nativeDesktop.hasNativeMenu, true);
      assert.equal(nativeDesktop.hasWorkbenchCards, true);
      assert.equal(nativeDesktop.hasChartSvg, true);
      assert.equal(nativeDesktop.hasNativeTag, true);
      assert.equal(nativeDesktop.hasTransferMinus3, true);
      assert.equal(nativeDesktop.hasTransferPlus3, true);
      assert.equal(nativeDesktop.hasGoggles, true);
      assert.match(nativeDesktop.hiddenNote, /经营首页/);

      // Verify drill modal on live native snapshot
      await browser.eval(`document.querySelector('#hwExpansionHome [data-widget-id="table-stock-movements"] [data-drill-metric="warehouse.movements"]').click()`);
      await waitFor(() => browser.eval(`document.querySelectorAll('[data-testid="drill-modal"] tbody tr').length >= 2`), { label: "native drill rows" });
      const nativeDrillRows = await browser.eval(`document.querySelectorAll('[data-testid="drill-modal"] tbody tr').length`);
      await browser.eval(`document.querySelector('[data-testid="drill-close"]').click()`);

      // Verify language toggle in Desk
      await browser.eval(`document.querySelector('#hwExpansionHome [data-lang-switch="en"]').click()`);
      const nativeEn = await browser.eval(`document.querySelector('#hwExpansionHome [data-testid="data-mode-banner"]')?.textContent`);
      assert.match(nativeEn, /Native API Mode/);
      await browser.eval(`document.querySelector('#hwExpansionHome [data-lang-switch="zh"]').click()`);

      const shotNativeDesktop = path.join(shotsDir, "native-stock-desktop.png");
      await browser.screenshot(shotNativeDesktop, true);
      evidence.screenshots.push(shotNativeDesktop);
      record("native-desk-stock-desktop", {
        viewport: "1280x720",
        native_menu: nativeDesktop.hasNativeMenu,
        chart_svg: nativeDesktop.hasChartSvg,
        drill_rows: nativeDrillRows,
        overflow_x: nativeDesktop.overflowX,
      });

      // Mobile 390x844 on live Desk
      await browser.setViewport(390, 844, true);
      await sleep(200);
      const nativeMobile = await browser.eval(`(() => ({
        innerWidth: window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        overflowX: document.documentElement.scrollWidth - window.innerWidth,
        hasMobileToggle: Boolean(document.querySelector('.hw-toggle'))
      }))()`);
      assert.ok(nativeMobile.overflowX <= 1, `Native mobile overflowX=${nativeMobile.overflowX}`);
      assert.equal(nativeMobile.hasMobileToggle, true);
      const shotNativeMobile = path.join(shotsDir, "native-stock-mobile.png");
      await browser.screenshot(shotNativeMobile);
      evidence.screenshots.push(shotNativeMobile);
      record("native-desk-stock-mobile-390x844", nativeMobile);

      // 5b. Unauthorized Sales User (p0.sales@example.invalid) on live Desk
      await browser.clearState();
      await browser.setViewport(1280, 720, false);
      await browser.navigate(`${base}/login`);
      const salesLogin = await browser.eval(`(async () => {
        const res = await fetch("/api/method/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ usr: "p0.sales@example.invalid", pwd: "p0-local-only" })
        });
        return res.status;
      })()`);
      assert.equal(salesLogin, 200);
      await browser.navigate(`${base}/desk/hardware-workbench`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('#hwExpansionHome [data-state="no_permission"]'))`), { timeoutMs: 20000, label: "native sales no_permission" });
      const nativeSales = await browser.eval(`(() => ({
        banner: document.querySelector('#hwExpansionHome [data-testid="data-mode-banner"]')?.textContent || "",
        noPermCount: document.querySelectorAll('#hwExpansionHome [data-state="no_permission"]').length,
        hasNativeMenu: Boolean(document.querySelector('.hw-nav')),
        hasSalesCard: (document.querySelector('.hw-grid')?.textContent || "").includes("销售管理"),
        disclosedStock: (document.querySelector('#hwExpansionHome')?.textContent || "").includes("P0-AC-GOGGLES")
      }))()`);
      assert.match(nativeSales.banner, /原生接口模式/);
      assert.ok(nativeSales.noPermCount >= 1);
      assert.equal(nativeSales.hasNativeMenu, true);
      assert.equal(nativeSales.hasSalesCard, true);
      assert.equal(nativeSales.disclosedStock, false);
      record("native-desk-sales-role-isolation", nativeSales);
    }

    // Separate expected 503 failure-test logs and ephemeral-port socket.io origin logs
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
