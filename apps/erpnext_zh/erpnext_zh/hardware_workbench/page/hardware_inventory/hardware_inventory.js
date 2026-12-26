/* Editable Product Inventory Workbench (CR-008)
 * High-density fixed-column table with inline editing, 13% VAT-inclusive pricing,
 * prioritized counting UOMs, tail multi-tier selling prices, warehouse creation,
 * Excel export, and Sales Order stock-reservation / unsettled-movement drilldown.
 */
(() => {
  const isEn = () => String(frappe.boot?.lang || "zh").toLowerCase().startsWith("en");
  const T = (zh, en) => (isEn() ? en : zh);
  const esc = value => frappe.utils.escape_html(String(value ?? ""));

  const COUNTING_UOMS = ["只", "件", "套", "副", "对", "把", "支", "根", "片", "块", "张"];
  const EXTRA_UOMS = ["个", "盒", "箱", "条", "台", "卷", "组", "瓶", "包", "袋"];
  const DEFAULT_PRICE_TIERS = [
    {number: 0, name: "零售价", label: "零售价"},
    {number: 1, name: "预设售价一档", label: "预设售价1"},
    {number: 2, name: "预设售价二档", label: "预设售价2"},
    {number: 3, name: "预设售价三档", label: "预设售价3"},
    {number: 4, name: "预设售价四档", label: "预设售价4"},
    {number: 5, name: "预设售价五档", label: "预设售价5"},
  ];

  // Strict fixed column definitions (before dynamic tail price_tiers and compact action col)
  const FIXED_COLUMNS = [
    // Main info & 13% VAT-inclusive amount section (12 columns)
    {key: "warehouse_name", labelZh: "仓库", labelEn: "Warehouse", width: 128, group: "main"},
    {key: "impa_code", labelZh: "IMPA码", labelEn: "IMPA Code", width: 110, group: "main"},
    {key: "item_name", labelZh: "商品名称", labelEn: "Item Name", width: 184, group: "main"},
    {key: "short_name", labelZh: "简名", labelEn: "Short Name", width: 116, group: "main"},
    {key: "english_name", labelZh: "英文名称", labelEn: "English Name", width: 172, group: "main"},
    {key: "specification", labelZh: "规格", labelEn: "Specification", width: 124, group: "main"},
    {key: "model", labelZh: "型号", labelEn: "Model", width: 116, group: "main"},
    {key: "brand", labelZh: "品牌", labelEn: "Brand", width: 104, group: "main"},
    {key: "qty", labelZh: "数量", labelEn: "Qty", width: 88, group: "main", align: "right"},
    {key: "uom", labelZh: "单位", labelEn: "UOM", width: 76, group: "main", align: "center"},
    {key: "tax_inclusive_rate", labelZh: "含税单价", labelEn: "Tax-Incl. Rate", width: 108, group: "main", align: "right"},
    {key: "amount", labelZh: "金额", labelEn: "Amount", width: 116, group: "main", align: "right"},
    // Lock & unsettled control section (6 columns)
    {key: "reserved_stock_qty", labelZh: "锁仓数量", labelEn: "Locked Qty", width: 92, group: "control", align: "right"},
    {key: "unsettled_out_qty", labelZh: "已出库未核算", labelEn: "Unsettled Out", width: 110, group: "control", align: "right"},
    {key: "pending_so_qty", labelZh: "销售待发货", labelEn: "Pending Sales", width: 100, group: "control", align: "right"},
    {key: "unsettled_in_qty", labelZh: "已入库未核算", labelEn: "Unsettled In", width: 110, group: "control", align: "right"},
    {key: "pending_po_qty", labelZh: "采购在途", labelEn: "Pending Purchase", width: 96, group: "control", align: "right"},
    {key: "free_available_qty", labelZh: "可用数量", labelEn: "Available Qty", width: 92, group: "control", align: "right"},
  ];

  const RESERVATION_STATUS_ZH = {
    Draft: "草稿",
    "Partially Reserved": "部分锁仓",
    Reserved: "已锁仓",
    "Partially Delivered": "部分发货",
    Delivered: "已发货",
    Cancelled: "已取消",
  };

  const CATEGORY_ZH = {
    draft_out: "出库草稿待核算",
    unreserved_so: "销售订单待发货",
    pending_so: "销售订单待发货",
    draft_in: "入库草稿待核算",
    pending_po: "采购订单在途未到货",
    restricted: "权限受限汇总",
  };

  function colLabel(col) {
    return isEn() ? col.labelEn : col.labelZh;
  }

  function parseDecimal(val) {
    if (val === null || val === undefined || val === "") return null;
    const n = Number(val);
    return Number.isFinite(n) ? n : null;
  }

  function parseStrictNonNegativeQty(raw) {
    if (raw === null || raw === undefined) return null;
    const text = String(raw).trim();
    if (!text) return null;
    if (!/^[+]?(?:\d+\.?\d*|\.\d+)$/.test(text)) return null;
    const n = Number(text);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }

  function extractErrorInfo(err, resp) {
    const parts = [];
    let code = "";
    const inspect = obj => {
      if (!obj || typeof obj !== "object") return;
      if (!code && typeof obj.error_code === "string" && obj.error_code) code = obj.error_code;
      if (!code && typeof obj.code === "string" && obj.code) code = obj.code;
      if (typeof obj.message === "string" && obj.message.trim()) parts.push(obj.message.trim());
      if (obj.message && typeof obj.message === "object") inspect(obj.message);
      if (typeof obj._server_messages === "string" && obj._server_messages.trim()) {
        try {
          const arr = JSON.parse(obj._server_messages);
          if (Array.isArray(arr)) {
            for (const item of arr) {
              if (typeof item === "string") {
                try {
                  const parsed = JSON.parse(item);
                  if (parsed && typeof parsed.message === "string") parts.push(parsed.message);
                  if (!code && parsed && typeof parsed.error_code === "string") code = parsed.error_code;
                } catch (_e) {
                  parts.push(item);
                }
              }
            }
          }
        } catch (_e) {
          parts.push(obj._server_messages);
        }
      }
      if (typeof obj.exc === "string" && obj.exc.trim()) parts.push(obj.exc.trim());
    };
    inspect(resp);
    inspect(err);
    inspect(err?.responseJSON);
    inspect(err?.xhr?.responseJSON);
    const joined = parts.join("\n");
    if (!code) {
      const m = joined.match(/\b(STOCK_CONFLICT|ITEM_CONFLICT|ZERO_STOCK_CONFIRM_REQUIRED|STOCK_ADJUSTMENT_SEPARATED|INVENTORY_EDIT_FORBIDDEN)\b/);
      if (m) code = m[1];
    }
    const cleanText = parts.find(p => p && !p.startsWith("Traceback")) || "";
    return {code, text: cleanText, raw: joined};
  }

  function roundFixed(val, digits = 2) {
    const n = Number(val);
    if (!Number.isFinite(n)) return 0;
    const factor = Math.pow(10, digits);
    return Math.round((n + Number.EPSILON) * factor) / factor;
  }

  function calcAmount(qty, rate) {
    const q = parseDecimal(qty);
    const r = parseDecimal(rate);
    if (q === null || r === null) return 0;
    return roundFixed(q * r, 2);
  }

  function calcTaxExclusiveRate(rate, taxRate = 13) {
    const r = parseDecimal(rate);
    const t = parseDecimal(taxRate);
    if (r === null) return 0;
    const divisor = 1 + ((t !== null && t >= 0 ? t : 13) / 100);
    return roundFixed(r / (divisor || 1), 4);
  }

  function fmtQty(val) {
    const n = parseDecimal(val);
    if (n === null) return "0";
    if (Math.abs(n - Math.round(n)) < 1e-6) return String(Math.round(n));
    return String(roundFixed(n, 4));
  }

  function fmtMoney(val, blankIfNull = false) {
    const n = parseDecimal(val);
    if (n === null) return blankIfNull ? "" : "0.00";
    return n.toFixed(2);
  }

  function formatStatusLabel(status) {
    if (!status) return T("有效", "Active");
    if (isEn()) return String(status);
    return RESERVATION_STATUS_ZH[status] || String(status);
  }

  function formatCategoryLabel(category) {
    if (!category) return "";
    if (isEn()) return String(category);
    return CATEGORY_ZH[category] || String(category);
  }

  function buildUomGroups(countingFromApi, allFromApi, currentUom) {
    const primary = Array.isArray(countingFromApi) && countingFromApi.length
      ? [...new Set([...COUNTING_UOMS, ...countingFromApi])]
      : [...COUNTING_UOMS];
    const primarySet = new Set(primary);
    const allList = Array.isArray(allFromApi) && allFromApi.length ? allFromApi : [];
    const allSet = new Set(allList);
    const extra = EXTRA_UOMS.filter(u => !primarySet.has(u) && (!allList.length || allSet.has(u)));
    const extraSet = new Set(extra);
    const others = allList.filter(u => !primarySet.has(u) && !extraSet.has(u));
    if (currentUom && !primarySet.has(currentUom) && !extraSet.has(currentUom) && !others.includes(currentUom)) {
      others.unshift(currentUom);
    }
    return {primary, extra, others};
  }

  function buildUomOptionsHtml(countingFromApi, allFromApi, selectedUom) {
    const {primary, extra, others} = buildUomGroups(countingFromApi, allFromApi, selectedUom);
    const renderOpt = u => `<option value="${esc(u)}"${u === selectedUom ? " selected" : ""}>${esc(u)}</option>`;
    let html = `<optgroup label="${esc(T("常用计数单位", "Counting UOMs"))}">${primary.map(renderOpt).join("")}</optgroup>`;
    if (extra.length) {
      html += `<optgroup label="${esc(T("常用补充单位", "Common Additional UOMs"))}">${extra.map(renderOpt).join("")}</optgroup>`;
    }
    if (others.length) {
      html += `<optgroup label="${esc(T("其他全部单位", "All Other UOMs"))}">${others.map(renderOpt).join("")}</optgroup>`;
    }
    return html;
  }

  function roleBadgeMeta(caps) {
    const mode = caps?.can_manage_inventory_ledger === false
      ? "readonly"
      : String(caps?.stock_edit_role_mode || caps?.inventory_edit_mode || "").toLowerCase();
    if (
      mode === "director_direct" ||
      (mode !== "readonly" &&
        mode !== "warehouse_manager" &&
        (caps?.can_direct_adjust_stock || mode.includes("direct") || mode.includes("director") || mode.includes("supervisor")))
    ) {
      return {
        mode: "director_direct",
        cls: "is-direct",
        text: T("主管免审直改库存", "Director Direct Stock Edit"),
        tip: T("可直接新增或编辑商品与修改库存数量，系统免审批自动过账留痕。", "Can directly add or edit items and modify stock quantities with automatic posting and audit trail."),
      };
    }
    if (
      mode === "warehouse_manager" ||
      (mode !== "readonly" && (caps?.can_adjust_stock || mode.includes("warehouse")))
    ) {
      return {
        mode: "warehouse_manager",
        cls: "is-manager",
        text: T("仓库负责人 · 可管理库存", "Warehouse Manager · Stock Editable"),
        tip: T("可执行仓储入出库确认、锁仓管理与合规库存调整。", "Can confirm warehouse receipts and deliveries, manage stock locks, and submit compliant stock adjustments."),
      };
    }
    return {
      mode: "readonly",
      cls: "is-readonly",
      text: T("当前岗位仅查看库存", "Stock View-Only Role"),
      tip: T("可搜索、筛选和查看明细，仅管理员、主管与仓库负责人可新增或编辑商品库存。", "You can search, filter and view details. Only administrators, directors and warehouse managers can add or edit inventory."),
    };
  }

  class HardwareInventoryApp {
    constructor(page) {
      this.page = page;
      this.host = page.main.get ? page.main.get(0) : page.main;
      this.host.classList.add("hw-page", "hw-inv-page");
      this.requestSeq = 0;
      this.searchTimer = null;
      this.editingRowId = null;
      this.savingRowId = null;
      this.state = {
        company: "",
        companies: [],
        currency: "CNY",
        tax_rate: 13,
        warehouses: [],
        default_warehouse: "",
        price_tiers: [...DEFAULT_PRICE_TIERS],
        counting_uoms: [...COUNTING_UOMS],
        all_uoms: [],
        brands: [],
        capabilities: {},
        filters: {
          company: frappe.defaults.get_user_default("Company") || "",
          warehouse: "",
          keyword: "",
          include_zero: true,
          include_disabled: false,
          page: 1,
          page_size: 50,
        },
        total_rows: 0,
        rows: [],
        loading: false,
        error: "",
      };
      this.renderShell();
      this.applyRouteOptions();
      this.load();
    }

    applyRouteOptions() {
      const opts = frappe.route_options;
      if (!opts || typeof opts !== "object") return false;
      let changed = false;
      if (opts.company !== undefined && opts.company !== null) {
        this.state.filters.company = String(opts.company || "");
        changed = true;
      }
      if (opts.warehouse !== undefined && opts.warehouse !== null) {
        this.state.filters.warehouse = String(opts.warehouse || "");
        changed = true;
      }
      if (opts.keyword !== undefined || opts.item_code !== undefined) {
        this.state.filters.keyword = String(opts.keyword ?? opts.item_code ?? "").trim();
        if (this.$keyword) this.$keyword.value = this.state.filters.keyword;
        changed = true;
      }
      if (changed) {
        this.state.filters.page = 1;
        this.editingRowId = null;
        frappe.route_options = null;
      }
      return changed;
    }

    getPendingSoQty(row) {
      return parseDecimal(row?.pending_so_qty ?? row?.unsettled_out_breakdown?.unreserved_so_qty) || 0;
    }

    getPendingPoQty(row) {
      return parseDecimal(row?.pending_po_qty ?? row?.unsettled_in_breakdown?.pending_po_qty) || 0;
    }

    renderShell() {
      const excelLabel = isEn() ? "Download Excel" : "下载 Excel";
      const searchPlaceholder = isEn()
        ? "Search IMPA / Name / Short / English / Spec / Model / Brand..."
        : "搜索 IMPA码 / 商品名称 / 简名 / 英文名称 / 规格 / 型号 / 品牌…";
      this.host.innerHTML = `
        <div class="hw-inv-wrap">
          <div class="hw-inv-toolbar">
            <div class="hw-inv-filters">
              <label class="hw-inv-filter-item">
                <span>${esc(T("公司", "Company"))}</span>
                <select class="form-control input-sm hw-inv-f-company"></select>
              </label>
              <label class="hw-inv-filter-item">
                <span>${esc(T("仓库", "Warehouse"))}</span>
                <select class="form-control input-sm hw-inv-f-warehouse">
                  <option value="">${esc(T("全部仓库", "All Warehouses"))}</option>
                </select>
              </label>
              <label class="hw-inv-filter-item is-search">
                <span>${esc(T("关键词", "Keyword"))}</span>
                <input type="search" class="form-control input-sm hw-inv-f-keyword" placeholder="${esc(searchPlaceholder)}" />
              </label>
              <label class="hw-inv-check">
                <input type="checkbox" class="hw-inv-f-zero" checked />
                <span>${esc(T("显示零库存", "Show Zero Stock"))}</span>
              </label>
              <label class="hw-inv-check">
                <input type="checkbox" class="hw-inv-f-disabled" />
                <span>${esc(T("包含停用", "Include Disabled"))}</span>
              </label>
              <span class="hw-inv-role-badge is-readonly" data-role-mode="readonly" title=""></span>
            </div>
            <div class="hw-inv-actions">
              <button type="button" class="btn btn-primary btn-sm hw-inv-btn-add" disabled></button>
              <button type="button" class="btn btn-default btn-sm hw-inv-btn-wh" disabled></button>
              <button type="button" class="btn btn-default btn-sm hw-inv-btn-export">${esc(excelLabel)}</button>
              <button type="button" class="btn btn-default btn-sm hw-inv-btn-refresh">${esc(T("刷新", "Refresh"))}</button>
            </div>
            <div class="hw-inv-role-hint" style="flex-basis:100%;font-size:12px;color:#475569;line-height:1.45;padding-top:6px;border-top:1px dashed #e2e8f0;"></div>
          </div>
          <div class="hw-inv-kpi-strip"></div>
          <div class="hw-inv-table-wrap">
            <table class="hw-inv-table">
              <colgroup></colgroup>
              <thead></thead>
              <tbody></tbody>
            </table>
          </div>
          <div class="hw-inv-footer">
            <div class="hw-inv-footer-info"></div>
            <div class="hw-inv-pager">
              <label class="hw-inv-pagesize-label">
                <span>${esc(T("每页", "Per Page"))}</span>
                <select class="form-control input-sm hw-inv-f-pagesize">
                  <option value="50" selected>50</option>
                  <option value="100">100</option>
                  <option value="200">200</option>
                </select>
              </label>
              <button type="button" class="btn btn-default btn-sm hw-inv-btn-prev">${esc(T("上一页", "Previous"))}</button>
              <span class="hw-inv-page-indicator">1 / 1</span>
              <button type="button" class="btn btn-default btn-sm hw-inv-btn-next">${esc(T("下一页", "Next"))}</button>
            </div>
          </div>
          <datalist id="hw-inv-brands-datalist"></datalist>
        </div>
      `;

      this.$company = this.host.querySelector(".hw-inv-f-company");
      this.$warehouse = this.host.querySelector(".hw-inv-f-warehouse");
      this.$keyword = this.host.querySelector(".hw-inv-f-keyword");
      this.$zero = this.host.querySelector(".hw-inv-f-zero");
      this.$disabled = this.host.querySelector(".hw-inv-f-disabled");
      this.$pageSize = this.host.querySelector(".hw-inv-f-pagesize");
      this.$roleBadge = this.host.querySelector(".hw-inv-role-badge");
      this.$roleHint = this.host.querySelector(".hw-inv-role-hint");
      this.$btnAdd = this.host.querySelector(".hw-inv-btn-add");
      this.$btnWh = this.host.querySelector(".hw-inv-btn-wh");
      this.$btnExport = this.host.querySelector(".hw-inv-btn-export");
      this.$btnRefresh = this.host.querySelector(".hw-inv-btn-refresh");
      this.$kpiStrip = this.host.querySelector(".hw-inv-kpi-strip");
      this.$colgroup = this.host.querySelector(".hw-inv-table colgroup");
      this.$thead = this.host.querySelector(".hw-inv-table thead");
      this.$tbody = this.host.querySelector(".hw-inv-table tbody");
      this.$footerInfo = this.host.querySelector(".hw-inv-footer-info");
      this.$pageIndicator = this.host.querySelector(".hw-inv-page-indicator");
      this.$btnPrev = this.host.querySelector(".hw-inv-btn-prev");
      this.$btnNext = this.host.querySelector(".hw-inv-btn-next");
      this.$brandsDatalist = this.host.querySelector("#hw-inv-brands-datalist");

      this.bindEvents();
    }

    bindEvents() {
      this.$company.addEventListener("change", () => {
        this.state.filters.company = this.$company.value;
        this.state.filters.warehouse = "";
        this.state.filters.page = 1;
        this.editingRowId = null;
        this.load();
      });
      this.$warehouse.addEventListener("change", () => {
        this.state.filters.warehouse = this.$warehouse.value;
        this.state.filters.page = 1;
        this.editingRowId = null;
        this.load();
      });
      this.$keyword.addEventListener("input", () => {
        clearTimeout(this.searchTimer);
        this.searchTimer = setTimeout(() => {
          this.state.filters.keyword = this.$keyword.value.trim();
          this.state.filters.page = 1;
          this.editingRowId = null;
          this.load();
        }, 300);
      });
      this.$keyword.addEventListener("keydown", e => {
        if (e.key === "Enter") {
          clearTimeout(this.searchTimer);
          this.state.filters.keyword = this.$keyword.value.trim();
          this.state.filters.page = 1;
          this.editingRowId = null;
          this.load();
        }
      });
      this.$zero.addEventListener("change", () => {
        this.state.filters.include_zero = this.$zero.checked;
        this.state.filters.page = 1;
        this.editingRowId = null;
        this.load();
      });
      this.$disabled.addEventListener("change", () => {
        this.state.filters.include_disabled = this.$disabled.checked;
        this.state.filters.page = 1;
        this.editingRowId = null;
        this.load();
      });
      this.$pageSize.addEventListener("change", () => {
        this.state.filters.page_size = Number(this.$pageSize.value) || 50;
        this.state.filters.page = 1;
        this.editingRowId = null;
        this.load();
      });
      this.$btnPrev.addEventListener("click", () => {
        if (this.state.filters.page > 1) {
          this.state.filters.page -= 1;
          this.editingRowId = null;
          this.load();
        }
      });
      this.$btnNext.addEventListener("click", () => {
        const totalPages = Math.max(1, Math.ceil((this.state.total_rows || 0) / this.state.filters.page_size));
        if (this.state.filters.page < totalPages) {
          this.state.filters.page += 1;
          this.editingRowId = null;
          this.load();
        }
      });
      this.$btnRefresh.addEventListener("click", () => {
        this.editingRowId = null;
        this.load();
      });
      this.$btnAdd.addEventListener("click", () => {
        if (!this.canManageLedger() || !this.state.capabilities.can_create_item) return;
        this.openAddItemDialog();
      });
      this.$btnWh.addEventListener("click", () => {
        if (!this.canManageLedger() || !this.state.capabilities.can_create_warehouse) return;
        this.openCreateWarehouseDialog();
      });
      this.$btnExport.addEventListener("click", () => this.exportExcel());

      // Delegated click & double-click handlers on table body
      this.$tbody.addEventListener("click", e => {
        const lockBtn = e.target.closest("[data-action='lock-details']");
        if (lockBtn) {
          const row = this.findRow(lockBtn.dataset.rowId);
          if (row) this.openLockDetailsDialog(row);
          return;
        }
        const editBtn = e.target.closest("[data-action='edit-row']");
        if (editBtn) {
          this.startEditRow(editBtn.dataset.rowId);
          return;
        }
        const adjustBtn = e.target.closest("[data-action='adjust-stock']");
        if (adjustBtn) {
          if (!this.canManageLedger() || !this.canAdjustStock()) return;
          const row = this.findRow(adjustBtn.dataset.rowId);
          if (row) this.openAdjustStockDialog(row);
          return;
        }
        const cancelBtn = e.target.closest("[data-action='cancel-row']");
        if (cancelBtn) {
          this.editingRowId = null;
          this.renderTableBody();
          return;
        }
        const saveBtn = e.target.closest("[data-action='save-row']");
        if (saveBtn) {
          this.saveInlineRow(saveBtn.dataset.rowId);
        }
      });

      this.$tbody.addEventListener("dblclick", e => {
        if (e.target.closest("input, select, button, [data-action='lock-details']")) return;
        const tr = e.target.closest("tr[data-row-id]");
        if (!tr) return;
        const rowId = tr.dataset.rowId;
        if (this.editingRowId === rowId) return;
        if (this.canEditAnyCell()) this.startEditRow(rowId);
      });

      this.$tbody.addEventListener("input", e => {
        const tr = e.target.closest("tr.is-editing");
        if (!tr) return;
        if (e.target.matches("[data-field='tax_inclusive_rate']")) {
          const rateInput = tr.querySelector("[data-field='tax_inclusive_rate']");
          const amtCell = tr.querySelector(".hw-inv-live-amount");
          if (amtCell) {
            const qtyVal = amtCell.dataset.baseQty;
            const rateVal = rateInput ? rateInput.value : 0;
            amtCell.textContent = fmtMoney(calcAmount(qtyVal, rateVal));
          }
        }
      });

      this.$tbody.addEventListener("keydown", e => {
        const tr = e.target.closest("tr.is-editing");
        if (!tr) return;
        if (e.key === "Escape") {
          e.preventDefault();
          this.editingRowId = null;
          this.renderTableBody();
        } else if (e.key === "Enter" && e.target.matches("input")) {
          e.preventDefault();
          this.saveInlineRow(tr.dataset.rowId);
        }
      });
    }

    canManageLedger() {
      const caps = this.state.capabilities || {};
      const roleMode = String(caps.stock_edit_role_mode || caps.inventory_edit_mode || "readonly").toLowerCase();
      return caps.can_manage_inventory_ledger !== undefined
        ? Boolean(caps.can_manage_inventory_ledger)
        : roleMode !== "readonly";
    }

    canAdjustStock() {
      const c = this.state.capabilities || {};
      const mode = String(c.stock_edit_role_mode || c.inventory_edit_mode || "").toLowerCase();
      if (mode === "readonly") return false;
      return this.canManageLedger() && Boolean(c.can_adjust_stock || c.can_direct_adjust_stock);
    }

    canEditAnyCell() {
      const c = this.state.capabilities || {};
      return this.canManageLedger() && Boolean(c.can_edit_item || c.can_edit_price || this.canAdjustStock());
    }

    findRow(rowId) {
      return (this.state.rows || []).find(r => String(r.row_id) === String(rowId)) || null;
    }

    startEditRow(rowId) {
      if (!this.canEditAnyCell()) {
        frappe.show_alert({
          message: T("当前账号无编辑商品、价格或库存权限。", "Your account has no permission to edit items, prices, or stock."),
          indicator: "orange",
        });
        return;
      }
      this.editingRowId = rowId;
      this.renderTableBody();
      const firstInput = this.$tbody.querySelector("tr.is-editing input:not([disabled]):not([readonly])");
      if (firstInput) firstInput.focus();
    }

    async load() {
      const seq = ++this.requestSeq;
      this.state.loading = true;
      if (seq === 1 || this.state.company !== this.state.filters.company) {
        this.state.capabilities = {};
        this.renderWriteButtons();
      }
      this.state.error = "";
      this.renderTableBody();
      try {
        const payload = {
          company: this.state.filters.company || "",
          warehouse: this.state.filters.warehouse || "",
          keyword: this.state.filters.keyword || "",
          include_zero: this.state.filters.include_zero ? 1 : 0,
          include_disabled: this.state.filters.include_disabled ? 1 : 0,
          page: this.state.filters.page,
          page_size: this.state.filters.page_size,
        };
        const resp = await frappe.call({
          method: "hardware_erp.inventory_control.get_inventory_grid",
          args: {filters: JSON.stringify(payload)},
        });
        if (seq !== this.requestSeq) return;
        const data = resp?.message || {};
        this.state.company = data.company || this.state.filters.company || "";
        if (!this.state.filters.company && this.state.company) {
          this.state.filters.company = this.state.company;
        }
        this.state.companies = Array.isArray(data.companies) ? data.companies : [];
        this.state.currency = data.currency || "CNY";
        this.state.tax_rate = Number.isFinite(Number(data.tax_rate)) ? Number(data.tax_rate) : 13;
        this.state.warehouses = Array.isArray(data.warehouses) ? data.warehouses : [];
        this.state.default_warehouse = data.default_warehouse || "";
        this.state.price_tiers = Array.isArray(data.price_tiers) && data.price_tiers.length
          ? data.price_tiers
          : [...DEFAULT_PRICE_TIERS];
        this.state.counting_uoms = Array.isArray(data.counting_uoms) && data.counting_uoms.length
          ? data.counting_uoms
          : [...COUNTING_UOMS];
        this.state.all_uoms = Array.isArray(data.all_uoms) ? data.all_uoms : [];
        this.state.brands = Array.isArray(data.brands) ? data.brands : [];
        this.state.capabilities = data.capabilities || {};
        if (!this.canEditAnyCell()) this.editingRowId = null;
        this.state.total_rows = Number(data.total_rows ?? (data.rows || []).length) || 0;
        this.state.filters.page = Number(data.page) || this.state.filters.page || 1;
        this.state.rows = Array.isArray(data.rows) ? data.rows : [];
      } catch (err) {
        if (seq !== this.requestSeq) return;
        this.state.capabilities = {};
        this.state.error = err?.message || T("加载商品库存台账失败，请检查登录权限后重试。", "Failed to load inventory grid. Check permissions and retry.");
      } finally {
        if (seq === this.requestSeq) {
          this.state.loading = false;
          this.renderAll();
        }
      }
    }

    renderAll() {
      this.renderToolbarState();
      this.renderKpiStrip();
      this.renderTableHeader();
      this.renderTableBody();
      this.renderPager();
      this.renderBrandsDatalist();
    }

    renderToolbarState() {
      // Companies dropdown
      const companies = this.state.companies.length
        ? this.state.companies
        : (this.state.company ? [{name: this.state.company, company_name: this.state.company}] : []);
      this.$company.innerHTML = companies.map(c =>
        `<option value="${esc(c.name)}"${c.name === this.state.filters.company ? " selected" : ""}>${esc(c.company_name || c.name)}</option>`
      ).join("");

      // Warehouses dropdown
      const whOptions = [`<option value="">${esc(T("全部仓库", "All Warehouses"))}</option>`];
      for (const wh of this.state.warehouses) {
        const label = wh.warehouse_name || wh.name;
        whOptions.push(`<option value="${esc(wh.name)}"${wh.name === this.state.filters.warehouse ? " selected" : ""}>${esc(label)}</option>`);
      }
      this.$warehouse.innerHTML = whOptions.join("");

      // Role mode badge & inline permission prompt
      const badge = roleBadgeMeta(this.state.capabilities);
      this.$roleBadge.className = `hw-inv-role-badge ${badge.cls}`;
      this.$roleBadge.dataset.roleMode = badge.mode;
      this.$roleBadge.textContent = badge.text;
      this.$roleBadge.title = badge.tip;
      if (this.$roleHint) {
        this.$roleHint.dataset.roleMode = badge.mode;
        this.$roleHint.textContent = `${badge.text}：${badge.tip}`;
      }

      this.renderWriteButtons();
      this.$btnExport.style.display = this.state.capabilities.can_export ? "" : "none";
    }

    renderWriteButtons() {
      const caps = this.state.capabilities;
      const tip = T("仅管理员、主管与仓库负责人可新增或编辑商品库存", "Only administrators, directors and warehouse managers can add or edit inventory");
      const update = (button, allowed, label) => {
        const locked = !this.canManageLedger() || !allowed;
        button.disabled = locked;
        button.classList.toggle("hw-inv-btn-locked", locked);
        button.title = locked ? tip : "";
        button.textContent = locked ? `🔒 ${label}` : label;
      };
      update(this.$btnAdd, caps.can_create_item, T("＋ 新增商品", "+ Add Item"));
      update(this.$btnWh, caps.can_create_warehouse, T("＋ 新建仓库", "+ New Warehouse"));
    }

    renderKpiStrip() {
      const rows = this.state.rows || [];
      let pageQty = 0;
      let pageAmount = 0;
      let pageLocked = 0;
      let pageUnsettledOut = 0;
      let pagePendingSo = 0;
      let pageUnsettledIn = 0;
      let pagePendingPo = 0;
      let pageFreeAvail = 0;
      for (const r of rows) {
        pageQty += parseDecimal(r.qty) || 0;
        pageAmount += parseDecimal(r.amount) || 0;
        pageLocked += parseDecimal(r.reserved_stock_qty) || 0;
        pageUnsettledOut += parseDecimal(r.unsettled_out_qty) || 0;
        pagePendingSo += this.getPendingSoQty(r);
        pageUnsettledIn += parseDecimal(r.unsettled_in_qty) || 0;
        pagePendingPo += this.getPendingPoQty(r);
        pageFreeAvail += parseDecimal(r.free_available_qty) || 0;
      }
      const taxRate = this.state.tax_rate || 13;
      this.$kpiStrip.innerHTML = `
        <div class="hw-inv-kpi"><span>${esc(T("总台账行", "Total Rows"))}</span><b>${esc(this.state.total_rows)}</b></div>
        <div class="hw-inv-kpi"><span>${esc(T("本页数量合计", "Page Qty"))}</span><b>${esc(fmtQty(pageQty))}</b></div>
        <div class="hw-inv-kpi"><span>${esc(T("本页含税金额", "Page Amount"))}</span><b>¥${esc(fmtMoney(pageAmount))}</b></div>
        <div class="hw-inv-kpi is-lock"><span>${esc(T("锁仓数量", "Locked Qty"))}</span><b>${esc(fmtQty(pageLocked))}</b></div>
        <div class="hw-inv-kpi is-out"><span>${esc(T("已出库未核算", "Unsettled Out"))}</span><b>${esc(fmtQty(pageUnsettledOut))}</b></div>
        <div class="hw-inv-kpi is-pending-so"><span>${esc(T("销售待发货", "Pending Sales"))}</span><b>${esc(fmtQty(pagePendingSo))}</b></div>
        <div class="hw-inv-kpi is-in"><span>${esc(T("已入库未核算", "Unsettled In"))}</span><b>${esc(fmtQty(pageUnsettledIn))}</b></div>
        <div class="hw-inv-kpi is-pending-po"><span>${esc(T("采购在途", "Pending Purchase"))}</span><b>${esc(fmtQty(pagePendingPo))}</b></div>
        <div class="hw-inv-kpi is-ok"><span>${esc(T("可用数量", "Available Qty"))}</span><b>${esc(fmtQty(pageFreeAvail))}</b></div>
        <div class="hw-inv-kpi-note">${esc(T("计价口径：默认增值税含税单价", "Pricing Basis: VAT-inclusive rate"))}（${esc(taxRate)}%）· ${esc(T("点击锁仓、未核算或在途数字可钻取同源明细", "Click lock, unsettled, or in-transit numbers for drilldown"))}</div>
      `;
    }

    renderTableHeader() {
      const tiers = this.state.price_tiers || DEFAULT_PRICE_TIERS;
      const cols = [];
      const ths = [];

      for (const col of FIXED_COLUMNS) {
        cols.push(`<col style="width:${col.width}px" />`);
        const grpCls = col.group === "control" ? "hw-inv-th-control" : "hw-inv-th-main";
        const firstControl = col.key === "reserved_stock_qty" ? " hw-inv-group-start" : "";
        const alignCls = col.align === "right" ? " text-right" : (col.align === "center" ? " text-center" : "");
        const titleHint = col.key === "tax_inclusive_rate"
          ? `${colLabel(col)}（${this.state.tax_rate || 13}%${T("含税", " VAT incl.")}）`
          : colLabel(col);
        ths.push(`<th class="${grpCls}${firstControl}${alignCls}" data-col="${esc(col.key)}" title="${esc(titleHint)}">${esc(colLabel(col))}</th>`);
      }

      // Multi-tier price columns strictly placed at the end of business columns
      tiers.forEach((tier, idx) => {
        cols.push(`<col style="width:104px" />`);
        const tierLabel = tier.label || tier.name;
        const groupStart = idx === 0 ? " hw-inv-group-start" : "";
        ths.push(`<th class="hw-inv-th-price text-right${groupStart}" data-price-tier="${esc(tier.name)}" title="${esc(tierLabel)}">${esc(tierLabel)}</th>`);
      });

      // Sticky compact action column at the very right
      cols.push(`<col style="width:136px" />`);
      ths.push(`<th class="hw-inv-col-actions text-center">${esc(T("操作", "Actions"))}</th>`);

      this.$colgroup.innerHTML = cols.join("");
      this.$thead.innerHTML = `<tr>${ths.join("")}</tr>`;
    }

    renderTableBody() {
      const tiers = this.state.price_tiers || DEFAULT_PRICE_TIERS;
      const totalCols = FIXED_COLUMNS.length + tiers.length + 1;

      if (this.state.loading) {
        this.$tbody.innerHTML = `<tr><td colspan="${totalCols}" class="hw-inv-empty">${esc(T("正在加载商品库存台账…", "Loading product inventory..."))}</td></tr>`;
        return;
      }
      if (this.state.error) {
        this.$tbody.innerHTML = `<tr><td colspan="${totalCols}" class="hw-inv-empty is-error">${esc(this.state.error)}</td></tr>`;
        return;
      }
      if (!this.state.rows.length) {
        this.$tbody.innerHTML = `<tr><td colspan="${totalCols}" class="hw-inv-empty">${esc(T("当前筛选条件下暂无商品库存记录。", "No inventory rows match current filters."))}</td></tr>`;
        return;
      }

      const html = this.state.rows.map(row => {
        const isEditing = String(this.editingRowId) === String(row.row_id);
        return isEditing ? this.renderEditRowHtml(row, tiers) : this.renderReadRowHtml(row, tiers);
      }).join("");
      this.$tbody.innerHTML = html;
    }

    renderLockCell(row, kind) {
      if (kind === "reserved") {
        const val = parseDecimal(row.reserved_stock_qty) || 0;
        if (val > 0) {
          const tip = T("点击查看销售订单锁仓明细", "Click to view sales order lock details");
          return `<button type="button" class="hw-inv-badge is-lock" data-action="lock-details" data-row-id="${esc(row.row_id)}" title="${esc(tip)}">${esc(fmtQty(val))}</button>`;
        }
        return `<span class="hw-inv-zero">0</span>`;
      }
      if (kind === "out") {
        const val = parseDecimal(row.unsettled_out_qty) || 0;
        const b = row.unsettled_out_breakdown || {};
        const draftTotal = parseDecimal(b.draft_out_total_qty ?? b.draft_out_qty ?? val) || 0;
        const covered = parseDecimal(b.covered_draft_out_qty) || 0;
        const uncovered = parseDecimal(b.uncovered_draft_out_qty ?? val) || 0;
        const tip = `${T("出库草稿总计", "Draft Out Total")} ${fmtQty(draftTotal)} · ${T("锁仓已覆盖", "Lock Covered")} ${fmtQty(covered)} · ${T("净占用自由库存", "Net Uncovered")} ${fmtQty(uncovered)}`;
        if (val > 0) {
          return `<button type="button" class="hw-inv-badge is-out" data-action="lock-details" data-row-id="${esc(row.row_id)}" title="${esc(tip)}">${esc(fmtQty(val))}</button>`;
        }
        if (draftTotal > 0 || covered > 0) {
          return `<button type="button" class="hw-inv-badge is-muted-badge" data-action="lock-details" data-row-id="${esc(row.row_id)}" title="${esc(tip)}">0</button>`;
        }
        return `<span class="hw-inv-zero" title="${esc(tip)}">0</span>`;
      }
      if (kind === "pending_so") {
        const val = this.getPendingSoQty(row);
        const tip = T("点击查看销售待发货订单明细", "Click to view pending sales order details");
        if (val > 0) {
          return `<button type="button" class="hw-inv-badge is-pending-so" data-action="lock-details" data-row-id="${esc(row.row_id)}" title="${esc(tip)}">${esc(fmtQty(val))}</button>`;
        }
        return `<span class="hw-inv-zero">0</span>`;
      }
      if (kind === "in") {
        const val = parseDecimal(row.unsettled_in_qty) || 0;
        const tip = T("仅统计已开入库草稿单，点击查看明细", "Draft inbound documents only; click for details");
        if (val > 0) {
          return `<button type="button" class="hw-inv-badge is-in" data-action="lock-details" data-row-id="${esc(row.row_id)}" title="${esc(tip)}">${esc(fmtQty(val))}</button>`;
        }
        return `<span class="hw-inv-zero" title="${esc(tip)}">0</span>`;
      }
      if (kind === "pending_po") {
        const val = this.getPendingPoQty(row);
        const tip = T("点击查看采购在途订单明细", "Click to view pending purchase order details");
        if (val > 0) {
          return `<button type="button" class="hw-inv-badge is-pending-po" data-action="lock-details" data-row-id="${esc(row.row_id)}" title="${esc(tip)}">${esc(fmtQty(val))}</button>`;
        }
        return `<span class="hw-inv-zero">0</span>`;
      }
      const avail = parseDecimal(row.free_available_qty) || 0;
      const locked = parseDecimal(row.reserved_stock_qty) || 0;
      const out = parseDecimal(row.unsettled_out_breakdown?.uncovered_draft_out_qty ?? row.unsettled_out_qty) || 0;
      const proj = row.projected_available_qty != null ? fmtQty(row.projected_available_qty) : fmtQty(avail);
      const cls = avail <= 0 && (locked > 0 || out > 0) ? "is-danger" : (avail > 0 ? "is-ok" : "is-muted");
      const tip = `${T("可用数量：", "Free Available: ")}${fmtQty(avail)} · ${T("预计可用：", "Projected Available: ")}${proj}`;
      return `<span class="hw-inv-avail ${cls}" title="${esc(tip)}">${esc(fmtQty(avail))}</span>`;
    }

    renderReadRowHtml(row, tiers) {
      const canEdit = this.canEditAnyCell();
      const cellText = (val, extraTitle = "") => {
        const s = val == null ? "" : String(val);
        return `<span class="hw-inv-cell-text" title="${esc(extraTitle || s)}">${esc(s)}</span>`;
      };
      const whTitle = row.warehouse && row.warehouse !== row.warehouse_name
        ? `${row.warehouse_name || ""}（${row.warehouse}）`
        : (row.warehouse_name || row.warehouse || "");
      const rateTip = row.tax_inclusive_rate != null
        ? `${T("含税单价", "Tax-Incl.")}: ${fmtMoney(row.tax_inclusive_rate)} · ${T("不含税参考价", "Tax-Excl. Ref")}: ${calcTaxExclusiveRate(row.tax_inclusive_rate, row.tax_rate || this.state.tax_rate).toFixed(4)}`
        : "";
      const prices = row.prices || {};

      const tierCells = tiers.map((tier, idx) => {
        const val = prices[tier.name];
        const formatted = fmtMoney(val, true);
        const startCls = idx === 0 ? " hw-inv-group-start" : "";
        return `<td class="text-right hw-inv-num${startCls}" title="${esc(formatted)}">${esc(formatted || "—")}</td>`;
      }).join("");

      const readonlyActionTip = T("仅管理员、主管与仓库负责人可编辑商品库存", "Only administrators, directors and warehouse managers can edit inventory");
      const stockLockTip = T("仅管理员、主管与仓库负责人可调整库存数量", "Only administrators, directors and warehouse managers can adjust stock quantities");
      const canStock = this.canManageLedger() && this.canAdjustStock();
      const editBtnHtml = canEdit
        ? `<button type="button" class="btn btn-xs btn-default hw-inv-row-btn" data-action="edit-row" data-row-id="${esc(row.row_id)}">${esc(T("编辑", "Edit"))}</button>`
        : `<button type="button" class="btn btn-xs btn-default hw-inv-row-btn hw-inv-btn-locked" disabled title="${esc(readonlyActionTip)}">${esc(T("🔒 编辑", "🔒 Edit"))}</button>`;
      const adjustBtnHtml = canStock
        ? `<button type="button" class="btn btn-xs btn-default hw-inv-row-btn hw-inv-btn-adjust" data-action="adjust-stock" data-row-id="${esc(row.row_id)}">${esc(T("调库", "Adjust Stock"))}</button>`
        : `<button type="button" class="btn btn-xs btn-default hw-inv-row-btn hw-inv-btn-locked" disabled title="${esc(stockLockTip)}">${esc(T("🔒 调库", "🔒 Adjust"))}</button>`;

      return `
        <tr data-row-id="${esc(row.row_id)}">
          <td>${cellText(row.warehouse_name || row.warehouse, whTitle)}</td>
          <td>${cellText(row.impa_code || "")}</td>
          <td class="hw-inv-item-name">${cellText(row.item_name || row.item_code, `${row.item_name || ""} (${row.item_code || ""})`)}</td>
          <td>${cellText(row.short_name || "")}</td>
          <td>${cellText(row.english_name || "")}</td>
          <td>${cellText(row.specification || "")}</td>
          <td>${cellText(row.model || "")}</td>
          <td>${cellText(row.brand || "")}</td>
          <td class="text-right hw-inv-num">${esc(fmtQty(row.qty))}</td>
          <td class="text-center">${esc(row.uom || "")}</td>
          <td class="text-right hw-inv-num" title="${esc(rateTip)}">${esc(fmtMoney(row.tax_inclusive_rate))}</td>
          <td class="text-right hw-inv-num hw-inv-amount">${esc(fmtMoney(row.amount))}</td>
          <td class="text-right hw-inv-group-start">${this.renderLockCell(row, "reserved")}</td>
          <td class="text-right">${this.renderLockCell(row, "out")}</td>
          <td class="text-right">${this.renderLockCell(row, "pending_so")}</td>
          <td class="text-right">${this.renderLockCell(row, "in")}</td>
          <td class="text-right">${this.renderLockCell(row, "pending_po")}</td>
          <td class="text-right">${this.renderLockCell(row, "available")}</td>
          ${tierCells}
          <td class="hw-inv-col-actions text-center"><div class="hw-inv-row-actions">${editBtnHtml}${adjustBtnHtml}</div></td>
        </tr>
      `;
    }

    renderEditRowHtml(row, tiers) {
      const caps = this.state.capabilities || {};
      const canItem = Boolean(caps.can_edit_item);
      const canPrice = Boolean(caps.can_edit_price);
      const canStock = this.canAdjustStock();
      const saving = String(this.savingRowId) === String(row.row_id);
      const readonlyAttr = ok => (ok ? "" : " readonly disabled");
      const qtyReadonlyTip = canStock
        ? T("行内编辑仅维护商品资料与价格，调整库存数量请点右侧“调库”", "Inline edit only updates item details and prices; use Adjust Stock to change quantity")
        : T("仅主管与仓库负责人可修改库存数量", "Only directors and warehouse managers can modify stock quantities");
      const qtyHintText = canStock
        ? T("调库请点右侧“调库”", "Use Adjust Stock")
        : T("仅主管/仓管可改", "Director/WH only");
      const uomOptions = buildUomOptionsHtml(this.state.counting_uoms, this.state.all_uoms, row.uom || "件");
      const prices = row.prices || {};

      // V22-REQ-01: Inline edit never renders an editable qty input to prevent accidental stock changes
      const qtyHtml = `<div class="hw-inv-locked-qty hw-inv-readonly-qty" title="${esc(qtyReadonlyTip)}" data-readonly-reason="${esc(qtyReadonlyTip)}"><span>${esc(fmtQty(row.qty))}</span>${canStock ? "" : `<span aria-hidden="true">🔒</span>`}</div><span class="hw-inv-rate-hint hw-inv-readonly-hint" title="${esc(qtyReadonlyTip)}">${esc(qtyHintText)}</span>`;

      const tierInputs = tiers.map((tier, idx) => {
        const v = prices[tier.name];
        const valStr = v === null || v === undefined || v === "" ? "" : fmtMoney(v, true);
        const startCls = idx === 0 ? " hw-inv-group-start" : "";
        return `<td class="${startCls}"><input type="number" class="hw-inv-input text-right" data-price-tier="${esc(tier.name)}" min="0" step="0.01" placeholder="—" value="${esc(valStr)}"${readonlyAttr(canPrice)} /></td>`;
      }).join("");

      return `
        <tr class="is-editing" data-row-id="${esc(row.row_id)}">
          <td><span class="hw-inv-cell-text" title="${esc(row.warehouse || "")}">${esc(row.warehouse_name || row.warehouse || "")}</span></td>
          <td><input type="text" class="hw-inv-input" data-field="impa_code" maxlength="32" value="${esc(row.impa_code || "")}"${readonlyAttr(canItem)} /></td>
          <td><input type="text" class="hw-inv-input" data-field="item_name" value="${esc(row.item_name || "")}"${readonlyAttr(canItem)} /></td>
          <td><input type="text" class="hw-inv-input" data-field="short_name" value="${esc(row.short_name || "")}"${readonlyAttr(canItem)} /></td>
          <td><input type="text" class="hw-inv-input" data-field="english_name" value="${esc(row.english_name || "")}"${readonlyAttr(canItem)} /></td>
          <td><input type="text" class="hw-inv-input" data-field="specification" value="${esc(row.specification || "")}"${readonlyAttr(canItem)} /></td>
          <td><input type="text" class="hw-inv-input" data-field="model" value="${esc(row.model || "")}"${readonlyAttr(canItem)} /></td>
          <td><input type="text" class="hw-inv-input" data-field="brand" list="hw-inv-brands-datalist" value="${esc(row.brand || "")}"${readonlyAttr(canItem)} /></td>
          <td>${qtyHtml}</td>
          <td><select class="hw-inv-input" data-field="uom"${readonlyAttr(canItem)}>${uomOptions}</select></td>
          <td>
            <input type="number" class="hw-inv-input text-right" data-field="tax_inclusive_rate" min="0" step="0.01" placeholder="0.00" value="${esc(fmtMoney(row.tax_inclusive_rate, true))}" title="${esc(T("13%含税单价", "13% VAT-inclusive rate"))}"${readonlyAttr(canItem)} />
            <span class="hw-inv-rate-hint">${esc(this.state.tax_rate || 13)}%${esc(T("含税", " incl."))}</span>
          </td>
          <td class="text-right hw-inv-num hw-inv-amount hw-inv-live-amount" data-base-qty="${esc(fmtQty(row.qty))}">${esc(fmtMoney(row.amount))}</td>
          <td class="text-right hw-inv-group-start">${this.renderLockCell(row, "reserved")}</td>
          <td class="text-right">${this.renderLockCell(row, "out")}</td>
          <td class="text-right">${this.renderLockCell(row, "pending_so")}</td>
          <td class="text-right">${this.renderLockCell(row, "in")}</td>
          <td class="text-right">${this.renderLockCell(row, "pending_po")}</td>
          <td class="text-right">${this.renderLockCell(row, "available")}</td>
          ${tierInputs}
          <td class="hw-inv-col-actions text-center">
            <div class="hw-inv-row-actions">
              <button type="button" class="btn btn-xs btn-primary hw-inv-row-btn" data-action="save-row" data-row-id="${esc(row.row_id)}"${saving ? " disabled" : ""}>${esc(saving ? T("保存中", "Saving") : T("保存", "Save"))}</button>
              <button type="button" class="btn btn-xs btn-default hw-inv-row-btn" data-action="cancel-row" data-row-id="${esc(row.row_id)}"${saving ? " disabled" : ""}>${esc(T("取消", "Cancel"))}</button>
            </div>
          </td>
        </tr>
      `;
    }

    async saveInlineRow(rowId) {
      if (!this.canEditAnyCell()) return;
      const row = this.findRow(rowId);
      const tr = this.$tbody.querySelector(`tr.is-editing[data-row-id="${CSS.escape(String(rowId))}"]`);
      if (!row || !tr || this.savingRowId) return;

      const getVal = field => {
        const el = tr.querySelector(`[data-field='${field}']`);
        return el ? el.value : "";
      };
      const itemName = getVal("item_name").trim();
      if (!itemName) {
        frappe.show_alert({message: T("商品名称不能为空。", "Item name is required."), indicator: "red"});
        return;
      }
      const taxRateVal = parseDecimal(getVal("tax_inclusive_rate"));
      if (taxRateVal !== null && taxRateVal < 0) {
        frappe.show_alert({message: T("含税单价不能为负数。", "Tax-inclusive rate cannot be negative."), indicator: "red"});
        return;
      }

      const caps = this.state.capabilities || {};
      const prices = {};
      if (caps.can_edit_price) {
        tr.querySelectorAll("[data-price-tier]").forEach(input => {
          const tierName = input.dataset.priceTier;
          const raw = input.value.trim();
          prices[tierName] = raw === "" ? null : parseDecimal(raw);
        });
      }

      // V22-REQ-01: Inline save strictly edits item metadata & prices only; never sends qty or stock adjustment flags
      const payload = {
        is_new: false,
        company: this.state.filters.company || this.state.company,
        warehouse: row.warehouse,
        item_code: row.item_code,
        impa_code: getVal("impa_code").trim(),
        item_name: itemName,
        short_name: getVal("short_name").trim(),
        english_name: getVal("english_name").trim(),
        specification: getVal("specification").trim(),
        model: getVal("model").trim(),
        brand: getVal("brand").trim(),
        item_group: row.item_group || "",
        uom: getVal("uom") || row.uom || "件",
        tax_inclusive_rate: taxRateVal,
        prices,
        clear_blank_prices: Boolean(caps.can_edit_price),
        expected_item_modified: row.item_modified || "",
      };

      this.savingRowId = rowId;
      this.renderTableBody();
      try {
        const resp = await frappe.call({
          method: "hardware_erp.inventory_control.save_inventory_row",
          args: {payload: JSON.stringify(payload)},
        });
        const result = resp?.message || {};
        if (result.error_code === "ITEM_CONFLICT") {
          this.editingRowId = null;
          this.savingRowId = null;
          frappe.msgprint({
            title: T("商品资料冲突，已刷新", "Item Conflict Refreshed"),
            indicator: "orange",
            message: esc(T("商品资料版本已更新，已阻止覆盖，已为您刷新最新数据，请核对后重新编辑。", "Item details were updated by another user. Overwrite was blocked and the latest data has been refreshed. Please review and try again.")),
          });
          this.load();
          return;
        }
        if (result.row) {
          const idx = this.state.rows.findIndex(r => String(r.row_id) === String(rowId));
          if (idx >= 0) this.state.rows[idx] = result.row;
        }
        if (payload.brand && !this.state.brands.includes(payload.brand)) {
          this.state.brands.push(payload.brand);
          this.renderBrandsDatalist();
        }
        this.editingRowId = null;
        this.savingRowId = null;
        this.renderKpiStrip();
        this.renderTableBody();
        this.notifySaveResult(result);
      } catch (err) {
        const errInfo = extractErrorInfo(err);
        this.savingRowId = null;
        const isItemConflict = errInfo.code === "ITEM_CONFLICT"
          || errInfo.raw.includes("ITEM_CONFLICT")
          || errInfo.raw.includes("已被他人更新")
          || Number(err?.status || err?.httpStatus || err?.responseJSON?.http_status_code) === 409;
        if (isItemConflict) {
          this.editingRowId = null;
          frappe.msgprint({
            title: T("商品资料冲突，已刷新", "Item Conflict Refreshed"),
            indicator: "orange",
            message: esc(T("商品资料版本已更新，已阻止覆盖，已为您刷新最新数据，请核对后重新编辑。", "Item details were updated by another user. Overwrite was blocked and the latest data has been refreshed. Please review and try again.")),
          });
          this.load();
          return;
        }
        this.renderTableBody();
        frappe.msgprint({
          title: T("保存失败", "Save Failed"),
          indicator: "red",
          message: esc(errInfo.text || err?.message || T("保存商品库存行失败，请检查权限与填写数据。", "Failed to save inventory row.")),
        });
      }
    }

    notifySaveResult(result) {
      const voucher = result?.stock_voucher;
      if (voucher && voucher.name) {
        const indicator = Number(voucher.docstatus) === 1 ? "green" : "orange";
        const statusText = voucher.status_label || (Number(voucher.docstatus) === 1
          ? T("已直接过账", "Posted directly")
          : T("已生成待审草稿，计入未核算", "Created pending draft, counted in unsettled"));
        frappe.show_alert({
          message: `${T("保存成功，库存单据：", "Saved, stock voucher: ")}<b>${esc(voucher.name)}</b>（${esc(statusText)}）`,
          indicator,
        }, 7);
        return;
      }
      frappe.show_alert({
        message: esc(result?.message || T("商品库存记录已保存。", "Inventory row saved.")),
        indicator: "green",
      }, 5);
    }

    renderPager() {
      const total = this.state.total_rows || 0;
      const pageSize = this.state.filters.page_size || 50;
      const totalPages = Math.max(1, Math.ceil(total / pageSize));
      const curPage = Math.min(this.state.filters.page || 1, totalPages);
      this.state.filters.page = curPage;
      this.$footerInfo.textContent = `${T("共", "Total")} ${total} ${T("条记录", "rows")} · ${T("当前显示", "Showing")} ${this.state.rows.length} ${T("条", "rows")}`;
      this.$pageIndicator.textContent = `${curPage} / ${totalPages}`;
      this.$btnPrev.disabled = curPage <= 1 || this.state.loading;
      this.$btnNext.disabled = curPage >= totalPages || this.state.loading;
    }

    renderBrandsDatalist() {
      this.$brandsDatalist.innerHTML = (this.state.brands || [])
        .map(b => `<option value="${esc(b)}"></option>`).join("");
    }

    exportExcel() {
      const company = this.state.filters.company || this.state.company;
      if (!company) {
        frappe.msgprint(T("请先选择公司。", "Please select a company first."));
        return;
      }
      const filters = {
        company,
        to_date: frappe.datetime.get_today(),
        warehouse: this.state.filters.warehouse || "",
        keyword: this.state.filters.keyword || "",
        include_zero: this.state.filters.include_zero ? 1 : 0,
        include_disabled: this.state.filters.include_disabled ? 1 : 0,
      };
      const query = new URLSearchParams({filters: JSON.stringify(filters)});
      window.open(
        "/api/method/erpnext_zh.hardware_workbench.report.product_inventory.product_inventory.download_inventory?" + query,
        "_blank",
        "noopener"
      );
    }

    openAddItemDialog() {
      const caps = this.state.capabilities || {};
      const canStock = this.canAdjustStock();
      const warehouses = this.state.warehouses || [];
      const defaultWh = this.state.filters.warehouse
        || this.state.default_warehouse
        || warehouses.find(w => String(w.warehouse_name || w.name).includes("主仓库"))?.name
        || warehouses[0]?.name
        || "";
      const tiers = this.state.price_tiers || DEFAULT_PRICE_TIERS;
      const taxRate = this.state.tax_rate || 13;
      const impaLabel = isEn() ? "IMPA Code" : "IMPA码";

      const dialog = new frappe.ui.Dialog({
        title: T("新增商品并入库存台账", "Add New Item to Inventory"),
        size: "large",
        fields: [
          {fieldtype: "Section Break", label: T("仓库与基础商品信息", "Warehouse & Item Details")},
          {
            fieldname: "warehouse",
            label: T("仓库", "Warehouse"),
            fieldtype: "Select",
            reqd: 1,
            options: warehouses.map(w => ({label: w.warehouse_name || w.name, value: w.name})),
            default: defaultWh,
          },
          {
            fieldname: "impa_code",
            label: impaLabel,
            fieldtype: "Data",
            description: T("可选，启用商品中不可重复（最多 32 位）", "Optional, unique among enabled items (max 32 chars)"),
          },
          {fieldname: "item_name", label: T("商品名称", "Item Name"), fieldtype: "Data", reqd: 1},
          {fieldname: "short_name", label: T("简名", "Short Name"), fieldtype: "Data"},
          {fieldname: "english_name", label: T("英文名称", "English Name"), fieldtype: "Data"},
          {fieldtype: "Column Break"},
          {fieldname: "specification", label: T("规格", "Specification"), fieldtype: "Data"},
          {fieldname: "model", label: T("型号", "Model"), fieldtype: "Data"},
          {fieldname: "brand", label: T("品牌", "Brand"), fieldtype: "Data", description: T("可输入已有品牌或新品牌", "Existing or new brand")},
          {fieldtype: "Section Break", label: T("期初数量、计数单位与含税单价", "Opening Qty, Counting UOM & Tax-Inclusive Rate")},
          {
            fieldname: "qty",
            label: T("数量", "Quantity"),
            fieldtype: "Float",
            default: "",
            read_only: canStock ? 0 : 1,
            description: canStock
              ? T("留空则仅建商品资料，不自动生成期初库存入账单据", "Leave blank to create item details only without generating an opening stock entry")
              : T("仅主管与仓库负责人可录入或修改库存数量", "Only directors and warehouse managers can edit stock quantity"),
          },
          {fieldname: "uom_html", fieldtype: "HTML"},
          {fieldtype: "Column Break"},
          {
            fieldname: "tax_inclusive_rate",
            label: `${T("含税单价", "Tax-Inclusive Rate")}（${taxRate}%${T("含税", " VAT")}）`,
            fieldtype: "Float",
            default: 0,
          },
          {fieldname: "amount_preview_html", fieldtype: "HTML"},
          {fieldtype: "Section Break", label: T("多级分档售价（置于表尾）", "Multi-Tier Selling Prices")},
          {fieldname: "prices_html", fieldtype: "HTML"},
        ],
        primary_action_label: T("保存并加入台账", "Save Item"),
        primary_action: async values => {
          if (!this.canManageLedger() || !this.state.capabilities.can_create_item) return;
          const uomSelect = dialog.$wrapper.find(".hw-inv-dlg-uom")[0];
          const uom = uomSelect ? uomSelect.value : "件";
          const rawQtyInput = dialog.fields_dict?.qty?.$input ? dialog.fields_dict.qty.$input.val() : values.qty;
          const qtyBlank = rawQtyInput === "" || rawQtyInput === null || rawQtyInput === undefined || String(rawQtyInput).trim() === "";
          const qtyVal = canStock ? (qtyBlank ? null : parseDecimal(rawQtyInput)) : null;
          const rateVal = parseDecimal(values.tax_inclusive_rate) ?? 0;
          if ((qtyVal !== null && qtyVal < 0) || rateVal < 0) {
            frappe.msgprint(T("数量与含税单价不能为负数。", "Quantity and tax-inclusive rate cannot be negative."));
            return;
          }
          const prices = {};
          if (caps.can_edit_price) {
            dialog.$wrapper.find(".hw-inv-dlg-price").each((_, el) => {
              const raw = el.value.trim();
              prices[el.dataset.priceTier] = raw === "" ? null : parseDecimal(raw);
            });
          }

          const payload = {
            is_new: true,
            company: this.state.filters.company || this.state.company,
            warehouse: values.warehouse,
            item_code: "",
            impa_code: String(values.impa_code || "").trim(),
            item_name: String(values.item_name || "").trim(),
            short_name: String(values.short_name || "").trim(),
            english_name: String(values.english_name || "").trim(),
            specification: String(values.specification || "").trim(),
            model: String(values.model || "").trim(),
            brand: String(values.brand || "").trim(),
            qty: canStock ? qtyVal : null,
            uom,
            tax_inclusive_rate: values.tax_inclusive_rate === "" || values.tax_inclusive_rate == null ? null : rateVal,
            prices,
            clear_blank_prices: Boolean(caps.can_edit_price),
            submit_stock_adjustment: true,
          };

          try {
            dialog.disable_primary_action();
            const resp = await frappe.call({
              method: "hardware_erp.inventory_control.save_inventory_row",
              args: {payload: JSON.stringify(payload)},
            });
            dialog.hide();
            this.notifySaveResult(resp?.message || {});
            this.load();
          } catch (err) {
            dialog.enable_primary_action();
            frappe.msgprint({
              title: T("新增商品失败", "Failed to Create Item"),
              indicator: "red",
              message: esc(err?.message || T("新增商品失败，请检查输入。", "Failed to create item.")),
            });
          }
        },
      });

      // Attach brand datalist
      const brandInput = dialog.fields_dict.brand?.$input;
      if (brandInput) brandInput.attr("list", "hw-inv-brands-datalist");

      // Counting UOM selector (prioritized counting UOMs, default 件)
      const uomWrap = dialog.fields_dict.uom_html.$wrapper;
      uomWrap.html(`
        <div class="frappe-control">
          <div class="clearfix"><label class="control-label">${esc(T("单位（常用计数单位置顶）", "Unit (Counting UOMs First)"))}</label></div>
          <select class="form-control hw-inv-dlg-uom">${buildUomOptionsHtml(this.state.counting_uoms, this.state.all_uoms, "件")}</select>
        </div>
      `);

      // Live amount & tax-exclusive preview
      const previewWrap = dialog.fields_dict.amount_preview_html.$wrapper;
      const updatePreview = () => {
        const q = parseDecimal(dialog.get_value("qty")) ?? 0;
        const r = parseDecimal(dialog.get_value("tax_inclusive_rate")) ?? 0;
        const amt = calcAmount(q, r);
        const excl = calcTaxExclusiveRate(r, taxRate);
        previewWrap.html(`
          <div class="hw-inv-dlg-preview">
            <div><span>${esc(T("含税金额预览", "Tax-Incl. Amount Preview"))}</span><strong>¥${esc(fmtMoney(amt))}</strong></div>
            <div><span>${esc(T("不含税参考价", "Tax-Excl. Reference"))}（${esc(taxRate)}%）</span><b>¥${esc(excl.toFixed(4))}</b></div>
          </div>
        `);
      };
      dialog.fields_dict.qty?.$input?.on("input", updatePreview);
      dialog.fields_dict.tax_inclusive_rate?.$input?.on("input", updatePreview);
      updatePreview();

      // Multi-tier selling prices grid
      const pricesWrap = dialog.fields_dict.prices_html.$wrapper;
      const priceDisabled = caps.can_edit_price ? "" : " disabled";
      pricesWrap.html(`
        <div class="hw-inv-dlg-prices">
          ${tiers.map(t => `
            <label class="hw-inv-dlg-price-item">
              <span>${esc(t.label || t.name)}</span>
              <input type="number" class="form-control input-sm hw-inv-dlg-price" data-price-tier="${esc(t.name)}" min="0" step="0.01" placeholder="${esc(T("留空不设", "Optional"))}"${priceDisabled} />
            </label>
          `).join("")}
        </div>
      `);

      dialog.show();
    }

    openCreateWarehouseDialog() {
      const companies = this.state.companies.length
        ? this.state.companies
        : (this.state.company ? [{name: this.state.company, company_name: this.state.company}] : []);
      const dialog = new frappe.ui.Dialog({
        title: T("新建仓库", "Create Warehouse"),
        fields: [
          {
            fieldname: "company",
            label: T("归属公司", "Company"),
            fieldtype: "Select",
            reqd: 1,
            options: companies.map(c => ({label: c.company_name || c.name, value: c.name})),
            default: this.state.filters.company || this.state.company,
          },
          {
            fieldname: "warehouse_name",
            label: T("仓库名称", "Warehouse Name"),
            fieldtype: "Data",
            reqd: 1,
            description: T("例如：主仓库、电商仓库、备件仓", "For example: Main Warehouse, Ecommerce Warehouse"),
          },
          {
            fieldname: "parent_warehouse",
            label: T("上级仓库（可选）", "Parent Warehouse (Optional)"),
            fieldtype: "Link",
            options: "Warehouse",
            get_query: () => ({filters: {company: dialog.get_value("company"), is_group: 1}}),
          },
        ],
        primary_action_label: T("确认新建", "Create"),
        primary_action: async values => {
          if (!this.canManageLedger() || !this.state.capabilities.can_create_warehouse) return;
          const whName = String(values.warehouse_name || "").trim();
          if (!whName) return;
          try {
            dialog.disable_primary_action();
            const resp = await frappe.call({
              method: "hardware_erp.inventory_control.create_warehouse",
              args: {
                warehouse_name: whName,
                company: values.company,
                parent_warehouse: values.parent_warehouse || "",
              },
            });
            const created = resp?.message?.warehouse;
            dialog.hide();
            frappe.show_alert({
              message: `${T("已新建仓库：", "Warehouse created: ")}<b>${esc(created?.warehouse_name || whName)}</b>`,
              indicator: "green",
            });
            this.load();
          } catch (err) {
            dialog.enable_primary_action();
            frappe.msgprint({
              title: T("新建仓库失败", "Failed to Create Warehouse"),
              indicator: "red",
              message: esc(err?.message || T("无法新建仓库，请检查名称是否重复或权限。", "Could not create warehouse.")),
            });
          }
        },
      });
      dialog.show();
    }

    async openAdjustStockDialog(row) {
      if (!this.canManageLedger() || !this.canAdjustStock()) {
        frappe.show_alert({
          message: T("当前账号无调整库存数量权限。", "Your account has no permission to adjust stock quantities."),
          indicator: "orange",
        });
        return;
      }

      const company = this.state.filters.company || this.state.company || "";
      let latest = {...row};
      try {
        const snapResp = await frappe.call({
          method: "hardware_erp.inventory_control.get_inventory_grid",
          args: {
            filters: JSON.stringify({
              company,
              warehouse: row.warehouse,
              item_code: row.item_code,
              include_zero: 1,
              include_disabled: 1,
              page: 1,
              page_size: 1,
            }),
          },
        });
        const snapRows = snapResp?.message?.rows;
        if (Array.isArray(snapRows) && snapRows.length > 0) {
          const exact = snapRows.find(r => r.item_code === row.item_code && r.warehouse === row.warehouse) || snapRows[0];
          if (exact) {
            latest = exact;
            const idx = this.state.rows.findIndex(r => String(r.row_id) === String(row.row_id));
            if (idx >= 0) {
              this.state.rows[idx] = exact;
              this.renderKpiStrip();
              this.renderTableBody();
            }
          }
        }
      } catch (_err) {
        // Keep current row snapshot if refresh fails; backend optimistic lock still blocks stale adjustments
      }

      const baselineQty = parseDecimal(latest.qty) ?? 0;
      const reservedQty = parseDecimal(latest.reserved_stock_qty) ?? 0;
      const unsettledOutQty = parseDecimal(latest.unsettled_out_qty) ?? 0;
      const uncoveredDraftOutQty = parseDecimal(latest.unsettled_out_breakdown?.uncovered_draft_out_qty) ?? 0;
      const minRequiredStockQty = roundFixed(reservedQty + uncoveredDraftOutQty, 4);
      const freeAvailableQty = parseDecimal(latest.free_available_qty) ?? 0;
      const binModified = latest.bin_modified || "";
      const whLabel = latest.warehouse_name || latest.warehouse || "";
      const itemLabel = latest.item_name || latest.item_code || "";
      const reasonOptions = [
        {label: T("盘点盈亏", "Stock Count Variance"), value: "盘点盈亏"},
        {label: T("破损报废", "Damage or Scrap"), value: "破损报废"},
        {label: T("期初补录", "Opening Entry"), value: "期初补录"},
        {label: T("错账更正", "Ledger Correction"), value: "错账更正"},
        {label: T("其他", "Other"), value: "其他"},
      ];

      const dialog = new frappe.ui.Dialog({
        title: `${T("库存数量调整", "Adjust Stock Quantity")} — ${itemLabel}`,
        fields: [
          {fieldname: "baseline_html", fieldtype: "HTML"},
          {
            fieldname: "target_qty",
            label: T("目标库存数量", "Target Stock Quantity"),
            fieldtype: "Data",
            reqd: 1,
            default: fmtQty(baselineQty),
            description: T("请输入调整后的最终现存数量，不允许留空或负数", "Enter final stock quantity; blank or negative values are not allowed"),
          },
          {fieldname: "delta_preview_html", fieldtype: "HTML"},
          {
            fieldname: "adjustment_reason",
            label: T("调整原因", "Adjustment Reason"),
            fieldtype: "Select",
            reqd: 1,
            options: reasonOptions,
            default: "盘点盈亏",
          },
          {
            fieldname: "adjustment_note",
            label: T("调整说明备注", "Adjustment Note"),
            fieldtype: "Small Text",
            description: T("选填；选择“其他”原因时必须填写说明", "Optional; required when reason is Other"),
          },
        ],
        primary_action_label: T("确认调整库存", "Confirm Stock Adjustment"),
        primary_action: async values => {
          if (!this.canManageLedger() || !this.canAdjustStock()) return;
          const rawTarget = dialog.fields_dict?.target_qty?.$input
            ? dialog.fields_dict.target_qty.$input.val()
            : values.target_qty;
          const targetQty = parseStrictNonNegativeQty(rawTarget);
          if (targetQty === null) {
            frappe.msgprint({
              title: T("目标数量无效", "Invalid Target Quantity"),
              indicator: "red",
              message: esc(T("请输入有效的目标库存数量，不允许留空", "Please enter a valid target stock quantity; blank values are not allowed")),
            });
            return;
          }
          const delta = roundFixed(targetQty - baselineQty, 4);
          if (Math.abs(delta) < 1e-9) {
            frappe.show_alert({
              message: T("目标数量与当前实时现存一致，无需调整", "Target quantity matches current stock; no adjustment needed"),
              indicator: "orange",
            });
            return;
          }
          const reason = String(values.adjustment_reason || "").trim();
          if (!reason) {
            frappe.msgprint(T("请选择调整原因。", "Please select an adjustment reason."));
            return;
          }
          const note = String(values.adjustment_note || "").trim();
          if (reason === "其他" && !note) {
            frappe.msgprint(T("调整原因选择“其他”时必须填写调整说明备注。", "Adjustment note is required when reason is Other."));
            return;
          }

          const submitAdjustment = async confirmZero => {
            const payload = {
              company,
              warehouse: latest.warehouse,
              item_code: latest.item_code,
              target_qty: targetQty,
              expected_qty: baselineQty,
              expected_bin_modified: binModified,
              adjustment_reason: reason,
              adjustment_note: note,
              confirm_zero_stock: Boolean(confirmZero),
              submit_stock_adjustment: true,
            };
            try {
              if (dialog.disable_primary_action) dialog.disable_primary_action();
              const resp = await frappe.call({
                method: "hardware_erp.inventory_control.adjust_inventory_stock",
                args: {payload: JSON.stringify(payload)},
              });
              const result = resp?.message || {};
              if (result.error_code === "STOCK_CONFLICT") {
                dialog.hide();
                frappe.msgprint({
                  title: T("库存发生并发变更", "Stock Concurrency Conflict"),
                  indicator: "orange",
                  message: esc(T("库内现存已发生变化，已阻止覆盖，已为您刷新最新库存，请核对后重新调整。", "Current stock has changed on the server. Overwrite was blocked and the latest inventory has been refreshed. Please review and try again.")),
                });
                this.load();
                return;
              }
              dialog.hide();
              this.notifySaveResult(result);
              this.load();
            } catch (err) {
              const errInfo = extractErrorInfo(err);
              const isStockConflict = errInfo.code === "STOCK_CONFLICT"
                || errInfo.raw.includes("STOCK_CONFLICT")
                || errInfo.raw.includes("库存已更新")
                || errInfo.raw.includes("库存已发生变化")
                || errInfo.raw.includes("现存已发生变化")
                || Number(err?.status || err?.httpStatus || err?.responseJSON?.http_status_code) === 409;
              if (isStockConflict) {
                dialog.hide();
                frappe.msgprint({
                  title: T("库存发生并发变更", "Stock Concurrency Conflict"),
                  indicator: "orange",
                  message: esc(T("库内现存已发生变化，已阻止覆盖，已为您刷新最新库存，请核对后重新调整。", "Current stock has changed on the server. Overwrite was blocked and the latest inventory has been refreshed. Please review and try again.")),
                });
                this.load();
                return;
              }
              if (dialog.enable_primary_action) dialog.enable_primary_action();
              frappe.msgprint({
                title: T("调库失败", "Stock Adjustment Failed"),
                indicator: "red",
                message: esc(errInfo.text || err?.message || T("库存数量调整失败，请检查权限与当前库存状态。", "Failed to adjust stock quantity. Check permissions and current stock status.")),
              });
            }
          };

          if (baselineQty > 0 && targetQty === 0) {
            const confirmHtml = `
              <div class="hw-inv-zero-confirm">
                <div class="hw-inv-zero-confirm-title">${esc(T("高危操作：确认清零库存", "High-Risk Action: Confirm Zero Stock"))}</div>
                <p>${esc(T("即将把以下仓库商品的当前现存数量全部清零出库：", "You are about to clear all current stock to zero for:"))}</p>
                <ul>
                  <li>${esc(T("仓库", "Warehouse"))}：<b>${esc(whLabel)}</b></li>
                  <li>${esc(T("商品名称", "Item Name"))}：<b>${esc(itemLabel)}</b>（${esc(latest.item_code || "")}）</li>
                  <li>${esc(T("当前实时现存数量", "Current Live Stock"))}：<b>${esc(fmtQty(baselineQty))}</b></li>
                  <li>${esc(T("本次将全量出库清零", "Full outbound quantity to zero"))}：<b>-${esc(fmtQty(baselineQty))}</b></li>
                </ul>
                <p class="hw-inv-zero-confirm-warn">${esc(T("此操作会立即生成出库单据并将库存清零，请核对仓库与商品无误后再确认。", "This will immediately create an outbound stock entry and clear inventory to zero. Verify warehouse and item before confirming."))}</p>
              </div>
            `;
            frappe.confirm(confirmHtml, () => submitAdjustment(true));
            return;
          }

          await submitAdjustment(false);
        },
      });

      const baselineWrap = dialog.fields_dict?.baseline_html?.$wrapper;
      if (baselineWrap) {
        baselineWrap.html(`
          <div class="hw-inv-adjust-baseline">
            <div class="hw-inv-adjust-meta">
              <span>${esc(T("仓库", "Warehouse"))}：<b>${esc(whLabel)}</b></span>
              <span>${esc(T("商品名称", "Item Name"))}：<b>${esc(itemLabel)}</b>（${esc(latest.item_code || "")}）</span>
            </div>
            <div class="hw-inv-adjust-kpis">
              <div class="hw-inv-modal-card"><span>${esc(T("当前实时现存", "Current Stock"))}</span><b>${esc(fmtQty(baselineQty))}</b></div>
              <div class="hw-inv-modal-card is-lock"><span>${esc(T("已锁仓数量", "Locked Qty"))}</span><b>${esc(fmtQty(reservedQty))}</b></div>
              <div class="hw-inv-modal-card is-out"><span>${esc(T("未核算已出库", "Unsettled Out"))}</span><b>${esc(fmtQty(unsettledOutQty))}</b></div>
              <div class="hw-inv-modal-card is-ok"><span>${esc(T("自由可用数量", "Free Available"))}</span><b>${esc(fmtQty(freeAvailableQty))}</b></div>
            </div>
          </div>
        `);
      }

      const targetInput = dialog.fields_dict?.target_qty?.$input;
      if (targetInput && targetInput.attr) {
        targetInput.attr("inputmode", "decimal");
      }

      const previewWrap = dialog.fields_dict?.delta_preview_html?.$wrapper;
      const updateDeltaPreview = () => {
        if (!previewWrap) return;
        const raw = targetInput ? targetInput.val() : (dialog.get_value ? dialog.get_value("target_qty") : "");
        const targetQty = parseStrictNonNegativeQty(raw);
        if (targetQty === null) {
          previewWrap.html(`
            <div class="hw-inv-adjust-delta is-danger">
              <strong>${esc(T("实时差额预览", "Live Delta Preview"))}</strong>
              <div>${esc(T("请输入有效的目标库存数量，不允许留空", "Please enter a valid target stock quantity; blank values are not allowed"))}</div>
            </div>
          `);
          return;
        }
        const delta = roundFixed(targetQty - baselineQty, 4);
        let cls = "is-zero";
        let detail = `${esc(T("调前", "Before"))} ${esc(fmtQty(baselineQty))} → ${esc(T("调后", "After"))} ${esc(fmtQty(targetQty))}（${esc(T("目标数量与当前实时现存一致，无需调整", "Target quantity matches current stock; no adjustment needed"))}）`;
        if (delta > 0) {
          cls = "is-up";
          detail = `${esc(T("调前", "Before"))} <b>${esc(fmtQty(baselineQty))}</b> → ${esc(T("调后", "After"))} <b>${esc(fmtQty(targetQty))}</b>（${esc(T("增加", "Increase"))} <b>+${esc(fmtQty(delta))}</b>）`;
        } else if (delta < 0) {
          cls = baselineQty > 0 && targetQty === 0 ? "is-danger" : "is-down";
          detail = `${esc(T("调前", "Before"))} <b>${esc(fmtQty(baselineQty))}</b> → ${esc(T("调后", "After"))} <b>${esc(fmtQty(targetQty))}</b>（${esc(T("减少", "Decrease"))} <b>-${esc(fmtQty(Math.abs(delta)))}</b>）`;
        }
        const warnings = [];
        if (baselineQty > 0 && targetQty === 0) {
          warnings.push(`<div class="hw-inv-adjust-warn is-danger">${esc(T("高危提醒：当前现存将被全部清零出库，提交前需二次确认", "High risk: all current stock will be cleared to zero and requires confirmation"))}</div>`);
        }
        if (targetQty < minRequiredStockQty) {
          warnings.push(`<div class="hw-inv-adjust-warn">${esc(T("注意：目标数量低于当前已锁仓与未覆盖出库草稿之和", "Warning: target quantity is below locked plus uncovered outbound draft quantity"))}（${esc(fmtQty(minRequiredStockQty))}）</div>`);
        }
        previewWrap.html(`
          <div class="hw-inv-adjust-delta ${cls}">
            <strong>${esc(T("实时差额预览", "Live Delta Preview"))}</strong>
            <div>${detail}</div>
            ${warnings.join("")}
          </div>
        `);
      };
      if (targetInput && targetInput.on) {
        targetInput.on("input change", updateDeltaPreview);
      }
      dialog.show();
      if (targetInput && String(targetInput.val() ?? "").trim() === "") {
        targetInput.val(fmtQty(baselineQty));
      }
      updateDeltaPreview();
    }

    openLockDetailsDialog(row) {
      const dialog = new frappe.ui.Dialog({
        title: `${T("锁仓与未核算明细", "Lock & Unsettled Stock Details")} — ${row.item_name || row.item_code}（${row.warehouse_name || row.warehouse}）`,
        size: "extra-large",
        fields: [{fieldname: "body_html", fieldtype: "HTML"}],
      });
      const wrap = dialog.fields_dict.body_html.$wrapper;

      const loadDetails = async () => {
        wrap.html(`<div class="hw-inv-empty">${esc(T("正在读取锁仓与未核算单据…", "Loading lock and unsettled details..."))}</div>`);
        try {
          const resp = await frappe.call({
            method: "hardware_erp.inventory_control.get_stock_lock_details",
            args: {
              item_code: row.item_code,
              warehouse: row.warehouse,
              company: this.state.filters.company || this.state.company || "",
            },
          });
          const data = resp?.message || {};
          const summary = data.summary || row;
          const reservations = Array.isArray(data.reservations) ? data.reservations : [];
          const rawOutDocs = Array.isArray(data.unsettled_out_docs) ? data.unsettled_out_docs : [];
          const rawInDocs = Array.isArray(data.unsettled_in_docs) ? data.unsettled_in_docs : [];
          const outDraftDocs = Array.isArray(data.pending_so_docs)
            ? rawOutDocs
            : rawOutDocs.filter(d => d.category !== "unreserved_so" && d.category !== "pending_so");
          const pendingSoDocs = Array.isArray(data.pending_so_docs)
            ? data.pending_so_docs
            : rawOutDocs.filter(d => d.category === "unreserved_so" || d.category === "pending_so");
          const inDraftDocs = Array.isArray(data.pending_po_docs)
            ? rawInDocs
            : rawInDocs.filter(d => d.category !== "pending_po");
          const pendingPoDocs = Array.isArray(data.pending_po_docs)
            ? data.pending_po_docs
            : rawInDocs.filter(d => d.category === "pending_po");

          const sumVal = (list, fn) => roundFixed(list.reduce((acc, item) => acc + (parseDecimal(fn(item)) || 0), 0), 4);
          const totalResReserved = sumVal(reservations, r => r.reserved_qty);
          const totalResDelivered = sumVal(reservations, r => r.delivered_qty);
          const totalResRemaining = sumVal(reservations, r => r.remaining_locked_qty);

          const resolveOutDocQty = d => parseDecimal(d.doc_qty ?? d.stock_qty ?? d.qty) ?? 0;
          const resolveOutCoveredQty = d => parseDecimal(d.lock_covered_qty ?? d.covered_qty) ?? 0;
          const resolveOutNetQty = d => {
            if (d.net_uncovered_qty !== undefined && d.net_uncovered_qty !== null) return parseDecimal(d.net_uncovered_qty) ?? 0;
            if (d.uncovered_qty !== undefined && d.uncovered_qty !== null) return parseDecimal(d.uncovered_qty) ?? 0;
            if (d.doc_qty !== undefined && d.doc_qty !== null && d.lock_covered_qty !== undefined && d.lock_covered_qty !== null) {
              return Math.max(0, roundFixed(resolveOutDocQty(d) - resolveOutCoveredQty(d), 4));
            }
            return parseDecimal(d.qty) ?? 0;
          };
          const totalOutDoc = sumVal(outDraftDocs, resolveOutDocQty);
          const totalOutCovered = sumVal(outDraftDocs, resolveOutCoveredQty);
          const totalOutNet = sumVal(outDraftDocs, resolveOutNetQty);
          const totalInDraft = sumVal(inDraftDocs, d => d.doc_qty ?? d.qty);
          const totalPendingSo = sumVal(pendingSoDocs, d => d.qty ?? d.remaining_qty ?? d.doc_qty);
          const totalPendingPo = sumVal(pendingPoDocs, d => d.qty ?? d.remaining_qty ?? d.doc_qty);

          const renderDocCell = (doc, fallbackDt) => {
            const label = doc.docname || doc.name || (doc.is_restricted ? T("（权限受限）", "(Restricted)") : "—");
            if (doc.is_restricted) {
              return `<span class="hw-inv-restricted-doc" style="color:#64748b;font-style:italic;">${esc(label)}</span>`;
            }
            const dt = doc.doctype || fallbackDt || "";
            return `<button type="button" class="hw-inv-doc-link" data-open-dt="${esc(dt)}" data-open-dn="${esc(label)}">${esc(label)}</button>`;
          };

          const renderOutDraftTable = (docs, emptyText) => {
            if (!docs.length) return `<div class="hw-inv-modal-empty">${esc(emptyText)}</div>`;
            return `
              <div class="hw-inv-modal-table-wrap">
                <table class="hw-inv-modal-table">
                  <thead>
                    <tr>
                      <th>${esc(T("单据类型", "Document Type"))}</th>
                      <th>${esc(T("单号", "Document No."))}</th>
                      <th>${esc(T("往来单位", "Party"))}</th>
                      <th>${esc(T("关联销售单", "Linked Sales Order"))}</th>
                      <th class="text-right">${esc(T("原单数量", "Doc Qty"))}</th>
                      <th class="text-right">${esc(T("锁仓已覆盖", "Lock Covered"))}</th>
                      <th class="text-right">${esc(T("净占用自由库存", "Net Uncovered"))}</th>
                      <th>${esc(T("日期", "Date"))}</th>
                      <th>${esc(T("说明", "Category"))}</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${docs.map(d => {
                      const docQty = resolveOutDocQty(d);
                      const coveredQty = resolveOutCoveredQty(d);
                      const netQty = resolveOutNetQty(d);
                      const linkedSo = d.is_restricted ? "" : (d.against_sales_order || d.sales_order || "");
                      const linkedSoHtml = linkedSo
                        ? `<button type="button" class="hw-inv-doc-link" data-open-dt="Sales Order" data-open-dn="${esc(linkedSo)}">${esc(linkedSo)}</button>`
                        : "—";
                      const typeLabel = d.doctype_label || (d.is_restricted ? T("受限单据（无权查看明细）", "Restricted Documents (No Detail Access)") : (d.doctype || ""));
                      const catLabel = formatCategoryLabel(d.category) || (d.is_restricted ? T("脱敏汇总", "Redacted Summary") : "");
                      return `
                        <tr${d.is_restricted ? ' class="hw-inv-restricted-row"' : ""}>
                          <td>${esc(typeLabel)}</td>
                          <td>${renderDocCell(d)}</td>
                          <td>${esc(d.party || "—")}</td>
                          <td>${linkedSoHtml}</td>
                          <td class="text-right hw-inv-num">${esc(fmtQty(docQty))}</td>
                          <td class="text-right hw-inv-num">${coveredQty > 0 ? `<span class="hw-inv-status-pill">${esc(fmtQty(coveredQty))}</span>` : esc(fmtQty(coveredQty))}</td>
                          <td class="text-right hw-inv-num"><b>${esc(fmtQty(netQty))}</b></td>
                          <td>${esc(d.date || "—")}</td>
                          <td>${esc(catLabel)}</td>
                        </tr>
                      `;
                    }).join("")}
                  </tbody>
                  <tfoot>
                    <tr class="hw-inv-modal-total-row">
                      <td colspan="4">${esc(T("小计（与主表汇总同源恒等）", "Subtotal (Matches Ledger Summary)"))}</td>
                      <td class="text-right hw-inv-num"><b>${esc(fmtQty(totalOutDoc))}</b></td>
                      <td class="text-right hw-inv-num"><b>${esc(fmtQty(totalOutCovered))}</b></td>
                      <td class="text-right hw-inv-num"><b>${esc(fmtQty(totalOutNet))}</b></td>
                      <td colspan="2"></td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            `;
          };

          const renderSimpleDocTable = (docs, emptyText, totalQty) => {
            if (!docs.length) return `<div class="hw-inv-modal-empty">${esc(emptyText)}</div>`;
            return `
              <div class="hw-inv-modal-table-wrap">
                <table class="hw-inv-modal-table">
                  <thead>
                    <tr>
                      <th>${esc(T("单据类型", "Document Type"))}</th>
                      <th>${esc(T("单号", "Document No."))}</th>
                      <th>${esc(T("往来单位", "Party"))}</th>
                      <th class="text-right">${esc(T("数量", "Qty"))}</th>
                      <th>${esc(T("日期", "Date"))}</th>
                      <th>${esc(T("说明", "Category"))}</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${docs.map(d => {
                      const typeLabel = d.doctype_label || (d.is_restricted ? T("受限单据（无权查看明细）", "Restricted Documents (No Detail Access)") : (d.doctype || ""));
                      const catLabel = formatCategoryLabel(d.category) || (d.is_restricted ? T("脱敏汇总", "Redacted Summary") : "");
                      return `
                      <tr${d.is_restricted ? ' class="hw-inv-restricted-row"' : ""}>
                        <td>${esc(typeLabel)}</td>
                        <td>${renderDocCell(d)}</td>
                        <td>${esc(d.party || "—")}</td>
                        <td class="text-right hw-inv-num">${esc(fmtQty(d.doc_qty ?? d.qty ?? d.remaining_qty))}</td>
                        <td>${esc(d.date || "—")}</td>
                        <td>${esc(catLabel)}</td>
                      </tr>
                    `;
                    }).join("")}
                  </tbody>
                  <tfoot>
                    <tr class="hw-inv-modal-total-row">
                      <td colspan="3">${esc(T("小计", "Subtotal"))}</td>
                      <td class="text-right hw-inv-num"><b>${esc(fmtQty(totalQty))}</b></td>
                      <td colspan="2"></td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            `;
          };

          const resTableHtml = reservations.length
            ? `
              <div class="hw-inv-modal-table-wrap">
                <table class="hw-inv-modal-table">
                  <thead>
                    <tr>
                      <th>${esc(T("锁仓单号", "Reservation ID"))}</th>
                      <th>${esc(T("销售订单", "Sales Order"))}</th>
                      <th>${esc(T("客户", "Customer"))}</th>
                      <th class="text-right">${esc(T("锁仓量", "Reserved"))}</th>
                      <th class="text-right">${esc(T("已发量", "Delivered"))}</th>
                      <th class="text-right">${esc(T("剩余锁定", "Remaining Locked"))}</th>
                      <th>${esc(T("状态", "Status"))}</th>
                      <th class="text-center">${esc(T("操作", "Action"))}</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${reservations.map(r => {
                      const isRestricted = Boolean(r.is_restricted);
                      const voucherType = String(r.voucher_type || "Sales Order").trim();
                      const voucherNo = String(r.voucher_no || r.sales_order || "").trim();
                      const canReleaseSo = this.canManageLedger() && Boolean(r.can_cancel) && voucherType === "Sales Order" && Boolean(voucherNo) && !isRestricted;
                      const sreCell = isRestricted
                        ? `<span class="hw-inv-restricted-doc" style="color:#64748b;font-style:italic;">${esc(r.sre_name || T("（权限受限）", "(Restricted)"))}</span>`
                        : esc(r.sre_name);
                      const voucherCell = (isRestricted || !voucherNo)
                        ? `<span class="hw-inv-restricted-doc" style="color:#64748b;${isRestricted ? "font-style:italic;" : ""}">${esc(isRestricted ? (voucherNo || r.docname || T("（权限受限）", "(Restricted)")) : "—")}</span>`
                        : `<button type="button" class="hw-inv-doc-link" data-open-dt="${esc(voucherType)}" data-open-dn="${esc(voucherNo)}">${esc(voucherNo)}</button>`;
                      return `
                      <tr${isRestricted ? ' class="hw-inv-restricted-row"' : ""}>
                        <td>${sreCell}</td>
                        <td>${voucherCell}</td>
                        <td>${esc(r.customer || r.party || "—")}</td>
                        <td class="text-right hw-inv-num">${esc(fmtQty(r.reserved_qty))}</td>
                        <td class="text-right hw-inv-num">${esc(fmtQty(r.delivered_qty))}</td>
                        <td class="text-right hw-inv-num"><b>${esc(fmtQty(r.remaining_locked_qty))}</b></td>
                        <td><span class="hw-inv-status-pill">${esc(formatStatusLabel(r.status))}</span></td>
                        <td class="text-center">
                          ${canReleaseSo
                            ? `<button type="button" class="btn btn-xs btn-danger hw-inv-cancel-sre" data-voucher-type="${esc(voucherType)}" data-so="${esc(voucherNo)}" data-sre="${esc(r.sre_name)}">${esc(T("释放锁仓", "Release Lock"))}</button>`
                            : `<span class="hw-inv-zero">${esc(T("仅查看", "View Only"))}</span>`}
                        </td>
                      </tr>
                    `;
                    }).join("")}
                  </tbody>
                  <tfoot>
                    <tr class="hw-inv-modal-total-row">
                      <td colspan="3">${esc(T("小计", "Subtotal"))}</td>
                      <td class="text-right hw-inv-num"><b>${esc(fmtQty(totalResReserved))}</b></td>
                      <td class="text-right hw-inv-num"><b>${esc(fmtQty(totalResDelivered))}</b></td>
                      <td class="text-right hw-inv-num"><b>${esc(fmtQty(totalResRemaining))}</b></td>
                      <td colspan="2"></td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            `
            : `<div class="hw-inv-modal-empty">${esc(T("当前无有效销售订单锁仓记录。", "No active sales order reservations."))}</div>`;

          const summaryPendingSo = summary.pending_so_qty ?? summary.unsettled_out_breakdown?.unreserved_so_qty ?? this.getPendingSoQty(row);
          const summaryPendingPo = summary.pending_po_qty ?? summary.unsettled_in_breakdown?.pending_po_qty ?? this.getPendingPoQty(row);
          const restrictedNoticeHtml = data.has_restricted_docs
            ? `<div class="hw-inv-restricted-notice" style="margin-bottom:10px;padding:7px 11px;border-radius:6px;background:#f8fafc;border:1px solid #cbd5e1;color:#475569;font-size:12px;">${esc(T("部分关联单据受当前岗位权限限制，已以脱敏汇总行展示", "Some related documents are restricted by your role permissions and shown as redacted summary rows"))}</div>`
            : "";

          wrap.html(`
            ${restrictedNoticeHtml}
            <div class="hw-inv-modal-summary is-eight">
              <div class="hw-inv-modal-card"><span>${esc(T("账面数量", "Actual Qty"))}</span><b>${esc(fmtQty(summary.qty ?? summary.actual_qty ?? row.qty))}</b></div>
              <div class="hw-inv-modal-card is-lock"><span>${esc(T("锁仓数量", "Locked Qty"))}</span><b>${esc(fmtQty(summary.reserved_stock_qty ?? row.reserved_stock_qty))}</b></div>
              <div class="hw-inv-modal-card is-out"><span>${esc(T("已出库未核算", "Unsettled Out"))}</span><b>${esc(fmtQty(summary.unsettled_out_qty ?? row.unsettled_out_qty))}</b></div>
              <div class="hw-inv-modal-card is-pending-so"><span>${esc(T("销售待发货", "Pending Sales"))}</span><b>${esc(fmtQty(summaryPendingSo))}</b></div>
              <div class="hw-inv-modal-card is-in"><span>${esc(T("已入库未核算", "Unsettled In"))}</span><b>${esc(fmtQty(summary.unsettled_in_qty ?? row.unsettled_in_qty))}</b></div>
              <div class="hw-inv-modal-card is-pending-po"><span>${esc(T("采购在途", "Pending Purchase"))}</span><b>${esc(fmtQty(summaryPendingPo))}</b></div>
              <div class="hw-inv-modal-card is-ok"><span>${esc(T("可用数量", "Available Qty"))}</span><b>${esc(fmtQty(summary.free_available_qty ?? row.free_available_qty))}</b></div>
              <div class="hw-inv-modal-card"><span>${esc(T("预计可用", "Projected Available"))}</span><b>${esc(fmtQty(summary.projected_available_qty ?? row.projected_available_qty))}</b></div>
            </div>
            <div class="hw-inv-modal-section" data-section="reservations">
              <div class="hw-inv-modal-sec-head">
                <h5>${esc(T("一、销售订单锁仓明细", "1. Sales Order Lock Details"))}</h5>
                <span class="hw-inv-modal-subpill is-lock">${esc(T("小计", "Subtotal"))} ${esc(fmtQty(totalResRemaining))}</span>
              </div>
              ${resTableHtml}
            </div>
            <div class="hw-inv-modal-section" data-section="unsettled-out">
              <div class="hw-inv-modal-sec-head">
                <h5>${esc(T("二、已出库未核算（出库草稿单）", "2. Unsettled Outbound (Draft Outbound Docs)"))}</h5>
                <span class="hw-inv-modal-subpill is-out">${esc(T("原单合计", "Doc Total"))} ${esc(fmtQty(totalOutDoc))} · ${esc(T("锁仓已覆盖", "Lock Covered"))} ${esc(fmtQty(totalOutCovered))} · ${esc(T("净占用", "Net Uncovered"))} ${esc(fmtQty(totalOutNet))}</span>
              </div>
              ${renderOutDraftTable(outDraftDocs, T("暂无已出库未核算草稿单。", "No unsettled outbound draft documents."))}
            </div>
            <div class="hw-inv-modal-section" data-section="unsettled-in">
              <div class="hw-inv-modal-sec-head">
                <h5>${esc(T("三、已入库未核算（入库草稿单）", "3. Unsettled Inbound (Draft Inbound Docs)"))}</h5>
                <span class="hw-inv-modal-subpill is-in">${esc(T("小计", "Subtotal"))} ${esc(fmtQty(totalInDraft))}</span>
              </div>
              ${renderSimpleDocTable(inDraftDocs, T("暂无已入库未核算草稿单。", "No unsettled inbound draft documents."), totalInDraft)}
            </div>
            <div class="hw-inv-modal-section" data-section="pending-orders">
              <div class="hw-inv-modal-sec-head">
                <h5>${esc(T("四、销售待发货与采购在途单据", "4. Pending Sales & In-Transit Purchase Orders"))}</h5>
                <span class="hw-inv-modal-subpill is-pending-so">${esc(T("销售待发货", "Pending Sales"))} ${esc(fmtQty(totalPendingSo))} · ${esc(T("采购在途", "Pending Purchase"))} ${esc(fmtQty(totalPendingPo))}</span>
              </div>
              <div class="hw-inv-modal-subgrid">
                <div class="hw-inv-modal-subblock">
                  <h6>${esc(T("销售待发货单据", "Pending Sales Orders"))}（${esc(T("小计", "Subtotal"))} ${esc(fmtQty(totalPendingSo))}）</h6>
                  ${renderSimpleDocTable(pendingSoDocs, T("暂无销售待发货单据。", "No pending sales orders."), totalPendingSo)}
                </div>
                <div class="hw-inv-modal-subblock">
                  <h6>${esc(T("采购在途单据", "Pending Purchase Orders"))}（${esc(T("小计", "Subtotal"))} ${esc(fmtQty(totalPendingPo))}）</h6>
                  ${renderSimpleDocTable(pendingPoDocs, T("暂无采购在途单据。", "No pending purchase orders."), totalPendingPo)}
                </div>
              </div>
            </div>
          `);

          wrap.find("[data-open-dt]").on("click", function () {
            const dt = this.dataset.openDt;
            const dn = this.dataset.openDn;
            if (dt && dn) {
              dialog.hide();
              frappe.set_route("Form", dt, dn);
            }
          });

          const self = this;
          wrap.find(".hw-inv-cancel-sre").on("click", function (ev) {
            if (!self.canManageLedger()) return;
            const btn = ev.currentTarget;
            const voucherType = String(btn.dataset.voucherType || "Sales Order").trim();
            const so = String(btn.dataset.so || "").trim();
            const sre = String(btn.dataset.sre || "").trim();
            if (voucherType !== "Sales Order" || !so) return;
            frappe.confirm(
              `${T("确定释放销售订单的此条锁仓记录吗？释放后库存将重新变为可用。", "Release this sales order stock reservation? Stock will become available immediately.")}<br><b>${esc(so)}</b>（${esc(sre)}）`,
              async () => {
                try {
                  const res = await frappe.call({
                    method: "hardware_erp.inventory_control.manage_sales_order_reservation",
                    args: {sales_order: so, action: "cancel", sre_name: sre},
                  });
                  frappe.show_alert({
                    message: esc(res?.message?.message || T("已释放锁仓。", "Reservation released.")),
                    indicator: "green",
                  });
                  await Promise.all([loadDetails(), self.load()]);
                } catch (err) {
                  frappe.msgprint({
                    title: T("释放锁仓失败", "Release Failed"),
                    indicator: "red",
                    message: esc(err?.message || T("释放锁仓失败，请检查权限。", "Failed to release reservation.")),
                  });
                }
              }
            );
          });
        } catch (err) {
          wrap.html(`<div class="hw-inv-empty is-error">${esc(err?.message || T("加载锁仓明细失败。", "Failed to load lock details."))}</div>`);
        }
      };

      dialog.show();
      loadDetails();
    }
  }

  frappe.pages["hardware-inventory"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
      parent: wrapper,
      title: T("商品库存", "Product Inventory"),
      single_column: true,
    });
    wrapper.hwInventoryApp = new HardwareInventoryApp(page);
  };

  frappe.pages["hardware-inventory"].on_page_show = function (wrapper) {
    if (wrapper.hwInventoryApp) {
      wrapper.hwInventoryApp.applyRouteOptions();
      wrapper.hwInventoryApp.load();
    }
  };
})();
