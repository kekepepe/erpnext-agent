/* Same-origin client for POST /api/business/v1/reports/query (Batch 3 contract).
 * Preserves exact decimal strings and normalizes every contract status.
 */
(function (root) {
  "use strict";

  const DECIMAL_RE = /^-?\d+(?:\.\d+)?$/;

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function addExactDecimals(values) {
    let scale = 0;
    const parsed = [];
    for (const raw of values) {
      if (raw === null || raw === undefined || raw === "") continue;
      const text = String(raw).trim();
      if (!DECIMAL_RE.test(text)) return null;
      const dot = text.indexOf(".");
      const fracLen = dot >= 0 ? text.length - dot - 1 : 0;
      if (fracLen > scale) scale = fracLen;
      parsed.push(text);
    }
    if (!parsed.length) return "0";
    let total = 0n;
    for (const text of parsed) {
      const neg = text.startsWith("-");
      const unsigned = neg ? text.slice(1) : text;
      const parts = unsigned.split(".");
      const whole = parts[0];
      const frac = (parts[1] || "").padEnd(scale, "0");
      const units = BigInt(whole + frac);
      total += neg ? -units : units;
    }
    const negative = total < 0n;
    const abs = negative ? -total : total;
    const digits = abs.toString().padStart(scale + 1, "0");
    if (scale === 0) return (negative ? "-" : "") + digits;
    const wholePart = digits.slice(0, digits.length - scale);
    const fracPart = digits.slice(digits.length - scale);
    return (negative ? "-" : "") + wholePart + "." + fracPart;
  }

  function isSyntheticSource(source) {
    return typeof source === "string" && source.startsWith("synthetic:");
  }

  function isNativeSource(source) {
    return typeof source === "string" && source.startsWith("erpnext:");
  }

  function summarizeGroupedValue(value, unitKey) {
    if (value === null || value === undefined) return [];
    if (typeof value === "string") {
      return [{ unit: "", value: value }];
    }
    if (!Array.isArray(value)) return [];
    const buckets = new Map();
    for (const entry of value) {
      const dims = entry && entry.dimensions ? entry.dimensions : {};
      const unit = unitKey && dims[unitKey] ? String(dims[unitKey]) : (dims.uom || dims.currency || "");
      if (!buckets.has(unit)) buckets.set(unit, []);
      buckets.get(unit).push(entry.value);
    }
    const totals = [];
    for (const [unit, vals] of buckets.entries()) {
      totals.push({ unit, value: addExactDecimals(vals) });
    }
    return totals;
  }

  function createClient(options) {
    const opts = options || {};
    const endpoint = opts.endpoint || "/api/business/v1/reports/query";
    const fetchFn = opts.fetch || (typeof fetch === "function" ? fetch.bind(root) : null);

    function buildHeaders() {
      const headers = {
        "Content-Type": "application/json",
        "Accept": "application/json"
      };
      if (opts.bearerToken) {
        headers["Authorization"] = "Bearer " + opts.bearerToken;
      }
      const csrf = typeof opts.getCsrfToken === "function"
        ? opts.getCsrfToken()
        : (opts.csrfToken || (root.frappe && root.frappe.csrf_token) || "");
      if (csrf) {
        headers["X-Frappe-CSRF-Token"] = csrf;
      }
      return headers;
    }

    async function post(payload) {
      if (!fetchFn) {
        return {
          httpStatus: 0,
          status: "source_unavailable",
          value: null,
          rows: [],
          snapshot: null,
          next_cursor: null,
          reason: "SOURCE_UNCONFIRMED",
          error: { code: "NO_FETCH", message: "Fetch API unavailable" }
        };
      }
      let response;
      try {
        response = await fetchFn(endpoint, {
          method: "POST",
          credentials: "same-origin",
          headers: buildHeaders(),
          body: JSON.stringify(payload)
        });
      } catch (err) {
        return {
          httpStatus: 0,
          status: "source_unavailable",
          value: null,
          rows: [],
          snapshot: null,
          next_cursor: null,
          reason: "SOURCE_UNCONFIRMED",
          error: { code: "NETWORK_ERROR", message: String(err && err.message ? err.message : err) }
        };
      }

      let body = null;
      try {
        body = await response.json();
      } catch (_) {
        body = null;
      }

      if (body && body.data && typeof body.data.status === "string") {
        return Object.assign({ httpStatus: response.status }, body.data);
      }

      const errorCode = body && body.error && body.error.code ? body.error.code : ("HTTP_" + response.status);
      const errorMsg = body && body.error && body.error.message ? body.error.message : "";
      if (response.status === 401 || response.status === 403) {
        return {
          httpStatus: response.status,
          status: "no_permission",
          value: null,
          rows: [],
          snapshot: null,
          next_cursor: null,
          reason: errorCode,
          error: { code: errorCode, message: errorMsg }
        };
      }
      if (response.status === 404 && errorCode === "REPORTS_DISABLED") {
        return {
          httpStatus: response.status,
          status: "source_unavailable",
          value: null,
          rows: [],
          snapshot: null,
          next_cursor: null,
          reason: "REPORTS_DISABLED",
          error: { code: errorCode, message: errorMsg }
        };
      }
      if (response.status === 400) {
        return {
          httpStatus: response.status,
          status: "error",
          value: null,
          rows: [],
          snapshot: null,
          next_cursor: null,
          reason: errorCode,
          error: { code: errorCode, message: errorMsg }
        };
      }
      return {
        httpStatus: response.status,
        status: "source_unavailable",
        value: null,
        rows: [],
        snapshot: null,
        next_cursor: null,
        reason: "SOURCE_UNCONFIRMED",
        error: { code: errorCode, message: errorMsg }
      };
    }

    function cleanFilters(filters, allowedDimensions) {
      if (!filters || typeof filters !== "object") return {};
      const out = {};
      for (const [k, v] of Object.entries(filters)) {
        if (v === null || v === undefined) continue;
        const trimmed = String(v).trim();
        if (!trimmed) continue;
        if (Array.isArray(allowedDimensions) && !allowedDimensions.includes(k)) continue;
        out[k] = trimmed;
      }
      return out;
    }

    function querySummary(params) {
      const payload = { metric: params.metric, operation: "summary" };
      if (params.snapshot_id) {
        payload.snapshot_id = params.snapshot_id;
      } else {
        if (params.from_date && params.to_date) {
          payload.from_date = params.from_date;
          payload.to_date = params.to_date;
        }
        const cleaned = cleanFilters(params.filters, params.allowedDimensions);
        if (Object.keys(cleaned).length) payload.filters = cleaned;
      }
      if (params.limit) payload.limit = params.limit;
      if (params.cursor) payload.cursor = params.cursor;
      return post(payload);
    }

    function queryDrill(params) {
      const payload = {
        metric: params.metric,
        operation: "drill",
        snapshot_id: params.snapshot_id,
        limit: params.limit || 50
      };
      if (params.cursor) payload.cursor = params.cursor;
      return post(payload);
    }

    function queryExport(params) {
      return post({
        metric: params.metric,
        operation: "export",
        snapshot_id: params.snapshot_id
      });
    }

    function triggerJsonDownload(exportResult, filename) {
      if (typeof document === "undefined" || typeof Blob === "undefined") return false;
      const content = JSON.stringify(exportResult, null, 2) + "\n";
      const blob = new Blob([content], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename || ("report-snapshot-" + (exportResult.snapshot ? exportResult.snapshot.snapshot_id : "export") + ".json");
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      return true;
    }

    return {
      endpoint,
      querySummary,
      queryDrill,
      queryExport,
      triggerJsonDownload,
      cleanFilters
    };
  }

  const api = {
    createClient,
    addExactDecimals,
    summarizeGroupedValue,
    isSyntheticSource,
    isNativeSource,
    escapeHtml
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_reports = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
