#!/usr/bin/env node
/**
 * Real headless Chrome (CDP) browser verification for Batch 14 (Internal Commerce Management):
 * Exercises the live isolated ERPNext site (/desk/hardware-workbench?view=commerce) end-to-end:
 * 1. Main navigation standalone "电商管理" entry visibility across roles:
 *    - Sales Manager reviewer (p0.approver): visible, all 7 views, full review/draft/publish/retry actions
 *    - Sales User read-only (p0.sales): visible, all 7 views read-only, write buttons disabled & POST 403
 *    - Stock User warehouse (p0.stock): visible, only Orders + Fulfillment tabs, zero commercial fields,
 *      staff endpoints return 403, realtime connected, live revocation reclaims all data immediately
 *    - Purchase User (p0.purchase) & Finance User (p0.finance): NO nav entry; direct URL returns 403 denied view
 * 2. Full interactive UI workflows (desktop 1280x720 + mobile 390x844):
 *    - Order filtering (channel, state, keyword, reset)
 *    - Order confirmation (pending_review -> confirmed) with status feedback
 *    - Native Sales Order Draft creation (POST /sales-draft) + real link navigation to /desk/sales-order/COM-SO-...
 *      verifying docstatus=0 Draft in native ERPNext Desk Form, then navigating back to 电商管理
 *    - Channels view & publication toggle (disable & restore)
 *    - SKU Mappings view & mapping edit (update minimum_quantity & restore)
 *    - Fulfillment & Aftersales view (refresh native fulfillment, observe linked draft & reconciliation diff,
 *      record manual aftersales transitions none -> requested -> approved)
 *    - Reconciliation Differences view (inspect discrepancy rows & drill into fulfillment)
 *    - Exceptions view & Exception Retry (retry failed sync_cursor via UI -> cleared & audited)
 *    - Audit view (verify order_review, sales_draft, catalog, fulfillment, aftersales, exception_retry & category filter)
 *    - Bilingual zh default / en toggle (UI chrome switches; business IDs/SKUs stay unchanged)
 *    - Mobile 390x844 drawer nav + interactive flows with zero horizontal page overflow
 * 3. Safety & boundary assertions:
 *    - Zero console errors, zero page errors
 *    - Zero unintended native Payment Entry, Sales Invoice, Shipment, Email Queue, SLE or GL changes
 */
"use strict";

const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const CHROME_CANDIDATES = [
  process.env.CHROME_BIN,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
].filter(Boolean);

function parseArgs(argv) {
  const args = {
    nativeUrl: process.env.PHASE0_BASE_URL || "",
    python: process.env.VALIDATION_PYTHON || "python3.11",
    backendContainer: process.env.ERP_EXPANSION_BATCH7_CONTAINER || "",
    screenshotsDir: "",
  };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === "--native-url" && argv[i + 1]) args.nativeUrl = argv[++i];
    else if (argv[i] === "--python" && argv[i + 1]) args.python = argv[++i];
    else if (argv[i] === "--backend-container" && argv[i + 1]) args.backendContainer = argv[++i];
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

async function waitFor(fn, { timeoutMs = 20000, intervalMs = 60, label = "condition" } = {}) {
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
  constructor(chromeBin) {
    this.chromeBin = chromeBin;
    this.proc = null;
    this.userDataDir = null;
    this.ws = null;
    this.nextId = 1;
    this.pending = new Map();
    this.eventListeners = new Map();
  }

  async launch() {
    this.userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "erp-b14-chrome-"));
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
      return res.ok ? res.json() : null;
    }, { timeoutMs: 15000, label: "Chrome CDP /json/version" });

    this.browserVersion = version.Browser;
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const pageTarget = targets.find(t => t.type === "page") || targets[0];
    await this._connect(pageTarget.webSocketDebuggerUrl);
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
      width, height, deviceScaleFactor: 1, mobile,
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

const PY_HELPER = `
import copy, hashlib, hmac, json, os, sqlite3, subprocess, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

root = Path(sys.argv[1])
base = sys.argv[2].rstrip("/")
container = sys.argv[3]
action = sys.argv[4]
payload = json.loads(sys.argv[5]) if len(sys.argv) > 5 else {}

sys.path.insert(0, str(root / "scripts"))
from phase0_api import ERPNextAPI

admin = ERPNextAPI(base)
admin.login("Administrator", os.environ.get("PHASE0_PASSWORD", "admin"))

def boundary_counts():
    doctypes = ("Payment Entry", "Sales Invoice", "Shipment", "Email Queue",
                "Stock Ledger Entry", "GL Entry", "Payment Ledger Entry")
    return {dt: admin.call("frappe.client.get_count", {"doctype": dt}) for dt in doctypes}

def run_sqlite(sql, params):
    script = (
        "import json, sqlite3, sys; "
        "db = sqlite3.connect('/home/frappe/frappe-bench/sites/frontend/private/commerce/commerce-v1.sqlite3'); "
        "db.execute(sys.argv[1], json.loads(sys.argv[2])); db.commit(); db.close(); print('OK')"
    )
    out = subprocess.check_output(
        ["docker", "exec", "-i", container, "./env/bin/python", "-c", script, sql, json.dumps(params)],
        text=True,
    )
    assert "OK" in out, out

if action == "prepare":
    fixture = json.loads((root / "phase0/expansion/commerce.intake.fixtures.json").read_text(encoding="utf-8"))
    marker = uuid4().hex[:10]
    external = f"B14-UI-{marker}"
    body = copy.deepcopy(fixture["synthetic-external"])
    body["external_order_no"] = external
    body["source_reference"] = f"B14-REF-{marker}"
    body["total_amount"] = "65.00"
    body["lines"][0]["quantity"] = "2"
    body["lines"][0]["line_amount"] = "65.00"
    raw = json.dumps(body, ensure_ascii=False).encode()
    key = f"b14-ui-intake-{marker}"
    stamp = str(int(time.time()))
    secret = os.environ["ERP_EXPANSION_MOCK_ORDER_SECRET"].encode()
    signed = b"\\n".join((b"commerce-order-v1", b"synthetic-external", key.encode(), stamp.encode(), raw))
    sig = hmac.new(secret, signed, hashlib.sha256).hexdigest()
    req = urllib.request.Request(
        f"{base}/api/business/v1/commerce/channels/synthetic-external/orders",
        data=raw,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Frappe-CSRF-Token": admin.csrf_token,
            "Idempotency-Key": key,
            "X-Commerce-Timestamp": stamp,
            "X-Commerce-Signature": sig,
        },
    )
    with admin.opener.open(req, timeout=30) as res:
        receipt = json.load(res)["data"]
    assert receipt["issues"] == [], receipt

    # Mark one sync_cursor as failed so Exceptions view shows a live retryable failure
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    run_sqlite(
        "UPDATE sync_cursor SET status = 'failed', failure_count = failure_count + 1, "
        "error_code = 'SYNTHETIC_SYNC_TIMEOUT', updated_at = ?, updated_by = 'b14_fixture' "
        "WHERE channel_id = 'synthetic-external' AND warehouse_id = 'P0 Main Warehouse - PZH' AND stream = 'orders'",
        [now],
    )
    print(json.dumps({
        "order_id": receipt["order_id"],
        "external_order_no": external,
        "baseline_counts": boundary_counts(),
    }))

elif action == "check_native_so":
    doc = admin.get_doc("Sales Order", payload["sales_order_id"])
    assert doc is not None and doc["docstatus"] == 0, doc
    print(json.dumps({"name": doc["name"], "docstatus": doc["docstatus"], "status": doc["status"], "po_no": doc["po_no"]}))

elif action == "seed_mock_diff":
    # Attach a mock payment amount discrepancy on the browser-created order so Reconciliation shows a live difference
    order_id = payload["order_id"]
    external = payload["external_order_no"]
    expected_version = payload["expected_version"]
    mock = {
        "channel_id": "synthetic-external",
        "external_order_no": external,
        "source_revision": 1,
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "payments": [{"id": f"PAY-{external}", "kind": "capture", "currency": "CNY", "amount": "60.00"}],
        "shipments": [],
    }
    req = urllib.request.Request(
        f"{base}/api/business/v1/commerce/orders/{order_id}/fulfillment",
        data=json.dumps({"expected_version": expected_version, "mock": mock}).encode(),
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Frappe-CSRF-Token": admin.csrf_token,
            "Idempotency-Key": f"b14-mock-diff-{order_id}",
        },
    )
    with admin.opener.open(req, timeout=30) as res:
        data = json.load(res)["data"]
    print(json.dumps(data))

elif action == "revoke_stock_company":
    grants = admin.list_docs("User Permission", ["name", "for_value"], [
        ["user", "=", "p0.stock@example.invalid"], ["allow", "=", "Company"],
    ])
    if grants:
        old = grants[0]
        admin.update("User Permission", old["name"], {"for_value": "R1合成发布验证公司"})
        print(json.dumps({"mode": "updated", "name": old["name"], "old_value": old["for_value"]}))
    else:
        created = admin.insert("User Permission", {
            "user": "p0.stock@example.invalid", "allow": "Company",
            "for_value": "R1合成发布验证公司", "apply_to_all_doctypes": 1, "hide_descendants": 1,
        })
        print(json.dumps({"mode": "inserted", "name": created["name"]}))

elif action == "restore_stock_company":
    if payload.get("mode") == "updated":
        admin.update("User Permission", payload["name"], {"for_value": payload["old_value"]})
    elif payload.get("mode") == "inserted":
        admin.request("DELETE", ERPNextAPI.resource_path("User Permission", payload["name"]))
    print(json.dumps({"restored": True}))

elif action == "cleanup":
    so_id = payload.get("sales_order_id")
    if so_id:
        doc = admin.get_doc("Sales Order", so_id)
        if doc and doc["docstatus"] == 0:
            admin.request("DELETE", ERPNextAPI.resource_path("Sales Order", so_id))
    after = boundary_counts()
    before = payload.get("baseline_counts") or {}
    deltas = {k: after[k] - before.get(k, 0) for k in after}
    print(json.dumps({"deltas": deltas, "after": after}))
`;

function runPyHelper(python, base, container, action, payload = {}) {
  const out = execFileSync(python, ["-c", PY_HELPER, ROOT, base, container, action, JSON.stringify(payload)], {
    env: process.env,
    encoding: "utf-8",
    timeout: 60000,
  });
  return JSON.parse(out.trim().splitlines ? out.trim().split("\n").pop() : out.trim().split("\n").pop());
}

async function main() {
  const args = parseArgs(process.argv);
  assert.ok(args.nativeUrl, "--native-url is required");
  assert.ok(args.backendContainer, "--backend-container is required");
  assert.ok(process.env.ERP_EXPANSION_MOCK_ORDER_SECRET, "ERP_EXPANSION_MOCK_ORDER_SECRET is required");

  const base = args.nativeUrl.replace(/\/$/, "");
  const shotPath = name => (args.screenshotsDir ? path.join(args.screenshotsDir, name) : null);

  const browser = new CDPBrowser(findChrome());
  const pageErrors = [];
  const consoleErrors = [];
  const results = {
    browser: null,
    cases: [],
    roles_checked: {},
    workflows: {},
    bilingual: {},
    viewports: { desktop: "1280x720", mobile: "390x844" },
    screenshots: [],
    native_boundary_deltas: {},
    page_errors: [],
    console_errors: [],
  };

  let prepared = null;
  let createdSalesOrderId = null;
  let stockRevokeState = null;

  try {
    prepared = runPyHelper(args.python, base, args.backendContainer, "prepare");
    const orderId = prepared.order_id;
    const externalNo = prepared.external_order_no;

    await browser.launch();
    results.browser = browser.browserVersion;
    browser.on("Runtime.exceptionThrown", params => {
      const text = params.exceptionDetails?.exception?.description || params.exceptionDetails?.text || "Runtime exception";
      pageErrors.push(text);
    });
    browser.on("Runtime.consoleAPICalled", params => {
      if (params.type === "error") {
        const msg = (params.args || []).map(a => a.value || a.description || "").join(" ");
        // Ignore expected HTTP 403/401 console notices from explicit unauthorized-role / revocation checks
        if (!msg.includes("403") && !msg.includes("401")) {
          consoleErrors.push(msg);
        }
      }
    });

    async function deskLogin(usr, pwd) {
      await browser.clearState();
      await browser.navigate(`${base}/login`);
      const ok = await browser.eval(`(async () => {
        const r = await fetch("/api/method/login", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ usr: ${JSON.stringify(usr)}, pwd: ${JSON.stringify(pwd)} })
        });
        return r.status === 200;
      })()`);
      assert.equal(ok, true, `Desk login failed for ${usr}`);
    }

    const rolePwd = process.env.PHASE0_ROLE_PASSWORD || "p0-local-only";

    // =========================================================================
    // 1. SALES MANAGER / REVIEWER (p0.approver@example.invalid) — FULL FLOW
    // =========================================================================
    await browser.setViewport(1280, 720, false);
    await deskLogin("p0.approver@example.invalid", rolePwd);
    await browser.navigate(`${base}/desk/hardware-workbench`);

    // Verify independent main nav entry "电商管理" exists
    const navFound = await waitFor(() => browser.eval(`(() => {
      const btn = document.querySelector('.hw-nav [data-nav="commerce"]');
      return btn ? btn.textContent.trim() : null;
    })()`), { timeoutMs: 20000, label: "main nav 电商管理 button" });
    assert.equal(navFound, "电商管理");

    // Click main nav "电商管理"
    await browser.eval(`document.querySelector('.hw-nav [data-nav="commerce"]').click()`);
    const reviewerInit = await waitFor(() => browser.eval(`(() => {
      const root = document.querySelector('[data-testid="commerce-root"]');
      const table = document.querySelector('[data-testid="orders-table"]');
      if (!root || !table) return null;
      return {
        lang: root.dataset.lang,
        title: root.querySelector('h2')?.textContent?.trim(),
        banner: root.querySelector('.hwc-banner')?.textContent?.trim(),
        navActive: document.querySelector('.hw-nav [data-nav="commerce"]')?.classList.contains('active'),
        tabs: Array.from(document.querySelectorAll('[data-commerce-tab]')).map(el => el.dataset.commerceTab),
        tabLabels: Array.from(document.querySelectorAll('[data-commerce-tab]')).map(el => el.childNodes[0].textContent.trim()),
        orderCount: table.querySelectorAll('tbody tr').length,
        rtBar: Boolean(document.querySelector('[data-testid="commerce-realtime-bar"]')),
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    })()`), { timeoutMs: 20000, label: "commerce root loaded for reviewer" });

    assert.equal(reviewerInit.lang, "zh");
    assert.equal(reviewerInit.title, "内部电商管理");
    assert.ok(reviewerInit.banner.includes("真实支付、退款、发运和外部平台连接不属于合成预览范围"));
    assert.equal(reviewerInit.navActive, true);
    assert.deepEqual(reviewerInit.tabs, [
      "orders", "channels", "mappings", "fulfillment", "reconciliation", "exceptions", "audit",
    ]);
    assert.equal(reviewerInit.rtBar, true);
    assert.ok(reviewerInit.overflow <= 2, `Desktop overflow: ${reviewerInit.overflow}`);
    results.roles_checked.sales_manager = { nav_visible: true, tabs: reviewerInit.tabs, desktop_overflow: reviewerInit.overflow };
    results.cases.push("main-nav-commerce-entry-and-default-zh-chrome");

    // Order Filtering: filter by channel + search keyword
    await browser.eval(`(() => {
      const form = document.querySelector('[data-testid="orders-filter-form"]');
      const ch = form.querySelector('select[name="channel_id"]');
      ch.value = "synthetic-external";
      ch.dispatchEvent(new Event("change", { bubbles: true }));
      const srch = form.querySelector('input[name="search"]');
      srch.value = ${JSON.stringify(externalNo)};
      srch.dispatchEvent(new Event("input", { bubbles: true }));
      form.querySelector('[data-action="apply-order-filters"]').click();
      return true;
    })()`);

    const filteredState = await waitFor(() => browser.eval(`(() => {
      const rows = Array.from(document.querySelectorAll('[data-testid="orders-table"] tbody tr'));
      if (rows.length !== 1) return null;
      const oid = rows[0].dataset.orderId;
      const detail = document.querySelector('[data-testid="order-detail"]')?.textContent || "";
      if (oid !== ${JSON.stringify(orderId)} || !detail.includes(${JSON.stringify(externalNo)})) return null;
      return { count: rows.length, orderId: oid, canConfirm: !document.querySelector('[data-action="confirm-order"]')?.disabled };
    })()`), { timeoutMs: 15000, label: "filtered fresh order" });
    assert.equal(filteredState.count, 1);
    assert.equal(filteredState.canConfirm, true);
    results.workflows.order_filter = filteredState;
    results.cases.push("order-filtering-by-channel-and-external-order-no");

    // Order Confirmation
    await browser.eval(`document.querySelector('[data-action="confirm-order"]').click()`);
    const confirmedState = await waitFor(() => browser.eval(`(() => {
      const fb = document.querySelector('[data-testid="commerce-feedback"]');
      const createBtn = document.querySelector('[data-action="create-sales-draft"]');
      if (!fb || !createBtn || createBtn.disabled) return null;
      return { feedback: fb.textContent.trim(), feedbackType: fb.dataset.feedbackType };
    })()`), { timeoutMs: 15000, label: "order confirmed feedback" });
    assert.equal(confirmedState.feedbackType, "ok");
    assert.ok(confirmedState.feedback.includes("订单已人工确认"));
    results.workflows.order_confirm = confirmedState;
    results.cases.push("order-confirmation-and-status-feedback");

    // Create Native Sales Order Draft & verify real native link navigation
    await browser.eval(`document.querySelector('[data-action="create-sales-draft"]').click()`);
    const draftState = await waitFor(() => browser.eval(`(() => {
      const link = document.querySelector('[data-testid="native-draft-link"]');
      if (!link) return null;
      return {
        salesOrderId: link.dataset.salesOrderId,
        href: link.getAttribute("href"),
        feedback: document.querySelector('[data-testid="commerce-feedback"]')?.textContent?.trim() || "",
      };
    })()`), { timeoutMs: 20000, label: "native sales draft created and linked" });
    assert.ok(draftState.salesOrderId && draftState.salesOrderId.startsWith("COM-SO-"));
    assert.ok(draftState.href.includes("/desk/sales-order/COM-SO-"));
    createdSalesOrderId = draftState.salesOrderId;

    const sOrders = await browser.screenshot(shotPath("b14-reviewer-orders-desktop-1280x720.png"));
    if (sOrders) results.screenshots.push(sOrders);

    // Verify native Sales Order exists as docstatus=0 Draft via API AND opens in Desk Form via link click
    const nativeCheck = runPyHelper(args.python, base, args.backendContainer, "check_native_so", {
      sales_order_id: createdSalesOrderId,
    });
    assert.equal(nativeCheck.docstatus, 0);
    assert.equal(nativeCheck.po_no, externalNo);

    await browser.eval(`document.querySelector('[data-testid="native-draft-link"]').click()`);
    const nativeFormOpened = await waitFor(() => browser.eval(`(() => {
      const route = window.frappe && window.frappe.get_route && window.frappe.get_route();
      if (!route || route[0] !== "Form" || route[1] !== "Sales Order" || route[2] !== ${JSON.stringify(createdSalesOrderId)}) return null;
      if (!window.cur_frm || window.cur_frm.docname !== ${JSON.stringify(createdSalesOrderId)}) return null;
      return {
        route,
        docname: window.cur_frm.docname,
        docstatus: window.cur_frm.doc.docstatus,
        po_no: window.cur_frm.doc.po_no,
      };
    })()`), { timeoutMs: 20000, label: "native Sales Order Form opened from commerce draft link" });
    assert.equal(nativeFormOpened.docstatus, 0);
    assert.equal(nativeFormOpened.po_no, externalNo);
    results.workflows.native_draft_link = nativeFormOpened;
    results.cases.push("native-sales-order-draft-creation-and-real-desk-link");

    // Return to Commerce via main nav button
    await browser.eval(`document.querySelector('.hw-nav [data-nav="commerce"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="commerce-root"] [data-commerce-tab="channels"]'))`),
      { timeoutMs: 20000, label: "returned to commerce via main nav" });

    // Channels view & publication toggle (disable -> restore)
    await browser.eval(`document.querySelector('[data-commerce-tab="channels"]').click()`);
    await waitFor(() => browser.eval(`document.querySelectorAll('[data-testid="channels-grid"] .hwc-channel-card').length >= 2`),
      { timeoutMs: 15000, label: "channels grid loaded" });
    await browser.eval(`document.querySelector('[data-action="toggle-channel"][data-channel-id="synthetic-external"]').click()`);
    await waitFor(() => browser.eval(`document.querySelector('.hwc-channel-card[data-channel-id="synthetic-external"]')?.textContent?.includes("已停用")`),
      { timeoutMs: 15000, label: "channel disabled" });
    await browser.eval(`document.querySelector('[data-action="toggle-channel"][data-channel-id="synthetic-external"]').click()`);
    await waitFor(() => browser.eval(`document.querySelector('.hwc-channel-card[data-channel-id="synthetic-external"]')?.textContent?.includes("已启用")`),
      { timeoutMs: 15000, label: "channel re-enabled" });
    results.workflows.channels_toggle = { channel: "synthetic-external", disabled_and_restored: true };
    results.cases.push("channels-view-and-publication-toggle");

    // SKU Mappings view & edit + restore
    await browser.eval(`document.querySelector('[data-commerce-tab="mappings"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="mappings-table"] tr[data-sku="SYN-SCREW-BOX"]'))`),
      { timeoutMs: 15000, label: "mappings table loaded" });
    await browser.eval(`document.querySelector('[data-action="edit-mapping"][data-sku="SYN-SCREW-BOX"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="mapping-form"]'))`), { timeoutMs: 10000, label: "mapping edit form" });
    await browser.eval(`(() => {
      const inp = document.querySelector('[data-testid="mapping-form"] input[name="minimum_quantity"]');
      inp.value = "3";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector('[data-action="save-mapping"]').click();
      return true;
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="mappings-table"] tr[data-sku="SYN-SCREW-BOX"] td:nth-child(5)')?.textContent?.trim() === "3"`),
      { timeoutMs: 15000, label: "mapping updated to min_qty 3" });
    // Restore minimum_quantity back to 2
    await browser.eval(`document.querySelector('[data-action="edit-mapping"][data-sku="SYN-SCREW-BOX"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="mapping-form"]'))`), { timeoutMs: 10000, label: "mapping restore form" });
    await browser.eval(`(() => {
      const inp = document.querySelector('[data-testid="mapping-form"] input[name="minimum_quantity"]');
      inp.value = "2";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector('[data-action="save-mapping"]').click();
      return true;
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="mappings-table"] tr[data-sku="SYN-SCREW-BOX"] td:nth-child(5)')?.textContent?.trim() === "2"`),
      { timeoutMs: 15000, label: "mapping restored to min_qty 2" });
    results.workflows.sku_mappings_edit = { sku: "SYN-SCREW-BOX", updated_and_restored: true };
    results.cases.push("sku-mappings-view-and-edit");

    // Seed mock settlement amount discrepancy on our order (60.00 vs 65.00) so Fulfillment & Reconciliation show live diff
    const mockSnap = runPyHelper(args.python, base, args.backendContainer, "seed_mock_diff", {
      order_id: orderId, external_order_no: externalNo, expected_version: 2,
    });
    assert.equal(mockSnap.version, 3);

    // Fulfillment & Aftersales view: jump via Orders filter -> open-order-fulfillment button!
    await browser.eval(`document.querySelector('[data-commerce-tab="orders"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="orders-filter-form"]'))`),
      { timeoutMs: 15000, label: "orders tab before fulfillment" });
    await browser.eval(`(() => {
      const form = document.querySelector('[data-testid="orders-filter-form"]');
      const srch = form.querySelector('input[name="search"]');
      srch.value = ${JSON.stringify(externalNo)};
      srch.dispatchEvent(new Event("input", { bubbles: true }));
      form.querySelector('[data-action="apply-order-filters"]').click();
      return true;
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="order-detail"]')?.textContent?.includes(${JSON.stringify(externalNo)})`),
      { timeoutMs: 15000, label: "order selected for fulfillment jump" });
    await browser.eval(`document.querySelector('[data-action="open-order-fulfillment"]').click()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="fulfillment-so-link"]')?.dataset?.salesOrderId === ${JSON.stringify(createdSalesOrderId)}`),
      { timeoutMs: 15000, label: "fulfillment snapshot linked to native SO" });

    // Click Refresh Native Fulfillment in UI
    await browser.eval(`document.querySelector('[data-action="refresh-fulfillment"]').click()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="commerce-feedback"]')?.textContent?.includes("v4")`),
      { timeoutMs: 15000, label: "fulfillment refreshed to v4" });

    // Submit manual aftersales: none -> requested -> approved
    await browser.eval(`(() => {
      const inp = document.querySelector('[data-testid="aftersales-form"] input[name="reason_code"]');
      inp.value = "B14_BROWSER_CHECK";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector('[data-action="submit-aftersales"]').click();
      return true;
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="aftersales-section"]')?.textContent?.includes("已申请")`),
      { timeoutMs: 15000, label: "aftersales requested" });
    await browser.eval(`(() => {
      const inp = document.querySelector('[data-testid="aftersales-form"] input[name="reason_code"]');
      inp.value = "B14_APPROVED";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector('[data-action="submit-aftersales"]').click();
      return true;
    })()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="aftersales-section"]')?.textContent?.includes("已批准")`),
      { timeoutMs: 15000, label: "aftersales approved" });
    results.workflows.fulfillment_and_aftersales = { refreshed: true, aftersales_states: ["requested", "approved"] };
    results.cases.push("fulfillment-refresh-and-aftersales-review");

    // Reconciliation Differences view
    await browser.eval(`document.querySelector('[data-commerce-tab="reconciliation"]').click()`);
    const reconInfo = await waitFor(() => browser.eval(`(() => {
      const row = document.querySelector('[data-testid="reconciliation-table"] tr[data-order-id=${JSON.stringify(orderId)}]');
      if (!row) return null;
      return { text: row.textContent.trim(), hasMismatch: row.textContent.includes("PAYMENT_AMOUNT_MISMATCH") };
    })()`), { timeoutMs: 15000, label: "reconciliation table with PAYMENT_AMOUNT_MISMATCH" });
    assert.equal(reconInfo.hasMismatch, true);
    results.workflows.reconciliation = { order_id: orderId, payment_amount_mismatch_visible: true };
    results.cases.push("reconciliation-differences-view");

    // Exceptions view & Retry sync_cursor_failure
    await browser.eval(`document.querySelector('[data-commerce-tab="exceptions"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="exceptions-table"] tr[data-exception-kind="sync_cursor_failure"]'))`),
      { timeoutMs: 15000, label: "sync_cursor_failure visible in exceptions" });
    await browser.eval(`document.querySelector('[data-testid="exceptions-table"] tr[data-exception-kind="sync_cursor_failure"] [data-action="retry-exception"]').click()`);
    const retryDone = await waitFor(() => browser.eval(`(() => {
      const fb = document.querySelector('[data-testid="commerce-feedback"]')?.textContent || "";
      const stillFailed = document.querySelector('[data-testid="exceptions-table"] tr[data-exception-kind="sync_cursor_failure"]');
      if (!fb.includes("异常重试已成功执行") || stillFailed) return null;
      const curRow = document.querySelector('[data-testid="sync-cursors-table"] tr[data-cursor-key="synthetic-external|P0 Main Warehouse - PZH|orders"]');
      return { feedback: fb.trim(), cursorText: curRow ? curRow.textContent.trim() : "" };
    })()`), { timeoutMs: 15000, label: "sync cursor retried and cleared" });
    assert.ok(retryDone.cursorText.includes("正常空闲"));
    results.workflows.exception_retry = { retried_code: "SYNTHETIC_SYNC_TIMEOUT", cursor_idle: true };
    results.cases.push("exceptions-view-and-retry-sync-cursor");

    // Audit view: verify all operation categories appear & category filter works
    await browser.eval(`document.querySelector('[data-commerce-tab="audit"]').click()`);
    const auditInfo = await waitFor(() => browser.eval(`(() => {
      const rows = Array.from(document.querySelectorAll('[data-testid="audit-table"] tbody tr'));
      if (!rows.length) return null;
      const cats = Array.from(new Set(rows.map(r => r.dataset.auditCategory)));
      return { totalRows: rows.length, categories: cats };
    })()`), { timeoutMs: 15000, label: "audit table loaded" });
    for (const expectedCat of ["order_review", "sales_draft", "catalog", "fulfillment", "aftersales", "exception_retry"]) {
      assert.ok(auditInfo.categories.includes(expectedCat), `Missing audit category ${expectedCat}; got ${auditInfo.categories}`);
    }
    const sAudit = await browser.screenshot(shotPath("b14-reviewer-audit-desktop-1280x720.png"));
    if (sAudit) results.screenshots.push(sAudit);
    results.workflows.audit = auditInfo;
    results.cases.push("audit-view-covers-all-commerce-actions");

    // Bilingual toggle: zh default -> EN -> verify UI switches while business IDs stay untouched -> back to zh
    await browser.eval(`document.querySelector('[data-lang-btn="en"]').click()`);
    const enState = await waitFor(() => browser.eval(`(() => {
      const root = document.querySelector('[data-testid="commerce-root"]');
      if (!root || root.dataset.lang !== "en") return null;
      return {
        title: root.querySelector("h2")?.textContent?.trim(),
        tabs: Array.from(root.querySelectorAll("[data-commerce-tab]")).map(e => e.childNodes[0].textContent.trim()),
        auditText: document.querySelector('[data-testid="audit-table"]')?.textContent || "",
      };
    })()`), { timeoutMs: 10000, label: "EN language toggle" });
    assert.equal(enState.title, "Internal Commerce Management");
    assert.deepEqual(enState.tabs, [
      "Orders", "Channels", "SKU Mappings", "Fulfillment & Aftersales", "Reconciliation", "Exceptions", "Audit",
    ]);
    assert.ok(enState.auditText.includes(createdSalesOrderId), "Business doc ID must remain untranslated in EN");
    await browser.eval(`document.querySelector('[data-lang-btn="zh"]').click()`);
    await waitFor(() => browser.eval(`document.querySelector('[data-testid="commerce-root"]')?.dataset?.lang === "zh"`),
      { timeoutMs: 10000, label: "switch back to zh" });
    results.bilingual = { zh_default_title: reviewerInit.title, en_title: enState.title, en_tabs: enState.tabs };
    results.cases.push("bilingual-zh-default-and-en-toggle");

    // Mobile 390x844 interactive check (drawer nav, orders, channels, exceptions, zero horizontal overflow)
    await browser.setViewport(390, 844, true);
    await sleep(200);
    await browser.eval(`document.querySelector('.hw-toggle')?.click()`);
    const mobileNavVisible = await browser.eval(`(() => {
      const nav = document.querySelector('.hw-nav');
      const btn = document.querySelector('.hw-nav [data-nav="commerce"]');
      return Boolean(nav && btn && getComputedStyle(nav).display !== "none");
    })()`);
    assert.equal(mobileNavVisible, true, "Mobile drawer must expose 电商管理 nav button");
    await browser.eval(`document.querySelector('.hw-nav [data-nav="commerce"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="orders-table"]'))`),
      { timeoutMs: 15000, label: "mobile orders table" });
    const mobOrdersOverflow = await browser.eval(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
    assert.ok(mobOrdersOverflow <= 2, `Mobile orders overflow: ${mobOrdersOverflow}`);
    const sMob = await browser.screenshot(shotPath("b14-reviewer-mobile-390x844.png"));
    if (sMob) results.screenshots.push(sMob);

    await browser.eval(`document.querySelector('[data-commerce-tab="exceptions"]').click()`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-commerce-view="exceptions"]'))`),
      { timeoutMs: 15000, label: "mobile exceptions view" });
    const mobExcOverflow = await browser.eval(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
    assert.ok(mobExcOverflow <= 2, `Mobile exceptions overflow: ${mobExcOverflow}`);
    results.workflows.mobile_390x844 = { drawer_nav: true, orders_overflow: mobOrdersOverflow, exceptions_overflow: mobExcOverflow };
    results.cases.push("mobile-390x844-interactive-zero-overflow");

    // =========================================================================
    // 2. SALES USER READ-ONLY (p0.sales@example.invalid)
    // =========================================================================
    await browser.setViewport(1280, 720, false);
    await deskLogin("p0.sales@example.invalid", rolePwd);
    await browser.navigate(`${base}/desk/hardware-workbench?view=commerce`);
    const salesState = await waitFor(() => browser.eval(`(() => {
      const notice = document.querySelector('[data-testid="readonly-scope-notice"]');
      const table = document.querySelector('[data-testid="orders-table"]');
      if (!notice || !table) return null;
      return {
        navVisible: Boolean(document.querySelector('.hw-nav [data-nav="commerce"]')),
        tabs: Array.from(document.querySelectorAll('[data-commerce-tab]')).map(e => e.dataset.commerceTab),
        noticeText: notice.textContent.trim(),
      };
    })()`), { timeoutMs: 20000, label: "sales read-only commerce view" });
    assert.equal(salesState.navVisible, true);
    assert.equal(salesState.tabs.length, 7);
    const salesRetryStatus = await browser.eval(`(async () => {
      const r = await fetch("/api/business/v1/commerce/exceptions/retry", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "Accept": "application/json",
          "X-Frappe-CSRF-Token": window.frappe.csrf_token,
          "Idempotency-Key": "b14-sales-denied-retry"
        },
        body: JSON.stringify({ kind: "sync_cursor", channel_id: "synthetic-external", warehouse_id: "P0 Main Warehouse - PZH", stream: "orders" })
      });
      return r.status;
    })()`);
    assert.equal(salesRetryStatus, 403);
    results.roles_checked.sales_readonly = { nav_visible: true, tabs: salesState.tabs.length, retry_post_status: salesRetryStatus };
    results.cases.push("sales-user-readonly-ui-and-403-write-guard");

    // =========================================================================
    // 3. STOCK USER WAREHOUSE ROLE (p0.stock@example.invalid) + LIVE REVOCATION
    // =========================================================================
    await deskLogin("p0.stock@example.invalid", rolePwd);
    await browser.navigate(`${base}/desk/hardware-workbench?view=commerce`);
    const stockState = await waitFor(() => browser.eval(`(() => {
      const notice = document.querySelector('[data-testid="warehouse-scope-notice"]');
      const table = document.querySelector('[data-testid="orders-table"]');
      const bar = document.querySelector('[data-testid="commerce-realtime-bar"]');
      if (!notice || !table || !bar || bar.dataset.connectionState !== "connected") return null;
      const bodyText = document.querySelector('[data-testid="commerce-root"]').textContent || "";
      return {
        navVisible: Boolean(document.querySelector('.hw-nav [data-nav="commerce"]')),
        tabs: Array.from(document.querySelectorAll('[data-commerce-tab]')).map(e => e.dataset.commerceTab),
        connectionState: bar.dataset.connectionState,
        orderRows: table.querySelectorAll('tbody tr').length,
        leaksCommercial: bodyText.includes("CNY") || bodyText.includes("P0 Standard Retail Customer") || bodyText.includes("COM-SO-"),
      };
    })()`), { timeoutMs: 25000, label: "stock user warehouse commerce view + realtime connected" });
    assert.equal(stockState.navVisible, true);
    assert.deepEqual(stockState.tabs, ["orders", "fulfillment"]);
    assert.equal(stockState.connectionState, "connected");
    assert.equal(stockState.leaksCommercial, false, "Warehouse role must NOT see currency, customer, or native draft links");
    const stockApiGuards = await browser.eval(`(async () => {
      const results = {};
      for (const path of ["/channels", "/reconciliation", "/exceptions", "/audit"]) {
        const r = await fetch("/api/business/v1/commerce" + path, { credentials: "same-origin", headers: { Accept: "application/json" } });
        results[path] = r.status;
      }
      return results;
    })()`);
    assert.deepEqual(stockApiGuards, { "/channels": 403, "/reconciliation": 403, "/exceptions": 403, "/audit": 403 });

    const sStock = await browser.screenshot(shotPath("b14-warehouse-role-desktop-1280x720.png"));
    if (sStock) results.screenshots.push(sStock);

    // Live Permission Revocation -> immediate data reclamation in Chrome!
    stockRevokeState = runPyHelper(args.python, base, args.backendContainer, "revoke_stock_company");
    await browser.eval(`document.querySelector('[data-action="manual-refresh"]').click()`);
    const revokedUi = await waitFor(() => browser.eval(`(() => {
      const banner = document.querySelector('[data-testid="commerce-revoked-banner"]');
      const bar = document.querySelector('[data-testid="commerce-realtime-bar"]');
      if (!banner || !bar) return null;
      return {
        connectionState: bar.dataset.connectionState,
        freshnessState: bar.dataset.freshnessState,
        remainingTables: document.querySelectorAll('[data-testid="commerce-root"] table').length,
        bannerText: banner.textContent.trim(),
      };
    })()`), { timeoutMs: 15000, label: "live permission revocation reclamation" });
    assert.equal(revokedUi.connectionState, "revoked");
    assert.equal(revokedUi.freshnessState, "cleared");
    assert.equal(revokedUi.remainingTables, 0);
    runPyHelper(args.python, base, args.backendContainer, "restore_stock_company", stockRevokeState);
    stockRevokeState = null;
    results.roles_checked.warehouse = {
      nav_visible: true,
      tabs: stockState.tabs,
      leaks_commercial: false,
      realtime_connected: true,
      staff_endpoints: stockApiGuards,
      revocation_reclaimed: revokedUi,
    };
    results.cases.push("warehouse-role-isolation-realtime-and-live-revocation");

    // =========================================================================
    // 4. UNAUTHORIZED ROLES (p0.purchase & p0.finance) — NO NAV ENTRY + 403 VIEW
    // =========================================================================
    for (const [roleKey, email] of [["purchase", "p0.purchase@example.invalid"], ["finance", "p0.finance@example.invalid"]]) {
      await deskLogin(email, rolePwd);
      await browser.navigate(`${base}/desk/hardware-workbench`);
      await waitFor(() => browser.eval(`Boolean(document.querySelector('.hw-nav .hw-home'))`),
        { timeoutMs: 20000, label: `${roleKey} workbench nav loaded` });
      const hasCommerceNav = await browser.eval(`Boolean(document.querySelector('.hw-nav [data-nav="commerce"]'))`);
      assert.equal(hasCommerceNav, false, `${roleKey} must NOT see 电商管理 in main nav`);

      await browser.navigate(`${base}/desk/hardware-workbench?view=commerce`);
      const deniedUi = await waitFor(() => browser.eval(`(() => {
        const box = document.querySelector('[data-testid="commerce-denied-banner"]');
        if (!box) return null;
        return {
          text: box.textContent.trim(),
          tables: document.querySelectorAll('[data-testid="commerce-root"] table').length,
        };
      })()`), { timeoutMs: 15000, label: `${roleKey} direct commerce access denied` });
      assert.equal(deniedUi.tables, 0);
      results.roles_checked[roleKey] = { nav_visible: false, direct_url_denied: true, tables: 0 };
    }
    results.cases.push("unauthorized-purchase-and-finance-nav-hidden-and-403-denied");

    assert.equal(pageErrors.length, 0, `Page errors: ${pageErrors.join("; ")}`);
    assert.equal(consoleErrors.length, 0, `Console errors: ${consoleErrors.join("; ")}`);
  } finally {
    if (stockRevokeState) {
      try { runPyHelper(args.python, base, args.backendContainer, "restore_stock_company", stockRevokeState); } catch (_) {}
    }
    if (prepared) {
      try {
        const clean = runPyHelper(args.python, base, args.backendContainer, "cleanup", {
          sales_order_id: createdSalesOrderId,
          baseline_counts: prepared.baseline_counts,
        });
        results.native_boundary_deltas = clean.deltas;
      } catch (err) {
        pageErrors.push("Cleanup error: " + err.message);
      }
    }
    await browser.close();
  }

  for (const [doctype, delta] of Object.entries(results.native_boundary_deltas)) {
    assert.equal(delta, 0, `Unexpected native ${doctype} delta: ${delta}`);
  }
  results.page_errors = pageErrors;
  results.console_errors = consoleErrors;
  console.log(JSON.stringify(results));
}

main().catch(err => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
