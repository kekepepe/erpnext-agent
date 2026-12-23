/* AI-Native ERP v2.0 Desk Copilot Embed Bridge
 * Non-destructive extension:
 * 1. Appends the bottom "智能助手中枢" section into the unified left sidebar (.hw-nav)
 *    without modifying workbench.js.
 * 2. Clicking "智能对话中枢" opens the same-origin embedded AI Command Center (/agent-app/?embed=main)
 *    right inside ERPNext without jumping to another window.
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
  const UI_PREFS_KEY = "hw_ui_prefs_v2";
  const NAV_COLLAPSE_KEY = "hw_nav_collapsed_v2";
  const FORBIDDEN_NATIVE_ROUTES = new Set([
    "",
    "desktop",
    "home",
    "workspaces",
    "apps",
    "app",
    "desk",
    "build",
    "integrations",
    "erpnext-settings",
    "tools",
    "email-account",
    "email-domain",
    "email-queue",
    "email-group",
    "email-template",
    "email-digest",
    "email-unsubscribe",
    "auto-email-report",
    "newsletter",
    "communication",
    "notification",
  ]);
  const FORBIDDEN_EMAIL_DOCTYPES = new Set([
    "email account",
    "email domain",
    "email queue",
    "email group",
    "email template",
    "email digest",
    "email unsubscribe",
    "auto email report",
    "newsletter",
    "communication",
    "notification",
  ]);
  const EMAIL_UI_LABELS = new Set([
    "电子邮件",
    "新邮件",
    "发送邮件",
    "邮件",
    "发邮件",
    "email",
    "new email",
    "send email",
  ]);
  let redirectPending = false;

  function isForbiddenNativeRoute() {
    const route = typeof window.frappe?.get_route === "function" ? window.frappe.get_route() : [];
    const first = String(route[0] || "").trim().toLowerCase();
    const second = String(route[1] || "").trim().toLowerCase();
    if (FORBIDDEN_NATIVE_ROUTES.has(first)) return true;
    if ((first === "list" || first === "form") && FORBIDDEN_EMAIL_DOCTYPES.has(second)) return true;
    const path = String(window.location.pathname || "").replace(/\/+$/, "").toLowerCase();
    if (path === "/desk" || path === "/app" || path === "/app/home" || path === "/desk/desktop" || path === "/app/desktop") {
      return true;
    }
    return false;
  }

  const STATE_ZH_MAP = {
    Draft: "草稿",
    Pending: "待审批",
    "Pending Approval": "待审批",
    "Pending Manager Approval": "待经理审批",
    Approved: "已批准",
    Rejected: "已拒绝",
    Submitted: "已提交",
    Cancelled: "已取消",
    Completed: "已完成",
    Closed: "已关闭",
    "To Deliver and Bill": "待出货与开票",
    "To Receive and Bill": "待收货与开票",
    "To Bill": "待开票",
    "To Deliver": "待出货",
    "To Receive": "待收货",
    Open: "进行中",
    Overdue: "已逾期",
    Paid: "已付款",
    Unpaid: "未付款",
  };

  function translateStateLabel(raw) {
    const str = String(raw || "").trim();
    if (!str) return "";
    return isEn() ? str : STATE_ZH_MAP[str] || str;
  }

  function resolveUserDisplay(userId, docinfo) {
    const uid = String(userId || "").trim();
    if (!uid) return T("系统", "System");
    const infoMap = docinfo?.user_info || {};
    if (infoMap[uid]?.fullname) return infoMap[uid].fullname;
    if (typeof window.frappe?.user_info === "function") {
      const ui = window.frappe.user_info(uid);
      if (ui?.fullname && ui.fullname !== uid) return ui.fullname;
    }
    if (uid === "Administrator") return T("管理员", "Administrator");
    return uid;
  }

  function formatProgressTime(ts) {
    const raw = String(ts || "").trim();
    if (!raw) return "";
    try {
      if (typeof window.comment_when === "function") {
        const tmp = document.createElement("div");
        tmp.innerHTML = window.comment_when(raw);
        const rel = String(tmp.textContent || "").trim();
        if (rel) return rel;
      }
    } catch {
      // Fallback to compact date time
    }
    return raw.slice(0, 16).replace("T", " ");
  }

  function stripHtmlText(html) {
    const tmp = document.createElement("div");
    tmp.innerHTML = String(html || "");
    return String(tmp.textContent || "").replace(/\s+/g, " ").trim();
  }

  function escapeHtml(raw) {
    return String(raw ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toneForStep(label) {
    const s = String(label || "").toLowerCase();
    if (s.includes("拒绝") || s.includes("取消") || s.includes("撤销") || s.includes("reject") || s.includes("cancel")) {
      return "danger";
    }
    if (s.includes("批准") || s.includes("提交") || s.includes("完成") || s.includes("approv") || s.includes("submit") || s.includes("complet")) {
      return "ok";
    }
    if (s.includes("待") || s.includes("草稿") || s.includes("pending") || s.includes("draft")) {
      return "warn";
    }
    return "brand";
  }

  function buildFormProgressSteps(frm) {
    const doc = frm?.doc || {};
    const docinfo = (typeof frm?.get_docinfo === "function" ? frm.get_docinfo() : frm?.docinfo) || {};
    const steps = [];

    if (frm?.is_new?.()) {
      const actorName = resolveUserDisplay(window.frappe?.session?.user, docinfo);
      steps.push({
        title: T("正在起草单据（待保存）", "Drafting document (unsaved)"),
        actor: actorName,
        time: T("当前", "Now"),
        sortKey: "9999",
        tone: "warn",
      });
      return steps;
    }

    // 1. Creation milestone
    if (doc.owner || doc.creation) {
      steps.push({
        title: T("创建单据", "Created document"),
        actor: resolveUserDisplay(doc.owner, docinfo),
        time: formatProgressTime(doc.creation),
        sortKey: String(doc.creation || "0000"),
        tone: "brand",
      });
    }

    // 2. Structured workflow / status / docstatus transitions from docinfo.versions
    const versions = Array.isArray(docinfo.versions) ? docinfo.versions : [];
    for (const ver of versions) {
      let parsed = null;
      try {
        parsed = typeof ver.data === "string" ? JSON.parse(ver.data) : ver.data;
      } catch {
        parsed = null;
      }
      const changed = Array.isArray(parsed?.changed) ? parsed.changed : [];
      const actor = resolveUserDisplay(ver.owner, docinfo);
      const timeText = formatProgressTime(ver.creation);
      const sortKey = String(ver.creation || "");
      let matchedStructured = false;

      for (const ch of changed) {
        if (!Array.isArray(ch) || ch.length < 3) continue;
        const [field, oldVal, newVal] = ch;
        if (field === "workflow_state") {
          matchedStructured = true;
          const nextLbl = translateStateLabel(newVal);
          const prevLbl = translateStateLabel(oldVal);
          steps.push({
            title: prevLbl
              ? `${T("审批流转：", "Workflow: ")}${prevLbl} → ${nextLbl}`
              : `${T("审批节点：", "Workflow: ")}${nextLbl}`,
            actor,
            time: timeText,
            sortKey: `${sortKey}-1`,
            tone: toneForStep(nextLbl),
          });
        } else if (field === "docstatus") {
          matchedStructured = true;
          const ds = Number(newVal);
          const label =
            ds === 1
              ? T("提交生效", "Submitted")
              : ds === 2
                ? T("取消作废", "Cancelled")
                : T("恢复草稿", "Draft");
          steps.push({
            title: label,
            actor,
            time: timeText,
            sortKey: `${sortKey}-2`,
            tone: toneForStep(label),
          });
        } else if (field === "status") {
          matchedStructured = true;
          const nextLbl = translateStateLabel(newVal);
          const prevLbl = translateStateLabel(oldVal);
          steps.push({
            title: prevLbl
              ? `${T("状态变更：", "Status: ")}${prevLbl} → ${nextLbl}`
              : `${T("状态更新：", "Status: ")}${nextLbl}`,
            actor,
            time: timeText,
            sortKey: `${sortKey}-3`,
            tone: toneForStep(nextLbl),
          });
        }
      }

      if (!matchedStructured && changed.length > 0) {
        steps.push({
          title: T("编辑更新单据内容", "Updated document fields"),
          actor,
          time: timeText,
          sortKey: `${sortKey}-4`,
          tone: "brand",
        });
      }
    }

    // 3. Workflow / Info system milestones only (strictly excludes user Comments and Emails!)
    const sysComments = Array.isArray(docinfo.comments) ? docinfo.comments : [];
    for (const cm of sysComments) {
      const ctype = String(cm.comment_type || "");
      if (ctype !== "Workflow" && ctype !== "Info") continue;
      const clean = stripHtmlText(cm.content);
      if (!clean) continue;
      const lbl = translateStateLabel(clean);
      steps.push({
        title: lbl,
        actor: resolveUserDisplay(cm.owner || cm.comment_email, docinfo),
        time: formatProgressTime(cm.creation),
        sortKey: `${String(cm.creation || "")}-5`,
        tone: toneForStep(lbl),
      });
    }

    // Deduplicate identical consecutive titles with same timestamp/actor and sort newest-first
    steps.sort((a, b) => (a.sortKey < b.sortKey ? 1 : a.sortKey > b.sortKey ? -1 : 0));
    const deduped = [];
    for (const s of steps) {
      const prev = deduped[deduped.length - 1];
      if (prev && prev.title === s.title && prev.actor === s.actor && prev.time === s.time) continue;
      deduped.push(s);
    }
    return deduped;
  }

  function renderRightProgressPanel() {
    if (disabled()) return;
    const frm = window.cur_frm;
    const route = typeof window.frappe?.get_route === "function" ? window.frappe.get_route() : [];
    if (route[0] !== "Form" || !frm || !frm.wrapper) return;

    const sidebar = frm.wrapper.querySelector(".form-sidebar");
    if (!sidebar) return;

    let card = sidebar.querySelector(".hw-progress-card");
    if (!card) {
      card = document.createElement("section");
      card.className = "hw-progress-card";
      sidebar.prepend(card);
    }

    const doc = frm.doc || {};
    const docinfo = (typeof frm.get_docinfo === "function" ? frm.get_docinfo() : frm.docinfo) || {};
    const rawState =
      doc.workflow_state ||
      doc.status ||
      (doc.docstatus === 1
        ? "Submitted"
        : doc.docstatus === 2
          ? "Cancelled"
          : "Draft");
    const statusText = translateStateLabel(rawState);
    const badgeTone = toneForStep(statusText);
    const steps = buildFormProgressSteps(frm);
    const latestActor = steps[0]?.actor || resolveUserDisplay(doc.modified_by || doc.owner, docinfo);
    const ownerName = resolveUserDisplay(doc.owner || window.frappe?.session?.user, docinfo);

    const sig = `${frm.doctype}|${doc.name}|${statusText}|${doc.modified}|${steps.length}`;
    if (card.dataset.progressSig === sig) return;
    card.dataset.progressSig = sig;

    const listHtml =
      steps.length > 0
        ? `<div class="hw-progress-list">${steps
            .slice(0, 14)
            .map(
              (st) => `
              <div class="hw-progress-item">
                <span class="hw-progress-dot ${escapeHtml(st.tone)}"></span>
                <div class="hw-progress-step-title">${escapeHtml(st.title)}</div>
                <div class="hw-progress-step-meta">
                  <span>${escapeHtml(T("操作人：", "Operator: "))}${escapeHtml(st.actor)}</span>
                  <span class="hw-progress-step-time">${escapeHtml(st.time)}</span>
                </div>
              </div>`,
            )
            .join("")}</div>`
        : `<div class="hw-progress-empty">${escapeHtml(T("暂无流程进度记录", "No progress steps yet"))}</div>`;

    card.innerHTML = `
      <div class="hw-progress-head">
        <span class="hw-progress-head-title">${escapeHtml(T("流程进度", "Process Progress"))}</span>
        <span class="hw-progress-badge ${escapeHtml(badgeTone)}">${escapeHtml(statusText)}</span>
      </div>
      <div class="hw-progress-summary">
        <div>${escapeHtml(T("单据号：", "Doc: "))}<strong>${escapeHtml(doc.name || T("新建草稿", "New Draft"))}</strong></div>
        <div>${escapeHtml(T("创建负责人：", "Owner: "))}<strong>${escapeHtml(ownerName)}</strong></div>
        <div>${escapeHtml(T("当前/最近操作人：", "Latest Operator: "))}<strong>${escapeHtml(latestActor)}</strong></div>
      </div>
      ${listHtml}
    `;
  }

  function purgeInternalEmailUI() {
    if (disabled()) return;
    // 1. Hide ALL email tabs, timeline "+ 发邮件" buttons, and dropdown mail items across all ERP forms
    document
      .querySelectorAll(
        ".form-tabs-list .nav-item, .timeline-actions button, .timeline-actions a, .dropdown-menu li, .dropdown-menu a, .form-menu li, .new-timeline button",
      )
      .forEach((node) => {
        const text = String(node.textContent || "").replace(/^\+\s*/, "").trim().toLowerCase();
        const dataLabel = String(node.getAttribute?.("data-label") || "").trim().toLowerCase();
        const tabAnchor = node.querySelector?.('a[id$="-email_tab-tab"], a[id$="-more_info-tab"], a[id$="-more_info_tab-tab"], a[id$="-contact_info-tab"], a[id$="-address_and_contact_tab-tab"]');
        if (
          tabAnchor ||
          EMAIL_UI_LABELS.has(text) ||
          EMAIL_UI_LABELS.has(dataLabel) ||
          text === "更多信息" ||
          text === "more info" ||
          text === "地址及联系方式" ||
          text === "address & contact" ||
          text.includes("发邮件") ||
          text.includes("新邮件") ||
          text.includes("电子邮件")
        ) {
          node.style.display = "none";
        }
      });
    // 2. Ensure internal email composer modal can never be launched
    if (window.frappe?.views && !window.frappe.views.__hwEmailDisabled) {
      window.frappe.views.__hwEmailDisabled = true;
      window.frappe.views.CommunicationComposer = function DisabledEmailComposer() {
        window.frappe?.show_alert?.({
          message: T("系统已关闭内部邮件沟通功能", "Internal email communication is disabled"),
          indicator: "orange",
        });
      };
    }
  }

  const ORDER_LIST_CONFIG = {
    "Sales Order": { dateField: "transaction_date", partnerField: "customer_name", idLabelZh: "订单号", idLabelEn: "Order No", dateLabelZh: "订单日期", dateLabelEn: "Order Date" },
    "Purchase Order": { dateField: "transaction_date", partnerField: "supplier_name", idLabelZh: "订单号", idLabelEn: "Order No", dateLabelZh: "订单日期", dateLabelEn: "Order Date" },
    Quotation: { dateField: "transaction_date", partnerField: "customer_name", idLabelZh: "报价单号", idLabelEn: "Quotation No", dateLabelZh: "报价日期", dateLabelEn: "Date" },
    "Delivery Note": { dateField: "posting_date", partnerField: "customer_name", idLabelZh: "出库单号", idLabelEn: "Delivery No", dateLabelZh: "出库日期", dateLabelEn: "Posting Date" },
    "Purchase Receipt": { dateField: "posting_date", partnerField: "supplier_name", idLabelZh: "入库单号", idLabelEn: "Receipt No", dateLabelZh: "入库日期", dateLabelEn: "Posting Date" },
    "Sales Invoice": { dateField: "posting_date", partnerField: "customer_name", idLabelZh: "发票号", idLabelEn: "Invoice No", dateLabelZh: "单据日期", dateLabelEn: "Posting Date" },
    "Purchase Invoice": { dateField: "posting_date", partnerField: "supplier_name", idLabelZh: "发票号", idLabelEn: "Invoice No", dateLabelZh: "单据日期", dateLabelEn: "Posting Date" },
  };

  const ORDER_ADDR_CONFIG = {
    "Sales Order": { partnerField: "customer", partyType: "Customer", addrField: "customer_address", displayField: "address_display", contactField: "contact_person", contactDisplayField: "contact_display", mobileField: "contact_mobile" },
    Quotation: { partnerField: "party_name", partyTypeField: "quotation_to", partyType: "Customer", addrField: "customer_address", displayField: "address_display", contactField: "contact_person", contactDisplayField: "contact_display", mobileField: "contact_mobile" },
    "Delivery Note": { partnerField: "customer", partyType: "Customer", addrField: "customer_address", displayField: "address_display", contactField: "contact_person", contactDisplayField: "contact_display", mobileField: "contact_mobile" },
    "Sales Invoice": { partnerField: "customer", partyType: "Customer", addrField: "customer_address", displayField: "address_display", contactField: "contact_person", contactDisplayField: "contact_display", mobileField: "contact_mobile" },
    "Purchase Order": { partnerField: "supplier", partyType: "Supplier", addrField: "supplier_address", displayField: "address_display", contactField: "contact_person", contactDisplayField: "contact_display", mobileField: "contact_mobile" },
    "Purchase Receipt": { partnerField: "supplier", partyType: "Supplier", addrField: "supplier_address", displayField: "address_display", contactField: "contact_person", contactDisplayField: "contact_display", mobileField: "contact_mobile" },
    "Purchase Invoice": { partnerField: "supplier", partyType: "Supplier", addrField: "supplier_address", displayField: "address_display", contactField: "contact_person", contactDisplayField: "contact_display", mobileField: "contact_mobile" },
  };

  function formatCleanOrderAmount(rawVal, doc) {
    const num = Number(rawVal ?? 0);
    const formatted = Number.isFinite(num)
      ? num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : String(rawVal ?? "0.00");
    const curr = String(doc?.currency || "").trim().toUpperCase();
    const lang = String(doc?.language || "").trim().toLowerCase();
    const isEnglishOrUsd = curr === "USD" || lang.startsWith("en");
    return isEnglishOrUsd ? `$${formatted}` : formatted;
  }

  function installListViewColumnOrderPatch() {
    const LV = window.frappe?.views?.ListView;
    if (!LV || LV.prototype.__hwOrderColsPatched) return;
    LV.prototype.__hwOrderColsPatched = true;

    const origSetFields = LV.prototype.set_fields;
    LV.prototype.set_fields = async function patchedSetFields() {
      const cfg = ORDER_LIST_CONFIG[this.doctype];
      if (cfg) {
        this.settings = this.settings || {};
        const add = Array.isArray(this.settings.add_fields) ? [...this.settings.add_fields] : [];
        for (const fn of [cfg.dateField, cfg.partnerField, "currency", "language"]) {
          if (fn && !add.includes(fn)) add.push(fn);
        }
        this.settings.add_fields = add;

        // Format grand_total / base_grand_total cleanly: plain number for CNY, $ prefix for USD / English orders
        this.settings.formatters = this.settings.formatters || {};
        for (const amtField of ["grand_total", "base_grand_total", "rounded_total", "net_total"]) {
          if (!this.settings.formatters[amtField]) {
            this.settings.formatters[amtField] = (val, _df, doc) => {
              const txt = formatCleanOrderAmount(val, doc);
              return `<span class="ellipsis" title="${escapeHtml(txt)}">${escapeHtml(txt)}</span>`;
            };
          }
        }
      }
      return origSetFields.call(this);
    };

    const origSetupColumns = LV.prototype.setup_columns;
    LV.prototype.setup_columns = function patchedSetupColumns() {
      origSetupColumns.call(this);
      const cfg = ORDER_LIST_CONFIG[this.doctype];
      if (!cfg || !Array.isArray(this.columns)) return;

      const getDf = (fn) => window.frappe?.meta?.get_docfield?.(this.doctype, fn) || { fieldname: fn, label: fn };
      const dateDfOrig = getDf(cfg.dateField);
      const dateDf = {
        ...dateDfOrig,
        fieldname: cfg.dateField,
        fieldtype: dateDfOrig.fieldtype || "Date",
        label: isEn() ? cfg.dateLabelEn : cfg.dateLabelZh,
      };
      const partnerDf = cfg.partnerField ? getDf(cfg.partnerField) : null;

      const rest = this.columns.filter((col) => {
        if (!col) return false;
        if (col.type === "Subject" || col.type === "Tag") return false;
        const fn = col.df?.fieldname;
        if (fn === "name" || fn === cfg.dateField || (cfg.partnerField && fn === cfg.partnerField)) {
          return false;
        }
        return true;
      });

      const nextCols = [
        {
          type: "Subject",
          df: {
            label: isEn() ? cfg.idLabelEn : cfg.idLabelZh,
            fieldname: "name",
          },
        },
        {
          type: "Field",
          df: dateDf,
        },
      ];
      if (partnerDf) {
        nextCols.push({ type: "Field", df: partnerDf });
      }
      this.columns = nextCols.concat(rest);
    };

    // Prevent Frappe's dynamic JS width loop from overriding our pixel-aligned header/body CSS grid widths
    LV.prototype.apply_column_widths = function disabledApplyColumnWidths() {};

    const LIST_COL_MIN_WIDTHS = {
      customer_name: 168,
      supplier_name: 168,
      party_name: 168,
      customer: 168,
      supplier: 168,
      from_warehouse: 168,
      to_warehouse: 168,
      set_warehouse: 168,
      warehouse: 168,
      s_warehouse: 168,
      t_warehouse: 168,
      source_warehouse: 168,
      target_warehouse: 168,
      transaction_date: 104,
      posting_date: 104,
      delivery_date: 104,
      schedule_date: 104,
      due_date: 104,
      valid_till: 104,
      required_by: 104,
      posting_time: 90,
      status: 92,
      workflow_state: 92,
      grand_total: 112,
      base_grand_total: 112,
      rounded_total: 112,
      net_total: 112,
      paid_amount: 112,
      received_amount: 112,
      outstanding_amount: 112,
      total_amount: 112,
      base_total: 112,
      per_delivered: 84,
      per_billed: 84,
      per_received: 84,
      per_returned: 84,
      per_transferred: 84,
      is_return: 72,
      company: 136,
      paid_from: 136,
      paid_to: 136,
      bill_no: 136,
      stock_entry_type: 136,
      purpose: 136,
      payment_type: 136,
    };

    function computeListColumnMinWidth(col) {
      if (!col || col.type === "Tag") return 0;
      if (col.type === "Subject") return 208;
      if (col.type === "Status") return 92;
      const fn = String(col.df?.fieldname || "").trim();
      if (!fn) return 92;
      return LIST_COL_MIN_WIDTHS[fn] || 112;
    }

    function syncListTableLayout(listView) {
      if (disabled() || !listView) return;
      const resultEl = listView.$result?.[0] || document.querySelector(".frappe-list .result");
      if (!resultEl) return;

      const cols = Array.isArray(listView.columns) ? listView.columns : [];
      const visibleCols = cols.filter((col) => col && col.type !== "Tag");
      if (visibleCols.length > 0) {
        let minWidth = 118;
        for (const col of visibleCols) {
          minWidth += computeListColumnMinWidth(col);
        }
        resultEl.style.setProperty("--hw-list-min-width", `${minWidth}px`);

        // Ensure header and every data row carry matching data-fieldname attributes for 0px column alignment
        const rowLefts = resultEl.querySelectorAll(
          ".list-row-head .level-left.list-header-subject, .list-row .level-left",
        );
        rowLefts.forEach((rowLeft) => {
          const cells = Array.from(rowLeft.querySelectorAll(":scope > .list-row-col:not(.tag-col)"));
          if (cells.length !== visibleCols.length) return;
          visibleCols.forEach((col, idx) => {
            const fn = col.type === "Field" ? String(col.df?.fieldname || "").trim() : "";
            if (fn && !cells[idx].getAttribute("data-fieldname")) {
              cells[idx].setAttribute("data-fieldname", fn);
            }
          });
        });
      }

      // Backfill title tooltip on header & body cells so ellipsis-truncated text is readable on hover
      resultEl.querySelectorAll(".list-row-col").forEach((cell) => {
        if (cell.classList.contains("tag-col")) return;
        const textTarget =
          cell.querySelector(".level-item:not(.select-like) a") ||
          cell.querySelector(".level-item:not(.select-like)") ||
          cell.querySelector(".indicator-pill > span") ||
          cell.querySelector("a.filterable") ||
          cell.querySelector("span.ellipsis") ||
          cell.querySelector("a") ||
          cell.querySelector("span") ||
          cell;
        const text = String(textTarget?.textContent || "").replace(/\s+/g, " ").trim();
        if (!text) return;
        if (!cell.getAttribute("title")) {
          cell.setAttribute("title", text);
        }
        if (textTarget && textTarget !== cell && !textTarget.getAttribute("title")) {
          textTarget.setAttribute("title", text);
        }
      });
    }

    const origRenderList = LV.prototype.render_list;
    if (typeof origRenderList === "function") {
      LV.prototype.render_list = function patchedRenderList(...args) {
        const ret = origRenderList.apply(this, args);
        syncListTableLayout(this);
        setTimeout(() => syncListTableLayout(this), 40);
        return ret;
      };
    }

    const origRefresh = LV.prototype.refresh;
    LV.prototype.refresh = function patchedRefresh(...args) {
      const ret = origRefresh.apply(this, args);
      const cfg = ORDER_LIST_CONFIG[this.doctype];
      const finalize = () => {
        syncListTableLayout(this);
        if (cfg) {
          const label = isEn() ? cfg.idLabelEn : cfg.idLabelZh;
          document.querySelectorAll('.standard-filter-section input[data-fieldname="name"]').forEach((inp) => {
            inp.setAttribute("placeholder", label);
            inp.setAttribute("title", label);
          });
        }
      };
      Promise.resolve(ret).finally(() => {
        finalize();
        setTimeout(finalize, 80);
      });
      return ret;
    };

    const curList = window.cur_list;
    if (curList && !curList.__hwColsSynced) {
      curList.__hwColsSynced = true;
      try {
        if (typeof curList.setup_columns === "function") curList.setup_columns();
        curList.render_header?.();
        curList.refresh?.();
      } catch {
        // Ignore transient init errors during cold load
      }
    }
  }

  function formatAddressRecordLines(addr) {
    return [addr.address_line1, addr.address_line2, addr.city, addr.state, addr.pincode, addr.country, addr.phone]
      .filter((x) => Boolean(String(x || "").trim()))
      .join(" / ");
  }

  async function renderInlineAddressContactBox() {
    if (disabled()) return;
    const frm = window.cur_frm;
    const route = typeof window.frappe?.get_route === "function" ? window.frappe.get_route() : [];
    if (route[0] !== "Form" || !frm || !frm.wrapper) return;

    const cfg = ORDER_ADDR_CONFIG[frm.doctype];
    if (!cfg) return;

    const partnerWrap = frm.wrapper.querySelector(`[data-fieldname="${cfg.partnerField}"]`);
    if (!partnerWrap || !partnerWrap.parentElement) return;

    const doc = frm.doc || {};
    const partyType = (cfg.partyTypeField && doc[cfg.partyTypeField]) || cfg.partyType;
    const partyName = String(doc[cfg.partnerField] || "").trim();
    const isEditable = Number(doc.docstatus || 0) === 0;
    const sig = `${frm.doctype}|${doc.name}|${partyType}|${partyName}|${doc[cfg.addrField] || ""}|${doc[cfg.contactField] || ""}|${doc.docstatus}`;

    let box = frm.wrapper.querySelector(".hw-inline-addr-box");
    if (box && box.dataset.addrSig === sig) return;
    if (!box) {
      box = document.createElement("div");
      box.className = "hw-inline-addr-box";
      partnerWrap.insertAdjacentElement("afterend", box);
    }
    box.dataset.addrSig = sig;

    // Bind change listener on partner input once so switching customer/supplier refreshes addresses immediately
    const partnerInput = partnerWrap.querySelector("input");
    if (partnerInput && !partnerInput.dataset.hwAddrBound) {
      partnerInput.dataset.hwAddrBound = "1";
      partnerInput.addEventListener("change", () => {
        setTimeout(() => void renderInlineAddressContactBox(), 260);
      });
      partnerInput.addEventListener("awesomplete-selectcomplete", () => {
        setTimeout(() => void renderInlineAddressContactBox(), 260);
      });
    }

    if (!partyName) {
      box.innerHTML = `
        <div class="hw-inline-addr-head">
          <span class="hw-inline-addr-title">${escapeHtml(T("地址与联系方式（已绑定往来单位）", "Address & Contact (Bound to Party)"))}</span>
        </div>
        <div style="font-size:12.2px;color:#64748b">${escapeHtml(T("请先在上方选择客户或供应商，系统将自动加载其全部收货/办公地址与联系方式。", "Select a customer or supplier above to load bound addresses and contacts."))}</div>
      `;
      return;
    }

    let addresses = [];
    let contacts = [];
    try {
      const [addrRes, contRes] = await Promise.all([
        window.frappe.call({
          method: "frappe.client.get_list",
          args: {
            doctype: "Address",
            filters: [
              ["Dynamic Link", "link_doctype", "=", partyType],
              ["Dynamic Link", "link_name", "=", partyName],
            ],
            fields: ["name", "address_title", "address_type", "address_line1", "address_line2", "city", "state", "country", "pincode", "phone"],
            limit_page_length: 30,
          },
        }),
        window.frappe.call({
          method: "frappe.client.get_list",
          args: {
            doctype: "Contact",
            filters: [
              ["Dynamic Link", "link_doctype", "=", partyType],
              ["Dynamic Link", "link_name", "=", partyName],
            ],
            fields: ["name", "first_name", "last_name", "phone", "mobile_no"],
            limit_page_length: 30,
          },
        }),
      ]);
      addresses = Array.isArray(addrRes?.message) ? addrRes.message : [];
      contacts = Array.isArray(contRes?.message) ? contRes.message : [];
    } catch {
      // Keep fallback editable display even if lookup fails
    }

    const curAddr = String(doc[cfg.addrField] || "");
    const curAddrText = stripHtmlText(doc[cfg.displayField] || "");
    const curContact = String(doc[cfg.contactField] || "");
    const curContactDisplay = String(doc[cfg.contactDisplayField] || "");
    const curMobile = String(doc[cfg.mobileField] || "");
    const disAttr = isEditable ? "" : "disabled";

    const addrOptionsHtml = [
      `<option value="">${escapeHtml(addresses.length ? T("请选择关联地址", "Select linked address") : T("暂无已存地址（可点右上角新增）", "No saved address yet"))}</option>`,
      ...addresses.map((a) => {
        const label = `${a.address_title || a.name}${a.address_line1 ? ` · ${a.address_line1}` : ""}`;
        return `<option value="${escapeHtml(a.name)}" ${a.name === curAddr ? "selected" : ""}>${escapeHtml(label)}</option>`;
      }),
    ].join("");

    const contactOptionsHtml = [
      `<option value="">${escapeHtml(contacts.length ? T("请选择联系人", "Select linked contact") : T("暂无已存联系人（可直接下方填写）", "No saved contact"))}</option>`,
      ...contacts.map((c) => {
        const cname = [c.first_name, c.last_name].filter(Boolean).join(" ") || c.name;
        const phone = c.mobile_no || c.phone || "";
        return `<option value="${escapeHtml(c.name)}" ${c.name === curContact ? "selected" : ""}>${escapeHtml(cname + (phone ? ` (${phone})` : ""))}</option>`;
      }),
    ].join("");

    box.innerHTML = `
      <div class="hw-inline-addr-head">
        <span class="hw-inline-addr-title">${escapeHtml(T("地址与联系方式", "Address & Contact"))} · ${escapeHtml(partyName)}</span>
        ${isEditable ? `<button type="button" class="hw-inline-addr-btn" data-addr-act="toggle-new">+ ${escapeHtml(T("新增地址", "Add Address"))}</button>` : ""}
      </div>
      <div class="hw-inline-addr-grid">
        <div class="hw-inline-addr-field">
          <label>${escapeHtml(T("选择地址（支持多地址切换）", "Select Address"))}</label>
          <select data-addr-el="addr-select" ${disAttr}>${addrOptionsHtml}</select>
        </div>
        <div class="hw-inline-addr-field">
          <label>${escapeHtml(T("选择联系人", "Select Contact"))}</label>
          <select data-addr-el="contact-select" ${disAttr}>${contactOptionsHtml}</select>
        </div>
        <div class="hw-inline-addr-field full">
          <label>${escapeHtml(T("详细地址（可直接修改本单地址）", "Address Details (Editable)"))}</label>
          <textarea rows="2" data-addr-el="addr-text" placeholder="${escapeHtml(T("输入或修改收货/办公详细地址", "Enter or edit address details"))}" ${disAttr}>${escapeHtml(curAddrText)}</textarea>
        </div>
        <div class="hw-inline-addr-field">
          <label>${escapeHtml(T("联系人姓名", "Contact Name"))}</label>
          <input type="text" data-addr-el="contact-name" value="${escapeHtml(curContactDisplay)}" placeholder="${escapeHtml(T("填写联系人", "Contact name"))}" ${disAttr} />
        </div>
        <div class="hw-inline-addr-field">
          <label>${escapeHtml(T("联系电话", "Phone / Mobile"))}</label>
          <input type="text" data-addr-el="contact-mobile" value="${escapeHtml(curMobile)}" placeholder="${escapeHtml(T("填写手机号或座机", "Phone number"))}" ${disAttr} />
        </div>
      </div>
      <div class="hw-inline-addr-newform" data-addr-el="new-form" style="display:none">
        <div style="font-size:12.2px;font-weight:600;color:#1d4ed8">${escapeHtml(T("为当前单位新增绑定地址（自动同步供后续订单复用）", "Add New Bound Address"))}</div>
        <div class="hw-inline-addr-grid">
          <div class="hw-inline-addr-field">
            <label>${escapeHtml(T("地址名称 / 简称", "Address Label"))}</label>
            <input type="text" data-new-addr="title" placeholder="${escapeHtml(T("如：苏州二号仓库", "e.g. Warehouse 2"))}" />
          </div>
          <div class="hw-inline-addr-field">
            <label>${escapeHtml(T("城市 / 地区", "City"))}</label>
            <input type="text" data-new-addr="city" placeholder="${escapeHtml(T("如：苏州市", "e.g. Suzhou"))}" />
          </div>
          <div class="hw-inline-addr-field full">
            <label>${escapeHtml(T("详细街道地址", "Street Address"))}</label>
            <input type="text" data-new-addr="line1" placeholder="${escapeHtml(T("输入完整收货或办公街道地址", "Full street address"))}" />
          </div>
          <div class="hw-inline-addr-field">
            <label>${escapeHtml(T("地址联系电话", "Phone"))}</label>
            <input type="text" data-new-addr="phone" placeholder="${escapeHtml(T("可选", "Optional"))}" />
          </div>
          <div class="hw-inline-addr-field" style="justify-content:flex-end;flex-direction:row;align-items:flex-end;gap:6px">
            <button type="button" class="hw-inline-addr-btn" data-addr-act="save-new">${escapeHtml(T("保存并选用", "Save & Use"))}</button>
            <button type="button" class="hw-inline-addr-btn" style="background:#f1f5f9;border-color:#cbd5e1;color:#475569" data-addr-act="cancel-new">${escapeHtml(T("取消", "Cancel"))}</button>
          </div>
        </div>
      </div>
    `;

    if (!isEditable) return;

    box.querySelector('[data-addr-el="addr-select"]')?.addEventListener("change", async (evt) => {
      const selName = evt.target.value || "";
      await frm.set_value(cfg.addrField, selName);
      const found = addresses.find((a) => a.name === selName);
      if (found) {
        const text = formatAddressRecordLines(found);
        await frm.set_value(cfg.displayField, text);
        const ta = box.querySelector('[data-addr-el="addr-text"]');
        if (ta) ta.value = text;
      }
    });

    box.querySelector('[data-addr-el="contact-select"]')?.addEventListener("change", async (evt) => {
      const selName = evt.target.value || "";
      await frm.set_value(cfg.contactField, selName);
      const found = contacts.find((c) => c.name === selName);
      if (found) {
        const cname = [found.first_name, found.last_name].filter(Boolean).join(" ") || found.name;
        const phone = found.mobile_no || found.phone || "";
        if (frm.fields_dict?.[cfg.contactDisplayField]) await frm.set_value(cfg.contactDisplayField, cname);
        if (frm.fields_dict?.[cfg.mobileField]) await frm.set_value(cfg.mobileField, phone);
        const ni = box.querySelector('[data-addr-el="contact-name"]');
        const mi = box.querySelector('[data-addr-el="contact-mobile"]');
        if (ni) ni.value = cname;
        if (mi) mi.value = phone;
      }
    });

    box.querySelector('[data-addr-el="addr-text"]')?.addEventListener("change", async (evt) => {
      if (frm.fields_dict?.[cfg.displayField]) {
        await frm.set_value(cfg.displayField, evt.target.value || "");
      }
    });

    box.querySelector('[data-addr-el="contact-name"]')?.addEventListener("change", async (evt) => {
      if (frm.fields_dict?.[cfg.contactDisplayField]) {
        await frm.set_value(cfg.contactDisplayField, evt.target.value || "");
      }
    });

    box.querySelector('[data-addr-el="contact-mobile"]')?.addEventListener("change", async (evt) => {
      if (frm.fields_dict?.[cfg.mobileField]) {
        await frm.set_value(cfg.mobileField, evt.target.value || "");
      }
    });

    const newForm = box.querySelector('[data-addr-el="new-form"]');
    box.querySelector('[data-addr-act="toggle-new"]')?.addEventListener("click", () => {
      if (newForm) newForm.style.display = newForm.style.display === "none" ? "flex" : "none";
    });
    box.querySelector('[data-addr-act="cancel-new"]')?.addEventListener("click", () => {
      if (newForm) newForm.style.display = "none";
    });
    box.querySelector('[data-addr-act="save-new"]')?.addEventListener("click", async () => {
      const title = String(box.querySelector('[data-new-addr="title"]')?.value || "").trim() || `${partyName}-${addresses.length + 1}`;
      const city = String(box.querySelector('[data-new-addr="city"]')?.value || "").trim() || T("默认城市", "City");
      const line1 = String(box.querySelector('[data-new-addr="line1"]')?.value || "").trim();
      const phone = String(box.querySelector('[data-new-addr="phone"]')?.value || "").trim();
      if (!line1) {
        window.frappe?.show_alert?.({ message: T("请填写详细街道地址", "Please enter street address"), indicator: "orange" });
        return;
      }
      try {
        const res = await window.frappe.call({
          method: "frappe.client.insert",
          args: {
            doc: {
              doctype: "Address",
              address_title: title,
              address_type: "Shipping",
              address_line1: line1,
              city,
              phone,
              links: [{ link_doctype: partyType, link_name: partyName }],
            },
          },
        });
        const created = res?.message;
        if (created?.name) {
          await frm.set_value(cfg.addrField, created.name);
          await frm.set_value(cfg.displayField, formatAddressRecordLines(created));
          box.dataset.addrSig = "";
          window.frappe?.show_alert?.({ message: T("已新增并绑定新地址", "New address saved and bound"), indicator: "green" });
          await renderInlineAddressContactBox();
        }
      } catch {
        window.frappe?.show_alert?.({ message: T("新增地址失败，请检查权限或地址字段", "Failed to save new address"), indicator: "red" });
      }
    });
  }

  function installNoInternalEmailGuard() {
    // Block Frappe's built-in Ctrl+E / Cmd+E "Compose Email" hotkey on forms
    document.addEventListener(
      "keydown",
      (evt) => {
        if (disabled()) return;
        if ((evt.ctrlKey || evt.metaKey) && String(evt.key || "").toLowerCase() === "e") {
          const target = evt.target;
          if (!target || !target.closest?.("input, textarea, [contenteditable='true']")) {
            evt.preventDefault();
            evt.stopPropagation();
          }
        }
      },
      true,
    );
  }

  function enforceUnifiedShell() {
    if (disabled()) return;
    document.body.classList.add("hw-enabled");
    // Immediately hide any native Frappe desktop app-grid if DOM injected it
    document.querySelectorAll("#page-desktop, .desktop-container, .desktop-wrapper, .apps-container").forEach((el) => {
      el.style.display = "none";
    });
    if (isForbiddenNativeRoute() && !redirectPending && typeof window.frappe?.set_route === "function") {
      redirectPending = true;
      window.frappe.set_route("hardware-workbench");
      setTimeout(() => {
        redirectPending = false;
      }, 250);
    }
  }

  function installNativeLeakGuard() {
    document.addEventListener(
      "click",
      (evt) => {
        if (disabled()) return;
        const target = evt.target;
        if (!target || !target.closest) return;

        // Block any "Back to Native Navigation" escape hatch
        if (target.closest(".hw-fallback")) {
          evt.preventDefault();
          evt.stopPropagation();
          return;
        }

        // Intercept Frappe navbar logo / Home links / 404 "首页" buttons
        const anchor = target.closest("a[href], button.navbar-brand, .navbar-home, .page-card a, .page-card button");
        if (!anchor) return;
        const href = String(anchor.getAttribute?.("href") || "").replace(/\/+$/, "").toLowerCase();
        const text = String(anchor.textContent || "").trim();
        const isNativeHomeHref =
          href === "/desk" ||
          href === "/app" ||
          href === "/app/home" ||
          href === "/desk/desktop" ||
          href === "/app/desktop" ||
          href === "/app/workspaces" ||
          href === "/desk/workspaces";
        const isErrorHomeBtn =
          Boolean(anchor.closest(".page-card, .not-found, .empty-state")) &&
          (text === "首页" || text.toLowerCase() === "home");

        if (isNativeHomeHref || isErrorHomeBtn || anchor.classList.contains("navbar-home") || anchor.classList.contains("navbar-brand")) {
          evt.preventDefault();
          evt.stopPropagation();
          if (typeof window.frappe?.set_route === "function") {
            window.frappe.set_route("hardware-workbench");
          }
        }
      },
      true,
    );
  }

  const state = {
    embedOpen: false,
    embedLoaded: false,
    navCollapsed: false,
    settingsOpen: false,
    pendingAgentTab: "",
    activeSession: {
      sessionId: "",
      operator: "",
    },
    prefs: {
      fontSize: 14,
      zoom: 100,
    },
  };

  function loadUiPrefs() {
    try {
      state.navCollapsed = window.localStorage?.getItem(NAV_COLLAPSE_KEY) === "1";
      const raw = window.localStorage?.getItem(UI_PREFS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if ([13, 14, 16, 18].includes(Number(parsed?.fontSize))) {
          state.prefs.fontSize = Number(parsed.fontSize);
        }
        if ([85, 90, 100, 110, 125].includes(Number(parsed?.zoom))) {
          state.prefs.zoom = Number(parsed.zoom);
        }
      }
    } catch {
      // Ignore storage error
    }
  }

  function applyUiPrefs() {
    document.body.classList.toggle("hw-nav-collapsed", Boolean(state.navCollapsed));
    document.documentElement.style.fontSize = `${state.prefs.fontSize}px`;
    document.documentElement.style.zoom = `${state.prefs.zoom}%`;
    try {
      window.localStorage?.setItem(NAV_COLLAPSE_KEY, state.navCollapsed ? "1" : "0");
      window.localStorage?.setItem(UI_PREFS_KEY, JSON.stringify(state.prefs));
    } catch {
      // Ignore
    }
  }

  async function switchUiLanguage(targetLang) {
    const current = isEn() ? "en" : "zh";
    if (current === targetLang) return;
    try {
      await window.frappe.call({ method: "erpnext_zh.workbench.set_language", args: { lang: targetLang } });
      const htmlLang = targetLang === "en" ? "en" : "zh-CN";
      document.documentElement.lang = htmlLang;
      try {
        window.localStorage?.setItem("hw_ui_lang", htmlLang);
      } catch {
        // Ignore
      }
      window.location.reload();
    } catch {
      window.frappe?.msgprint?.(T("切换界面语言失败，请稍后重试。", "Failed to switch language. Please try again."));
    }
  }

  function ensureExpandNavButton() {
    let btn = document.querySelector(".hw-nav-expand-btn");
    if (!btn) {
      btn = document.createElement("button");
      btn.type = "button";
      btn.className = "hw-nav-expand-btn";
      btn.title = T("展开左侧导航栏", "Expand left sidebar");
      btn.setAttribute("aria-label", T("展开左侧导航栏", "Expand left sidebar"));
      btn.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>`;
      btn.addEventListener("click", () => {
        state.navCollapsed = false;
        applyUiPrefs();
      });
      document.body.appendChild(btn);
    }
    return btn;
  }

  function ensureSettingsPopover() {
    let pop = document.querySelector(".hw-settings-popover");
    if (!pop) {
      pop = document.createElement("div");
      pop.className = "hw-settings-popover";
      pop.style.width = "324px";
      pop.style.maxHeight = "calc(100vh - 32px)";
      pop.style.overflowY = "auto";
      pop.innerHTML = `
        <div class="hw-settings-head">
          <strong>${T("界面与偏好设置", "Display & Preferences")}</strong>
          <button type="button" class="hw-settings-close" aria-label="${T("关闭设置", "Close settings")}">×</button>
        </div>
        <div class="hw-settings-group">
          <div class="hw-settings-label">
            <span>${T("字体大小", "Font Size")}</span>
            <span data-val="font">${state.prefs.fontSize}px</span>
          </div>
          <div class="hw-settings-pills">
            <button type="button" class="hw-settings-pill" data-font="13">${T("小", "Small")}</button>
            <button type="button" class="hw-settings-pill" data-font="14">${T("标准", "Normal")}</button>
            <button type="button" class="hw-settings-pill" data-font="16">${T("大", "Large")}</button>
            <button type="button" class="hw-settings-pill" data-font="18">${T("特大", "XL")}</button>
          </div>
        </div>
        <div class="hw-settings-group">
          <div class="hw-settings-label">
            <span>${T("界面语言", "Language")}</span>
            <span>${isEn() ? "English" : T("简体中文", "Chinese")}</span>
          </div>
          <div class="hw-settings-pills">
            <button type="button" class="hw-settings-pill" data-lang="zh">简体中文</button>
            <button type="button" class="hw-settings-pill" data-lang="en">English</button>
          </div>
        </div>
        <div class="hw-settings-group">
          <div class="hw-settings-label">
            <span>${T("页面缩放", "Page Zoom")}</span>
            <span data-val="zoom">${state.prefs.zoom}%</span>
          </div>
          <div class="hw-settings-pills">
            <button type="button" class="hw-settings-pill" data-zoom="85">85%</button>
            <button type="button" class="hw-settings-pill" data-zoom="90">90%</button>
            <button type="button" class="hw-settings-pill" data-zoom="100">100%</button>
            <button type="button" class="hw-settings-pill" data-zoom="110">110%</button>
            <button type="button" class="hw-settings-pill" data-zoom="125">125%</button>
          </div>
        </div>
        <button type="button" class="hw-settings-reset" data-action="reset">${T("恢复默认显示设置", "Reset Display Defaults")}</button>
        <div class="hw-settings-divider"></div>
        <div class="hw-settings-group">
          <div class="hw-settings-label">
            <span>${T("智能助手与系统治理", "Assistant & System Governance")}</span>
          </div>
          <div class="hw-settings-agent-health" data-agent-health style="padding:8px 10px;border-radius:8px;border:1px solid #e2e8f0;background:#f8fafc;font-size:11.8px;line-height:1.55;color:#475569">
            ${escapeHtml(T("正在读取运行状态...", "Loading runtime status..."))}
          </div>
          <div class="hw-settings-sys-grid">
            <button type="button" class="hw-settings-sys-btn" data-agent-tab="agent_permissions">${T("智能助手权限与自动化", "Agent Permissions & Automation")}</button>
            <button type="button" class="hw-settings-sys-btn" data-agent-tab="models">${T("自有模型与密钥", "Models & API Keys")}</button>
            <button type="button" class="hw-settings-sys-btn" data-agent-tab="governance">${T("审批策略与别名库", "Approval Policy & Aliases")}</button>
            <button type="button" class="hw-settings-sys-btn" data-agent-tab="evolution">${T("工作流与操作记忆", "Workflows & Task Memory")}</button>
            <button type="button" class="hw-settings-sys-btn" data-agent-tab="computer_use">${T("受控浏览器沙盒", "Controlled Sandbox")}</button>
            <button type="button" class="hw-settings-sys-btn" data-agent-tab="alerts">${T("主动预警提醒", "Proactive Alerts")}</button>
          </div>
        </div>
        <div class="hw-settings-divider"></div>
        <div class="hw-settings-group">
          <div class="hw-settings-label">
            <span>${T("系统参数设置", "System Settings")}</span>
          </div>
          <div class="hw-settings-sys-grid">
            <button type="button" class="hw-settings-sys-btn" data-sys-tab="details_tab">${T("国家与日期格式", "Region & Formats")}</button>
            <button type="button" class="hw-settings-sys-btn" data-sys-tab="login_tab">${T("登录与密码安全", "Login & Password")}</button>
            <button type="button" class="hw-settings-sys-btn" data-sys-tab="files_tab">${T("文件与数据备份", "Files & Backup")}</button>
            <button type="button" class="hw-settings-sys-btn" data-sys-tab="display_tab">${T("显示与高级参数", "Display & Advanced")}</button>
          </div>
        </div>
      `;

      pop.querySelector(".hw-settings-close")?.addEventListener("click", () => toggleSettings(false));
      pop.querySelectorAll("[data-agent-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const targetTab = btn.getAttribute("data-agent-tab") || "agent_permissions";
          state.pendingAgentTab = targetTab;
          toggleSettings(false);
          toggleEmbedMain(true);
          const sendTab = () => {
            const frame = document.querySelector(".hw-agent-embed-frame");
            if (frame && frame.contentWindow) {
              try {
                frame.contentWindow.postMessage({ type: "erp:select_tab", tab: targetTab }, window.location.origin);
              } catch {
                // Ignore cross-origin fallback
              }
            }
          };
          sendTab();
          setTimeout(sendTab, 450);
        });
      });
      pop.querySelectorAll("[data-sys-tab]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const tabField = btn.getAttribute("data-sys-tab") || "details_tab";
          toggleSettings(false);
          toggleEmbedMain(false);
          if (typeof window.frappe?.set_route === "function") {
            await window.frappe.set_route("Form", "System Settings", "System Settings");
            setTimeout(() => {
              purgeInternalEmailUI();
              const tabLink = document.querySelector(`.form-tabs-list a[id$="-${tabField}-tab"]`);
              if (tabLink && typeof tabLink.click === "function") tabLink.click();
            }, 320);
          }
        });
      });
      pop.querySelectorAll("[data-font]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.prefs.fontSize = Number(btn.getAttribute("data-font")) || 14;
          applyUiPrefs();
          syncSettingsPopoverUI();
        });
      });
      pop.querySelectorAll("[data-lang]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const lang = btn.getAttribute("data-lang");
          if (lang === "zh" || lang === "en") void switchUiLanguage(lang);
        });
      });
      pop.querySelectorAll("[data-zoom]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.prefs.zoom = Number(btn.getAttribute("data-zoom")) || 100;
          applyUiPrefs();
          syncSettingsPopoverUI();
        });
      });
      pop.querySelector('[data-action="reset"]')?.addEventListener("click", () => {
        state.prefs.fontSize = 14;
        state.prefs.zoom = 100;
        applyUiPrefs();
        syncSettingsPopoverUI();
      });

      document.body.appendChild(pop);
      document.addEventListener("click", (evt) => {
        if (!state.settingsOpen) return;
        const target = evt.target;
        if (target && target.closest && !target.closest(".hw-settings-popover, .hw-settings-gear-btn")) {
          toggleSettings(false);
        }
      });
      document.addEventListener("keydown", (evt) => {
        if (evt.key === "Escape" && state.settingsOpen) toggleSettings(false);
      });
    }
    syncSettingsPopoverUI();
    return pop;
  }

  function syncSettingsPopoverUI() {
    const pop = document.querySelector(".hw-settings-popover");
    if (!pop) return;
    const fVal = pop.querySelector('[data-val="font"]');
    if (fVal) fVal.textContent = `${state.prefs.fontSize}px`;
    const zVal = pop.querySelector('[data-val="zoom"]');
    if (zVal) zVal.textContent = `${state.prefs.zoom}%`;
    pop.querySelectorAll("[data-font]").forEach((el) => {
      el.classList.toggle("active", Number(el.getAttribute("data-font")) === state.prefs.fontSize);
    });
    pop.querySelectorAll("[data-zoom]").forEach((el) => {
      el.classList.toggle("active", Number(el.getAttribute("data-zoom")) === state.prefs.zoom);
    });
    const curLang = isEn() ? "en" : "zh";
    pop.querySelectorAll("[data-lang]").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-lang") === curLang);
    });
  }

  async function refreshSettingsAgentHealth() {
    const box = document.querySelector(".hw-settings-popover [data-agent-health]");
    if (!box) return;
    box.textContent = T("正在读取运行状态...", "Loading runtime status...");
    try {
      const resp = await fetch(`${AGENT_API_BASE}/health`, { credentials: "same-origin" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const kernelText =
        data?.erp?.mode === "erpnext" ? "ERPNext v16" : T("本地演练", "Local Demo");
      const activeModel = data?.activeModel;
      const modelText = activeModel
        ? `${activeModel.name || ""}${activeModel.modelId ? ` (${activeModel.modelId})` : ""}`.trim()
        : T("未配置（规则模式）", "Not configured (Rule mode)");
      const requireMgr = data?.approvalPolicy?.requireManagerApproval !== false;
      const approvalText = requireMgr
        ? T("两阶段复核", "Two-stage Approval")
        : T("单人自确认", "Single-step Self-Confirm");
      box.innerHTML = [
        `<div>${escapeHtml(T("业务内核：", "Kernel: "))}<strong>${escapeHtml(kernelText)}</strong></div>`,
        `<div>${escapeHtml(T("当前模型：", "Model: "))}<strong>${escapeHtml(modelText)}</strong></div>`,
        `<div>${escapeHtml(T("审批策略：", "Approval: "))}<strong>${escapeHtml(approvalText)}</strong></div>`,
      ].join("");
    } catch {
      box.textContent = T("智能助手服务暂不可达", "Assistant service unreachable");
    }
  }

  function toggleSettings(open) {
    state.settingsOpen = Boolean(open);
    const pop = ensureSettingsPopover();
    pop.classList.toggle("open", state.settingsOpen);
    document.querySelector(".hw-settings-gear-btn")?.classList.toggle("active", state.settingsOpen);
    if (state.settingsOpen) {
      void refreshSettingsAgentHealth();
    }
  }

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

  function postSessionSyncToFrames(excludeWindow) {
    if (!state.activeSession || !state.activeSession.sessionId) return;
    const payload = {
      type: "erp:session_sync",
      sessionId: state.activeSession.sessionId,
      operator: state.activeSession.operator || window.frappe?.session?.user || "",
    };
    const frame = document.querySelector(".hw-agent-embed-frame");
    if (frame && frame.contentWindow && frame.contentWindow !== excludeWindow) {
      try {
        frame.contentWindow.postMessage(payload, window.location.origin);
      } catch {
        // Ignore cross-origin fallback
      }
    }
  }

  function postContextToFrames() {
    const payload = { type: "erp:context", data: buildPageContext() };
    const frame = document.querySelector(".hw-agent-embed-frame");
    if (frame && frame.contentWindow) {
      try {
        frame.contentWindow.postMessage(payload, window.location.origin);
      } catch {
        // Ignore cross-origin fallback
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
        frame.addEventListener(
          "load",
          () => {
            postContextToFrames();
            postSessionSyncToFrames(null);
            if (state.pendingAgentTab && frame.contentWindow) {
              try {
                frame.contentWindow.postMessage(
                  { type: "erp:select_tab", tab: state.pendingAgentTab },
                  window.location.origin,
                );
              } catch {
                // Ignore cross-origin fallback
              }
              state.pendingAgentTab = "";
            }
          },
          { once: true },
        );
      }
      state.embedLoaded = true;
    }
    host.classList.toggle("open", state.embedOpen);
    updateNavActiveState();
    if (state.embedOpen) {
      postContextToFrames();
      postSessionSyncToFrames(null);
    }
  }

  function mountSidebarSection() {
    if (disabled()) return;
    const nav = document.querySelector(".hw-nav");
    if (!nav) return;

    // Remove legacy "Back to Native Navigation" & standalone language button cleanly
    nav.querySelectorAll(".hw-fallback, .hw-lang-toggle").forEach((el) => el.remove());

    // Add collapse toggle button inside sidebar brand header
    const brand = nav.querySelector(".hw-brand");
    if (brand && !brand.querySelector(".hw-nav-collapse-btn")) {
      const cBtn = document.createElement("button");
      cBtn.type = "button";
      cBtn.className = "hw-nav-collapse-btn";
      cBtn.title = T("收起左侧导航栏", "Collapse left sidebar");
      cBtn.setAttribute("aria-label", T("收起左侧导航栏", "Collapse left sidebar"));
      cBtn.innerHTML = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 18l-6-6 6-6"/></svg>`;
      cBtn.addEventListener("click", (evt) => {
        evt.stopPropagation();
        state.navCollapsed = true;
        toggleSettings(false);
        applyUiPrefs();
      });
      brand.appendChild(cBtn);
    }

    if (!nav.querySelector(".hw-copilot-nav-section")) {
      const section = document.createElement("div");
      section.className = "hw-copilot-nav-section";
      section.innerHTML = `
        <div class="hw-copilot-nav-label">${T("智能助手中枢", "Intelligent Assistant")}</div>
        <button type="button" class="hw-copilot-nav-btn" data-copilot="main">
          <span>★ ${T("智能对话中枢", "Command Center")}</span>
          <span class="hw-copilot-nav-pill">${T("统一", "Unified")}</span>
        </button>
      `;
      section.querySelector('[data-copilot="main"]')?.addEventListener("click", () => {
        toggleEmbedMain(true);
        const frame = document.querySelector(".hw-agent-embed-frame");
        if (frame && frame.contentWindow) {
          try {
            frame.contentWindow.postMessage({ type: "erp:select_tab", tab: "command" }, window.location.origin);
          } catch {
            // Ignore
          }
        }
      });

      nav.addEventListener("click", (evt) => {
        const target = evt.target;
        if (
          target &&
          target.closest &&
          !target.closest(".hw-copilot-nav-section, .hw-nav-footer, .hw-nav-collapse-btn") &&
          target.closest("button")
        ) {
          if (state.embedOpen) toggleEmbedMain(false);
        }
      });

      nav.appendChild(section);
    }

    // Mount bottom-left Settings Gear footer at the very bottom of sidebar
    if (!nav.querySelector(".hw-nav-footer")) {
      const footer = document.createElement("div");
      footer.className = "hw-nav-footer";
      footer.innerHTML = `
        <button type="button" class="hw-settings-gear-btn" aria-label="${T("系统设置", "Settings")}">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <circle cx="12" cy="12" r="3"></circle>
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path>
          </svg>
          <span>${T("设置", "Settings")}</span>
        </button>
      `;
      footer.querySelector(".hw-settings-gear-btn")?.addEventListener("click", (evt) => {
        evt.stopPropagation();
        toggleSettings(!state.settingsOpen);
      });
      nav.appendChild(footer);
    }

    ensureExpandNavButton();
    updateNavActiveState();
  }

  const PREVIEWABLE_FORM_DOCTYPES = new Set([
    "Quotation",
    "Sales Order",
    "Purchase Order",
    "Delivery Note",
    "Purchase Receipt",
    "Sales Invoice",
    "Purchase Invoice",
    "Payment Entry",
    "Stock Entry",
    "Stock Reconciliation",
  ]);

  const docPreviewState = {
    open: false,
    doctype: "",
    docname: "",
    bundle: null,
    activeKey: "",
    cache: {},
    sheetIndex: 0,
    imgZoom: 100,
    imgRotate: 0,
  };

  function closeErpDocPreviewModal() {
    docPreviewState.open = false;
    const backdrop = document.querySelector(".hw-doc-preview-backdrop");
    if (backdrop) backdrop.remove();
  }

  function renderDocPreviewBody(modal, fileEntry) {
    const body = modal.querySelector(".hw-doc-preview-body");
    const dlLink = modal.querySelector(".hw-doc-preview-download");
    if (!body) return;
    if (dlLink) {
      if (fileEntry && fileEntry.downloadUrl) {
        dlLink.href = fileEntry.downloadUrl;
        dlLink.setAttribute("download", fileEntry.filename || "");
        dlLink.style.display = "inline-flex";
      } else {
        dlLink.style.display = "none";
      }
    }
    if (!fileEntry) {
      body.innerHTML = `<div class="hw-doc-preview-empty">${escapeHtml(T("该单据暂无可预览文件", "No previewable files available"))}</div>`;
      return;
    }

    if (fileEntry.kind === "pdf") {
      body.innerHTML = `<iframe class="hw-doc-preview-pdf" src="${escapeHtml(fileEntry.streamUrl)}" title="${escapeHtml(fileEntry.filename || fileEntry.label)}"></iframe>`;
      return;
    }

    if (fileEntry.kind === "image") {
      docPreviewState.imgZoom = 100;
      docPreviewState.imgRotate = 0;
      body.innerHTML = `
        <div class="hw-doc-preview-img-bar">
          <button type="button" class="hw-doc-preview-tool" data-img-act="out">－ ${escapeHtml(T("缩小", "Zoom Out"))}</button>
          <span class="hw-doc-preview-zoom-val">100%</span>
          <button type="button" class="hw-doc-preview-tool" data-img-act="in">＋ ${escapeHtml(T("放大", "Zoom In"))}</button>
          <button type="button" class="hw-doc-preview-tool" data-img-act="rot">↻ ${escapeHtml(T("旋转", "Rotate"))}</button>
          <button type="button" class="hw-doc-preview-tool" data-img-act="reset">${escapeHtml(T("还原", "Reset"))}</button>
        </div>
        <div class="hw-doc-preview-img-stage">
          <img class="hw-doc-preview-img" src="${escapeHtml(fileEntry.streamUrl)}" alt="${escapeHtml(fileEntry.filename || fileEntry.label)}" />
        </div>
      `;
      const img = body.querySelector(".hw-doc-preview-img");
      const valEl = body.querySelector(".hw-doc-preview-zoom-val");
      const updateTransform = () => {
        if (img) img.style.transform = `scale(${docPreviewState.imgZoom / 100}) rotate(${docPreviewState.imgRotate}deg)`;
        if (valEl) valEl.textContent = `${docPreviewState.imgZoom}%`;
      };
      body.querySelectorAll("[data-img-act]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const act = btn.getAttribute("data-img-act");
          if (act === "in") docPreviewState.imgZoom = Math.min(200, docPreviewState.imgZoom + 20);
          if (act === "out") docPreviewState.imgZoom = Math.max(50, docPreviewState.imgZoom - 20);
          if (act === "rot") docPreviewState.imgRotate = (docPreviewState.imgRotate + 90) % 360;
          if (act === "reset") {
            docPreviewState.imgZoom = 100;
            docPreviewState.imgRotate = 0;
          }
          updateTransform();
        });
      });
      return;
    }

    const renderStructured = (payload) => {
      if (!payload) {
        body.innerHTML = `<div class="hw-doc-preview-empty">${escapeHtml(T("暂无可展示内容", "Nothing to display"))}</div>`;
        return;
      }
      if (payload.kind === "xlsx") {
        const sheets = Array.isArray(payload.sheets) ? payload.sheets : [];
        if (!sheets.length) {
          body.innerHTML = `<div class="hw-doc-preview-empty">${escapeHtml(T("表格文件为空", "Spreadsheet is empty"))}</div>`;
          return;
        }
        const safeIdx = Math.min(docPreviewState.sheetIndex, sheets.length - 1);
        const curSheet = sheets[safeIdx];
        const sheetTabs =
          sheets.length > 1
            ? `<div class="hw-doc-preview-sheets">${sheets
                .map(
                  (sh, i) =>
                    `<button type="button" class="hw-doc-preview-sheet-btn ${i === safeIdx ? "active" : ""}" data-sheet-idx="${i}">${escapeHtml(sh.name || String(i + 1))}</button>`
                )
                .join("")}</div>`
            : "";
        const rowsHtml = (curSheet.rows || [])
          .map((row, rIdx) => {
            const cells = (row || [])
              .map((cell) => {
                const tag = rIdx === 0 ? "th" : "td";
                return `<${tag}>${escapeHtml(cell)}</${tag}>`;
              })
              .join("");
            return `<tr>${cells}</tr>`;
          })
          .join("");
        body.innerHTML = `
          ${sheetTabs}
          <div class="hw-doc-preview-table-wrap">
            <table class="hw-doc-preview-table"><tbody>${rowsHtml}</tbody></table>
          </div>
        `;
        body.querySelectorAll("[data-sheet-idx]").forEach((btn) => {
          btn.addEventListener("click", () => {
            docPreviewState.sheetIndex = Number(btn.getAttribute("data-sheet-idx") || 0);
            renderStructured(payload);
          });
        });
        return;
      }

      if (payload.kind === "docx") {
        const blocks = Array.isArray(payload.blocks) ? payload.blocks : [];
        if (!blocks.length) {
          body.innerHTML = `<div class="hw-doc-preview-empty">${escapeHtml(T("文档内容为空", "Document has no text"))}</div>`;
          return;
        }
        const blocksHtml = blocks
          .map((blk) => {
            if (blk.type === "heading") {
              const cls = String(blk.style || "").toLowerCase() === "title" ? "hw-doc-word-title" : "hw-doc-word-h";
              return `<div class="${cls}">${escapeHtml(blk.text)}</div>`;
            }
            if (blk.type === "table") {
              const rows = (blk.rows || [])
                .map((r, ri) => {
                  const tag = ri === 0 ? "th" : "td";
                  return `<tr>${(r || []).map((c) => `<${tag}>${escapeHtml(c)}</${tag}>`).join("")}</tr>`;
                })
                .join("");
              return `<table class="hw-doc-preview-table hw-doc-word-table"><tbody>${rows}</tbody></table>`;
            }
            return `<p class="hw-doc-word-p">${escapeHtml(blk.text)}</p>`;
          })
          .join("");
        body.innerHTML = `<div class="hw-doc-preview-word">${blocksHtml}</div>`;
        return;
      }

      body.innerHTML = `<pre class="hw-doc-preview-text">${escapeHtml(payload.content || "")}</pre>`;
    };

    const cacheKey = fileEntry.previewDataUrl || fileEntry.fileKey;
    if (docPreviewState.cache[cacheKey]) {
      docPreviewState.sheetIndex = 0;
      renderStructured(docPreviewState.cache[cacheKey]);
      return;
    }

    body.innerHTML = `<div class="hw-doc-preview-loading">${escapeHtml(T("正在本地离线解析文件内容", "Parsing document locally"))}...</div>`;
    fetch(fileEntry.previewDataUrl, { credentials: "same-origin" })
      .then(async (resp) => {
        const json = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          const msg = json?.detail?.message || json?.detail || `HTTP ${resp.status}`;
          throw new Error(String(msg));
        }
        return json.data || json;
      })
      .then((data) => {
        docPreviewState.cache[cacheKey] = data;
        docPreviewState.sheetIndex = 0;
        if (docPreviewState.activeKey === fileEntry.fileKey) {
          renderStructured(data);
        }
      })
      .catch((err) => {
        if (docPreviewState.activeKey === fileEntry.fileKey) {
          body.innerHTML = `<div class="hw-doc-preview-error">${escapeHtml(T("离线解析失败：", "Offline preview failed: "))}${escapeHtml(err?.message || String(err))}</div>`;
        }
      });
  }

  async function openErpDocPreviewModal(doctype, docname) {
    if (!doctype || !docname) return;
    closeErpDocPreviewModal();
    docPreviewState.open = true;
    docPreviewState.doctype = doctype;
    docPreviewState.docname = docname;
    docPreviewState.bundle = null;
    docPreviewState.activeKey = "";
    docPreviewState.cache = {};
    docPreviewState.sheetIndex = 0;

    const backdrop = document.createElement("div");
    backdrop.className = "hw-doc-preview-backdrop";
    backdrop.innerHTML = `
      <div class="hw-doc-preview-modal" role="dialog" aria-modal="true">
        <div class="hw-doc-preview-head">
          <div class="hw-doc-preview-title-wrap">
            <strong class="hw-doc-preview-title">${escapeHtml(docname)}</strong>
            <span class="hw-doc-preview-status" style="display:none"></span>
            <span class="hw-doc-preview-offline-pill">${escapeHtml(T("本地离线预览 · 零云端外传", "Local Offline Preview"))}</span>
          </div>
          <div class="hw-doc-preview-actions">
            <a class="hw-doc-preview-download" target="_blank" rel="noopener noreferrer" style="display:none">↓ ${escapeHtml(T("下载原件", "Download"))}</a>
            <button type="button" class="hw-doc-preview-close" aria-label="${escapeHtml(T("关闭", "Close"))}">× ${escapeHtml(T("关闭", "Close"))}</button>
          </div>
        </div>
        <div class="hw-doc-preview-meta"></div>
        <div class="hw-doc-preview-tabs"></div>
        <div class="hw-doc-preview-body">
          <div class="hw-doc-preview-loading">${escapeHtml(T("正在校验权限并加载多格式单据预览", "Verifying permissions and loading preview"))}...</div>
        </div>
      </div>
    `;
    document.body.appendChild(backdrop);

    const modal = backdrop.querySelector(".hw-doc-preview-modal");
    backdrop.addEventListener("click", (evt) => {
      if (evt.target === backdrop) closeErpDocPreviewModal();
    });
    modal?.querySelector(".hw-doc-preview-close")?.addEventListener("click", closeErpDocPreviewModal);
    const escHandler = (evt) => {
      if (evt.key === "Escape" && docPreviewState.open) {
        closeErpDocPreviewModal();
        window.removeEventListener("keydown", escHandler);
      }
    };
    window.addEventListener("keydown", escHandler);

    const url = `${AGENT_API_BASE}/api/v2/documents/erp-doc/${encodeURIComponent(doctype)}/${encodeURIComponent(docname)}/bundle`;
    try {
      const resp = await fetch(url, { credentials: "same-origin" });
      const json = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        const msg = json?.detail?.message || json?.detail || `HTTP ${resp.status}`;
        throw new Error(String(msg));
      }
      const bundle = json.data || json;
      if (!docPreviewState.open || !document.body.contains(backdrop)) return;
      docPreviewState.bundle = bundle;

      const titleEl = modal.querySelector(".hw-doc-preview-title");
      const statusEl = modal.querySelector(".hw-doc-preview-status");
      const metaEl = modal.querySelector(".hw-doc-preview-meta");
      const tabsEl = modal.querySelector(".hw-doc-preview-tabs");

      if (titleEl) titleEl.textContent = bundle.title || docname;
      if (statusEl && bundle.status) {
        statusEl.textContent = bundle.status;
        statusEl.style.display = "inline-flex";
        statusEl.classList.toggle("cancelled", Number(bundle.docstatus) === 2);
      }
      if (metaEl) {
        const parts = [];
        if (bundle.partnerName) parts.push(`${T("往来方", "Party")}：${bundle.partnerName}`);
        if (bundle.grandTotalText) parts.push(`${T("总计", "Total")}：${bundle.grandTotalText}`);
        if (bundle.currency) parts.push(`${T("币种", "Currency")}：${bundle.currency}`);
        metaEl.textContent = parts.join("   ｜   ");
      }

      const files = Array.isArray(bundle.files) ? bundle.files : [];
      if (!files.length) {
        renderDocPreviewBody(modal, null);
        return;
      }

      const selectFile = (fileKey) => {
        docPreviewState.activeKey = fileKey;
        const active = files.find((f) => f.fileKey === fileKey) || files[0];
        tabsEl?.querySelectorAll(".hw-doc-preview-tab").forEach((b) => {
          b.classList.toggle("active", b.getAttribute("data-file-key") === active.fileKey);
        });
        renderDocPreviewBody(modal, active);
      };

      if (tabsEl) {
        tabsEl.innerHTML = files
          .map(
            (f) =>
              `<button type="button" class="hw-doc-preview-tab" data-file-key="${escapeHtml(f.fileKey)}">${escapeHtml(f.label)}</button>`
          )
          .join("");
        tabsEl.querySelectorAll(".hw-doc-preview-tab").forEach((btn) => {
          btn.addEventListener("click", () => selectFile(btn.getAttribute("data-file-key") || ""));
        });
      }

      selectFile(files[0].fileKey);
    } catch (err) {
      const body = modal?.querySelector(".hw-doc-preview-body");
      if (body) {
        body.innerHTML = `<div class="hw-doc-preview-error">${escapeHtml(T("无法加载单据预览：", "Unable to load preview: "))}${escapeHtml(err?.message || String(err))}</div>`;
      }
    }
  }

  function mountDocumentPreviewViewButton() {
    if (disabled()) return;
    const route = typeof window.frappe?.get_route === "function" ? window.frappe.get_route() : [];
    const frm = window.cur_frm || null;
    const isForm = route[0] === "Form";
    const doctype = isForm ? String(route[1] || frm?.doctype || "") : "";
    const docname = isForm ? String(route[2] || frm?.docname || "") : "";
    const isNew = Boolean(
      !docname ||
        docname.startsWith("new-") ||
        (frm && typeof frm.is_new === "function" && frm.is_new())
    );

    const activePage =
      frm?.page?.wrapper?.[0] ||
      document.querySelector(".page-container:not([style*='display: none'])") ||
      document.body;
    const actionsRoot = activePage?.querySelector?.(".page-head .page-actions");

    if (!isForm || !PREVIEWABLE_FORM_DOCTYPES.has(doctype) || isNew) {
      document.querySelectorAll(".hw-doc-view-btn").forEach((el) => el.remove());
      return;
    }
    if (!actionsRoot) return;

    const customActions = actionsRoot.querySelector(".custom-actions") || actionsRoot;

    // Locate and hide Frappe's native top-right "查看 / View" dropdown group so our button replaces it cleanly
    let nativeViewGroup = null;
    customActions.querySelectorAll(".inner-group-button, button").forEach((el) => {
      if (el.classList.contains("hw-doc-view-btn") || el.closest(".hw-doc-view-btn")) return;
      const rawLabel = el.getAttribute("data-label") || "";
      let decoded = rawLabel;
      try {
        decoded = decodeURIComponent(rawLabel);
      } catch {
        // ignore
      }
      const btnText = String(el.querySelector(":scope > button")?.textContent || el.textContent || "")
        .replace(/\s+/g, " ")
        .trim();
      const lower = `${decoded} ${btnText}`.toLowerCase();
      if (
        decoded === "View" ||
        decoded === "查看" ||
        btnText === "查看" ||
        btnText === "View" ||
        lower.startsWith("查看 ") ||
        lower.startsWith("view ")
      ) {
        const target = el.closest(".inner-group-button") || el;
        if (!nativeViewGroup) nativeViewGroup = target;
        target.style.setProperty("display", "none", "important");
        target.setAttribute("data-hw-native-view-hidden", "1");
      }
    });

    let btn = customActions.querySelector(".hw-doc-view-btn");
    if (!btn) {
      btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-default btn-sm hw-doc-view-btn";
      btn.innerHTML = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg><span>${escapeHtml(T("查看", "View"))}</span>`;
      btn.addEventListener("click", (evt) => {
        evt.preventDefault();
        evt.stopPropagation();
        const dt = btn.dataset.doctype || "";
        const dn = btn.dataset.docname || "";
        void openErpDocPreviewModal(dt, dn);
      });
      if (nativeViewGroup && nativeViewGroup.parentNode) {
        nativeViewGroup.parentNode.insertBefore(btn, nativeViewGroup.nextSibling);
      } else {
        customActions.appendChild(btn);
      }
    }
    btn.dataset.doctype = doctype;
    btn.dataset.docname = docname;
    btn.title = T("离线预览单据文件（支持多格式导出与附件）", "Offline document preview (PDF / Excel / Word & attachments)");
  }

  function handleBridgeMessage(evt) {
    if (evt.origin !== window.location.origin) return;
    const msg = evt.data;
    if (!msg || typeof msg !== "object") return;

    if (msg.type === "erp:get_context") {
      postContextToFrames();
      postSessionSyncToFrames(null);
      return;
    }
    if (msg.type === "erp:session_sync") {
      const sid = typeof msg.sessionId === "string" ? msg.sessionId.trim() : "";
      const op = typeof msg.operator === "string" ? msg.operator.trim() : "";
      state.activeSession = {
        sessionId: sid,
        operator: op || window.frappe?.session?.user || "",
      };
      postSessionSyncToFrames(evt.source);
      return;
    }
    if (msg.type === "erp:open_erp_view") {
      const replyPageAction = (status, detail) => {
        const resPayload = {
          type: "erp:page_action_result",
          data: {
            callId: typeof msg.callId === "string" ? msg.callId : "",
            runId: typeof msg.runId === "string" ? msg.runId : "",
            action: "open_erp_view",
            status,
            detail,
          },
        };
        const frame = document.querySelector(".hw-agent-embed-frame");
        if (frame && frame.contentWindow) {
          try {
            frame.contentWindow.postMessage(resPayload, window.location.origin);
          } catch {
            // ignore
          }
        }
      };

      const route = Array.isArray(msg.erpRoute)
        ? msg.erpRoute
        : Array.isArray(msg.route)
          ? msg.route
          : msg.doctype
            ? msg.docname
              ? ["Form", msg.doctype, msg.docname]
              : ["List", msg.doctype]
            : [];
      const routeRoot = route[0];
      const routeSafe =
        route.length >= 2 &&
        (routeRoot === "Form" || routeRoot === "List") &&
        route.every(
          (seg) =>
            typeof seg === "string" &&
            seg.trim().length > 0 &&
            seg.length <= 160 &&
            !/(?:javascript:|https?:\/\/|\.\.|[\r\n])/i.test(seg),
        ) &&
        !FORBIDDEN_EMAIL_DOCTYPES.has(String(route[1]).trim().toLowerCase());

      if (!routeSafe) {
        replyPageAction("failed", T("仅允许定位白名单业务单据或列表页面。", "Only whitelisted business forms or lists can be opened."));
        return;
      }

      const curFrm = window.cur_frm;
      const hasDirtyForm = Boolean(curFrm && typeof curFrm.is_dirty === "function" && curFrm.is_dirty());
      const sameTarget =
        routeRoot === "Form" && curFrm && curFrm.doctype === route[1] && curFrm.docname === route[2];
      if (msg.protectUnsaved !== false && hasDirtyForm && !sameTarget) {
        replyPageAction(
          "blocked_unsaved",
          T("当前表单有未保存修改，已暂停跳转以保护内容。", "Unsaved form changes detected; navigation paused."),
        );
        return;
      }

      toggleEmbedMain(false);
      if (typeof window.frappe?.set_route === "function") {
        void Promise.resolve(window.frappe.set_route(...route))
          .then(() => {
            replyPageAction(
              "navigated",
              T("已定位目标业务页面，请核对后由有权人员办理。", "Target business view opened for authorized handling."),
            );
          })
          .catch(() => {
            replyPageAction("failed", T("当前页面路由不可用，无法自动定位。", "Route navigation is unavailable in the current view."));
          });
      } else {
        replyPageAction("failed", T("当前页面路由不可用，无法自动定位。", "Route navigation is unavailable in the current view."));
      }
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
      if (state.embedOpen) {
        toggleEmbedMain(false);
      }
      window.HwGhostCursor.onStateChange((st) => {
        const frame = document.querySelector(".hw-agent-embed-frame");
        if (frame && frame.contentWindow) {
          try {
            frame.contentWindow.postMessage({ type: "erp:visual_state", data: st }, window.location.origin);
          } catch {
            // ignore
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

  let bootstrapped = false;
  let bootstrapAttempts = 0;

  function bootstrap() {
    if (disabled() || bootstrapped) return;
    if (!window.frappe || !window.frappe.session) {
      if (bootstrapAttempts < 20) {
        bootstrapAttempts += 1;
        setTimeout(bootstrap, 150);
      }
      return;
    }
    if (window.frappe.session.user === "Guest") return;
    bootstrapped = true;
    loadUiPrefs();
    applyUiPrefs();
    installNativeLeakGuard();
    installNoInternalEmailGuard();
    installListViewColumnOrderPatch();
    enforceUnifiedShell();
    purgeInternalEmailUI();
    ensureExpandNavButton();
    ensureSettingsPopover();
    mountSidebarSection();
    postContextToFrames();

    const observer = new MutationObserver(() => {
      mountSidebarSection();
      enforceUnifiedShell();
      purgeInternalEmailUI();
      renderRightProgressPanel();
      void renderInlineAddressContactBox();
      mountDocumentPreviewViewButton();
    });
    observer.observe(document.body, { childList: true, subtree: true });

    if (window.frappe.router && typeof window.frappe.router.on === "function") {
      window.frappe.router.on("change", () => {
        installListViewColumnOrderPatch();
        enforceUnifiedShell();
        purgeInternalEmailUI();
        postContextToFrames();
        setTimeout(() => {
          renderRightProgressPanel();
          void renderInlineAddressContactBox();
          mountDocumentPreviewViewButton();
        }, 220);
      });
    }
    if (typeof window.$ === "function") {
      window.$(document).on("form-refresh", () => {
        purgeInternalEmailUI();
        renderRightProgressPanel();
        void renderInlineAddressContactBox();
        mountDocumentPreviewViewButton();
      });
    }
    renderRightProgressPanel();
    void renderInlineAddressContactBox();
    mountDocumentPreviewViewButton();
    window.addEventListener("popstate", () => {
      enforceUnifiedShell();
      purgeInternalEmailUI();
      setTimeout(() => {
        renderRightProgressPanel();
        void renderInlineAddressContactBox();
        mountDocumentPreviewViewButton();
      }, 220);
    });
    window.addEventListener("message", handleBridgeMessage);
  }

  if (!disabled() && window.frappe?.views?.ListView) {
    installListViewColumnOrderPatch();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => setTimeout(bootstrap, 300));
  } else {
    setTimeout(bootstrap, 300);
  }
})();
