/* Same-origin realtime refresh subscription client & recovery state machine (Batch 8).
 * Implements docs/EXPANSION_REALTIME_API.md:
 * - Bounded HTTP long-poll (wait_ms <= 1000) via POST /api/business/v1/realtime/subscriptions
 * - At most 1 in-flight request per (metric, scope) stream; pauses when page is hidden
 * - Marks cursor processed ONLY after snapshot refresh succeeds
 * - Retains last authorized snapshot on disconnect/503 with 30s controlled polling
 * - Marks data delayed after 60s without confirmed refresh; recovers via resubscribe + fresh snapshot
 * - Immediately clears cursors and triggers data reclamation on 401/403 authorization revocation
 */
(function (root) {
  "use strict";

  const DEFAULT_POLL_SECONDS = 30;
  const DEFAULT_STALE_SECONDS = 60;
  const DEFAULT_WAIT_MS = 1000;
  const MAX_RECOVERY_LOG = 16;

  function streamKey(metric, scope) {
    const sorted = {};
    for (const key of Object.keys(scope || {}).sort()) {
      sorted[key] = scope[key];
    }
    return metric + "|" + JSON.stringify(sorted);
  }

  function buildRealtimeStreams(panel, context, filters) {
    if (!panel || !panel.realtime || !context) return [];
    const allowedDomains = new Set(Array.isArray(context.allowed_domains) ? context.allowed_domains : []);
    const enabledSources = new Set(Array.isArray(context.realtime_sources) ? context.realtime_sources : []);
    const scope = context.scope || {};
    const activeFilters = filters || {};
    const streams = [];
    const seen = new Set();

    const specs = Array.isArray(panel.realtimeStreams) ? panel.realtimeStreams : [];
    for (const spec of specs) {
      if (!enabledSources.has(spec.source)) continue;
      if (Array.isArray(spec.domains) && !spec.domains.some(d => allowedDomains.has(d))) continue;
      const dims = Array.isArray(spec.scopeDims) ? spec.scopeDims : [];
      // Build cartesian product of authorized scope values (narrowed by active filter if set)
      let combos = [{}];
      let valid = true;
      for (const dim of dims) {
        const granted = Array.isArray(scope[dim]) ? scope[dim] : [];
        const selected = activeFilters[dim] ? String(activeFilters[dim]).trim() : "";
        let values = selected ? [selected] : granted;
        if (!values.length) {
          valid = false;
          break;
        }
        // Cap per-dimension fan-out to keep subscription count bounded
        values = values.slice(0, 4);
        const next = [];
        for (const base of combos) {
          for (const val of values) {
            next.push(Object.assign({}, base, { [dim]: val }));
          }
        }
        combos = next;
      }
      if (!valid) continue;
      for (const combo of combos) {
        const key = streamKey(spec.source, combo);
        if (seen.has(key)) continue;
        seen.add(key);
        streams.push({
          key,
          metric: spec.metric,
          source: spec.source,
          scope: combo
        });
      }
    }
    return streams;
  }

  function createRealtimeClient(options) {
    const opts = options || {};
    const endpoint = opts.endpoint || "/api/business/v1/realtime/subscriptions";
    const actionsEndpoint = opts.actionsEndpoint || "/api/business/v1/realtime/actions";
    const fetchFn = opts.fetch || (typeof fetch === "function" ? fetch.bind(root) : null);

    function buildHeaders(includeJson) {
      const headers = { "Accept": "application/json" };
      if (includeJson) headers["Content-Type"] = "application/json";
      if (opts.bearerToken) headers["Authorization"] = "Bearer " + opts.bearerToken;
      const csrf = typeof opts.getCsrfToken === "function"
        ? opts.getCsrfToken()
        : (opts.csrfToken || (root.frappe && root.frappe.csrf_token) || "");
      if (csrf) headers["X-Frappe-CSRF-Token"] = csrf;
      return headers;
    }

    async function subscribe(params, signal) {
      if (!fetchFn) {
        return { ok: false, httpStatus: 0, code: "NO_FETCH", action: "degrade_poll" };
      }
      const payload = {
        metric: params.metric,
        scope: params.scope
      };
      if (params.after) {
        payload.after = params.after;
        payload.wait_ms = typeof params.wait_ms === "number" ? params.wait_ms : DEFAULT_WAIT_MS;
      }
      let response;
      try {
        const init = {
          method: "POST",
          credentials: "same-origin",
          headers: buildHeaders(true),
          body: JSON.stringify(payload)
        };
        if (signal) init.signal = signal;
        response = await fetchFn(endpoint, init);
      } catch (err) {
        if (err && err.name === "AbortError") {
          return { ok: false, aborted: true, httpStatus: 0, code: "ABORTED", action: "ignore" };
        }
        return {
          ok: false,
          httpStatus: 0,
          code: "NETWORK_ERROR",
          message: String(err && err.message ? err.message : err),
          action: "degrade_poll"
        };
      }

      let body = null;
      try {
        body = await response.json();
      } catch (_) {
        body = null;
      }

      if (response.status === 200 && body && body.data && typeof body.data.state === "string") {
        return {
          ok: true,
          httpStatus: 200,
          state: body.data.state,
          cursor: body.data.cursor || null,
          poll_after_seconds: Number(body.data.poll_after_seconds) || DEFAULT_POLL_SECONDS,
          stale_after_seconds: Number(body.data.stale_after_seconds) || DEFAULT_STALE_SECONDS
        };
      }

      const code = (body && body.error && body.error.code) || ("HTTP_" + response.status);
      const message = (body && body.error && body.error.message) || "";
      if (response.status === 401) {
        return { ok: false, httpStatus: 401, code, message, action: "clear_all" };
      }
      if (response.status === 403) {
        return {
          ok: false,
          httpStatus: 403,
          code,
          message,
          action: code === "REALTIME_CURSOR_SCOPE_CHANGED" ? "resubscribe_and_clear" : "clear_scope"
        };
      }
      if (response.status === 404) {
        return { ok: false, httpStatus: 404, code, message, action: "disabled" };
      }
      if (response.status === 400) {
        return { ok: false, httpStatus: 400, code, message, action: "error" };
      }
      return { ok: false, httpStatus: response.status, code, message, action: "degrade_poll" };
    }

    async function getActions() {
      if (!fetchFn) {
        return { ok: false, httpStatus: 0, code: "NO_FETCH", data: null };
      }
      let response;
      try {
        response = await fetchFn(actionsEndpoint, {
          method: "GET",
          credentials: "same-origin",
          headers: buildHeaders(false)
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
      let body = null;
      try {
        body = await response.json();
      } catch (_) {
        body = null;
      }
      if (response.status === 200 && body && body.data) {
        return { ok: true, httpStatus: 200, data: body.data };
      }
      const code = (body && body.error && body.error.code) || ("HTTP_" + response.status);
      const message = (body && body.error && body.error.message) || "";
      return { ok: false, httpStatus: response.status, code, message, data: null };
    }

    async function performAction(payload) {
      if (!fetchFn) {
        return { ok: false, httpStatus: 0, code: "NO_FETCH", message: "Fetch unavailable", data: null };
      }
      let response;
      try {
        response = await fetchFn(actionsEndpoint, {
          method: "POST",
          credentials: "same-origin",
          headers: buildHeaders(true),
          body: JSON.stringify(payload)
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
      let body = null;
      try {
        body = await response.json();
      } catch (_) {
        body = null;
      }
      if (response.status === 200 && body && body.data) {
        return { ok: true, httpStatus: 200, data: body.data };
      }
      const code = (body && body.error && body.error.code) || ("HTTP_" + response.status);
      const message = (body && body.error && body.error.message) || "";
      return { ok: false, httpStatus: response.status, code, message, data: null };
    }

    return {
      endpoint,
      actionsEndpoint,
      subscribe,
      getActions,
      performAction
    };
  }

  function createSubscriptionManager(options) {
    const opts = options || {};
    const client = opts.client;
    const streams = Array.isArray(opts.streams) ? opts.streams.slice() : [];
    const onSnapshotRequired = opts.onSnapshotRequired || (async () => ({ ok: true }));
    const onRevoked = opts.onRevoked || (() => {});
    const onStatusChange = opts.onStatusChange || (() => {});
    const nowFn = opts.now || (() => Date.now());
    const setTimer = opts.setTimeout || ((fn, ms) => setTimeout(fn, ms));
    const clearTimer = opts.clearTimeout || (id => clearTimeout(id));
    const waitMs = typeof opts.waitMs === "number" ? opts.waitMs : DEFAULT_WAIT_MS;
    const loopDelayMs = typeof opts.loopDelayMs === "number" ? opts.loopDelayMs : 40;
    const doc = opts.document !== undefined ? opts.document : (typeof document !== "undefined" ? document : null);
    const win = opts.window !== undefined ? opts.window : (typeof window !== "undefined" ? window : null);

    let running = false;
    let paused = false;
    let generation = 0;
    let pollSeconds = Number(opts.pollSeconds) || DEFAULT_POLL_SECONDS;
    let staleSeconds = Number(opts.staleSeconds) || DEFAULT_STALE_SECONDS;
    let pollTimerId = null;
    let staleTimerId = null;
    let degradedRetryTimerId = null;
    let inFlightSnapshot = null;

    const streamStates = new Map();
    for (const s of streams) {
      streamStates.set(s.key, {
        spec: s,
        cursor: null,
        inFlight: false,
        controller: null,
        timerId: null,
        state: "idle",
        disabled: false
      });
    }

    const status = {
      connectionState: streams.length ? "connecting" : "snapshot_only",
      freshnessState: "fresh",
      lastConfirmedMs: null,
      lastConfirmedAt: null,
      lastSignalAt: null,
      lastErrorCode: null,
      pollSeconds,
      staleSeconds,
      staleElapsedSeconds: 0,
      retainedSnapshot: false,
      revokedReason: null,
      refreshCount: 0,
      degradedPollCount: 0,
      reconnectCount: 0,
      activeStreamCount: streams.length,
      recoveryLog: []
    };

    function isoNow(ms) {
      return new Date(ms == null ? nowFn() : ms).toISOString();
    }

    function pushLog(eventCode, detail) {
      status.recoveryLog.unshift({
        at: isoNow(),
        event: eventCode,
        detail: detail || ""
      });
      if (status.recoveryLog.length > MAX_RECOVERY_LOG) {
        status.recoveryLog.length = MAX_RECOVERY_LOG;
      }
    }

    function emit() {
      onStatusChange(getStatus());
    }

    function getStatus() {
      return Object.assign({}, status, {
        recoveryLog: status.recoveryLog.slice()
      });
    }

    function clearAllTimers() {
      if (pollTimerId !== null) { clearTimer(pollTimerId); pollTimerId = null; }
      if (staleTimerId !== null) { clearTimer(staleTimerId); staleTimerId = null; }
      if (degradedRetryTimerId !== null) { clearTimer(degradedRetryTimerId); degradedRetryTimerId = null; }
      for (const st of streamStates.values()) {
        if (st.timerId !== null) { clearTimer(st.timerId); st.timerId = null; }
        if (st.controller) {
          try { st.controller.abort(); } catch (_) { /* ignore */ }
          st.controller = null;
        }
        st.inFlight = false;
      }
    }

    function revoke(code) {
      generation++;
      running = false;
      clearAllTimers();
      for (const st of streamStates.values()) {
        st.cursor = null;
      }
      status.connectionState = "revoked";
      status.freshnessState = "cleared";
      status.retainedSnapshot = false;
      status.revokedReason = code || "REALTIME_FORBIDDEN";
      status.lastErrorCode = status.revokedReason;
      pushLog("revoked", status.revokedReason);
      onRevoked(status.revokedReason);
      emit();
    }

    function evaluateFreshness(overrideNowMs) {
      if (status.connectionState === "revoked") return status.freshnessState;
      const currentMs = typeof overrideNowMs === "number" ? overrideNowMs : nowFn();
      if (status.lastConfirmedMs === null) {
        status.staleElapsedSeconds = 0;
        return status.freshnessState;
      }
      const elapsedSec = Math.max(0, Math.floor((currentMs - status.lastConfirmedMs) / 1000));
      status.staleElapsedSeconds = elapsedSec;
      if (elapsedSec >= status.staleSeconds) {
        if (status.freshnessState !== "delayed") {
          status.freshnessState = "delayed";
          pushLog("stale_delayed", elapsedSec + "s");
          emit();
        }
      } else if (status.freshnessState === "delayed") {
        status.freshnessState = "fresh";
        emit();
      }
      return status.freshnessState;
    }

    function scheduleStaleWatchdog() {
      if (staleTimerId !== null) clearTimer(staleTimerId);
      if (!running) return;
      const checkIntervalMs = Math.min(5000, Math.max(1000, Math.floor(status.staleSeconds * 1000 / 6)));
      staleTimerId = setTimer(() => {
        staleTimerId = null;
        if (!running) return;
        evaluateFreshness();
        scheduleStaleWatchdog();
      }, checkIntervalMs);
    }

    function schedulePeriodicConfirm() {
      if (pollTimerId !== null) clearTimer(pollTimerId);
      if (!running || paused) return;
      const myGen = generation;
      pollTimerId = setTimer(async () => {
        pollTimerId = null;
        if (!running || paused || myGen !== generation) return;
        await runSnapshotConfirm("periodic_confirm");
        if (running && !paused && myGen === generation) {
          schedulePeriodicConfirm();
        }
      }, status.pollSeconds * 1000);
    }

    function enterDegradedPolling(code) {
      const wasDegraded = status.connectionState === "degraded_polling";
      status.connectionState = "degraded_polling";
      status.retainedSnapshot = status.lastConfirmedMs !== null;
      status.lastErrorCode = code || "NETWORK_ERROR";
      if (!wasDegraded) {
        pushLog("disconnected", status.lastErrorCode);
      }
      evaluateFreshness();
      emit();
      scheduleStaleWatchdog();
      scheduleDegradedRetry();
    }

    function scheduleDegradedRetry() {
      if (degradedRetryTimerId !== null) return;
      if (!running || paused) return;
      const myGen = generation;
      degradedRetryTimerId = setTimer(async () => {
        degradedRetryTimerId = null;
        if (!running || paused || myGen !== generation) return;
        status.degradedPollCount += 1;
        pushLog("degraded_poll", "#" + status.degradedPollCount);
        emit();
        await attemptRecovery("degraded_poll");
      }, status.pollSeconds * 1000);
    }

    async function runSnapshotConfirm(reason, meta) {
      if (inFlightSnapshot) {
        return inFlightSnapshot;
      }
      const myGen = generation;
      const p = (async () => {
        const res = await onSnapshotRequired(Object.assign({ reason }, meta || {}));
        if (myGen !== generation) return { ok: false, staleGen: true };
        if (res && res.revoked) {
          revoke(res.code || "REALTIME_FORBIDDEN");
          return { ok: false, revoked: true };
        }
        if (res && res.ok) {
          const confirmedMs = nowFn();
          const wasRecoveringOrDegraded =
            status.connectionState === "degraded_polling" ||
            status.connectionState === "recovering" ||
            status.freshnessState === "delayed";
          status.lastConfirmedMs = confirmedMs;
          status.lastConfirmedAt = isoNow(confirmedMs);
          status.staleElapsedSeconds = 0;
          status.freshnessState = "fresh";
          status.retainedSnapshot = false;
          status.lastErrorCode = null;
          status.refreshCount += 1;
          if (wasRecoveringOrDegraded) {
            pushLog("recovered", reason);
          } else if (reason === "refresh" || reason === "resync" || reason === "ready") {
            pushLog("confirmed_" + reason, meta && meta.metric ? meta.metric : "");
          }
          emit();
          return { ok: true };
        }
        enterDegradedPolling((res && res.code) || "SOURCE_UNAVAILABLE");
        return { ok: false, code: (res && res.code) || "SOURCE_UNAVAILABLE" };
      })();
      inFlightSnapshot = p;
      try {
        return await p;
      } finally {
        if (inFlightSnapshot === p) inFlightSnapshot = null;
      }
    }

    async function stepStream(st, myGen) {
      if (!running || paused || myGen !== generation || st.disabled || st.inFlight) return;
      if (status.connectionState === "degraded_polling" || status.connectionState === "revoked") return;

      st.inFlight = true;
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      st.controller = controller;
      const requestParams = st.cursor
        ? { metric: st.spec.metric, scope: st.spec.scope, after: st.cursor, wait_ms: waitMs }
        : { metric: st.spec.metric, scope: st.spec.scope };

      const res = await client.subscribe(requestParams, controller ? controller.signal : undefined);
      st.inFlight = false;
      st.controller = null;

      if (!running || paused || myGen !== generation || res.aborted) return;

      if (res.ok) {
        status.pollSeconds = res.poll_after_seconds || status.pollSeconds;
        status.staleSeconds = res.stale_after_seconds || status.staleSeconds;
        status.lastSignalAt = isoNow();
        st.state = res.state;

        if (res.state === "ready") {
          st.cursor = res.cursor;
          if (status.connectionState === "connecting" || status.connectionState === "recovering") {
            status.connectionState = "connected";
            pushLog("subscribed", st.spec.metric);
            emit();
          }
          const snapRes = await runSnapshotConfirm("ready", { metric: st.spec.metric, scope: st.spec.scope });
          if (!snapRes.ok) return;
        } else if (res.state === "refresh") {
          // Mark cursor processed ONLY AFTER snapshot succeeds (EXPANSION_REALTIME_API.md)
          const snapRes = await runSnapshotConfirm("refresh", { metric: st.spec.metric, scope: st.spec.scope });
          if (!snapRes.ok) return;
          st.cursor = res.cursor;
          if (status.connectionState !== "connected") {
            status.connectionState = "connected";
            emit();
          }
        } else if (res.state === "resync") {
          status.connectionState = "recovering";
          status.freshnessState = "recovering";
          pushLog("resync_gap", st.spec.metric);
          emit();
          st.cursor = res.cursor;
          const snapRes = await runSnapshotConfirm("resync", { metric: st.spec.metric, scope: st.spec.scope });
          if (!snapRes.ok) return;
          status.connectionState = "connected";
          emit();
        } else if (res.state === "idle") {
          st.cursor = res.cursor;
          if (status.connectionState !== "connected") {
            status.connectionState = "connected";
            emit();
          }
        }

        if (running && !paused && myGen === generation && status.connectionState === "connected") {
          st.timerId = setTimer(() => {
            st.timerId = null;
            stepStream(st, myGen);
          }, loopDelayMs);
        }
        return;
      }

      // Error handling per docs/EXPANSION_REALTIME_API.md
      if (res.action === "clear_all" || res.action === "clear_scope") {
        revoke(res.code);
        return;
      }
      if (res.action === "resubscribe_and_clear") {
        // Clear stale snapshot immediately, drop cursor, attempt fresh cursor-less subscription
        st.cursor = null;
        pushLog("cursor_scope_changed", st.spec.metric);
        onRevoked("REALTIME_CURSOR_SCOPE_CHANGED");
        const retry = await client.subscribe({ metric: st.spec.metric, scope: st.spec.scope });
        if (!running || paused || myGen !== generation) return;
        if (retry.ok) {
          st.cursor = retry.cursor;
          status.connectionState = "recovering";
          emit();
          const snapRes = await runSnapshotConfirm("resync", { metric: st.spec.metric, scope: st.spec.scope });
          if (snapRes.ok) {
            status.connectionState = "connected";
            emit();
            st.timerId = setTimer(() => {
              st.timerId = null;
              stepStream(st, myGen);
            }, loopDelayMs);
          }
          return;
        }
        revoke(retry.code || "REALTIME_FORBIDDEN");
        return;
      }
      if (res.action === "disabled") {
        st.disabled = true;
        st.cursor = null;
        pushLog("stream_disabled", st.spec.metric);
        const remaining = Array.from(streamStates.values()).filter(x => !x.disabled);
        status.activeStreamCount = remaining.length;
        if (!remaining.length) {
          status.connectionState = "snapshot_only";
          emit();
        }
        return;
      }
      if (res.action === "degrade_poll") {
        enterDegradedPolling(res.code);
        return;
      }
      // 400 or unexpected client error
      status.lastErrorCode = res.code;
      pushLog("stream_error", res.code);
      emit();
    }

    async function attemptRecovery(trigger) {
      if (!running || paused) return false;
      const myGen = ++generation;
      clearAllTimers();
      status.reconnectCount += 1;
      status.connectionState = "recovering";
      status.freshnessState = status.freshnessState === "delayed" ? "delayed" : "recovering";
      pushLog("reconnecting", trigger || "manual");
      emit();

      // Re-establish or resume subscriptions FIRST before reading fresh snapshot
      // (avoids any window gap between cursor and snapshot per EXPANSION_REALTIME_API.md)
      const activeSpecs = Array.from(streamStates.values()).filter(x => !x.disabled);
      if (activeSpecs.length) {
        for (const st of activeSpecs) {
          const req = st.cursor
            ? { metric: st.spec.metric, scope: st.spec.scope, after: st.cursor, wait_ms: 0 }
            : { metric: st.spec.metric, scope: st.spec.scope };
          const res = await client.subscribe(req);
          if (!running || myGen !== generation) return false;
          if (!res.ok) {
            if (res.action === "clear_all" || res.action === "clear_scope") {
              revoke(res.code);
              return false;
            }
            if (res.action === "resubscribe_and_clear") {
              st.cursor = null;
              onRevoked("REALTIME_CURSOR_SCOPE_CHANGED");
              const freshSub = await client.subscribe({ metric: st.spec.metric, scope: st.spec.scope });
              if (!freshSub.ok) {
                if (freshSub.action === "degrade_poll") {
                  enterDegradedPolling(freshSub.code);
                  return false;
                }
                revoke(freshSub.code || "REALTIME_FORBIDDEN");
                return false;
              }
              st.cursor = freshSub.cursor;
              continue;
            }
            if (res.action === "disabled") {
              st.disabled = true;
              st.cursor = null;
              continue;
            }
            enterDegradedPolling(res.code);
            return false;
          }
          st.cursor = res.cursor;
          status.pollSeconds = res.poll_after_seconds || status.pollSeconds;
          status.staleSeconds = res.stale_after_seconds || status.staleSeconds;
        }
      }

      const snapRes = await runSnapshotConfirm("reconnect");
      if (!running || myGen !== generation) return false;
      if (!snapRes.ok) return false;

      const liveStreams = Array.from(streamStates.values()).filter(x => !x.disabled);
      status.activeStreamCount = liveStreams.length;
      status.connectionState = liveStreams.length ? "connected" : "snapshot_only";
      emit();

      scheduleStaleWatchdog();
      schedulePeriodicConfirm();
      for (const st of liveStreams) {
        stepStream(st, myGen);
      }
      return true;
    }

    function handleVisibilityChange() {
      if (!running || !doc) return;
      if (doc.visibilityState === "hidden") {
        paused = true;
        clearAllTimers();
        if (status.connectionState !== "revoked") {
          status.connectionState = "paused_hidden";
          pushLog("paused_hidden", "");
          emit();
        }
      } else if (paused) {
        paused = false;
        attemptRecovery("visibility_resume");
      }
    }

    function handleOffline() {
      if (!running || status.connectionState === "revoked") return;
      clearAllTimers();
      enterDegradedPolling("BROWSER_OFFLINE");
    }

    function handleOnline() {
      if (!running || paused || status.connectionState === "revoked") return;
      attemptRecovery("browser_online");
    }

    function attachListeners() {
      if (doc && typeof doc.addEventListener === "function") {
        doc.addEventListener("visibilitychange", handleVisibilityChange);
      }
      if (win && typeof win.addEventListener === "function") {
        win.addEventListener("offline", handleOffline);
        win.addEventListener("online", handleOnline);
      }
    }

    function detachListeners() {
      if (doc && typeof doc.removeEventListener === "function") {
        doc.removeEventListener("visibilitychange", handleVisibilityChange);
      }
      if (win && typeof win.removeEventListener === "function") {
        win.removeEventListener("offline", handleOffline);
        win.removeEventListener("online", handleOnline);
      }
    }

    async function start() {
      if (running) return;
      running = true;
      paused = Boolean(doc && doc.visibilityState === "hidden");
      const myGen = ++generation;
      attachListeners();

      if (paused) {
        status.connectionState = "paused_hidden";
        pushLog("paused_hidden", "initial");
        emit();
        return;
      }

      const activeSpecs = Array.from(streamStates.values()).filter(x => !x.disabled);
      if (!activeSpecs.length) {
        status.connectionState = "snapshot_only";
        pushLog("snapshot_only", "controlled_polling");
        emit();
        await runSnapshotConfirm("initial");
        if (running && myGen === generation) {
          scheduleStaleWatchdog();
          schedulePeriodicConfirm();
        }
        return;
      }

      status.connectionState = "connecting";
      emit();
      scheduleStaleWatchdog();
      schedulePeriodicConfirm();
      for (const st of activeSpecs) {
        stepStream(st, myGen);
      }
    }

    function stop() {
      generation++;
      running = false;
      paused = false;
      clearAllTimers();
      detachListeners();
    }

    async function confirmNow() {
      if (status.connectionState === "revoked") return { ok: false, revoked: true };
      if (status.connectionState === "degraded_polling") {
        return { ok: await attemptRecovery("manual_retry") };
      }
      return runSnapshotConfirm("manual");
    }

    async function reconnect() {
      if (!running) {
        running = true;
        paused = false;
        attachListeners();
      }
      status.revokedReason = null;
      return attemptRecovery("manual_reconnect");
    }

    async function triggerDegradedPoll() {
      if (!running || status.connectionState === "revoked") return false;
      status.degradedPollCount += 1;
      pushLog("degraded_poll", "#" + status.degradedPollCount);
      emit();
      return attemptRecovery("degraded_poll");
    }

    return {
      start,
      stop,
      confirmNow,
      reconnect,
      triggerDegradedPoll,
      evaluateFreshness,
      getStatus
    };
  }

  const api = {
    DEFAULT_POLL_SECONDS,
    DEFAULT_STALE_SECONDS,
    streamKey,
    buildRealtimeStreams,
    createRealtimeClient,
    createSubscriptionManager
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_realtime = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
