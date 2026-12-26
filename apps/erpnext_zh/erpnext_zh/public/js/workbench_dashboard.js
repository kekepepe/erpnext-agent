/* Executive Business Dashboard (V22-REQ-07)
 * Read-only management dashboard mounted on /desk/hardware-workbench.
 * Three domains (Sales, Inventory, Finance), 15 clickable drilldown metrics,
 * role-scoped rendering (full / inventory_only / none), and one-click navigation
 * to original ERPNext documents.
 */
(() => {
  const isEn = () => String(frappe.boot?.lang || "zh").toLowerCase().startsWith("en");
  const T = (zh, en) => (isEn() ? en : zh);
  const esc = value => (frappe.utils?.escape_html ? frappe.utils.escape_html(String(value ?? "")) : String(value ?? ""));

  const SLOW_DAYS_OPTIONS = [30, 60, 90, 180];

  function currentMonthStr() {
    const today = typeof frappe.datetime?.get_today === "function"
      ? String(frappe.datetime.get_today())
      : new Date().toISOString().slice(0, 10);
    return today.slice(0, 7);
  }

  function toNumber(value) {
    if (value === null || value === undefined || value === "") return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }

  function formatMoney(value, currency = "CNY") {
    const n = toNumber(value);
    if (n === null) return "—";
    const sign = n < 0 ? "-" : "";
    const abs = Math.abs(n);
    const formatted = abs.toLocaleString(isEn() ? "en-US" : "zh-CN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    const code = String(currency || "CNY").toUpperCase();
    const symbol = code === "CNY" || code === "RMB"
      ? "¥"
      : code === "USD"
        ? "$"
        : code === "EUR"
          ? "€"
          : code === "GBP"
            ? "£"
            : `${code} `;
    return `${sign}${symbol}${formatted}`;
  }

  function renderCurrencyBreakdownHtml(breakdown, baseCurrency = "CNY", compact = false) {
    if (!Array.isArray(breakdown) || !breakdown.length) return "";
    const baseCode = String(baseCurrency || "CNY").toUpperCase();
    const hasMultiOrForeign = breakdown.length > 1 || breakdown.some(
      item => item && String(item.currency || baseCode).toUpperCase() !== baseCode
    );
    if (!hasMultiOrForeign) return "";
    let totalBase = 0;
    const parts = breakdown.map(item => {
      const cur = String(item?.currency || baseCode).toUpperCase();
      const origAmt = toNumber(item?.amount ?? item?.original_amount);
      const baseAmt = toNumber(item?.base_amount);
      if (baseAmt !== null) totalBase += baseAmt;
      const origStr = `${cur} ${formatMoney(origAmt, cur)}`;
      if (cur !== baseCode && baseAmt !== null) {
        return `${origStr}（${T("折合", "Base")} ${formatMoney(baseAmt, baseCode)}）`;
      }
      return origStr;
    });
    const totalStr = `${T("本位币合计", "Base Total")} ${formatMoney(totalBase, baseCode)}`;
    if (compact) {
      return `<div class="hw-dash-currency-breakdown" style="margin-top:4px;font-size:11px;color:#475569;line-height:1.4;">${esc(T("原币汇总：", "Original Currencies: "))}${esc(parts.join(" + "))} · <b>${esc(totalStr)}</b></div>`;
    }
    return `<div class="hw-dash-drill-currency-breakdown" style="padding:8px 12px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;font-size:12px;color:#334155;"><b>${esc(T("多币种原币汇总：", "Multi-Currency Breakdown: "))}</b>${esc(parts.join(" + "))} · <b>${esc(totalStr)}</b></div>`;
  }

  function formatInt(value) {
    const n = toNumber(value);
    if (n === null) return "—";
    return Math.round(n).toLocaleString(isEn() ? "en-US" : "zh-CN");
  }

  function formatQty(value) {
    const n = toNumber(value);
    if (n === null) return "—";
    if (Math.abs(n - Math.round(n)) < 1e-6) return formatInt(n);
    return n.toLocaleString(isEn() ? "en-US" : "zh-CN", {
      minimumFractionDigits: 0,
      maximumFractionDigits: 2,
    });
  }

  function formatPct(value) {
    const n = toNumber(value);
    if (n === null) return "—";
    return `${n.toFixed(1)}%`;
  }

  function formatDays(value) {
    const n = toNumber(value);
    if (n === null) return "—";
    const unit = T("天", "d");
    return `${n.toFixed(1)} ${unit}`;
  }

  function pickMetric(domain, keys, fallbackIndex = -1) {
    if (!domain || typeof domain !== "object") return {};
    const listSources = [domain.metrics, domain.cards, domain.items];
    for (const src of listSources) {
      if (Array.isArray(src)) {
        for (const key of keys) {
          const hit = src.find(item => item && (item.metric_key === key || item.key === key || item.id === key));
          if (hit) return hit;
        }
        if (fallbackIndex >= 0 && src[fallbackIndex] && typeof src[fallbackIndex] === "object") {
          return src[fallbackIndex];
        }
      } else if (src && typeof src === "object") {
        for (const key of keys) {
          if (src[key] && typeof src[key] === "object") return src[key];
        }
      }
    }
    for (const key of keys) {
      if (domain[key] && typeof domain[key] === "object") return domain[key];
    }
    return {};
  }

  function metricKeyOf(metric, fallbackKey) {
    return String(metric?.metric_key || metric?.key || fallbackKey);
  }

  function extractRankingList(metric) {
    const raw = metric?.top_items || metric?.ranking || metric?.rows || metric?.items || metric?.list || [];
    return Array.isArray(raw) ? raw : [];
  }

  function resolveMetricStatus(metric) {
    if (!metric || typeof metric !== "object") return "ok";
    const status = String(metric.status || metric.honesty_status || "").toLowerCase();
    const missingCost = toNumber(metric.missing_cost_count ?? metric.missing_cost_lines ?? 0) || 0;
    if (
      metric.pending_verification ||
      metric.is_pending ||
      metric.needs_verification ||
      status === "pending_verification" ||
      status === "no_activity" ||
      status === "no_invoice" ||
      missingCost > 0
    ) {
      return "pending_verification";
    }
    if (status === "danger") return "danger";
    if (status === "warn" || status === "warning") return "warn";
    return "ok";
  }

  function isPendingStatus(metric) {
    return resolveMetricStatus(metric) === "pending_verification";
  }

  function navigateToTarget(target, row, contextCompany) {
    const rt = target && typeof target === "object" ? target : (row?.route_target || null);
    if (rt && rt.type === "inventory") {
      frappe.route_options = {
        company: rt.company || contextCompany || "",
        warehouse: rt.warehouse || row?.warehouse || "",
        keyword: rt.item_code || rt.keyword || row?.item_code || "",
      };
      frappe.set_route("hardware-inventory");
      return true;
    }
    if (rt && rt.type === "form" && rt.doctype && (rt.name || rt.docname)) {
      frappe.set_route("Form", rt.doctype, rt.name || rt.docname);
      return true;
    }
    const dt = rt?.doctype || row?.doctype;
    const dn = rt?.name || rt?.docname || row?.docname || row?.name;
    if (dt && dn) {
      frappe.set_route("Form", dt, dn);
      return true;
    }
    return false;
  }

  function renderMetricCard({
    metricKey,
    title,
    valueText,
    subtext = "",
    badgeText = "",
    badgeTone = "warn",
    accent = "",
    extraHtml = "",
    status = "ok",
    currencyBreakdown = null,
    baseCurrency = "CNY",
  }) {
    const badgeHtml = badgeText
      ? `<span class="hw-dash-pill is-${esc(badgeTone)}" data-status="${esc(status)}">${esc(badgeText)}</span>`
      : "";
    const breakdownHtml = renderCurrencyBreakdownHtml(currencyBreakdown, baseCurrency, true);
    return `
      <button type="button" class="hw-dash-card${accent ? ` is-${esc(accent)}` : ""}" data-metric-key="${esc(metricKey)}" data-metric-title="${esc(title)}" data-metric-status="${esc(status)}">
        <div class="hw-dash-card-head">
          <span class="hw-dash-card-title">${esc(title)}</span>
          ${badgeHtml}
        </div>
        <div class="hw-dash-card-value">${esc(valueText)}</div>
        ${subtext ? `<div class="hw-dash-card-sub">${esc(subtext)}</div>` : ""}
        ${breakdownHtml}
        ${extraHtml}
        <div class="hw-dash-card-cta">${esc(T("点击查看明细 →", "View details →"))}</div>
      </button>
    `;
  }

  function renderRankingCard({
    metricKey,
    title,
    items,
    currency,
    emptyText,
    mode,
  }) {
    const topItems = items.slice(0, 5);
    const maxAmount = topItems.reduce((m, item) => Math.max(m, Math.abs(toNumber(item.amount ?? item.net_amount ?? item.net_sales ?? item.value) || 0)), 0);
      const rowsHtml = topItems.length
      ? topItems.map((item, idx) => {
          const partyKey = String(item.filter_party ?? item.party ?? item.customer ?? item.salesperson ?? item.sales_person ?? item.owner ?? item.name ?? "");
          const partyLabel = String(item.label ?? item.display_name ?? item.party_name ?? item.customer_name ?? item.salesperson_name ?? item.sales_person_name ?? partyKey);
          const amountVal = toNumber(item.amount ?? item.invoice_amount ?? item.net_amount ?? item.net_sales ?? item.value);
          const pctVal = toNumber(item.share_pct ?? item.pct ?? item.ratio_pct);
          const countVal = toNumber(item.doc_count ?? item.invoice_count ?? item.order_count ?? item.count);
          const orderAmt = toNumber(item.order_amount ?? item.sales_order_amount);
          const barPct = maxAmount > 0 && amountVal !== null
            ? Math.max(4, Math.min(100, Math.round((Math.abs(amountVal) / maxAmount) * 100)))
            : 0;
          const metaParts = [];
          if (pctVal !== null) metaParts.push(formatPct(pctVal));
          if (countVal !== null) metaParts.push(`${formatInt(countVal)}${T("单", " docs")}`);
          if (mode === "salesperson" && orderAmt !== null && orderAmt > 0) {
            metaParts.push(`${T("订单额", "Orders")} ${formatMoney(orderAmt, currency)}`);
          }
          return `
            <button type="button" class="hw-dash-rank-row" data-metric-key="${esc(metricKey)}" data-metric-title="${esc(title)}" data-filter-party="${esc(partyKey)}" data-filter-label="${esc(partyLabel)}">
              <span class="hw-dash-rank-no">${esc(idx + 1)}</span>
              <span class="hw-dash-rank-main">
                <span class="hw-dash-rank-top">
                  <span class="hw-dash-rank-name" title="${esc(partyLabel)}">${esc(partyLabel)}</span>
                  <strong class="hw-dash-rank-val">${esc(formatMoney(amountVal, currency))}</strong>
                </span>
                <span class="hw-dash-rank-track"><span class="hw-dash-rank-bar" style="width:${barPct}%"></span></span>
                ${metaParts.length ? `<span class="hw-dash-rank-meta">${esc(metaParts.join(" · "))}</span>` : ""}
              </span>
            </button>
          `;
        }).join("")
      : `<div class="hw-dash-rank-empty">${esc(emptyText)}</div>`;

    return `
      <div class="hw-dash-card is-ranking" data-ranking-card="${esc(metricKey)}">
        <button type="button" class="hw-dash-rank-head-btn" data-metric-key="${esc(metricKey)}" data-metric-title="${esc(title)}">
          <span class="hw-dash-card-title">${esc(title)}</span>
          <span class="hw-dash-rank-more">${esc(T("查看全部排行 →", "View full ranking →"))}</span>
        </button>
        <div class="hw-dash-rank-list">${rowsHtml}</div>
      </div>
    `;
  }

  function openDrilldown(options = {}) {
    const state = {
      metricKey: String(options.metricKey || options.metric_key || ""),
      title: String(options.title || T("经营指标明细", "Metric Breakdown")),
      company: String(options.company || ""),
      month: String(options.month || currentMonthStr()),
      slowDays: Number(options.slowDays || options.slow_days || 90) || 90,
      filterParty: String(options.filterParty || options.filter_party || ""),
      filterLabel: String(options.filterLabel || options.filter_party || ""),
      subtab: String(options.subtab || ""),
      page: Number(options.page || 1) || 1,
      pageSize: Number(options.pageSize || options.page_size || 50) || 50,
      secondaryPage: Number(options.secondaryPage || options.secondary_page || 1) || 1,
      secondaryPageSize: Number(options.secondaryPageSize || options.secondary_page_size || 50) || 50,
      secondaryServerPaged: false,
      splitView: "all",
      currency: String(options.companyCurrency || options.company_currency || options.currency || "CNY"),
      companyCurrency: String(options.companyCurrency || options.company_currency || options.currency || "CNY"),
      lastData: null,
      activeInlineTabIndex: null,
    };
    let requestSeq = 0;

    const dialog = new frappe.ui.Dialog({
      title: state.title,
      size: "extra-large",
      fields: [{fieldname: "body_html", fieldtype: "HTML"}],
    });
    const wrap = dialog.fields_dict.body_html.$wrapper;

    function formatCell(col, row, rawVal) {
      const colType = String(col.type || col.fieldtype || "text").toLowerCase();
      const colKey = col.key || col.fieldname || "";
      const rowTarget = (rawVal && typeof rawVal === "object" && rawVal.route_target)
        ? rawVal.route_target
        : (col.route_target_field ? row[col.route_target_field] : row.route_target);
      const displayVal = rawVal && typeof rawVal === "object" && "label" in rawVal ? rawVal.label : rawVal;

      if (colType === "doc_link" || (rowTarget && colKey === (rowTarget.column || colKey) && (colKey === "docname" || colKey === "name" || colKey === "voucher_no" || colKey === "sales_order" || colKey === "item_code"))) {
        if (!displayVal) return "—";
        let targetObj = null;
        if (rawVal && typeof rawVal === "object" && rawVal.route_target) {
          targetObj = rawVal.route_target;
        } else if (col.route_target_field && row[col.route_target_field]) {
          targetObj = row[col.route_target_field];
        } else if (col.target_type === "inventory") {
          targetObj = {
            type: "inventory",
            company: state.company,
            warehouse: row.warehouse || "",
            item_code: String(displayVal),
          };
        } else if (col.doctype) {
          targetObj = {
            type: "form",
            doctype: col.doctype,
            name: String(displayVal),
          };
        } else {
          targetObj = rowTarget || {
            type: col.target_type || "form",
            doctype: row.doctype || "",
            name: String(displayVal),
            warehouse: row.warehouse || "",
            item_code: row.item_code || "",
          };
        }
        const encoded = esc(JSON.stringify(targetObj));
        const linkHtml = `<button type="button" class="hw-dash-doc-link" data-route-target="${encoded}">${esc(displayVal)}</button>`;
        if ((state.metricKey === "customer_sales_ranking" || state.metricKey === "salesperson_performance") && (colKey === "party_name" || colKey === "salesperson_name")) {
          const pVal = String(row.party ?? row.salesperson ?? displayVal);
          return `${linkHtml} <button type="button" class="btn btn-xs btn-default hw-dash-inline-drill" data-drill-party="${esc(pVal)}" data-drill-label="${esc(displayVal)}">${esc(T("看原单", "Docs"))}</button>`;
        }
        return linkHtml;
      }

      if (colType === "party_link" || colType === "drill_party") {
        if (!displayVal) return "—";
        const pVal = String(row.filter_party ?? row.party ?? row.customer ?? row.sales_person ?? row.owner ?? displayVal);
        return `<button type="button" class="hw-dash-doc-link" data-drill-party="${esc(pVal)}" data-drill-label="${esc(displayVal)}">${esc(displayVal)}</button>`;
      }

      if (colType === "money" || colType === "currency") {
        // Base-currency amounts must always display the company base currency symbol (never mislabel with foreign row.currency).
        const cellCurrency = col.currency || (col.currency_field ? row[col.currency_field] : "") || state.companyCurrency || state.currency || "CNY";
        return esc(formatMoney(displayVal, cellCurrency));
      }
      if (colType === "percent" || colType === "pct") {
        return esc(displayVal === null || displayVal === undefined || displayVal === "" ? T("待核实", "Pending") : formatPct(displayVal));
      }
      if (colType === "number" || colType === "qty" || colType === "float" || colType === "int") {
        return esc(displayVal === null || displayVal === undefined || displayVal === "" ? "—" : formatQty(displayVal));
      }
      if (colType === "badge" || colType === "status") {
        if (!displayVal) return "—";
        const tone = String(row[`${colKey}_tone`] || col.tone || "neutral");
        return `<span class="hw-dash-pill is-${esc(tone)}">${esc(displayVal)}</span>`;
      }
      if (displayVal === null || displayVal === undefined || displayVal === "") return "—";
      return esc(displayVal);
    }

    function renderTableBlock(columns, rows, emptyText) {
      const cols = Array.isArray(columns) ? columns : [];
      const list = Array.isArray(rows) ? rows : [];
      if (!list.length) {
        return `<div class="hw-dash-drill-empty">${esc(emptyText || T("当前条件下暂无明细记录。", "No detail records found for current filters."))}</div>`;
      }
      const alignClass = col => {
        const t = String(col.type || col.fieldtype || "").toLowerCase();
        if (col.align === "right" || ["money", "currency", "number", "qty", "float", "int", "percent", "pct"].includes(t)) {
          return " text-right hw-inv-num";
        }
        if (col.align === "center") return " text-center";
        return "";
      };
      return `
        <div class="hw-dash-drill-table-wrap">
          <table class="hw-dash-drill-table">
            <thead>
              <tr>
                ${cols.map(c => `<th class="${alignClass(c)}">${esc(c.label || c.key || "")}</th>`).join("")}
              </tr>
            </thead>
            <tbody>
              ${list.map((row, rowIdx) => `
                <tr data-row-idx="${rowIdx}">
                  ${cols.map(c => {
                    const key = c.key || c.fieldname || "";
                    const cellHtml = formatCell(c, row, row[key]);
                    return `<td class="${alignClass(c)}">${cellHtml}</td>`;
                  }).join("")}
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      `;
    }

    function renderPayload(data) {
      state.lastData = data;
      const modalTitle = data.title || state.title;
      if (typeof dialog.set_title === "function") dialog.set_title(modalTitle);
      const baseCurrency = data.company_currency || data.currency || state.companyCurrency || state.currency || "CNY";
      state.companyCurrency = baseCurrency;
      state.currency = baseCurrency;

      const summaryCards = Array.isArray(data.summary_cards) ? data.summary_cards : [];
      const subtabs = Array.isArray(data.subtabs) ? data.subtabs : [];
      const activeSubtabKey = String(data.active_subtab ?? state.subtab ?? "").trim();
      const activeSubtab = subtabs.length
        ? (state.activeInlineTabIndex !== null && subtabs[state.activeInlineTabIndex]
            ? subtabs[state.activeInlineTabIndex]
            : (activeSubtabKey
                ? subtabs.find(t => String(t.key ?? t.id ?? "").trim() === activeSubtabKey)
                : null)
              || subtabs.find(t => Boolean(t.active))
              || subtabs[0])
        : null;
      if (activeSubtab) {
        const resolvedSubtabKey = String(data.active_subtab ?? activeSubtab.key ?? activeSubtab.id ?? "").trim();
        if (resolvedSubtabKey) state.subtab = resolvedSubtabKey;
      } else if (data.active_subtab !== undefined) {
        state.subtab = String(data.active_subtab || "").trim();
      }

      const primaryColumns = (activeSubtab && Array.isArray(activeSubtab.columns)) ? activeSubtab.columns : (data.columns || []);
      const primaryRows = (activeSubtab && Array.isArray(activeSubtab.rows)) ? activeSubtab.rows : (data.rows || []);
      const secondary = data.secondary_table && typeof data.secondary_table === "object" ? data.secondary_table : null;

      const total = Number(data.total ?? data.total_rows ?? data.total_count ?? primaryRows.length) || 0;
      const pageSize = Number(data.page_size || state.pageSize || 50) || 50;
      const curPage = Number(data.page || state.page || 1) || 1;
      const totalPages = Math.max(1, Math.ceil(total / pageSize));
      state.page = curPage;

      const secAllRows = secondary && Array.isArray(secondary.rows) ? secondary.rows : [];
      const secTotal = secondary
        ? (Number(secondary.total ?? secondary.total_rows ?? secondary.total_count ?? secAllRows.length) || 0)
        : 0;
      const secPageSize = secondary
        ? (Number(secondary.page_size || state.secondaryPageSize || pageSize || 50) || 50)
        : (state.secondaryPageSize || 50);
      const secServerPaged = Boolean(
        secondary &&
        (secondary.total !== undefined || secondary.total_rows !== undefined || secondary.total_count !== undefined) &&
        secTotal > secAllRows.length
      );
      state.secondaryServerPaged = secServerPaged;
      const secTotalPages = Math.max(1, Math.ceil(secTotal / secPageSize));
      const secCurPage = secServerPaged
        ? Math.min(secTotalPages, Math.max(1, Number(secondary.page || state.secondaryPage || 1) || 1))
        : Math.min(secTotalPages, Math.max(1, state.secondaryPage || 1));
      state.secondaryPage = secCurPage;
      const secDisplayRows = secServerPaged
        ? secAllRows
        : secAllRows.slice((secCurPage - 1) * secPageSize, secCurPage * secPageSize);

      if (!secondary) {
        state.splitView = "all";
      }

      const subtitleHtml = (data.subtitle || data.formula_note)
        ? `
          <div class="hw-dash-drill-note">
            ${data.subtitle ? `<div class="hw-dash-drill-subtitle">${esc(data.subtitle)}</div>` : ""}
            ${data.formula_note ? `<div class="hw-dash-drill-formula">${esc(T("统计口径：", "Formula: "))}${esc(data.formula_note)}</div>` : ""}
          </div>
        `
        : "";

      const filterBarHtml = state.filterParty
        ? `
          <div class="hw-dash-drill-filter">
            <span>${esc(T("当前穿透对象：", "Filtered Party: "))}<b>${esc(state.filterLabel || state.filterParty)}</b></span>
            <button type="button" class="btn btn-xs btn-default hw-dash-clear-party">${esc(T("返回全部明细", "Show All"))}</button>
          </div>
        `
        : "";

      const summaryHtml = summaryCards.length
        ? `
          <div class="hw-dash-drill-summary">
            ${summaryCards.map(c => {
              const tone = c.tone ? ` is-${esc(c.tone)}` : "";
              const val = c.display_value ?? c.value ?? "—";
              return `
                <div class="hw-dash-drill-kpi${tone}">
                  <span>${esc(c.label || "")}</span>
                  <b>${esc(val)}</b>
                  ${c.subtext ? `<small>${esc(c.subtext)}</small>` : ""}
                </div>
              `;
            }).join("")}
          </div>
        `
        : "";

      const currencyBreakdownHtml = renderCurrencyBreakdownHtml(data.currency_breakdown, baseCurrency, false);

      const subtabsHtml = subtabs.length
        ? `
          <div class="hw-dash-drill-tabs" role="tablist">
            ${subtabs.map((tab, idx) => {
              const key = String(tab.key ?? tab.id ?? idx);
              const active = activeSubtab === tab;
              const rawLabel = String(tab.label || key);
              const hasCountInLabel = /[\(（]\s*\d+\s*[\)）]/.test(rawLabel);
              const tabLabel = (tab.count !== undefined && tab.count !== null && !hasCountInLabel)
                ? `${rawLabel} (${tab.count})`
                : rawLabel;
              return `<button type="button" role="tab" aria-selected="${active ? "true" : "false"}" class="hw-dash-drill-tab${active ? " is-active" : ""}" data-subtab-idx="${idx}" data-subtab-key="${esc(key)}" data-subtab-metric="${esc(tab.metric_key || "")}">${esc(tabLabel)}</button>`;
            }).join("")}
          </div>
        `
        : "";

      const primaryTitle = data.primary_title || activeSubtab?.title || (secondary ? T("主表明细", "Primary Table") : "");
      const secondaryTitle = secondary ? (secondary.title || T("关联构成明细", "Related Breakdown")) : "";
      const splitTabsHtml = secondary
        ? `
          <div class="hw-dash-drill-tabs hw-dash-split-tabs" role="tablist">
            <button type="button" role="tab" class="hw-dash-drill-tab hw-dash-split-tab${state.splitView === "all" ? " is-active" : ""}" data-split-view="all">${esc(T("双表对照", "Split View"))}</button>
            <button type="button" role="tab" class="hw-dash-drill-tab hw-dash-split-tab${state.splitView === "primary" ? " is-active" : ""}" data-split-view="primary">${esc(primaryTitle)}（${esc(total)}${esc(T("条", " rows"))}）</button>
            <button type="button" role="tab" class="hw-dash-drill-tab hw-dash-split-tab${state.splitView === "secondary" ? " is-active" : ""}" data-split-view="secondary">${esc(secondaryTitle)}（${esc(secTotal)}${esc(T("条", " rows"))}）</button>
          </div>
        `
        : "";

      const showPrimary = !secondary || state.splitView === "all" || state.splitView === "primary";
      const showSecondary = Boolean(secondary) && (state.splitView === "all" || state.splitView === "secondary");

      const pagerHtml = totalPages > 1 || total > 0 || subtabs.length > 0
        ? `
          <div class="hw-dash-drill-pager" data-pager-role="primary">
            <span>${esc(T("共", "Total"))} ${esc(total)} ${esc(T("条记录", "records"))} · ${esc(T("第", "Page"))} ${esc(curPage)} / ${esc(totalPages)} ${esc(T("页", ""))}</span>
            <div class="hw-dash-drill-pager-btns">
              <button type="button" class="btn btn-xs btn-default hw-dash-drill-prev"${curPage <= 1 ? " disabled" : ""}>${esc(T("上一页", "Previous"))}</button>
              <button type="button" class="btn btn-xs btn-default hw-dash-drill-next"${curPage >= totalPages ? " disabled" : ""}>${esc(T("下一页", "Next"))}</button>
            </div>
          </div>
        `
        : "";

      const primarySectionHtml = showPrimary
        ? `
          <div class="hw-dash-drill-sec" data-table-role="primary">
            ${primaryTitle ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;"><h5 style="margin:0;">${esc(primaryTitle)}</h5><span class="hw-dash-pill is-neutral">${esc(T("共", "Total"))} ${esc(total)} ${esc(T("条记录", "records"))}</span></div>` : ""}
            ${renderTableBlock(primaryColumns, primaryRows, data.empty_text)}
            ${pagerHtml}
          </div>
        `
        : "";

      const secondaryPagerHtml = secondary && (secTotalPages > 1 || secTotal > 0)
        ? `
          <div class="hw-dash-drill-pager hw-dash-sec-pager" data-pager-role="secondary" style="margin-top:8px;">
            <span>${esc(T("共", "Total"))} ${esc(secTotal)} ${esc(T("条记录", "records"))} · ${esc(T("第", "Page"))} ${esc(secCurPage)} / ${esc(secTotalPages)} ${esc(T("页", ""))}</span>
            <div class="hw-dash-drill-pager-btns">
              <button type="button" class="btn btn-xs btn-default hw-dash-sec-prev"${secCurPage <= 1 ? " disabled" : ""}>${esc(T("上一页", "Previous"))}</button>
              <button type="button" class="btn btn-xs btn-default hw-dash-sec-next"${secCurPage >= secTotalPages ? " disabled" : ""}>${esc(T("下一页", "Next"))}</button>
            </div>
          </div>
        `
        : "";

      const secondaryHtml = showSecondary
        ? `
          <div class="hw-dash-drill-sec" data-table-role="secondary">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
              <h5 style="margin:0;">${esc(secondaryTitle)}</h5>
              <span class="hw-dash-pill is-neutral">${esc(T("共", "Total"))} ${esc(secTotal)} ${esc(T("条记录", "records"))}</span>
            </div>
            ${renderTableBlock(secondary.columns, secDisplayRows, secondary.empty_text || T("暂无关联明细。", "No related records."))}
            ${secondaryPagerHtml}
          </div>
        `
        : "";

      wrap.html(`
        <div class="hw-dash-drill-body">
          ${subtitleHtml}
          ${filterBarHtml}
          ${summaryHtml}
          ${currencyBreakdownHtml}
          ${subtabsHtml}
          ${splitTabsHtml}
          ${primarySectionHtml}
          ${secondaryHtml}
        </div>
      `);

      bindDrilldownEvents(wrap, primaryRows, secDisplayRows, secTotalPages);
    }

    function bindDrilldownEvents($wrap, primaryRows, secondaryRows, secTotalPages = 1) {
      $wrap.find("[data-route-target]").on("click", function () {
        let target = null;
        try { target = JSON.parse(this.dataset.routeTarget || "null"); } catch { target = null; }
        if (target && target.type === "drilldown") {
          state.filterParty = String(target.filter_party || target.party || "");
          state.filterLabel = String(target.label || state.filterParty);
          if (target.metric_key && String(target.metric_key) !== state.metricKey) {
            state.metricKey = String(target.metric_key);
            state.subtab = String(target.subtab || "");
            state.activeInlineTabIndex = null;
          } else if (target.subtab !== undefined) {
            state.subtab = String(target.subtab || "");
            state.activeInlineTabIndex = null;
          }
          state.page = 1;
          state.secondaryPage = 1;
          fetchDrilldown();
          return;
        }
        const tr = this.closest("tr");
        const secEl = this.closest ? this.closest("[data-table-role]") : null;
        const isSecondary = secEl?.dataset?.tableRole === "secondary";
        const idx = tr ? Number(tr.dataset.rowIdx) : -1;
        const rowList = isSecondary ? secondaryRows : primaryRows;
        const row = (idx >= 0 ? rowList[idx] : null) || (idx >= 0 ? primaryRows[idx] : null) || (idx >= 0 ? secondaryRows[idx] : null) || {};
        dialog.hide();
        navigateToTarget(target, row, state.company);
      });

      $wrap.find("[data-drill-party]").on("click", function () {
        state.filterParty = this.dataset.drillParty || "";
        state.filterLabel = this.dataset.drillLabel || state.filterParty;
        state.page = 1;
        state.secondaryPage = 1;
        fetchDrilldown();
      });

      $wrap.find(".hw-dash-clear-party").on("click", () => {
        state.filterParty = "";
        state.filterLabel = "";
        state.page = 1;
        state.secondaryPage = 1;
        fetchDrilldown();
      });

      $wrap.find(".hw-dash-drill-tab:not(.hw-dash-split-tab)").on("click", function () {
        const idx = Number(this.dataset.subtabIdx);
        const tabKey = String(this.dataset.subtabKey || "").trim();
        const tabMetric = String(this.dataset.subtabMetric || "").trim();
        const tab = state.lastData?.subtabs?.[idx];
        if (tab && Array.isArray(tab.rows)) {
          state.activeInlineTabIndex = idx;
          state.subtab = tabKey;
          state.page = 1;
          state.secondaryPage = 1;
          renderPayload(state.lastData);
          return;
        }
        state.activeInlineTabIndex = null;
        state.subtab = tabKey;
        if (tabMetric) state.metricKey = tabMetric;
        state.page = 1;
        state.secondaryPage = 1;
        fetchDrilldown();
      });

      $wrap.find(".hw-dash-split-tab").on("click", function () {
        const nextView = this.dataset.splitView || "all";
        if (nextView !== state.splitView && state.lastData) {
          state.splitView = nextView;
          renderPayload(state.lastData);
        }
      });

      $wrap.find(".hw-dash-drill-prev").on("click", () => {
        if (state.page > 1) {
          state.page -= 1;
          fetchDrilldown();
        }
      });

      $wrap.find(".hw-dash-drill-next").on("click", () => {
        state.page += 1;
        fetchDrilldown();
      });

      $wrap.find(".hw-dash-sec-prev").on("click", () => {
        if (state.secondaryPage > 1) {
          state.secondaryPage -= 1;
          if (state.secondaryServerPaged) {
            fetchDrilldown();
          } else if (state.lastData) {
            renderPayload(state.lastData);
          }
        }
      });

      $wrap.find(".hw-dash-sec-next").on("click", () => {
        if (state.secondaryPage < secTotalPages) {
          state.secondaryPage += 1;
          if (state.secondaryServerPaged) {
            fetchDrilldown();
          } else if (state.lastData) {
            renderPayload(state.lastData);
          }
        }
      });
    }

    async function fetchDrilldown() {
      const seq = ++requestSeq;
      wrap.html(`<div class="hw-dash-drill-loading">${esc(T("正在加载指标穿透明细…", "Loading metric breakdown..."))}</div>`);
      try {
        const args = {
          metric_key: state.metricKey,
          company: state.company,
          month: state.month,
          slow_days: state.slowDays,
          page: state.page,
          page_size: state.pageSize,
        };
        if (state.filterParty) args.filter_party = state.filterParty;
        if (state.subtab) args.subtab = state.subtab;
        if (state.secondaryServerPaged) {
          args.secondary_page = state.secondaryPage;
          args.secondary_page_size = state.secondaryPageSize;
        }

        const resp = await frappe.call({
          method: "hardware_erp.executive_dashboard.get_dashboard_drilldown",
          args,
        });
        if (seq !== requestSeq) return;
        renderPayload(resp?.message || {});
      } catch (err) {
        if (seq !== requestSeq) return;
        const msg = err?.message || T("加载指标明细失败，请检查岗位权限或稍后重试。", "Failed to load metric breakdown. Please check permissions and retry.");
        wrap.html(`
          <div class="hw-dash-drill-error">
            <p>${esc(msg)}</p>
            <button type="button" class="btn btn-sm btn-default hw-dash-drill-retry">${esc(T("重新加载", "Retry"))}</button>
          </div>
        `);
        wrap.find(".hw-dash-drill-retry").on("click", () => fetchDrilldown());
      }
    }

    dialog.show();
    fetchDrilldown();
    return dialog;
  }

  class ExecutiveDashboardView {
    constructor(host, workbenchData) {
      this.host = host;
      this.workbenchData = workbenchData || {};
      this.access = this.workbenchData.dashboard_access || {};
      this.requestSeq = 0;
      this.state = {
        scope: String(this.access.scope || "none"),
        company: frappe.defaults?.get_user_default?.("Company") || "",
        companies: [],
        month: currentMonthStr(),
        slowDays: 90,
        currency: "CNY",
        asOf: "",
        data: null,
        loading: false,
        error: "",
      };
      this.renderShell();
      this.load();
    }

    renderShell() {
      const isInvOnly = this.state.scope === "inventory_only";
      const title = isInvOnly
        ? T("库存经营看板", "Inventory Executive Dashboard")
        : T("老板经营看板", "Executive Business Dashboard");
      const subtitle = isInvOnly
        ? T("实时库存价值、缺货预警、呆滞分析与待发货订单，所有数字支持点击穿透原单", "Real-time inventory value, shortages, slow-moving stock, and pending orders; click any number to drill down")
        : T("销售 · 库存 · 资金三大经营域实时汇总，所有数字支持点击穿透至原始单据", "Sales, Inventory, and Finance overview; click any metric to drill down to source documents");

      this.host.innerHTML = `
        <div class="hw-dash-wrap" data-scope="${esc(this.state.scope)}">
          <div class="hw-dash-bar">
            <div class="hw-dash-heading">
              <div class="hw-dash-title-row">
                <h3 class="hw-dash-title">${esc(title)}</h3>
                <span class="hw-dash-asof"></span>
              </div>
              <p class="hw-dash-subtitle">${esc(subtitle)}</p>
            </div>
            <div class="hw-dash-controls">
              <label class="hw-dash-ctrl">
                <span>${esc(T("公司", "Company"))}</span>
                <select class="form-control input-sm hw-dash-company"></select>
              </label>
              <label class="hw-dash-ctrl">
                <span>${esc(T("统计月份", "Month"))}</span>
                <input type="month" class="form-control input-sm hw-dash-month" value="${esc(this.state.month)}" />
              </label>
              <div class="hw-dash-ctrl">
                <span>${esc(T("呆滞与周转窗口", "Aging Window"))}</span>
                <div class="hw-dash-window-group" role="group" aria-label="${esc(T("呆滞与周转观察窗口", "Slow-moving and turnover window"))}">
                  ${SLOW_DAYS_OPTIONS.map(days => `
                    <button type="button" class="hw-dash-win-btn${days === this.state.slowDays ? " is-active" : ""}" data-slow-days="${days}">${esc(days)}${esc(T("天", "d"))}</button>
                  `).join("")}
                </div>
              </div>
              <button type="button" class="btn btn-default btn-sm hw-dash-refresh">${esc(T("刷新看板", "Refresh"))}</button>
            </div>
          </div>
          <div class="hw-dash-body"></div>
        </div>
      `;

      this.$wrap = this.host.querySelector(".hw-dash-wrap");
      this.$title = this.host.querySelector(".hw-dash-title");
      this.$asof = this.host.querySelector(".hw-dash-asof");
      this.$company = this.host.querySelector(".hw-dash-company");
      this.$month = this.host.querySelector(".hw-dash-month");
      this.$refresh = this.host.querySelector(".hw-dash-refresh");
      this.$body = this.host.querySelector(".hw-dash-body");

      this.bindEvents();
    }

    bindEvents() {
      this.$company.addEventListener("change", () => {
        this.state.company = this.$company.value;
        this.load();
      });
      this.$month.addEventListener("change", () => {
        if (this.$month.value) {
          this.state.month = this.$month.value;
          this.load();
        }
      });
      this.$refresh.addEventListener("click", () => this.load());

      this.$wrap.addEventListener("click", e => {
        const winBtn = e.target.closest(".hw-dash-win-btn");
        if (winBtn) {
          const days = Number(winBtn.dataset.slowDays) || 90;
          if (days !== this.state.slowDays) {
            this.state.slowDays = days;
            this.$wrap.querySelectorAll(".hw-dash-win-btn").forEach(btn => {
              btn.classList.toggle("is-active", Number(btn.dataset.slowDays) === days);
            });
            this.load();
          }
          return;
        }

        const retryBtn = e.target.closest(".hw-dash-retry");
        if (retryBtn) {
          this.load();
          return;
        }

        const rankRow = e.target.closest("[data-filter-party][data-metric-key]");
        if (rankRow) {
          openDrilldown({
            metricKey: rankRow.dataset.metricKey,
            title: rankRow.dataset.metricTitle || "",
            company: this.state.company,
            month: this.state.month,
            slowDays: this.state.slowDays,
            filterParty: rankRow.dataset.filterParty,
            filterLabel: rankRow.dataset.filterLabel || rankRow.dataset.filterParty,
            currency: this.state.currency,
          });
          return;
        }

        const card = e.target.closest("[data-metric-key]");
        if (card) {
          openDrilldown({
            metricKey: card.dataset.metricKey,
            title: card.dataset.metricTitle || "",
            company: this.state.company,
            month: this.state.month,
            slowDays: this.state.slowDays,
            currency: this.state.currency,
          });
        }
      });
    }

    async load() {
      if (this.state.scope === "none") return;
      const seq = ++this.requestSeq;
      this.state.loading = true;
      this.state.error = "";
      this.renderBody();

      try {
        const resp = await frappe.call({
          method: "hardware_erp.executive_dashboard.get_executive_dashboard",
          args: {
            company: this.state.company || "",
            month: this.state.month || currentMonthStr(),
            slow_days: this.state.slowDays,
          },
        });
        if (seq !== this.requestSeq) return;
        const data = resp?.message || {};
        this.state.data = data;
        const resolvedScope = data.access?.scope || data.scope;
        if (resolvedScope) this.state.scope = String(resolvedScope);
        this.state.company = data.company || this.state.company || "";
        this.state.companies = Array.isArray(data.companies) ? data.companies : [];
        if (data.month) {
          this.state.month = String(data.month);
          if (this.$month) this.$month.value = this.state.month;
        }
        if (data.slow_days) this.state.slowDays = Number(data.slow_days) || this.state.slowDays;
        this.state.currency = data.company_currency || data.currency || "CNY";
        this.state.asOf = data.as_of || "";
        this.syncControls();
      } catch (err) {
        if (seq !== this.requestSeq) return;
        this.state.error = err?.message || T("经营看板加载失败，请检查登录状态与岗位权限后重试。", "Failed to load executive dashboard. Check permissions and retry.");
      } finally {
        if (seq === this.requestSeq) {
          this.state.loading = false;
          this.renderBody();
        }
      }
    }

    syncControls() {
      const isInvOnly = this.state.scope === "inventory_only";
      this.$wrap.dataset.scope = this.state.scope;
      this.$title.textContent = isInvOnly
        ? T("库存经营看板", "Inventory Executive Dashboard")
        : T("老板经营看板", "Executive Business Dashboard");
      this.$asof.textContent = this.state.asOf
        ? `${T("数据截止：", "As of: ")}${this.state.asOf}`
        : "";

      const companies = this.state.companies.length
        ? this.state.companies.map(c => (typeof c === "string" ? {name: c, company_name: c} : c))
        : (this.state.company ? [{name: this.state.company, company_name: this.state.company}] : []);
      this.$company.innerHTML = companies.map(c =>
        `<option value="${esc(c.name)}"${c.name === this.state.company ? " selected" : ""}>${esc(c.company_name || c.name)}</option>`
      ).join("");
    }

    renderSalesDomain(sales, currency) {
      if (!sales || sales.accessible === false) return "";
      const todaySales = pickMetric(sales, ["today_sales"], 0);
      const monthSales = pickMetric(sales, ["month_sales"], 1);
      const grossProfit = pickMetric(sales, ["actual_gross_profit", "gross_profit", "sales_gross_profit"], 2);
      const custRank = pickMetric(sales, ["customer_sales_ranking", "customer_ranking", "top_customers"], 3);
      const teamRank = pickMetric(sales, ["salesperson_performance", "sales_team_performance", "salesperson_ranking"], 4);

      const todayCount = toNumber(todaySales.invoice_count ?? todaySales.count ?? todaySales.doc_count);
      const todaySoAmt = toNumber(todaySales.sales_order_amount ?? todaySales.today_so_amount);
      const todaySub = todaySales.subtitle || todaySales.subtext || [
        todayCount !== null ? `${T("今日开票", "Invoices")} ${formatInt(todayCount)}${T("单", "")}` : "",
        todaySoAmt !== null ? `${T("今日已批订单", "Approved Orders")} ${formatMoney(todaySoAmt, currency)}` : "",
      ].filter(Boolean).join(" · ");

      const monthCount = toNumber(monthSales.invoice_count ?? monthSales.count ?? monthSales.doc_count);
      const momPct = toNumber(monthSales.mom_pct ?? monthSales.growth_pct);
      const monthSub = monthSales.subtitle || monthSales.subtext || [
        monthCount !== null ? `${T("本月开票", "Invoices")} ${formatInt(monthCount)}${T("单", "")}` : "",
        momPct !== null ? `${T("环比", "Change")} ${momPct >= 0 ? "+" : ""}${formatPct(momPct)}` : "",
      ].filter(Boolean).join(" · ");

      const gpStatus = resolveMetricStatus(grossProfit);
      const gpPending = gpStatus === "pending_verification";
      const gpWarn = !gpPending && gpStatus === "warn";
      const missingCost = toNumber(grossProfit.missing_cost_count ?? grossProfit.missing_cost_lines ?? 0) || 0;
      const gpMargin = toNumber(grossProfit.margin_pct ?? grossProfit.gross_margin_pct);
      const gpValueText = grossProfit.display ?? grossProfit.display_value
        ?? (grossProfit.value !== undefined && grossProfit.value !== null
          ? formatMoney(grossProfit.value, currency)
          : T("待核实", "Pending"));
      const gpSub = grossProfit.subtitle || grossProfit.subtext || [
        gpMargin !== null ? `${T("毛利率", "Margin")} ${formatPct(gpMargin)}` : T("毛利率待核实", "Margin pending"),
        missingCost > 0 ? `${T("其中", "Includes")} ${formatInt(missingCost)} ${T("行缺成本待核实", "lines missing cost")}` : "",
      ].filter(Boolean).join(" · ");
      const gpBadge = gpPending
        ? (grossProfit.badge_text || T("待核实", "Pending Verification"))
        : (gpWarn ? (grossProfit.badge_text || T("风险预警", "Risk Alert")) : "");
      const gpBadgeTone = gpPending ? "neutral" : "warn";

      return `
        <section class="hw-dash-domain" data-domain="sales">
          <div class="hw-dash-domain-head">
            <span class="hw-dash-domain-dot is-sales"></span>
            <h4>${esc(T("销售经营", "Sales Performance"))}</h4>
          </div>
          <div class="hw-dash-grid-3">
            ${renderMetricCard({
              metricKey: metricKeyOf(todaySales, "today_sales"),
              title: T("今日销售额", "Today Sales"),
              valueText: todaySales.display ?? todaySales.display_value ?? formatMoney(todaySales.value ?? todaySales.amount ?? 0, currency),
              subtext: todaySub,
              accent: "sales",
              status: resolveMetricStatus(todaySales),
              currencyBreakdown: todaySales.currency_breakdown,
              baseCurrency: currency,
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(monthSales, "month_sales"),
              title: T("本月销售额", "Monthly Sales"),
              valueText: monthSales.display ?? monthSales.display_value ?? formatMoney(monthSales.value ?? monthSales.amount ?? 0, currency),
              subtext: monthSub,
              accent: "sales",
              status: resolveMetricStatus(monthSales),
              currencyBreakdown: monthSales.currency_breakdown,
              baseCurrency: currency,
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(grossProfit, "actual_gross_profit"),
              title: T("实际销售毛利", "Actual Gross Profit"),
              valueText: gpValueText,
              subtext: gpSub,
              badgeText: gpBadge,
              badgeTone: gpBadgeTone,
              accent: (gpPending || gpWarn) ? "warn" : "sales",
              status: gpStatus,
              currencyBreakdown: grossProfit.currency_breakdown,
              baseCurrency: currency,
            })}
          </div>
          <div class="hw-dash-grid-2">
            ${renderRankingCard({
              metricKey: metricKeyOf(custRank, "customer_sales_ranking"),
              title: T("客户销售排行（前五名）", "Top 5 Customers"),
              items: extractRankingList(custRank),
              currency,
              emptyText: T("本月暂无已提交客户销售记录。", "No submitted customer sales this month."),
              mode: "customer",
            })}
            ${renderRankingCard({
              metricKey: metricKeyOf(teamRank, "salesperson_performance"),
              title: T("业务员业绩（前五名）", "Top 5 Salespeople"),
              items: extractRankingList(teamRank),
              currency,
              emptyText: T("本月暂无业务员销售业绩记录。", "No salesperson performance records this month."),
              mode: "salesperson",
            })}
          </div>
        </section>
      `;
    }

    renderInventoryDomain(inventory, currency) {
      if (!inventory || inventory.accessible === false) return "";
      const invValue = pickMetric(inventory, ["inventory_total_value", "inventory_value", "stock_value", "total_inventory_value"], 0);
      const shortage = pickMetric(inventory, ["shortage_items", "out_of_stock_items", "shortage_skus"], 1);
      const slowMoving = pickMetric(inventory, ["slow_moving_items", "stagnant_items", "slow_skus"], 2);
      const turnover = pickMetric(inventory, ["inventory_turnover_days", "turnover_days"], 3);
      const pendingDelivery = pickMetric(inventory, ["pending_delivery_orders", "pending_so_orders", "pending_orders"], 4);

      const bookCost = toNumber(invValue.cost_value ?? invValue.book_stock_value ?? invValue.stock_value);
      const unsetPriceCount = toNumber(invValue.unpriced_count ?? invValue.unset_price_count ?? invValue.missing_price_count ?? 0) || 0;
      const invSub = invValue.subtitle || invValue.subtext || [
        bookCost !== null ? `${T("账面成本", "Book Cost")} ${formatMoney(bookCost, currency)}` : "",
        unsetPriceCount > 0 ? `${formatInt(unsetPriceCount)} ${T("件未设含税价", "without rate")}` : "",
      ].filter(Boolean).join(" · ");

      const shortageCount = toNumber(shortage.sku_count ?? shortage.count ?? shortage.value) ?? 0;
      const shortageQty = toNumber(shortage.total_shortage_qty ?? shortage.shortage_qty);
      const shortageSub = shortage.subtitle || shortage.subtext || (shortageQty !== null
        ? `${T("真实净缺口合计", "Net Shortage Qty")} ${formatQty(shortageQty)}`
        : T("已扣除本单自有锁仓与可用库存", "Accounts for own locks and free stock"));

      const slowCount = toNumber(slowMoving.sku_count ?? slowMoving.count ?? slowMoving.value) ?? 0;
      const slowAmount = toNumber(slowMoving.amount ?? slowMoving.tied_up_amount ?? slowMoving.stock_value);
      const slowSub = slowMoving.subtitle || slowMoving.subtext || [
        slowAmount !== null ? `${T("占用金额", "Tied Value")} ${formatMoney(slowAmount, currency)}` : "",
        `${T("近", "Last ")}${this.state.slowDays}${T("天无销售出库", "d no outbound")}`,
      ].filter(Boolean).join(" · ");

      const turnoverStatus = resolveMetricStatus(turnover);
      const turnoverNum = toNumber(turnover.value ?? turnover.days);
      const turnoverPending = turnoverStatus === "pending_verification" || turnoverNum === null;
      const turnoverWarn = !turnoverPending && turnoverStatus === "warn";
      const turnoverVal = turnover.display ?? turnover.display_value
        ?? (turnoverPending ? T("暂无动销", "No Activity") : formatDays(turnoverNum));
      const turnoverSub = turnover.subtitle || turnover.subtext || (turnoverPending
        ? T("观察窗口内暂无销售出库成本，待核实", "No outbound cost in window; pending verification")
        : `${T("滚动观察窗口", "Rolling Window")} ${this.state.slowDays}${T("天", "d")}`);
      const turnoverBadge = turnoverPending
        ? (turnover.badge_text || T("待核实", "Pending Verification"))
        : (turnoverWarn ? (turnover.badge_text || T("风险预警", "Risk Alert")) : "");
      const turnoverBadgeTone = turnoverPending ? "neutral" : "warn";

      const pendingCount = toNumber(pendingDelivery.order_count ?? pendingDelivery.count ?? pendingDelivery.value) ?? 0;
      const pendingAmt = toNumber(pendingDelivery.pending_amount ?? pendingDelivery.amount);
      const overdueSoCount = toNumber(pendingDelivery.overdue_count ?? 0) || 0;
      const pendingSub = pendingDelivery.subtitle || pendingDelivery.subtext || [
        pendingAmt !== null ? `${T("待发金额", "Pending Amt")} ${formatMoney(pendingAmt, currency)}` : "",
        overdueSoCount > 0 ? `${T("已超交期", "Overdue")} ${formatInt(overdueSoCount)}${T("单", "")}` : "",
      ].filter(Boolean).join(" · ");

      return `
        <section class="hw-dash-domain" data-domain="inventory">
          <div class="hw-dash-domain-head">
            <span class="hw-dash-domain-dot is-inventory"></span>
            <h4>${esc(T("库存经营", "Inventory Operations"))}</h4>
          </div>
          <div class="hw-dash-grid-5">
            ${renderMetricCard({
              metricKey: metricKeyOf(invValue, "inventory_total_value"),
              title: T("库存总价值", "Total Inventory Value"),
              valueText: invValue.display ?? invValue.display_value ?? formatMoney(invValue.value ?? invValue.tax_inclusive_amount ?? 0, currency),
              subtext: invSub,
              badgeText: unsetPriceCount > 0 ? T("部分未定价", "Partial Pricing") : "",
              badgeTone: "warn",
              accent: "inventory",
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(shortage, "shortage_items"),
              title: T("缺货商品", "Shortage Items"),
              valueText: shortage.display ?? shortage.display_value ?? `${formatInt(shortageCount)} ${T("种", "items")}`,
              subtext: shortageSub,
              badgeText: shortageCount > 0 ? T("需关注", "Attention") : "",
              badgeTone: shortageCount > 0 ? "danger" : "ok",
              accent: shortageCount > 0 ? "danger" : "inventory",
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(slowMoving, "slow_moving_items"),
              title: T("呆滞商品", "Slow-Moving Items"),
              valueText: slowMoving.display ?? slowMoving.display_value ?? `${formatInt(slowCount)} ${T("种", "items")}`,
              subtext: slowSub,
              badgeText: slowCount > 0 ? `${this.state.slowDays}${T("天未动", "d idle")}` : "",
              badgeTone: "warn",
              accent: slowCount > 0 ? "warn" : "inventory",
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(turnover, "inventory_turnover_days"),
              title: T("库存周转天数", "Inventory Turnover Days"),
              valueText: turnoverVal,
              subtext: turnoverSub,
              badgeText: turnoverBadge,
              badgeTone: turnoverBadgeTone,
              accent: (turnoverPending || turnoverWarn) ? "warn" : "inventory",
              status: turnoverPending ? "pending_verification" : turnoverStatus,
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(pendingDelivery, "pending_delivery_orders"),
              title: T("待发货订单", "Pending Delivery Orders"),
              valueText: pendingDelivery.display ?? pendingDelivery.display_value ?? `${formatInt(pendingCount)} ${T("单", "orders")}`,
              subtext: pendingSub,
              badgeText: overdueSoCount > 0 ? `${T("超期", "Late")} ${formatInt(overdueSoCount)}` : "",
              badgeTone: "danger",
              accent: overdueSoCount > 0 ? "warn" : "inventory",
            })}
          </div>
        </section>
      `;
    }

    renderFinanceDomain(finance, currency) {
      if (!finance || finance.accessible === false) return "";
      const ar = pickMetric(finance, ["accounts_receivable", "receivables"], 0);
      const ap = pickMetric(finance, ["accounts_payable", "payables"], 1);
      const overdue = pickMetric(finance, ["overdue_receivables", "overdue_debts", "overdue_amount"], 2);
      const payments = pickMetric(finance, ["today_payments", "today_cashflow", "today_receipts_payments"], 3);
      const collection = pickMetric(finance, ["month_collection_rate", "collection_rate"], 4);

      const arCount = toNumber(ar.invoice_count ?? ar.count);
      const arParties = toNumber(ar.customer_count ?? ar.party_count);
      const arSub = ar.subtitle || ar.subtext || [
        arParties !== null ? `${formatInt(arParties)} ${T("家客户", "customers")}` : "",
        arCount !== null ? `${formatInt(arCount)} ${T("张未结清发票", "open invoices")}` : "",
      ].filter(Boolean).join(" · ");

      const apCount = toNumber(ap.invoice_count ?? ap.count);
      const apParties = toNumber(ap.supplier_count ?? ap.party_count);
      const apSub = ap.subtitle || ap.subtext || [
        apParties !== null ? `${formatInt(apParties)} ${T("家供应商", "suppliers")}` : "",
        apCount !== null ? `${formatInt(apCount)} ${T("张未结清发票", "open invoices")}` : "",
      ].filter(Boolean).join(" · ");

      const overdueAmt = toNumber(overdue.value ?? overdue.amount ?? overdue.overdue_amount) ?? 0;
      const overdueCount = toNumber(overdue.invoice_count ?? overdue.count) ?? 0;
      const aging = overdue.aging || overdue.aging_buckets || null;
      let agingMiniHtml = "";
      if (aging && typeof aging === "object") {
        const buckets = [
          [T("1至30天", "1-30d"), aging.d1_30 ?? aging["1_30"] ?? aging["1-30"] ?? aging.bucket_1_30],
          [T("31至60天", "31-60d"), aging.d31_60 ?? aging["31_60"] ?? aging["31-60"] ?? aging.bucket_31_60],
          [T("61至90天", "61-90d"), aging.d61_90 ?? aging["61_90"] ?? aging["61-90"] ?? aging.bucket_61_90],
          [T("90天以上", "90d+"), aging.d90_plus ?? aging["90_plus"] ?? aging["90+"] ?? aging.bucket_90_plus],
        ].filter(([, v]) => v !== undefined && v !== null);
        if (buckets.length) {
          agingMiniHtml = `
            <div class="hw-dash-aging-strip">
              ${buckets.map(([lbl, val]) => `<span>${esc(lbl)}: <b>${esc(formatMoney(val, currency))}</b></span>`).join("")}
            </div>
          `;
        }
      }

      const receivedAmt = toNumber(payments.received ?? payments.receive_amount ?? payments.today_received) ?? 0;
      const paidAmt = toNumber(payments.paid ?? payments.pay_amount ?? payments.today_paid) ?? 0;
      const netFlow = toNumber(payments.net ?? payments.net_inflow ?? payments.value) ?? (receivedAmt - paidAmt);
      const cashflowExtraHtml = `
        <div class="hw-dash-cash-row">
          <span class="is-in">${esc(T("实收", "In"))} ${esc(formatMoney(receivedAmt, currency))}</span>
          <span class="is-out">${esc(T("实付", "Out"))} ${esc(formatMoney(paidAmt, currency))}</span>
        </div>
      `;

      const collStatus = resolveMetricStatus(collection);
      const collNum = toNumber(collection.value ?? collection.rate_pct ?? collection.collection_rate);
      const collPending = collStatus === "pending_verification" || collNum === null;
      const collWarn = !collPending && collStatus === "warn";
      const collVal = collection.display ?? collection.display_value
        ?? (collPending ? T("暂无开票", "No Invoices") : formatPct(collNum));
      const sameMonthPct = toNumber(collection.same_month_rate ?? collection.same_month_paid_pct ?? collection.in_month_collection_rate);
      const collSub = collection.subtitle || collection.subtext || (collPending
        ? T("本月暂无已提交销售开票，待核实", "No submitted sales invoices this month; pending")
        : (sameMonthPct !== null ? `${T("当月开票已回款", "Same-month Paid")} ${formatPct(sameMonthPct)}` : T("本月实收货款 ÷ 本月销售开票", "Month Receipts / Month Invoiced")));
      const collBadge = collPending
        ? (collection.badge_text || T("待核实", "Pending Verification"))
        : (collWarn ? (collection.badge_text || T("风险预警", "Risk Alert")) : "");
      const collBadgeTone = collPending ? "neutral" : "warn";

      return `
        <section class="hw-dash-domain" data-domain="finance">
          <div class="hw-dash-domain-head">
            <span class="hw-dash-domain-dot is-finance"></span>
            <h4>${esc(T("资金经营", "Finance & Cashflow"))}</h4>
          </div>
          <div class="hw-dash-grid-5">
            ${renderMetricCard({
              metricKey: metricKeyOf(ar, "accounts_receivable"),
              title: T("应收账款", "Accounts Receivable"),
              valueText: ar.display ?? ar.display_value ?? formatMoney(ar.value ?? ar.amount ?? 0, currency),
              subtext: arSub,
              accent: "finance",
              status: resolveMetricStatus(ar),
              currencyBreakdown: ar.currency_breakdown,
              baseCurrency: currency,
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(ap, "accounts_payable"),
              title: T("应付账款", "Accounts Payable"),
              valueText: ap.display ?? ap.display_value ?? formatMoney(ap.value ?? ap.amount ?? 0, currency),
              subtext: apSub,
              accent: "finance",
              status: resolveMetricStatus(ap),
              currencyBreakdown: ap.currency_breakdown,
              baseCurrency: currency,
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(overdue, "overdue_receivables"),
              title: T("逾期欠款", "Overdue Receivables"),
              valueText: overdue.display ?? overdue.display_value ?? formatMoney(overdueAmt, currency),
              subtext: overdue.subtitle || overdue.subtext || `${formatInt(overdueCount)} ${T("张逾期发票", "overdue invoices")}`,
              badgeText: overdueAmt > 0 ? T("已逾期", "Overdue") : "",
              badgeTone: "danger",
              accent: overdueAmt > 0 ? "danger" : "finance",
              status: resolveMetricStatus(overdue),
              currencyBreakdown: overdue.currency_breakdown,
              baseCurrency: currency,
              extraHtml: agingMiniHtml,
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(payments, "today_payments"),
              title: T("今日收付款", "Today Cashflow"),
              valueText: payments.display ?? payments.display_value ?? `${netFlow >= 0 ? "+" : ""}${formatMoney(netFlow, currency)}`,
              subtext: payments.subtitle || payments.subtext || T("今日净流入（实收减实付）", "Today net inflow (received minus paid)"),
              accent: "finance",
              status: resolveMetricStatus(payments),
              currencyBreakdown: payments.currency_breakdown,
              baseCurrency: currency,
              extraHtml: cashflowExtraHtml,
            })}
            ${renderMetricCard({
              metricKey: metricKeyOf(collection, "month_collection_rate"),
              title: T("本月回款率", "Monthly Collection Rate"),
              valueText: collVal,
              subtext: collSub,
              badgeText: collBadge,
              badgeTone: collBadgeTone,
              accent: (collPending || collWarn) ? "warn" : "finance",
              status: collPending ? "pending_verification" : collStatus,
            })}
          </div>
        </section>
      `;
    }

    renderBody() {
      if (this.state.loading && !this.state.data) {
        this.$body.innerHTML = `<div class="hw-dash-state">${esc(T("正在汇总实时经营指标…", "Loading real-time executive metrics..."))}</div>`;
        return;
      }
      if (this.state.error && !this.state.data) {
        this.$body.innerHTML = `
          <div class="hw-dash-state is-error">
            <p>${esc(this.state.error)}</p>
            <button type="button" class="btn btn-sm btn-default hw-dash-retry">${esc(T("重新加载看板", "Reload Dashboard"))}</button>
          </div>
        `;
        return;
      }
      const data = this.state.data || {};
      const currency = this.state.currency || "CNY";
      const domains = data.sections || data.domains || data;
      const sales = domains.sales || null;
      const inventory = domains.inventory || null;
      const finance = domains.finance || null;

      const isFull = this.state.scope === "full";
      const sections = [];
      if (isFull && sales && sales.accessible !== false) {
        sections.push(this.renderSalesDomain(sales, currency));
      }
      if (inventory && inventory.accessible !== false) {
        sections.push(this.renderInventoryDomain(inventory, currency));
      }
      if (isFull && finance && finance.accessible !== false) {
        sections.push(this.renderFinanceDomain(finance, currency));
      }

      if (!sections.length) {
        this.$body.innerHTML = `<div class="hw-dash-state">${esc(T("当前岗位暂无可展示的经营指标区块。", "No dashboard domains are accessible for your role."))}</div>`;
        return;
      }

      this.$body.innerHTML = `<div class="hw-dash-domains${this.state.loading ? " is-refreshing" : ""}">${sections.join("")}</div>`;
    }
  }

  function mount(host, workbenchData) {
    if (!host) return null;
    const access = workbenchData?.dashboard_access;
    if (!access || !access.enabled || access.scope === "none") {
      host.innerHTML = "";
      return null;
    }
    const view = new ExecutiveDashboardView(host, workbenchData);
    host._hwDashboardView = view;
    return view;
  }

  window.hardware_dashboard = {
    mount,
    openDrilldown,
  };
})();
