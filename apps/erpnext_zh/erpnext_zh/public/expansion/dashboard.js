/* Executive Home & Extensible Metrics Dashboard controller (Batch 4).
 * Mounts in both ERPNext Desk (/desk/hardware-workbench) and synthetic preview.
 * All business values come strictly from POST /api/business/v1/reports/query.
 */
(function (root) {
  "use strict";

  const i18n = root.hardware_expansion_i18n || (typeof require === "function" ? require("./i18n.js") : {});
  const reports = root.hardware_expansion_reports || (typeof require === "function" ? require("./report_client.js") : {});
  const realtime = root.hardware_expansion_realtime || (typeof require === "function" ? require("./realtime_client.js") : {});
  const charts = root.hardware_expansion_charts || (typeof require === "function" ? require("./charts.js") : {});
  const registry = root.hardware_expansion_panels || (typeof require === "function" ? require("./panel_registry.js") : {});

  function slugifyDoctype(doctype) {
    return String(doctype || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  }

  function formatDateShanghai(offsetDays) {
    const now = new Date(Date.now() + (offsetDays || 0) * 86400000);
    try {
      const fmt = new Intl.DateTimeFormat("en-CA", {
        timeZone: "Asia/Shanghai",
        year: "numeric",
        month: "2-digit",
        day: "2-digit"
      });
      return fmt.format(now);
    } catch (_) {
      return now.toISOString().slice(0, 10);
    }
  }

  function getPanelMetrics(panel) {
    const map = new Map();
    for (const widget of panel.widgets || []) {
      if (widget.metric && !map.has(widget.metric)) {
        map.set(widget.metric, widget.allowedDimensions || null);
      }
      if (Array.isArray(widget.series)) {
        for (const s of widget.series) {
          if (s.metric && !map.has(s.metric)) {
            map.set(s.metric, s.allowedDimensions || null);
          }
        }
      }
      if (Array.isArray(widget.stages)) {
        for (const st of widget.stages) {
          if (st.metric && !map.has(st.metric)) {
            map.set(st.metric, st.allowedDimensions || null);
          }
        }
      }
      if (Array.isArray(widget.items)) {
        for (const it of widget.items) {
          if (it.metric && !map.has(it.metric)) {
            map.set(it.metric, it.allowedDimensions || null);
          }
        }
      }
      if (Array.isArray(widget.metrics)) {
        for (const m of widget.metrics) {
          if (m.metric && !map.has(m.metric)) {
            map.set(m.metric, m.allowedDimensions || null);
          }
        }
      }
    }
    return map;
  }

  function getQ6BlockedMetrics(panel) {
    const blocked = new Set();
    for (const widget of panel.widgets || []) {
      if (widget.q6Blocked && widget.metric) blocked.add(widget.metric);
      if (Array.isArray(widget.items)) {
        for (const it of widget.items) {
          if (it.q6Blocked && it.metric) blocked.add(it.metric);
        }
      }
    }
    return blocked;
  }

  function resolveSourceDocument(metricId, row, col) {
    if (!row || !col || row[col] === null || row[col] === undefined || row[col] === "") return null;
    if (col === "voucher_no" && row.voucher_type && row.voucher_no) {
      return { doctype: String(row.voucher_type), docname: String(row.voucher_no) };
    }
    if (col === "order_id" && row.order_id) {
      const m = String(metricId || "");
      const doctype = m.startsWith("purchase.") ? "Purchase Order" : "Sales Order";
      return { doctype, docname: String(row.order_id) };
    }
    if (col === "return_against" && row.return_against) {
      const m = String(metricId || "");
      if (m === "sales.returns") return { doctype: "Delivery Note", docname: String(row.return_against) };
      if (m === "purchase.returns") return { doctype: "Purchase Receipt", docname: String(row.return_against) };
    }
    return null;
  }

  function getPanelReturnPath(panel, dataMode) {
    if (!panel) return dataMode === "native" ? "/desk/hardware-workbench" : "/expansion-home";
    if (dataMode === "native") return "/desk/hardware-workbench?panel=" + encodeURIComponent(panel.id);
    if (panel.routePath) return panel.routePath;
    return "/expansion-home?panel=" + encodeURIComponent(panel.id);
  }

  function formatReason(lang, reason) {
    if (!reason) return "";
    const key = "reason." + reason;
    const translated = i18n.t(lang, key, "");
    return translated && translated !== key ? translated : String(reason);
  }

  function formatKpiDisplay(widget, result, lang) {
    const t = (k, fb) => i18n.t(lang, k, fb);
    if (!result) return [];
    if (widget.countRows) {
      const count = Array.isArray(result.rows) ? String(result.rows.length) : "0";
      return [{ value: count, unit: t(widget.unitFallback || "unit.rows") }];
    }
    if (typeof result.value === "string") {
      return [{ value: result.value, unit: widget.unitFallback ? t(widget.unitFallback) : "" }];
    }
    if (Array.isArray(result.value)) {
      if (widget.kpiMode === "per_group") {
        const dimKey = widget.dimensionKey || "";
        const unitLabel = widget.unitFallback ? t(widget.unitFallback) : "";
        return result.value.map(entry => {
          const dims = entry && entry.dimensions ? entry.dimensions : {};
          const prefix = dimKey && dims[dimKey] ? String(dims[dimKey]) : Object.values(dims).join(" · ");
          return {
            prefix,
            value: String(entry.value),
            unit: unitLabel
          };
        });
      }
      const grouped = reports.summarizeGroupedValue(result.value, widget.unitKey);
      return grouped.map(item => ({
        value: item.value,
        unit: item.unit || (widget.unitFallback ? t(widget.unitFallback) : "")
      }));
    }
    return [];
  }

  function mount(hostElement, context, options) {
    if (!hostElement) return null;
    if (hostElement._hweController && typeof hostElement._hweController.destroy === "function") {
      try { hostElement._hweController.destroy(); } catch (_) { /* ignore */ }
    }
    const opts = options || {};
    const urlPanelParam = (() => {
      try {
        if (typeof root.location !== "undefined" && root.location.search) {
          return new URLSearchParams(root.location.search).get("panel") || "";
        }
      } catch (_) { /* ignore */ }
      return "";
    })();
    const requestedPanelId = opts.initialPanel || (context && context.initial_panel) || urlPanelParam || "";
    const ctx = Object.assign({}, context || {}, requestedPanelId ? { initial_panel: requestedPanelId } : {});
    const dataMode = ctx.data_mode === "synthetic" ? "synthetic" : "native";
    const nativeMetrics = new Set(Array.isArray(ctx.native_metrics) ? ctx.native_metrics : []);
    const allowedDomainsSet = new Set(Array.isArray(ctx.allowed_domains) ? ctx.allowed_domains : []);
    const client = reports.createClient({
      endpoint: ctx.report_endpoint || "/api/business/v1/reports/query",
      bearerToken: opts.bearerToken || ctx.bearer_token || "",
      csrfToken: opts.csrfToken || "",
      getCsrfToken: opts.getCsrfToken,
      fetch: opts.fetch
    });
    const rtClient = realtime && typeof realtime.createRealtimeClient === "function"
      ? realtime.createRealtimeClient({
          endpoint: ctx.realtime_endpoint || "/api/business/v1/realtime/subscriptions",
          actionsEndpoint: ctx.realtime_actions_endpoint || "/api/business/v1/realtime/actions",
          bearerToken: opts.bearerToken || ctx.bearer_token || "",
          csrfToken: opts.csrfToken || "",
          getCsrfToken: opts.getCsrfToken,
          fetch: opts.fetch
        })
      : null;

    const defaults = ctx.defaults || {};
    const scope = ctx.scope || {};
    const companies = Array.isArray(scope.company) ? scope.company : [];
    const warehouses = Array.isArray(scope.warehouse) ? scope.warehouse : [];
    const customers = Array.isArray(scope.customer) ? scope.customer : [];
    const suppliers = Array.isArray(scope.supplier) ? scope.supplier : [];
    const channels = Array.isArray(scope.channel) ? scope.channel : [];

    const state = {
      lang: i18n.detectInitialLang(opts.lang || ctx.lang),
      activePanelId: null,
      filters: {
        from_date: defaults.from_date || "",
        to_date: defaults.to_date || "",
        company: defaults.company || (companies.length === 1 ? companies[0] : ""),
        warehouse: "",
        customer: "",
        supplier: "",
        channel: "",
        item: ""
      },
      filterError: "",
      loading: false,
      results: {},
      tableDrillResults: {},
      chartViewModes: {},
      activeCharts: [],
      tablePages: {},
      drill: null,
      sourceDocTrace: null,
      requestSeq: 0,
      rtManager: null,
      rtStatus: null,
      rtRevoked: null,
      rtActions: null,
      rtCategoryFilter: "all",
      rtActionFeedback: null,
      rtAssignDrafts: {},
      rtActionBusyId: null
    };

    const visibility = registry.getVisiblePanels(ctx);
    if (visibility.visible.length) {
      const requested = requestedPanelId && visibility.visible.find(p => p.id === requestedPanelId);
      if (requested) {
        state.activePanelId = requested.id;
      } else if (dataMode === "native") {
        const nativePanel = visibility.visible.find(p =>
          Array.from(getPanelMetrics(p).keys()).some(m => nativeMetrics.has(m))
        );
        state.activePanelId = (nativePanel || visibility.visible[0]).id;
      } else {
        state.activePanelId = visibility.visible[0].id;
      }
    }

    const t = (k, fb) => i18n.t(state.lang, k, fb);
    const esc = reports.escapeHtml;

    function getActivePanel() {
      const currentVis = registry.getVisiblePanels(ctx);
      return currentVis.visible.find(p => p.id === state.activePanelId) || currentVis.visible[0] || null;
    }

    function buildFilterPayload(allowedDimensions) {
      const raw = {};
      if (state.filters.company) raw.company = state.filters.company;
      if (state.filters.warehouse) raw.warehouse = state.filters.warehouse;
      if (state.filters.customer) raw.customer = state.filters.customer;
      if (state.filters.supplier) raw.supplier = state.filters.supplier;
      if (state.filters.channel) raw.channel = state.filters.channel;
      if (state.filters.item) raw.item = state.filters.item;
      return client.cleanFilters(raw, allowedDimensions);
    }

    function validateFilters() {
      const from = state.filters.from_date.trim();
      const to = state.filters.to_date.trim();
      if ((from && !to) || (!from && to) || (from && to && from > to)) {
        state.filterError = t("filter.invalid_date");
        return false;
      }
      state.filterError = "";
      return true;
    }

    function stopRealtimeManager() {
      if (state.rtManager) {
        try { state.rtManager.stop(); } catch (_) { /* ignore */ }
        state.rtManager = null;
      }
    }

    function reclaimAuthorizedData(reason) {
      stopRealtimeManager();
      state.results = {};
      state.tableDrillResults = {};
      state.rtActions = null;
      state.drill = null;
      state.sourceDocTrace = null;
      state.rtActionFeedback = null;
      state.rtRevoked = reason || "REALTIME_FORBIDDEN";
      state.loading = false;
      if (!state.rtStatus) {
        state.rtStatus = {
          connectionState: "revoked",
          freshnessState: "cleared",
          lastConfirmedAt: null,
          pollSeconds: ctx.realtime_poll_seconds || 30,
          staleSeconds: ctx.realtime_stale_seconds || 60,
          staleElapsedSeconds: 0,
          retainedSnapshot: false,
          revokedReason: state.rtRevoked,
          refreshCount: 0,
          degradedPollCount: 0,
          reconnectCount: 0,
          activeStreamCount: 0,
          recoveryLog: [{ at: new Date().toISOString(), event: "revoked", detail: state.rtRevoked }]
        };
      } else {
        state.rtStatus = Object.assign({}, state.rtStatus, {
          connectionState: "revoked",
          freshnessState: "cleared",
          retainedSnapshot: false,
          revokedReason: state.rtRevoked
        });
      }
      render();
    }

    async function fetchRealtimeSnapshot(panel, optionsArg) {
      const fetchOpts = optionsArg || {};
      const preserveOnFailure = Boolean(fetchOpts.preserveOnFailure);
      const hasPriorSnapshot = Object.keys(state.results || {}).some(k => {
        const r = state.results[k];
        return r && (r.status === "ok" || r.status === "delayed" || r.status === "empty") && r.snapshot;
      });
      const metricMap = getPanelMetrics(panel);
      const entries = Array.from(metricMap.entries());
      const nextResults = {};
      let revokedCode = null;
      let transientErrorCode = null;

      const queriedMetrics = [];
      await Promise.all(entries.map(async ([metricId, allowedDims]) => {
        const domain = metricId.split(".")[0];
        if (!allowedDomainsSet.has(domain)) {
          nextResults[metricId] = {
            status: "no_permission",
            value: null,
            rows: [],
            snapshot: null,
            next_cursor: null,
            reason: "ROLE_DOMAIN_DENIED"
          };
          return;
        }
        if (dataMode === "native" && !nativeMetrics.has(metricId)) {
          nextResults[metricId] = {
            status: "synthetic_only",
            value: null,
            rows: [],
            snapshot: null,
            next_cursor: null,
            reason: "SYNTHETIC_ONLY_IN_NATIVE_MODE"
          };
          return;
        }
        queriedMetrics.push(metricId);
        const query = {
          metric: metricId,
          filters: buildFilterPayload(allowedDims),
          allowedDimensions: allowedDims,
          limit: 50
        };
        if (state.filters.from_date && state.filters.to_date) {
          query.from_date = state.filters.from_date;
          query.to_date = state.filters.to_date;
        }
        const res = await client.querySummary(query);
        nextResults[metricId] = res;
        if (res.httpStatus === 401 || res.httpStatus === 403 || res.status === "no_permission") {
          revokedCode = revokedCode || res.reason || (res.error && res.error.code) || "REALTIME_FORBIDDEN";
        } else if (res.status === "source_unavailable" || res.httpStatus === 503 || res.httpStatus === 0) {
          transientErrorCode = transientErrorCode || res.reason || (res.error && res.error.code) || "SOURCE_UNAVAILABLE";
        }
      }));

      let actionsRes = null;
      if (rtClient) {
        actionsRes = await rtClient.getActions();
        if (!actionsRes.ok) {
          if (actionsRes.httpStatus === 401 || actionsRes.httpStatus === 403) {
            revokedCode = revokedCode || actionsRes.code || "REALTIME_FORBIDDEN";
          } else if (actionsRes.httpStatus === 503 || actionsRes.httpStatus === 0) {
            transientErrorCode = transientErrorCode || actionsRes.code || "REALTIME_SOURCE_UNAVAILABLE";
          }
        }
      }

      if (revokedCode) {
        return { ok: false, revoked: true, code: revokedCode };
      }

      if (transientErrorCode && (queriedMetrics.length === 0 || queriedMetrics.every(m => {
        const r = nextResults[m];
        return !r || r.status === "source_unavailable" || r.httpStatus === 503 || r.httpStatus === 0;
      }) || (actionsRes && !actionsRes.ok && (actionsRes.httpStatus === 503 || actionsRes.httpStatus === 0)))) {
        if (preserveOnFailure && hasPriorSnapshot) {
          state.loading = false;
          render();
          return { ok: false, code: transientErrorCode };
        }
        state.results = nextResults;
        state.loading = false;
        render();
        return { ok: false, code: transientErrorCode };
      }

      // Drill actionable todo rows from the exact same fresh snapshots
      const todoMetricsToDrill = [
        "management.sales_drafts",
        "commerce.pending_acceptance",
        "sales.open_quantity",
        "purchase.exceptions",
        "commerce.pending_dispatch",
        "warehouse.low_stock",
        "warehouse.movements",
        "commerce.alerts",
        "management.exceptions"
      ];
      const nextTableDrills = {};
      await Promise.all(todoMetricsToDrill.map(async metricId => {
        const baseRes = nextResults[metricId];
        if (!baseRes || !baseRes.snapshot || (baseRes.status !== "ok" && baseRes.status !== "delayed")) return;
        if (Array.isArray(baseRes.rows) && baseRes.rows.length > 0 && !baseRes.next_cursor) {
          nextTableDrills[metricId] = baseRes;
          return;
        }
        const drillRes = await client.queryDrill({
          metric: metricId,
          snapshot_id: baseRes.snapshot.snapshot_id,
          limit: 50
        });
        if (drillRes.httpStatus === 401 || drillRes.httpStatus === 403 || drillRes.status === "no_permission") {
          revokedCode = revokedCode || drillRes.reason || "REALTIME_FORBIDDEN";
          return;
        }
        nextTableDrills[metricId] = drillRes;
      }));

      if (revokedCode) {
        return { ok: false, revoked: true, code: revokedCode };
      }

      state.results = nextResults;
      state.tableDrillResults = nextTableDrills;
      if (actionsRes && actionsRes.ok) {
        state.rtActions = actionsRes.data;
      }
      state.rtRevoked = null;
      state.loading = false;
      render();
      return { ok: true };
    }

    function startRealtimeForPanel(panel) {
      stopRealtimeManager();
      if (!panel || !panel.realtime || !rtClient || !realtime || typeof realtime.createSubscriptionManager !== "function") {
        return;
      }
      const streams = realtime.buildRealtimeStreams(panel, ctx, state.filters);
      state.rtRevoked = null;
      state.rtStatus = {
        connectionState: streams.length ? "connecting" : "snapshot_only",
        freshnessState: "fresh",
        lastConfirmedAt: null,
        pollSeconds: ctx.realtime_poll_seconds || 30,
        staleSeconds: ctx.realtime_stale_seconds || 60,
        staleElapsedSeconds: 0,
        retainedSnapshot: false,
        revokedReason: null,
        refreshCount: 0,
        degradedPollCount: 0,
        reconnectCount: 0,
        activeStreamCount: streams.length,
        recoveryLog: []
      };
      state.loading = true;
      render();
      const mgr = realtime.createSubscriptionManager({
        client: rtClient,
        streams,
        pollSeconds: ctx.realtime_poll_seconds || 30,
        staleSeconds: ctx.realtime_stale_seconds || 60,
        onSnapshotRequired: async () => fetchRealtimeSnapshot(panel, { preserveOnFailure: true }),
        onRevoked: reason => reclaimAuthorizedData(reason),
        onStatusChange: st => {
          state.rtStatus = st;
          render();
        }
      });
      state.rtManager = mgr;
      mgr.start();
    }

    async function submitTodoAction(item, actionName, assigneeValue) {
      if (!rtClient) return;
      if (state.rtStatus && state.rtStatus.connectionState === "degraded_polling") {
        state.rtActionFeedback = { ok: false, itemId: item.item_id, message: t("rt.todo.action_disconnected") };
        render();
        return;
      }
      state.rtActionBusyId = item.item_id;
      state.rtActionFeedback = null;
      render();
      const payload = {
        category: item.category,
        item_id: item.item_id,
        action: actionName,
        scope: item.scope || {}
      };
      if (actionName === "assign") {
        payload.assignee = assigneeValue;
      }
      const res = await rtClient.performAction(payload);
      state.rtActionBusyId = null;
      if (res.ok && res.data) {
        if (!state.rtActions) state.rtActions = { permissions: {}, assignees: [], states: {}, native_workflow_actions: [], audit_count: 0 };
        state.rtActions.states = Object.assign({}, state.rtActions.states || {}, { [item.item_id]: res.data });
        if (typeof res.data.audit_count === "number") state.rtActions.audit_count = res.data.audit_count;
        state.rtActionFeedback = {
          ok: true,
          itemId: item.item_id,
          message: t("rt.todo.action_ok") + (res.data.audit_id ? " (" + res.data.audit_id + ")" : "")
        };
      } else if (res.httpStatus === 401 || res.code === "UNAUTHORIZED") {
        reclaimAuthorizedData(res.code || "UNAUTHORIZED");
        return;
      } else if (res.httpStatus === 403) {
        state.rtActionFeedback = {
          ok: false,
          itemId: item.item_id,
          message: res.message || t("rt.todo.action_denied") + " (" + res.code + ")"
        };
      } else {
        state.rtActionFeedback = {
          ok: false,
          itemId: item.item_id,
          message: res.message || res.code || t("rt.todo.action_disconnected")
        };
      }
      render();
    }

    async function loadActivePanel() {
      const panel = getActivePanel();
      if (!panel) {
        stopRealtimeManager();
        render();
        return;
      }
      if (!validateFilters()) {
        render();
        return;
      }
      if (panel.realtime) {
        startRealtimeForPanel(panel);
        return;
      }
      stopRealtimeManager();
      state.rtStatus = null;
      state.rtRevoked = null;
      const seq = ++state.requestSeq;
      state.loading = true;
      state.tablePages = {};
      state.tableDrillResults = {};
      render();

      const metricMap = getPanelMetrics(panel);
      const q6Metrics = getQ6BlockedMetrics(panel);
      const entries = Array.from(metricMap.entries());
      const nextResults = {};

      await Promise.all(entries.map(async ([metricId, allowedDims]) => {
        if (dataMode === "native" && !nativeMetrics.has(metricId)) {
          if (q6Metrics.has(metricId)) {
            nextResults[metricId] = {
              status: "pending_confirmation",
              value: null,
              rows: [],
              snapshot: null,
              next_cursor: null,
              reason: "Q6_FINANCE_APPROVAL_REQUIRED"
            };
            return;
          }
          nextResults[metricId] = {
            status: "synthetic_only",
            value: null,
            rows: [],
            snapshot: null,
            next_cursor: null,
            reason: "SYNTHETIC_ONLY_IN_NATIVE_MODE"
          };
          return;
        }
        const query = {
          metric: metricId,
          filters: buildFilterPayload(allowedDims),
          allowedDimensions: allowedDims,
          limit: 50
        };
        if (state.filters.from_date && state.filters.to_date) {
          query.from_date = state.filters.from_date;
          query.to_date = state.filters.to_date;
        }
        const res = await client.querySummary(query);
        nextResults[metricId] = res;
      }));

      // Populate same-snapshot drill rows for table widgets configured with autoDrillRows
      const autoDrillWidgets = (panel.widgets || []).filter(w => w.type === "table" && w.autoDrillRows && w.metric);
      const nextTableDrills = {};
      await Promise.all(autoDrillWidgets.map(async w => {
        const baseRes = nextResults[w.metric];
        if (!baseRes || !baseRes.snapshot || (baseRes.status !== "ok" && baseRes.status !== "delayed")) return;
        const drillRes = await client.queryDrill({
          metric: w.metric,
          snapshot_id: baseRes.snapshot.snapshot_id,
          limit: 50
        });
        nextTableDrills[w.metric] = drillRes;
      }));

      if (seq !== state.requestSeq) return;
      state.results = nextResults;
      state.tableDrillResults = nextTableDrills;
      state.loading = false;
      render();
    }

    async function loadTableNextPage(metricId) {
      const current = state.results[metricId];
      if (!current || !current.snapshot || !current.next_cursor) return;
      const pageRes = await client.querySummary({
        metric: metricId,
        snapshot_id: current.snapshot.snapshot_id,
        cursor: current.next_cursor,
        limit: 50
      });
      if (pageRes.status === "ok" || pageRes.status === "delayed") {
        const merged = Object.assign({}, pageRes, {
          rows: (current.rows || []).concat(pageRes.rows || [])
        });
        state.results[metricId] = merged;
      } else {
        state.results[metricId] = pageRes;
      }
      render();
    }

    async function openDrill(metricId, sourceResult) {
      const res = sourceResult || state.results[metricId];
      if (!res || !res.snapshot) return;
      state.drill = {
        metric: metricId,
        snapshot: res.snapshot,
        loading: true,
        result: null,
        rows: [],
        next_cursor: null,
        exportMessage: "",
        exportError: false
      };
      render();

      const drillRes = await client.queryDrill({
        metric: metricId,
        snapshot_id: res.snapshot.snapshot_id,
        limit: 50
      });
      if (!state.drill || state.drill.metric !== metricId) return;
      state.drill.loading = false;
      state.drill.result = drillRes;
      state.drill.rows = Array.isArray(drillRes.rows) ? drillRes.rows.slice() : [];
      state.drill.next_cursor = drillRes.next_cursor || null;
      render();
    }

    async function loadMoreDrill() {
      if (!state.drill || !state.drill.next_cursor || !state.drill.snapshot) return;
      state.drill.loading = true;
      render();
      const more = await client.queryDrill({
        metric: state.drill.metric,
        snapshot_id: state.drill.snapshot.snapshot_id,
        limit: 50,
        cursor: state.drill.next_cursor
      });
      if (!state.drill) return;
      state.drill.loading = false;
      if (more.status === "ok" || more.status === "delayed") {
        state.drill.rows = state.drill.rows.concat(more.rows || []);
        state.drill.next_cursor = more.next_cursor || null;
        state.drill.result = more;
      } else {
        state.drill.result = more;
        state.drill.next_cursor = null;
      }
      render();
    }

    async function runExport(metricId, snapshotId) {
      if (!snapshotId) return;
      const exportRes = await client.queryExport({
        metric: metricId,
        snapshot_id: snapshotId
      });
      if (exportRes.status === "ok" || exportRes.status === "delayed") {
        client.triggerJsonDownload(exportRes, metricId.replace(/\./g, "-") + "-" + snapshotId.slice(0, 8) + ".json");
        if (state.drill && state.drill.metric === metricId) {
          state.drill.exportMessage = t("drill.export_done");
          state.drill.exportError = false;
          render();
        }
      } else if (state.drill && state.drill.metric === metricId) {
        state.drill.exportMessage = exportRes.status === "no_permission"
          ? t("drill.export_denied")
          : (formatReason(state.lang, exportRes.reason) || t("status.error"));
        state.drill.exportError = true;
        render();
      }
      return exportRes;
    }

    function openNativeDocument(doctype, docname) {
      if (!doctype || !docname) return;
      const panel = getActivePanel();
      const returnPath = getPanelReturnPath(panel, dataMode);
      try {
        if (root.sessionStorage) {
          root.sessionStorage.setItem("hw-expansion-return-path", returnPath);
          root.sessionStorage.setItem("hw-expansion-return-label", panel ? t(panel.titleKey, panel.id) : t("app.title"));
        }
      } catch (_) { /* ignore */ }
      if (typeof opts.navigateToDoc === "function") {
        opts.navigateToDoc(doctype, docname, returnPath);
        return;
      }
      if (root.frappe && typeof root.frappe.set_route === "function") {
        root.frappe.set_route("Form", doctype, docname);
        return;
      }
      const slug = slugifyDoctype(doctype);
      if (slug && typeof root.location !== "undefined" && dataMode === "native") {
        root.location.assign("/desk/" + slug + "/" + encodeURIComponent(docname));
      }
    }

    function openSourceDocTrace(docRef, row, metricId, snapshot, fromDrill) {
      if (!docRef) return;
      const panel = getActivePanel();
      state.sourceDocTrace = {
        doctype: docRef.doctype,
        docname: docRef.docname,
        row: Object.assign({}, row || {}),
        metric: metricId,
        snapshot: snapshot || null,
        fromDrill: Boolean(fromDrill),
        panelId: panel ? panel.id : "",
        panelTitle: panel ? t(panel.titleKey, panel.id) : t("app.title"),
        returnPath: getPanelReturnPath(panel, dataMode)
      };
      render();
    }

    function renderSnapshotMeta(snapshot, extra) {
      if (!snapshot) return "";
      const isNative = reports.isNativeSource(snapshot.source);
      const tagClass = isNative ? "hwe-source-native" : "hwe-source-synthetic";
      const tagLabel = isNative ? t("meta.native_tag") : t("meta.synthetic_tag");
      const nativeBasis = extra && extra.nativeComparison ? extra.nativeComparison : "";
      return (
        "<div class=\"hwe-meta-row\">" +
        "<span class=\"hwe-pill " + tagClass + "\">" + esc(tagLabel) + "</span>" +
        "<span>" + esc(t("meta.source")) + ": <code>" + esc(snapshot.source) + "</code></span>" +
        (nativeBasis ? "<span>" + esc(t("meta.native_comparison")) + ": <code>" + esc(nativeBasis) + "</code></span>" : "") +
        (snapshot.cutoff_date ? "<span>" + esc(t("meta.cutoff_date")) + ": <code>" + esc(snapshot.cutoff_date) + "</code></span>" : "") +
        "<span>" + esc(t("meta.updated")) + ": " + esc(snapshot.source_updated_at || "—") + "</span>" +
        "<span>" + esc(t("meta.generated")) + ": " + esc(snapshot.generated_at || "—") + "</span>" +
        "</div>"
      );
    }

    function renderStateBox(status, reason, onRetry, extra) {
      const box = document.createElement("div");
      box.className = "hwe-state-box hwe-state-" + status;
      box.dataset.state = status;
      box.setAttribute("role", status === "loading" ? "status" : (status === "source_unavailable" || status === "error" ? "alert" : "status"));
      if (status === "loading") box.setAttribute("aria-busy", "true");

      const titleMap = {
        loading: t("status.loading"),
        empty: t("status.empty"),
        no_permission: t("status.no_permission"),
        delayed: t("status.delayed"),
        pending_confirmation: t("status.pending_confirmation"),
        source_unavailable: t("status.source_unavailable"),
        error: t("status.error"),
        synthetic_only: t("status.synthetic_only")
      };
      const detailMap = {
        empty: t("state.empty_detail"),
        no_permission: reason === "SNAPSHOT_REFRESH_REQUIRED" ? t("state.snapshot_refresh_detail") : t("state.no_permission_detail"),
        delayed: t("state.delayed_detail"),
        pending_confirmation: t("state.pending_detail"),
        source_unavailable: t("state.unavailable_detail"),
        synthetic_only: t("state.synthetic_only_detail")
      };

      const heading = document.createElement("strong");
      heading.textContent = titleMap[status] || status;
      box.append(heading);

      const detailText = detailMap[status] || "";
      if (detailText) {
        const p = document.createElement("p");
        p.textContent = detailText;
        box.append(p);
      }

      if (extra && extra.nativeComparison && status === "synthetic_only") {
        const basisEl = document.createElement("div");
        basisEl.className = "hwe-reason-code";
        basisEl.textContent = t("meta.native_comparison") + ": " + extra.nativeComparison;
        box.append(basisEl);
      }

      if (reason && status !== "synthetic_only") {
        const reasonEl = document.createElement("div");
        reasonEl.className = "hwe-reason-code";
        reasonEl.textContent = formatReason(state.lang, reason);
        box.append(reasonEl);
      }

      if (typeof onRetry === "function" && (status === "source_unavailable" || status === "error" || (status === "no_permission" && reason === "SNAPSHOT_REFRESH_REQUIRED"))) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
        btn.textContent = reason === "SNAPSHOT_REFRESH_REQUIRED" ? t("action.refresh_snapshot") : t("action.retry");
        btn.onclick = onRetry;
        box.append(btn);
      }
      return box;
    }

    function renderKpiCard(widget) {
      const card = document.createElement("article");
      card.className = "hwe-card hwe-kpi-card";
      card.dataset.widgetId = widget.id;
      card.dataset.metric = widget.metric;

      const header = document.createElement("div");
      header.className = "hwe-kpi-head";
      header.innerHTML =
        "<div><h4>" + esc(t(widget.labelKey, widget.metric)) + "</h4>" +
        (widget.hintKey ? "<p class=\"hwe-muted\">" + esc(t(widget.hintKey)) + "</p>" : "") +
        "</div>";
      card.append(header);

      if (state.loading) {
        card.append(renderStateBox("loading"));
        return card;
      }

      const res = state.results[widget.metric];
      if (!res) {
        card.append(renderStateBox("empty"));
        return card;
      }

      card.dataset.status = res.status;

      if (res.status === "ok" || res.status === "delayed") {
        if (res.status === "delayed") {
          const warn = document.createElement("div");
          warn.className = "hwe-delayed-badge";
          warn.setAttribute("role", "status");
          warn.textContent = t("status.delayed") + (res.reason ? " · " + formatReason(state.lang, res.reason) : "");
          card.append(warn);
        }
        const values = formatKpiDisplay(widget, res, state.lang);
        const valWrap = document.createElement("div");
        valWrap.className = "hwe-kpi-values";
        for (const item of values) {
          const entry = document.createElement("div");
          entry.className = "hwe-kpi-value-item";
          entry.innerHTML =
            (item.prefix ? "<span class=\"hwe-kpi-prefix\">" + esc(item.prefix) + "</span>" : "") +
            "<span class=\"hwe-kpi-num\">" + esc(item.value) + "</span>" +
            (item.unit ? "<span class=\"hwe-kpi-unit\">" + esc(item.unit) + "</span>" : "");
          valWrap.append(entry);
        }
        card.append(valWrap);

        const foot = document.createElement("div");
        foot.className = "hwe-kpi-foot";
        if (res.snapshot) {
          const meta = document.createElement("div");
          meta.innerHTML = renderSnapshotMeta(res.snapshot, { nativeComparison: widget.nativeComparison });
          foot.append(meta);

          const actions = document.createElement("div");
          actions.className = "hwe-card-actions";
          const drillBtn = document.createElement("button");
          drillBtn.type = "button";
          drillBtn.className = "hwe-link-btn";
          drillBtn.textContent = t("action.drill");
          drillBtn.dataset.drillMetric = widget.metric;
          drillBtn.onclick = () => openDrill(widget.metric, res);
          actions.append(drillBtn);

          if (ctx.can_export !== false) {
            const expBtn = document.createElement("button");
            expBtn.type = "button";
            expBtn.className = "hwe-link-btn";
            expBtn.textContent = t("action.export");
            expBtn.dataset.exportMetric = widget.metric;
            expBtn.onclick = () => runExport(widget.metric, res.snapshot.snapshot_id);
            actions.append(expBtn);
          }
          foot.append(actions);
        }
        card.append(foot);
      } else {
        card.append(renderStateBox(res.status, res.reason, () => loadActivePanel(), { nativeComparison: widget.nativeComparison }));
      }

      return card;
    }

    function renderTrendWidget(widget, afterAttach) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-chart-card";
      section.dataset.widgetId = widget.id;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";
      section.append(head);

      if (state.loading) {
        section.append(renderStateBox("loading"));
        return section;
      }

      const seriesResults = (widget.series || []).map(s => Object.assign({}, s, {
        result: state.results[s.metric]
      }));
      const usable = seriesResults.filter(s => s.result && (s.result.status === "ok" || s.result.status === "delayed"));

      if (!usable.length) {
        const first = seriesResults[0] && seriesResults[0].result;
        const fallbackStatus = first ? first.status : "empty";
        section.dataset.status = fallbackStatus;
        section.append(renderStateBox(fallbackStatus, first ? first.reason : "", () => loadActivePanel(), { nativeComparison: widget.nativeComparison }));
        return section;
      }

      const hasDelayed = usable.some(s => s.result.status === "delayed");
      section.dataset.status = hasDelayed ? "delayed" : "ok";
      if (hasDelayed) {
        const delayedBanner = document.createElement("div");
        delayedBanner.className = "hwe-delayed-badge";
        delayedBanner.setAttribute("role", "status");
        delayedBanner.textContent = t("status.delayed") + " · " + formatReason(state.lang, "SOURCE_REFRESH_UNCONFIRMED");
        section.append(delayedBanner);
      }

      const body = document.createElement("div");
      body.className = "hwe-chart-body";
      section.append(body);

      const viewMode = state.chartViewModes[widget.id] || "chart";
      const mountChart = () => {
        const handle = charts.renderAccessibleChart(body, {
          id: widget.id,
          title: t(widget.titleKey),
          lang: state.lang,
          viewMode,
          series: usable,
          onViewModeChange: mode => {
            state.chartViewModes[widget.id] = mode;
          },
          onDrill: (metricId, resultObj) => openDrill(metricId, resultObj),
          onExport: ctx.can_export !== false ? (metricId, snapId) => runExport(metricId, snapId) : null
        });
        if (handle && typeof handle.destroy === "function") {
          state.activeCharts.push(handle);
        }
      };
      if (Array.isArray(afterAttach)) afterAttach.push(mountChart);
      else mountChart();

      const snap = usable[0].result.snapshot;
      if (snap) {
        const metaWrap = document.createElement("div");
        metaWrap.className = "hwe-widget-footer";
        metaWrap.innerHTML = renderSnapshotMeta(snap, { nativeComparison: widget.nativeComparison });
        section.append(metaWrap);
      }
      return section;
    }

    function renderFunnelWidget(widget, afterAttach) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-chart-card";
      section.dataset.widgetId = widget.id;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";
      section.append(head);

      if (state.loading) {
        section.append(renderStateBox("loading"));
        return section;
      }

      const stageResults = (widget.stages || []).map(st => Object.assign({}, st, {
        result: state.results[st.metric]
      }));
      const usable = stageResults.filter(st => st.result && (st.result.status === "ok" || st.result.status === "delayed"));
      if (!usable.length) {
        const first = stageResults[0] && stageResults[0].result;
        const fallbackStatus = first ? first.status : "empty";
        section.dataset.status = fallbackStatus;
        section.append(renderStateBox(fallbackStatus, first ? first.reason : "", () => loadActivePanel()));
        return section;
      }

      const hasDelayed = usable.some(s => s.result.status === "delayed");
      section.dataset.status = hasDelayed ? "delayed" : "ok";
      if (hasDelayed) {
        const delayedBanner = document.createElement("div");
        delayedBanner.className = "hwe-delayed-badge";
        delayedBanner.setAttribute("role", "status");
        delayedBanner.textContent = t("status.delayed") + " · " + formatReason(state.lang, "SOURCE_REFRESH_UNCONFIRMED");
        section.append(delayedBanner);
      }

      const body = document.createElement("div");
      body.className = "hwe-chart-body";
      section.append(body);

      const viewMode = state.chartViewModes[widget.id] || "chart";
      const mountFunnel = () => {
        const handle = charts.renderAccessibleFunnel(body, {
          id: widget.id,
          title: t(widget.titleKey),
          lang: state.lang,
          viewMode,
          stages: stageResults,
          onViewModeChange: mode => { state.chartViewModes[widget.id] = mode; },
          onDrill: (metricId, resultObj) => openDrill(metricId, resultObj),
          onExport: ctx.can_export !== false ? (metricId, snapId) => runExport(metricId, snapId) : null
        });
        if (handle && typeof handle.destroy === "function") {
          state.activeCharts.push(handle);
        }
      };
      if (Array.isArray(afterAttach)) afterAttach.push(mountFunnel);
      else mountFunnel();

      const snap = usable[0].result.snapshot;
      if (snap) {
        const metaWrap = document.createElement("div");
        metaWrap.className = "hwe-widget-footer";
        metaWrap.innerHTML = renderSnapshotMeta(snap, { nativeComparison: widget.nativeComparison });
        section.append(metaWrap);
      }
      return section;
    }

    function renderCategoryWidget(widget, afterAttach) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-chart-card";
      section.dataset.widgetId = widget.id;
      section.dataset.metric = widget.metric;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";
      section.append(head);

      if (state.loading) {
        section.append(renderStateBox("loading"));
        return section;
      }

      const res = state.results[widget.metric];
      if (!res) {
        section.append(renderStateBox("empty"));
        return section;
      }
      section.dataset.status = res.status;
      if (res.status !== "ok" && res.status !== "delayed") {
        section.append(renderStateBox(res.status, res.reason, () => loadActivePanel(), { nativeComparison: widget.nativeComparison }));
        return section;
      }

      if (widget.noticeKey) {
        const noticeEl = document.createElement("div");
        noticeEl.className = "hwe-policy-note";
        noticeEl.textContent = t(widget.noticeKey);
        section.append(noticeEl);
      }

      if (res.status === "delayed") {
        const delayedBanner = document.createElement("div");
        delayedBanner.className = "hwe-delayed-badge";
        delayedBanner.setAttribute("role", "status");
        delayedBanner.textContent = t("status.delayed") + (res.reason ? " · " + formatReason(state.lang, res.reason) : "");
        section.append(delayedBanner);
      }

      const body = document.createElement("div");
      body.className = "hwe-chart-body";
      section.append(body);

      const viewMode = state.chartViewModes[widget.id] || "chart";
      const mountCat = () => {
        const handle = charts.renderAccessibleCategoryChart(body, {
          id: widget.id,
          title: t(widget.titleKey),
          lang: state.lang,
          viewMode,
          layout: widget.layout || "vertical",
          spec: Object.assign({}, widget, { result: res }),
          onViewModeChange: mode => { state.chartViewModes[widget.id] = mode; },
          onDrill: (metricId, resultObj) => openDrill(metricId, resultObj),
          onExport: ctx.can_export !== false ? (metricId, snapId) => runExport(metricId, snapId) : null
        });
        if (handle && typeof handle.destroy === "function") {
          state.activeCharts.push(handle);
        }
      };
      if (Array.isArray(afterAttach)) afterAttach.push(mountCat);
      else mountCat();

      if (res.snapshot) {
        const metaWrap = document.createElement("div");
        metaWrap.className = "hwe-widget-footer";
        metaWrap.innerHTML = renderSnapshotMeta(res.snapshot, { nativeComparison: widget.nativeComparison });
        section.append(metaWrap);
      }
      return section;
    }

    function renderMultiCategoryWidget(widget, afterAttach) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-chart-card";
      section.dataset.widgetId = widget.id;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";
      section.append(head);

      if (state.loading) {
        section.append(renderStateBox("loading"));
        return section;
      }

      const seriesResults = (widget.series || []).map(s => Object.assign({}, s, {
        result: state.results[s.metric]
      }));
      const usable = seriesResults.filter(s => s.result && (s.result.status === "ok" || s.result.status === "delayed"));

      if (!usable.length) {
        const first = seriesResults[0] && seriesResults[0].result;
        const fallbackStatus = first ? first.status : "empty";
        section.dataset.status = fallbackStatus;
        section.append(renderStateBox(fallbackStatus, first ? first.reason : "", () => loadActivePanel(), { nativeComparison: widget.nativeComparison }));
        return section;
      }

      const hasDelayed = usable.some(s => s.result.status === "delayed");
      section.dataset.status = hasDelayed ? "delayed" : "ok";
      if (hasDelayed) {
        const delayedBanner = document.createElement("div");
        delayedBanner.className = "hwe-delayed-badge";
        delayedBanner.setAttribute("role", "status");
        delayedBanner.textContent = t("status.delayed") + " · " + formatReason(state.lang, "SOURCE_REFRESH_UNCONFIRMED");
        section.append(delayedBanner);
      }

      const body = document.createElement("div");
      body.className = "hwe-chart-body";
      section.append(body);

      const viewMode = state.chartViewModes[widget.id] || "chart";
      const mountMulti = () => {
        const handle = charts.renderAccessibleMultiCategoryChart(body, {
          id: widget.id,
          title: t(widget.titleKey),
          lang: state.lang,
          viewMode,
          stacked: Boolean(widget.stacked),
          spec: Object.assign({}, widget, { series: seriesResults }),
          onViewModeChange: mode => { state.chartViewModes[widget.id] = mode; },
          onDrill: (metricId, resultObj) => openDrill(metricId, resultObj),
          onExport: ctx.can_export !== false ? (metricId, snapId) => runExport(metricId, snapId) : null
        });
        if (handle && typeof handle.destroy === "function") {
          state.activeCharts.push(handle);
        }
      };
      if (Array.isArray(afterAttach)) afterAttach.push(mountMulti);
      else mountMulti();

      const snap = usable[0].result.snapshot;
      if (snap) {
        const metaWrap = document.createElement("div");
        metaWrap.className = "hwe-widget-footer";
        metaWrap.innerHTML = renderSnapshotMeta(snap, { nativeComparison: widget.nativeComparison });
        section.append(metaWrap);
      }
      return section;
    }

    function renderStockHeatmapWidget(widget) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-chart-card";
      section.dataset.widgetId = widget.id;
      section.dataset.metric = widget.metric;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";
      section.append(head);

      if (state.loading) {
        section.append(renderStateBox("loading"));
        return section;
      }

      const res = state.results[widget.metric];
      if (!res) {
        section.append(renderStateBox("empty"));
        return section;
      }
      section.dataset.status = res.status;
      if (res.status !== "ok" && res.status !== "delayed") {
        section.append(renderStateBox(res.status, res.reason, () => loadActivePanel(), { nativeComparison: widget.nativeComparison }));
        return section;
      }

      if (res.status === "delayed") {
        const delayedBanner = document.createElement("div");
        delayedBanner.className = "hwe-delayed-badge";
        delayedBanner.setAttribute("role", "status");
        delayedBanner.textContent = t("status.delayed") + (res.reason ? " · " + formatReason(state.lang, res.reason) : "");
        section.append(delayedBanner);
      }

      const body = document.createElement("div");
      body.className = "hwe-chart-body";
      section.append(body);

      const viewMode = state.chartViewModes[widget.id] || "chart";
      charts.renderAccessibleStockHeatmap(body, {
        id: widget.id,
        metric: widget.metric,
        title: t(widget.titleKey),
        lang: state.lang,
        viewMode,
        result: res,
        onViewModeChange: mode => { state.chartViewModes[widget.id] = mode; },
        onDrill: (metricId, resultObj) => openDrill(metricId, resultObj),
        onExport: ctx.can_export !== false ? (metricId, snapId) => runExport(metricId, snapId) : null
      });

      if (res.snapshot) {
        const metaWrap = document.createElement("div");
        metaWrap.className = "hwe-widget-footer";
        metaWrap.innerHTML = renderSnapshotMeta(res.snapshot, { nativeComparison: widget.nativeComparison });
        section.append(metaWrap);
      }
      return section;
    }

    function renderDueCalendarWidget(widget) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-chart-card";
      section.dataset.widgetId = widget.id;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";
      section.append(head);

      if (state.loading) {
        section.append(renderStateBox("loading"));
        return section;
      }

      const seriesResults = (widget.series || []).map(s => Object.assign({}, s, {
        result: state.results[s.metric]
      }));
      const usable = seriesResults.filter(s => s.result && (s.result.status === "ok" || s.result.status === "delayed"));
      if (!usable.length) {
        const first = seriesResults[0] && seriesResults[0].result;
        const fallbackStatus = first ? first.status : "empty";
        section.dataset.status = fallbackStatus;
        section.append(renderStateBox(fallbackStatus, first ? first.reason : "", () => loadActivePanel(), { nativeComparison: widget.nativeComparison }));
        return section;
      }

      const hasDelayed = usable.some(s => s.result.status === "delayed");
      section.dataset.status = hasDelayed ? "delayed" : "ok";
      if (hasDelayed) {
        const delayedBanner = document.createElement("div");
        delayedBanner.className = "hwe-delayed-badge";
        delayedBanner.setAttribute("role", "status");
        delayedBanner.textContent = t("status.delayed") + " · " + formatReason(state.lang, "SOURCE_REFRESH_UNCONFIRMED");
        section.append(delayedBanner);
      }

      const body = document.createElement("div");
      body.className = "hwe-chart-body";
      section.append(body);

      const viewMode = state.chartViewModes[widget.id] || "chart";
      charts.renderAccessibleDueCalendar(body, {
        id: widget.id,
        title: t(widget.titleKey),
        lang: state.lang,
        viewMode,
        series: seriesResults,
        onViewModeChange: mode => { state.chartViewModes[widget.id] = mode; },
        onDrill: (metricId, resultObj) => openDrill(metricId, resultObj),
        onExport: ctx.can_export !== false ? (metricId, snapId) => runExport(metricId, snapId) : null
      });

      const snap = usable[0].result.snapshot;
      if (snap) {
        const metaWrap = document.createElement("div");
        metaWrap.className = "hwe-widget-footer";
        metaWrap.innerHTML = renderSnapshotMeta(snap, { nativeComparison: widget.nativeComparison });
        section.append(metaWrap);
      }
      return section;
    }

    function renderQ6PendingGridWidget(widget) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-q6-section";
      section.dataset.widgetId = widget.id;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";
      section.append(head);

      const grid = document.createElement("div");
      grid.className = "hwe-q6-grid";
      for (const item of widget.items || []) {
        const card = document.createElement("article");
        card.className = "hwe-q6-card";
        card.dataset.q6Metric = item.metric;
        const res = state.results[item.metric];
        const status = state.loading ? "loading" : (res ? res.status : "pending_confirmation");
        const reason = res && res.reason ? res.reason : "Q6_FINANCE_APPROVAL_REQUIRED";
        card.dataset.status = status;
        card.innerHTML =
          "<h4>" + esc(t(item.labelKey, item.metric)) + "</h4>" +
          (item.hintKey ? "<p class=\"hwe-muted\">" + esc(t(item.hintKey)) + "</p>" : "");
        card.append(renderStateBox(status, reason));
        grid.append(card);
      }
      section.append(grid);
      return section;
    }

    function renderCellValue(td, row, col, metricId, snapshot, options) {
      const cellOpts = options || {};
      if (!Object.prototype.hasOwnProperty.call(row, col)) {
        td.innerHTML = "<span class=\"hwe-redacted\">" + esc(t("col.redacted")) + "</span>";
        return;
      }
      const docRef = resolveSourceDocument(metricId, row, col);
      if (docRef && (cellOpts.sourceDocLink || cellOpts.voucherLink)) {
        const linkBtn = document.createElement("button");
        linkBtn.type = "button";
        linkBtn.className = "hwe-link-btn hwe-doc-chip";
        linkBtn.textContent = docRef.docname;
        linkBtn.title = docRef.doctype + " · " + docRef.docname;
        linkBtn.dataset.sourceDoc = docRef.docname;
        linkBtn.dataset.sourceDoctype = docRef.doctype;
        linkBtn.onclick = () => {
          if (col === "voucher_no" && cellOpts.voucherLink && dataMode === "native") {
            openNativeDocument(docRef.doctype, docRef.docname);
          } else {
            openSourceDocTrace(docRef, row, metricId, snapshot, cellOpts.fromDrill);
          }
        };
        td.append(linkBtn);
        return;
      }
      if (col === "reason" && row[col]) {
        td.textContent = formatReason(state.lang, row[col]);
      } else if (col === "age_reason" && row[col]) {
        td.textContent = formatReason(state.lang, row[col]);
      } else if (col === "stock_state" && row[col]) {
        td.innerHTML = "<span class=\"hwe-pill hwe-stock-" + esc(row[col]) + "\">" + esc(t("stock_state." + row[col], String(row[col]))) + "</span>";
      } else if (col === "reconciliation_state" && row[col]) {
        td.textContent = t("reconciliation_state." + row[col], String(row[col]));
      } else if (col === "age_bucket") {
        if (row[col] === null || row[col] === undefined) {
          td.innerHTML = "<span class=\"hwe-null-tag\">" + esc(t("meta.null_unconfirmed")) + "</span>";
        } else {
          td.textContent = t("age_bucket." + row[col], String(row[col]));
        }
      } else if (col === "stale") {
        if (row[col] === null || row[col] === undefined) {
          td.innerHTML = "<span class=\"hwe-null-tag\">" + esc(t("meta.null_unconfirmed")) + "</span>";
        } else {
          td.textContent = String(row[col]);
        }
      } else if (col === "difference") {
        if (row[col] === null || row[col] === undefined) {
          td.innerHTML = "<span class=\"hwe-null-tag\">" + esc(t("meta.null_empty")) + "</span>";
        } else {
          const text = String(row[col]);
          td.className = "hwe-num" + (text.startsWith("-") ? " hwe-num-neg" : "");
          td.textContent = text;
        }
      } else if (col === "due_bucket" && row[col]) {
        td.textContent = t("due_bucket." + row[col], String(row[col]));
      } else if (col === "order_fulfillment" && row[col]) {
        td.textContent = t("fulfillment." + row[col], String(row[col]));
      } else if (["qty", "fulfilled", "remaining", "net_amount", "collected", "lead_days", "on_hand", "inbound", "committed", "valuation_rate", "stock_value", "outstanding"].includes(col)) {
        const text = row[col] === null || row[col] === undefined ? "—" : String(row[col]);
        td.className = "hwe-num" + (text.startsWith("-") ? " hwe-num-neg" : "");
        td.textContent = text;
      } else {
        td.textContent = row[col] === null || row[col] === undefined ? "—" : String(row[col]);
      }
    }

    function renderTableWidget(widget) {
      const section = document.createElement("section");
      section.className = "hwe-card hwe-table-card";
      section.dataset.widgetId = widget.id;
      section.dataset.metric = widget.metric;

      const head = document.createElement("div");
      head.className = "hwe-section-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        (widget.descKey ? "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p>" : "") +
        "</div>";

      const baseRes = state.results[widget.metric];
      const res = (widget.autoDrillRows && state.tableDrillResults[widget.metric]) ? state.tableDrillResults[widget.metric] : baseRes;
      if (!state.loading && res && res.snapshot) {
        const actions = document.createElement("div");
        actions.className = "hwe-card-actions";
        const drillBtn = document.createElement("button");
        drillBtn.type = "button";
        drillBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        drillBtn.textContent = t("action.drill");
        drillBtn.dataset.drillMetric = widget.metric;
        drillBtn.onclick = () => openDrill(widget.metric, baseRes || res);
        actions.append(drillBtn);

        if (ctx.can_export !== false) {
          const expBtn = document.createElement("button");
          expBtn.type = "button";
          expBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
          expBtn.textContent = t("action.export");
          expBtn.dataset.exportMetric = widget.metric;
          expBtn.onclick = () => runExport(widget.metric, res.snapshot.snapshot_id);
          actions.append(expBtn);
        }
        head.append(actions);
      }
      section.append(head);

      if (state.loading) {
        section.append(renderStateBox("loading"));
        return section;
      }

      if (!res) {
        section.append(renderStateBox("empty"));
        return section;
      }
      section.dataset.status = res.status;

      if (res.status !== "ok" && res.status !== "delayed") {
        section.append(renderStateBox(res.status, res.reason, () => loadActivePanel(), { nativeComparison: widget.nativeComparison }));
        return section;
      }

      if (widget.noticeKey) {
        const noticeEl = document.createElement("div");
        noticeEl.className = "hwe-policy-note";
        noticeEl.textContent = t(widget.noticeKey);
        section.append(noticeEl);
      }

      if (res.status === "delayed") {
        const delayedBanner = document.createElement("div");
        delayedBanner.className = "hwe-delayed-badge";
        delayedBanner.setAttribute("role", "status");
        delayedBanner.textContent = t("status.delayed") + (res.reason ? " · " + formatReason(state.lang, res.reason) : "");
        section.append(delayedBanner);
      }

      const rows = Array.isArray(res.rows) ? res.rows : [];
      if (!rows.length) {
        section.append(renderStateBox("empty"));
        return section;
      }

      const cols = widget.columns || Object.keys(rows[0]);
      const wrap = document.createElement("div");
      wrap.className = "hwe-table-wrap";
      wrap.setAttribute("tabindex", "0");
      wrap.setAttribute("role", "region");
      wrap.setAttribute("aria-label", t(widget.titleKey));

      const table = document.createElement("table");
      table.className = "hwe-table";
      table.innerHTML =
        "<caption>" + esc(t("table.caption.rows")) + "</caption>" +
        "<thead><tr>" +
        cols.map(c => "<th scope=\"col\">" + esc(t("col." + c, c)) + "</th>").join("") +
        "</tr></thead><tbody></tbody>";

      const tbody = table.querySelector("tbody");
      for (const row of rows) {
        const tr = document.createElement("tr");
        for (const col of cols) {
          const td = document.createElement("td");
          renderCellValue(td, row, col, widget.metric, res.snapshot, {
            voucherLink: Boolean(widget.voucherLink),
            sourceDocLink: Boolean(widget.sourceDocLink),
            fromDrill: false
          });
          tr.append(td);
        }
        tbody.append(tr);
      }
      wrap.append(table);
      section.append(wrap);

      const foot = document.createElement("div");
      foot.className = "hwe-widget-footer";
      if (res.snapshot) {
        const meta = document.createElement("div");
        meta.innerHTML = renderSnapshotMeta(res.snapshot, { nativeComparison: widget.nativeComparison });
        foot.append(meta);
      }
      if (res.next_cursor && !widget.autoDrillRows) {
        const moreBtn = document.createElement("button");
        moreBtn.type = "button";
        moreBtn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
        moreBtn.textContent = t("action.load_more");
        moreBtn.onclick = () => loadTableNextPage(widget.metric);
        foot.append(moreBtn);
      }
      section.append(foot);
      return section;
    }

    function renderSourceDocModal() {
      if (!state.sourceDocTrace) return null;
      const trace = state.sourceDocTrace;
      const backdrop = document.createElement("div");
      backdrop.className = "hwe-modal-backdrop";
      backdrop.dataset.testid = "source-doc-trace";
      backdrop.onclick = e => {
        if (e.target === backdrop) {
          state.sourceDocTrace = null;
          render();
        }
      };

      const dialog = document.createElement("div");
      dialog.className = "hwe-modal hwe-modal-sm";
      dialog.setAttribute("role", "dialog");
      dialog.setAttribute("aria-modal", "true");
      dialog.setAttribute("aria-labelledby", "hwe-source-doc-title");

      const header = document.createElement("div");
      header.className = "hwe-modal-head";
      header.innerHTML =
        "<div><h3 id=\"hwe-source-doc-title\">" + esc(t("source_doc.title")) + " · " + esc(trace.docname) + "</h3>" +
        "<p class=\"hwe-muted\">" + esc(t("source_doc.doctype")) + ": <code>" + esc(trace.doctype) + "</code></p></div>";
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
      closeBtn.textContent = t("action.close");
      closeBtn.onclick = () => {
        state.sourceDocTrace = null;
        render();
      };
      header.append(closeBtn);
      dialog.append(header);

      const retBar = document.createElement("div");
      retBar.className = "hwe-return-strip";
      retBar.dataset.testid = "source-doc-return-path";
      retBar.innerHTML =
        "<span><strong>" + esc(t("source_doc.return_path")) + ":</strong> " +
        esc(trace.panelTitle) + " (<code>" + esc(trace.returnPath) + "</code>)</span>";
      dialog.append(retBar);

      if (trace.snapshot) {
        const meta = document.createElement("div");
        meta.className = "hwe-modal-meta";
        meta.innerHTML = renderSnapshotMeta(trace.snapshot);
        dialog.append(meta);
      }

      const body = document.createElement("div");
      body.className = "hwe-modal-body";
      const note = document.createElement("p");
      note.className = "hwe-muted";
      note.style.marginBottom = "10px";
      note.textContent = dataMode === "native" ? t("source_doc.native_note") : t("source_doc.synthetic_note");
      body.append(note);

      const kvTable = document.createElement("table");
      kvTable.className = "hwe-table";
      kvTable.innerHTML = "<thead><tr><th scope=\"col\">" + esc(t("col.dimension")) + "</th><th scope=\"col\">" + esc(t("col.value")) + "</th></tr></thead><tbody></tbody>";
      const kvBody = kvTable.querySelector("tbody");
      for (const [k, v] of Object.entries(trace.row)) {
        const tr = document.createElement("tr");
        tr.innerHTML = "<td>" + esc(t("col." + k, k)) + "</td><td>" + esc(v === null || v === undefined ? "—" : String(v)) + "</td>";
        kvBody.append(tr);
      }
      const wrap = document.createElement("div");
      wrap.className = "hwe-table-wrap";
      wrap.append(kvTable);
      body.append(wrap);
      dialog.append(body);

      const footer = document.createElement("div");
      footer.className = "hwe-modal-foot";
      if (trace.fromDrill && state.drill) {
        const backDrill = document.createElement("button");
        backDrill.type = "button";
        backDrill.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
        backDrill.textContent = t("nav.return_drill");
        backDrill.dataset.testid = "source-doc-back-drill";
        backDrill.onclick = () => {
          state.sourceDocTrace = null;
          render();
        };
        footer.append(backDrill);
      }
      const backPanel = document.createElement("button");
      backPanel.type = "button";
      backPanel.className = "hwe-btn hwe-btn-primary hwe-btn-sm";
      backPanel.textContent = t("nav.return_panel");
      backPanel.dataset.testid = "source-doc-back-panel";
      backPanel.onclick = () => {
        state.sourceDocTrace = null;
        state.drill = null;
        render();
      };
      footer.append(backPanel);
      if (dataMode === "native") {
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        openBtn.textContent = t("source_doc.open_native");
        openBtn.onclick = () => openNativeDocument(trace.doctype, trace.docname);
        footer.append(openBtn);
      }
      dialog.append(footer);
      backdrop.append(dialog);
      return backdrop;
    }

    function renderDrillModal() {
      if (!state.drill) return null;
      const panel = getActivePanel();
      const returnPath = getPanelReturnPath(panel, dataMode);
      const panelTitle = panel ? t(panel.titleKey, panel.id) : t("app.title");

      const backdrop = document.createElement("div");
      backdrop.className = "hwe-modal-backdrop";
      backdrop.dataset.testid = "drill-modal";
      backdrop.onclick = e => {
        if (e.target === backdrop) {
          state.drill = null;
          render();
        }
      };

      const dialog = document.createElement("div");
      dialog.className = "hwe-modal";
      dialog.setAttribute("role", "dialog");
      dialog.setAttribute("aria-modal", "true");
      dialog.setAttribute("aria-labelledby", "hwe-drill-title");

      const header = document.createElement("div");
      header.className = "hwe-modal-head";
      header.innerHTML =
        "<div><h3 id=\"hwe-drill-title\">" + esc(t("drill.title")) + " · " + esc(t("metric." + state.drill.metric, state.drill.metric)) + "</h3>" +
        "<p class=\"hwe-muted\">" + esc(t("meta.snapshot")) + ": <code>" + esc(state.drill.snapshot.snapshot_id) + "</code></p></div>";
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
      closeBtn.textContent = t("action.close");
      closeBtn.dataset.testid = "drill-close";
      closeBtn.onclick = () => {
        state.drill = null;
        render();
      };
      header.append(closeBtn);
      dialog.append(header);

      const retBar = document.createElement("div");
      retBar.className = "hwe-return-strip";
      retBar.dataset.testid = "drill-return-path";
      retBar.innerHTML =
        "<span><strong>" + esc(t("nav.return_path")) + ":</strong> " +
        esc(panelTitle) + " (<code>" + esc(returnPath) + "</code>) › " +
        esc(t("metric." + state.drill.metric, state.drill.metric)) + "</span>";
      const retBtn = document.createElement("button");
      retBtn.type = "button";
      retBtn.className = "hwe-link-btn";
      retBtn.textContent = t("nav.return_panel");
      retBtn.dataset.testid = "drill-return-panel";
      retBtn.onclick = () => {
        state.drill = null;
        render();
      };
      retBar.append(retBtn);
      dialog.append(retBar);

      const meta = document.createElement("div");
      meta.className = "hwe-modal-meta";
      meta.innerHTML = renderSnapshotMeta(state.drill.snapshot);
      dialog.append(meta);

      const body = document.createElement("div");
      body.className = "hwe-modal-body";
      if (state.drill.loading && !state.drill.rows.length) {
        body.append(renderStateBox("loading"));
      } else if (state.drill.result && state.drill.result.status !== "ok" && state.drill.result.status !== "delayed") {
        body.append(renderStateBox(state.drill.result.status, state.drill.result.reason, () => {
          state.drill = null;
          loadActivePanel();
        }));
      } else if (!state.drill.rows.length) {
        body.append(renderStateBox("empty"));
      } else {
        const columns = Array.from(new Set(state.drill.rows.flatMap(r => Object.keys(r))));
        const summaryLine = document.createElement("div");
        summaryLine.className = "hwe-drill-summary";
        summaryLine.textContent = t("drill.rows_count") + ": " + state.drill.rows.length + " · " + t("drill.source_docs_hint");
        body.append(summaryLine);

        const wrap = document.createElement("div");
        wrap.className = "hwe-table-wrap";
        wrap.setAttribute("tabindex", "0");
        const table = document.createElement("table");
        table.className = "hwe-table";
        table.innerHTML =
          "<thead><tr>" +
          columns.map(c => "<th scope=\"col\">" + esc(t("col." + c, c)) + "</th>").join("") +
          "</tr></thead><tbody></tbody>";
        const tbody = table.querySelector("tbody");
        for (const row of state.drill.rows) {
          const tr = document.createElement("tr");
          for (const col of columns) {
            const td = document.createElement("td");
            renderCellValue(td, row, col, state.drill.metric, state.drill.snapshot, {
              voucherLink: true,
              sourceDocLink: true,
              fromDrill: true
            });
            tr.append(td);
          }
          tbody.append(tr);
        }
        wrap.append(table);
        body.append(wrap);
      }

      if (state.drill.exportMessage) {
        const msg = document.createElement("div");
        msg.className = state.drill.exportError ? "hwe-inline-error" : "hwe-inline-ok";
        msg.setAttribute("role", "status");
        msg.textContent = state.drill.exportMessage;
        body.append(msg);
      }
      dialog.append(body);

      const footer = document.createElement("div");
      footer.className = "hwe-modal-foot";
      if (state.drill.next_cursor) {
        const moreBtn = document.createElement("button");
        moreBtn.type = "button";
        moreBtn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
        moreBtn.textContent = t("action.load_more");
        moreBtn.disabled = state.drill.loading;
        moreBtn.onclick = () => loadMoreDrill();
        footer.append(moreBtn);
      }
      if (ctx.can_export !== false) {
        const expBtn = document.createElement("button");
        expBtn.type = "button";
        expBtn.className = "hwe-btn hwe-btn-primary hwe-btn-sm";
        expBtn.textContent = t("action.export");
        expBtn.dataset.testid = "drill-export";
        expBtn.onclick = () => runExport(state.drill.metric, state.drill.snapshot.snapshot_id);
        footer.append(expBtn);
      }
      dialog.append(footer);
      backdrop.append(dialog);
      return backdrop;
    }

    function getRealtimeSnapshotTimestamps() {
      let latestSource = null;
      let latestCaptured = null;
      for (const res of Object.values(state.results || {})) {
        const snap = res && res.snapshot;
        if (!snap) continue;
        if (snap.source_updated_at && (!latestSource || snap.source_updated_at > latestSource)) {
          latestSource = snap.source_updated_at;
        }
        if (snap.captured_at && (!latestCaptured || snap.captured_at > latestCaptured)) {
          latestCaptured = snap.captured_at;
        }
      }
      return { sourceUpdatedAt: latestSource, snapshotCapturedAt: latestCaptured };
    }

    function getRealtimeRowsForMetric(metricId) {
      const drilled = state.tableDrillResults && state.tableDrillResults[metricId];
      if (drilled && Array.isArray(drilled.rows) && drilled.rows.length) return drilled.rows;
      const base = state.results && state.results[metricId];
      if (base && Array.isArray(base.rows)) return base.rows;
      return [];
    }

    function buildRealtimeTodoItems() {
      if (state.rtRevoked) return [];
      const items = [];
      const perms = (state.rtActions && state.rtActions.permissions) || {};
      const triageStates = (state.rtActions && state.rtActions.states) || {};

      function sourceKindForMetric(metricId) {
        const res = state.results[metricId];
        if (res && res.snapshot && reports.isNativeSource(res.snapshot.source)) return "native_ledger";
        if (dataMode === "native" && nativeMetrics.has(metricId)) return "native_ledger";
        return "synthetic";
      }

      // 1. Pending Approval (待审批)
      if (perms.pending_approval && perms.pending_approval.view) {
        const nativeWf = (state.rtActions && state.rtActions.native_workflow_actions) || [];
        for (const wf of nativeWf) {
          items.push({
            item_id: wf.id,
            category: "pending_approval",
            metric: "native.workflow_action",
            sourceKind: "native_workflow",
            docType: wf.reference_doctype,
            docName: wf.reference_name,
            summary: (wf.reference_doctype || "Workflow Action") + " · " + (wf.reference_name || wf.id) + (wf.workflow_state ? " (" + wf.workflow_state + ")" : ""),
            scopeLabel: wf.modified || "—",
            scope: {},
            triage: triageStates[wf.id] || null,
            nativeApprovalOnly: true
          });
        }
        if (allowedDomainsSet.has("management") && dataMode === "synthetic") {
          for (const row of getRealtimeRowsForMetric("management.sales_drafts")) {
            const id = String(row.id || row.order_id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "pending_approval",
              metric: "management.sales_drafts",
              sourceKind: "synthetic",
              docType: "Sales Order",
              docName: String(row.order_id || id),
              summary: "销售草稿 " + (row.order_id || id) + (row.item ? " · " + row.item : "") + (row.qty ? " × " + row.qty + " " + (row.uom || "") : ""),
              scopeLabel: [row.company, row.warehouse, row.customer].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", warehouse: row.warehouse || "", customer: row.customer || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
        if (allowedDomainsSet.has("commerce") && dataMode === "synthetic") {
          for (const row of getRealtimeRowsForMetric("commerce.pending_acceptance")) {
            const id = String(row.id || row.order_id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "pending_approval",
              metric: "commerce.pending_acceptance",
              sourceKind: "synthetic",
              docType: "Channel Order",
              docName: String(row.order_id || id),
              summary: "渠道待接单 " + (row.order_id || id) + " · " + (row.channel || "B2B"),
              scopeLabel: [row.company, row.channel, row.warehouse].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", channel: row.channel || "", warehouse: row.warehouse || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
      }

      // 2. Pending Delivery (待交)
      if (perms.pending_delivery && perms.pending_delivery.view) {
        if (allowedDomainsSet.has("sales") && dataMode === "synthetic") {
          for (const row of getRealtimeRowsForMetric("sales.open_quantity")) {
            const id = String(row.id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "pending_delivery",
              metric: "sales.open_quantity",
              sourceKind: "synthetic",
              docType: "Sales Order",
              docName: String(row.order_id || id),
              summary: "待交订单 " + (row.order_id || id) + " · " + (row.item || "") + " 残量 " + (row.remaining || row.qty || "0") + " " + (row.uom || "") + (row.order_fulfillment ? " (" + t("fulfillment." + row.order_fulfillment, row.order_fulfillment) + ")" : ""),
              scopeLabel: [row.company, row.warehouse, row.customer].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", warehouse: row.warehouse || "", customer: row.customer || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
        if (allowedDomainsSet.has("purchase") && !allowedDomainsSet.has("sales") && dataMode === "synthetic") {
          for (const row of getRealtimeRowsForMetric("purchase.exceptions")) {
            const id = String(row.id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "pending_delivery",
              metric: "purchase.exceptions",
              sourceKind: "synthetic",
              docType: "Purchase Order",
              docName: String(row.order_id || id),
              summary: "采购待到货 " + (row.order_id || id) + " · " + (row.item || "") + " 残量 " + (row.remaining || "0") + " " + (row.uom || "") + (row.due_bucket ? " [" + t("due_bucket." + row.due_bucket, row.due_bucket) + "]" : ""),
              scopeLabel: [row.company, row.warehouse, row.supplier].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", warehouse: row.warehouse || "", supplier: row.supplier || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
        if (allowedDomainsSet.has("commerce") && dataMode === "synthetic") {
          for (const row of getRealtimeRowsForMetric("commerce.pending_dispatch")) {
            const id = String(row.id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "pending_delivery",
              metric: "commerce.pending_dispatch",
              sourceKind: "synthetic",
              docType: "Channel Order",
              docName: String(row.order_id || id),
              summary: "渠道待发货 " + (row.order_id || id) + " · " + (row.channel || "B2B"),
              scopeLabel: [row.company, row.channel, row.warehouse].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", channel: row.channel || "", warehouse: row.warehouse || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
      }

      // 3. Low Stock & Live Movements (低库存与实时库存流水)
      if (perms.low_stock && perms.low_stock.view && allowedDomainsSet.has("warehouse")) {
        if (dataMode === "synthetic") {
          for (const row of getRealtimeRowsForMetric("warehouse.low_stock")) {
            const id = String(row.id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "low_stock",
              metric: "warehouse.low_stock",
              sourceKind: "synthetic",
              docType: "Item",
              docName: String(row.item || id),
              summary: "低库存预警 " + (row.item || id) + " · 现存 " + (row.on_hand || "0") + " " + (row.uom || "") + " (" + t("stock_state." + (row.stock_state || "low"), row.stock_state || "low") + ")",
              scopeLabel: [row.company, row.warehouse].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", warehouse: row.warehouse || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
        // Include live Stock Ledger entries (native ERPNext or synthetic outbox) so operators can confirm/triage live stock alerts
        const moveRows = getRealtimeRowsForMetric("warehouse.movements");
        const moveSource = sourceKindForMetric("warehouse.movements");
        for (const row of moveRows.slice(0, 12)) {
          const id = String(row.id || "");
          if (!id) continue;
          items.push({
            item_id: id,
            category: "low_stock",
            metric: "warehouse.movements",
            sourceKind: moveSource,
            docType: String(row.voucher_type || "Stock Entry"),
            docName: String(row.voucher_no || id),
            summary: (moveSource === "native_ledger" ? "原生库存流水 " : "实时库存流水 ") + (row.item || "") + " 变动 " + (row.qty || "0") + " " + (row.uom || "") + (row.voucher_no ? " · " + row.voucher_no : ""),
            scopeLabel: [row.company, row.warehouse].filter(Boolean).join(" / ") || "—",
            scope: { company: row.company || "", warehouse: row.warehouse || "" },
            triage: triageStates[id] || null,
            row
          });
        }
      }

      // 4. Sync Failures & Exceptions (同步失败 / 异常)
      if (perms.sync_failure && perms.sync_failure.view && dataMode === "synthetic") {
        if (allowedDomainsSet.has("commerce")) {
          for (const row of getRealtimeRowsForMetric("commerce.alerts")) {
            const id = String(row.id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "sync_failure",
              metric: "commerce.alerts",
              sourceKind: "synthetic",
              docType: "Channel Sync",
              docName: String(row.operation_id || id),
              summary: "渠道同步告警 " + (row.operation_id || id) + " · " + (row.state || "failed") + (row.reason ? " (" + row.reason + ")" : ""),
              scopeLabel: [row.company, row.channel].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", channel: row.channel || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
        if (allowedDomainsSet.has("management")) {
          for (const row of getRealtimeRowsForMetric("management.exceptions")) {
            const id = String(row.id || "");
            if (!id) continue;
            items.push({
              item_id: id,
              category: "sync_failure",
              metric: "management.exceptions",
              sourceKind: "synthetic",
              docType: "Exception",
              docName: id,
              summary: "经营异常待办 " + id + (row.reason ? " · " + row.reason : ""),
              scopeLabel: [row.company, row.warehouse].filter(Boolean).join(" / ") || "—",
              scope: { company: row.company || "", warehouse: row.warehouse || "" },
              triage: triageStates[id] || null,
              row
            });
          }
        }
      }
      return items;
    }

    function renderRealtimeBanner(panel) {
      const rt = state.rtStatus || {
        connectionState: "connecting",
        freshnessState: "fresh",
        lastConfirmedAt: null,
        pollSeconds: ctx.realtime_poll_seconds || 30,
        staleSeconds: ctx.realtime_stale_seconds || 60,
        staleElapsedSeconds: 0,
        retainedSnapshot: false,
        revokedReason: state.rtRevoked,
        refreshCount: 0,
        degradedPollCount: 0,
        reconnectCount: 0,
        activeStreamCount: 0,
        recoveryLog: []
      };
      const ts = getRealtimeSnapshotTimestamps();
      const box = document.createElement("section");
      box.className = "hwe-rt-bar hwe-rt-conn-" + rt.connectionState + " hwe-rt-fresh-" + rt.freshnessState;
      box.setAttribute("role", "region");
      box.setAttribute("aria-label", t("rt.status.region"));
      box.dataset.testid = "rt-status-bar";
      box.dataset.connectionState = rt.connectionState;
      box.dataset.freshnessState = rt.freshnessState;

      const topRow = document.createElement("div");
      topRow.className = "hwe-rt-top";

      const pills = document.createElement("div");
      pills.className = "hwe-rt-pills";

      const connPill = document.createElement("span");
      connPill.className = "hwe-rt-pill hwe-rt-pill-" + rt.connectionState;
      connPill.dataset.testid = "rt-connection-status";
      connPill.setAttribute("role", "status");
      connPill.textContent = t("rt.conn." + rt.connectionState, rt.connectionState);
      pills.append(connPill);

      const freshPill = document.createElement("span");
      freshPill.className = "hwe-rt-pill hwe-rt-fresh-pill-" + rt.freshnessState;
      freshPill.dataset.testid = "rt-freshness-status";
      freshPill.textContent = t("rt.fresh." + rt.freshnessState, rt.freshnessState) +
        (rt.freshnessState === "delayed" && rt.staleElapsedSeconds ? " (" + rt.staleElapsedSeconds + "s)" : "");
      pills.append(freshPill);

      const sourceBadges = document.createElement("div");
      sourceBadges.className = "hwe-rt-sources";
      sourceBadges.dataset.testid = "rt-source-badges";
      if (dataMode === "native") {
        const b1 = document.createElement("span");
        b1.className = "hwe-source-badge hwe-source-native";
        b1.textContent = t("rt.source.native_ledger");
        sourceBadges.append(b1);
        const b2 = document.createElement("span");
        b2.className = "hwe-source-badge hwe-source-synthetic";
        b2.textContent = t("rt.source.synthetic");
        sourceBadges.append(b2);
      } else {
        const bSyn = document.createElement("span");
        bSyn.className = "hwe-source-badge hwe-source-synthetic";
        bSyn.textContent = t("rt.source.synthetic");
        sourceBadges.append(bSyn);
      }
      pills.append(sourceBadges);

      const actions = document.createElement("div");
      actions.className = "hwe-rt-actions";

      const confirmBtn = document.createElement("button");
      confirmBtn.type = "button";
      confirmBtn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
      confirmBtn.dataset.testid = "rt-manual-refresh";
      confirmBtn.textContent = t("rt.btn.refresh");
      confirmBtn.disabled = rt.connectionState === "revoked";
      confirmBtn.onclick = () => {
        if (state.rtManager) state.rtManager.confirmNow();
        else loadActivePanel();
      };
      actions.append(confirmBtn);

      const reconnBtn = document.createElement("button");
      reconnBtn.type = "button";
      reconnBtn.className = "hwe-btn hwe-btn-primary hwe-btn-sm";
      reconnBtn.dataset.testid = "rt-reconnect-btn";
      reconnBtn.textContent = t("rt.btn.reconnect");
      reconnBtn.onclick = () => {
        if (state.rtManager) state.rtManager.reconnect();
        else startRealtimeForPanel(panel);
      };
      actions.append(reconnBtn);

      topRow.append(pills, actions);
      box.append(topRow);

      // Three explicit timestamps + cadence stats
      const tsRow = document.createElement("div");
      tsRow.className = "hwe-rt-timestamps";
      tsRow.dataset.testid = "rt-timestamps";
      tsRow.innerHTML =
        "<span data-testid=\"rt-last-confirmed-at\">" + esc(t("rt.ts.confirmed")) + ": <b>" + esc(rt.lastConfirmedAt || t("rt.ts.none")) + "</b></span>" +
        "<span data-testid=\"rt-source-updated-at\">" + esc(t("rt.ts.source")) + ": <b>" + esc(ts.sourceUpdatedAt || "—") + "</b></span>" +
        "<span data-testid=\"rt-snapshot-captured-at\">" + esc(t("rt.ts.captured")) + ": <b>" + esc(ts.snapshotCapturedAt || "—") + "</b></span>" +
        "<span data-testid=\"rt-cadence-meta\">" +
          esc(t("rt.cadence.prefix")) + ": " + esc(rt.pollSeconds) + "s · " +
          esc(t("rt.cadence.stale")) + ": " + esc(rt.staleSeconds) + "s · " +
          esc(t("rt.cadence.refreshes")) + ": " + esc(rt.refreshCount) +
          (rt.degradedPollCount ? " · " + esc(t("rt.cadence.degraded")) + ": " + esc(rt.degradedPollCount) : "") +
        "</span>";
      box.append(tsRow);

      if (rt.retainedSnapshot || rt.connectionState === "degraded_polling") {
        const retBanner = document.createElement("div");
        retBanner.className = "hwe-delayed-badge";
        retBanner.dataset.testid = "rt-retained-banner";
        retBanner.setAttribute("role", "status");
        retBanner.textContent = t("rt.retained.banner");
        box.append(retBanner);
      }

      // Data recovery process log
      const logWrap = document.createElement("details");
      logWrap.className = "hwe-rt-log-wrap";
      logWrap.dataset.testid = "rt-recovery-log";
      if (rt.connectionState === "degraded_polling" || rt.connectionState === "recovering" || rt.freshnessState === "delayed" || rt.reconnectCount > 0) {
        logWrap.open = true;
      }
      const logSum = document.createElement("summary");
      logSum.textContent = t("rt.recovery.title") + " (" + (rt.recoveryLog ? rt.recoveryLog.length : 0) + ")";
      logWrap.append(logSum);
      const logList = document.createElement("ul");
      logList.className = "hwe-rt-log-list";
      if (!rt.recoveryLog || !rt.recoveryLog.length) {
        const li = document.createElement("li");
        li.textContent = t("rt.recovery.empty");
        logList.append(li);
      } else {
        for (const entry of rt.recoveryLog.slice(0, 8)) {
          const li = document.createElement("li");
          li.dataset.recoveryEvent = entry.event;
          li.innerHTML =
            "<code>" + esc(entry.at) + "</code> " +
            "<span>" + esc(t("rt.recovery.ev." + entry.event, entry.event)) + "</span>" +
            (entry.detail ? " <small class=\"hwe-muted\">(" + esc(entry.detail) + ")</small>" : "");
          logList.append(li);
        }
      }
      logWrap.append(logList);
      box.append(logWrap);
      return box;
    }

    function renderRealtimeSummaryGrid() {
      const grid = document.createElement("section");
      grid.className = "hwe-kpi-grid hwe-rt-kpi-grid";
      grid.dataset.testid = "rt-summary-grid";
      const perms = (state.rtActions && state.rtActions.permissions) || {};
      const nativeWf = (state.rtActions && state.rtActions.native_workflow_actions) || [];

      const categories = [
        {
          id: "pending_approval",
          titleKey: "rt.cat.pending_approval",
          hintKey: "rt.cat.pending_approval.hint",
          resolve: () => {
            if (dataMode === "native") {
              if (perms.pending_approval && perms.pending_approval.view) {
                return { status: "ok", value: String(nativeWf.length), unit: t("unit.count"), sourceTag: t("rt.source.native_workflow"), metric: null };
              }
              return { status: "no_permission", reason: "ROLE_DOMAIN_DENIED" };
            }
            if (allowedDomainsSet.has("management")) {
              const r = state.results["management.sales_drafts"];
              return { status: r ? r.status : "loading", value: r && r.value != null ? String(r.value) : "0", unit: t("unit.count"), sourceTag: t("rt.source.synthetic"), metric: "management.sales_drafts", result: r };
            }
            if (allowedDomainsSet.has("commerce")) {
              const r = state.results["commerce.pending_acceptance"];
              return { status: r ? r.status : "loading", value: r && r.value != null ? String(r.value) : "0", unit: t("unit.count"), sourceTag: t("rt.source.synthetic"), metric: "commerce.pending_acceptance", result: r };
            }
            return { status: "no_permission", reason: "ROLE_DOMAIN_DENIED" };
          }
        },
        {
          id: "pending_delivery",
          titleKey: "rt.cat.pending_delivery",
          hintKey: "rt.cat.pending_delivery.hint",
          resolve: () => {
            if (dataMode === "native") {
              if (perms.pending_delivery && perms.pending_delivery.view) {
                return { status: "synthetic_only", reason: "SYNTHETIC_ONLY_IN_NATIVE_MODE", sourceTag: t("rt.source.synthetic") };
              }
              return { status: "no_permission", reason: "ROLE_DOMAIN_DENIED" };
            }
            if (allowedDomainsSet.has("sales")) {
              const r = state.results["sales.open_quantity"];
              const drilled = getRealtimeRowsForMetric("sales.open_quantity");
              const grouped = r && Array.isArray(r.value) ? reports.summarizeGroupedValue(r.value, "uom") : [];
              const extra = grouped.map(g => g.value + " " + g.unit).join(" / ");
              return { status: r ? r.status : "loading", value: String(drilled.length), unit: t("unit.rows"), extra, sourceTag: t("rt.source.synthetic"), metric: "sales.open_quantity", result: r };
            }
            if (allowedDomainsSet.has("purchase")) {
              const r = state.results["purchase.exceptions"];
              return { status: r ? r.status : "loading", value: String((r && r.rows ? r.rows.length : 0)), unit: t("unit.rows"), sourceTag: t("rt.source.synthetic"), metric: "purchase.exceptions", result: r };
            }
            if (allowedDomainsSet.has("commerce")) {
              const r = state.results["commerce.pending_dispatch"];
              return { status: r ? r.status : "loading", value: r && r.value != null ? String(r.value) : "0", unit: t("unit.count"), sourceTag: t("rt.source.synthetic"), metric: "commerce.pending_dispatch", result: r };
            }
            return { status: "no_permission", reason: "ROLE_DOMAIN_DENIED" };
          }
        },
        {
          id: "low_stock",
          titleKey: "rt.cat.low_stock",
          hintKey: "rt.cat.low_stock.hint",
          resolve: () => {
            if (!allowedDomainsSet.has("warehouse")) {
              return { status: "no_permission", reason: "ROLE_DOMAIN_DENIED" };
            }
            if (dataMode === "native") {
              const m = state.results["warehouse.movements"];
              return {
                status: m ? m.status : "loading",
                value: String(m && Array.isArray(m.rows) ? m.rows.length : 0),
                unit: t("unit.rows"),
                extra: t("rt.cat.live_movements"),
                sourceTag: t("rt.source.native_ledger"),
                metric: "warehouse.movements",
                result: m
              };
            }
            const low = state.results["warehouse.low_stock"];
            const move = state.results["warehouse.movements"];
            return {
              status: low ? low.status : "loading",
              value: String(low && Array.isArray(low.rows) ? low.rows.length : 0),
              unit: t("unit.rows"),
              extra: move && Array.isArray(move.rows) ? (t("rt.cat.live_movements") + ": " + move.rows.length) : "",
              sourceTag: t("rt.source.synthetic"),
              metric: "warehouse.low_stock",
              result: low
            };
          }
        },
        {
          id: "sync_failure",
          titleKey: "rt.cat.sync_failure",
          hintKey: "rt.cat.sync_failure.hint",
          resolve: () => {
            if (dataMode === "native") {
              return { status: "synthetic_only", reason: "SYNTHETIC_ONLY_IN_NATIVE_MODE", sourceTag: t("rt.source.synthetic") };
            }
            if (allowedDomainsSet.has("commerce")) {
              const alerts = state.results["commerce.alerts"];
              const backlog = state.results["commerce.sync_backlog"];
              return {
                status: alerts ? alerts.status : "loading",
                value: String(alerts && Array.isArray(alerts.rows) ? alerts.rows.length : 0),
                unit: t("unit.rows"),
                extra: backlog && backlog.value != null ? ("积压: " + backlog.value) : "",
                sourceTag: t("rt.source.synthetic"),
                metric: "commerce.alerts",
                result: alerts
              };
            }
            if (allowedDomainsSet.has("management")) {
              const ex = state.results["management.exceptions"];
              return {
                status: ex ? ex.status : "loading",
                value: String(ex && Array.isArray(ex.rows) ? ex.rows.length : 0),
                unit: t("unit.rows"),
                sourceTag: t("rt.source.synthetic"),
                metric: "management.exceptions",
                result: ex
              };
            }
            return { status: "no_permission", reason: "ROLE_DOMAIN_DENIED" };
          }
        }
      ];

      for (const cat of categories) {
        const info = cat.resolve();
        const card = document.createElement("article");
        card.className = "hwe-card hwe-kpi-card" + (state.rtCategoryFilter === cat.id ? " hwe-rt-card-active" : "");
        card.dataset.rtCategoryCard = cat.id;
        card.dataset.status = info.status;

        const head = document.createElement("div");
        head.className = "hwe-kpi-head";
        const title = document.createElement("h3");
        title.textContent = t(cat.titleKey);
        head.append(title);
        if (info.sourceTag) {
          const badge = document.createElement("span");
          badge.className = "hwe-badge " + (info.sourceTag === t("rt.source.native_ledger") || info.sourceTag === t("rt.source.native_workflow") ? "hwe-source-native" : "hwe-source-synthetic");
          badge.textContent = info.sourceTag;
          head.append(badge);
        }
        card.append(head);

        const hint = document.createElement("p");
        hint.className = "hwe-kpi-hint";
        hint.textContent = t(cat.hintKey);
        card.append(hint);

        if (state.loading && info.status === "loading") {
          card.append(renderStateBox("loading"));
        } else if (info.status === "ok" || info.status === "delayed") {
          const valRow = document.createElement("div");
          valRow.className = "hwe-kpi-values";
          valRow.innerHTML =
            "<div class=\"hwe-kpi-val-item\"><strong class=\"hwe-kpi-num\" data-rt-count=\"" + esc(cat.id) + "\">" + esc(info.value) + "</strong>" +
            "<span class=\"hwe-kpi-unit\">" + esc(info.unit || "") + "</span></div>";
          card.append(valRow);
          if (info.extra) {
            const sub = document.createElement("div");
            sub.className = "hwe-muted hwe-rt-card-extra";
            sub.textContent = info.extra;
            card.append(sub);
          }
          const foot = document.createElement("div");
          foot.className = "hwe-kpi-foot";
          const filterBtn = document.createElement("button");
          filterBtn.type = "button";
          filterBtn.className = "hwe-link-btn";
          filterBtn.dataset.rtFilterCategory = cat.id;
          filterBtn.textContent = state.rtCategoryFilter === cat.id ? t("rt.cat.all") : t(cat.titleKey);
          filterBtn.onclick = () => {
            state.rtCategoryFilter = state.rtCategoryFilter === cat.id ? "all" : cat.id;
            render();
          };
          foot.append(filterBtn);
          if (info.metric && info.result && info.result.snapshot) {
            const drillBtn = document.createElement("button");
            drillBtn.type = "button";
            drillBtn.className = "hwe-link-btn";
            drillBtn.dataset.drillMetric = info.metric;
            drillBtn.textContent = t("action.drill");
            drillBtn.onclick = () => openDrill(info.metric, info.result);
            foot.append(drillBtn);
          }
          card.append(foot);
        } else {
          card.append(renderStateBox(info.status, info.reason));
        }
        grid.append(card);
      }

      // Always display a dedicated Live Stock Movements KPI card for warehouse/management roles
      if (allowedDomainsSet.has("warehouse")) {
        const mRes = state.results["warehouse.movements"];
        const mCard = document.createElement("article");
        mCard.className = "hwe-card hwe-kpi-card";
        mCard.dataset.rtCategoryCard = "live_movements";
        mCard.dataset.widgetId = "kpi-rt-movements";
        mCard.dataset.status = mRes ? mRes.status : (state.loading ? "loading" : "empty");
        const isNativeMov = Boolean(mRes && mRes.snapshot && reports.isNativeSource(mRes.snapshot.source)) || dataMode === "native";
        const mHead = document.createElement("div");
        mHead.className = "hwe-kpi-head";
        mHead.innerHTML =
          "<h3>" + esc(t("rt.cat.live_movements")) + "</h3>" +
          "<span class=\"hwe-badge " + (isNativeMov ? "hwe-source-native" : "hwe-source-synthetic") + "\">" +
          esc(isNativeMov ? t("rt.source.native_ledger") : t("rt.source.synthetic")) + "</span>";
        mCard.append(mHead);
        if (state.loading && !mRes) {
          mCard.append(renderStateBox("loading"));
        } else if (mRes && (mRes.status === "ok" || mRes.status === "delayed")) {
          const count = Array.isArray(mRes.rows) ? String(mRes.rows.length) : "0";
          const valRow = document.createElement("div");
          valRow.className = "hwe-kpi-values";
          valRow.innerHTML = "<div class=\"hwe-kpi-val-item\"><strong class=\"hwe-kpi-num\" data-rt-count=\"live_movements\">" + esc(count) + "</strong><span class=\"hwe-kpi-unit\">" + esc(t("unit.rows")) + "</span></div>";
          mCard.append(valRow);
          if (mRes.snapshot) {
            const foot = document.createElement("div");
            foot.className = "hwe-kpi-foot";
            const dBtn = document.createElement("button");
            dBtn.type = "button";
            dBtn.className = "hwe-link-btn";
            dBtn.dataset.drillMetric = "warehouse.movements";
            dBtn.textContent = t("action.drill");
            dBtn.onclick = () => openDrill("warehouse.movements", mRes);
            foot.append(dBtn);
            mCard.append(foot);
          }
        } else {
          mCard.append(renderStateBox(mRes ? mRes.status : "empty", mRes && mRes.reason));
        }
        grid.append(mCard);
      }

      return grid;
    }

    function renderRealtimeTodoList(widget) {
      const card = document.createElement("section");
      card.className = "hwe-card hwe-table-card";
      card.dataset.widgetId = widget.id;
      card.dataset.testid = "rt-todo-list";

      const head = document.createElement("div");
      head.className = "hwe-widget-head";
      head.innerHTML =
        "<div><h3>" + esc(t(widget.titleKey)) + "</h3>" +
        "<p class=\"hwe-muted\">" + esc(t(widget.descKey)) + "</p></div>";
      card.append(head);

      // Category filter pills
      const allItems = buildRealtimeTodoItems();
      const filterBar = document.createElement("div");
      filterBar.className = "hwe-rt-filter-pills";
      const tabs = ["all", "pending_approval", "pending_delivery", "low_stock", "sync_failure"];
      for (const tabKey of tabs) {
        const count = tabKey === "all" ? allItems.length : allItems.filter(i => i.category === tabKey).length;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hwe-seg-btn" + (state.rtCategoryFilter === tabKey ? " active" : "");
        btn.dataset.rtTodoTab = tabKey;
        btn.textContent = t("rt.cat." + tabKey) + " (" + count + ")";
        btn.onclick = () => {
          state.rtCategoryFilter = tabKey;
          render();
        };
        filterBar.append(btn);
      }
      card.append(filterBar);

      if (state.rtActionFeedback) {
        const fb = document.createElement("div");
        fb.className = state.rtActionFeedback.ok ? "hwe-inline-ok" : "hwe-inline-error";
        fb.dataset.testid = "rt-action-feedback";
        fb.setAttribute("role", state.rtActionFeedback.ok ? "status" : "alert");
        fb.textContent = state.rtActionFeedback.message;
        card.append(fb);
      }

      const visibleItems = state.rtCategoryFilter === "all"
        ? allItems
        : allItems.filter(i => i.category === state.rtCategoryFilter);

      if (!visibleItems.length) {
        const empty = document.createElement("div");
        empty.className = "hwe-state-box hwe-state-empty";
        empty.dataset.testid = "rt-todo-empty";
        empty.textContent = t("rt.todo.empty");
        card.append(empty);
        return card;
      }

      const perms = (state.rtActions && state.rtActions.permissions) || {};
      const assignees = (state.rtActions && Array.isArray(state.rtActions.assignees) && state.rtActions.assignees.length)
        ? state.rtActions.assignees
        : ["ops-lead@synthetic.invalid"];

      const wrap = document.createElement("div");
      wrap.className = "hwe-table-wrap";
      wrap.tabIndex = 0;

      const table = document.createElement("table");
      table.className = "hwe-table hwe-rt-todo-table";
      const thead = document.createElement("thead");
      const htr = document.createElement("tr");
      for (const colKey of ["category", "item", "source", "summary", "scope", "status", "actions"]) {
        const th = document.createElement("th");
        th.textContent = t("rt.todo.col." + colKey);
        htr.append(th);
      }
      thead.append(htr);
      table.append(thead);

      const tbody = document.createElement("tbody");
      for (const item of visibleItems) {
        const tr = document.createElement("tr");
        tr.dataset.rtTodoItem = item.item_id;
        tr.dataset.rtTodoCategory = item.category;

        const tdCat = document.createElement("td");
        const catChip = document.createElement("span");
        catChip.className = "hwe-badge hwe-rt-cat-chip-" + item.category;
        catChip.textContent = t("rt.cat." + item.category);
        tdCat.append(catChip);
        tr.append(tdCat);

        const tdItem = document.createElement("td");
        const docBtn = document.createElement("button");
        docBtn.type = "button";
        docBtn.className = "hwe-link-btn hwe-doc-chip";
        docBtn.textContent = item.docName || item.item_id;
        docBtn.onclick = () => {
          if (item.nativeApprovalOnly && dataMode === "native" && typeof opts.navigateToDoc === "function" && item.docType && item.docName) {
            opts.navigateToDoc(item.docType, item.docName, "/desk/hardware-workbench?panel=realtime_workbench");
          } else if (item.row) {
            state.sourceDocTrace = {
              doctype: item.docType || "Document",
              docname: item.docName || item.item_id,
              metric: item.metric,
              row: item.row,
              returnPath: getPanelReturnPath(getActivePanel(), dataMode)
            };
            render();
          }
        };
        tdItem.append(docBtn);
        tr.append(tdItem);

        const tdSrc = document.createElement("td");
        const srcBadge = document.createElement("span");
        const isNativeItem = item.sourceKind === "native_ledger" || item.sourceKind === "native_workflow";
        srcBadge.className = "hwe-badge " + (isNativeItem ? "hwe-source-native" : "hwe-source-synthetic");
        srcBadge.textContent = item.sourceKind === "native_ledger"
          ? t("rt.source.native_ledger")
          : item.sourceKind === "native_workflow"
            ? t("rt.source.native_workflow")
            : t("rt.source.synthetic");
        tdSrc.append(srcBadge);
        tr.append(tdSrc);

        const tdSum = document.createElement("td");
        tdSum.textContent = item.summary;
        tr.append(tdSum);

        const tdScope = document.createElement("td");
        tdScope.textContent = item.scopeLabel;
        tr.append(tdScope);

        const tdStatus = document.createElement("td");
        const triage = item.triage;
        const stKey = triage && triage.status ? triage.status : "open";
        const stChip = document.createElement("span");
        stChip.className = "hwe-badge hwe-rt-triage-" + stKey;
        stChip.dataset.rtItemStatus = stKey;
        let stLabel = t("rt.todo.status." + stKey, stKey);
        if (stKey === "assigned" && triage && triage.assignee) stLabel += " → " + triage.assignee;
        if (stKey === "retry_queued" && triage && triage.retry_count) stLabel += " (" + t("rt.todo.retries") + ": " + triage.retry_count + ")";
        stChip.textContent = stLabel;
        tdStatus.append(stChip);
        tr.append(tdStatus);

        const tdAct = document.createElement("td");
        tdAct.className = "hwe-rt-action-cell";
        const catPerm = perms[item.category] || {};
        const busy = state.rtActionBusyId === item.item_id;

        if (item.nativeApprovalOnly) {
          const openBtn = document.createElement("button");
          openBtn.type = "button";
          openBtn.className = "hwe-btn hwe-btn-primary hwe-btn-sm";
          openBtn.dataset.todoAction = "open_native_approval";
          openBtn.textContent = t("rt.todo.act.open_native_approval");
          openBtn.onclick = () => {
            if (typeof opts.navigateToDoc === "function" && item.docType && item.docName) {
              opts.navigateToDoc(item.docType, item.docName, "/desk/hardware-workbench?panel=realtime_workbench");
            } else if (root.frappe && typeof root.frappe.set_route === "function") {
              root.frappe.route_options = { status: "Open" };
              root.frappe.set_route("List", "Workflow Action");
            }
          };
          tdAct.append(openBtn);
        } else {
          let renderedAny = false;
          if (catPerm.acknowledge) {
            renderedAny = true;
            const ackBtn = document.createElement("button");
            ackBtn.type = "button";
            ackBtn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
            ackBtn.dataset.todoAction = "acknowledge";
            ackBtn.dataset.todoItem = item.item_id;
            ackBtn.disabled = busy;
            ackBtn.textContent = t("rt.todo.act.acknowledge");
            ackBtn.onclick = () => submitTodoAction(item, "acknowledge");
            tdAct.append(ackBtn);
          }
          if (catPerm.assign) {
            renderedAny = true;
            const sel = document.createElement("select");
            sel.className = "hwe-rt-assign-select";
            sel.setAttribute("aria-label", t("rt.todo.assignee_label"));
            sel.dataset.todoAssignee = item.item_id;
            const currentVal = state.rtAssignDrafts[item.item_id] || (triage && triage.assignee) || assignees[0];
            for (const a of assignees) {
              const opt = document.createElement("option");
              opt.value = a;
              opt.textContent = a;
              if (a === currentVal) opt.selected = true;
              sel.append(opt);
            }
            sel.onchange = () => { state.rtAssignDrafts[item.item_id] = sel.value; };
            const assignBtn = document.createElement("button");
            assignBtn.type = "button";
            assignBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
            assignBtn.dataset.todoAction = "assign";
            assignBtn.dataset.todoItem = item.item_id;
            assignBtn.disabled = busy;
            assignBtn.textContent = t("rt.todo.act.assign");
            assignBtn.onclick = () => submitTodoAction(item, "assign", sel.value);
            tdAct.append(sel, assignBtn);
          } else if (catPerm.view && !catPerm.assign) {
            const lock = document.createElement("span");
            lock.className = "hwe-redacted";
            lock.dataset.todoDenied = "assign";
            lock.textContent = t("rt.todo.act.no_assign");
            tdAct.append(lock);
          }
          if (catPerm.retry) {
            renderedAny = true;
            const retryBtn = document.createElement("button");
            retryBtn.type = "button";
            retryBtn.className = "hwe-btn hwe-btn-primary hwe-btn-sm";
            retryBtn.dataset.todoAction = "retry";
            retryBtn.dataset.todoItem = item.item_id;
            retryBtn.disabled = busy;
            retryBtn.textContent = t("rt.todo.act.retry");
            retryBtn.onclick = () => submitTodoAction(item, "retry");
            tdAct.append(retryBtn);
          } else if (item.category === "sync_failure") {
            const lockR = document.createElement("span");
            lockR.className = "hwe-redacted";
            lockR.dataset.todoDenied = "retry";
            lockR.textContent = t("rt.todo.act.no_retry");
            tdAct.append(lockR);
          }
          if (!renderedAny) {
            const ro = document.createElement("span");
            ro.className = "hwe-redacted";
            ro.textContent = t("rt.todo.act.readonly");
            tdAct.append(ro);
          }
        }
        tr.append(tdAct);
        tbody.append(tr);
      }

      table.append(tbody);
      wrap.append(table);
      card.append(wrap);
      return card;
    }

    function render() {
      for (const handle of state.activeCharts) {
        try { handle.destroy(); } catch (_) { /* ignore */ }
      }
      state.activeCharts = [];
      const currentVis = registry.getVisiblePanels(ctx);
      const panel = getActivePanel();

      hostElement.replaceChildren();
      const shell = document.createElement("div");
      shell.className = "hwe-root";
      shell.dataset.dataMode = dataMode;
      shell.dataset.lang = state.lang;

      // 1. Data Mode Banner (mandatory & unmistakable)
      const modeBanner = document.createElement("div");
      modeBanner.className = "hwe-mode-banner hwe-mode-" + dataMode;
      modeBanner.dataset.testid = "data-mode-banner";
      modeBanner.setAttribute("role", "note");
      modeBanner.innerHTML =
        "<span class=\"hwe-mode-pill\">" + esc(t("mode." + dataMode + ".badge")) + "</span>" +
        "<span>" + esc(t("mode." + dataMode + ".banner")) + "</span>";
      shell.append(modeBanner);

      // 2. Top bar: Title, Role & Domains, Language Switcher
      const topBar = document.createElement("header");
      topBar.className = "hwe-topbar";

      const titleBox = document.createElement("div");
      titleBox.className = "hwe-title-box";
      titleBox.innerHTML =
        "<h2>" + esc(t("app.title")) + "</h2>" +
        "<p class=\"hwe-muted\">" + esc(t("app.subtitle")) + "</p>";

      const controls = document.createElement("div");
      controls.className = "hwe-topbar-controls";

      const identity = document.createElement("div");
      identity.className = "hwe-identity-pill";
      const domainsText = (ctx.allowed_domains && ctx.allowed_domains.length)
        ? ctx.allowed_domains.map(d => t("domain." + d, d)).join(" · ")
        : t("role.no_domains");
      identity.innerHTML =
        "<span>" + esc(t("role.label")) + ": <b>" + esc(ctx.actor_label || ctx.user || ctx.role || "—") + "</b></span>" +
        "<span class=\"hwe-sep\">|</span>" +
        "<span>" + esc(t("role.domains")) + ": " + esc(domainsText) + "</span>";
      controls.append(identity);

      // Language Switcher
      const langGroup = document.createElement("div");
      langGroup.className = "hwe-segmented hwe-lang-switch";
      langGroup.setAttribute("role", "group");
      langGroup.setAttribute("aria-label", t("lang.label"));
      for (const code of ["zh", "en"]) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hwe-seg-btn" + (state.lang === code ? " active" : "");
        btn.textContent = t("lang." + code);
        btn.dataset.langSwitch = code;
        btn.setAttribute("aria-pressed", String(state.lang === code));
        btn.onclick = () => {
          state.lang = i18n.saveLang(code);
          render();
        };
        langGroup.append(btn);
      }
      controls.append(langGroup);

      const refreshBtn = document.createElement("button");
      refreshBtn.type = "button";
      refreshBtn.className = "hwe-btn hwe-btn-primary hwe-btn-sm";
      refreshBtn.textContent = t("filter.refresh");
      refreshBtn.dataset.testid = "refresh-btn";
      refreshBtn.onclick = () => loadActivePanel();
      controls.append(refreshBtn);

      topBar.append(titleBox, controls);
      shell.append(topBar);

      // 3. Role-aware Panel Tabs
      if (currentVis.visible.length) {
        const tabRow = document.createElement("div");
        tabRow.className = "hwe-tabs";
        tabRow.setAttribute("role", "tablist");
        for (const p of currentVis.visible) {
          const tab = document.createElement("button");
          tab.type = "button";
          tab.className = "hwe-tab" + (panel && p.id === panel.id ? " active" : "");
          tab.setAttribute("role", "tab");
          tab.setAttribute("aria-selected", String(Boolean(panel && p.id === panel.id)));
          tab.dataset.panelTab = p.id;
          tab.textContent = t(p.titleKey, p.id);
          tab.onclick = () => {
            if (state.activePanelId !== p.id) {
              state.activePanelId = p.id;
              if (typeof opts.onPanelChange === "function") opts.onPanelChange(p.id, getPanelReturnPath(p, dataMode));
              loadActivePanel();
            }
          };
          tabRow.append(tab);
        }
        shell.append(tabRow);
      }

      if (currentVis.hidden.length) {
        const hiddenNote = document.createElement("div");
        hiddenNote.className = "hwe-role-note";
        hiddenNote.dataset.testid = "hidden-panels-note";
        hiddenNote.textContent = t("role.hidden_panels") +
          currentVis.hidden.map(p => t(p.titleKey, p.id)).join(" / ");
        shell.append(hiddenNote);
      }

      if (!panel) {
        const emptyRole = document.createElement("div");
        emptyRole.className = "hwe-card";
        emptyRole.append(renderStateBox("no_permission", "ROLE_NO_AUTHORIZED_PANEL"));
        const note = document.createElement("p");
        note.className = "hwe-muted";
        note.style.marginTop = "8px";
        note.textContent = t("role.no_panels");
        emptyRole.append(note);
        shell.append(emptyRole);
        hostElement.append(shell);
        return;
      }

      // 3b. Panel Breadcrumb / Return Path Bar
      const breadcrumb = document.createElement("nav");
      breadcrumb.className = "hwe-breadcrumb";
      breadcrumb.setAttribute("aria-label", t("nav.return_path"));
      breadcrumb.dataset.testid = "panel-return-path";
      const homeLink = document.createElement(dataMode === "synthetic" ? "a" : "button");
      if (dataMode === "synthetic") {
        homeLink.href = "/expansion-home";
      } else {
        homeLink.type = "button";
        homeLink.onclick = () => {
          if (root.frappe && typeof root.frappe.set_route === "function") {
            root.frappe.set_route("hardware-workbench");
          }
        };
      }
      homeLink.className = "hwe-link-btn";
      homeLink.textContent = dataMode === "native" ? t("nav.return_workbench") : t("nav.return_home");
      const sep = document.createElement("span");
      sep.className = "hwe-sep";
      sep.textContent = "›";
      const curLabel = document.createElement("strong");
      curLabel.textContent = t(panel.titleKey, panel.id);
      const pathCode = document.createElement("code");
      pathCode.textContent = getPanelReturnPath(panel, dataMode);
      breadcrumb.append(homeLink, sep, curLabel, pathCode);
      shell.append(breadcrumb);

      // 4. Shared Filter Bar
      const filterForm = document.createElement("form");
      filterForm.className = "hwe-filter-bar";
      filterForm.setAttribute("aria-label", t("filter.region"));
      filterForm.onsubmit = e => {
        e.preventDefault();
        loadActivePanel();
      };

      const filterGrid = document.createElement("div");
      filterGrid.className = "hwe-filter-grid";

      // From Date
      const fromWrap = document.createElement("label");
      fromWrap.className = "hwe-field";
      fromWrap.innerHTML = "<span>" + esc(t("filter.from_date")) + "</span>";
      const fromInput = document.createElement("input");
      fromInput.type = "date";
      fromInput.name = "from_date";
      fromInput.value = state.filters.from_date;
      fromInput.onchange = () => { state.filters.from_date = fromInput.value; };
      fromWrap.append(fromInput);
      filterGrid.append(fromWrap);

      // To Date
      const toWrap = document.createElement("label");
      toWrap.className = "hwe-field";
      toWrap.innerHTML = "<span>" + esc(t("filter.to_date")) + "</span>";
      const toInput = document.createElement("input");
      toInput.type = "date";
      toInput.name = "to_date";
      toInput.value = state.filters.to_date;
      toInput.onchange = () => { state.filters.to_date = toInput.value; };
      toWrap.append(toInput);
      filterGrid.append(toWrap);

      // Company
      const compWrap = document.createElement("label");
      compWrap.className = "hwe-field";
      compWrap.innerHTML = "<span>" + esc(t("filter.company")) + "</span>";
      const compSelect = document.createElement("select");
      compSelect.name = "company";
      if (companies.length !== 1) {
        const optAll = document.createElement("option");
        optAll.value = "";
        optAll.textContent = t("filter.all_authorized");
        compSelect.append(optAll);
      }
      for (const c of companies) {
        const opt = document.createElement("option");
        opt.value = c;
        opt.textContent = c;
        if (state.filters.company === c) opt.selected = true;
        compSelect.append(opt);
      }
      compSelect.onchange = () => { state.filters.company = compSelect.value; };
      compWrap.append(compSelect);
      filterGrid.append(compWrap);

      const panelFilters = Array.isArray(panel.filters) ? panel.filters : ["dateRange", "company", "warehouse", "item"];

      // Warehouse (shown when panel supports warehouse filter)
      if (panelFilters.includes("warehouse")) {
        const whWrap = document.createElement("label");
        whWrap.className = "hwe-field";
        whWrap.innerHTML = "<span>" + esc(t("filter.warehouse")) + "</span>";
        const whSelect = document.createElement("select");
        whSelect.name = "warehouse";
        const whAll = document.createElement("option");
        whAll.value = "";
        whAll.textContent = t("filter.all_authorized");
        whSelect.append(whAll);
        for (const w of warehouses) {
          const opt = document.createElement("option");
          opt.value = w;
          opt.textContent = w;
          if (state.filters.warehouse === w) opt.selected = true;
          whSelect.append(opt);
        }
        whSelect.onchange = () => { state.filters.warehouse = whSelect.value; };
        whWrap.append(whSelect);
        filterGrid.append(whWrap);
      }

      // Customer filter (shown when panel supports customer filter and scope exists)
      if (panelFilters.includes("customer") && customers.length) {
        const custWrap = document.createElement("label");
        custWrap.className = "hwe-field";
        custWrap.innerHTML = "<span>" + esc(t("filter.customer")) + "</span>";
        const custSelect = document.createElement("select");
        custSelect.name = "customer";
        const custAll = document.createElement("option");
        custAll.value = "";
        custAll.textContent = t("filter.all_authorized");
        custSelect.append(custAll);
        for (const cu of customers) {
          const opt = document.createElement("option");
          opt.value = cu;
          opt.textContent = cu;
          if (state.filters.customer === cu) opt.selected = true;
          custSelect.append(opt);
        }
        custSelect.onchange = () => { state.filters.customer = custSelect.value; };
        custWrap.append(custSelect);
        filterGrid.append(custWrap);
      }

      // Supplier filter (shown when panel supports supplier filter and scope exists)
      if (panelFilters.includes("supplier") && suppliers.length) {
        const supWrap = document.createElement("label");
        supWrap.className = "hwe-field";
        supWrap.innerHTML = "<span>" + esc(t("filter.supplier")) + "</span>";
        const supSelect = document.createElement("select");
        supSelect.name = "supplier";
        const supAll = document.createElement("option");
        supAll.value = "";
        supAll.textContent = t("filter.all_authorized");
        supSelect.append(supAll);
        for (const su of suppliers) {
          const opt = document.createElement("option");
          opt.value = su;
          opt.textContent = su;
          if (state.filters.supplier === su) opt.selected = true;
          supSelect.append(opt);
        }
        supSelect.onchange = () => { state.filters.supplier = supSelect.value; };
        supWrap.append(supSelect);
        filterGrid.append(supWrap);
      }

      // Channel filter (shown when panel supports channel filter and scope exists)
      if (panelFilters.includes("channel") && channels.length) {
        const chWrap = document.createElement("label");
        chWrap.className = "hwe-field";
        chWrap.innerHTML = "<span>" + esc(t("filter.channel")) + "</span>";
        const chSelect = document.createElement("select");
        chSelect.name = "channel";
        const chAll = document.createElement("option");
        chAll.value = "";
        chAll.textContent = t("filter.all_authorized");
        chSelect.append(chAll);
        for (const ch of channels) {
          const opt = document.createElement("option");
          opt.value = ch;
          opt.textContent = ch;
          if (state.filters.channel === ch) opt.selected = true;
          chSelect.append(opt);
        }
        chSelect.onchange = () => { state.filters.channel = chSelect.value; };
        chWrap.append(chSelect);
        filterGrid.append(chWrap);
      }

      // Item filter (shown when panel supports item filter)
      if (panelFilters.includes("item")) {
        const itemWrap = document.createElement("label");
        itemWrap.className = "hwe-field";
        itemWrap.innerHTML = "<span>" + esc(t("filter.item")) + "</span>";
        const itemInput = document.createElement("input");
        itemInput.type = "text";
        itemInput.name = "item";
        itemInput.placeholder = t("filter.item_placeholder");
        itemInput.value = state.filters.item;
        itemInput.oninput = () => { state.filters.item = itemInput.value; };
        itemWrap.append(itemInput);
        filterGrid.append(itemWrap);
      }

      filterForm.append(filterGrid);

      const filterActions = document.createElement("div");
      filterActions.className = "hwe-filter-actions";

      if (dataMode === "native") {
        const preset7 = document.createElement("button");
        preset7.type = "button";
        preset7.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        preset7.textContent = t("filter.preset_7d");
        preset7.dataset.datePreset = "7d";
        preset7.onclick = () => {
          state.filters.from_date = formatDateShanghai(-6);
          state.filters.to_date = formatDateShanghai(0);
          loadActivePanel();
        };
        const presetP0 = document.createElement("button");
        presetP0.type = "button";
        presetP0.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        presetP0.textContent = t("filter.preset_p0");
        presetP0.dataset.datePreset = "p0";
        presetP0.onclick = () => {
          state.filters.from_date = "2026-10-01";
          state.filters.to_date = formatDateShanghai(0);
          loadActivePanel();
        };
        filterActions.append(preset7, presetP0);
      }

      const resetBtn = document.createElement("button");
      resetBtn.type = "button";
      resetBtn.className = "hwe-btn hwe-btn-secondary hwe-btn-sm";
      resetBtn.textContent = t("filter.reset");
      resetBtn.dataset.testid = "filter-reset";
      resetBtn.onclick = () => {
        state.filters.from_date = defaults.from_date || "";
        state.filters.to_date = defaults.to_date || "";
        state.filters.company = defaults.company || (companies.length === 1 ? companies[0] : "");
        state.filters.warehouse = "";
        state.filters.customer = "";
        state.filters.supplier = "";
        state.filters.channel = "";
        state.filters.item = "";
        state.filterError = "";
        loadActivePanel();
      };

      const applyBtn = document.createElement("button");
      applyBtn.type = "submit";
      applyBtn.className = "hwe-btn hwe-btn-primary hwe-btn-sm";
      applyBtn.textContent = t("filter.apply");
      applyBtn.dataset.testid = "filter-apply";

      filterActions.append(resetBtn, applyBtn);
      filterForm.append(filterActions);

      if (state.filterError) {
        const err = document.createElement("div");
        err.className = "hwe-inline-error";
        err.setAttribute("role", "alert");
        err.textContent = state.filterError;
        filterForm.append(err);
      }
      shell.append(filterForm);

      // 5. Panel description & optional scope/policy notice
      const panelDesc = document.createElement("p");
      panelDesc.className = "hwe-panel-desc";
      panelDesc.textContent = t(panel.descKey, "");
      shell.append(panelDesc);

      if (panel.scopeNoticeKey) {
        const scopeNotice = document.createElement("div");
        scopeNotice.className = "hwe-policy-note";
        scopeNotice.dataset.testid = "panel-scope-notice";
        scopeNotice.textContent = t(panel.scopeNoticeKey);
        shell.append(scopeNotice);
      }

      // 6. Realtime Workbench Banner & Revocation Reclamation Gate
      const afterAttach = [];
      if (panel.realtime) {
        shell.append(renderRealtimeBanner(panel));
        if (state.rtRevoked) {
          const revCard = document.createElement("section");
          revCard.className = "hwe-card";
          revCard.dataset.testid = "rt-revoked-banner";
          revCard.innerHTML =
            "<div class=\"hwe-state-box hwe-state-no_permission\" role=\"alert\">" +
            "<strong>" + esc(t("rt.revoked.title")) + "</strong>" +
            "<p>" + esc(t("rt.revoked.desc")) + "</p>" +
            "<span class=\"hwe-reason-code\">" + esc(state.rtRevoked) + "</span>" +
            "</div>";
          shell.append(revCard);
          hostElement.append(shell);
          return;
        }
      }

      // 7. Widgets: KPI Grid first, then charts and tables
      const authorizedWidgets = (panel.widgets || []).filter(w => {
        if (!Array.isArray(w.visibleForDomains) || !w.visibleForDomains.length) return true;
        return w.visibleForDomains.some(d => allowedDomainsSet.has(d));
      });
      const kpiWidgets = authorizedWidgets.filter(w => w.type === "kpi");
      const otherWidgets = authorizedWidgets.filter(w => w.type !== "kpi");

      if (kpiWidgets.length) {
        const kpiGrid = document.createElement("section");
        kpiGrid.className = "hwe-kpi-grid";
        kpiGrid.setAttribute("aria-label", t(panel.titleKey));
        for (const w of kpiWidgets) {
          kpiGrid.append(renderKpiCard(w));
        }
        shell.append(kpiGrid);
      }

      const bodyStack = document.createElement("div");
      bodyStack.className = "hwe-widget-stack";
      for (const w of otherWidgets) {
        if (w.type === "realtime_summary_grid") {
          bodyStack.append(renderRealtimeSummaryGrid(w));
        } else if (w.type === "realtime_todo_list") {
          bodyStack.append(renderRealtimeTodoList(w));
        } else if (w.type === "dual_trend" || w.type === "trend" || w.type === "bar") {
          bodyStack.append(renderTrendWidget(w, afterAttach));
        } else if (w.type === "funnel") {
          bodyStack.append(renderFunnelWidget(w, afterAttach));
        } else if (w.type === "category_bar") {
          bodyStack.append(renderCategoryWidget(w, afterAttach));
        } else if (w.type === "multi_category") {
          bodyStack.append(renderMultiCategoryWidget(w, afterAttach));
        } else if (w.type === "stock_heatmap") {
          bodyStack.append(renderStockHeatmapWidget(w));
        } else if (w.type === "due_calendar") {
          bodyStack.append(renderDueCalendarWidget(w));
        } else if (w.type === "q6_pending_grid") {
          bodyStack.append(renderQ6PendingGridWidget(w));
        } else if (w.type === "table") {
          bodyStack.append(renderTableWidget(w));
        }
      }
      shell.append(bodyStack);

      const modal = renderDrillModal();
      if (modal) shell.append(modal);
      const traceModal = renderSourceDocModal();
      if (traceModal) shell.append(traceModal);

      hostElement.append(shell);
      for (const fn of afterAttach) fn();
    }

    function onKeyDown(event) {
      if (event.key === "Escape") {
        if (state.sourceDocTrace) {
          state.sourceDocTrace = null;
          render();
        } else if (state.drill) {
          state.drill = null;
          render();
        }
      }
    }
    if (typeof document !== "undefined" && document.addEventListener) {
      if (hostElement._hweKeyHandler) {
        document.removeEventListener("keydown", hostElement._hweKeyHandler);
      }
      hostElement._hweKeyHandler = onKeyDown;
      document.addEventListener("keydown", onKeyDown);
    }

    loadActivePanel();

    const controller = {
      reload: loadActivePanel,
      setLang: code => { state.lang = i18n.saveLang(code); render(); },
      getState: () => state,
      getRealtimeManager: () => state.rtManager,
      destroy: () => {
        stopRealtimeManager();
        for (const handle of state.activeCharts) {
          try { handle.destroy(); } catch (_) { /* ignore */ }
        }
        state.activeCharts = [];
        if (typeof document !== "undefined" && hostElement._hweKeyHandler) {
          document.removeEventListener("keydown", hostElement._hweKeyHandler);
          hostElement._hweKeyHandler = null;
        }
      }
    };
    hostElement._hweController = controller;
    return controller;
  }

  const api = { mount, getPanelMetrics, formatKpiDisplay, slugifyDoctype, resolveSourceDocument, getPanelReturnPath };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_dashboard = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
