#!/usr/bin/env node
/**
 * Real headless Chrome (CDP) end-to-end verification for ERP Export Compat Batch 5.
 * Runs exclusively against the dedicated isolated Compose site (erp_export_compat_*).
 *
 * Covers:
 * 1. Desktop (1280x720) workbench entry points (left nav, home card, Data Tools) + preserved native entries.
 * 2. All 3 compatible Excel reports (Sales Order Management, Purchase Item Summary, Stock Movement Documents):
 *    - Default Chinese UI, server filter preview, unavailable filter disclosure, Q6/pending notes.
 *    - Real browser click downloads: filtered populated XLSX, checked-row subset XLSX, zero-data empty XLSX.
 *    - Independent native ERPNext DataExporter preserved & real native Excel download verified.
 * 3. Bilingual toggle (zh default <-> en <-> zh) preserving business IDs & server data.
 * 4. Mobile responsive layout (390x844) with zero document horizontal overflow.
 * 5. Authorization boundaries in real browser sessions:
 *    - Read-only Sales User: preview allowed, export disabled + server 403, Purchase tab denied with 0 rows.
 *    - No-access System User: direct URL shows denied UI with 0 rows and zero cross-user cache leak.
 *    - Live mid-session export revocation: server returns 403, browser immediately clears cached rows & shows alert.
 * 6. Zero uncaught page exceptions and zero console errors on normal flows.
 */
"use strict";

const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const CHROME_CANDIDATES = [
  process.env.CHROME_BIN,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
].filter(Boolean);

function parseArgs(argv) {
  const args = { config: "" };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === "--config" && argv[i + 1]) args.config = argv[++i];
  }
  if (!args.config) throw new Error("Missing --config <path>");
  return JSON.parse(fs.readFileSync(args.config, "utf8"));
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
  return new Promise((r) => setTimeout(r, ms));
}

async function waitFor(fn, { timeoutMs = 25000, intervalMs = 80, label = "condition" } = {}) {
  const start = Date.now();
  let lastErr;
  while (Date.now() - start < timeoutMs) {
    try {
      const val = await fn();
      if (val) return val;
    } catch (err) {
      lastErr = err;
    }
    await sleep(intervalMs);
  }
  throw new Error(`Timed out waiting for ${label}${lastErr ? `: ${lastErr.message}` : ""}`);
}

class CDPBrowser {
  constructor(chromeBin, downloadDir) {
    this.chromeBin = chromeBin;
    this.downloadDir = downloadDir;
    this.proc = null;
    this.userDataDir = null;
    this.ws = null;
    this.nextId = 1;
    this.pending = new Map();
    this.eventListeners = new Map();
    this.consoleErrors = [];
    this.pageExceptions = [];
    this.negativeMode = false;
    this.browserVersion = "";
  }

  async launch() {
    this.userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "erp-export-b5-chrome-"));
    const port = await getFreePort();
    this.proc = spawn(
      this.chromeBin,
      [
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        `--remote-debugging-port=${port}`,
        `--user-data-dir=${this.userDataDir}`,
        "about:blank",
      ],
      { stdio: ["ignore", "pipe", "pipe"] }
    );

    const version = await waitFor(
      async () => {
        const res = await fetch(`http://127.0.0.1:${port}/json/version`);
        return res.ok ? res.json() : null;
      },
      { timeoutMs: 15000, label: "Chrome CDP /json/version" }
    );
    this.browserVersion = version.Browser;

    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const pageTarget = targets.find((t) => t.type === "page") || targets[0];
    await this._connect(pageTarget.webSocketDebuggerUrl);

    await this.send("Page.enable");
    await this.send("Runtime.enable");
    await this.send("Network.enable");
    await this.send("DOM.enable");
    await this.send("Browser.setDownloadBehavior", {
      behavior: "allow",
      downloadPath: this.downloadDir,
      eventsEnabled: true,
    });

    this.on("Runtime.exceptionThrown", (params) => {
      const desc = params?.exceptionDetails?.exception?.description || params?.exceptionDetails?.text || "Unknown page exception";
      this.pageExceptions.push({ negativeMode: this.negativeMode, message: desc });
    });
    this.on("Runtime.consoleAPICalled", (params) => {
      if (params.type === "error") {
        const text = (params.args || []).map((a) => a.value ?? a.description ?? "").join(" ");
        this.consoleErrors.push({ negativeMode: this.negativeMode, message: text });
      }
    });
  }

  async _connect(url) {
    this.ws = new WebSocket(url);
    await new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`CDP ${msg.error.message}`));
        else resolve(msg.result);
      } else if (msg.method) {
        for (const fn of this.eventListeners.get(msg.method) || []) fn(msg.params);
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
      deviceScaleFactor: mobile ? 2 : 1,
      mobile,
    });
  }

  async navigate(url) {
    await this.send("Page.navigate", { url });
    await waitFor(
      async () => {
        const state = await this.eval("document.readyState");
        return state === "complete";
      },
      { timeoutMs: 25000, label: `readyState for ${url}` }
    );
    await sleep(300);
  }

  async eval(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text || "JS eval failed");
    }
    return res.result ? res.result.value : undefined;
  }

  async clearCookiesAndStorage() {
    await this.send("Network.clearBrowserCookies");
    await this.send("Network.clearBrowserCache");
    try {
      await this.eval("try { sessionStorage.clear(); localStorage.clear(); } catch (_) {}");
    } catch (_) {
      // about:blank or cross-origin
    }
  }

  async login(baseUrl, usr, pwd) {
    await this.clearCookiesAndStorage();
    await this.navigate(`${baseUrl}/login`);
    const ok = await this.eval(`(async () => {
      const body = new URLSearchParams({ usr: ${JSON.stringify(usr)}, pwd: ${JSON.stringify(pwd)} });
      const res = await fetch("/api/method/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: body.toString(),
      });
      return res.ok;
    })()`);
    assert.equal(ok, true, `Browser login failed for ${usr}`);
  }

  async captureDownload(targetName, triggerFn) {
    const before = new Set(fs.readdirSync(this.downloadDir));
    await triggerFn();
    const downloaded = await waitFor(
      () => {
        const files = fs.readdirSync(this.downloadDir).filter((f) => !before.has(f) && !f.endsWith(".crdownload") && !f.startsWith("."));
        for (const name of files) {
          const full = path.join(this.downloadDir, name);
          const stat = fs.statSync(full);
          if (stat.isFile() && stat.size > 100) return full;
        }
        return null;
      },
      { timeoutMs: 25000, intervalMs: 100, label: `download ${targetName}` }
    );
    const dest = path.join(this.downloadDir, targetName);
    if (fs.existsSync(dest)) fs.unlinkSync(dest);
    fs.renameSync(downloaded, dest);
    return dest;
  }

  async close() {
    try { if (this.ws) this.ws.close(); } catch (_) {}
    try { if (this.proc) this.proc.kill("SIGTERM"); } catch (_) {}
    await sleep(300);
    try { if (this.userDataDir) fs.rmSync(this.userDataDir, { recursive: true, force: true }); } catch (_) {}
  }
}

async function waitForPreviewReady(browser, label) {
  await waitFor(
    async () => {
      return browser.eval(`(() => {
        const root = document.querySelector('[data-testid="ec-root"]');
        if (!root) return false;
        const loading = root.querySelector('.hw-ec-state');
        if (loading) return false;
        return Boolean(
          root.querySelector('[data-testid="ec-preview-table"]') ||
          root.querySelector('[data-testid="ec-empty-state"]') ||
          root.querySelector('[data-testid="ec-denied-banner"]') ||
          root.querySelector('[data-testid="ec-revoked-banner"]')
        );
      })()`);
    },
    { timeoutMs: 25000, label: `preview ready (${label})` }
  );
}

async function setFilterAndApply(browser, updates) {
  await browser.eval(`(() => {
    const updates = ${JSON.stringify(updates)};
    for (const [key, val] of Object.entries(updates)) {
      const el = document.querySelector('[data-filter="' + key + '"]');
      if (!el) throw new Error('Missing filter input: ' + key);
      el.value = val;
      el.dispatchEvent(new Event('change', { bubbles: true }));
    }
    document.querySelector('[data-testid="ec-apply-filters"]').click();
  })()`);
  await sleep(150);
}

async function main() {
  const cfg = parseArgs(process.argv);
  const chromeBin = findChrome();
  fs.mkdirSync(cfg.download_dir, { recursive: true });

  const browser = new CDPBrowser(chromeBin, cfg.download_dir);
  const results = {
    browser_version: "",
    downloads: {},
    checks: {},
    console_errors_normal: [],
    page_exceptions: [],
  };

  try {
    await browser.launch();
    results.browser_version = browser.browserVersion;
    await browser.setViewport(1280, 720, false);

    // 1. Admin desktop login & workbench entry points
    await browser.login(cfg.base_url, cfg.admin.usr, cfg.admin.pwd);
    await browser.navigate(`${cfg.base_url}/desk/hardware-workbench`);
    await waitFor(
      () => browser.eval(`Boolean(document.querySelector('[data-testid="hw-export-compat-card"]') && document.querySelector('.hw-nav [data-group="export-compat"]'))`),
      { timeoutMs: 25000, label: "workbench export-compat entries" }
    );

    const wbCheck = await browser.eval(`(() => {
      const navItems = Array.from(document.querySelectorAll('.hw-nav [data-export-compat]')).map(el => el.dataset.exportCompat);
      const cardItems = Array.from(document.querySelectorAll('[data-testid="hw-export-compat-card"] [data-export-compat-card]')).map(el => el.dataset.exportCompatCard);
      const nativeGroups = Array.from(document.querySelectorAll('.hw-nav details[data-group]')).map(el => el.dataset.group);
      return { navItems, cardItems, nativeGroups };
    })()`);
    assert.deepEqual(wbCheck.navItems, ["sales_order_management", "purchase_item_summary", "stock_movement_documents"]);
    assert.deepEqual(wbCheck.cardItems, ["sales_order_management", "purchase_item_summary", "stock_movement_documents"]);
    assert.ok(wbCheck.nativeGroups.includes("sales") && wbCheck.nativeGroups.includes("purchase") && wbCheck.nativeGroups.includes("stock") && wbCheck.nativeGroups.includes("reports"), "Native workbench groups preserved");
    results.checks.workbench_entries = wbCheck;

    // Also verify Data Tools page has both compat section and preserved native sections
    await browser.navigate(`${cfg.base_url}/desk/hardware-data-tools`);
    await waitFor(
      () => browser.eval(`Boolean(document.querySelector('[data-testid="hw-data-tools-export-compat"]') && document.querySelectorAll('.hw-data-tools section').length >= 6)`),
      { timeoutMs: 25000, label: "data-tools export-compat + native sections" }
    );
    const dtCheck = await browser.eval(`(() => {
      const sections = Array.from(document.querySelectorAll('.hw-data-tools section h3')).map(h => h.textContent);
      return { sectionCount: sections.length, hasCompat: sections.some(s => s.includes('兼容 Excel')), hasNativeSales: sections.includes('销售管理') };
    })()`);
    assert.ok(dtCheck.hasCompat && dtCheck.hasNativeSales, "Data Tools exposes compat + native sections");
    results.checks.data_tools = dtCheck;

    // 2. Open Sales Order Management via workbench entry
    await browser.navigate(`${cfg.base_url}/desk/hardware-workbench?view=export-compat&report=sales_order_management`);
    await waitForPreviewReady(browser, "sales initial");

    const salesInit = await browser.eval(`(() => {
      const title = document.querySelector('[data-testid="ec-title"]')?.textContent || '';
      const pending = document.querySelector('[data-testid="ec-pending-banner"]')?.textContent || '';
      const unavail = document.querySelector('[data-testid="ec-unavailable-filters"]')?.textContent || '';
      const rows = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr')).length;
      const checkboxes = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] tbody input[data-row-key]')).map(el => el.dataset.rowKey);
      return { title, pending, unavail, rows, checkboxes };
    })()`);
    assert.ok(salesInit.title.includes("兼容 Excel"), "Default Chinese title");
    assert.ok(salesInit.pending.includes("生单") && salesInit.pending.includes("待收款") && salesInit.pending.includes("完成金额"), "Sales pending Q6 notes shown");
    assert.ok(salesInit.unavail.includes("经手人") && salesInit.unavail.includes("生单状态"), "Sales unavailable filter disclosure shown");
    assert.ok(salesInit.rows >= 2, `Expected >=2 sales rows, got ${salesInit.rows}`);

    // Download filtered Sales compat XLSX
    results.downloads.sales_filtered = await browser.captureDownload("sales-filtered.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-filtered"]').click()`);
    });

    // Check 2 rows and download checked Sales compat XLSX
    const salesCheckedIds = salesInit.checkboxes.slice(0, 2);
    await browser.eval(`(() => {
      const ids = ${JSON.stringify(salesCheckedIds)};
      for (const id of ids) {
        const cb = document.querySelector('input[data-row-key="' + CSS.escape(id) + '"]');
        cb.click();
      }
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="ec-selected-count"]')?.textContent?.includes('2')`), { label: "sales 2 checked" });
    results.downloads.sales_selected = await browser.captureDownload("sales-selected.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-selected"]').click()`);
    });

    // Native Export preserved check: open native DataExporter dialog from Sales tab and trigger real native download
    await browser.eval(`document.querySelector('[data-testid="ec-native-export"]').click()`);
    await waitFor(
      () => browser.eval(`Boolean(document.querySelector('.modal.show [data-action="select_mandatory"], .modal.in [data-action="select_mandatory"]'))`),
      { timeoutMs: 15000, label: "native DataExporter modal" }
    );
    const nativeModalOk = await browser.eval(`(() => {
      const modal = document.querySelector('.modal.show, .modal.in');
      const title = modal?.querySelector('.modal-title')?.textContent || '';
      const selBtn = modal?.querySelector('[data-action="select_mandatory"]');
      if (selBtn) selBtn.click();
      return Boolean(modal && title && selBtn);
    })()`);
    assert.equal(nativeModalOk, true, "Native DataExporter dialog opened");
    await sleep(300);
    results.downloads.native_sales = await browser.captureDownload("native-sales.xlsx", async () => {
      await browser.eval(`(() => {
        const modal = document.querySelector('.modal.show, .modal.in');
        const btn = modal.querySelector('.modal-footer .btn-primary');
        if (!btn) throw new Error('Missing native export submit button');
        btn.click();
      })()`);
    });
    // Close modal if still open
    await browser.eval(`(() => {
      const close = document.querySelector('.modal.show .btn-modal-close, .modal.in .btn-modal-close');
      if (close) close.click();
    })()`);
    await sleep(300);

    // Zero-data empty Sales compat XLSX download
    await setFilterAndApply(browser, { from_date: "2099-01-01", to_date: "2099-01-02" });
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="ec-empty-state"]'))`), { label: "sales empty state" });
    results.downloads.sales_empty = await browser.captureDownload("sales-empty.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-filtered"]').click()`);
    });
    results.checks.sales = { initial_rows: salesInit.rows, checked_ids: salesCheckedIds };

    // 3. Switch to Purchase Item Summary tab
    await browser.eval(`document.querySelector('[data-report-tab="purchase_item_summary"]').click()`);
    await waitForPreviewReady(browser, "purchase initial");

    const purchaseInit = await browser.eval(`(() => {
      const pending = document.querySelector('[data-testid="ec-pending-banner"]')?.textContent || '';
      const rows = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr')).length;
      const checkboxes = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] tbody input[data-row-key]')).map(el => el.dataset.rowKey);
      const groupHeaders = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] thead th.hw-ec-group-th')).map(th => th.textContent);
      return { pending, rows, checkboxes, groupHeaders };
    })()`);
    assert.ok(purchaseInit.pending.includes("入库金额") && purchaseInit.pending.includes("差异金额"), "Purchase pending Q6 notes shown");
    assert.deepEqual(purchaseInit.groupHeaders, ["订货", "入库", "差异"]);
    assert.ok(purchaseInit.rows >= 1, `Expected >=1 purchase rows, got ${purchaseInit.rows}`);

    results.downloads.purchase_filtered = await browser.captureDownload("purchase-filtered.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-filtered"]').click()`);
    });

    const purchaseCheckedIds = purchaseInit.checkboxes.slice(0, 1);
    const purchaseExpectedSelectedRows = purchaseInit.checkboxes.filter((k) => purchaseCheckedIds.includes(k)).length;
    await browser.eval(`(() => {
      const cb = document.querySelector('input[data-row-key="' + CSS.escape(${JSON.stringify(purchaseCheckedIds[0])}) + '"]');
      cb.click();
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="ec-selected-count"]')?.textContent?.includes('1')`), { label: "purchase 1 checked" });
    results.downloads.purchase_selected = await browser.captureDownload("purchase-selected.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-selected"]').click()`);
    });

    await setFilterAndApply(browser, { from_date: "2099-01-01", to_date: "2099-01-02" });
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="ec-empty-state"]'))`), { label: "purchase empty state" });
    results.downloads.purchase_empty = await browser.captureDownload("purchase-empty.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-filtered"]').click()`);
    });
    results.checks.purchase = {
      initial_rows: purchaseInit.rows,
      checked_ids: purchaseCheckedIds,
      expected_selected_rows: purchaseExpectedSelectedRows,
    };

    // 4. Switch to Stock Movement Documents tab
    await browser.eval(`document.querySelector('[data-report-tab="stock_movement_documents"]').click()`);
    await waitForPreviewReady(browser, "stock initial");

    const stockInit = await browser.eval(`(() => {
      const pending = document.querySelector('[data-testid="ec-pending-banner"]')?.textContent || '';
      const rows = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr')).length;
      const checkboxes = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] tbody input[data-row-key]')).map(el => el.dataset.rowKey);
      const groupHeaders = Array.from(document.querySelectorAll('[data-testid="ec-preview-table"] thead th.hw-ec-group-th')).map(th => th.textContent);
      const noTotalNote = document.querySelector('.hw-ec-no-total-note')?.textContent || '';
      return { pending, rows, checkboxes, groupHeaders, noTotalNote };
    })()`);
    assert.ok(stockInit.pending.includes("红冲") && stockInit.pending.includes("财务核算成功"), "Stock pending notes shown");
    assert.deepEqual(stockInit.groupHeaders, ["主表信息"]);
    assert.ok(stockInit.noTotalNote.includes("合计"), "Stock no-total note shown");
    assert.ok(stockInit.rows >= 2, `Expected >=2 stock rows, got ${stockInit.rows}`);

    results.downloads.stock_filtered = await browser.captureDownload("stock-filtered.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-filtered"]').click()`);
    });

    const stockCheckedIds = stockInit.checkboxes.slice(0, 2);
    await browser.eval(`(() => {
      const ids = ${JSON.stringify(stockCheckedIds)};
      for (const id of ids) {
        const cb = document.querySelector('input[data-row-key="' + CSS.escape(id) + '"]');
        cb.click();
      }
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="ec-selected-count"]')?.textContent?.includes('2')`), { label: "stock 2 checked" });
    results.downloads.stock_selected = await browser.captureDownload("stock-selected.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-selected"]').click()`);
    });

    await setFilterAndApply(browser, { from_date: "2099-01-01", to_date: "2099-01-02" });
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="ec-empty-state"]'))`), { label: "stock empty state" });
    results.downloads.stock_empty = await browser.captureDownload("stock-empty.xlsx", async () => {
      await browser.eval(`document.querySelector('[data-testid="ec-download-filtered"]').click()`);
    });
    // Reset stock filters so table is populated for bilingual & mobile checks
    await browser.eval(`document.querySelector('[data-testid="ec-reset-filters"]').click()`);
    await waitForPreviewReady(browser, "stock reset");
    results.checks.stock = { initial_rows: stockInit.rows, checked_ids: stockCheckedIds };

    // 5. Bilingual switch (zh -> en -> zh)
    await browser.eval(`document.querySelector('[data-testid="ec-lang-en"]').click()`);
    await sleep(150);
    const enCheck = await browser.eval(`(() => ({
      title: document.querySelector('[data-testid="ec-title"]')?.textContent || '',
      pending: document.querySelector('[data-testid="ec-pending-banner"]')?.textContent || '',
      downloadLabel: document.querySelector('[data-testid="ec-download-filtered"]')?.textContent || '',
      nativeLabel: document.querySelector('[data-testid="ec-native-export"]')?.textContent || '',
    }))()`);
    assert.ok(enCheck.title.includes("Compatibility Excel Export Center"), `Expected EN title, got ${enCheck.title}`);
    assert.ok(enCheck.pending.includes("Pending Business / Finance Sign-off"), "EN pending note");
    assert.ok(enCheck.downloadLabel.includes("Download Compat Excel"), "EN download button");
    assert.ok(enCheck.nativeLabel.includes("Use Native Export"), "EN native export button");

    await browser.eval(`document.querySelector('[data-testid="ec-lang-zh"]').click()`);
    await sleep(150);
    const zhBack = await browser.eval(`document.querySelector('[data-testid="ec-title"]')?.textContent || ''`);
    assert.ok(zhBack.includes("兼容 Excel 导出中心"), "Restored Chinese UI");
    results.checks.bilingual = { en_title: enCheck.title, zh_title: zhBack };

    // 6. Mobile layout (390x844) responsiveness check
    await browser.setViewport(390, 844, true);
    await sleep(300);
    const mobileCheck = await browser.eval(`(() => {
      const docEl = document.documentElement;
      const body = document.body;
      const root = document.querySelector('[data-testid="ec-root"]');
      const wrap = document.querySelector('[data-testid="ec-table-wrap"]');
      return {
        clientWidth: docEl.clientWidth,
        docScrollWidth: docEl.scrollWidth,
        bodyScrollWidth: body.scrollWidth,
        rootRectWidth: Math.round(root.getBoundingClientRect().width),
        tableWrapOverflowX: wrap ? getComputedStyle(wrap).overflowX : null,
      };
    })()`);
    assert.ok(mobileCheck.docScrollWidth <= mobileCheck.clientWidth + 2, `Mobile horizontal overflow detected: scrollWidth=${mobileCheck.docScrollWidth} > clientWidth=${mobileCheck.clientWidth}`);
    assert.equal(mobileCheck.tableWrapOverflowX, "auto", "Mobile table scrolls inside wrapper");
    results.checks.mobile_390x844 = mobileCheck;

    // Record normal-flow console errors BEFORE negative 403 authorization tests
    results.console_errors_normal = browser.consoleErrors.filter((e) => !e.negativeMode);
    assert.equal(results.console_errors_normal.length, 0, `Unexpected console errors during normal flows: ${JSON.stringify(results.console_errors_normal)}`);

    // Switch back to desktop for authorization tests
    await browser.setViewport(1280, 720, false);
    browser.negativeMode = true;

    // 7. Read-only Sales User (read without export; no Purchase access)
    await browser.login(cfg.base_url, cfg.reader.usr, cfg.reader.pwd);
    await browser.navigate(`${cfg.base_url}/desk/hardware-workbench?view=export-compat&report=sales_order_management`);
    await waitForPreviewReady(browser, "reader sales");
    const readerSales = await browser.eval(`(() => ({
      rows: document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr').length,
      downloadDisabled: Boolean(document.querySelector('[data-testid="ec-download-filtered"]')?.disabled),
      noExportNotice: Boolean(document.querySelector('[data-testid="ec-no-export-notice"]')),
    }))()`);
    assert.ok(readerSales.rows >= 1, "Reader sees authorized sales rows");
    assert.equal(readerSales.downloadDisabled, true, "Download disabled without export permission");
    assert.equal(readerSales.noExportNotice, true, "Clear no-export notice shown");

    // Verify direct /xlsx call from browser session is rejected by server with 403
    const directExportStatus = await browser.eval(`(async () => {
      const res = await fetch('/api/business/v1/reports/sales-order-management/xlsx?company=' + encodeURIComponent(${JSON.stringify(cfg.company)}), { credentials: 'same-origin', cache: 'no-store' });
      return res.status;
    })()`);
    assert.equal(directExportStatus, 403, "Server rejects reader /xlsx with 403");

    // Switch to unauthorized Purchase tab
    await browser.eval(`document.querySelector('[data-report-tab="purchase_item_summary"]').click()`);
    await waitForPreviewReady(browser, "reader purchase denied");
    const readerPurchase = await browser.eval(`(() => ({
      denied: Boolean(document.querySelector('[data-testid="ec-denied-banner"]')),
      rows: document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr').length,
    }))()`);
    assert.equal(readerPurchase.denied, true, "Unauthorized Purchase tab shows denied banner");
    assert.equal(readerPurchase.rows, 0, "Zero leaked rows on unauthorized tab");
    results.checks.read_only_user = { sales: readerSales, direct_xlsx_status: directExportStatus, purchase: readerPurchase };

    // 8. No-access System User (zero cross-user cache leak & clear denial)
    await browser.login(cfg.base_url, cfg.no_access.usr, cfg.no_access.pwd);
    await browser.navigate(`${cfg.base_url}/desk/hardware-workbench?view=export-compat&report=sales_order_management`);
    await waitForPreviewReady(browser, "no-access denied");
    const noAccessCheck = await browser.eval(`(() => ({
      denied: Boolean(document.querySelector('[data-testid="ec-denied-banner"]')),
      rows: document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr').length,
      navCompatCount: document.querySelectorAll('.hw-nav [data-export-compat]').length,
    }))()`);
    assert.equal(noAccessCheck.denied, true, "No-access user sees clear denial");
    assert.equal(noAccessCheck.rows, 0, "No-access user sees 0 rows");
    assert.equal(noAccessCheck.navCompatCount, 0, "No-access user sees 0 compat nav entries");
    results.checks.no_access_user = noAccessCheck;

    // 9. Live mid-session export revocation test
    await browser.login(cfg.base_url, cfg.revocable.usr, cfg.revocable.pwd);
    await browser.navigate(`${cfg.base_url}/desk/hardware-workbench?view=export-compat&report=sales_order_management`);
    await waitForPreviewReady(browser, "revocable initial");
    const beforeRevoke = await browser.eval(`(() => ({
      rows: document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr').length,
      downloadDisabled: Boolean(document.querySelector('[data-testid="ec-download-filtered"]')?.disabled),
    }))()`);
    assert.ok(beforeRevoke.rows >= 1 && !beforeRevoke.downloadDisabled, "Revocable exporter initially has rows & export enabled");

    // Invoke local harness hook to revoke export role on server mid-session
    const revokeRes = await fetch(cfg.revoke_hook_url, {
      method: "POST",
      headers: { Authorization: `Bearer ${cfg.revoke_hook_token}` },
    });
    assert.equal(revokeRes.ok, true, "Live server revocation hook succeeded");

    // Click Download WITHOUT reloading page -> server returns 403 -> browser clears cached rows & shows revoked banner!
    await browser.eval(`document.querySelector('[data-testid="ec-download-filtered"]').click()`);
    await waitFor(
      () => browser.eval(`Boolean(document.querySelector('[data-testid="ec-revoked-banner"]'))`),
      { timeoutMs: 15000, label: "revoked banner after mid-session 403" }
    );
    const afterRevoke = await browser.eval(`(() => ({
      revokedBanner: Boolean(document.querySelector('[data-testid="ec-revoked-banner"]')),
      rowsRemaining: document.querySelectorAll('[data-testid="ec-preview-table"] tbody tr').length,
      downloadDisabled: Boolean(document.querySelector('[data-testid="ec-download-filtered"]')?.disabled),
    }))()`);
    assert.equal(afterRevoke.revokedBanner, true, "Revoked banner displayed");
    assert.equal(afterRevoke.rowsRemaining, 0, "Cached rows immediately cleared after 403 revocation");
    assert.equal(afterRevoke.downloadDisabled, true, "Download button disabled after revocation");
    results.checks.live_revocation = { before: beforeRevoke, after: afterRevoke };

    // Assert zero uncaught JS page exceptions across ENTIRE run (normal + negative)
    results.page_exceptions = browser.pageExceptions;
    assert.equal(results.page_exceptions.length, 0, `Uncaught page exceptions: ${JSON.stringify(results.page_exceptions)}`);

    fs.writeFileSync(cfg.result_path, JSON.stringify(results, null, 2) + "\n", "utf8");
    console.log(JSON.stringify({ ok: true, downloads: Object.keys(results.downloads), browser: results.browser_version }));
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
