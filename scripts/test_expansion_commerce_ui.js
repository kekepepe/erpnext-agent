/* Offline unit tests for Batch 14 internal Commerce Management client & UI helpers. */
const assert = require("node:assert/strict");
const { describe, it } = require("node:test");
const path = require("node:path");

const EXP_DIR = path.resolve(__dirname, "../apps/erpnext_zh/erpnext_zh/public/expansion");
const i18n = require(path.join(EXP_DIR, "i18n.js"));
const commerceClient = require(path.join(EXP_DIR, "commerce_client.js"));
const commerceAdmin = require(path.join(EXP_DIR, "commerce_admin.js"));

describe("commerce_client", () => {
  it("builds clean query strings and formats Asia/Shanghai timestamps", () => {
    assert.equal(commerceClient.buildQuery({ channel_id: "synthetic-b2b", order_state: "", search: " DEMO " }),
      "?channel_id=synthetic-b2b&search=DEMO");
    assert.equal(commerceClient.buildQuery({}), "");
    const formatted = commerceClient.formatShanghaiTime("2026-12-01T12:00:00.000+00:00");
    assert.match(formatted, /2026.*12.*01.*20:00:00/);
  });

  it("sends CSRF + Idempotency-Key on writes and normalizes 200/403/409/network errors", async () => {
    const calls = [];
    const responses = [
      { status: 200, body: { data: { order_id: "o1", version: 2 } } },
      { status: 403, body: { error: { code: "COMMERCE_FORBIDDEN", message: "无权限" } } },
      { status: 409, body: { error: { code: "COMMERCE_VERSION_CONFLICT", message: "版本冲突" } } },
    ];
    let idx = 0;
    const client = commerceClient.createCommerceClient({
      prefix: "/api/business/v1/commerce",
      getCsrfToken: () => "csrf-tok-1",
      fetch: async (url, init) => {
        calls.push({ url, init });
        if (idx >= responses.length) throw new Error("connection reset");
        const next = responses[idx++];
        return { status: next.status, json: async () => next.body };
      },
    });

    const r1 = await client.reviewOrder("o1", { state: "confirmed", expected_version: 1 }, "key-1");
    assert.equal(r1.ok, true);
    assert.equal(calls[0].url, "/api/business/v1/commerce/orders/o1/review");
    assert.equal(calls[0].init.headers["X-Frappe-CSRF-Token"], "csrf-tok-1");
    assert.equal(calls[0].init.headers["Idempotency-Key"], "key-1");

    const r2 = await client.getExceptions();
    assert.equal(r2.ok, false);
    assert.equal(r2.httpStatus, 403);
    assert.equal(r2.code, "COMMERCE_FORBIDDEN");

    const r3 = await client.createSalesDraft("o1", { expected_version: 2 }, "draft-1");
    assert.equal(r3.ok, false);
    assert.equal(r3.httpStatus, 409);
    assert.equal(r3.code, "COMMERCE_VERSION_CONFLICT");

    const r4 = await client.getOrders({ order_state: "confirmed" });
    assert.equal(r4.ok, false);
    assert.equal(r4.code, "NETWORK_ERROR");
  });
});

describe("commerce_admin role tabs & bilingual chrome", () => {
  it("computes visible tabs strictly from server capabilities", () => {
    const staffTabs = commerceAdmin.getVisibleTabs({
      view_orders: true, view_channels: true, view_mappings: true,
      view_fulfillment: true, view_reconciliation: true, view_exceptions: true, view_audit: true,
    });
    assert.deepEqual(staffTabs.map(t => t.id), [
      "orders", "channels", "mappings", "fulfillment", "reconciliation", "exceptions", "audit",
    ]);

    const warehouseTabs = commerceAdmin.getVisibleTabs({
      view_orders: true, view_channels: false, view_mappings: false,
      view_fulfillment: true, view_reconciliation: false, view_exceptions: false, view_audit: false,
    });
    assert.deepEqual(warehouseTabs.map(t => t.id), ["orders", "fulfillment"]);

    assert.deepEqual(commerceAdmin.getVisibleTabs({}), []);
  });

  it("registers zh default and en toggle strings into hardware_expansion_i18n", () => {
    assert.equal(i18n.t("zh", "commerce.nav.title"), "电商管理");
    assert.equal(i18n.t("en", "commerce.nav.title"), "Commerce");
    assert.equal(i18n.t("zh", "commerce.orders.create_draft"), "生成原生销售草稿");
    assert.equal(i18n.t("en", "commerce.orders.create_draft"), "Create Native Sales Draft");
    assert.deepEqual(commerceAdmin.AFTERSALES_TRANSITIONS.requested, ["approved", "rejected"]);
  });
});
