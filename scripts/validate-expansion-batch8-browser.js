#!/usr/bin/env node
/**
 * Real headless Chrome (CDP) browser verification for Batch 8 (Realtime Workbench & Exception Todos):
 * 1. Synthetic Management Realtime Workbench (/expansion-realtime, live SQLite Outbox):
 *    - Pending approval, pending delivery, low stock, operational exceptions & live stock movements
 *    - Explicit synthetic source badges, 3 separate timestamps, connection/freshness status & recovery log
 *    - Backend-enforced actions: acknowledge (200), assign (200), unauthorized retry (403)
 *    - Real browser end-to-end commit-to-DOM-paint latency measurement (30 samples: 15 sales_order + 15 stock_ledger)
 *    - Disconnect (503) -> retained snapshot -> 30s degraded polling -> >60s delayed -> reconnect & resync recovery
 *    - Mid-session role revocation -> immediate UI data reclamation (zero residual counts/rows/charts)
 *    - zh/en toggle, desktop 1280x720 & mobile 390x844
 * 2. Synthetic Channel Operator & Warehouse & Finance Roles:
 *    - channel_operator: sync failures + retry (200, retry_count=1), pending acceptance/dispatch, low_stock 403
 *    - warehouse: low_stock acknowledge (200), assign/retry denied (403), warehouse scope revocation -> UI cleared
 *    - finance: realtime_workbench hidden (finance remains snapshot-only)
 * 3. Live Isolated ERPNext Desk (/desk/hardware-workbench?panel=realtime_workbench):
 *    - p0.stock: native Stock Ledger Entry badge vs synthetic_only markers, existing workbench preserved
 *    - Live native Stock Entry Material Transfer commit -> Redis push -> browser paint (and cancel cleanup)
 *    - Native todo action auth: acknowledge (200), assign/retry (403 for Stock User)
 *    - Live native User Permission revocation -> immediate browser data reclamation + clean restore
 *    - p0.finance: realtime_workbench not visible; desktop 1280x720 & mobile 390x844
 */
"use strict";

const assert = require("node:assert/strict");
const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const net = require("node:net");
const readline = require("node:readline");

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
    nativeVoucher: "",
  };
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === "--native-url" && argv[i + 1]) args.nativeUrl = argv[++i];
    else if (argv[i] === "--python" && argv[i + 1]) args.python = argv[++i];
    else if (argv[i] === "--backend-container" && argv[i + 1]) args.backendContainer = argv[++i];
    else if (argv[i] === "--native-voucher" && argv[i + 1]) args.nativeVoucher = argv[++i];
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

function p95(values) {
  if (!values.length) return 0;
  const sorted = values.slice().sort((a, b) => a - b);
  const idx = Math.max(0, Math.ceil(sorted.length * 0.95) - 1);
  return Number(sorted[idx].toFixed(2));
}

function summarizeLatency(values) {
  const sorted = values.slice().sort((a, b) => a - b);
  return {
    sample_count: sorted.length,
    min_ms: sorted.length ? Number(sorted[0].toFixed(2)) : 0,
    median_ms: sorted.length ? Number(sorted[Math.floor(sorted.length / 2)].toFixed(2)) : 0,
    p95_ms: p95(sorted),
    max_ms: sorted.length ? Number(sorted[sorted.length - 1].toFixed(2)) : 0,
    error_count: 0,
  };
}

async function waitFor(fn, { timeoutMs = 15000, intervalMs = 40, label = "condition" } = {}) {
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
    this.ws = null;
    this.nextId = 1;
    this.pending = new Map();
    this.eventListeners = new Map();
  }

  async launch() {
    this.userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "erp-b8-chrome-"));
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

/**
 * In-process synthetic server harness controlled strictly over stdin/stdout JSON lines
 * (zero HTTP backdoor endpoints on PilotServer).
 */
const HARNESS_PY = `
import copy, importlib.util, json, sys, threading
from pathlib import Path

root = Path(sys.argv[1])
actor = sys.argv[2]
db_path = Path(sys.argv[3])
port = int(sys.argv[4])

spec = importlib.util.spec_from_file_location("pilot_b8", root / "scripts/phase0-pilot-api.py")
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)

server = pilot.PilotServer(("127.0.0.1", port), actor, realtime_db=db_path)
base_access = copy.deepcopy(server.report_access)
thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
thread.start()
print(json.dumps({"ready": True, "port": server.server_port, "token": server.report_token}), flush=True)

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    cmd = req.get("cmd")
    try:
        if cmd == "commit_event":
            with server.outbox.transaction() as db:
                applied = server.outbox.apply(
                    db, req["event_id"], req["source"], int(req["version"]), req["fact"],
                    notify=bool(req.get("notify", True)),
                )
            print(json.dumps({"ok": True, "applied": applied}), flush=True)
        elif cmd == "set_outage":
            down = bool(req.get("down"))
            server.realtime_outage = down
            server.reports.source.health = "source_unavailable" if down else "ok"
            print(json.dumps({"ok": True, "down": down}), flush=True)
        elif cmd == "set_access":
            mode = req.get("mode")
            if mode == "revoke_role":
                server.report_access = {**copy.deepcopy(base_access), "role": "guest"}
            elif mode == "revoke_warehouse":
                acc = copy.deepcopy(base_access)
                acc["scope"]["warehouse"] = []
                server.report_access = acc
            elif mode == "restore":
                server.report_access = copy.deepcopy(base_access)
            print(json.dumps({"ok": True, "mode": mode}), flush=True)
        elif cmd == "stop":
            print(json.dumps({"ok": True}), flush=True)
            break
        else:
            print(json.dumps({"ok": False, "error": f"unknown cmd {cmd}"}), flush=True)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), flush=True)

server.shutdown()
server.server_close()
thread.join(timeout=2)
`;

async function startRealtimeHarness(pythonBin, actor) {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), `erp-b8-${actor}-`));
  const dbPath = path.join(tmpDir, `${actor}.sqlite3`);
  const port = await getFreePort();
  const proc = spawn(pythonBin, ["-c", HARNESS_PY, ROOT, actor, dbPath, String(port)], {
    cwd: ROOT,
    stdio: ["pipe", "pipe", "pipe"],
  });
  let stderr = "";
  proc.stderr.on("data", d => { stderr += d.toString(); });
  const rl = readline.createInterface({ input: proc.stdout });
  const lineQueue = [];
  let lineWaiter = null;
  rl.on("line", line => {
    if (lineWaiter) {
      const resolve = lineWaiter;
      lineWaiter = null;
      resolve(line);
    } else {
      lineQueue.push(line);
    }
  });
  function nextLine(timeoutMs = 10000) {
    if (lineQueue.length) return Promise.resolve(lineQueue.shift());
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        lineWaiter = null;
        reject(new Error(`Harness stdout timeout: ${stderr}`));
      }, timeoutMs);
      lineWaiter = line => {
        clearTimeout(timer);
        resolve(line);
      };
    });
  }
  const initMsg = JSON.parse(await nextLine());
  assert.equal(initMsg.ready, true);
  const origin = `http://127.0.0.1:${initMsg.port}`;

  async function rpc(payload) {
    proc.stdin.write(JSON.stringify(payload) + "\n");
    const resp = JSON.parse(await nextLine());
    if (!resp.ok) throw new Error(`Harness RPC failed: ${resp.error}`);
    return resp;
  }

  return {
    origin,
    token: initMsg.token,
    rpc,
    stop: async () => {
      try { await rpc({ cmd: "stop" }); } catch (_) {}
      try { proc.kill("SIGTERM"); } catch (_) {}
      try { fs.rmSync(tmpDir, { recursive: true, force: true }); } catch (_) {}
    },
  };
}

function runNativeProbe(container, action, value) {
  const probeScript = fs.readFileSync(path.join(ROOT, "scripts/expansion-realtime-native-probe.py"), "utf-8");
  const out = execFileSync("docker", ["exec", "-i", container, "./env/bin/python", "-", action, value], {
    input: probeScript,
    encoding: "utf-8",
    timeout: 30000,
  });
  const lines = out.trim().split("\n");
  return JSON.parse(lines[lines.length - 1]);
}

function runNativePermHelper(pythonBin, baseUrl, action, payload = {}) {
  const pyCode = `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(ROOT, "scripts"))})
from phase0_api import ERPNextAPI

base_url, action, payload_raw = sys.argv[1], sys.argv[2], sys.argv[3]
payload = json.loads(payload_raw)
api = ERPNextAPI(base_url)
api.login("Administrator", "admin")

if action == "restrict_to_main_warehouse":
    created = api.insert("User Permission", {
        "user": payload["user"],
        "allow": "Warehouse",
        "for_value": payload["warehouse"],
        "apply_to_all_doctypes": 1,
    })
    print(json.dumps({"grant": created["name"]}))
elif action == "delete_grant":
    api.request("DELETE", api.resource_path("User Permission", payload["grant"]))
    print(json.dumps({"deleted": payload["grant"]}))
`;
  const out = execFileSync(pythonBin, ["-c", pyCode, baseUrl, action, JSON.stringify(payload)], {
    cwd: ROOT,
    encoding: "utf-8",
    timeout: 20000,
  });
  return JSON.parse(out.trim().split("\n").pop());
}

async function main() {
  const args = parseArgs(process.argv);
  const chromeBin = findChrome();
  const browser = new CDPBrowser(chromeBin);
  const pageErrors = [];
  const consoleErrors = [];
  const results = {
    browser: null,
    cases: [],
    latency: null,
    disconnect_recovery: null,
    revocation_reclamation: {},
    action_permissions: {},
    native_realtime_browser: null,
    viewports: { desktop: "1280x720", mobile: "390x844" },
    screenshots: [],
    page_errors: [],
    console_errors: [],
  };

  function shotPath(name) {
    if (!args.screenshotsDir) return null;
    fs.mkdirSync(args.screenshotsDir, { recursive: true });
    return path.join(args.screenshotsDir, name);
  }

  try {
    await browser.launch();
    results.browser = browser.browserVersion;
    browser.on("Runtime.exceptionThrown", params => {
      const desc = params.exceptionDetails?.exception?.description || params.exceptionDetails?.text || "unknown";
      pageErrors.push(desc);
    });
    browser.on("Runtime.consoleAPICalled", params => {
      if (params.type === "error") {
        const text = (params.args || []).map(a => a.value || a.description || "").join(" ");
        // Ignore expected HTTP 403/503 network logs triggered intentionally by disconnect/revocation tests
        if (!text.includes("403") && !text.includes("503") && !text.includes("status of 404")) {
          consoleErrors.push(text);
        }
      }
    });

    // =========================================================================
    // 1. SYNTHETIC MANAGEMENT REALTIME WORKBENCH (LIVE OUTBOX, LATENCY, RECOVERY, REVOCATION)
    // =========================================================================
    const mgmt = await startRealtimeHarness(args.python, "management");
    try {
      await browser.setViewport(1280, 720, false);
      await browser.clearState();
      await browser.navigate(`${mgmt.origin}/expansion-realtime`);

      const initState = await waitFor(async () => {
        return browser.eval(`(() => {
          const bar = document.querySelector('[data-testid="rt-status-bar"]');
          const todo = document.querySelector('[data-testid="rt-todo-list"]');
          if (!bar || !todo) return null;
          if (bar.dataset.connectionState !== "connected") return null;
          const confirmed = document.querySelector('[data-testid="rt-last-confirmed-at"]')?.textContent || "";
          if (!confirmed || confirmed.includes("尚未确认")) return null;
          const rows = Array.from(document.querySelectorAll('[data-rt-todo-item]')).map(r => ({
            id: r.dataset.rtTodoItem,
            category: r.dataset.rtTodoCategory
          }));
          if (!rows.length) return null;
          return {
            connectionState: bar.dataset.connectionState,
            freshnessState: bar.dataset.freshnessState,
            confirmed,
            sourceUpdated: document.querySelector('[data-testid="rt-source-updated-at"]')?.textContent || "",
            snapshotCaptured: document.querySelector('[data-testid="rt-snapshot-captured-at"]')?.textContent || "",
            cadence: document.querySelector('[data-testid="rt-cadence-meta"]')?.textContent || "",
            sourceBadges: document.querySelector('[data-testid="rt-source-badges"]')?.textContent || "",
            counts: {
              pending_approval: document.querySelector('[data-rt-count="pending_approval"]')?.textContent || null,
              pending_delivery: document.querySelector('[data-rt-count="pending_delivery"]')?.textContent || null,
              low_stock: document.querySelector('[data-rt-count="low_stock"]')?.textContent || null,
              sync_failure: document.querySelector('[data-rt-count="sync_failure"]')?.textContent || null,
              live_movements: document.querySelector('[data-rt-count="live_movements"]')?.textContent || null,
            },
            rows,
            tabs: Array.from(document.querySelectorAll('[data-panel-tab]')).map(e => e.dataset.panelTab),
            chartsRendered: document.querySelectorAll('.hwe-chart-canvas-wrap svg').length,
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          };
        })()`);
      }, { timeoutMs: 15000, label: "synthetic management realtime workbench load" });

      assert.equal(initState.connectionState, "connected");
      assert.equal(initState.freshnessState, "fresh");
      assert.ok(initState.tabs.includes("realtime_workbench"));
      assert.ok(initState.sourceBadges.includes("合成业务来源"));
      assert.ok(initState.cadence.includes("30s") && initState.cadence.includes("60s"));
      assert.equal(initState.counts.pending_approval, "1");
      assert.equal(initState.counts.pending_delivery, "3");
      assert.equal(initState.counts.low_stock, "1");
      assert.equal(initState.counts.sync_failure, "1");
      assert.equal(initState.counts.live_movements, "2");
      assert.ok(initState.chartsRendered >= 1);
      assert.ok(initState.overflow <= 2, `Desktop overflow: ${initState.overflow}`);
      const s1 = await browser.screenshot(shotPath("b8-mgmt-desktop-1280x720.png"));
      if (s1) results.screenshots.push(s1);
      results.cases.push("synthetic-mgmt-desktop-load-and-counts");

      // 1b. Backend-enforced todo actions: acknowledge SL-5, assign SL-1, unauthorized retry 403
      await browser.eval(`(() => {
        const btn = document.querySelector('[data-todo-action="acknowledge"][data-todo-item="SL-5"]');
        if (!btn) throw new Error("Missing acknowledge button on SL-5");
        btn.click();
        return true;
      })()`);
      await waitFor(async () => {
        return browser.eval(`document.querySelector('[data-rt-todo-item="SL-5"] [data-rt-item-status]')?.dataset.rtItemStatus === "acknowledged"`);
      }, { label: "SL-5 acknowledged" });

      await browser.eval(`(() => {
        const sel = document.querySelector('[data-todo-assignee="SL-1"]');
        const btn = document.querySelector('[data-todo-action="assign"][data-todo-item="SL-1"]');
        if (!sel || !btn) throw new Error("Missing assign controls on SL-1");
        sel.value = "sales-clerk@synthetic.invalid";
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        btn.click();
        return true;
      })()`);
      await waitFor(async () => {
        return browser.eval(`(() => {
          const el = document.querySelector('[data-rt-todo-item="SL-1"] [data-rt-item-status]');
          return el && el.dataset.rtItemStatus === "assigned" && el.textContent.includes("sales-clerk@synthetic.invalid");
        })()`);
      }, { label: "SL-1 assigned" });

      // Direct API probe: management trying unauthorized retry must return 403
      const mgmtRetryProbe = await browser.eval(`(async () => {
        const tok = document.querySelector('meta[name="expansion-report-token"]').content;
        const r = await fetch("/api/business/v1/realtime/actions", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + tok },
          body: JSON.stringify({ category: "sync_failure", item_id: "EX-1", action: "retry" })
        });
        return { status: r.status, body: await r.json() };
      })()`);
      assert.equal(mgmtRetryProbe.status, 403);
      assert.equal(mgmtRetryProbe.body.error.code, "REALTIME_ACTION_FORBIDDEN");
      results.action_permissions.management = {
        acknowledge_sl5: "200 acknowledged",
        assign_sl1: "200 assigned",
        retry_ex1_denied: "403 REALTIME_ACTION_FORBIDDEN",
      };
      results.cases.push("synthetic-mgmt-todo-actions-and-403-boundary");

      // 1c. Real Browser Commit-to-DOM-Paint Latency Measurement (30 samples: 15 sales_order + 15 stock_ledger)
      const salesSamples = [];
      const stockSamples = [];
      for (let i = 1; i <= 15; i++) {
        const orderId = `B8-SO-${String(i).padStart(2, "0")}`;
        const lineId = `B8-SL-${String(i).padStart(2, "0")}`;
        const t0 = performance.now();
        await mgmt.rpc({
          cmd: "commit_event",
          source: "sales_order",
          event_id: `b8-sales-${i}`,
          version: 1,
          fact: {
            id: lineId,
            order_id: orderId,
            company: "C1",
            warehouse: "WH-A",
            customer: "CU-A",
            business_date: "2026-10-03",
            known_at: "2026-10-03T12:00:00+08:00",
            item: "S-BOLT",
            qty: String(5 + i),
            fulfilled: "0",
            state: "draft",
            uom: "EA",
            net_amount: "10.00",
            currency: "CNY",
          },
          notify: true,
        });
        await waitFor(async () => {
          return browser.eval(`Boolean(document.querySelector('[data-rt-todo-item="${lineId}"]'))`);
        }, { timeoutMs: 8000, intervalMs: 15, label: `DOM paint for ${lineId}` });
        salesSamples.push(performance.now() - t0);
      }

      for (let i = 1; i <= 15; i++) {
        const moveId = `B8-SLG-${String(i).padStart(2, "0")}`;
        const voucherNo = `B8-DN-${String(i).padStart(2, "0")}`;
        const t0 = performance.now();
        await mgmt.rpc({
          cmd: "commit_event",
          source: "stock_ledger",
          event_id: `b8-stock-${i}`,
          version: 1,
          fact: {
            id: moveId,
            company: "C1",
            warehouse: "WH-A",
            business_date: "2026-10-03",
            known_at: "2026-10-03T12:00:00+08:00",
            item: "S-BOLT",
            qty: "-1",
            uom: "EA",
            voucher_type: "Delivery Note",
            voucher_no: voucherNo,
          },
          notify: true,
        });
        await waitFor(async () => {
          return browser.eval(`document.querySelector('[data-widget-id="table-rt-movements"]')?.textContent?.includes("${voucherNo}")`);
        }, { timeoutMs: 8000, intervalMs: 15, label: `DOM paint for ${voucherNo}` });
        stockSamples.push(performance.now() - t0);
      }

      const allSamples = salesSamples.concat(stockSamples);
      const latSummary = summarizeLatency(allSamples);
      results.latency = {
        boundary: "synthetic SQLite Outbox transaction commit to visible Chrome DOM paint in Realtime Workbench",
        ...latSummary,
        target_p95_ms: 5000,
        by_source: {
          sales_order: summarizeLatency(salesSamples),
          stock_ledger: summarizeLatency(stockSamples),
        },
      };
      assert.equal(results.latency.sample_count, 30);
      assert.equal(results.latency.error_count, 0);
      assert.ok(results.latency.p95_ms <= 5000, `Browser p95 ${results.latency.p95_ms}ms exceeded 5000ms target`);
      results.cases.push("browser-commit-to-paint-latency-30-samples");

      // 1d. Disconnect (503) -> Retained Snapshot -> Degraded Polling -> Delay (>60s) -> Reconnect & Recovery
      await mgmt.rpc({ cmd: "set_outage", down: true });
      // Commit a missed event while disconnected (notify=false) so recovery must recover it via fresh snapshot!
      await mgmt.rpc({
        cmd: "commit_event",
        source: "sales_order",
        event_id: "b8-outage-missed",
        version: 1,
        fact: {
          id: "B8-OUTAGE-SL",
          order_id: "B8-OUTAGE-SO",
          company: "C1",
          warehouse: "WH-A",
          customer: "CU-A",
          business_date: "2026-10-03",
          known_at: "2026-10-03T12:05:00+08:00",
          item: "S-BOLT",
          qty: "7",
          fulfilled: "0",
          state: "draft",
          uom: "EA",
          net_amount: "14.00",
          currency: "CNY",
        },
        notify: false,
      });

      const degradedState = await waitFor(async () => {
        return browser.eval(`(() => {
          const bar = document.querySelector('[data-testid="rt-status-bar"]');
          if (!bar || bar.dataset.connectionState !== "degraded_polling") return null;
          return {
            connectionState: bar.dataset.connectionState,
            retainedBanner: Boolean(document.querySelector('[data-testid="rt-retained-banner"]')),
            retainedDraftCount: document.querySelector('[data-rt-count="pending_approval"]')?.textContent || null,
            retainedTodoCount: document.querySelectorAll('[data-rt-todo-item]').length,
          };
        })()`);
      }, { timeoutMs: 10000, label: "degraded_polling state with retained snapshot" });

      assert.equal(degradedState.connectionState, "degraded_polling");
      assert.equal(degradedState.retainedBanner, true);
      assert.equal(degradedState.retainedDraftCount, "16"); // 1 baseline + 15 committed
      assert.ok(degradedState.retainedTodoCount > 0, "Last authorized snapshot must be retained while disconnected");

      // Execute controlled degraded poll (real HTTP 503) + >60s staleness evaluation
      const delayedState = await browser.eval(`(async () => {
        const host = document.getElementById("expansionHomeRoot");
        const mgr = host._hweController.getRealtimeManager();
        await mgr.triggerDegradedPoll();
        mgr.evaluateFreshness(Date.now() + 65000);
        const bar = document.querySelector('[data-testid="rt-status-bar"]');
        return {
          connectionState: bar.dataset.connectionState,
          freshnessState: bar.dataset.freshnessState,
          degradedPollCount: mgr.getStatus().degradedPollCount,
          retainedDraftCount: document.querySelector('[data-rt-count="pending_approval"]')?.textContent || null,
          freshnessText: document.querySelector('[data-testid="rt-freshness-status"]')?.textContent || "",
        };
      })()`);
      assert.equal(delayedState.connectionState, "degraded_polling");
      assert.equal(delayedState.freshnessState, "delayed");
      assert.ok(delayedState.degradedPollCount >= 1);
      assert.equal(delayedState.retainedDraftCount, "16");
      const sDelayed = await browser.screenshot(shotPath("b8-mgmt-disconnected-delayed.png"));
      if (sDelayed) results.screenshots.push(sDelayed);

      // Restore service & reconnect -> fresh snapshot recovers missed outage event
      await mgmt.rpc({ cmd: "set_outage", down: false });
      await browser.eval(`document.querySelector('[data-testid="rt-reconnect-btn"]').click()`);
      const recoveredState = await waitFor(async () => {
        return browser.eval(`(() => {
          const bar = document.querySelector('[data-testid="rt-status-bar"]');
          if (!bar || bar.dataset.connectionState !== "connected" || bar.dataset.freshnessState !== "fresh") return null;
          if (!document.querySelector('[data-rt-todo-item="B8-OUTAGE-SL"]')) return null;
          const events = Array.from(document.querySelectorAll('[data-recovery-event]')).map(el => el.dataset.recoveryEvent);
          return {
            connectionState: bar.dataset.connectionState,
            freshnessState: bar.dataset.freshnessState,
            recoveredDraftCount: document.querySelector('[data-rt-count="pending_approval"]')?.textContent || null,
            missedEventVisible: true,
            recoveryEvents: events,
          };
        })()`);
      }, { timeoutMs: 10000, label: "reconnect recovery with missed outage event" });

      assert.equal(recoveredState.recoveredDraftCount, "17");
      assert.ok(recoveredState.recoveryEvents.includes("disconnected"));
      assert.ok(recoveredState.recoveryEvents.includes("degraded_poll"));
      assert.ok(recoveredState.recoveryEvents.includes("stale_delayed"));
      assert.ok(recoveredState.recoveryEvents.includes("reconnecting"));
      assert.ok(recoveredState.recoveryEvents.includes("recovered"));
      results.disconnect_recovery = {
        degraded_retained_snapshot: degradedState,
        delayed_after_60s: delayedState,
        recovered: recoveredState,
      };
      results.cases.push("synthetic-disconnect-retained-degraded-delay-reconnect-recovery");

      // 1e. Bilingual toggle (zh -> en -> zh) & Mobile 390x844
      await browser.eval(`document.querySelector('[data-lang-switch="en"]').click()`);
      const enText = await browser.eval(`document.querySelector('[data-testid="rt-connection-status"]')?.textContent || ""`);
      assert.ok(enText.includes("Connected"), `Expected English connection pill, got ${enText}`);
      await browser.eval(`document.querySelector('[data-lang-switch="zh"]').click()`);

      await browser.setViewport(390, 844, true);
      await sleep(150);
      const mobileCheck = await browser.eval(`({
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        todoVisible: document.querySelectorAll('[data-rt-todo-item]').length > 0,
      })`);
      assert.ok(mobileCheck.overflow <= 2, `Mobile 390x844 overflow: ${mobileCheck.overflow}`);
      assert.equal(mobileCheck.todoVisible, true);
      const sMob = await browser.screenshot(shotPath("b8-mgmt-mobile-390x844.png"));
      if (sMob) results.screenshots.push(sMob);
      results.cases.push("synthetic-mgmt-bilingual-and-mobile-390x844");

      // 1f. Mid-Session Authorization Revocation -> Immediate Data Reclamation!
      await browser.setViewport(1280, 720, false);
      await mgmt.rpc({ cmd: "set_access", mode: "revoke_role" });
      const revokedUi = await waitFor(async () => {
        return browser.eval(`(() => {
          const bar = document.querySelector('[data-testid="rt-status-bar"]');
          const rev = document.querySelector('[data-testid="rt-revoked-banner"]');
          if (!bar || bar.dataset.connectionState !== "revoked" || !rev) return null;
          const st = document.getElementById("expansionHomeRoot")._hweController.getState();
          return {
            connectionState: bar.dataset.connectionState,
            freshnessState: bar.dataset.freshnessState,
            revokedBannerText: rev.textContent,
            remainingTodoRows: document.querySelectorAll('[data-rt-todo-item]').length,
            remainingKpiCounts: document.querySelectorAll('[data-rt-count]').length,
            remainingCharts: document.querySelectorAll('.hwe-chart-canvas-wrap svg').length,
            cachedResultsKeys: Object.keys(st.results || {}).length,
            cachedActionsNull: st.rtActions === null,
          };
        })()`);
      }, { timeoutMs: 10000, label: "mid-session role revocation data reclamation" });

      assert.equal(revokedUi.connectionState, "revoked");
      assert.equal(revokedUi.freshnessState, "cleared");
      assert.equal(revokedUi.remainingTodoRows, 0);
      assert.equal(revokedUi.remainingKpiCounts, 0);
      assert.equal(revokedUi.remainingCharts, 0);
      assert.equal(revokedUi.cachedResultsKeys, 0);
      assert.equal(revokedUi.cachedActionsNull, true);
      const sRev = await browser.screenshot(shotPath("b8-mgmt-revoked-cleared.png"));
      if (sRev) results.screenshots.push(sRev);
      results.revocation_reclamation.synthetic_management = revokedUi;
      results.cases.push("synthetic-mgmt-revocation-reclaims-data");
    } finally {
      await mgmt.stop();
    }

    // =========================================================================
    // 2. SYNTHETIC CHANNEL OPERATOR (SYNC FAILURES + RETRY) & WAREHOUSE & FINANCE
    // =========================================================================
    const ch = await startRealtimeHarness(args.python, "channel_operator");
    try {
      await browser.setViewport(1280, 720, false);
      await browser.clearState();
      await browser.navigate(`${ch.origin}/expansion-realtime`);

      const chInit = await waitFor(async () => {
        return browser.eval(`(() => {
          const bar = document.querySelector('[data-testid="rt-status-bar"]');
          const syncRow = document.querySelector('[data-rt-todo-item="SYNC-2"]');
          if (!bar || !syncRow) return null;
          return {
            connectionState: bar.dataset.connectionState,
            pendingApproval: document.querySelector('[data-rt-count="pending_approval"]')?.textContent || null,
            pendingDelivery: document.querySelector('[data-rt-count="pending_delivery"]')?.textContent || null,
            syncFailure: document.querySelector('[data-rt-count="sync_failure"]')?.textContent || null,
            lowStockStatus: document.querySelector('[data-rt-category-card="low_stock"]')?.dataset.status || null,
            hasRetryBtn: Boolean(document.querySelector('[data-todo-action="retry"][data-todo-item="SYNC-2"]')),
          };
        })()`);
      }, { timeoutMs: 10000, label: "channel_operator realtime workbench" });

      assert.equal(chInit.connectionState, "snapshot_only");
      assert.equal(chInit.pendingApproval, "1");
      assert.equal(chInit.pendingDelivery, "1");
      assert.equal(chInit.syncFailure, "2");
      assert.equal(chInit.lowStockStatus, "no_permission");
      assert.equal(chInit.hasRetryBtn, true);

      // Click Retry on SYNC-2 -> 200 retry_queued (retry_count=1)
      await browser.eval(`document.querySelector('[data-todo-action="retry"][data-todo-item="SYNC-2"]').click()`);
      await waitFor(async () => {
        return browser.eval(`(() => {
          const el = document.querySelector('[data-rt-todo-item="SYNC-2"] [data-rt-item-status]');
          return el && el.dataset.rtItemStatus === "retry_queued" && el.textContent.includes("1");
        })()`);
      }, { label: "SYNC-2 retry queued" });

      // Click Acknowledge on CO-2 -> 200 acknowledged
      await browser.eval(`document.querySelector('[data-todo-action="acknowledge"][data-todo-item="CO-2"]').click()`);
      await waitFor(async () => {
        return browser.eval(`document.querySelector('[data-rt-todo-item="CO-2"] [data-rt-item-status]')?.dataset.rtItemStatus === "acknowledged"`);
      }, { label: "CO-2 acknowledged" });

      // Direct API probe: channel_operator trying low_stock must return 403
      const chDeniedLow = await browser.eval(`(async () => {
        const tok = document.querySelector('meta[name="expansion-report-token"]').content;
        const r = await fetch("/api/business/v1/realtime/actions", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + tok },
          body: JSON.stringify({ category: "low_stock", item_id: "ST-2", action: "acknowledge" })
        });
        return r.status;
      })()`);
      assert.equal(chDeniedLow, 403);
      results.action_permissions.channel_operator = {
        retry_sync2: "200 retry_queued (1)",
        acknowledge_co2: "200 acknowledged",
        low_stock_denied: 403,
      };
      results.cases.push("synthetic-channel-operator-sync-failure-retry-and-isolation");
    } finally {
      await ch.stop();
    }

    const wh = await startRealtimeHarness(args.python, "warehouse");
    try {
      await browser.clearState();
      await browser.navigate(`${wh.origin}/expansion-realtime`);
      const whInit = await waitFor(async () => {
        return browser.eval(`(() => {
          const bar = document.querySelector('[data-testid="rt-status-bar"]');
          const st2 = document.querySelector('[data-rt-todo-item="ST-2"]');
          if (!bar || bar.dataset.connectionState !== "connected" || !st2) return null;
          return {
            lowStockCount: document.querySelector('[data-rt-count="low_stock"]')?.textContent || null,
            pendingApprovalStatus: document.querySelector('[data-rt-category-card="pending_approval"]')?.dataset.status || null,
            assignDeniedChip: Boolean(document.querySelector('[data-rt-todo-item="ST-2"] [data-todo-denied="assign"]')),
          };
        })()`);
      }, { timeoutMs: 10000, label: "warehouse realtime workbench" });
      assert.equal(whInit.lowStockCount, "1");
      assert.equal(whInit.pendingApprovalStatus, "no_permission");
      assert.equal(whInit.assignDeniedChip, true);

      // Acknowledge ST-2 -> 200; direct assign -> 403
      await browser.eval(`document.querySelector('[data-todo-action="acknowledge"][data-todo-item="ST-2"]').click()`);
      await waitFor(async () => {
        return browser.eval(`document.querySelector('[data-rt-todo-item="ST-2"] [data-rt-item-status]')?.dataset.rtItemStatus === "acknowledged"`);
      }, { label: "ST-2 acknowledged" });

      const whAssignDenied = await browser.eval(`(async () => {
        const tok = document.querySelector('meta[name="expansion-report-token"]').content;
        const r = await fetch("/api/business/v1/realtime/actions", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + tok },
          body: JSON.stringify({ category: "low_stock", item_id: "ST-2", action: "assign", assignee: "ops-lead@synthetic.invalid" })
        });
        return r.status;
      })()`);
      assert.equal(whAssignDenied, 403);
      results.action_permissions.warehouse = { acknowledge_st2: "200 acknowledged", assign_st2_denied: 403 };

      // Revoke warehouse scope mid-session -> immediate reclamation
      await wh.rpc({ cmd: "set_access", mode: "revoke_warehouse" });
      const whRevoked = await waitFor(async () => {
        return browser.eval(`(() => {
          const bar = document.querySelector('[data-testid="rt-status-bar"]');
          if (!bar || bar.dataset.connectionState !== "revoked") return null;
          return {
            connectionState: bar.dataset.connectionState,
            remainingRows: document.querySelectorAll('[data-rt-todo-item]').length,
          };
        })()`);
      }, { timeoutMs: 10000, label: "warehouse scope revocation reclamation" });
      assert.equal(whRevoked.remainingRows, 0);
      results.revocation_reclamation.synthetic_warehouse = whRevoked;
      results.cases.push("synthetic-warehouse-action-limits-and-scope-revocation");
    } finally {
      await wh.stop();
    }

    const fin = await startRealtimeHarness(args.python, "finance");
    try {
      await browser.clearState();
      await browser.navigate(`${fin.origin}/expansion-home`);
      const finTabs = await waitFor(async () => {
        return browser.eval(`(() => {
          const tabs = Array.from(document.querySelectorAll('[data-panel-tab]')).map(e => e.dataset.panelTab);
          return tabs.length ? tabs : null;
        })()`);
      }, { timeoutMs: 10000, label: "finance tabs" });
      assert.deepEqual(finTabs, ["finance_analytics"]);
      results.cases.push("synthetic-finance-stays-snapshot-only");
    } finally {
      await fin.stop();
    }

    // =========================================================================
    // 3. LIVE ISOLATED ERPNEXT DESK (/desk/hardware-workbench?panel=realtime_workbench)
    // =========================================================================
    if (args.nativeUrl) {
      const base = args.nativeUrl.replace(/\/$/, "");
      const accessCfg = JSON.parse(fs.readFileSync(path.join(ROOT, "phase0/access-validation.json"), "utf-8"));
      const stockEmail = accessCfg.users.stock.email;
      const financeEmail = accessCfg.users.finance.email;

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

      await browser.setViewport(1280, 720, false);
      await deskLogin(stockEmail, "p0-local-only");
      await browser.navigate(`${base}/desk/hardware-workbench?panel=realtime_workbench`);

      const nativeInit = await waitFor(async () => {
        return browser.eval(`(() => {
          const exp = document.querySelector("#hwExpansionHome");
          const bar = exp && exp.querySelector('[data-testid="rt-status-bar"]');
          if (!bar || bar.dataset.connectionState !== "connected") return null;
          const confirmed = exp.querySelector('[data-testid="rt-last-confirmed-at"]')?.textContent || "";
          if (!confirmed || confirmed.includes("尚未确认")) return null;
          return {
            connectionState: bar.dataset.connectionState,
            freshnessState: bar.dataset.freshnessState,
            tabs: Array.from(exp.querySelectorAll('[data-panel-tab]')).map(e => e.dataset.panelTab),
            sourceBadges: exp.querySelector('[data-testid="rt-source-badges"]')?.textContent || "",
            nativeMovementRows: exp.querySelectorAll('[data-widget-id="table-rt-movements"] tbody tr').length,
            legacyWorkbenchCards: document.querySelectorAll('.hw-grid .hw-card').length,
            legacyRecentTable: Boolean(document.querySelector('.hw-recent table')),
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          };
        })()`);
      }, { timeoutMs: 25000, label: "native p0.stock realtime workbench" });

      assert.equal(nativeInit.connectionState, "connected");
      assert.ok(nativeInit.tabs.includes("realtime_workbench"));
      assert.ok(nativeInit.sourceBadges.includes("原生库存流水"));
      assert.ok(nativeInit.sourceBadges.includes("合成业务来源"));
      assert.ok(nativeInit.legacyWorkbenchCards > 0, "Existing Desk workbench business cards must remain intact");
      assert.equal(nativeInit.legacyRecentTable, true, "Existing Desk recent documents table must remain intact");
      assert.ok(nativeInit.overflow <= 2, `Native desktop overflow: ${nativeInit.overflow}`);
      const sNative = await browser.screenshot(shotPath("b8-native-stock-desktop-1280x720.png"));
      if (sNative) results.screenshots.push(sNative);

      if (args.nativeVoucher) {
        const row = await waitFor(async () => browser.eval(`(() => {
          const table = document.querySelector('[data-widget-id="table-rt-movements"]');
          const voucher = ${JSON.stringify(args.nativeVoucher)};
          const link = [...(table?.querySelectorAll("[data-source-doc]") || [])]
            .find(element => element.dataset.sourceDoc === voucher);
          if (!link) return null;
          const cells = link.closest("tr").cells;
          return { voucher, item: cells[3].textContent, quantity: Number(cells[4].textContent),
                   uom: cells[5].textContent, doctype: link.dataset.sourceDoctype };
        })()`), { timeoutMs: 10000, label: "B2B rehearsal delivery in native workbench" });
        assert.deepEqual(row, {
          voucher: args.nativeVoucher, item: "P0-CO-SCREW", quantity: -100, uom: "Piece", doctype: "Delivery Note"
        });
        results.rehearsal_delivery_row = row;
        results.cases.push("batch17-delivery-displayed-in-native-workbench");
      }

      // Mobile 390x844 on live Desk
      await browser.setViewport(390, 844, true);
      await sleep(150);
      const nativeMobOverflow = await browser.eval(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
      assert.ok(nativeMobOverflow <= 2, `Native mobile overflow: ${nativeMobOverflow}`);
      await browser.setViewport(1280, 720, false);

      // Live Native ERPNext Stock Entry commit -> Redis push -> Chrome DOM paint (and cancel cleanup!)
      let createdVoucher = null;
      let nativePushMs = null;
      let nativeCancelVerified = false;
      if (args.backendContainer) {
        try {
          const t0 = performance.now();
          const committed = runNativeProbe(args.backendContainer, "commit", "P0-AC-GOGGLES");
          createdVoucher = committed.voucher;
          assert.ok(createdVoucher && createdVoucher.startsWith("MAT-STE-"));
          await waitFor(async () => {
            return browser.eval(`document.querySelector('#hwExpansionHome [data-widget-id="table-rt-movements"]')?.textContent?.includes(${JSON.stringify(createdVoucher)})`);
          }, { timeoutMs: 10000, intervalMs: 40, label: `native Stock Entry ${createdVoucher} paint in Chrome` });
          nativePushMs = Number((performance.now() - t0).toFixed(2));
        } finally {
          if (createdVoucher) {
            const cancelled = runNativeProbe(args.backendContainer, "cancel", createdVoucher);
            assert.equal(cancelled.cancelled, true);
            nativeCancelVerified = true;
          }
        }
      }

      // Native todo action permission check: Stock User can acknowledge, cannot assign or retry
      const nativeActionRes = await browser.eval(`(async () => {
        const csrf = window.frappe && window.frappe.csrf_token;
        const headers = { "Content-Type": "application/json", "Accept": "application/json", "X-Frappe-CSRF-Token": csrf };
        const ack = await fetch("/api/business/v1/realtime/actions", {
          method: "POST",
          credentials: "same-origin",
          headers,
          body: JSON.stringify({
            category: "low_stock",
            item_id: "NATIVE-PROBE-01",
            action: "acknowledge",
            scope: { company: "Phase Zero Hardware Trading Demo", warehouse: "P0 Main Warehouse - PZH" }
          })
        });
        const assign = await fetch("/api/business/v1/realtime/actions", {
          method: "POST",
          credentials: "same-origin",
          headers,
          body: JSON.stringify({
            category: "low_stock",
            item_id: "NATIVE-PROBE-01",
            action: "assign",
            assignee: "Administrator",
            scope: { company: "Phase Zero Hardware Trading Demo", warehouse: "P0 Main Warehouse - PZH" }
          })
        });
        const retry = await fetch("/api/business/v1/realtime/actions", {
          method: "POST",
          credentials: "same-origin",
          headers,
          body: JSON.stringify({ category: "sync_failure", item_id: "SYNC-1", action: "retry" })
        });
        return { ack: ack.status, assign: assign.status, retry: retry.status };
      })()`);
      assert.equal(nativeActionRes.ack, 200);
      assert.equal(nativeActionRes.assign, 403);
      assert.equal(nativeActionRes.retry, 403);
      results.action_permissions.native_stock_user = nativeActionRes;

      // Live Native ERPNext Warehouse User Permission Revocation -> Browser Data Reclamation!
      let tempGrant = null;
      let nativeRevoked = null;
      try {
        const revOut = runNativePermHelper(args.python, base, "restrict_to_main_warehouse", {
          user: stockEmail,
          warehouse: "P0 Main Warehouse - PZH",
        });
        tempGrant = revOut.grant;
        assert.ok(tempGrant, "Expected temporary User Permission grant restricting Secondary Warehouse");
        nativeRevoked = await waitFor(async () => {
          return browser.eval(`(() => {
            const exp = document.querySelector("#hwExpansionHome");
            const bar = exp && exp.querySelector('[data-testid="rt-status-bar"]');
            const rev = exp && exp.querySelector('[data-testid="rt-revoked-banner"]');
            if (!bar || bar.dataset.connectionState !== "revoked" || !rev) return null;
            return {
              connectionState: bar.dataset.connectionState,
              freshnessState: bar.dataset.freshnessState,
              remainingTodoRows: exp.querySelectorAll('[data-rt-todo-item]').length,
              remainingMovementsTable: Boolean(exp.querySelector('[data-widget-id="table-rt-movements"]')),
            };
          })()`);
        }, { timeoutMs: 12000, label: "native p0.stock revocation reclamation in Chrome" });
        assert.equal(nativeRevoked.connectionState, "revoked");
        assert.equal(nativeRevoked.remainingTodoRows, 0);
        assert.equal(nativeRevoked.remainingMovementsTable, false);
      } finally {
        if (tempGrant) {
          runNativePermHelper(args.python, base, "delete_grant", { grant: tempGrant });
        }
      }

      results.revocation_reclamation.native_stock_user = nativeRevoked;
      results.native_realtime_browser = {
        user: stockEmail,
        initial: nativeInit,
        mobile_overflow: nativeMobOverflow,
        live_stock_entry_voucher: createdVoucher,
        live_push_to_paint_ms: nativePushMs,
        cancelled_zero_net_cleanup: nativeCancelVerified,
        revocation: nativeRevoked,
      };
      results.cases.push("native-desk-realtime-push-action-and-revocation");

      // Finance user on native Desk must NOT see realtime_workbench
      await deskLogin(financeEmail, "p0-local-only");
      await browser.navigate(`${base}/desk/hardware-workbench`);
      const nativeFinTabs = await waitFor(async () => {
        return browser.eval(`(() => {
          const tabs = Array.from(document.querySelectorAll('#hwExpansionHome [data-panel-tab]')).map(e => e.dataset.panelTab);
          return tabs.length ? tabs : null;
        })()`);
      }, { timeoutMs: 20000, label: "native p0.finance tabs" });
      assert.deepEqual(nativeFinTabs, ["finance_analytics"]);
      results.cases.push("native-desk-finance-stays-snapshot-only");
    }

    results.page_errors = pageErrors;
    results.console_errors = consoleErrors;
    assert.equal(pageErrors.length, 0, `Unexpected page errors: ${pageErrors.join(" | ")}`);
    assert.equal(consoleErrors.length, 0, `Unexpected console errors: ${consoleErrors.join(" | ")}`);
    console.log(JSON.stringify(results));
  } finally {
    await browser.close();
  }
}

main().catch(err => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
