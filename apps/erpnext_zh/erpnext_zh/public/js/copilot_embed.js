/* AI-Native ERP v2.0 Desk Copilot Embed & Floating Assistant Bridge
 * Non-destructive extension:
 * 1. Appends the bottom "智能助手" section into the unified left sidebar (.hw-nav)
 *    without modifying workbench.js.
 * 2. Clicking "智能对话中枢" opens the same-origin embedded AI Command Center (/agent-app/?embed=main)
 *    right inside ERPNext without jumping to another window.
 * 3. Renders an always-on Floating Copilot orb & slide-out drawer (/agent-app/?embed=drawer)
 *    on traditional ERPNext pages, streaming live Page Context via postMessage.
 */
(() => {
  if (typeof window === "undefined") return;

  const isEn = () => String(window.frappe?.boot?.lang || "zh").toLowerCase().startsWith("en");
  const T = (zh, en) => (isEn() ? en : zh);
  const disabled = () => {
    try {
      return window.sessionStorage.getItem("hardware-workbench-off") === "1";
    } catch {
      return false;
    }
  };

  const AGENT_APP_BASE = window.localStorage?.getItem("hw_agent_app_url") || "/agent-app/";
  const AGENT_API_BASE = window.localStorage?.getItem("hw_agent_api_url") || "/agent-api";

  const state = {
    embedOpen: false,
    drawerOpen: false,
    embedLoaded: false,
    drawerLoaded: false,
    alertCount: 0,
  };

  function buildPageContext() {
    const route = typeof window.frappe?.get_route === "function" ? window.frappe.get_route() : [];
    const frm = window.cur_frm || null;
    const doctype = route[0] === "Form" ? route[1] || "" : route[0] === "List" ? route[1] || "" : "";
    const docname = route[0] === "Form" ? route[2] || "" : "";
    return {
      route,
      viewType: route[0] || "Desk",
      doctype,
      docname,
      title: document.title || "",
      isDirty: Boolean(frm && typeof frm.is_dirty === "function" && frm.is_dirty()),
      user: window.frappe?.session?.user || "",
      fullName: window.frappe?.session?.user_fullname || "",
      roles: Array.isArray(window.frappe?.user_roles) ? window.frappe.user_roles : [],
      lang: isEn() ? "en" : "zh-CN",
    };
  }

  function postContextToFrames() {
    const payload = { type: "erp:context", data: buildPageContext() };
    const frames = [
      document.querySelector(".hw-agent-embed-frame"),
      document.querySelector(".hw-copilot-drawer-frame"),
    ];
    for (const frame of frames) {
      if (frame && frame.contentWindow) {
        try {
          frame.contentWindow.postMessage(payload, window.location.origin);
        } catch {
          // Ignore cross-origin fallback when local dev overrides URL
        }
      }
    }
  }

  function buildFrameUrl(mode) {
    const sep = AGENT_APP_BASE.includes("?") ? "&" : "?";
    return `${AGENT_APP_BASE}${sep}embed=${encodeURIComponent(mode)}&apiBase=${encodeURIComponent(AGENT_API_BASE)}`;
  }

  function ensureEmbedHost() {
    let host = document.querySelector(".hw-agent-embed-host");
    if (!host) {
      host = document.createElement("div");
      host.className = "hw-agent-embed-host";
      host.innerHTML = `<iframe class="hw-agent-embed-frame" title="${T("智能对话中枢", "AI Command Center")}"></iframe>`;
      document.body.appendChild(host);
    }
    return host;
  }

  function ensureFloatingDrawer() {
    let fab = document.querySelector(".hw-copilot-fab");
    if (!fab) {
      fab = document.createElement("button");
      fab.type = "button";
      fab.className = "hw-copilot-fab";
      fab.setAttribute("aria-label", T("打开智能助手", "Open Assistant"));
      fab.innerHTML = `<span>✦ ${T("智能助手", "Assistant")}</span><span class="hw-copilot-fab-badge" style="display:none">0</span>`;
      fab.addEventListener("click", () => toggleDrawer(true));
      document.body.appendChild(fab);
    }

    let drawer = document.querySelector(".hw-copilot-drawer");
    if (!drawer) {
      drawer = document.createElement("aside");
      drawer.className = "hw-copilot-drawer";
      drawer.innerHTML = `
        <div class="hw-copilot-drawer-head">
          <strong>✦ ${T("智能助手悬浮窗", "Floating Assistant")}</strong>
          <div class="hw-copilot-drawer-actions">
            <button type="button" class="hw-copilot-drawer-btn" data-action="expand">${T("在对话中枢展开", "Expand")}</button>
            <button type="button" class="hw-copilot-drawer-btn" data-action="close">${T("收起", "Close")}</button>
          </div>
        </div>
        <iframe class="hw-copilot-drawer-frame" title="${T("悬浮助手对话", "Floating Assistant Chat")}"></iframe>
      `;
      drawer.querySelector('[data-action="expand"]')?.addEventListener("click", () => {
        toggleDrawer(false);
        toggleEmbedMain(true);
      });
      drawer.querySelector('[data-action="close"]')?.addEventListener("click", () => toggleDrawer(false));
      document.body.appendChild(drawer);
    }
    return { fab, drawer };
  }

  function updateNavActiveState() {
    const btn = document.querySelector(".hw-copilot-nav-btn[data-copilot='main']");
    if (btn) btn.classList.toggle("active", state.embedOpen);
  }

  function toggleEmbedMain(open) {
    state.embedOpen = Boolean(open);
    const host = ensureEmbedHost();
    if (state.embedOpen && !state.embedLoaded) {
      const frame = host.querySelector(".hw-agent-embed-frame");
      if (frame) {
        frame.src = buildFrameUrl("main");
        frame.addEventListener("load", () => postContextToFrames(), { once: true });
      }
      state.embedLoaded = true;
    }
    host.classList.toggle("open", state.embedOpen);
    const fab = document.querySelector(".hw-copilot-fab");
    if (fab) fab.style.display = state.embedOpen ? "none" : "inline-flex";
    updateNavActiveState();
    if (state.embedOpen) postContextToFrames();
  }

  function toggleDrawer(open) {
    state.drawerOpen = Boolean(open);
    const { drawer } = ensureFloatingDrawer();
    if (state.drawerOpen && !state.drawerLoaded) {
      const frame = drawer.querySelector(".hw-copilot-drawer-frame");
      if (frame) {
        frame.src = buildFrameUrl("drawer");
        frame.addEventListener("load", () => postContextToFrames(), { once: true });
      }
      state.drawerLoaded = true;
    }
    drawer.classList.toggle("open", state.drawerOpen);
    if (state.drawerOpen) postContextToFrames();
  }

  function mountSidebarSection() {
    if (disabled()) return;
    const nav = document.querySelector(".hw-nav");
    if (!nav || nav.querySelector(".hw-copilot-nav-section")) return;

    const section = document.createElement("div");
    section.className = "hw-copilot-nav-section";
    section.innerHTML = `
      <div class="hw-copilot-nav-label">${T("智能助手中枢", "Intelligent Assistant")}</div>
      <button type="button" class="hw-copilot-nav-btn" data-copilot="main">
        <span>★ ${T("智能对话中枢", "Command Center")}</span>
        <span class="hw-copilot-nav-pill">${T("统一", "Unified")}</span>
      </button>
      <button type="button" class="hw-copilot-nav-btn" data-copilot="drawer" style="margin-top:6px;background:rgba(148,163,184,0.14)!important;font-weight:500!important">
        <span>✦ ${T("悬浮对话抽屉", "Floating Drawer")}</span>
      </button>
    `;
    section.querySelector('[data-copilot="main"]')?.addEventListener("click", () => {
      toggleDrawer(false);
      toggleEmbedMain(true);
    });
    section.querySelector('[data-copilot="drawer"]')?.addEventListener("click", () => {
      toggleEmbedMain(false);
      toggleDrawer(true);
    });

    // Clicking any traditional ERP nav item closes the full-bleed AI embed cleanly
    nav.addEventListener("click", (evt) => {
      const target = evt.target;
      if (target && target.closest && !target.closest(".hw-copilot-nav-section") && target.closest("button")) {
        if (state.embedOpen) toggleEmbedMain(false);
      }
    });

    nav.appendChild(section);
    updateNavActiveState();
  }

  async function refreshAlertBadge() {
    if (disabled()) return;
    try {
      const resp = await fetch(`${AGENT_API_BASE}/health`, { credentials: "same-origin" });
      if (!resp.ok) return;
      const data = await resp.json();
      const count = Number(data?.alertSummary?.badgeTotal || 0);
      state.alertCount = count;
      const badge = document.querySelector(".hw-copilot-fab-badge");
      if (badge) {
        badge.textContent = String(count);
        badge.style.display = count > 0 ? "inline-flex" : "none";
      }
    } catch {
      // Agent service optional if not booted yet
    }
  }

  function handleBridgeMessage(evt) {
    if (evt.origin !== window.location.origin) return;
    const msg = evt.data;
    if (!msg || typeof msg !== "object") return;

    if (msg.type === "erp:get_context") {
      postContextToFrames();
      return;
    }
    if (msg.type === "erp:expand_main") {
      toggleDrawer(false);
      toggleEmbedMain(true);
      return;
    }
    if (msg.type === "erp:close_drawer") {
      toggleDrawer(false);
      return;
    }
    if (msg.type === "erp:navigate" && Array.isArray(msg.route)) {
      toggleEmbedMain(false);
      if (typeof window.frappe?.set_route === "function") {
        window.frappe.set_route(...msg.route);
      }
      return;
    }
    if (msg.type === "erp:open_doc" && msg.doctype && msg.docname) {
      toggleEmbedMain(false);
      if (typeof window.frappe?.set_route === "function") {
        window.frappe.set_route("Form", msg.doctype, msg.docname);
      }
      return;
    }
    if (msg.type === "erp:run_visual_plan" && msg.plan && window.HwGhostCursor) {
      // Keep floating drawer open while background ERP page visually executes steps!
      if (state.embedOpen) {
        toggleEmbedMain(false);
        toggleDrawer(true);
      }
      window.HwGhostCursor.onStateChange((st) => {
        const frames = [
          document.querySelector(".hw-agent-embed-frame"),
          document.querySelector(".hw-copilot-drawer-frame"),
        ];
        for (const f of frames) {
          if (f && f.contentWindow) {
            try {
              f.contentWindow.postMessage({ type: "erp:visual_state", data: st }, window.location.origin);
            } catch {
              // ignore
            }
          }
        }
      });
      void window.HwGhostCursor.runPlan(msg.plan);
      return;
    }
    if (msg.type === "erp:control_visual" && window.HwGhostCursor) {
      if (msg.command === "pause") window.HwGhostCursor.pause();
      if (msg.command === "resume") window.HwGhostCursor.resume();
      if (msg.command === "stop") window.HwGhostCursor.stop();
      if (msg.command === "takeover") window.HwGhostCursor.takeover(T("用户从对话窗接管操作", "Human took over"));
      if (msg.command === "speed") window.HwGhostCursor.setSpeed(msg.speed === 2 ? 2 : 1);
    }
  }

  function bootstrap() {
    if (disabled()) return;
    if (!window.frappe || window.frappe.session?.user === "Guest") return;
    ensureFloatingDrawer();
    mountSidebarSection();
    postContextToFrames();
    void refreshAlertBadge();

    const observer = new MutationObserver(() => mountSidebarSection());
    observer.observe(document.body, { childList: true, subtree: true });

    if (window.frappe.router && typeof window.frappe.router.on === "function") {
      window.frappe.router.on("change", () => {
        postContextToFrames();
      });
    }
    window.addEventListener("message", handleBridgeMessage);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => setTimeout(bootstrap, 300));
  } else {
    setTimeout(bootstrap, 300);
  }
})();
