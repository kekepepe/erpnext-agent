/* AI-Native ERP v2.0 Independent Ghost Cursor & Visual ERP Execution Engine
 * Runs strictly in a pointer-events:none overlay layer so it NEVER hijacks, blocks,
 * or interferes with the user's real OS mouse or keyboard!
 * Supports: smooth glide, click ripple, target field highlight, visible character-by-character
 * typing synced to Frappe cur_frm, speed 1x/2x, pause/resume, human auto-takeover, and
 * mandatory hover-pause before any submit/confirm button.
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

  function updateHud(text, visible) {
    const hud = ensureHud();
    const label = hud.querySelector(".hw-ghost-hud-text");
    if (label) label.textContent = text;
    hud.classList.toggle("open", Boolean(visible));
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

  function locateTargetElement(step) {
    if (step.erpField) {
      if (step.erpField === "__submit__") {
        const submitBtn = document.querySelector(".primary-action, .btn-primary[data-label='Submit'], .btn-primary");
        if (submitBtn) return submitBtn;
      }
      const fieldMatch = String(step.erpField).match(/^([a-zA-Z0-9_]+)(?:\[(\d+)\]\.([a-zA-Z0-9_]+))?$/);
      if (fieldMatch) {
        const [, baseField, rowIdx, childField] = fieldMatch;
        if (rowIdx !== undefined && childField) {
          const rowEl = document.querySelectorAll(`[data-fieldname="${baseField}"] .grid-row`)[Number(rowIdx)];
          const cell = rowEl?.querySelector(`[data-fieldname="${childField}"] input, [data-fieldname="${childField}"]`);
          if (cell) return cell;
        } else {
          const el = document.querySelector(`[data-fieldname="${baseField}"] input, [data-fieldname="${baseField}"] select, [data-fieldname="${baseField}"] textarea, [data-fieldname="${baseField}"]`);
          if (el) return el;
        }
      }
    }
    if (step.webSelector) {
      const sel = document.querySelector(step.webSelector);
      if (sel) return sel;
    }
    return document.querySelector(".layout-main-section, .page-head") || document.body;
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
        await sleep(32);
      }
      el.dispatchEvent(new Event("change", { bubbles: true }));
    }
    if (fieldName && !fieldName.includes("[") && window.cur_frm && typeof window.cur_frm.set_value === "function") {
      try {
        await window.cur_frm.set_value(fieldName, str);
      } catch {
        // Ignore read-only / non-existent field in preview
      }
    }
  }

  function handleHumanIntervention(evt) {
    if (!state.running || state.paused) return;
    const target = evt.target;
    if (!target || !target.closest) return;
    // Allow user to click our HUD or Copilot drawer without triggering form takeover
    if (target.closest(".hw-ghost-hud, .hw-copilot-drawer, .hw-copilot-fab")) return;
    if (target.closest("input, textarea, select, [contenteditable='true']")) {
      takeover(T("检测到您正在手动输入，虚拟鼠标已礼貌让位", "Human input detected, assistant paused"));
    }
  }

  function takeover(reason) {
    state.paused = true;
    clearHighlight();
    updateHud(reason, true);
    const btn = state.hudEl?.querySelector('[data-ctrl="pause"]');
    if (btn) btn.textContent = T("继续", "Resume");
    emitState({ takeover: true, reason });
  }

  function stop() {
    state.stopped = true;
    state.running = false;
    state.paused = false;
    clearHighlight();
    if (state.cursorEl) state.cursorEl.style.opacity = "0";
    updateHud("", false);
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
    updateHud(plan.title || T("智能助手正在执行可视化步骤…", "Running visual plan..."), true);

    for (let i = 0; i < plan.steps.length; i += 1) {
      if (state.stopped) return;
      await waitWhilePaused();
      state.currentStepIndex = i;
      const step = plan.steps[i];
      emitState({ step });

      if (step.action === "navigate" && Array.isArray(step.erpRoute) && typeof window.frappe?.set_route === "function") {
        updateHud(`[${i + 1}/${plan.steps.length}] ${step.label}`, true);
        try {
          await window.frappe.set_route(...step.erpRoute);
        } catch {
          // Continue even if synthetic route doesn't exist in Frappe yet
        }
        await sleep(360);
      }

      const target = locateTargetElement(step);
      clearHighlight();
      if (target && target !== document.body && typeof target.scrollIntoView === "function") {
        target.scrollIntoView({ behavior: "smooth", block: "center" });
        await sleep(220);
      }

      const rect = target ? target.getBoundingClientRect() : { left: 260, top: 180, width: 120, height: 32 };
      const cx = Math.min(window.innerWidth - 60, Math.max(40, rect.left + Math.min(rect.width * 0.45, 90)));
      const cy = Math.min(window.innerHeight - 60, Math.max(40, rect.top + rect.height * 0.5));
      moveCursorTo(cx, cy, `[${i + 1}/${plan.steps.length}] ${step.label}`);
      updateHud(`[${i + 1}/${plan.steps.length}] ${step.label}`, true);
      await sleep(360);
      pulseAt(cx, cy);

      const isConfirm = step.action === "await_confirm" || step.riskLevel === "confirm_gate";
      if (target && target !== document.body) {
        target.classList.add(isConfirm ? "hw-agent-confirm-hl" : "hw-agent-target-hl");
        state.highlightedEl = target;
      }

      if (step.action === "focus_and_type" && step.value) {
        await typeVisibly(target, step.value, step.erpField);
      }

      if (isConfirm) {
        // Hard safety invariant: NEVER auto-click submit/confirm; hover and wait for human!
        state.running = false;
        updateHud(T("已停在提交前等待人工确认（不自动提交）", "Paused before submit for confirmation"), true);
        emitState({ awaitingConfirm: true, step });
        window.removeEventListener("pointerdown", handleHumanIntervention, true);
        return;
      }

      await sleep(420);
    }

    state.running = false;
    updateHud(T("可视化执行完成", "Visual plan completed"), true);
    setTimeout(() => {
      if (!state.running) stop();
    }, 2200);
  }

  window.HwGhostCursor = {
    runPlan,
    stop,
    takeover,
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
