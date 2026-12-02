/* Declarative panel registry for expansion dashboards (Batch 4+).
 * Subsequent batches (5, 6, 8) register new domain panels via config without
 * rewriting the dashboard shell, shared filter bar, chart wrapper, or drill drawer.
 */
(function (root) {
  "use strict";

  const panels = [];

  function validatePanelConfig(config) {
    if (!config || typeof config !== "object") throw new Error("Panel config must be an object");
    if (!config.id || typeof config.id !== "string") throw new Error("Panel config requires string id");
    if (!config.domain || typeof config.domain !== "string") throw new Error("Panel config requires string domain");
    if (!Array.isArray(config.widgets)) throw new Error("Panel config requires widgets array");
  }

  function registerPanel(config) {
    validatePanelConfig(config);
    const normalized = Object.assign({
      order: panels.length * 10,
      filters: ["dateRange", "company", "warehouse", "item"],
      requiredDomains: [config.domain],
      titleKey: "panel." + config.id + ".title",
      descKey: "panel." + config.id + ".desc"
    }, config);
    const existingIdx = panels.findIndex(p => p.id === normalized.id);
    if (existingIdx >= 0) {
      panels[existingIdx] = normalized;
    } else {
      panels.push(normalized);
    }
    panels.sort((a, b) => (a.order || 0) - (b.order || 0));
    return normalized;
  }

  function unregisterPanel(id) {
    const idx = panels.findIndex(p => p.id === id);
    if (idx >= 0) panels.splice(idx, 1);
  }

  function listPanels() {
    return panels.slice();
  }

  function isPanelEnabled(panel, context) {
    if (!panel || !panel.featureFlag) return true;
    if (!context) return false;
    if (context[panel.featureFlag]) return true;
    return context.initial_panel === panel.id;
  }

  function isPanelAuthorized(panel, context) {
    if (!context) return false;
    if (!isPanelEnabled(panel, context)) return false;
    const allowedDomains = Array.isArray(context.allowed_domains) ? context.allowed_domains : [];
    const required = Array.isArray(panel.requiredDomains) && panel.requiredDomains.length
      ? panel.requiredDomains
      : [panel.domain];
    return required.some(domain => allowedDomains.includes(domain));
  }

  function getVisiblePanels(context) {
    const visible = [];
    const hidden = [];
    for (const panel of panels) {
      if (!isPanelEnabled(panel, context)) continue;
      if (isPanelAuthorized(panel, context)) {
        visible.push(panel);
      } else {
        hidden.push(panel);
      }
    }
    return { visible, hidden };
  }

  // Batch 4 default panel 1: Executive / Management Home
  registerPanel({
    id: "management_home",
    domain: "management",
    order: 10,
    requiredDomains: ["management"],
    titleKey: "panel.management_home.title",
    descKey: "panel.management_home.desc",
    filters: ["dateRange", "company", "warehouse", "item"],
    widgets: [
      {
        id: "kpi-sales-drafts",
        type: "kpi",
        metric: "management.sales_drafts",
        labelKey: "metric.management.sales_drafts",
        hintKey: "metric.management.sales_drafts.hint",
        unitFallback: "unit.count",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "kpi-sales-orders",
        type: "kpi",
        metric: "management.sales_orders",
        labelKey: "metric.management.sales_orders",
        hintKey: "metric.management.sales_orders.hint",
        unitFallback: "unit.count",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "kpi-delivered",
        type: "kpi",
        metric: "management.delivered",
        labelKey: "metric.management.delivered",
        hintKey: "metric.management.delivered.hint",
        unitKey: "uom",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "kpi-exceptions",
        type: "kpi",
        metric: "management.exceptions",
        labelKey: "metric.management.exceptions",
        hintKey: "metric.management.exceptions.hint",
        countRows: true,
        unitFallback: "unit.rows",
        allowedDimensions: ["company", "warehouse"]
      },
      {
        id: "chart-orders-delivery",
        type: "dual_trend",
        titleKey: "widget.dual_trend.title",
        descKey: "widget.dual_trend.desc",
        series: [
          {
            metric: "management.sales_orders",
            labelKey: "series.orders",
            chartType: "bar",
            color: "#2765d7",
            unitFallback: "unit.count",
            allowedDimensions: ["company", "warehouse", "customer", "item"]
          },
          {
            metric: "management.delivered",
            labelKey: "series.delivered",
            chartType: "line",
            color: "#0f766e",
            allowedDimensions: ["company", "warehouse", "customer", "item"]
          }
        ]
      },
      {
        id: "table-exceptions",
        type: "table",
        metric: "management.exceptions",
        titleKey: "widget.exceptions_table.title",
        descKey: "widget.exceptions_table.desc",
        columns: ["id", "reason"],
        allowedDimensions: ["company", "warehouse"]
      }
    ]
  });

  // Batch 4 default panel 2: Native Stock Movements Overview
  registerPanel({
    id: "warehouse_native_home",
    domain: "warehouse",
    order: 20,
    requiredDomains: ["warehouse"],
    titleKey: "panel.warehouse_native_home.title",
    descKey: "panel.warehouse_native_home.desc",
    filters: ["dateRange", "company", "warehouse", "item"],
    widgets: [
      {
        id: "kpi-stock-movements",
        type: "kpi",
        metric: "warehouse.movements",
        labelKey: "metric.warehouse.movements",
        hintKey: "metric.warehouse.movements.hint",
        countRows: true,
        unitFallback: "unit.rows",
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "chart-stock-movements",
        type: "dual_trend",
        titleKey: "widget.movements_trend.title",
        descKey: "widget.movements_trend.desc",
        series: [
          {
            metric: "warehouse.movements",
            labelKey: "series.movements",
            chartType: "bar",
            color: "#0f766e",
            deriveFromRows: true,
            allowedDimensions: ["company", "warehouse", "item"]
          }
        ]
      },
      {
        id: "table-stock-movements",
        type: "table",
        metric: "warehouse.movements",
        titleKey: "widget.movements_table.title",
        descKey: "widget.movements_table.desc",
        columns: ["id", "business_date", "warehouse", "item", "qty", "uom", "voucher_type", "voucher_no"],
        voucherLink: true,
        allowedDimensions: ["company", "warehouse", "item"]
      }
    ]
  });

  // Batch 5 panel 3: Sales Analytics (order-to-delivery funnel, rankings, returns, open/partial orders, collections)
  registerPanel({
    id: "sales_analytics",
    domain: "sales",
    order: 30,
    requiredDomains: ["sales"],
    titleKey: "panel.sales_analytics.title",
    descKey: "panel.sales_analytics.desc",
    routePath: "/expansion-sales",
    filters: ["dateRange", "company", "warehouse", "customer", "item"],
    widgets: [
      {
        id: "kpi-sales-funnel-orders",
        type: "kpi",
        metric: "sales.funnel_orders",
        labelKey: "metric.sales.funnel_orders",
        hintKey: "metric.sales.funnel_orders.hint",
        unitFallback: "unit.count",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "kpi-sales-cancelled",
        type: "kpi",
        metric: "sales.cancelled",
        labelKey: "metric.sales.cancelled",
        hintKey: "metric.sales.cancelled.hint",
        unitFallback: "unit.count",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "kpi-sales-returns",
        type: "kpi",
        metric: "sales.returns",
        labelKey: "metric.sales.returns",
        hintKey: "metric.sales.returns.hint",
        unitKey: "uom",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "kpi-sales-open",
        type: "kpi",
        metric: "sales.open_quantity",
        labelKey: "metric.sales.open_quantity",
        hintKey: "metric.sales.open_quantity.hint",
        unitKey: "uom",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "kpi-sales-collections",
        type: "kpi",
        metric: "sales.collections",
        labelKey: "metric.sales.collections",
        hintKey: "metric.sales.collections.hint",
        unitKey: "currency",
        allowedDimensions: ["company", "customer"]
      },
      {
        id: "chart-sales-funnel",
        type: "funnel",
        titleKey: "widget.sales_funnel.title",
        descKey: "widget.sales_funnel.desc",
        stages: [
          {
            metric: "sales.funnel_orders",
            labelKey: "funnel.stage.orders",
            color: "#2765d7",
            unitFallback: "unit.count",
            allowedDimensions: ["company", "warehouse", "customer", "item"]
          },
          {
            metric: "sales.funnel_any_delivery",
            labelKey: "funnel.stage.any_delivery",
            color: "#0f766e",
            unitFallback: "unit.count",
            allowedDimensions: ["company", "warehouse", "customer", "item"]
          },
          {
            metric: "sales.funnel_full_delivery",
            labelKey: "funnel.stage.full_delivery",
            color: "#15803d",
            unitFallback: "unit.count",
            allowedDimensions: ["company", "warehouse", "customer", "item"]
          }
        ]
      },
      {
        id: "chart-sales-by-customer",
        type: "category_bar",
        metric: "sales.by_customer",
        titleKey: "widget.sales_by_customer.title",
        descKey: "widget.sales_by_customer.desc",
        categoryKey: "customer",
        unitKey: "currency",
        layout: "horizontal",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "chart-sales-by-item",
        type: "category_bar",
        metric: "sales.by_item",
        titleKey: "widget.sales_by_item.title",
        descKey: "widget.sales_by_item.desc",
        categoryKey: "item",
        unitKey: "uom",
        layout: "horizontal",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "chart-sales-open-breakdown",
        type: "category_bar",
        metric: "sales.open_quantity",
        titleKey: "widget.sales_open_breakdown.title",
        descKey: "widget.sales_open_breakdown.desc",
        categoryKey: "order_fulfillment",
        unitKey: "uom",
        categoryOrder: ["partial", "pending"],
        labelPrefix: "fulfillment.",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "chart-sales-returns",
        type: "dual_trend",
        titleKey: "widget.sales_returns.title",
        descKey: "widget.sales_returns.desc",
        series: [
          {
            metric: "sales.returns",
            labelKey: "series.sales_returns",
            chartType: "bar",
            color: "#d97706",
            allowedDimensions: ["company", "warehouse", "customer", "item"]
          }
        ]
      },
      {
        id: "table-sales-open-orders",
        type: "table",
        metric: "sales.open_quantity",
        autoDrillRows: true,
        titleKey: "widget.sales_open_table.title",
        descKey: "widget.sales_open_table.desc",
        columns: ["id", "order_id", "business_date", "customer", "item", "order_fulfillment", "qty", "fulfilled", "remaining", "uom"],
        sourceDocLink: true,
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      }
    ]
  });

  // Batch 5 panel 4: Purchase Fulfillment (pending due buckets, on-time rate, supplier lead time, returns, overdue exceptions)
  registerPanel({
    id: "purchase_analytics",
    domain: "purchase",
    order: 40,
    requiredDomains: ["purchase"],
    titleKey: "panel.purchase_analytics.title",
    descKey: "panel.purchase_analytics.desc",
    routePath: "/expansion-purchase",
    filters: ["dateRange", "company", "warehouse", "supplier", "item"],
    widgets: [
      {
        id: "kpi-purchase-pending",
        type: "kpi",
        metric: "purchase.pending",
        labelKey: "metric.purchase.pending",
        hintKey: "metric.purchase.pending.hint",
        unitKey: "uom",
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      },
      {
        id: "kpi-purchase-on-time",
        type: "kpi",
        metric: "purchase.on_time",
        labelKey: "metric.purchase.on_time",
        hintKey: "metric.purchase.on_time.hint",
        kpiMode: "per_group",
        dimensionKey: "due_date",
        unitFallback: "unit.ratio",
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      },
      {
        id: "kpi-purchase-lead-time",
        type: "kpi",
        metric: "purchase.lead_time",
        labelKey: "metric.purchase.lead_time",
        hintKey: "metric.purchase.lead_time.hint",
        kpiMode: "per_group",
        dimensionKey: "supplier",
        unitFallback: "unit.days",
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      },
      {
        id: "kpi-purchase-returns",
        type: "kpi",
        metric: "purchase.returns",
        labelKey: "metric.purchase.returns",
        hintKey: "metric.purchase.returns.hint",
        unitKey: "uom",
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      },
      {
        id: "kpi-purchase-exceptions",
        type: "kpi",
        metric: "purchase.exceptions",
        labelKey: "metric.purchase.exceptions",
        hintKey: "metric.purchase.exceptions.hint",
        countRows: true,
        unitFallback: "unit.rows",
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      },
      {
        id: "chart-purchase-pending",
        type: "category_bar",
        metric: "purchase.pending",
        titleKey: "widget.purchase_pending.title",
        descKey: "widget.purchase_pending.desc",
        categoryKey: "due_bucket",
        unitKey: "uom",
        categoryOrder: ["overdue", "today", "future", "unknown"],
        labelPrefix: "due_bucket.",
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      },
      {
        id: "chart-purchase-on-time",
        type: "dual_trend",
        titleKey: "widget.purchase_on_time.title",
        descKey: "widget.purchase_on_time.desc",
        series: [
          {
            metric: "purchase.on_time",
            labelKey: "series.purchase_on_time",
            chartType: "line",
            color: "#2765d7",
            unitFallback: "unit.ratio",
            allowedDimensions: ["company", "warehouse", "supplier", "item"]
          }
        ]
      },
      {
        id: "chart-purchase-lead-time",
        type: "category_bar",
        metric: "purchase.lead_time",
        titleKey: "widget.purchase_lead_time.title",
        descKey: "widget.purchase_lead_time.desc",
        categoryKey: "supplier",
        unitFallback: "unit.days",
        layout: "horizontal",
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      },
      {
        id: "chart-purchase-returns",
        type: "dual_trend",
        titleKey: "widget.purchase_returns.title",
        descKey: "widget.purchase_returns.desc",
        series: [
          {
            metric: "purchase.returns",
            labelKey: "series.purchase_returns",
            chartType: "bar",
            color: "#d97706",
            allowedDimensions: ["company", "warehouse", "supplier", "item"]
          }
        ]
      },
      {
        id: "table-purchase-exceptions",
        type: "table",
        metric: "purchase.exceptions",
        titleKey: "widget.purchase_exceptions.title",
        descKey: "widget.purchase_exceptions.desc",
        columns: ["id", "order_id", "business_date", "supplier", "item", "due_bucket", "due_date", "qty", "fulfilled", "remaining", "uom"],
        sourceDocLink: true,
        allowedDimensions: ["company", "warehouse", "supplier", "item"]
      }
    ]
  });

  // Batch 6 panel 5: Inventory Dashboard (multi-warehouse stock, authorized cost fields, low-stock heatmap, aging, movements)
  registerPanel({
    id: "inventory_analytics",
    domain: "warehouse",
    order: 50,
    requiredDomains: ["warehouse"],
    titleKey: "panel.inventory_analytics.title",
    descKey: "panel.inventory_analytics.desc",
    routePath: "/expansion-inventory",
    filters: ["dateRange", "company", "warehouse", "item"],
    widgets: [
      {
        id: "kpi-warehouse-on-hand",
        type: "kpi",
        metric: "warehouse.on_hand",
        labelKey: "metric.warehouse.on_hand",
        hintKey: "metric.warehouse.on_hand.hint",
        unitKey: "uom",
        nativeComparison: "Stock Balance",
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "kpi-warehouse-inbound",
        type: "kpi",
        metric: "warehouse.inbound",
        labelKey: "metric.warehouse.inbound",
        hintKey: "metric.warehouse.inbound.hint",
        unitKey: "uom",
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "kpi-warehouse-committed",
        type: "kpi",
        metric: "warehouse.committed",
        labelKey: "metric.warehouse.committed",
        hintKey: "metric.warehouse.committed.hint",
        unitKey: "uom",
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "kpi-warehouse-low-stock",
        type: "kpi",
        metric: "warehouse.low_stock",
        labelKey: "metric.warehouse.low_stock",
        hintKey: "metric.warehouse.low_stock.hint",
        countRows: true,
        unitFallback: "unit.rows",
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "kpi-inventory-movements",
        type: "kpi",
        metric: "warehouse.movements",
        labelKey: "metric.warehouse.movements",
        hintKey: "metric.warehouse.movements.hint",
        countRows: true,
        unitFallback: "unit.rows",
        nativeComparison: "Stock Ledger",
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "chart-warehouse-compare",
        type: "multi_category",
        titleKey: "widget.warehouse_compare.title",
        descKey: "widget.warehouse_compare.desc",
        categoryKey: "warehouse",
        unitKey: "uom",
        nativeComparison: "Stock Balance",
        series: [
          {
            metric: "warehouse.on_hand",
            labelKey: "series.on_hand",
            color: "#2765d7",
            allowedDimensions: ["company", "warehouse", "item"]
          },
          {
            metric: "warehouse.inbound",
            labelKey: "series.inbound",
            color: "#0f766e",
            allowedDimensions: ["company", "warehouse", "item"]
          },
          {
            metric: "warehouse.committed",
            labelKey: "series.committed",
            color: "#d97706",
            allowedDimensions: ["company", "warehouse", "item"]
          }
        ]
      },
      {
        id: "table-warehouse-stock-cost",
        type: "table",
        metric: "warehouse.on_hand",
        autoDrillRows: true,
        titleKey: "widget.warehouse_cost_table.title",
        descKey: "widget.warehouse_cost_table.desc",
        noticeKey: "meta.cost_authorized_note",
        nativeComparison: "Stock Balance",
        columns: ["id", "warehouse", "item", "uom", "on_hand", "inbound", "committed", "valuation_rate", "stock_value", "currency"],
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "heatmap-warehouse-low-stock",
        type: "stock_heatmap",
        metric: "warehouse.low_stock",
        titleKey: "widget.warehouse_low_stock.title",
        descKey: "widget.warehouse_low_stock.desc",
        nativeComparison: "Stock Balance",
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "table-warehouse-age",
        type: "table",
        metric: "warehouse.age",
        titleKey: "widget.warehouse_age.title",
        descKey: "widget.warehouse_age.desc",
        noticeKey: "meta.age_policy_note",
        columns: ["id", "warehouse", "item", "on_hand", "uom", "age_bucket", "stale", "age_reason"],
        allowedDimensions: ["company", "warehouse", "item"]
      },
      {
        id: "chart-inventory-movements",
        type: "dual_trend",
        titleKey: "widget.movements_trend.title",
        descKey: "widget.movements_trend.desc",
        nativeComparison: "Stock Ledger",
        series: [
          {
            metric: "warehouse.movements",
            labelKey: "series.movements",
            chartType: "bar",
            color: "#0f766e",
            deriveFromRows: true,
            allowedDimensions: ["company", "warehouse", "item"]
          }
        ]
      },
      {
        id: "table-inventory-movements",
        type: "table",
        metric: "warehouse.movements",
        titleKey: "widget.movements_table.title",
        descKey: "widget.movements_table.desc",
        columns: ["id", "business_date", "warehouse", "item", "qty", "uom", "voucher_type", "voucher_no"],
        voucherLink: true,
        sourceDocLink: true,
        nativeComparison: "Stock Ledger",
        allowedDimensions: ["company", "warehouse", "item"]
      }
    ]
  });

  // Batch 6 panel 6: Finance & Reconciliation Dashboard (AR/AP aging, due calendar, discrepancies, Q6 pending confirmations)
  registerPanel({
    id: "finance_analytics",
    domain: "finance",
    order: 60,
    requiredDomains: ["finance"],
    titleKey: "panel.finance_analytics.title",
    descKey: "panel.finance_analytics.desc",
    scopeNoticeKey: "meta.finance_scope_note",
    routePath: "/expansion-finance",
    filters: ["dateRange", "company", "customer", "supplier", "channel"],
    widgets: [
      {
        id: "kpi-finance-ar-age",
        type: "kpi",
        metric: "finance.ar_age",
        labelKey: "metric.finance.ar_age",
        hintKey: "metric.finance.ar_age.hint",
        unitKey: "currency",
        nativeComparison: "Accounts Receivable",
        allowedDimensions: ["company", "customer"]
      },
      {
        id: "kpi-finance-ar-due",
        type: "kpi",
        metric: "finance.ar_due",
        labelKey: "metric.finance.ar_due",
        hintKey: "metric.finance.ar_due.hint",
        unitKey: "currency",
        nativeComparison: "Accounts Receivable",
        allowedDimensions: ["company", "customer"]
      },
      {
        id: "kpi-finance-ap-age",
        type: "kpi",
        metric: "finance.ap_age",
        labelKey: "metric.finance.ap_age",
        hintKey: "metric.finance.ap_age.hint",
        unitKey: "currency",
        nativeComparison: "Accounts Payable",
        allowedDimensions: ["company", "supplier"]
      },
      {
        id: "kpi-finance-ap-due",
        type: "kpi",
        metric: "finance.ap_due",
        labelKey: "metric.finance.ap_due",
        hintKey: "metric.finance.ap_due.hint",
        unitKey: "currency",
        nativeComparison: "Accounts Payable",
        allowedDimensions: ["company", "supplier"]
      },
      {
        id: "kpi-finance-discrepancies",
        type: "kpi",
        metric: "finance.discrepancies",
        labelKey: "metric.finance.discrepancies",
        hintKey: "metric.finance.discrepancies.hint",
        countRows: true,
        unitFallback: "unit.rows",
        nativeComparison: "Accounts Receivable / Accounts Payable / General Ledger",
        allowedDimensions: ["company", "channel", "customer"]
      },
      {
        id: "chart-finance-ageing",
        type: "multi_category",
        stacked: true,
        titleKey: "widget.finance_ageing.title",
        descKey: "widget.finance_ageing.desc",
        categoryKey: "age_bucket",
        unitKey: "currency",
        categoryOrder: ["current", "1-30", "31-60", "61-90", "91-120", "120+"],
        labelPrefix: "age_bucket.",
        nativeComparison: "Accounts Receivable / Accounts Payable",
        series: [
          {
            metric: "finance.ar_age",
            labelKey: "series.ar_age",
            color: "#2765d7",
            allowedDimensions: ["company", "customer"]
          },
          {
            metric: "finance.ap_age",
            labelKey: "series.ap_age",
            color: "#d97706",
            allowedDimensions: ["company", "supplier"]
          }
        ]
      },
      {
        id: "calendar-finance-due",
        type: "due_calendar",
        titleKey: "widget.finance_due_calendar.title",
        descKey: "widget.finance_due_calendar.desc",
        nativeComparison: "Accounts Receivable / Accounts Payable",
        series: [
          {
            metric: "finance.ar_due",
            labelKey: "series.ar_due",
            color: "#2765d7",
            allowedDimensions: ["company", "customer"]
          },
          {
            metric: "finance.ap_due",
            labelKey: "series.ap_due",
            color: "#d97706",
            allowedDimensions: ["company", "supplier"]
          }
        ]
      },
      {
        id: "table-finance-discrepancies",
        type: "table",
        metric: "finance.discrepancies",
        titleKey: "widget.finance_discrepancies.title",
        descKey: "widget.finance_discrepancies.desc",
        nativeComparison: "Accounts Receivable / Accounts Payable / General Ledger",
        columns: ["id", "business_date", "channel", "customer", "currency", "difference", "reconciliation_state"],
        allowedDimensions: ["company", "channel", "customer"]
      },
      {
        id: "grid-finance-q6",
        type: "q6_pending_grid",
        titleKey: "widget.finance_q6.title",
        descKey: "widget.finance_q6.desc",
        items: [
          {
            metric: "finance.gross_margin",
            labelKey: "metric.finance.gross_margin",
            hintKey: "metric.finance.gross_margin.hint",
            q6Blocked: true,
            allowedDimensions: ["company"]
          },
          {
            metric: "finance.freight_cost",
            labelKey: "metric.finance.freight_cost",
            hintKey: "metric.finance.freight_cost.hint",
            q6Blocked: true,
            allowedDimensions: ["company"]
          },
          {
            metric: "finance.budget",
            labelKey: "metric.finance.budget",
            hintKey: "metric.finance.budget.hint",
            q6Blocked: true,
            allowedDimensions: ["company"]
          },
          {
            metric: "finance.tax",
            labelKey: "metric.finance.tax",
            hintKey: "metric.finance.tax.hint",
            q6Blocked: true,
            allowedDimensions: ["company"]
          }
        ]
      }
    ]
  });

  // Batch 8 panel 7: Realtime Workbench & Exception Todos
  registerPanel({
    id: "realtime_workbench",
    domain: "realtime",
    order: 70,
    featureFlag: "realtime_enabled",
    requiredDomains: ["management", "sales", "purchase", "warehouse", "commerce"],
    titleKey: "panel.realtime_workbench.title",
    descKey: "panel.realtime_workbench.desc",
    routePath: "/expansion-realtime",
    realtime: true,
    realtimeStreams: [
      {
        metric: "management.sales_drafts",
        source: "sales_order",
        domains: ["management"],
        scopeDims: ["company", "warehouse", "customer"]
      },
      {
        metric: "sales.open_quantity",
        source: "sales_order",
        domains: ["sales"],
        scopeDims: ["company", "warehouse", "customer"]
      },
      {
        metric: "warehouse.movements",
        source: "stock_ledger",
        domains: ["warehouse", "management"],
        scopeDims: ["company", "warehouse"]
      }
    ],
    filters: ["dateRange", "company", "warehouse", "customer", "supplier", "channel", "item"],
    widgets: [
      {
        id: "rt-summary-grid",
        type: "realtime_summary_grid",
        metrics: [
          { metric: "management.sales_drafts", domain: "management", category: "pending_approval", allowedDimensions: ["company", "warehouse", "customer", "item"] },
          { metric: "commerce.pending_acceptance", domain: "commerce", category: "pending_approval", allowedDimensions: ["company", "channel", "customer", "warehouse"] },
          { metric: "sales.open_quantity", domain: "sales", category: "pending_delivery", allowedDimensions: ["company", "warehouse", "customer", "item"] },
          { metric: "purchase.pending", domain: "purchase", category: "pending_delivery", allowedDimensions: ["company", "warehouse", "supplier", "item"] },
          { metric: "purchase.exceptions", domain: "purchase", category: "pending_delivery", allowedDimensions: ["company", "warehouse", "supplier", "item"] },
          { metric: "commerce.pending_dispatch", domain: "commerce", category: "pending_delivery", allowedDimensions: ["company", "channel", "customer", "warehouse"] },
          { metric: "warehouse.low_stock", domain: "warehouse", category: "low_stock", allowedDimensions: ["company", "warehouse", "item"] },
          { metric: "warehouse.movements", domain: "warehouse", category: "low_stock", allowedDimensions: ["company", "warehouse", "item"] },
          { metric: "commerce.sync_failures", domain: "commerce", category: "sync_failure", allowedDimensions: ["company", "channel"] },
          { metric: "commerce.sync_backlog", domain: "commerce", category: "sync_failure", allowedDimensions: ["company", "channel"] },
          { metric: "commerce.alerts", domain: "commerce", category: "sync_failure", allowedDimensions: ["company", "channel"] },
          { metric: "management.exceptions", domain: "management", category: "sync_failure", allowedDimensions: ["company", "warehouse"] }
        ]
      },
      {
        id: "rt-todo-list",
        type: "realtime_todo_list",
        titleKey: "widget.rt_todo_list.title",
        descKey: "widget.rt_todo_list.desc"
      },
      {
        id: "chart-rt-movements",
        type: "dual_trend",
        visibleForDomains: ["warehouse", "management"],
        titleKey: "widget.rt_movements_trend.title",
        descKey: "widget.rt_movements_trend.desc",
        nativeComparison: "Stock Ledger",
        series: [
          {
            metric: "warehouse.movements",
            labelKey: "series.movements",
            chartType: "bar",
            color: "#0f766e",
            deriveFromRows: true,
            allowedDimensions: ["company", "warehouse", "item"]
          }
        ]
      },
      {
        id: "chart-rt-open-delivery",
        type: "category_bar",
        visibleForDomains: ["sales", "management"],
        metric: "sales.open_quantity",
        titleKey: "widget.sales_open_breakdown.title",
        descKey: "widget.sales_open_breakdown.desc",
        categoryKey: "order_fulfillment",
        unitKey: "uom",
        categoryOrder: ["partial", "pending"],
        labelPrefix: "fulfillment.",
        allowedDimensions: ["company", "warehouse", "customer", "item"]
      },
      {
        id: "chart-rt-sync-failures",
        type: "dual_trend",
        visibleForDomains: ["commerce"],
        titleKey: "widget.rt_sync_failures_trend.title",
        descKey: "widget.rt_sync_failures_trend.desc",
        series: [
          {
            metric: "commerce.sync_failures",
            labelKey: "series.sync_failures",
            chartType: "bar",
            color: "#dc2626",
            unitFallback: "unit.count",
            allowedDimensions: ["company", "channel"]
          }
        ]
      },
      {
        id: "table-rt-movements",
        type: "table",
        visibleForDomains: ["warehouse", "management"],
        metric: "warehouse.movements",
        titleKey: "widget.rt_movements_table.title",
        descKey: "widget.rt_movements_table.desc",
        columns: ["id", "business_date", "warehouse", "item", "qty", "uom", "voucher_type", "voucher_no"],
        voucherLink: true,
        sourceDocLink: true,
        nativeComparison: "Stock Ledger",
        allowedDimensions: ["company", "warehouse", "item"]
      }
    ]
  });

  const api = {
    registerPanel,
    unregisterPanel,
    listPanels,
    isPanelEnabled,
    isPanelAuthorized,
    getVisiblePanels
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_panels = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
