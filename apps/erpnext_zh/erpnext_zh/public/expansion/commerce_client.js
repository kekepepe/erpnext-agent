/* Same-origin client for /api/business/v1/commerce/* (Batch 14).
 * Uses ERPNext native session cookies, X-Frappe-CSRF-Token, and Idempotency-Key for writes.
 */
(function (root) {
  "use strict";

  let keyCounter = 0;

  function makeIdempotencyKey(prefix) {
    keyCounter += 1;
    const rand = Math.random().toString(36).slice(2, 10);
    const ts = Date.now().toString(36);
    return String(prefix || "com").replace(/[^A-Za-z0-9._-]/g, "-") + "-" + ts + "-" + keyCounter + "-" + rand;
  }

  function formatShanghaiTime(iso) {
    if (!iso) return "—";
    try {
      const dt = new Date(iso);
      if (Number.isNaN(dt.getTime())) return String(iso);
      return new Intl.DateTimeFormat("zh-CN", {
        timeZone: "Asia/Shanghai",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false
      }).format(dt);
    } catch (_) {
      return String(iso);
    }
  }

  function buildQuery(params) {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params || {})) {
      if (v !== undefined && v !== null && String(v).trim() !== "") {
        qs.set(k, String(v).trim());
      }
    }
    const text = qs.toString();
    return text ? "?" + text : "";
  }

  function createCommerceClient(options) {
    const opts = options || {};
    const prefix = (opts.prefix || "/api/business/v1/commerce").replace(/\/+$/, "");
    const fetchFn = opts.fetch || (typeof fetch === "function" ? fetch.bind(root) : null);

    function headers(isWrite, idempotencyKey) {
      const h = { "Accept": "application/json" };
      if (isWrite) {
        h["Content-Type"] = "application/json";
        const csrf = typeof opts.getCsrfToken === "function"
          ? opts.getCsrfToken()
          : (opts.csrfToken || (root.frappe && root.frappe.csrf_token) || "");
        if (csrf) h["X-Frappe-CSRF-Token"] = csrf;
        if (idempotencyKey) h["Idempotency-Key"] = idempotencyKey;
      }
      return h;
    }

    async function request(method, path, { body, idempotencyKey } = {}) {
      if (!fetchFn) {
        return { ok: false, httpStatus: 0, code: "NO_FETCH", message: "Fetch unavailable", data: null };
      }
      const isWrite = method === "POST" || method === "PUT";
      let response;
      try {
        response = await fetchFn(prefix + path, {
          method,
          credentials: "same-origin",
          cache: "no-store",
          headers: headers(isWrite, idempotencyKey),
          body: isWrite ? JSON.stringify(body || {}) : undefined
        });
      } catch (err) {
        return {
          ok: false,
          httpStatus: 0,
          code: "NETWORK_ERROR",
          message: String(err && err.message ? err.message : err),
          data: null
        };
      }

      let parsed = null;
      try {
        parsed = await response.json();
      } catch (_) {
        parsed = null;
      }

      if (response.status >= 200 && response.status < 300 && parsed && Object.prototype.hasOwnProperty.call(parsed, "data")) {
        return { ok: true, httpStatus: response.status, code: null, message: "", data: parsed.data };
      }

      const errObj = (parsed && parsed.error) || {};
      const code = errObj.code || (parsed && parsed.exc_type) || ("HTTP_" + response.status);
      const message = errObj.message || (parsed && parsed.message) || ("HTTP " + response.status);
      return {
        ok: false,
        httpStatus: response.status,
        code,
        message,
        issues: Array.isArray(errObj.issues) ? errObj.issues : [],
        data: null
      };
    }

    return {
      prefix,
      makeIdempotencyKey,
      getContext: () => request("GET", "/context"),
      getChannels: () => request("GET", "/channels"),
      setChannelPublication: (channelId, enabled, key) => request(
        "POST",
        "/channels/" + encodeURIComponent(channelId) + "/publication",
        { body: { enabled: Boolean(enabled) }, idempotencyKey: key || makeIdempotencyKey("pub") }
      ),
      getMappings: (channelId, params) => request(
        "GET",
        "/channels/" + encodeURIComponent(channelId) + "/mappings" + buildQuery(params)
      ),
      saveMapping: (channelId, sku, payload, key) => request(
        "POST",
        "/channels/" + encodeURIComponent(channelId) + "/mappings/" + encodeURIComponent(sku),
        { body: payload, idempotencyKey: key || makeIdempotencyKey("map") }
      ),
      getOrders: params => request("GET", "/orders" + buildQuery(params)),
      getOrder: orderId => request("GET", "/orders/" + encodeURIComponent(orderId)),
      reviewOrder: (orderId, payload, key) => request(
        "POST",
        "/orders/" + encodeURIComponent(orderId) + "/review",
        { body: payload, idempotencyKey: key || makeIdempotencyKey("rev") }
      ),
      createSalesDraft: (orderId, payload, key) => request(
        "POST",
        "/orders/" + encodeURIComponent(orderId) + "/sales-draft",
        { body: payload, idempotencyKey: key || makeIdempotencyKey("draft") }
      ),
      getFulfillment: orderId => request("GET", "/orders/" + encodeURIComponent(orderId) + "/fulfillment"),
      refreshFulfillment: (orderId, payload, key) => request(
        "POST",
        "/orders/" + encodeURIComponent(orderId) + "/fulfillment",
        { body: payload, idempotencyKey: key || makeIdempotencyKey("ful") }
      ),
      reviewAftersales: (orderId, payload, key) => request(
        "POST",
        "/orders/" + encodeURIComponent(orderId) + "/aftersales",
        { body: payload, idempotencyKey: key || makeIdempotencyKey("as") }
      ),
      getReconciliation: params => request("GET", "/reconciliation" + buildQuery(params)),
      getExceptions: () => request("GET", "/exceptions"),
      retryException: (payload, key) => request(
        "POST",
        "/exceptions/retry",
        { body: payload, idempotencyKey: key || makeIdempotencyKey("retry") }
      ),
      getAudit: params => request("GET", "/audit" + buildQuery(params)),
      getOrderSession: channelId => request(
        "GET",
        "/channels/" + encodeURIComponent(channelId) + "/order-session"
      ),
      getCatalog: (channelId, params) => request(
        "GET",
        "/channels/" + encodeURIComponent(channelId) + "/catalog" + buildQuery(params)
      ),
      getCatalogItem: (channelId, sku, params) => request(
        "GET",
        "/channels/" + encodeURIComponent(channelId) + "/catalog/" + encodeURIComponent(sku) + buildQuery(params)
      ),
      submitOrder: (channelId, payload, key) => request(
        "POST",
        "/channels/" + encodeURIComponent(channelId) + "/orders",
        { body: payload, idempotencyKey: key || makeIdempotencyKey("b2b") }
      )
    };
  }

  const api = { createCommerceClient, makeIdempotencyKey, formatShanghaiTime, buildQuery };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_commerce_client = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
