/* Offline unit tests for Batch 15 Synthetic B2B Ordering Portal & client extensions. */
const assert = require("node:assert/strict");
const { describe, it } = require("node:test");
const path = require("node:path");

const EXP_DIR = path.resolve(__dirname, "../apps/erpnext_zh/erpnext_zh/public/expansion");
const i18n = require(path.join(EXP_DIR, "i18n.js"));
const commerceClient = require(path.join(EXP_DIR, "commerce_client.js"));
const portal = require(path.join(EXP_DIR, "b2b_portal.js"));

describe("b2b_portal exact decimal arithmetic", () => {
  it("multiplies and adds decimal strings without floating-point drift", () => {
    assert.equal(portal.multiplyDecimalByInt("21.125", "2"), "42.25");
    assert.equal(portal.multiplyDecimalByInt("29.375", "3"), "88.125");
    assert.equal(portal.multiplyDecimalByInt("32.5", "2"), "65");
    assert.equal(portal.multiplyDecimalByInt("0.1", "3"), "0.3");
    assert.equal(portal.addDecimals(["42.25", "88.125", "0.625"]), "131");
    assert.equal(portal.addDecimals(["0.1", "0.2"]), "0.3");
    assert.equal(portal.formatDisplayMoney("21.125", "CNY"), "21.125 CNY");
    assert.equal(portal.formatDisplayMoney("65", "CNY"), "65.00 CNY");
  });

  it("rejects non-integer quantities and invalid decimals", () => {
    assert.throws(() => portal.multiplyDecimalByInt("21.125", "1.5"));
    assert.throws(() => portal.multiplyDecimalByInt("21.125", "0"));
    assert.throws(() => portal.parseDecimal("-5"));
  });
});

describe("b2b_portal packaging, MOQ, availability & shipping validation", () => {
  it("enforces positive integer pack counts and minimum order quantity", () => {
    assert.deepEqual(portal.validatePackQuantity("1.5", "2"), { valid: false, code: "invalid_integer", quantity: null });
    assert.deepEqual(portal.validatePackQuantity("0", "2"), { valid: false, code: "invalid_integer", quantity: null });
    assert.deepEqual(portal.validatePackQuantity("-3", "2"), { valid: false, code: "invalid_integer", quantity: null });
    assert.deepEqual(portal.validatePackQuantity("1", "2"), { valid: false, code: "below_minimum", quantity: "1", minimum: "2" });
    assert.deepEqual(portal.validatePackQuantity("2", "2"), { valid: true, code: "ok", quantity: "2", minimum: "2" });
  });

  it("classifies ready, out-of-stock pending review, unknown pending review, and unavailable SKUs", () => {
    const baseItem = {
      sku: "SYN-SCREW-BOX",
      sales_uom: "Box",
      stock_uom: "Piece",
      units_per_pack: "50",
      minimum_quantity: "2",
      price: { unit_price: "21.125", currency: "CNY", source: "party_price", uom: "Box" },
      availability: { status: "available", max_quantity: "11" },
    };

    const ready = portal.classifyAvailability(baseItem, "2");
    assert.equal(ready.tier, "ready");
    assert.equal(ready.canSubmit, true);
    assert.equal(ready.willPendingReview, false);

    const overMax = portal.classifyAvailability(baseItem, "12");
    assert.equal(overMax.tier, "backorder_pending");
    assert.equal(overMax.canSubmit, true);
    assert.equal(overMax.willPendingReview, true);
    assert.equal(overMax.reason, "out_of_stock");

    const unknownStock = portal.classifyAvailability(
      { ...baseItem, availability: { status: "unknown", max_quantity: null } },
      "2"
    );
    assert.equal(unknownStock.tier, "backorder_pending");
    assert.equal(unknownStock.willPendingReview, true);
    assert.equal(unknownStock.reason, "unknown");

    const belowMin = portal.classifyAvailability(baseItem, "1");
    assert.equal(belowMin.canAdd, false);
    assert.equal(belowMin.canSubmit, false);

    const withdrawn = portal.classifyAvailability(
      { ...baseItem, price: null, availability: { status: "not_for_sale", max_quantity: null } },
      "2"
    );
    assert.equal(withdrawn.tier, "unavailable");
    assert.equal(withdrawn.canAdd, false);
  });

  it("validates shipping address structure matching Batch 11 intake contract", () => {
    const bad = portal.validateShippingAddress({
      recipient: "   ",
      country_code: "CHN",
      city: "",
      address_line: "ok\u0007bad",
    });
    assert.equal(bad.valid, false);
    assert.deepEqual(Object.keys(bad.errors).sort(), ["address_line", "city", "country_code", "recipient"]);

    const ok = portal.validateShippingAddress({
      recipient: " 合成收货人 ",
      country_code: "cn",
      city: " 合成城市 ",
      address_line: " 合成一街 15 号 ",
    });
    assert.equal(ok.valid, true);
    assert.deepEqual(ok.normalized, {
      recipient: "合成收货人",
      country_code: "CN",
      city: "合成城市",
      address_line: "合成一街 15 号",
    });
  });

  it("builds contract-compliant order payload without internal customer/warehouse fields", () => {
    const payload = portal.buildOrderPayload({
      externalOrderNo: "B2B-20261202-TEST01",
      sourceReference: "PORTAL-20261202-TEST01",
      sourceUpdatedAt: "2026-12-01T22:00:00.000Z",
      shippingAddress: {
        recipient: "合成收货人",
        country_code: "CN",
        city: "合成城市",
        address_line: "合成路 15 号",
      },
      cartItems: [{
        sku: "SYN-SCREW-BOX",
        quantity: "2",
        item: {
          sku: "SYN-SCREW-BOX",
          sales_uom: "Box",
          units_per_pack: "50",
          minimum_quantity: "2",
          price: { unit_price: "21.125", currency: "CNY" },
        },
      }],
    });
    assert.deepEqual(Object.keys(payload).sort(), [
      "currency", "external_order_no", "lines", "shipping_address",
      "source_reference", "source_revision", "source_updated_at", "total_amount", "version",
    ]);
    assert.equal(payload.version, 1);
    assert.equal(payload.source_revision, 1);
    assert.equal(payload.currency, "CNY");
    assert.equal(payload.total_amount, "42.25");
    assert.equal(payload.lines[0].line_amount, "42.25");
    assert.equal("customer_id" in payload, false);
    assert.equal("warehouse_id" in payload, false);
  });
});

describe("commerce_client customer B2B endpoints & bilingual chrome", () => {
  it("calls order-session, catalog, catalog/{sku}, and POST orders with CSRF + Idempotency-Key", async () => {
    const calls = [];
    const responses = [
      { status: 200, body: { data: { csrf_token: "b2b-csrf-99" } } },
      { status: 200, body: { data: { enabled: true, items: [{ sku: "SYN-SCREW-BOX" }], next_after: null } } },
      { status: 200, body: { data: { sku: "SYN-SCREW-BOX", orderable: false, reason: "out_of_stock" } } },
      { status: 200, body: { data: { order_id: "ord-1", source_revision: 1, initial_state: "pending_review", issues: [{ code: "out_of_stock", line_number: 1 }] } } },
      { status: 404, body: { error: { code: "CATALOG_NOT_FOUND", message: "无权限" } } },
    ];
    let idx = 0;
    let csrf = "";
    const client = commerceClient.createCommerceClient({
      prefix: "/api/business/v1/commerce",
      getCsrfToken: () => csrf,
      fetch: async (url, init) => {
        calls.push({ url, init });
        const next = responses[idx++];
        return { status: next.status, json: async () => next.body };
      },
    });

    const s = await client.getOrderSession("synthetic-b2b");
    assert.equal(s.ok, true);
    csrf = s.data.csrf_token;
    assert.equal(calls[0].url, "/api/business/v1/commerce/channels/synthetic-b2b/order-session");

    const cat = await client.getCatalog("synthetic-b2b", { limit: 25 });
    assert.equal(cat.ok, true);
    assert.equal(calls[1].url, "/api/business/v1/commerce/channels/synthetic-b2b/catalog?limit=25");

    const item = await client.getCatalogItem("synthetic-b2b", "SYN-SCREW-BOX", { quantity: "12" });
    assert.equal(item.ok, true);
    assert.equal(calls[2].url, "/api/business/v1/commerce/channels/synthetic-b2b/catalog/SYN-SCREW-BOX?quantity=12");

    const sub = await client.submitOrder("synthetic-b2b", { version: 1 }, "idem-b15-1");
    assert.equal(sub.ok, true);
    assert.equal(calls[3].url, "/api/business/v1/commerce/channels/synthetic-b2b/orders");
    assert.equal(calls[3].init.headers["X-Frappe-CSRF-Token"], "b2b-csrf-99");
    assert.equal(calls[3].init.headers["Idempotency-Key"], "idem-b15-1");

    const revoked = await client.getCatalog("synthetic-b2b", { limit: 25 });
    assert.equal(portal.isAuthRevokedError(revoked), true);
  });

  it("registers zh default and en toggle strings into hardware_expansion_i18n", () => {
    assert.equal(i18n.t("zh", "b2b.title"), "合成 B2B 客户下单入口");
    assert.equal(i18n.t("en", "b2b.title"), "Synthetic B2B Ordering Portal");
    assert.equal(i18n.t("zh", "b2b.receipt.resend_btn"), "重发当前请求（验证幂等去重）");
    assert.equal(i18n.t("en", "b2b.receipt.resend_btn"), "Resend Same Request (Verify Idempotency)");
  });
});
