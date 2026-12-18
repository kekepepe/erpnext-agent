/* AI-Native ERP v2.0 Independent Ghost Cursor & Verified ERP Execution Engine
 * Runs strictly in a pointer-events:none overlay layer so it NEVER hijacks, blocks,
 * or interferes with the user's real OS mouse or keyboard!
 *
 * Fail-closed guarantees:
 * 1. Verifies whether target ERP Form document actually exists before routing; if it is a fresh
 *    synthetic/unsaved draft, opens a REAL Frappe new_doc(doctype) form instead of landing on 404.
 * 2. Actively detects ERPNext 404/permission/error screens and missing DOM fields — NEVER falls
 *    back to random sidebar coordinates or fakes completion! Aborts cleanly in RED error state.
 * 3. Populates real Frappe form fields and child-table rows visibly, and ALWAYS pauses at the
 *    real Save/Submit button for human confirmation.
 */
(() => {
  if (typeof window === "undefined") return;

  const isEn = () => String(window.frappe?.boot?.lang || "zh").toLowerCase().startsWith("en");
  const T = (zh, en) => (isEn() ? en : zh);

  const state = {
    running: false,
    paused: false,
    stopped: false,
    speed: 1,
    currentPlan: null,
    currentStepIndex: -1,
    highlightedEl: null,
    hudEl: null,
    cursorEl: null,
    bubbleEl: null,
    rippleEl: null,
    onStateChange: null,
  };

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, Math.max(20, ms / state.speed)));
  }

  async function waitWhilePaused() {
    while (state.paused && !state.stopped) {
      await new Promise((r) => setTimeout(r, 80));
    }
  }

  function clearHighlight() {
    if (state.highlightedEl) {
      state.highlightedEl.classList.remove("hw-agent-target-hl", "hw-agent-confirm-hl");
      state.highlightedEl = null;
    }
  }

  function ensureLayer() {
    if (state.cursorEl && document.body.contains(state.cursorEl)) return;
    const layer = document.createElement("div");
    layer.id = "hw-ghost-cursor-layer";
    layer.className = "hw-ghost-cursor-layer";
    layer.innerHTML = `
      <div class="hw-ghost-cursor" style="transform:translate3d(-120px,-120px,0)">
        <svg class="hw-ghost-pointer" width="24" height="24" viewBox="0 0 24 24" fill="none">
          <path d="M4 2L20 11.2L12.6 13.4L9.2 21L4 2Z" fill="#1d4ed8" stroke="#ffffff" stroke-width="2" stroke-linejoin="round"/>
        </svg>
        <div class="hw-ghost-bubble"></div>
      </div>
      <div class="hw-ghost-ripple"></div>
    `;
    document.body.appendChild(layer);
    state.cursorEl = layer.querySelector(".hw-ghost-cursor");
    state.bubbleEl = layer.querySelector(".hw-ghost-bubble");
    state.rippleEl = layer.querySelector(".hw-ghost-ripple");
  }

  function ensureHud() {
    if (state.hudEl && document.body.contains(state.hudEl)) return state.hudEl;
    const hud = document.createElement("div");
    hud.className = "hw-ghost-hud";
    hud.innerHTML = `
      <span class="hw-ghost-hud-dot"></span>
      <span class="hw-ghost-hud-text"></span>
      <div class="hw-ghost-hud-actions">
        <button type="button" data-ctrl="speed">1x</button>
        <button type="button" data-ctrl="pause">${T("暂停", "Pause")}</button>
        <button type="button" data-ctrl="takeover">${T("我来接管", "Take Over")}</button>
        <button type="button" data-ctrl="stop">${T("停止", "Stop")}</button>
      </div>
    `;
    hud.querySelector('[data-ctrl="speed"]')?.addEventListener("click", () => {
      state.speed = state.speed === 1 ? 2 : 1;
      const btn = hud.querySelector('[data-ctrl="speed"]');
      if (btn) btn.textContent = `${state.speed}x`;
    });
    hud.querySelector('[data-ctrl="pause"]')?.addEventListener("click", () => {
      state.paused = !state.paused;
      const btn = hud.querySelector('[data-ctrl="pause"]');
      if (btn) btn.textContent = state.paused ? T("继续", "Resume") : T("暂停", "Pause");
      emitState();
    });
    hud.querySelector('[data-ctrl="takeover"]')?.addEventListener("click", () => {
      takeover(T("已切换为人工接管，助手已让出焦点", "Human took over control"));
    });
    hud.querySelector('[data-ctrl="stop"]')?.addEventListener("click", () => stop());
    document.body.appendChild(hud);
    state.hudEl = hud;
    return hud;
  }

  function updateHud(text, visible, tone = "normal") {
    const hud = ensureHud();
    const label = hud.querySelector(".hw-ghost-hud-text");
    if (label) label.textContent = text;
    hud.classList.toggle("open", Boolean(visible));
    hud.classList.toggle("error", tone === "error");
    hud.classList.toggle("confirm", tone === "confirm");
  }

  function emitState(extra = {}) {
    if (typeof state.onStateChange === "function") {
      state.onStateChange({
        running: state.running,
        paused: state.paused,
        stepIndex: state.currentStepIndex,
        planId: state.currentPlan?.planId || "",
        ...extra,
      });
    }
  }

  function moveCursorTo(x, y, label) {
    ensureLayer();
    if (!state.cursorEl || !state.bubbleEl) return;
    state.cursorEl.style.opacity = "1";
    state.cursorEl.style.transform = `translate3d(${Math.round(x)}px, ${Math.round(y)}px, 0)`;
    state.bubbleEl.textContent = label || "";
    state.bubbleEl.style.display = label ? "block" : "none";
  }

  function pulseAt(x, y) {
    if (!state.rippleEl) return;
    state.rippleEl.style.left = `${Math.round(x)}px`;
    state.rippleEl.style.top = `${Math.round(y)}px`;
    state.rippleEl.classList.remove("active");
    void state.rippleEl.offsetWidth;
    state.rippleEl.classList.add("active");
  }

  function isElementVisible(el) {
    if (!el || !document.body.contains(el)) return false;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = window.getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden";
  }

  function getActivePageRoot() {
    if (window.cur_frm?.wrapper && isElementVisible(window.cur_frm.wrapper)) {
      return window.cur_frm.wrapper;
    }
    const containers = Array.from(document.querySelectorAll(".page-container, .layout-main-section"));
    for (const c of containers) {
      if (isElementVisible(c)) return c;
    }
    return null;
  }

  function detectErpPageError(expectedDoctype, expectForm) {
    const route = typeof window.frappe?.get_route === "function" ? window.frappe.get_route() : [];
    const firstRoute = String(route[0] || "").trim().toLowerCase();
    if (["", "desktop", "home", "workspaces", "apps"].includes(firstRoute)) {
      if (typeof window.frappe?.set_route === "function") {
        window.frappe.set_route("hardware-workbench");
      }
      return T("页面跳转异常，已自动拦截并返回工作台", "Unexpected native desktop route intercepted");
    }
    const bodyContainer = document.querySelector("#body") || document.querySelector(".main-section");
    const visibleText = (bodyContainer ? bodyContainer.innerText : "") || "";
    if (
      visibleText.includes("无法找你要的信息") ||
      visibleText.includes("页面未找到") ||
      visibleText.includes("Page not found") ||
      visibleText.includes("The page you are looking for could not be found")
    ) {
      return T("目标单据或页面不存在，已拦截错误页面", "Target ERP page not found (404)");
    }
    if (visibleText.includes("Not permitted") || visibleText.includes("没有权限")) {
      return T("当前账号无权打开该单据页面", "Permission denied on target ERP page");
    }
    if (expectForm && expectedDoctype) {
      if (!window.cur_frm || window.cur_frm.doctype !== expectedDoctype) {
        return T("未能打开正确的单据表单界面", "Expected ERP form failed to mount");
      }
      if (!isElementVisible(window.cur_frm.wrapper)) {
        return T("单据表单界面未处于可见状态", "ERP form container is not visible");
      }
    }
    return "";
  }

  async function checkErpDocExists(doctype, docname) {
    try {
      const url = `/api/resource/${encodeURIComponent(doctype)}/${encodeURIComponent(docname)}`;
      const resp = await fetch(url, { credentials: "same-origin" });
      return resp.ok;
    } catch {
      return false;
    }
  }

  async function waitForErpRouteReady(expectedDoctype, expectForm, timeoutMs = 4500) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      if (state.stopped) return T("操作已停止", "Stopped");
      if (expectForm && expectedDoctype) {
        if (window.cur_frm && window.cur_frm.doctype === expectedDoctype && isElementVisible(window.cur_frm.wrapper)) {
          const formReady = window.cur_frm.wrapper.querySelector("[data-fieldname]");
          if (formReady) return "";
        }
      } else {
        const root = getActivePageRoot();
        if (root && !detectErpPageError(expectedDoctype, false)) {
          return "";
        }
      }
      await new Promise((r) => setTimeout(r, 140));
    }
    return detectErpPageError(expectedDoctype, expectForm) || T("等待单据页面加载超时", "Timed out waiting for ERP page");
  }

  async function navigateAndVerify(step) {
    if (!Array.isArray(step.erpRoute) || typeof window.frappe?.set_route !== "function") {
      return T("当前不在系统工作台环境中", "Not inside ERPNext Desk environment");
    }
    const [routeType, doctype, docname] = step.erpRoute;
    if (routeType === "Form" && doctype) {
      let openedNew = false;
      if (docname) {
        const exists = await checkErpDocExists(doctype, docname);
        if (exists) {
          await window.frappe.set_route("Form", doctype, docname);
        } else if (typeof window.frappe?.new_doc === "function") {
          openedNew = true;
          updateHud(T("单据尚未入账，正在打开新建表单现场填单…", "Opening new ERP form for live draft entry..."), true);
          await window.frappe.new_doc(doctype);
        } else {
          return T("目标单据尚未写入系统账套，且无法自动新建表单", "Document does not exist in ERPNext");
        }
      } else if (typeof window.frappe?.new_doc === "function") {
        openedNew = true;
        await window.frappe.new_doc(doctype);
      }
      const err = await waitForErpRouteReady(doctype, true, 5000);
      if (err) return err;
      if (openedNew) {
        await sleep(220);
      }
      return "";
    }

    await window.frappe.set_route(...step.erpRoute);
    const err = await waitForErpRouteReady(doctype || "", false, 4500);
    return err;
  }

  function ensureChildRowInForm(fieldName, rowIdx, rowData) {
    const frm = window.cur_frm;
    if (!frm || !frm.doc) return null;
    const rows = Array.isArray(frm.doc[fieldName]) ? frm.doc[fieldName] : [];
    let targetRow = rows[rowIdx];
    // Reuse Frappe's auto-created empty first row if it has no item yet
    if (!targetRow) {
      while ((frm.doc[fieldName] || []).length <= rowIdx) {
        if (typeof frm.add_child === "function") {
          frm.add_child(fieldName, {});
        } else {
          break;
        }
      }
      targetRow = (frm.doc[fieldName] || [])[rowIdx];
    }
    if (targetRow && rowData) {
      const qtyNum = Number(rowData.qty) || 1;
      const rateNum = Number(rowData.rate) || 0;
      const amtNum = Number(rowData.amount) || Number((qtyNum * rateNum).toFixed(2));
      if (rowData.itemName) {
        targetRow.item_name = String(rowData.itemName);
        targetRow.description = String(rowData.itemName);
      }
      if (rowData.itemCode && !targetRow.item_code) {
        targetRow.item_code = String(rowData.itemCode);
      }
      if (rowData.uom) targetRow.uom = String(rowData.uom);
      targetRow.qty = qtyNum;
      targetRow.rate = rateNum;
      targetRow.amount = amtNum;
      if (typeof frm.refresh_field === "function") {
        frm.refresh_field(fieldName);
      }
    }
    return targetRow || null;
  }

  function locateTargetElement(step) {
    const root = getActivePageRoot();
    if (!root) return null;

    if (step.erpField === "__submit__") {
      const candidates = [
        ...root.querySelectorAll(".page-head .primary-action, .page-actions .primary-action, .page-actions .btn-primary"),
        ...document.querySelectorAll(".page-head .primary-action"),
      ];
      for (const btn of candidates) {
        if (isElementVisible(btn)) return btn;
      }
      return null;
    }

    if (step.erpField) {
      const fieldMatch = String(step.erpField).match(/^([a-zA-Z0-9_]+)(?:\[(\d+)\]\.([a-zA-Z0-9_]+))?$/);
      if (fieldMatch) {
        const [, baseField, rowIdx, childField] = fieldMatch;
        if (rowIdx !== undefined && childField) {
          const grid = root.querySelector(`[data-fieldname="${baseField}"]`);
          if (grid) {
            const dataRows = Array.from(grid.querySelectorAll(".grid-body .grid-row"));
            const rowEl = dataRows[Number(rowIdx)] || dataRows[dataRows.length - 1];
            if (rowEl && isElementVisible(rowEl)) {
              const cell = rowEl.querySelector(`[data-fieldname="${childField}"] input, [data-fieldname="${childField}"]`);
              if (cell && isElementVisible(cell)) return cell;
              return rowEl;
            }
            if (isElementVisible(grid)) return grid;
          }
          return null;
        }
        const direct = root.querySelector(
          `[data-fieldname="${baseField}"] input:not([type="hidden"]), [data-fieldname="${baseField}"] select, [data-fieldname="${baseField}"] textarea, [data-fieldname="${baseField}"] .control-value, [data-fieldname="${baseField}"]`,
        );
        if (direct && isElementVisible(direct)) return direct;
        return null;
      }
    }

    if (step.action === "navigate") {
      const head = root.querySelector(".page-head, .title-text, .form-layout") || root;
      return isElementVisible(head) ? head : null;
    }

    if (step.action === "api_notice") {
      const totalEl = root.querySelector('[data-fieldname="grand_total"], [data-fieldname="total"], .frappe-list, .page-head');
      return totalEl && isElementVisible(totalEl) ? totalEl : null;
    }

    return null;
  }

  async function typeVisibly(el, value, fieldName) {
    const str = String(value ?? "");
    if (!str) return;
    const isInput = el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA");
    if (isInput && !el.readOnly && !el.disabled) {
      el.value = "";
      const stepChars = str.length > 20 ? 3 : 1;
      for (let i = 0; i < str.length; i += stepChars) {
        if (state.stopped) return;
        await waitWhilePaused();
        el.value = str.slice(0, i + stepChars);
        el.dispatchEvent(new Event("input", { bubbles: true }));
        await sleep(30);
      }
      el.dispatchEvent(new Event("change", { bubbles: true }));
    }
    // Only call Frappe set_value for simple scalar fields when it won't pop a blocking Link error modal
    if (fieldName && !fieldName.includes("[") && window.cur_frm && typeof window.cur_frm.set_value === "function") {
      const df = window.cur_frm.fields_dict?.[fieldName]?.df;
      if (df && df.fieldtype !== "Link" && df.fieldtype !== "Dynamic Link") {
        try {
          await window.cur_frm.set_value(fieldName, str);
        } catch {
          // Ignore read-only field
        }
      }
    }
  }

  function handleHumanIntervention(evt) {
    if (!state.running || state.paused) return;
    const target = evt.target;
    if (!target || !target.closest) return;
    if (target.closest(".hw-ghost-hud, .hw-copilot-drawer, .hw-copilot-orb-wrap")) return;
    if (target.closest("input, textarea, select, [contenteditable='true']")) {
      takeover(T("检测到您正在手动输入，虚拟鼠标已礼貌让位", "Human input detected, assistant paused"));
    }
  }

  function takeover(reason) {
    state.paused = true;
    clearHighlight();
    updateHud(reason, true, "normal");
    const btn = state.hudEl?.querySelector('[data-ctrl="pause"]');
    if (btn) btn.textContent = T("继续", "Resume");
    emitState({ takeover: true, reason });
  }

  function failPlan(reason) {
    state.stopped = true;
    state.running = false;
    state.paused = false;
    clearHighlight();
    if (state.cursorEl) state.cursorEl.style.opacity = "0";
    updateHud(`${T("执行中止：", "Execution aborted: ")}${reason}`, true, "error");
    window.removeEventListener("pointerdown", handleHumanIntervention, true);
    emitState({ failed: true, error: reason });
  }

  function stop() {
    state.stopped = true;
    state.running = false;
    state.paused = false;
    clearHighlight();
    if (state.cursorEl) state.cursorEl.style.opacity = "0";
    updateHud("", false, "normal");
    window.removeEventListener("pointerdown", handleHumanIntervention, true);
    emitState({ finished: true });
  }

  async function runPlan(plan) {
    if (!plan || !Array.isArray(plan.steps) || plan.steps.length === 0) return;
    stop();
    state.stopped = false;
    state.running = true;
    state.paused = false;
    state.currentPlan = plan;
    state.currentStepIndex = 0;

    window.addEventListener("pointerdown", handleHumanIntervention, true);
    updateHud(plan.title || T("智能助手正在核验页面并执行步骤…", "Verifying ERP page and running steps..."), true, "normal");

    let activeExpectedDoctype = "";
    let expectFormPage = false;

    for (let i = 0; i < plan.steps.length; i += 1) {
      if (state.stopped) return;
      await waitWhilePaused();
      state.currentStepIndex = i;
      const step = plan.steps[i];
      emitState({ step });

      if (step.action === "navigate" && Array.isArray(step.erpRoute)) {
        activeExpectedDoctype = step.erpRoute[1] || "";
        expectFormPage = step.erpRoute[0] === "Form";
        updateHud(`[${i + 1}/${plan.steps.length}] ${step.label}`, true, "normal");
        const navErr = await navigateAndVerify(step);
        if (navErr) {
          failPlan(navErr);
          return;
        }
        await sleep(260);
      }

      // Hard page health check before EVERY step — NEVER continue on a broken/404 page!
      const pageErr = detectErpPageError(activeExpectedDoctype, expectFormPage);
      if (pageErr) {
        failPlan(pageErr);
        return;
      }

      // For child table fill steps, populate the real Frappe Grid row first so it visibly appears
      if ((step.action === "fill_child_row" || step.action === "focus_and_type") && step.erpRowData) {
        const m = String(step.erpField || "").match(/^([a-zA-Z0-9_]+)\[(\d+)\]/);
        if (m) {
          ensureChildRowInForm(m[1], Number(m[2]), step.erpRowData);
          await sleep(160);
        }
      }

      const target = locateTargetElement(step);
      if (!target) {
        // Strict fail-closed: if a required form field or submit button cannot be located in the active ERP DOM, ABORT!
        if (step.action === "focus_and_type" || step.action === "fill_child_row" || step.action === "await_confirm") {
          failPlan(
            `${T("当前页面未找到目标控件，拒绝伪造完成：", "Target ERP control not found, aborting: ")}${step.erpField || step.label}`,
          );
          return;
        }
        continue;
      }

      clearHighlight();
      if (typeof target.scrollIntoView === "function") {
        target.scrollIntoView({ behavior: "smooth", block: "center" });
        await sleep(200);
      }

      const rect = target.getBoundingClientRect();
      // Keep cursor bubble visible inside main ERP viewport (left of floating drawer if open)
      const drawerEl = document.querySelector(".hw-copilot-drawer.open");
      const maxX = drawerEl ? Math.max(260, drawerEl.getBoundingClientRect().left - 40) : window.innerWidth - 60;
      const cx = Math.min(maxX, Math.max(220, rect.left + Math.min(rect.width * 0.45, 90)));
      const cy = Math.min(window.innerHeight - 80, Math.max(60, rect.top + rect.height * 0.5));
      moveCursorTo(cx, cy, `[${i + 1}/${plan.steps.length}] ${step.label}`);
      updateHud(`[${i + 1}/${plan.steps.length}] ${step.label}`, true, "normal");
      await sleep(340);
      pulseAt(cx, cy);

      const isConfirm = step.action === "await_confirm" || step.riskLevel === "confirm_gate";
      target.classList.add(isConfirm ? "hw-agent-confirm-hl" : "hw-agent-target-hl");
      state.highlightedEl = target;

      if (step.action === "focus_and_type" && step.value && !step.erpRowData) {
        await typeVisibly(target, step.value, step.erpField);
      }

      if (isConfirm) {
        // Hard safety invariant: NEVER auto-click submit/confirm; hover and wait for human!
        state.running = false;
        updateHud(
          T("已填好表单并停在保存提交按钮旁，请核对后手工确认", "Form populated; paused at Save/Submit for confirmation"),
          true,
          "confirm",
        );
        emitState({ awaitingConfirm: true, step });
        window.removeEventListener("pointerdown", handleHumanIntervention, true);
        return;
      }

      await sleep(380);
    }

    state.running = false;
    updateHud(T("可视化执行完成", "Visual plan completed"), true, "normal");
    setTimeout(() => {
      if (!state.running) stop();
    }, 2200);
  }

  window.HwGhostCursor = {
    runPlan,
    stop,
    takeover,
    failPlan,
    setSpeed: (s) => {
      state.speed = s === 2 ? 2 : 1;
    },
    pause: () => {
      state.paused = true;
    },
    resume: () => {
      state.paused = false;
    },
    onStateChange: (cb) => {
      state.onStateChange = cb;
    },
  };
})();
