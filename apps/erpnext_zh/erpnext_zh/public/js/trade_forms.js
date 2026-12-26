/* Native document fields and price lists; the server calculates the saved totals. */
$(document).ready(() => {
  const isEn = () => String(frappe.boot?.lang || "zh").toLowerCase().startsWith("en");
  const T = (zh, en) => (isEn() ? en : zh);
  const esc = value => frappe.utils.escape_html(String(value ?? ""));
  const COUNTING_UOMS = ["只", "件", "套", "副", "对", "把", "支", "根", "片", "块", "张"];
  const details = [
    "custom_impa_code", "custom_trade_short_name", "custom_trade_specification",
    "custom_trade_model", "custom_trade_name_en",
  ];
  const requirement = "custom_trade_line_requirement_en";
  const priceInput = "custom_trade_price_input";
  const documents = [
    "Quotation", "Purchase Order", "Purchase Receipt", "Purchase Invoice",
    "Sales Order", "Delivery Note", "Sales Invoice",
  ];

  async function renderInitialPrices(frm) {
    const field = frm.fields_dict[priceInput];
    if (!field) return;
    const show = frm.is_new() && frappe.model.can_create("Item Price") &&
      (frm.doc.is_sales_item || frm.doc.is_purchase_item);
    frm.toggle_display(priceInput, Boolean(show));
    if (!show) return;

    const item = frm.doc;
    const selling = item.is_sales_item;
    const buying = item.is_purchase_item;
    field.$wrapper.empty();
    const lists = await frappe.db.get_list("Price List", {
      fields: ["name", "currency", "selling", "buying"],
      filters: { enabled: 1 },
      or_filters: [
        ...(selling ? [["selling", "=", 1]] : []),
        ...(buying ? [["buying", "=", 1]] : []),
      ],
      order_by: "name asc",
      limit: 0,
    });
    if (item !== frm.doc || !frm.is_new() ||
        selling !== frm.doc.is_sales_item || buying !== frm.doc.is_purchase_item) return;

    const workbench = await window.hardware_workbench.context();
    if (item !== frm.doc || !frm.is_new() ||
        selling !== frm.doc.is_sales_item || buying !== frm.doc.is_purchase_item) return;
    const tiers = new Map(workbench.price_tiers.map(tier => [tier.name, tier]));
    lists.sort((a, b) => (tiers.get(a.name)?.number ?? Infinity) -
      (tiers.get(b.name)?.number ?? Infinity));
    const inputs = frm.tradePriceDrafts ||= new WeakMap();
    const draft = inputs.get(item) || Object.create(null);
    inputs.set(item, draft);
    frm.tradeActivePriceLists = lists.map(list => list.name);
    $("<p>", {class: "text-muted"}).text(
      "填写后随商品保存，按库存单位计价。留空的档位不生成价格记录。已保存商品可在本页维护价格。"
    ).appendTo(field.$wrapper);

    const container = $("<div>", {class: "trade-price-inputs"}).appendTo(field.$wrapper);
    for (const list of lists) {
      const label = $("<label>").text(`${tiers.get(list.name)?.label || __(list.name)}（${list.currency}）`).appendTo(container);
      $("<input>", {class: "form-control", type: "number", min: 0, step: "any"})
        .val(draft[list.name] ?? "")
        .on("input", function () { draft[list.name] = this.value; })
        .appendTo(label);
    }
  }

  function updateItemTaxHint(frm) {
    if (!frm.fields_dict.custom_tax_inclusive_rate) return;
    const taxRate = flt(frm.doc.custom_tax_rate) > 0 ? flt(frm.doc.custom_tax_rate) : 13;
    const gross = flt(frm.doc.custom_tax_inclusive_rate);
    if (gross > 0) {
      const excl = (gross / (1 + taxRate / 100)).toFixed(4);
      frm.set_df_property(
        "custom_tax_inclusive_rate",
        "description",
        `${T("按当前税率折算不含税参考价：", "Converted tax-exclusive reference rate: ")}${excl}（${taxRate}%）`
      );
    } else {
      frm.set_df_property(
        "custom_tax_inclusive_rate",
        "description",
        T("填写含税单价后自动提示不含税折算参考价（默认按 13% 增值税折算）。", "Enter tax-inclusive unit rate to preview tax-exclusive reference rate (default 13% VAT).")
      );
    }
  }

  frappe.ui.form.on("Item", {
    refresh(frm) {
      const impaLabel = isEn() ? "IMPA Code" : "IMPA码";
      for (const [name, label] of Object.entries({
        item_code: T("商品编号", "Item Code"),
        item_name: T("商品名称", "Item Name"),
        item_group: T("商品分类", "Item Group"),
        stock_uom: T("库存计量单位", "Stock UOM"),
        is_stock_item: T("库存商品", "Maintain Stock"),
        uoms: T("多单位换算", "UOM Conversions"),
        brand: T("品牌", "Brand"),
        valuation_method: T("库存成本算法", "Valuation Method"),
        custom_impa_code: impaLabel,
        custom_tax_rate: T("默认增值税率(%)", "Default VAT Rate (%)"),
        custom_tax_inclusive_rate: T("含税单价（13%含税）", "Tax-Inclusive Rate (13% VAT)"),
      })) {
        if (frm.fields_dict[name]) frm.set_df_property(name, "label", label);
      }
      if (frm.fields_dict.custom_impa_code) {
        frm.set_df_property(
          "custom_impa_code",
          "description",
          T("可选填写标准编码，启用商品中不可重复（最多 32 位）。", "Optional industry code; unique among enabled items (max 32 chars).")
        );
      }
      if (frm.fields_dict.stock_uom) {
        frm.set_df_property(
          "stock_uom",
          "description",
          `${T("常用计数单位优先：", "Preferred counting UOMs: ")}${COUNTING_UOMS.join("、")}`
        );
      }
      updateItemTaxHint(frm);
      return renderInitialPrices(frm);
    },
    is_sales_item: renderInitialPrices,
    is_purchase_item: renderInitialPrices,
    custom_tax_inclusive_rate: updateItemTaxHint,
    custom_tax_rate: updateItemTaxHint,
    before_save(frm) {
      if (!frm.is_new()) return;
      const draft = frm.tradePriceDrafts?.get(frm.doc) || {};
      const active = frm.tradeActivePriceLists || [];
      frm.doc.trade_initial_prices = Object.fromEntries(
        active.filter(name => draft[name] !== undefined && draft[name] !== "")
          .map(name => [name, draft[name]])
      );
    },
  });

  frappe.ui.form.on("Customer", {
    refresh(frm) {
      frm.set_df_property("default_price_list", "description", "报价和销售开单时默认采用该价目表。");
    },
  });

  const previews = new WeakMap();

  function queueTradePreview(frm) {
    const doc = frm.doc;
    const state = previews.get(frm) || {};
    clearTimeout(state.timer);
    const request = {};
    state.request = request;
    previews.set(frm, state);
    renderTradeRows(frm);

    if (!frm.fields_dict.custom_trade_line_review || !doc.items?.some(row => row.item_code) ||
        (!frm.is_new() && !frm.is_dirty()) || doc.docstatus !== 0) return;

    state.timer = setTimeout(async () => {
      if (frm.doc !== doc || (!frm.is_new() && !frm.is_dirty())) return;
      const draft = {
        ...doc,
        name: frm.is_new() ? null : doc.name,
        items: doc.items.filter(row => row.item_code),
      };
      let result = null;
      try {
        const response = await frappe.call({
          method: "hardware_erp.trade_preview.preview",
          args: {draft},
          silent: true,
        });
        result = response.message;
      } catch {
        // Keep the rest of the native form usable when a draft is incomplete.
      }
      if (frm.doc === doc && state.request === request) {
        renderTradeRows(frm, result);
      }
    }, 300);
  }

  function renderTradeRows(frm, preview) {
    const field = frm.fields_dict.custom_trade_line_review;
    if (!field) return;
    const rows = (frm.doc.items || []).filter(row => row.item_code);
    const saved = !frm.is_new() && !frm.is_dirty();
    const scrollLeft = field.$wrapper.find(".trade-review-scroll").scrollLeft();
    field.$wrapper.empty();
    if (!rows.length) return;

    const taxByItem = new Map();
    const valuationTaxes = new Set((frm.doc.taxes || [])
      .filter(tax => tax.category === "Valuation").map(tax => tax.name));
    for (const detail of frm.doc.item_wise_tax_details || []) {
      if (!valuationTaxes.has(detail.tax_row)) {
        taxByItem.set(detail.item_row, (taxByItem.get(detail.item_row) || 0) + flt(detail.amount));
      }
    }

    const table = $("<table>", {class: "table table-bordered trade-review-table"});
    const header = $("<tr>").appendTo($("<thead>").appendTo(table));
    const headings = [
      "标记", "商品编号", isEn() ? "IMPA Code" : "IMPA码", "商品名称", "英文商品名称", "简称", "规格", "型号", "品牌", "仓库",
      "数量", "计量单位", "单位换算", "折扣率", "折扣额（每单位）", "折后不含税单价",
      "折后不含税金额", "税费率（折算）", "含税单价", "含税金额", "英文订单要求",
    ];
    for (const label of headings) $("<th>", {scope: "col"}).text(label).appendTo(header);
    const body = $("<tbody>").appendTo(table);
    const money = value => value == null ? "" : format_currency(value, frm.doc.currency);
    const percent = value => value == null ? "" : `${value}%`;
    for (const [index, row] of rows.entries()) {
      const live = preview?.rows[index];
      const tr = $("<tr>").appendTo(body);
      // Old documents use the original tax allocation when it is present.
      const tax = taxByItem.has(row.name) || !frm.doc.taxes?.length
        ? (taxByItem.get(row.name) || 0) / (flt(frm.doc.conversion_rate) || 1)
        : null;
      const net = flt(row.net_amount);
      const grossAmount = tax != null ? net + tax : (row.custom_trade_gross_amount || null);
      const grossRate = grossAmount != null && row.qty ? grossAmount / row.qty : null;
      const taxPercent = tax != null && net ? flt(tax * 100 / net, 4) : (row.custom_trade_tax_percent || null);
      const values = [
        row.custom_trade_line_mark, row.item_code, row.custom_impa_code, __(row.item_name || ""), row.custom_trade_name_en, row.custom_trade_short_name,
        row.custom_trade_specification, row.custom_trade_model, row.brand, row.warehouse,
        row.qty, __(row.uom || ""), row.conversion_factor, percent(row.discount_percentage),
        money(row.discount_amount), money(live?.net_rate ?? row.net_rate), money(live?.net_amount ?? row.net_amount),
        saved ? percent(taxPercent) : percent(live?.tax_percent),
        saved ? money(grossRate) : money(live?.gross_rate),
        saved ? money(grossAmount) : money(live?.gross_amount), row[requirement],
      ];
      for (const value of values) $("<td>").text(value ?? "").appendTo(tr);
    }
    $("<h6>").text("商品核对与金额明细").appendTo(field.$wrapper);
    if (!saved) {
      const message = preview
        ? `草稿预览　不含税合计 ${money(preview.net_total)}　税费 ${money(preview.tax_total)}　含税合计 ${money(preview.grand_total)}`
        : preview === null ? "当前草稿无法预览含税金额，可在保存后核对。" : "正在计算草稿含税金额…";
      $("<p>", {class: "text-muted", "aria-live": "polite"}).text(message).appendTo(field.$wrapper);
    }
    $("<div>", {class: "trade-review-scroll", tabindex: 0, "aria-label": "商品核对与金额明细"})
      .append(table).appendTo(field.$wrapper).scrollLeft(scrollLeft || 0);
  }

  for (const doctype of documents) {
    frappe.ui.form.on(doctype, {
      refresh(frm) {
        for (const [name, label] of Object.entries({
          buying_price_list: "采购价目表", selling_price_list: "报价档位", terms: "条款与附加说明",
          discount_amount: "整单折扣金额", additional_discount_percentage: "整单折扣率",
          apply_discount_on: "整单折扣计算基准", remarks: "备注",
        })) {
          if (frm.fields_dict[name]) frm.set_df_property(name, "label", label);
        }
        queueTradePreview(frm);
      },
      ...Object.fromEntries([
        "company", "currency", "conversion_rate", "transaction_date", "posting_date",
        "taxes_and_charges", "tax_category", "shipping_rule", "apply_discount_on",
        "additional_discount_percentage", "discount_amount", "ignore_pricing_rule", "grand_total",
      ].map(name => [name, queueTradePreview])),
    });
    frappe.ui.form.on(`${doctype} Item`, {
      async item_code(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const code = row.item_code;
        const productField = "custom_trade_requirement_en";
        const item = code ? (await frappe.db.get_value("Item", code, [...details, productField])).message : null;
        if (row.item_code !== code || !frm.doc.items?.includes(row)) return;
        for (const name of details) row[name] = item?.[name] ?? null;
        row[requirement] = item?.[productField] ?? null;
        frm.refresh_field("items");
        queueTradePreview(frm);
      },
      ...Object.fromEntries([
        "qty", "uom", "warehouse", "rate", "discount_percentage", "discount_amount",
        "net_amount", "price_list_rate", "item_tax_template", "brand",
        "custom_trade_line_mark", requirement, "items_add", "items_remove",
      ].map(name => [name, queueTradePreview])),
    });
  }

  for (const doctype of ["Purchase Taxes and Charges", "Sales Taxes and Charges"]) {
    frappe.ui.form.on(doctype, Object.fromEntries([
      "rate", "tax_amount", "charge_type", "included_in_print_rate", "account_head",
      "row_id", "category", "add_deduct_tax", "taxes_add", "taxes_remove",
    ].map(name => [name, queueTradePreview])));
  }

  /* Sales Order stock-reservation status panel and Chinese reservation controls (CR-008) */
  const soReserveSeq = new WeakMap();

  function formatSoQty(val) {
    const n = flt(val);
    if (Math.abs(n - Math.round(n)) < 1e-6) return String(Math.round(n));
    return String(flt(n, 4));
  }

  function ensureSoReserveHost(frm) {
    const itemsField = frm.fields_dict.items;
    if (!itemsField || !itemsField.$wrapper) return null;
    let host = itemsField.$wrapper.next(".hw-so-reserve-panel");
    if (!host.length) {
      host = $("<div>", {class: "hw-so-reserve-panel"}).insertAfter(itemsField.$wrapper);
    }
    return host;
  }

  async function renderSalesOrderReservationPanel(frm) {
    const host = ensureSoReserveHost(frm);
    if (!host) return;
    if (frm.doc.docstatus === 2) {
      host.empty();
      return;
    }
    if (frm.is_new()) {
      host.html(`
        <div class="hw-so-reserve-head">
          <span class="hw-so-reserve-title">${esc(T("行级锁仓与可用库存状态", "Line-Level Stock Lock & Availability"))}</span>
        </div>
        <p class="hw-so-reserve-tip">${esc(T("勾选后提交订单将自动锁仓，防止其他订单共用已确定发货的库存。保存订单后可在此实时查看各行账面、已锁仓、已出库未核算与可用数量。", "Checking stock reservation automatically locks stock on submit. Save this order to view real-time actual, locked, unsettled out, and available quantities per line."))}</p>
      `);
      return;
    }

    const docname = frm.doc.name;
    const seq = (soReserveSeq.get(frm) || 0) + 1;
    soReserveSeq.set(frm, seq);

    host.html(`
      <div class="hw-so-reserve-head">
        <span class="hw-so-reserve-title">${esc(T("行级锁仓与可用库存状态", "Line-Level Stock Lock & Availability"))}</span>
        <span class="hw-so-reserve-meta">${esc(T("正在读取实时库存锁仓状态…", "Loading real-time lock status..."))}</span>
      </div>
    `);

    try {
      const resp = await frappe.call({
        method: "hardware_erp.inventory_control.manage_sales_order_reservation",
        args: {sales_order: docname, action: "status"},
        silent: true,
      });
      if (frm.doc.name !== docname || soReserveSeq.get(frm) !== seq) return;
      const data = resp?.message || {};
      const lines = Array.isArray(data.lines) ? data.lines : [];
      frm._hwReserveLines = lines;

      if (!lines.length) {
        host.html(`
          <div class="hw-so-reserve-head">
            <span class="hw-so-reserve-title">${esc(T("行级锁仓与可用库存状态", "Line-Level Stock Lock & Availability"))}</span>
          </div>
          <p class="hw-so-reserve-tip">${esc(T("当前订单暂无需要锁仓的库存商品行。", "No stock item lines require reservation on this order."))}</p>
        `);
        return;
      }

      const totalReserved = lines.reduce((sum, l) => sum + flt(l.reserved_qty), 0);
      const totalOrdered = lines.reduce((sum, l) => sum + flt(l.ordered_qty), 0);
      host.html(`
        <div class="hw-so-reserve-head">
          <span class="hw-so-reserve-title">${esc(T("行级锁仓与可用库存状态", "Line-Level Stock Lock & Availability"))}</span>
          <span class="hw-so-reserve-meta">${esc(T("本单已锁仓合计：", "Total Locked: "))}<b>${esc(formatSoQty(totalReserved))}</b> / ${esc(formatSoQty(totalOrdered))}</span>
        </div>
        <div class="hw-so-reserve-scroll">
          <table class="hw-so-reserve-table">
            <thead>
              <tr>
                <th class="text-center">${esc(T("行号", "Row"))}</th>
                <th>${esc(T("商品编码", "Item Code"))}</th>
                <th>${esc(T("商品名称", "Item Name"))}</th>
                <th>${esc(T("仓库", "Warehouse"))}</th>
                <th class="text-right">${esc(T("订购量", "Ordered"))}</th>
                <th class="text-right">${esc(T("已发量", "Delivered"))}</th>
                <th class="text-right">${esc(T("账面数量", "Actual"))}</th>
                <th class="text-right">${esc(T("本单锁仓", "Locked"))}</th>
                <th class="text-right">${esc(T("他单锁仓", "Other Locked"))}</th>
                <th class="text-right">${esc(T("已出库未核算", "Unsettled Out"))}</th>
                <th class="text-right">${esc(T("销售待发货", "Pending Sales"))}</th>
                <th class="text-right">${esc(T("采购在途", "Pending Purchase"))}</th>
                <th class="text-right">${esc(T("可用数量", "Available"))}</th>
                <th class="text-right">${esc(T("最大可锁量", "Max Lockable"))}</th>
              </tr>
            </thead>
            <tbody>
              ${lines.map(l => {
                const availCls = flt(l.free_available_qty) <= 0 ? "is-danger" : "is-ok";
                const pendingSo = l.pending_so_qty ?? l.unsettled_out_breakdown?.unreserved_so_qty ?? 0;
                const pendingPo = l.pending_po_qty ?? l.unsettled_in_breakdown?.pending_po_qty ?? 0;
                return `
                  <tr>
                    <td class="text-center">${esc(l.idx)}</td>
                    <td>${esc(l.item_code || "")}</td>
                    <td title="${esc(l.item_name || "")}">${esc(l.item_name || "")}</td>
                    <td title="${esc(l.warehouse || "")}">${esc(l.warehouse || "")}</td>
                    <td class="text-right hw-inv-num">${esc(formatSoQty(l.ordered_qty))}</td>
                    <td class="text-right hw-inv-num">${esc(formatSoQty(l.delivered_qty))}</td>
                    <td class="text-right hw-inv-num">${esc(formatSoQty(l.actual_qty))}</td>
                    <td class="text-right hw-inv-num"><span class="hw-so-pill is-lock">${esc(formatSoQty(l.reserved_qty))}</span></td>
                    <td class="text-right hw-inv-num">${esc(formatSoQty(l.other_reserved_qty))}</td>
                    <td class="text-right hw-inv-num">${esc(formatSoQty(l.unsettled_out_qty))}</td>
                    <td class="text-right hw-inv-num">${flt(pendingSo) > 0 ? `<span class="hw-so-pill is-pending-so">${esc(formatSoQty(pendingSo))}</span>` : esc(formatSoQty(pendingSo))}</td>
                    <td class="text-right hw-inv-num">${flt(pendingPo) > 0 ? `<span class="hw-so-pill is-pending-po">${esc(formatSoQty(pendingPo))}</span>` : esc(formatSoQty(pendingPo))}</td>
                    <td class="text-right hw-inv-num"><span class="hw-so-pill ${availCls}">${esc(formatSoQty(l.free_available_qty))}</span></td>
                    <td class="text-right hw-inv-num">${esc(formatSoQty(l.max_reservable_qty))}</td>
                  </tr>
                `;
              }).join("")}
            </tbody>
          </table>
        </div>
      `);
    } catch {
      if (frm.doc.name !== docname || soReserveSeq.get(frm) !== seq) return;
      host.html(`
        <div class="hw-so-reserve-head">
          <span class="hw-so-reserve-title">${esc(T("行级锁仓与可用库存状态", "Line-Level Stock Lock & Availability"))}</span>
          <span class="hw-so-reserve-meta">${esc(T("暂无法读取实时锁仓状态，不影响单据正常操作。", "Real-time reservation status is currently unavailable."))}</span>
        </div>
      `);
    }
  }

  async function openPartialReserveDialog(frm) {
    let lines = frm._hwReserveLines || [];
    try {
      const resp = await frappe.call({
        method: "hardware_erp.inventory_control.manage_sales_order_reservation",
        args: {sales_order: frm.doc.name, action: "status"},
      });
      lines = Array.isArray(resp?.message?.lines) ? resp.message.lines : lines;
      frm._hwReserveLines = lines;
    } catch (err) {
      frappe.msgprint(esc(err?.message || T("读取最新可用库存失败，请稍后重试。", "Failed to load latest available stock.")));
      return;
    }

    const candidates = lines.filter(l => flt(l.ordered_qty) > flt(l.delivered_qty));
    if (!candidates.length) {
      frappe.msgprint(T("当前订单所有商品均已发货完成，无需锁仓。", "All items on this order have been delivered."));
      return;
    }

    const dialog = new frappe.ui.Dialog({
      title: T("部分锁仓（按行指定确定发货数量）", "Partial Stock Reservation"),
      size: "large",
      fields: [{fieldname: "lines_html", fieldtype: "HTML"}],
      primary_action_label: T("确认执行部分锁仓", "Confirm Partial Lock"),
      primary_action: async () => {
        const selectedItems = [];
        let errorMsg = "";
        dialog.$wrapper.find(".hw-so-partial-qty").each((_, input) => {
          const rowName = input.dataset.rowName;
          const maxQty = flt(input.dataset.maxQty);
          const qtyVal = flt(input.value);
          if (qtyVal < 0) {
            errorMsg = T("锁仓数量不能为负数。", "Reservation quantity cannot be negative.");
            return false;
          }
          if (qtyVal > maxQty + 1e-6) {
            errorMsg = `${T("第", "Row")} ${input.dataset.idx} ${T("行输入锁仓数量超过当前最大可锁量", "exceeds maximum reservable quantity")}（${formatSoQty(maxQty)}）。`;
            return false;
          }
          if (qtyVal > 0) {
            selectedItems.push({
              row_name: rowName,
              sales_order_item: rowName,
              item_code: input.dataset.itemCode,
              warehouse: input.dataset.warehouse,
              qty: qtyVal,
              qty_to_reserve: qtyVal,
            });
          }
        });
        if (errorMsg) {
          frappe.msgprint(esc(errorMsg));
          return;
        }
        if (!selectedItems.length) {
          frappe.msgprint(T("请至少为一行填写大于 0 的锁仓数量。", "Please enter a quantity greater than 0 for at least one line."));
          return;
        }
        try {
          dialog.disable_primary_action();
          const resp = await frappe.call({
            method: "hardware_erp.inventory_control.manage_sales_order_reservation",
            args: {
              sales_order: frm.doc.name,
              action: "reserve",
              items: JSON.stringify(selectedItems),
            },
          });
          dialog.hide();
          frappe.show_alert({
            message: esc(resp?.message?.message || T("已完成部分锁仓。", "Partial stock reservation completed.")),
            indicator: "green",
          }, 6);
          await frm.reload_doc();
        } catch (err) {
          dialog.enable_primary_action();
          frappe.msgprint({
            title: T("部分锁仓失败", "Partial Reservation Failed"),
            indicator: "red",
            message: esc(err?.message || T("部分锁仓执行失败，请检查可用库存。", "Failed to reserve stock.")),
          });
        }
      },
    });

    dialog.fields_dict.lines_html.$wrapper.html(`
      <p class="text-muted">${esc(T("请按行填写确定要发货并锁仓的数量，不得超过当前仓库最大可锁量；填 0 表示本行暂不锁仓。", "Enter the confirmed quantity to lock per line without exceeding the maximum reservable quantity. Enter 0 to skip."))}</p>
      <div class="hw-so-reserve-scroll">
        <table class="hw-so-reserve-table">
          <thead>
            <tr>
              <th class="text-center">${esc(T("行号", "Row"))}</th>
              <th>${esc(T("商品名称", "Item Name"))}</th>
              <th>${esc(T("仓库", "Warehouse"))}</th>
              <th class="text-right">${esc(T("未发量", "Pending"))}</th>
              <th class="text-right">${esc(T("已锁仓", "Locked"))}</th>
              <th class="text-right">${esc(T("可用数量", "Available"))}</th>
              <th class="text-right">${esc(T("最大可锁量", "Max Lockable"))}</th>
              <th class="text-right">${esc(T("本次锁仓量", "Qty to Lock"))}</th>
            </tr>
          </thead>
          <tbody>
            ${candidates.map(l => {
              const pending = Math.max(0, flt(l.ordered_qty) - flt(l.delivered_qty));
              const maxLock = Math.max(0, flt(l.max_reservable_qty));
              return `
                <tr>
                  <td class="text-center">${esc(l.idx)}</td>
                  <td>${esc(l.item_name || l.item_code || "")}</td>
                  <td>${esc(l.warehouse || "")}</td>
                  <td class="text-right hw-inv-num">${esc(formatSoQty(pending))}</td>
                  <td class="text-right hw-inv-num">${esc(formatSoQty(l.reserved_qty))}</td>
                  <td class="text-right hw-inv-num">${esc(formatSoQty(l.free_available_qty))}</td>
                  <td class="text-right hw-inv-num"><b>${esc(formatSoQty(maxLock))}</b></td>
                  <td>
                    <input type="number" class="form-control input-sm text-right hw-so-partial-qty"
                      min="0" max="${esc(maxLock)}" step="any"
                      value="${esc(formatSoQty(maxLock))}"
                      data-idx="${esc(l.idx)}"
                      data-row-name="${esc(l.row_name)}"
                      data-item-code="${esc(l.item_code || "")}"
                      data-warehouse="${esc(l.warehouse || "")}"
                      data-max-qty="${esc(maxLock)}" />
                  </td>
                </tr>
              `;
            }).join("")}
          </tbody>
        </table>
      </div>
    `);
    dialog.show();
  }

  frappe.ui.form.on("Sales Order", {
    refresh(frm) {
      if (frm.fields_dict.reserve_stock) {
        frm.set_df_property("reserve_stock", "label", T("提交自动锁仓", "Auto Reserve Stock"));
        frm.set_df_property(
          "reserve_stock",
          "description",
          T("勾选后提交订单将自动锁仓，防止其他订单共用已确定发货的库存。", "When checked, submitting this order automatically reserves stock to prevent other orders from using committed inventory.")
        );
      }
      const grid = frm.fields_dict.items?.grid;
      if (grid && grid.docfields?.some(df => df.fieldname === "reserve_stock")) {
        grid.update_docfield_property("reserve_stock", "label", T("确定发货锁仓", "Reserve Stock"));
      }
      renderSalesOrderReservationPanel(frm);

      if (frm.doc.docstatus === 1 && !["Completed", "Closed", "Cancelled"].includes(frm.doc.status)) {
        const group = T("库存锁仓", "Stock Reservation");
        frm.add_custom_button(T("锁仓（预留库存）", "Reserve Stock"), () => {
          frappe.confirm(
            T("确定按当前可用库存为本销售订单执行锁仓吗？", "Reserve available stock for this sales order?"),
            async () => {
              try {
                const resp = await frappe.call({
                  method: "hardware_erp.inventory_control.manage_sales_order_reservation",
                  args: {sales_order: frm.doc.name, action: "reserve"},
                });
                frappe.show_alert({
                  message: esc(resp?.message?.message || T("已完成销售订单锁仓。", "Sales order stock reserved.")),
                  indicator: "green",
                }, 6);
                await frm.reload_doc();
              } catch (err) {
                frappe.msgprint({
                  title: T("锁仓失败", "Reservation Failed"),
                  indicator: "red",
                  message: esc(err?.message || T("库存不足或权限受限，无法完成锁仓。", "Insufficient stock or permission denied.")),
                });
              }
            }
          );
        }, group);

        frm.add_custom_button(T("部分锁仓", "Partial Reserve"), () => openPartialReserveDialog(frm), group);

        frm.add_custom_button(T("取消锁仓", "Cancel Reservation"), () => {
          frappe.confirm(
            T("确定取消本销售订单的全部未发货锁仓记录吗？释放后库存将重新可供其他订单使用。", "Cancel all active stock reservations on this sales order? Released stock will be available to other orders."),
            async () => {
              try {
                const resp = await frappe.call({
                  method: "hardware_erp.inventory_control.manage_sales_order_reservation",
                  args: {sales_order: frm.doc.name, action: "cancel"},
                });
                frappe.show_alert({
                  message: esc(resp?.message?.message || T("已取消本订单锁仓。", "Reservations cancelled.")),
                  indicator: "green",
                }, 6);
                await frm.reload_doc();
              } catch (err) {
                frappe.msgprint({
                  title: T("取消锁仓失败", "Cancel Failed"),
                  indicator: "red",
                  message: esc(err?.message || T("无法取消锁仓，请检查权限。", "Failed to cancel reservation.")),
                });
              }
            }
          );
        }, group);
      }
    },
    reserve_stock(frm) {
      renderSalesOrderReservationPanel(frm);
    },
  });
});
