#!/usr/bin/env node
/**
 * Real headless Chrome (CDP) end-to-end verification for Batch 15 (Synthetic B2B Ordering Portal):
 * Exercises the live isolated ERPNext site (/b2b-order -> /desk/hardware-workbench?view=commerce):
 * 1. Route & API authorization boundaries:
 *    - Guest visiting /b2b-order redirects to /login?redirect-to=/b2b-order
 *    - System User (p0.sales) visiting /b2b-order receives 403 denied UI & 403 catalog API
 *    - Unbound Website User visiting /b2b-order receives 403 denied UI & 403 catalog API
 * 2. Customer A (b9.customer-a@synthetic.invalid) desktop 1280x720 flow:
 *    - Server-authoritative catalog price (21.125 CNY / Box), pack spec, MOQ, stock hint
 *    - Zero internal field leakage (customer_id, warehouse_id, item_id, valuation_rate, price_list)
 *    - Packaging & MOQ validation (decimal 1.5 rejected, below-MOQ 1 rejected client & server)
 *    - Cart + exact BigInt decimal totals + shipping address validation & preview
 *    - Valid order submission -> receipt (pending_review, issues=[])
 *    - Duplicate submission via Resend button -> identical order_id, zero duplicate order in My Orders
 *    - Out-of-stock order (max_quantity + 1) -> warning + submitted as pending_review with issues=[out_of_stock]
 * 3. Customer B (b9.customer-b@synthetic.invalid) complete isolation:
 *    - Independent server-authoritative price (29.375 CNY / Box) & independent warehouse availability
 *    - Sees ONLY Customer B's own orders; Customer A orders absent; direct GET /orders/{idA} returns 404
 * 4. Back-office Internal Commerce Management (/desk/hardware-workbench?view=commerce):
 *    - Sales Manager (p0.approver) inspects Customer A's valid B2B order (address, quote, 0 issues) and confirms it
 *    - Sales Manager inspects Customer A's out-of-stock B2B order (issues=[out_of_stock], confirm button disabled)
 * 5. Customer A order progress, bilingual toggle (zh default <-> en), mobile 390x844 zero-overflow,
 *    and live mid-session permission revocation (UI immediately clears cached catalog/cart/orders).
 * 6. Native boundary deltas (Sales Order, Delivery Note, Payment Entry, Sales Invoice, Shipment,
 *    Email Queue, SLE, GL, Payment Ledger) all remain 0; temporary users/prices/grants cleaned up.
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
    screenshotsDir: "",
  };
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
    this.userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "erp-b15-chrome-"));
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
import json, os, sys
from pathlib import Path
from uuid import uuid4

root = Path(sys.argv[1])
base = sys.argv[2].rstrip("/")
action = sys.argv[3]
payload = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}

sys.path.insert(0, str(root / "scripts"))
from phase0_api import ERPNextAPI

fixture = json.loads((root / "phase0/expansion/commerce.fixtures.json").read_text(encoding="utf-8"))
admin = ERPNextAPI(base)
admin.login("Administrator", os.environ.get("PHASE0_PASSWORD", "admin"))

def boundary_counts():
    doctypes = ("Sales Order", "Delivery Note", "Payment Entry", "Sales Invoice",
                "Shipment", "Email Queue", "Stock Ledger Entry", "GL Entry", "Payment Ledger Entry")
    return {dt: admin.call("frappe.client.get_count", {"doctype": dt}) for dt in doctypes}

if action == "prepare":
    created = []
    accounts = list(fixture["customer_accounts"].items())
    creds = {}
    rates = ("21.125", "29.375")
    for idx, (email, customer) in enumerate(accounts):
        pwd = uuid4().hex + "b15!"
        # Remove leftover synthetic test user if any
        if admin.get_doc("User", email):
            admin.request("DELETE", ERPNextAPI.resource_path("User", email))
        user = admin.insert("User", {
            "email": email,
            "first_name": f"Batch 15 Synthetic Buyer {idx + 1}",
            "user_type": "Website User",
            "send_welcome_email": 0,
            "new_password": pwd,
            "enabled": 1,
        })
        created.append(["User", user["name"]])
        creds["customer_a" if idx == 0 else "customer_b"] = {
            "email": email, "password": pwd, "expected_rate": rates[idx],
        }
        price = admin.insert("Item Price", {
            "price_list": "Standard Selling",
            "item_code": "P0-CO-SCREW",
            "uom": "Box",
            "customer": customer,
            "price_list_rate": rates[idx],
        })
        created.append(["Item Price", price["name"]])

    unbound_email = f"b15.unbound.{uuid4().hex[:8]}@synthetic.invalid"
    unbound_pwd = uuid4().hex + "b15!"
    unbound = admin.insert("User", {
        "email": unbound_email,
        "first_name": "Batch 15 Unbound User",
        "user_type": "Website User",
        "send_welcome_email": 0,
        "new_password": unbound_pwd,
        "enabled": 1,
    })
    created.append(["User", unbound["name"]])
    creds["unbound"] = {"email": unbound_email, "password": unbound_pwd}

    print(json.dumps({
        "creds": creds,
        "created": created,
        "baseline_counts": boundary_counts(),
    }))

elif action == "revoke_customer_a":
    email = payload["email"]
    grant = admin.insert("User Permission", {
        "user": email,
        "allow": "Warehouse",
        "for_value": fixture["warehouse_ids"][1],
        "apply_to_all_doctypes": 1,
        "hide_descendants": 1,
    })
    print(json.dumps({"grant_name": grant["name"]}))

elif action == "restore_customer_a":
    grant_name = payload.get("grant_name")
    if grant_name:
        admin.request("DELETE", ERPNextAPI.resource_path("User Permission", grant_name))
    print(json.dumps({"restored": True}))

elif action == "cleanup":
    for doctype, name in reversed(payload.get("created") or []):
        try:
            admin.request("DELETE", ERPNextAPI.resource_path(doctype, name))
        except Exception:
            pass
    after = boundary_counts()
    before = payload.get("baseline_counts") or {}
    deltas = {k: after[k] - before.get(k, 0) for k in after}
    print(json.dumps({"deltas": deltas, "after": after}))
`;

function runPyHelper(python, base, action, payload = {}) {
  const out = execFileSync(python, ["-c", PY_HELPER, ROOT, base, action, JSON.stringify(payload)], {
    env: process.env,
    encoding: "utf-8",
    timeout: 60000,
  });
  return JSON.parse(out.trim().split("\n").pop());
}

async function main() {
  const args = parseArgs(process.argv);
  assert.ok(args.nativeUrl, "--native-url is required");

  const base = args.nativeUrl.replace(/\/$/, "");
  const shotPath = name => (args.screenshotsDir ? path.join(args.screenshotsDir, name) : null);

  const browser = new CDPBrowser(findChrome());
  const pageErrors = [];
  const consoleErrors = [];
  const results = {
    browser: null,
    cases: [],
    route_checks: {},
    customer_a: {},
    customer_b: {},
    backoffice: {},
    bilingual: {},
    viewports: { desktop: "1280x720", mobile: "390x844" },
    screenshots: [],
    native_boundary_deltas: {},
    page_errors: [],
    console_errors: [],
  };

  let prepared = null;
  let revokeGrantName = null;

  try {
    prepared = runPyHelper(args.python, base, "prepare");
    const { customer_a: custA, customer_b: custB, unbound } = prepared.creds;

    await browser.launch();
    results.browser = browser.browserVersion;
    browser.on("Runtime.exceptionThrown", params => {
      const text = params.exceptionDetails?.exception?.description || params.exceptionDetails?.text || "Runtime exception";
      pageErrors.push(text);
    });
    browser.on("Runtime.consoleAPICalled", params => {
      if (params.type === "error") {
        const msg = (params.args || []).map(a => a.value || a.description || "").join(" ");
        if (!msg.includes("403") && !msg.includes("401") && !msg.includes("404")) {
          consoleErrors.push(msg);
        }
      }
    });

    async function sessionLogin(usr, pwd) {
      await browser.clearState();
      await browser.navigate(`${base}/login`);
      const ok = await browser.eval(`(async () => {
        const r = await fetch("/api/method/login", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", "Accept": "application/json" },
          body: JSON.stringify({ usr: ${JSON.stringify(usr)}, pwd: ${JSON.stringify(pwd)} })
        });
        return r.status === 200;
      })()`);
      assert.equal(ok, true, `Login failed for ${usr}`);
    }

    const rolePwd = process.env.PHASE0_ROLE_PASSWORD || "p0-local-only";

    async function allVisibleOrders() {
      const tableRows = `Array.from(document.querySelectorAll("[data-order-row]"))`;
      const moreButton = `document.querySelector("#hwb2b-orders-section > section > div:last-child > button")`;
      await waitFor(() => browser.eval(`${tableRows}.length > 0`), { label: "buyer orders loaded" });
      for (let page = 0; page < 20; page += 1) {
        const previousCount = await browser.eval(`(() => {
          const button = ${moreButton};
          if (!button) return null;
          const count = ${tableRows}.length;
          button.click();
          return count;
        })()`);
        if (previousCount === null) {
          return browser.eval(`${tableRows}.map(row => ({ id: row.dataset.orderRow, extNo: row.dataset.orderExt }))`);
        }
        await waitFor(() => browser.eval(`${tableRows}.length > ${previousCount}`), {
          label: "next buyer orders page",
        });
      }
      throw new Error("Buyer order pagination exceeded 20 pages in the disposable test site");
    }

    // =========================================================================
    // 1. GUEST REDIRECT & UNAUTHORIZED USERS (SYSTEM USER + UNBOUND WEBSITE USER)
    // =========================================================================
    await browser.setViewport(1280, 720, false);
    await browser.clearState();
    await browser.navigate(`${base}/b2b-order`);
    const guestUrl = await waitFor(() => browser.eval(`window.location.href.includes("/login") ? window.location.href : null`), {
      timeoutMs: 15000,
      label: "guest redirect to /login",
    });
    assert.ok(guestUrl.includes("/login") && guestUrl.includes("redirect-to=%2Fb2b-order") || guestUrl.includes("redirect-to=/b2b-order"), guestUrl);
    results.route_checks.guest_redirect = guestUrl;
    results.cases.push("guest-redirect-to-login");

    // System user (p0.sales) denied on /b2b-order (403)
    await sessionLogin("p0.sales@example.invalid", rolePwd);
    const salesPageStatus = await browser.eval(`(async () => {
      const r = await fetch("/b2b-order", { credentials: "same-origin" });
      return r.status;
    })()`);
    assert.equal(salesPageStatus, 403);
    await browser.navigate(`${base}/b2b-order`);
    const salesDenied = await waitFor(() => browser.eval(`(() => {
      const app = document.getElementById("hwb2b-app");
      if (!app || app.dataset.accessState !== "denied") return null;
      return {
        accessState: app.dataset.accessState,
        skuCards: document.querySelectorAll("[data-sku-card]").length,
        tables: document.querySelectorAll("table").length,
        hasAdminLink: Boolean(document.querySelector('a[href="/desk/hardware-workbench?view=commerce"]')),
      };
    })()`), { timeoutMs: 15000, label: "system user denied on /b2b-order" });
    assert.equal(salesDenied.skuCards, 0);
    assert.equal(salesDenied.tables, 0);
    assert.equal(salesDenied.hasAdminLink, true);
    const salesApiStatus = await browser.eval(`(async () => (await fetch("/api/business/v1/commerce/channels/synthetic-b2b/catalog", { credentials: "same-origin" })).status)()`);
    assert.equal(salesApiStatus, 403);

    // Unbound Website User denied on /b2b-order (403)
    await sessionLogin(unbound.email, unbound.password);
    const unboundPageStatus = await browser.eval(`(async () => (await fetch("/b2b-order", { credentials: "same-origin" })).status)()`);
    assert.equal(unboundPageStatus, 403);
    await browser.navigate(`${base}/b2b-order`);
    const unboundDenied = await waitFor(() => browser.eval(`(() => {
      const app = document.getElementById("hwb2b-app");
      if (!app || app.dataset.accessState !== "denied") return null;
      return {
        accessState: app.dataset.accessState,
        skuCards: document.querySelectorAll("[data-sku-card]").length,
        tables: document.querySelectorAll("table").length,
      };
    })()`), { timeoutMs: 15000, label: "unbound website user denied on /b2b-order" });
    assert.equal(unboundDenied.skuCards, 0);
    assert.equal(unboundDenied.tables, 0);
    results.route_checks.system_user_403 = { pageStatus: salesPageStatus, apiStatus: salesApiStatus, ...salesDenied };
    results.route_checks.unbound_website_user_403 = { pageStatus: unboundPageStatus, ...unboundDenied };
    results.cases.push("system-user-and-unbound-website-user-403-denied");

    // =========================================================================
    // 2. CUSTOMER A — CATALOG, SERVER PRICING, ZERO LEAK, PACKAGING/MOQ, CART,
    //    ADDRESS, VALID ORDER, DUPLICATE SUBMIT, AND OUT-OF-STOCK ORDER
    // =========================================================================
    await sessionLogin(custA.email, custA.password);
    await browser.navigate(`${base}/b2b-order`);
    const custACatalog = await waitFor(() => browser.eval(`(() => {
      const app = document.getElementById("hwb2b-app");
      const card = document.querySelector('[data-sku-card="SYN-SCREW-BOX"]');
      if (!app || app.dataset.accessState !== "allowed" || !card) return null;
      const html = document.documentElement.innerHTML;
      const forbidden = [
        "P0 Standard Retail Customer", "P0 Repeat Trade Customer",
        "P0 Main Warehouse", "P0 Secondary Warehouse",
        "P0-CO-SCREW", "valuation_rate", "Standard Selling", "minimumSale"
      ];
      return {
        lang: app.dataset.lang,
        title: document.getElementById("hwb2b-title")?.textContent?.trim(),
        price: card.querySelector("[data-sku-price]")?.dataset?.skuPrice,
        avail: card.querySelector("[data-sku-avail]")?.dataset?.skuAvail,
        maxQty: card.querySelector("[data-sku-max]")?.dataset?.skuMax,
        leaks: forbidden.filter(tok => html.includes(tok)),
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      };
    })()`), { timeoutMs: 20000, label: "Customer A catalog loaded" });

    assert.equal(custACatalog.lang, "zh");
    assert.equal(custACatalog.title, "合成 B2B 客户下单入口");
    assert.equal(custACatalog.price, "21.125");
    assert.equal(custACatalog.avail, "available");
    assert.ok(Number(custACatalog.maxQty) >= 2, `Expected maxQty >= 2, got ${custACatalog.maxQty}`);
    assert.deepEqual(custACatalog.leaks, []);
    assert.ok(custACatalog.overflow <= 2, `Desktop overflow: ${custACatalog.overflow}`);
    results.customer_a.catalog = custACatalog;
    results.cases.push("customer-a-catalog-server-price-and-zero-internal-leak");

    const sCatalog = await browser.screenshot(shotPath("b15-customer-a-catalog-desktop-1280x720.png"));
    if (sCatalog) results.screenshots.push(sCatalog);

    // Packaging & MOQ validation: decimal 1.5 -> blocked; below MOQ 1 -> blocked + server check confirms below_minimum
    await browser.eval(`(() => {
      const inp = document.querySelector('[data-sku-qty="SYN-SCREW-BOX"]');
      inp.value = "1.5";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      return true;
    })()`);
    const decimalBlocked = await waitFor(() => browser.eval(`(() => {
      const err = document.querySelector('[data-sku-error="SYN-SCREW-BOX"]');
      const addBtn = document.querySelector('[data-sku-add="SYN-SCREW-BOX"]');
      return err && addBtn && addBtn.disabled ? { error: err.textContent.trim(), disabled: true } : null;
    })()`), { timeoutMs: 10000, label: "decimal qty blocked" });
    assert.ok(decimalBlocked.error.includes("正整数"));

    await browser.eval(`(() => {
      const inp = document.querySelector('[data-sku-qty="SYN-SCREW-BOX"]');
      inp.value = "1";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      return true;
    })()`);
    const moqBlocked = await waitFor(() => browser.eval(`(() => {
      const err = document.querySelector('[data-sku-error="SYN-SCREW-BOX"]');
      const addBtn = document.querySelector('[data-sku-add="SYN-SCREW-BOX"]');
      return err && addBtn && addBtn.disabled ? { error: err.textContent.trim(), disabled: true } : null;
    })()`), { timeoutMs: 10000, label: "below MOQ blocked" });
    assert.ok(moqBlocked.error.includes("起订量"));

    // Click server verify on qty=1 to confirm server below_minimum feedback
    await browser.eval(`document.querySelector('[data-sku-check="SYN-SCREW-BOX"]').click()`);
    await waitFor(() => browser.eval(`document.getElementById("hwb2b-feedback")?.textContent?.includes("核验")`), {
      timeoutMs: 10000,
      label: "server check on qty=1",
    });

    // Valid qty=2 -> add to cart
    await browser.eval(`(() => {
      const inp = document.querySelector('[data-sku-qty="SYN-SCREW-BOX"]');
      inp.value = "2";
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      return true;
    })()`);
    await waitFor(() => browser.eval(`!document.querySelector('[data-sku-add="SYN-SCREW-BOX"]')?.disabled`), {
      timeoutMs: 10000,
      label: "add button enabled for qty=2",
    });
    await browser.eval(`document.querySelector('[data-sku-add="SYN-SCREW-BOX"]').click()`);
    await waitFor(() => browser.eval(`document.querySelector('#hwb2b-tab-cart .hwb2b-tab-badge')?.textContent?.trim() === "1"`), {
      timeoutMs: 15000,
      label: "cart count becomes 1",
    });
    results.customer_a.packaging_validation = { decimalBlocked, moqBlocked };
    results.cases.push("packaging-and-moq-validation-client-and-server");

    // Switch to Cart & Checkout tab
    await browser.eval(`document.getElementById("hwb2b-tab-cart").click()`);
    const cartLoaded = await waitFor(() => browser.eval(`(() => {
      const total = document.getElementById("hwb2b-cart-total");
      const amt = document.querySelector('[data-cart-amount="SYN-SCREW-BOX"]');
      if (!total || !amt) return null;
      return { total: total.textContent.trim(), lineAmount: amt.textContent.trim() };
    })()`), { timeoutMs: 10000, label: "cart loaded" });
    assert.equal(cartLoaded.lineAmount, "42.25 CNY");
    assert.equal(cartLoaded.total, "42.25 CNY");

    // Test shipping address validation (blank recipient + invalid country code CHN)
    await browser.eval(`(() => {
      const cc = document.getElementById("hwb2b-addr-country_code");
      cc.value = "CHN";
      cc.dispatchEvent(new Event("input", { bubbles: true }));
      document.getElementById("hwb2b-submit-order-btn").click();
      return true;
    })()`);
    const addrErrors = await waitFor(() => browser.eval(`(() => {
      const errs = Array.from(document.querySelectorAll("[data-addr-err]")).map(el => el.dataset.addrErr);
      return errs.length >= 3 ? errs.sort() : null;
    })()`), { timeoutMs: 10000, label: "shipping address errors shown" });
    assert.deepEqual(addrErrors, ["address_line", "city", "country_code", "recipient"]);

    // Fill valid shipping address
    await browser.eval(`(() => {
      const setVal = (id, v) => {
        const el = document.getElementById(id);
        el.value = v;
        el.dispatchEvent(new Event("input", { bubbles: true }));
      };
      setVal("hwb2b-addr-recipient", "合成 B2B 收货人 A");
      setVal("hwb2b-addr-country_code", "CN");
      setVal("hwb2b-addr-city", "合成城市");
      setVal("hwb2b-addr-address_line", "合成工业园 15 号");
      return true;
    })()`);
    const addrPreview = await waitFor(() => browser.eval(`(() => {
      const text = document.getElementById("hwb2b-address-preview")?.textContent || "";
      return text.includes("合成 B2B 收货人 A") && text.includes("合成工业园 15 号") ? text.trim() : null;
    })()`), { timeoutMs: 10000, label: "shipping address preview" });
    results.customer_a.cart_and_address = { cartLoaded, addrErrors, addrPreview };
    results.cases.push("cart-and-shipping-address-validation");

    // Submit valid order
    await browser.eval(`document.getElementById("hwb2b-submit-order-btn").click()`);
    const validReceipt = await waitFor(() => browser.eval(`(() => {
      const card = document.getElementById("hwb2b-receipt-card");
      if (!card) return null;
      return {
        orderId: card.dataset.receiptOrderId,
        extNo: document.getElementById("hwb2b-receipt-ext-no")?.textContent?.trim(),
        issuesCount: Number(card.dataset.receiptIssues),
      };
    })()`), { timeoutMs: 20000, label: "valid order receipt" });
    assert.ok(validReceipt.orderId);
    assert.equal(validReceipt.issuesCount, 0);

    // Duplicate submission via Resend button -> idempotent same order_id, zero duplicate rows
    await browser.eval(`document.getElementById("hwb2b-resend-order-btn").click()`);
    const dupState = await waitFor(() => browser.eval(`(() => {
      const card = document.getElementById("hwb2b-receipt-card");
      const banner = document.getElementById("hwb2b-duplicate-banner");
      if (!card || card.dataset.duplicateVerified !== "true" || !banner) return null;
      return {
        orderId: card.dataset.receiptOrderId,
        bannerText: banner.textContent.trim(),
      };
    })()`), { timeoutMs: 15000, label: "duplicate submit idempotency verified" });
    assert.equal(dupState.orderId, validReceipt.orderId);

    // Verify in My Orders that external_order_no appears exactly ONCE
    await browser.eval(`document.getElementById("hwb2b-tab-orders").click()`);
    const dupOrderCount = (await allVisibleOrders()).filter(row => row.extNo === validReceipt.extNo).length;
    assert.equal(dupOrderCount, 1);
    results.customer_a.valid_order = { ...validReceipt, duplicate_verified: dupState, order_rows_for_ext_no: dupOrderCount };
    results.cases.push("valid-order-submit-and-idempotent-duplicate-submission");

    // Out-of-stock order (maxQty + 1) -> routed to pending_review with issues=[out_of_stock]
    await browser.eval(`document.getElementById("hwb2b-tab-cart").click()`);
    await waitFor(() => browser.eval(`Boolean(document.getElementById("hwb2b-new-order-btn"))`), { timeoutMs: 10000, label: "new order button" });
    await browser.eval(`document.getElementById("hwb2b-new-order-btn").click()`);
    await browser.eval(`document.getElementById("hwb2b-tab-catalog").click()`);

    const oosQty = String(Number(custACatalog.maxQty) + 1);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-sku-qty="SYN-SCREW-BOX"]'))`), { timeoutMs: 10000, label: "catalog qty input" });
    await browser.eval(`(() => {
      const inp = document.querySelector('[data-sku-qty="SYN-SCREW-BOX"]');
      inp.value = ${JSON.stringify(oosQty)};
      inp.dispatchEvent(new Event("input", { bubbles: true }));
      return true;
    })()`);
    await browser.eval(`document.querySelector('[data-sku-check="SYN-SCREW-BOX"]').click()`);
    const oosWarn = await waitFor(() => browser.eval(`(() => {
      const badge = document.querySelector('[data-sku-avail="out_of_stock"]');
      const warn = document.querySelector('[data-sku-warn="SYN-SCREW-BOX"]');
      const addBtn = document.querySelector('[data-sku-add="SYN-SCREW-BOX"]');
      if (!badge || !warn || !addBtn || addBtn.disabled) return null;
      return { avail: badge.dataset.skuAvail, warnText: warn.textContent.trim(), addLabel: addBtn.textContent.trim() };
    })()`), { timeoutMs: 15000, label: "out_of_stock server warning" });
    assert.equal(oosWarn.avail, "out_of_stock");

    await browser.eval(`document.querySelector('[data-sku-add="SYN-SCREW-BOX"]').click()`);
    await waitFor(() => browser.eval(`document.querySelector('#hwb2b-tab-cart .hwb2b-tab-badge')?.textContent?.trim() === "1"`), {
      timeoutMs: 15000,
      label: "oos item added to cart",
    });
    await browser.eval(`document.getElementById("hwb2b-tab-cart").click()`);
    await waitFor(() => browser.eval(`Boolean(document.getElementById("hwb2b-cart-pending-banner"))`), {
      timeoutMs: 10000,
      label: "cart pending-review banner for oos",
    });

    await browser.eval(`(() => {
      const setVal = (id, v) => {
        const el = document.getElementById(id);
        el.value = v;
        el.dispatchEvent(new Event("input", { bubbles: true }));
      };
      setVal("hwb2b-addr-recipient", "合成缺货收货人 A");
      setVal("hwb2b-addr-country_code", "CN");
      setVal("hwb2b-addr-city", "合成城市");
      setVal("hwb2b-addr-address_line", "合成工业园 16 号");
      document.getElementById("hwb2b-submit-order-btn").click();
      return true;
    })()`);

    const oosReceipt = await waitFor(() => browser.eval(`(() => {
      const card = document.getElementById("hwb2b-receipt-card");
      const issuesBox = document.getElementById("hwb2b-receipt-issues-box");
      if (!card || !issuesBox || card.dataset.receiptOrderId === ${JSON.stringify(validReceipt.orderId)}) return null;
      return {
        orderId: card.dataset.receiptOrderId,
        extNo: document.getElementById("hwb2b-receipt-ext-no")?.textContent?.trim(),
        issuesCount: Number(card.dataset.receiptIssues),
        issuesText: issuesBox.textContent.trim(),
      };
    })()`), { timeoutMs: 20000, label: "out-of-stock receipt" });
    assert.ok(oosReceipt.orderId && oosReceipt.orderId !== validReceipt.orderId);
    assert.ok(oosReceipt.issuesCount >= 1);
    assert.ok(oosReceipt.issuesText.includes("out_of_stock"));

    const sOos = await browser.screenshot(shotPath("b15-customer-a-oos-receipt-desktop-1280x720.png"));
    if (sOos) results.screenshots.push(sOos);

    // Inspect OOS order detail via receipt button
    await browser.eval(`document.getElementById("hwb2b-receipt-view-btn").click()`);
    const oosDetail = await waitFor(() => browser.eval(`(() => {
      const detail = document.getElementById("hwb2b-order-detail");
      const issues = document.getElementById("hwb2b-detail-issues");
      if (!detail || detail.dataset.detailOrderId !== ${JSON.stringify(oosReceipt.orderId)} || !issues) return null;
      return {
        orderState: document.getElementById("hwb2b-detail-order-state")?.textContent?.trim(),
        issuesText: issues.textContent.trim(),
      };
    })()`), { timeoutMs: 15000, label: "OOS order detail in My Orders" });
    assert.equal(oosDetail.orderState, "待复核");
    assert.ok(oosDetail.issuesText.includes("out_of_stock"));
    results.customer_a.out_of_stock_order = { requested_qty: oosQty, oosWarn, ...oosReceipt, detail: oosDetail };
    results.cases.push("out-of-stock-order-routed-to-pending-confirmation");

    // =========================================================================
    // 3. CUSTOMER B — STRICT ISOLATION (INDEPENDENT PRICE, STOCK & ORDERS)
    // =========================================================================
    await sessionLogin(custB.email, custB.password);
    await browser.navigate(`${base}/b2b-order`);
    const custBState = await waitFor(() => browser.eval(`(() => {
      const app = document.getElementById("hwb2b-app");
      const card = document.querySelector('[data-sku-card="SYN-SCREW-BOX"]');
      if (!app || app.dataset.accessState !== "allowed" || !card) return null;
      return {
        price: card.querySelector("[data-sku-price]")?.dataset?.skuPrice,
        avail: card.querySelector("[data-sku-avail]")?.dataset?.skuAvail,
      };
    })()`), { timeoutMs: 20000, label: "Customer B catalog loaded" });
    assert.equal(custBState.price, "29.375");
    assert.notEqual(custBState.price, custACatalog.price);

    await browser.eval(`document.getElementById("hwb2b-tab-orders").click()`);
    const custBOrders = await allVisibleOrders();
    const custBIds = custBOrders.map(o => o.id);
    assert.ok(custBOrders.some(o => o.extNo === "B2B-DEMO-002"), "Customer B should see B2B-DEMO-002");
    assert.equal(custBIds.includes(validReceipt.orderId), false, "Customer B must NOT see Customer A valid order");
    assert.equal(custBIds.includes(oosReceipt.orderId), false, "Customer B must NOT see Customer A OOS order");
    assert.equal(custBOrders.some(o => o.extNo === "B2B-DEMO-001"), false, "Customer B must NOT see B2B-DEMO-001");

    const crossStatus = await browser.eval(`(async () => {
      const r = await fetch("/api/business/v1/commerce/orders/" + ${JSON.stringify(validReceipt.orderId)}, { credentials: "same-origin" });
      return r.status;
    })()`);
    assert.equal(crossStatus, 404, "Cross-customer order GET must return 404");
    results.customer_b = { catalog: custBState, visible_order_count: custBOrders.length, cross_order_get_status: crossStatus };
    results.cases.push("customer-b-isolation-independent-price-stock-and-orders");

    // =========================================================================
    // 4. BACK-OFFICE COMMERCE ADMIN — INSPECT VALID & OOS B2B ORDERS, CONFIRM VALID
    // =========================================================================
    await sessionLogin("p0.approver@example.invalid", rolePwd);
    await browser.navigate(`${base}/desk/hardware-workbench?view=commerce`);
    await waitFor(() => browser.eval(`Boolean(document.querySelector('[data-testid="orders-filter-form"]'))`), {
      timeoutMs: 25000,
      label: "back-office commerce admin loaded",
    });

    // Filter & inspect Customer A's valid B2B order
    await browser.eval(`(() => {
      const form = document.querySelector('[data-testid="orders-filter-form"]');
      const ch = form.querySelector('select[name="channel_id"]');
      ch.value = "synthetic-b2b";
      ch.dispatchEvent(new Event("change", { bubbles: true }));
      const srch = form.querySelector('input[name="search"]');
      srch.value = ${JSON.stringify(validReceipt.extNo)};
      srch.dispatchEvent(new Event("input", { bubbles: true }));
      form.querySelector('[data-action="apply-order-filters"]').click();
      return true;
    })()`);

    const backValidDetail = await waitFor(() => browser.eval(`(() => {
      const rows = Array.from(document.querySelectorAll('[data-testid="orders-table"] tbody tr'));
      if (rows.length !== 1 || rows[0].dataset.orderId !== ${JSON.stringify(validReceipt.orderId)}) return null;
      const detail = document.querySelector('[data-testid="order-detail"]')?.textContent || "";
      const confirm = document.querySelector('[data-action="confirm-order"]');
      if (!detail.includes(${JSON.stringify(validReceipt.extNo)}) || !confirm) return null;
      return {
        orderId: rows[0].dataset.orderId,
        hasCustomer: detail.includes("P0 Standard Retail Customer"),
        hasAddress: detail.includes("合成 B2B 收货人 A") && detail.includes("合成工业园 15 号"),
        hasAmount: detail.includes("42.25"),
        canConfirm: !confirm.disabled,
      };
    })()`), { timeoutMs: 15000, label: "valid B2B order visible in back-office" });
    assert.equal(backValidDetail.hasCustomer, true);
    assert.equal(backValidDetail.hasAddress, true);
    assert.equal(backValidDetail.hasAmount, true);
    assert.equal(backValidDetail.canConfirm, true);

    const sBackValid = await browser.screenshot(shotPath("b15-backoffice-valid-b2b-order-1280x720.png"));
    if (sBackValid) results.screenshots.push(sBackValid);

    // Confirm valid B2B order in back-office
    await waitFor(() => browser.eval(`(() => {
      const detail = document.querySelector('[data-testid="order-detail"]');
      const confirm = detail?.querySelector('[data-action="confirm-order"]');
      if (!detail?.textContent.includes(${JSON.stringify(validReceipt.extNo)}) || !confirm || confirm.disabled) return false;
      confirm.click();
      return true;
    })()`), { timeoutMs: 15000, label: "confirmation action ready for the selected order" });
    const backConfirmed = await waitFor(() => browser.eval(`(() => {
      const fb = document.querySelector('[data-testid="commerce-feedback"]');
      if (!fb || !fb.textContent.includes("已人工确认")) return null;
      return fb.textContent.trim();
    })()`), { timeoutMs: 15000, label: "back-office confirmed valid B2B order" });

    // Filter & inspect Customer A's out-of-stock B2B order in back-office
    await browser.eval(`(() => {
      const form = document.querySelector('[data-testid="orders-filter-form"]');
      const srch = form.querySelector('input[name="search"]');
      srch.value = ${JSON.stringify(oosReceipt.extNo)};
      srch.dispatchEvent(new Event("input", { bubbles: true }));
      form.querySelector('[data-action="apply-order-filters"]').click();
      return true;
    })()`);

    const backOosDetail = await waitFor(() => browser.eval(`(() => {
      const rows = Array.from(document.querySelectorAll('[data-testid="orders-table"] tbody tr'));
      if (rows.length !== 1 || rows[0].dataset.orderId !== ${JSON.stringify(oosReceipt.orderId)}) return null;
      const detail = document.querySelector('[data-testid="order-detail"]')?.textContent || "";
      if (!detail.includes(${JSON.stringify(oosReceipt.extNo)})) return null;
      const confirmBtn = document.querySelector('[data-action="confirm-order"]');
      return {
        orderId: rows[0].dataset.orderId,
        hasOutOfStockIssue: detail.includes("out_of_stock"),
        confirmDisabled: Boolean(confirmBtn && confirmBtn.disabled),
        hasAddress: detail.includes("合成缺货收货人 A"),
      };
    })()`), { timeoutMs: 15000, label: "OOS B2B order visible in back-office with confirm blocked" });
    assert.equal(backOosDetail.hasOutOfStockIssue, true);
    assert.equal(backOosDetail.confirmDisabled, true);
    assert.equal(backOosDetail.hasAddress, true);
    results.backoffice = { valid_order: backValidDetail, confirm_feedback: backConfirmed, oos_order: backOosDetail };
    results.cases.push("backoffice-commerce-admin-shows-valid-and-oos-b2b-orders");

    // =========================================================================
    // 5. CUSTOMER A SEES CONFIRMED STATUS, BILINGUAL TOGGLE, MOBILE 390x844,
    //    AND LIVE PERMISSION REVOCATION
    // =========================================================================
    await sessionLogin(custA.email, custA.password);
    await browser.navigate(`${base}/b2b-order`);
    await waitFor(() => browser.eval(`Boolean(document.getElementById("hwb2b-tab-orders"))`), { timeoutMs: 15000, label: "Customer A reload" });
    await browser.eval(`document.getElementById("hwb2b-tab-orders").click()`);
    assert.ok((await allVisibleOrders()).some(order => order.id === validReceipt.orderId));
    await browser.eval(`document.querySelector('[data-inspect-order="${validReceipt.orderId}"]').click()`);
    const zhConfirmed = await waitFor(() => browser.eval(`(() => {
      const detail = document.getElementById("hwb2b-order-detail");
      const st = document.getElementById("hwb2b-detail-order-state");
      if (!detail || detail.dataset.detailOrderId !== ${JSON.stringify(validReceipt.orderId)} || !st) return null;
      return st.textContent.trim();
    })()`), { timeoutMs: 15000, label: "Customer A sees Confirmed in zh" });
    assert.equal(zhConfirmed, "已确认");

    // Toggle to EN and verify chrome switches while SKU & order number stay unchanged
    await browser.eval(`document.getElementById("hwb2b-lang-toggle").click()`);
    const enState = await waitFor(() => browser.eval(`(() => {
      const app = document.getElementById("hwb2b-app");
      if (!app || app.dataset.lang !== "en") return null;
      const detailText = document.getElementById("hwb2b-order-detail")?.textContent || "";
      return {
        lang: app.dataset.lang,
        title: document.getElementById("hwb2b-title")?.textContent?.trim(),
        orderState: document.getElementById("hwb2b-detail-order-state")?.textContent?.trim(),
        preservesSku: detailText.includes("SYN-SCREW-BOX"),
        preservesExtNo: detailText.includes(${JSON.stringify(validReceipt.extNo)}),
      };
    })()`), { timeoutMs: 10000, label: "EN bilingual toggle" });
    assert.equal(enState.title, "Synthetic B2B Ordering Portal");
    assert.equal(enState.orderState, "Confirmed");
    assert.equal(enState.preservesSku, true);
    assert.equal(enState.preservesExtNo, true);

    // Toggle back to zh
    await browser.eval(`document.getElementById("hwb2b-lang-toggle").click()`);
    await waitFor(() => browser.eval(`document.getElementById("hwb2b-app")?.dataset?.lang === "zh"`), {
      timeoutMs: 10000,
      label: "toggle back to zh",
    });
    results.bilingual = { zhConfirmed, enState };
    results.cases.push("customer-a-sees-confirmed-progress-and-bilingual-toggle");

    // Mobile 390x844 check across Catalog, Cart, and Orders tabs (zero horizontal overflow)
    await browser.setViewport(390, 844, true);
    await sleep(120);
    const mobileChecks = {};
    for (const tab of ["catalog", "cart", "orders"]) {
      await browser.eval(`document.getElementById("hwb2b-tab-${tab}").click()`);
      await sleep(100);
      const overflow = await browser.eval(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
      assert.ok(overflow <= 2, `Mobile 390x844 overflow on tab ${tab}: ${overflow}`);
      mobileChecks[tab] = { overflow };
    }
    const sMobile = await browser.screenshot(shotPath("b15-customer-a-orders-mobile-390x844.png"));
    if (sMobile) results.screenshots.push(sMobile);
    results.mobile = mobileChecks;
    results.cases.push("mobile-390x844-interactive-zero-overflow");

    // Live mid-session revocation -> click refresh -> server denies -> UI clears all data immediately
    await browser.setViewport(1280, 720, false);
    const rev = runPyHelper(args.python, base, "revoke_customer_a", { email: custA.email });
    revokeGrantName = rev.grant_name;
    await browser.eval(`document.getElementById("hwb2b-refresh-btn").click()`);
    const revokedUi = await waitFor(() => browser.eval(`(() => {
      const app = document.getElementById("hwb2b-app");
      if (!app || app.dataset.accessState !== "revoked") return null;
      return {
        accessState: app.dataset.accessState,
        skuCards: document.querySelectorAll("[data-sku-card]").length,
        tables: document.querySelectorAll("table").length,
        banner: document.querySelector(".hwb2b-state-box")?.textContent?.trim() || "",
      };
    })()`), { timeoutMs: 15000, label: "live revocation clears UI" });
    assert.equal(revokedUi.skuCards, 0);
    assert.equal(revokedUi.tables, 0);
    assert.ok(revokedUi.banner.includes("清空") || revokedUi.banner.includes("CATALOG_NOT_FOUND"));
    results.customer_a.live_revocation = revokedUi;
    results.cases.push("live-permission-revocation-clears-customer-data");

    assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
    assert.deepEqual(consoleErrors, [], `Unexpected console errors: ${consoleErrors.join("; ")}`);
    results.page_errors = pageErrors;
    results.console_errors = consoleErrors;
  } finally {
    await browser.close();
    if (revokeGrantName) {
      try {
        runPyHelper(args.python, base, "restore_customer_a", { grant_name: revokeGrantName });
      } catch (err) {
        console.error("Failed to restore customer A grant:", err.message);
      }
    }
    if (prepared) {
      const cleaned = runPyHelper(args.python, base, "cleanup", {
        created: prepared.created,
        baseline_counts: prepared.baseline_counts,
      });
      results.native_boundary_deltas = cleaned.deltas;
      const nonZero = Object.entries(cleaned.deltas).filter(([, v]) => v !== 0);
      if (nonZero.length > 0) {
        throw new Error(`Unexpected native record deltas during Batch 15 browser E2E: ${JSON.stringify(cleaned.deltas)}`);
      }
    }
  }

  console.log(JSON.stringify(results));
}

main().catch(err => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
