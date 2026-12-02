/* Accessible chart component powered by locally vendored frappe-charts@2.0.0-rc27.
 * Separates units/currencies strictly and provides an equivalent accessible HTML data table.
 */
(function (root) {
  "use strict";

  const reports = root.hardware_expansion_reports || (typeof require === "function" ? require("./report_client.js") : {});
  const i18n = root.hardware_expansion_i18n || (typeof require === "function" ? require("./i18n.js") : {});

  function getFrappeChartCtor() {
    if (root["frappe-charts"] && typeof root["frappe-charts"].Chart === "function") {
      return root["frappe-charts"].Chart;
    }
    if (root.frappe && typeof root.frappe.Chart === "function") {
      return root.frappe.Chart;
    }
    return null;
  }

  function hardenFrappeChart(instance) {
    if (!instance) return instance;
    if (typeof instance.makeChartArea === "function") {
      const origMakeChartArea = instance.makeChartArea.bind(instance);
      instance.makeChartArea = function () {
        if (this.svg && this.container && this.svg.parentNode !== this.container) {
          this.container.replaceChildren();
          this.svg = null;
        }
        return origMakeChartArea();
      };
    }
    return instance;
  }

  function safeDestroyFrappeChart(instance) {
    if (!instance) return;
    try {
      if (typeof instance.destroy === "function") instance.destroy();
    } catch (_) { /* ignore */ }
    instance.update = function () {};
    instance.draw = function () {};
  }

  /**
   * Transform one or more server report responses into unit-safe chart datasets
   * and exact-decimal equivalent table rows.
   * Never merges different units or currencies into a single dataset.
   */
  function buildSeriesModel(seriesSpecs, lang) {
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const dateSet = new Set();
    const seriesList = [];
    const tableRows = [];

    for (const spec of seriesSpecs) {
      const res = spec.result;
      if (!res || (res.status !== "ok" && res.status !== "delayed")) continue;

      // Case 1: grouped summary array [{ dimensions: { business_date, uom? }, value: "..." }]
      if (Array.isArray(res.value)) {
        const byUnit = new Map();
        for (const item of res.value) {
          const dims = item.dimensions || {};
          const date = dims.business_date || dims.due_date || "";
          if (!date) continue;
          const unit = dims.uom || dims.currency || (spec.unitFallback ? t(spec.unitFallback) : "");
          dateSet.add(date);
          if (!byUnit.has(unit)) byUnit.set(unit, new Map());
          byUnit.get(unit).set(date, String(item.value));
        }
        for (const [unit, dateMap] of byUnit.entries()) {
          const baseLabel = t(spec.labelKey, spec.metric);
          const seriesName = unit ? (baseLabel + " (" + unit + ")") : baseLabel;
          seriesList.push({
            metric: spec.metric,
            name: seriesName,
            unit: unit,
            chartType: spec.chartType || "line",
            color: spec.color || "#2765d7",
            snapshot: res.snapshot,
            dateMap
          });
        }
      } else if (Array.isArray(res.rows) && spec.deriveFromRows) {
        // Case 2: row-based metric (e.g. warehouse.movements) grouped by business_date + uom
        const byUnitDate = new Map();
        for (const row of res.rows) {
          const date = row.business_date || "";
          if (!date) continue;
          const unit = row.uom || "";
          dateSet.add(date);
          if (!byUnitDate.has(unit)) byUnitDate.set(unit, new Map());
          const dMap = byUnitDate.get(unit);
          if (!dMap.has(date)) dMap.set(date, []);
          dMap.get(date).push(row.qty);
        }
        for (const [unit, dMap] of byUnitDate.entries()) {
          const sumMap = new Map();
          for (const [date, qtys] of dMap.entries()) {
            sumMap.set(date, reports.addExactDecimals(qtys));
          }
          const baseLabel = t(spec.labelKey, spec.metric);
          const seriesName = unit ? (baseLabel + " (" + unit + ")") : baseLabel;
          seriesList.push({
            metric: spec.metric,
            name: seriesName,
            unit: unit,
            chartType: spec.chartType || "bar",
            color: spec.color || "#0f766e",
            snapshot: res.snapshot,
            dateMap: sumMap
          });
        }
      }
    }

    const labels = Array.from(dateSet).sort();
    const datasets = seriesList.map(series => {
      const exactValues = labels.map(date => (series.dateMap.has(date) ? series.dateMap.get(date) : "0"));
      labels.forEach((date, idx) => {
        if (series.dateMap.has(date)) {
          tableRows.push({
            metric: series.metric,
            series: series.name,
            dimension: date,
            value: exactValues[idx],
            unit: series.unit || t("unit.count"),
            snapshot: series.snapshot
          });
        }
      });
      return {
        metric: series.metric,
        name: series.name,
        chartType: series.chartType,
        values: exactValues.map(v => Number(v)),
        exactValues,
        unit: series.unit,
        color: series.color,
        snapshot: series.snapshot
      };
    });

    return { labels, datasets, tableRows };
  }

  function renderAccessibleChart(container, config) {
    const lang = config.lang || "zh";
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const esc = reports.escapeHtml || (v => String(v == null ? "" : v));
    const viewMode = config.viewMode || "chart"; // "chart" | "table"
    const model = buildSeriesModel(config.series || [], lang);
    const cardId = config.id || ("chart-" + Math.random().toString(36).slice(2, 8));
    const tableRegionId = cardId + "-table";
    const canvasRegionId = cardId + "-canvas";

    container.replaceChildren();

    const toolbar = document.createElement("div");
    toolbar.className = "hwe-chart-toolbar";
    toolbar.setAttribute("role", "toolbar");
    toolbar.setAttribute("aria-label", config.title || t("widget.dual_trend.title"));

    const toggleGroup = document.createElement("div");
    toggleGroup.className = "hwe-segmented";
    toggleGroup.setAttribute("role", "group");

    const chartBtn = document.createElement("button");
    chartBtn.type = "button";
    chartBtn.className = "hwe-seg-btn" + (viewMode === "chart" ? " active" : "");
    chartBtn.textContent = t("action.view_chart");
    chartBtn.setAttribute("aria-pressed", String(viewMode === "chart"));
    chartBtn.setAttribute("aria-controls", canvasRegionId);
    chartBtn.dataset.chartToggle = "chart";

    const tableBtn = document.createElement("button");
    tableBtn.type = "button";
    tableBtn.className = "hwe-seg-btn" + (viewMode === "table" ? " active" : "");
    tableBtn.textContent = t("action.view_table");
    tableBtn.setAttribute("aria-pressed", String(viewMode === "table"));
    tableBtn.setAttribute("aria-controls", tableRegionId);
    tableBtn.dataset.chartToggle = "table";

    toggleGroup.append(chartBtn, tableBtn);
    toolbar.append(toggleGroup);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "hwe-chart-actions";
    const drillable = (config.series || []).filter(s => s.result && s.result.snapshot);
    for (const item of drillable) {
      if (typeof config.onDrill === "function") {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        btn.textContent = t("action.drill") + ": " + t(item.labelKey, item.metric);
        btn.dataset.drillMetric = item.metric;
        btn.onclick = () => config.onDrill(item.metric, item.result);
        actionsWrap.append(btn);
      }
      if (typeof config.onExport === "function") {
        const expBtn = document.createElement("button");
        expBtn.type = "button";
        expBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        expBtn.textContent = t("action.export") + ": " + t(item.labelKey, item.metric);
        expBtn.dataset.exportMetric = item.metric;
        expBtn.onclick = () => config.onExport(item.metric, item.result.snapshot.snapshot_id);
        actionsWrap.append(expBtn);
      }
    }
    toolbar.append(actionsWrap);
    container.append(toolbar);

    const chartPanel = document.createElement("div");
    chartPanel.id = canvasRegionId;
    chartPanel.className = "hwe-chart-canvas-wrap";
    chartPanel.setAttribute("role", "img");
    chartPanel.setAttribute("aria-label", (config.title || "") + " (" + model.labels.join(", ") + ")");
    if (viewMode !== "chart") chartPanel.hidden = true;

    const tablePanel = document.createElement("div");
    tablePanel.id = tableRegionId;
    tablePanel.className = "hwe-table-wrap hwe-equiv-table-wrap";
    tablePanel.setAttribute("tabindex", "0");
    tablePanel.setAttribute("role", "region");
    tablePanel.setAttribute("aria-label", t("table.caption.trend"));
    if (viewMode !== "table") tablePanel.hidden = true;

    // Build accessible equivalent data table
    const table = document.createElement("table");
    table.className = "hwe-table hwe-equiv-table";
    table.innerHTML =
      "<caption>" + esc(config.title || t("table.caption.trend")) + "</caption>" +
      "<thead><tr>" +
      "<th scope=\"col\">" + esc(t("col.series")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.dimension")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.value")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.unit")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.action")) + "</th>" +
      "</tr></thead><tbody></tbody>";
    const tbody = table.querySelector("tbody");
    for (const row of model.tableRows) {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + esc(row.series) + "</td>" +
        "<td>" + esc(row.dimension) + "</td>" +
        "<td class=\"hwe-num\">" + esc(row.value) + "</td>" +
        "<td>" + esc(row.unit) + "</td>" +
        "<td></td>";
      if (row.snapshot && typeof config.onDrill === "function") {
        const drillBtn = document.createElement("button");
        drillBtn.type = "button";
        drillBtn.className = "hwe-link-btn";
        drillBtn.textContent = t("action.drill");
        drillBtn.dataset.drillMetric = row.metric;
        drillBtn.onclick = () => config.onDrill(row.metric, { snapshot: row.snapshot });
        tr.lastElementChild.append(drillBtn);
      } else {
        tr.lastElementChild.textContent = "—";
      }
      tbody.append(tr);
    }
    tablePanel.append(table);

    container.append(chartPanel, tablePanel);

    let chartInstance = null;
    function mountFrappeChart() {
      if (chartPanel.hidden || !model.labels.length || !model.datasets.length) return;
      const ChartCtor = getFrappeChartCtor();
      chartPanel.replaceChildren();
      if (!ChartCtor) {
        chartPanel.innerHTML = "<div class=\"hwe-inline-note\">" + esc(t("table.caption.trend")) + "</div>";
        return;
      }
      const colors = model.datasets.map(ds => ds.color || "#2765d7");
      const hasLine = model.datasets.some(ds => ds.chartType === "line");
      const hasBar = model.datasets.some(ds => ds.chartType === "bar");
      const chartType = (hasLine && hasBar) ? "axis-mixed" : (hasBar ? "bar" : (model.labels.length === 1 ? "bar" : "line"));
      const chartData = {
        labels: model.labels,
        datasets: model.datasets.map(ds => ({
          name: ds.name,
          chartType: model.labels.length === 1 ? "bar" : ds.chartType,
          values: ds.values
        }))
      };
      try {
        chartInstance = hardenFrappeChart(new ChartCtor(chartPanel, {
          data: chartData,
          type: chartType,
          height: config.height || 240,
          colors: colors,
          animate: 0,
          axisOptions: { xAxisMode: "span", xIsSeries: model.labels.length > 1 },
          barOptions: { spaceRatio: 0.45 },
          lineOptions: { regionFill: 0, hideDots: 0 },
          tooltipOptions: {
            formatTooltipY: d => String(d)
          }
        }));
      } catch (err) {
        chartPanel.innerHTML = "<div class=\"hwe-inline-note\" role=\"status\">" + esc(String(err && err.message ? err.message : err)) + "</div>";
      }
    }

    function destroyChart() {
      safeDestroyFrappeChart(chartInstance);
      chartInstance = null;
    }

    function setMode(nextMode) {
      const showChart = nextMode === "chart";
      chartPanel.hidden = !showChart;
      tablePanel.hidden = showChart;
      chartBtn.classList.toggle("active", showChart);
      tableBtn.classList.toggle("active", !showChart);
      chartBtn.setAttribute("aria-pressed", String(showChart));
      tableBtn.setAttribute("aria-pressed", String(!showChart));
      if (showChart) {
        if (!chartInstance) mountFrappeChart();
      } else {
        destroyChart();
      }
      if (typeof config.onViewModeChange === "function") config.onViewModeChange(nextMode);
    }

    chartBtn.onclick = () => setMode("chart");
    tableBtn.onclick = () => setMode("table");

    if (viewMode === "chart") mountFrappeChart();

    return { model, setMode, destroy: destroyChart };
  }

  function formatConversionPercent(valueStr, baseStr) {
    const val = Number(valueStr);
    const base = Number(baseStr);
    if (!Number.isFinite(val) || !Number.isFinite(base) || base <= 0) return "—";
    const pct = (val / base) * 100;
    return (Math.round(pct * 10) / 10).toFixed(1) + "%";
  }

  /**
   * Build funnel model from cohorted ordered stage metrics (e.g. orders -> any delivery -> full delivery).
   * Preserves exact server strings and individual stage permission/empty states.
   */
  function buildFunnelModel(stageSpecs, lang) {
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const stages = [];
    let baseValue = null;

    for (const spec of stageSpecs || []) {
      const res = spec.result;
      const status = res ? res.status : "empty";
      const ok = status === "ok" || status === "delayed";
      const exactValue = ok && typeof res.value === "string" ? res.value : null;
      if (baseValue === null && exactValue !== null) baseValue = exactValue;
      const numericValue = exactValue !== null ? Number(exactValue) : 0;
      const ratioPct = (exactValue !== null && baseValue !== null && Number(baseValue) > 0)
        ? Math.min(100, Math.max(0, (numericValue / Number(baseValue)) * 100))
        : 0;
      const unit = spec.unitFallback ? t(spec.unitFallback) : t("unit.count");
      stages.push({
        metric: spec.metric,
        label: t(spec.labelKey, spec.metric),
        status,
        reason: res ? (res.reason || null) : null,
        exactValue,
        numericValue,
        unit,
        conversion: exactValue !== null ? formatConversionPercent(exactValue, baseValue) : "—",
        widthPct: exactValue !== null ? ratioPct : 0,
        color: spec.color || "#2765d7",
        snapshot: res && res.snapshot ? res.snapshot : null,
        result: res || null
      });
    }

    const okStages = stages.filter(s => s.exactValue !== null);
    const tableRows = stages.map(s => ({
      metric: s.metric,
      stage: s.label,
      status: s.status,
      value: s.exactValue !== null ? s.exactValue : "—",
      unit: s.unit,
      conversion: s.conversion,
      snapshot: s.snapshot
    }));

    return {
      stages,
      chartLabels: okStages.map(s => s.label),
      chartValues: okStages.map(s => s.numericValue),
      chartColors: okStages.map(s => s.color),
      tableRows
    };
  }

  /**
   * Build category/ranking/bucket model from a single grouped report response.
   * Strictly separates different units or currencies into distinct groups.
   */
  function buildCategoryModel(spec, lang) {
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const res = spec && spec.result;
    if (!res || (res.status !== "ok" && res.status !== "delayed") || !Array.isArray(res.value)) {
      return { groups: [], tableRows: [] };
    }
    const categoryKey = spec.categoryKey;
    const unitKey = spec.unitKey || null;
    const labelPrefix = spec.labelPrefix || "";
    const orderList = Array.isArray(spec.categoryOrder) ? spec.categoryOrder : null;
    const unitFallback = spec.unitFallback ? t(spec.unitFallback) : "";

    const byUnit = new Map();
    for (const item of res.value) {
      const dims = item && item.dimensions ? item.dimensions : {};
      const rawKey = dims[categoryKey] != null ? String(dims[categoryKey]) : "";
      if (!rawKey) continue;
      const unit = unitKey && dims[unitKey] != null ? String(dims[unitKey]) : unitFallback;
      if (!byUnit.has(unit)) byUnit.set(unit, []);
      const displayLabel = labelPrefix ? t(labelPrefix + rawKey, rawKey) : rawKey;
      byUnit.get(unit).push({
        rawKey,
        label: displayLabel,
        exactValue: String(item.value),
        numericValue: Number(item.value)
      });
    }

    const groups = [];
    const tableRows = [];
    for (const [unit, entries] of byUnit.entries()) {
      const sorted = orderList
        ? entries.slice().sort((a, b) => {
          const ia = orderList.indexOf(a.rawKey);
          const ib = orderList.indexOf(b.rawKey);
          const pa = ia >= 0 ? ia : 999;
          const pb = ib >= 0 ? ib : 999;
          return pa !== pb ? pa - pb : a.rawKey.localeCompare(b.rawKey);
        })
        : entries.slice();
      const maxVal = sorted.reduce((acc, e) => Math.max(acc, Math.abs(e.numericValue)), 0);
      groups.push({
        unit,
        entries: sorted,
        labels: sorted.map(e => e.label),
        rawKeys: sorted.map(e => e.rawKey),
        exactValues: sorted.map(e => e.exactValue),
        numericValues: sorted.map(e => e.numericValue),
        maxVal
      });
      for (const e of sorted) {
        tableRows.push({
          metric: spec.metric,
          category: e.label,
          rawKey: e.rawKey,
          value: e.exactValue,
          unit: unit || unitFallback,
          snapshot: res.snapshot
        });
      }
    }
    return { groups, tableRows };
  }

  function renderAccessibleFunnel(container, config) {
    const lang = config.lang || "zh";
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const esc = reports.escapeHtml || (v => String(v == null ? "" : v));
    const viewMode = config.viewMode || "chart";
    const model = buildFunnelModel(config.stages || [], lang);
    const cardId = config.id || ("funnel-" + Math.random().toString(36).slice(2, 8));
    const tableRegionId = cardId + "-table";
    const canvasRegionId = cardId + "-canvas";

    container.replaceChildren();

    const toolbar = document.createElement("div");
    toolbar.className = "hwe-chart-toolbar";
    toolbar.setAttribute("role", "toolbar");
    toolbar.setAttribute("aria-label", config.title || t("widget.sales_funnel.title"));

    const toggleGroup = document.createElement("div");
    toggleGroup.className = "hwe-segmented";
    toggleGroup.setAttribute("role", "group");

    const chartBtn = document.createElement("button");
    chartBtn.type = "button";
    chartBtn.className = "hwe-seg-btn" + (viewMode === "chart" ? " active" : "");
    chartBtn.textContent = t("action.view_chart");
    chartBtn.setAttribute("aria-pressed", String(viewMode === "chart"));
    chartBtn.setAttribute("aria-controls", canvasRegionId);
    chartBtn.dataset.chartToggle = "chart";

    const tableBtn = document.createElement("button");
    tableBtn.type = "button";
    tableBtn.className = "hwe-seg-btn" + (viewMode === "table" ? " active" : "");
    tableBtn.textContent = t("action.view_table");
    tableBtn.setAttribute("aria-pressed", String(viewMode === "table"));
    tableBtn.setAttribute("aria-controls", tableRegionId);
    tableBtn.dataset.chartToggle = "table";

    toggleGroup.append(chartBtn, tableBtn);
    toolbar.append(toggleGroup);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "hwe-chart-actions";
    for (const stage of model.stages) {
      if (stage.snapshot && typeof config.onDrill === "function") {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        btn.textContent = t("action.drill") + ": " + stage.label;
        btn.dataset.drillMetric = stage.metric;
        btn.onclick = () => config.onDrill(stage.metric, stage.result);
        actionsWrap.append(btn);
      }
    }
    toolbar.append(actionsWrap);
    container.append(toolbar);

    const chartPanel = document.createElement("div");
    chartPanel.id = canvasRegionId;
    chartPanel.className = "hwe-funnel-wrap";
    if (viewMode !== "chart") chartPanel.hidden = true;

    // Visual progressive funnel stage rows
    const stagesBox = document.createElement("div");
    stagesBox.className = "hwe-funnel-stages";
    for (const stage of model.stages) {
      const row = document.createElement("div");
      row.className = "hwe-funnel-stage";
      row.dataset.funnelMetric = stage.metric;
      row.dataset.status = stage.status;

      const labelCol = document.createElement("div");
      labelCol.className = "hwe-funnel-label";
      labelCol.innerHTML = "<strong>" + esc(stage.label) + "</strong>" +
        "<span class=\"hwe-muted\">" + esc(stage.conversion) + "</span>";

      const barTrack = document.createElement("div");
      barTrack.className = "hwe-funnel-track";
      if (stage.exactValue !== null) {
        const barFill = document.createElement("div");
        barFill.className = "hwe-funnel-bar";
        barFill.style.width = Math.max(8, stage.widthPct) + "%";
        barFill.style.background = stage.color;
        barFill.innerHTML = "<span>" + esc(stage.exactValue) + " " + esc(stage.unit) + "</span>";
        barTrack.append(barFill);
      } else {
        const stateTag = document.createElement("span");
        stateTag.className = "hwe-redacted";
        stateTag.dataset.state = stage.status;
        stateTag.textContent = t("status." + stage.status, stage.status);
        barTrack.append(stateTag);
      }

      const actCol = document.createElement("div");
      actCol.className = "hwe-funnel-act";
      if (stage.snapshot && typeof config.onDrill === "function") {
        const dBtn = document.createElement("button");
        dBtn.type = "button";
        dBtn.className = "hwe-link-btn";
        dBtn.textContent = t("action.drill");
        dBtn.dataset.drillMetric = stage.metric;
        dBtn.onclick = () => config.onDrill(stage.metric, stage.result);
        actCol.append(dBtn);
      }
      if (stage.snapshot && typeof config.onExport === "function") {
        const eBtn = document.createElement("button");
        eBtn.type = "button";
        eBtn.className = "hwe-link-btn";
        eBtn.textContent = t("action.export");
        eBtn.dataset.exportMetric = stage.metric;
        eBtn.onclick = () => config.onExport(stage.metric, stage.snapshot.snapshot_id);
        actCol.append(eBtn);
      }

      row.append(labelCol, barTrack, actCol);
      stagesBox.append(row);
    }
    chartPanel.append(stagesBox);

    const svgHost = document.createElement("div");
    svgHost.className = "hwe-chart-canvas-wrap";
    svgHost.setAttribute("role", "img");
    svgHost.setAttribute("aria-label", (config.title || "") + " (" + model.chartLabels.join(" -> ") + ")");
    chartPanel.append(svgHost);

    // Accessible equivalent table
    const tablePanel = document.createElement("div");
    tablePanel.id = tableRegionId;
    tablePanel.className = "hwe-table-wrap hwe-equiv-table-wrap";
    tablePanel.setAttribute("tabindex", "0");
    tablePanel.setAttribute("role", "region");
    tablePanel.setAttribute("aria-label", t("table.caption.funnel"));
    if (viewMode !== "table") tablePanel.hidden = true;

    const table = document.createElement("table");
    table.className = "hwe-table hwe-equiv-table";
    table.innerHTML =
      "<caption>" + esc(config.title || t("table.caption.funnel")) + "</caption>" +
      "<thead><tr>" +
      "<th scope=\"col\">" + esc(t("col.stage")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.value")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.unit")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.conversion")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.action")) + "</th>" +
      "</tr></thead><tbody></tbody>";
    const tbody = table.querySelector("tbody");
    for (const row of model.tableRows) {
      const tr = document.createElement("tr");
      tr.dataset.metric = row.metric;
      tr.innerHTML =
        "<td>" + esc(row.stage) + "</td>" +
        "<td class=\"hwe-num\">" + esc(row.value) + "</td>" +
        "<td>" + esc(row.unit) + "</td>" +
        "<td class=\"hwe-num\">" + esc(row.conversion) + "</td>" +
        "<td></td>";
      if (row.snapshot && typeof config.onDrill === "function") {
        const drillBtn = document.createElement("button");
        drillBtn.type = "button";
        drillBtn.className = "hwe-link-btn";
        drillBtn.textContent = t("action.drill");
        drillBtn.dataset.drillMetric = row.metric;
        drillBtn.onclick = () => config.onDrill(row.metric, { snapshot: row.snapshot });
        tr.lastElementChild.append(drillBtn);
      } else {
        tr.lastElementChild.innerHTML = "<span class=\"hwe-redacted\">" + esc(t("status." + row.status, row.status)) + "</span>";
      }
      tbody.append(tr);
    }
    tablePanel.append(table);
    container.append(chartPanel, tablePanel);

    let chartInstance = null;
    function mountFrappeChart() {
      if (chartPanel.hidden || !model.chartLabels.length) return;
      const ChartCtor = getFrappeChartCtor();
      svgHost.replaceChildren();
      if (!ChartCtor) return;
      try {
        chartInstance = hardenFrappeChart(new ChartCtor(svgHost, {
          data: {
            labels: model.chartLabels,
            datasets: [{ name: t("unit.count"), values: model.chartValues }]
          },
          type: "bar",
          height: config.height || 200,
          colors: ["#2765d7"],
          animate: 0,
          barOptions: { spaceRatio: 0.45 },
          tooltipOptions: { formatTooltipY: d => String(d) }
        }));
      } catch (err) {
        svgHost.innerHTML = "<div class=\"hwe-inline-note\" role=\"status\">" + esc(String(err && err.message ? err.message : err)) + "</div>";
      }
    }

    function destroyChart() {
      safeDestroyFrappeChart(chartInstance);
      chartInstance = null;
    }

    function setMode(nextMode) {
      const showChart = nextMode === "chart";
      chartPanel.hidden = !showChart;
      tablePanel.hidden = showChart;
      chartBtn.classList.toggle("active", showChart);
      tableBtn.classList.toggle("active", !showChart);
      chartBtn.setAttribute("aria-pressed", String(showChart));
      tableBtn.setAttribute("aria-pressed", String(!showChart));
      if (showChart) {
        if (!chartInstance) mountFrappeChart();
      } else {
        destroyChart();
      }
      if (typeof config.onViewModeChange === "function") config.onViewModeChange(nextMode);
    }

    chartBtn.onclick = () => setMode("chart");
    tableBtn.onclick = () => setMode("table");
    if (viewMode === "chart") mountFrappeChart();

    return { model, setMode, destroy: destroyChart };
  }

  function renderAccessibleCategoryChart(container, config) {
    const lang = config.lang || "zh";
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const esc = reports.escapeHtml || (v => String(v == null ? "" : v));
    const viewMode = config.viewMode || "chart";
    const model = buildCategoryModel(config.spec, lang);
    const cardId = config.id || ("cat-" + Math.random().toString(36).slice(2, 8));
    const tableRegionId = cardId + "-table";
    const canvasRegionId = cardId + "-canvas";

    container.replaceChildren();

    const toolbar = document.createElement("div");
    toolbar.className = "hwe-chart-toolbar";
    toolbar.setAttribute("role", "toolbar");
    toolbar.setAttribute("aria-label", config.title || "");

    const toggleGroup = document.createElement("div");
    toggleGroup.className = "hwe-segmented";
    toggleGroup.setAttribute("role", "group");

    const chartBtn = document.createElement("button");
    chartBtn.type = "button";
    chartBtn.className = "hwe-seg-btn" + (viewMode === "chart" ? " active" : "");
    chartBtn.textContent = t("action.view_chart");
    chartBtn.setAttribute("aria-pressed", String(viewMode === "chart"));
    chartBtn.setAttribute("aria-controls", canvasRegionId);
    chartBtn.dataset.chartToggle = "chart";

    const tableBtn = document.createElement("button");
    tableBtn.type = "button";
    tableBtn.className = "hwe-seg-btn" + (viewMode === "table" ? " active" : "");
    tableBtn.textContent = t("action.view_table");
    tableBtn.setAttribute("aria-pressed", String(viewMode === "table"));
    tableBtn.setAttribute("aria-controls", tableRegionId);
    tableBtn.dataset.chartToggle = "table";

    toggleGroup.append(chartBtn, tableBtn);
    toolbar.append(toggleGroup);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "hwe-chart-actions";
    const res = config.spec && config.spec.result;
    if (res && res.snapshot) {
      if (typeof config.onDrill === "function") {
        const dBtn = document.createElement("button");
        dBtn.type = "button";
        dBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        dBtn.textContent = t("action.drill");
        dBtn.dataset.drillMetric = config.spec.metric;
        dBtn.onclick = () => config.onDrill(config.spec.metric, res);
        actionsWrap.append(dBtn);
      }
      if (typeof config.onExport === "function") {
        const eBtn = document.createElement("button");
        eBtn.type = "button";
        eBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        eBtn.textContent = t("action.export");
        eBtn.dataset.exportMetric = config.spec.metric;
        eBtn.onclick = () => config.onExport(config.spec.metric, res.snapshot.snapshot_id);
        actionsWrap.append(eBtn);
      }
    }
    toolbar.append(actionsWrap);
    container.append(toolbar);

    const chartPanel = document.createElement("div");
    chartPanel.id = canvasRegionId;
    chartPanel.className = "hwe-category-groups";
    if (viewMode !== "chart") chartPanel.hidden = true;

    const svgMounts = [];
    const palette = ["#2765d7", "#0f766e", "#b45309", "#6d28d9"];
    model.groups.forEach((group, groupIdx) => {
      const groupBox = document.createElement("div");
      groupBox.className = "hwe-unit-group";
      groupBox.dataset.unitGroup = group.unit;

      if (group.unit) {
        const groupHead = document.createElement("div");
        groupHead.className = "hwe-unit-group-head";
        groupHead.innerHTML = "<span class=\"hwe-pill hwe-unit-pill\">" + esc(t("chart.unit_group")) + ": " + esc(group.unit) + "</span>";
        groupBox.append(groupHead);
      }

      if (config.layout === "horizontal") {
        const rankList = document.createElement("div");
        rankList.className = "hwe-hbar-list";
        for (const entry of group.entries) {
          const pct = group.maxVal > 0 ? Math.max(8, (Math.abs(entry.numericValue) / group.maxVal) * 100) : 8;
          const row = document.createElement("div");
          row.className = "hwe-hbar-row";
          row.innerHTML =
            "<div class=\"hwe-hbar-meta\"><span class=\"hwe-hbar-label\">" + esc(entry.label) + "</span>" +
            "<span class=\"hwe-hbar-val\">" + esc(entry.exactValue) + (group.unit ? " " + esc(group.unit) : "") + "</span></div>" +
            "<div class=\"hwe-hbar-track\"><div class=\"hwe-hbar-fill\" style=\"width:" + pct.toFixed(1) + "%;background:" + palette[groupIdx % palette.length] + "\"></div></div>";
          rankList.append(row);
        }
        groupBox.append(rankList);
      }

      const svgHost = document.createElement("div");
      svgHost.className = "hwe-chart-canvas-wrap hwe-cat-svg";
      svgHost.setAttribute("role", "img");
      svgHost.setAttribute("aria-label", (config.title || "") + " " + group.unit + " (" + group.labels.join(", ") + ")");
      groupBox.append(svgHost);
      chartPanel.append(groupBox);
      svgMounts.push({ svgHost, group, color: palette[groupIdx % palette.length] });
    });

    const tablePanel = document.createElement("div");
    tablePanel.id = tableRegionId;
    tablePanel.className = "hwe-table-wrap hwe-equiv-table-wrap";
    tablePanel.setAttribute("tabindex", "0");
    tablePanel.setAttribute("role", "region");
    tablePanel.setAttribute("aria-label", t("table.caption.category"));
    if (viewMode !== "table") tablePanel.hidden = true;

    const table = document.createElement("table");
    table.className = "hwe-table hwe-equiv-table";
    table.innerHTML =
      "<caption>" + esc(config.title || t("table.caption.category")) + "</caption>" +
      "<thead><tr>" +
      "<th scope=\"col\">" + esc(t("col.category")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.value")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.unit")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.action")) + "</th>" +
      "</tr></thead><tbody></tbody>";
    const tbody = table.querySelector("tbody");
    for (const row of model.tableRows) {
      const tr = document.createElement("tr");
      tr.dataset.rawKey = row.rawKey;
      tr.dataset.unit = row.unit;
      tr.innerHTML =
        "<td>" + esc(row.category) + "</td>" +
        "<td class=\"hwe-num\">" + esc(row.value) + "</td>" +
        "<td>" + esc(row.unit || "—") + "</td>" +
        "<td></td>";
      if (row.snapshot && typeof config.onDrill === "function") {
        const drillBtn = document.createElement("button");
        drillBtn.type = "button";
        drillBtn.className = "hwe-link-btn";
        drillBtn.textContent = t("action.drill");
        drillBtn.dataset.drillMetric = row.metric;
        drillBtn.onclick = () => config.onDrill(row.metric, { snapshot: row.snapshot });
        tr.lastElementChild.append(drillBtn);
      } else {
        tr.lastElementChild.textContent = "—";
      }
      tbody.append(tr);
    }
    tablePanel.append(table);
    container.append(chartPanel, tablePanel);

    let instances = [];
    function mountFrappeCharts() {
      if (chartPanel.hidden) return;
      const ChartCtor = getFrappeChartCtor();
      destroyCharts();
      if (!ChartCtor) return;
      for (const item of svgMounts) {
        item.svgHost.replaceChildren();
        if (!item.group.labels.length) continue;
        try {
          const inst = hardenFrappeChart(new ChartCtor(item.svgHost, {
            data: {
              labels: item.group.labels,
              datasets: [{ name: item.group.unit || config.title || "", values: item.group.numericValues }]
            },
            type: "bar",
            height: config.height || 190,
            colors: [item.color],
            animate: 0,
            barOptions: { spaceRatio: 0.45 },
            tooltipOptions: { formatTooltipY: d => String(d) }
          }));
          instances.push(inst);
        } catch (err) {
          item.svgHost.innerHTML = "<div class=\"hwe-inline-note\" role=\"status\">" + esc(String(err && err.message ? err.message : err)) + "</div>";
        }
      }
    }

    function destroyCharts() {
      for (const inst of instances) {
        safeDestroyFrappeChart(inst);
      }
      instances = [];
    }

    function setMode(nextMode) {
      const showChart = nextMode === "chart";
      chartPanel.hidden = !showChart;
      tablePanel.hidden = showChart;
      chartBtn.classList.toggle("active", showChart);
      tableBtn.classList.toggle("active", !showChart);
      chartBtn.setAttribute("aria-pressed", String(showChart));
      tableBtn.setAttribute("aria-pressed", String(!showChart));
      if (showChart) {
        if (!instances.length) mountFrappeCharts();
      } else {
        destroyCharts();
      }
      if (typeof config.onViewModeChange === "function") config.onViewModeChange(nextMode);
    }

    chartBtn.onclick = () => setMode("chart");
    tableBtn.onclick = () => setMode("table");
    if (viewMode === "chart") mountFrappeCharts();

    return { model, setMode, destroy: destroyCharts };
  }

  /**
   * Build multi-metric grouped/stacked category model (e.g. Warehouse On-Hand/Inbound/Committed
   * or Finance AR/AP Aging buckets), strictly separated by unit or currency.
   */
  function buildMultiMetricCategoryModel(spec, lang) {
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const categoryKey = spec.categoryKey;
    const unitKey = spec.unitKey || null;
    const labelPrefix = spec.labelPrefix || "";
    const orderList = Array.isArray(spec.categoryOrder) ? spec.categoryOrder : null;
    const unitFallback = spec.unitFallback ? t(spec.unitFallback) : "";
    const seriesSpecs = Array.isArray(spec.series) ? spec.series : [];

    // unit -> { categories: Set, seriesData: Map(metric -> Map(rawKey -> exactValue)) }
    const byUnit = new Map();
    for (const s of seriesSpecs) {
      const res = s.result;
      if (!res || (res.status !== "ok" && res.status !== "delayed") || !Array.isArray(res.value)) continue;
      for (const item of res.value) {
        const dims = item && item.dimensions ? item.dimensions : {};
        const rawKey = dims[categoryKey] != null ? String(dims[categoryKey]) : "";
        if (!rawKey) continue;
        const unit = unitKey && dims[unitKey] != null ? String(dims[unitKey]) : unitFallback;
        if (!byUnit.has(unit)) byUnit.set(unit, { categories: new Set(), seriesMap: new Map() });
        const bucket = byUnit.get(unit);
        bucket.categories.add(rawKey);
        if (!bucket.seriesMap.has(s.metric)) bucket.seriesMap.set(s.metric, new Map());
        bucket.seriesMap.get(s.metric).set(rawKey, String(item.value));
      }
    }

    const groups = [];
    const tableRows = [];
    const sortedUnits = Array.from(byUnit.keys()).sort();
    for (const unit of sortedUnits) {
      const bucket = byUnit.get(unit);
      const rawKeys = Array.from(bucket.categories).sort((a, b) => {
        if (orderList) {
          const ia = orderList.indexOf(a);
          const ib = orderList.indexOf(b);
          const pa = ia >= 0 ? ia : 999;
          const pb = ib >= 0 ? ib : 999;
          if (pa !== pb) return pa - pb;
        }
        return a.localeCompare(b);
      });
      const labels = rawKeys.map(k => (labelPrefix ? t(labelPrefix + k, k) : k));
      const datasets = [];
      for (const s of seriesSpecs) {
        const res = s.result;
        if (!res || (res.status !== "ok" && res.status !== "delayed")) continue;
        const valMap = bucket.seriesMap.get(s.metric);
        if (!valMap || !valMap.size) continue;
        const seriesName = t(s.labelKey, s.metric);
        const exactValues = rawKeys.map(k => (valMap.has(k) ? valMap.get(k) : "0"));
        datasets.push({
          metric: s.metric,
          name: seriesName,
          color: s.color || "#2765d7",
          exactValues,
          values: exactValues.map(v => Number(v)),
          snapshot: res.snapshot
        });
        rawKeys.forEach((rawKey, idx) => {
          if (valMap.has(rawKey)) {
            tableRows.push({
              metric: s.metric,
              series: seriesName,
              rawKey,
              category: labels[idx],
              value: valMap.get(rawKey),
              unit: unit || unitFallback,
              snapshot: res.snapshot
            });
          }
        });
      }
      if (datasets.length) {
        groups.push({ unit, rawKeys, labels, datasets });
      }
    }
    return { groups, tableRows };
  }

  function renderAccessibleMultiCategoryChart(container, config) {
    const lang = config.lang || "zh";
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const esc = reports.escapeHtml || (v => String(v == null ? "" : v));
    const viewMode = config.viewMode || "chart";
    const model = buildMultiMetricCategoryModel(config.spec, lang);
    const cardId = config.id || ("mcat-" + Math.random().toString(36).slice(2, 8));
    const tableRegionId = cardId + "-table";
    const canvasRegionId = cardId + "-canvas";

    container.replaceChildren();

    const toolbar = document.createElement("div");
    toolbar.className = "hwe-chart-toolbar";
    toolbar.setAttribute("role", "toolbar");
    toolbar.setAttribute("aria-label", config.title || "");

    const toggleGroup = document.createElement("div");
    toggleGroup.className = "hwe-segmented";
    toggleGroup.setAttribute("role", "group");

    const chartBtn = document.createElement("button");
    chartBtn.type = "button";
    chartBtn.className = "hwe-seg-btn" + (viewMode === "chart" ? " active" : "");
    chartBtn.textContent = t("action.view_chart");
    chartBtn.setAttribute("aria-pressed", String(viewMode === "chart"));
    chartBtn.setAttribute("aria-controls", canvasRegionId);
    chartBtn.dataset.chartToggle = "chart";

    const tableBtn = document.createElement("button");
    tableBtn.type = "button";
    tableBtn.className = "hwe-seg-btn" + (viewMode === "table" ? " active" : "");
    tableBtn.textContent = t("action.view_table");
    tableBtn.setAttribute("aria-pressed", String(viewMode === "table"));
    tableBtn.setAttribute("aria-controls", tableRegionId);
    tableBtn.dataset.chartToggle = "table";

    toggleGroup.append(chartBtn, tableBtn);
    toolbar.append(toggleGroup);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "hwe-chart-actions";
    const drillable = (config.spec.series || []).filter(s => s.result && s.result.snapshot);
    for (const item of drillable) {
      if (typeof config.onDrill === "function") {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        btn.textContent = t("action.drill") + ": " + t(item.labelKey, item.metric);
        btn.dataset.drillMetric = item.metric;
        btn.onclick = () => config.onDrill(item.metric, item.result);
        actionsWrap.append(btn);
      }
      if (typeof config.onExport === "function") {
        const expBtn = document.createElement("button");
        expBtn.type = "button";
        expBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        expBtn.textContent = t("action.export") + ": " + t(item.labelKey, item.metric);
        expBtn.dataset.exportMetric = item.metric;
        expBtn.onclick = () => config.onExport(item.metric, item.result.snapshot.snapshot_id);
        actionsWrap.append(expBtn);
      }
    }
    toolbar.append(actionsWrap);
    container.append(toolbar);

    const chartPanel = document.createElement("div");
    chartPanel.id = canvasRegionId;
    chartPanel.className = "hwe-category-groups";
    if (viewMode !== "chart") chartPanel.hidden = true;

    const svgMounts = [];
    for (const group of model.groups) {
      const groupBox = document.createElement("div");
      groupBox.className = "hwe-unit-group";
      groupBox.dataset.unitGroup = group.unit;

      const groupHead = document.createElement("div");
      groupHead.className = "hwe-unit-group-head";
      groupHead.innerHTML = "<span class=\"hwe-pill hwe-unit-pill\">" + esc(t("chart.unit_group")) + ": " + esc(group.unit || "—") + "</span>";
      groupBox.append(groupHead);

      // Summary comparison strips (especially clear for stacked ageing / multi-series zero & negative values)
      const stripList = document.createElement("div");
      stripList.className = "hwe-mcat-strips";
      group.datasets.forEach(ds => {
        const row = document.createElement("div");
        row.className = "hwe-mcat-strip-row";
        row.dataset.seriesMetric = ds.metric;
        const headSpan = document.createElement("span");
        headSpan.className = "hwe-mcat-series-label";
        headSpan.innerHTML = "<i class=\"hwe-swatch\" style=\"background:" + esc(ds.color) + "\"></i>" + esc(ds.name);
        const chips = document.createElement("div");
        chips.className = "hwe-mcat-chips";
        group.labels.forEach((lbl, idx) => {
          const val = ds.exactValues[idx];
          const isNeg = String(val).startsWith("-");
          const chip = document.createElement("span");
          chip.className = "hwe-mcat-chip" + (isNeg ? " hwe-num-neg" : "");
          chip.innerHTML = "<span>" + esc(lbl) + ":</span> <strong>" + esc(val) + " " + esc(group.unit) + "</strong>";
          chips.append(chip);
        });
        row.append(headSpan, chips);
        stripList.append(row);
      });
      groupBox.append(stripList);

      const svgHost = document.createElement("div");
      svgHost.className = "hwe-chart-canvas-wrap hwe-cat-svg";
      svgHost.setAttribute("role", "img");
      svgHost.setAttribute("aria-label", (config.title || "") + " " + group.unit + " (" + group.labels.join(", ") + ")");
      groupBox.append(svgHost);
      chartPanel.append(groupBox);
      svgMounts.push({ svgHost, group });
    }

    const tablePanel = document.createElement("div");
    tablePanel.id = tableRegionId;
    tablePanel.className = "hwe-table-wrap hwe-equiv-table-wrap";
    tablePanel.setAttribute("tabindex", "0");
    tablePanel.setAttribute("role", "region");
    tablePanel.setAttribute("aria-label", t("table.caption.category"));
    if (viewMode !== "table") tablePanel.hidden = true;

    const table = document.createElement("table");
    table.className = "hwe-table hwe-equiv-table";
    table.innerHTML =
      "<caption>" + esc(config.title || t("table.caption.category")) + "</caption>" +
      "<thead><tr>" +
      "<th scope=\"col\">" + esc(t("col.series")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.category")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.value")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.unit")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.action")) + "</th>" +
      "</tr></thead><tbody></tbody>";
    const tbody = table.querySelector("tbody");
    for (const row of model.tableRows) {
      const tr = document.createElement("tr");
      tr.dataset.metric = row.metric;
      tr.dataset.rawKey = row.rawKey;
      tr.dataset.unit = row.unit;
      const isNeg = String(row.value).startsWith("-");
      tr.innerHTML =
        "<td>" + esc(row.series) + "</td>" +
        "<td>" + esc(row.category) + "</td>" +
        "<td class=\"hwe-num" + (isNeg ? " hwe-num-neg" : "") + "\">" + esc(row.value) + "</td>" +
        "<td>" + esc(row.unit || "—") + "</td>" +
        "<td></td>";
      if (row.snapshot && typeof config.onDrill === "function") {
        const drillBtn = document.createElement("button");
        drillBtn.type = "button";
        drillBtn.className = "hwe-link-btn";
        drillBtn.textContent = t("action.drill");
        drillBtn.dataset.drillMetric = row.metric;
        drillBtn.onclick = () => config.onDrill(row.metric, { snapshot: row.snapshot });
        tr.lastElementChild.append(drillBtn);
      } else {
        tr.lastElementChild.textContent = "—";
      }
      tbody.append(tr);
    }
    tablePanel.append(table);
    container.append(chartPanel, tablePanel);

    let instances = [];
    function mountFrappeCharts() {
      if (chartPanel.hidden) return;
      const ChartCtor = getFrappeChartCtor();
      destroyCharts();
      if (!ChartCtor) return;
      for (const item of svgMounts) {
        item.svgHost.replaceChildren();
        if (!item.group.labels.length || !item.group.datasets.length) continue;
        const hasNegative = item.group.datasets.some(ds => ds.values.some(v => v < 0));
        try {
          const inst = hardenFrappeChart(new ChartCtor(item.svgHost, {
            data: {
              labels: item.group.labels,
              datasets: item.group.datasets.map(ds => ({ name: ds.name, values: ds.values }))
            },
            type: "bar",
            height: config.height || 200,
            colors: item.group.datasets.map(ds => ds.color),
            animate: 0,
            barOptions: {
              spaceRatio: 0.4,
              stacked: Boolean(config.stacked && !hasNegative && item.group.datasets.length > 1)
            },
            tooltipOptions: { formatTooltipY: d => String(d) }
          }));
          instances.push(inst);
        } catch (err) {
          item.svgHost.innerHTML = "<div class=\"hwe-inline-note\" role=\"status\">" + esc(String(err && err.message ? err.message : err)) + "</div>";
        }
      }
    }

    function destroyCharts() {
      for (const inst of instances) safeDestroyFrappeChart(inst);
      instances = [];
    }

    function setMode(nextMode) {
      const showChart = nextMode === "chart";
      chartPanel.hidden = !showChart;
      tablePanel.hidden = showChart;
      chartBtn.classList.toggle("active", showChart);
      tableBtn.classList.toggle("active", !showChart);
      chartBtn.setAttribute("aria-pressed", String(showChart));
      tableBtn.setAttribute("aria-pressed", String(!showChart));
      if (showChart) {
        if (!instances.length) mountFrappeCharts();
      } else {
        destroyCharts();
      }
      if (typeof config.onViewModeChange === "function") config.onViewModeChange(nextMode);
    }

    chartBtn.onclick = () => setMode("chart");
    tableBtn.onclick = () => setMode("table");
    if (viewMode === "chart") mountFrappeCharts();

    return { model, setMode, destroy: destroyCharts };
  }

  /**
   * Build low-stock & out-of-stock warehouse x item heatmap matrix model.
   */
  function buildStockHeatmapModel(res, lang) {
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    if (!res || (res.status !== "ok" && res.status !== "delayed") || !Array.isArray(res.rows)) {
      return { warehouses: [], items: [], cells: [], rows: [] };
    }
    const whSet = new Set();
    const itemSet = new Set();
    const cellMap = new Map();
    const rows = res.rows.map(r => {
      const wh = String(r.warehouse || "—");
      const item = String(r.item || "—");
      whSet.add(wh);
      itemSet.add(item);
      const cell = {
        id: r.id,
        warehouse: wh,
        item,
        on_hand: r.on_hand != null ? String(r.on_hand) : "—",
        inbound: r.inbound != null ? String(r.inbound) : "—",
        committed: r.committed != null ? String(r.committed) : "—",
        uom: String(r.uom || ""),
        stock_state: String(r.stock_state || "low"),
        stateLabel: t("stock_state." + (r.stock_state || "low"), String(r.stock_state || "low"))
      };
      cellMap.set(wh + "||" + item, cell);
      return cell;
    });
    const warehouses = Array.from(whSet).sort();
    const items = Array.from(itemSet).sort();
    return { warehouses, items, cellMap, cells: rows, rows };
  }

  function renderAccessibleStockHeatmap(container, config) {
    const lang = config.lang || "zh";
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const esc = reports.escapeHtml || (v => String(v == null ? "" : v));
    const viewMode = config.viewMode || "chart";
    const res = config.result;
    const model = buildStockHeatmapModel(res, lang);
    const cardId = config.id || ("heatmap-" + Math.random().toString(36).slice(2, 8));
    const tableRegionId = cardId + "-table";
    const canvasRegionId = cardId + "-canvas";

    container.replaceChildren();

    const toolbar = document.createElement("div");
    toolbar.className = "hwe-chart-toolbar";
    toolbar.setAttribute("role", "toolbar");
    toolbar.setAttribute("aria-label", config.title || "");

    const toggleGroup = document.createElement("div");
    toggleGroup.className = "hwe-segmented";
    toggleGroup.setAttribute("role", "group");

    const chartBtn = document.createElement("button");
    chartBtn.type = "button";
    chartBtn.className = "hwe-seg-btn" + (viewMode === "chart" ? " active" : "");
    chartBtn.textContent = t("action.view_heatmap");
    chartBtn.setAttribute("aria-pressed", String(viewMode === "chart"));
    chartBtn.setAttribute("aria-controls", canvasRegionId);
    chartBtn.dataset.chartToggle = "chart";

    const tableBtn = document.createElement("button");
    tableBtn.type = "button";
    tableBtn.className = "hwe-seg-btn" + (viewMode === "table" ? " active" : "");
    tableBtn.textContent = t("action.view_table");
    tableBtn.setAttribute("aria-pressed", String(viewMode === "table"));
    tableBtn.setAttribute("aria-controls", tableRegionId);
    tableBtn.dataset.chartToggle = "table";

    toggleGroup.append(chartBtn, tableBtn);
    toolbar.append(toggleGroup);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "hwe-chart-actions";
    if (res && res.snapshot) {
      if (typeof config.onDrill === "function") {
        const dBtn = document.createElement("button");
        dBtn.type = "button";
        dBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        dBtn.textContent = t("action.drill");
        dBtn.dataset.drillMetric = config.metric;
        dBtn.onclick = () => config.onDrill(config.metric, res);
        actionsWrap.append(dBtn);
      }
      if (typeof config.onExport === "function") {
        const eBtn = document.createElement("button");
        eBtn.type = "button";
        eBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        eBtn.textContent = t("action.export");
        eBtn.dataset.exportMetric = config.metric;
        eBtn.onclick = () => config.onExport(config.metric, res.snapshot.snapshot_id);
        actionsWrap.append(eBtn);
      }
    }
    toolbar.append(actionsWrap);
    container.append(toolbar);

    const heatmapPanel = document.createElement("div");
    heatmapPanel.id = canvasRegionId;
    heatmapPanel.className = "hwe-heatmap-wrap";
    if (viewMode !== "chart") heatmapPanel.hidden = true;

    const matrixTable = document.createElement("table");
    matrixTable.className = "hwe-heatmap-matrix";
    matrixTable.innerHTML =
      "<thead><tr><th scope=\"col\">" + esc(t("col.warehouse")) + " \\ " + esc(t("col.item")) + "</th>" +
      model.items.map(it => "<th scope=\"col\">" + esc(it) + "</th>").join("") +
      "</tr></thead><tbody></tbody>";
    const mBody = matrixTable.querySelector("tbody");
    for (const wh of model.warehouses) {
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = wh;
      tr.append(th);
      for (const it of model.items) {
        const td = document.createElement("td");
        const cell = model.cellMap.get(wh + "||" + it);
        if (cell) {
          td.className = "hwe-heat-cell hwe-heat-" + cell.stock_state;
          td.dataset.stockState = cell.stock_state;
          td.dataset.rowId = cell.id;
          td.innerHTML =
            "<div class=\"hwe-heat-badge\">" + esc(cell.stateLabel) + "</div>" +
            "<div class=\"hwe-heat-val\">" + esc(cell.on_hand) + " " + esc(cell.uom) + "</div>" +
            "<div class=\"hwe-heat-sub\">" + esc(t("col.inbound")) + ": " + esc(cell.inbound) + " · " + esc(t("col.committed")) + ": " + esc(cell.committed) + "</div>";
        } else {
          td.className = "hwe-heat-cell hwe-heat-none";
          td.textContent = "—";
        }
        tr.append(td);
      }
      mBody.append(tr);
    }
    heatmapPanel.append(matrixTable);

    const tablePanel = document.createElement("div");
    tablePanel.id = tableRegionId;
    tablePanel.className = "hwe-table-wrap hwe-equiv-table-wrap";
    tablePanel.setAttribute("tabindex", "0");
    tablePanel.setAttribute("role", "region");
    tablePanel.setAttribute("aria-label", t("table.caption.heatmap"));
    if (viewMode !== "table") tablePanel.hidden = true;

    const eqTable = document.createElement("table");
    eqTable.className = "hwe-table hwe-equiv-table";
    eqTable.innerHTML =
      "<caption>" + esc(config.title || t("table.caption.heatmap")) + "</caption>" +
      "<thead><tr>" +
      "<th scope=\"col\">" + esc(t("col.id")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.warehouse")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.item")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.on_hand")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.uom")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.stock_state")) + "</th>" +
      "</tr></thead><tbody></tbody>";
    const eqBody = eqTable.querySelector("tbody");
    for (const row of model.rows) {
      const tr = document.createElement("tr");
      tr.dataset.rowId = row.id;
      tr.innerHTML =
        "<td>" + esc(row.id) + "</td>" +
        "<td>" + esc(row.warehouse) + "</td>" +
        "<td>" + esc(row.item) + "</td>" +
        "<td class=\"hwe-num\">" + esc(row.on_hand) + "</td>" +
        "<td>" + esc(row.uom) + "</td>" +
        "<td><span class=\"hwe-pill hwe-stock-" + esc(row.stock_state) + "\">" + esc(row.stateLabel) + "</span></td>";
      eqBody.append(tr);
    }
    tablePanel.append(eqTable);
    container.append(heatmapPanel, tablePanel);

    function setMode(nextMode) {
      const showChart = nextMode === "chart";
      heatmapPanel.hidden = !showChart;
      tablePanel.hidden = showChart;
      chartBtn.classList.toggle("active", showChart);
      tableBtn.classList.toggle("active", !showChart);
      chartBtn.setAttribute("aria-pressed", String(showChart));
      tableBtn.setAttribute("aria-pressed", String(!showChart));
      if (typeof config.onViewModeChange === "function") config.onViewModeChange(nextMode);
    }
    chartBtn.onclick = () => setMode("chart");
    tableBtn.onclick = () => setMode("table");

    return { model, setMode, destroy: function () {} };
  }

  /**
   * Build chronological AR/AP due-date maturity calendar model relative to snapshot cutoff_date.
   */
  function buildDueCalendarModel(seriesSpecs, lang) {
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    let cutoffDate = "";
    const dateMap = new Map();
    const tableRows = [];

    for (const spec of seriesSpecs || []) {
      const res = spec.result;
      if (!res || (res.status !== "ok" && res.status !== "delayed") || !Array.isArray(res.value)) continue;
      if (!cutoffDate && res.snapshot && res.snapshot.cutoff_date) cutoffDate = String(res.snapshot.cutoff_date);
      const dirLabel = t(spec.labelKey, spec.metric);
      for (const item of res.value) {
        const dims = item && item.dimensions ? item.dimensions : {};
        const dueDate = String(dims.due_date || "");
        const currency = String(dims.currency || "");
        if (!dueDate) continue;
        const dueStatusKey = cutoffDate
          ? (dueDate < cutoffDate ? "overdue" : (dueDate === cutoffDate ? "cutoff_day" : "future"))
          : "overdue";
        const entry = {
          metric: spec.metric,
          direction: dirLabel,
          color: spec.color || "#2765d7",
          dueDate,
          dueStatusKey,
          dueStatusLabel: t("due_state." + dueStatusKey, dueStatusKey),
          currency,
          value: String(item.value),
          snapshot: res.snapshot
        };
        if (!dateMap.has(dueDate)) dateMap.set(dueDate, []);
        dateMap.get(dueDate).push(entry);
        tableRows.push(entry);
      }
    }

    const dates = Array.from(dateMap.keys()).sort().map(dueDate => {
      const entries = dateMap.get(dueDate);
      const dueStatusKey = entries[0].dueStatusKey;
      return {
        dueDate,
        dueStatusKey,
        dueStatusLabel: entries[0].dueStatusLabel,
        entries
      };
    });
    tableRows.sort((a, b) => (a.dueDate !== b.dueDate ? a.dueDate.localeCompare(b.dueDate) : (a.metric !== b.metric ? a.metric.localeCompare(b.metric) : a.currency.localeCompare(b.currency))));
    return { cutoffDate, dates, tableRows };
  }

  function renderAccessibleDueCalendar(container, config) {
    const lang = config.lang || "zh";
    const t = (key, fallback) => (i18n.t ? i18n.t(lang, key, fallback) : (fallback || key));
    const esc = reports.escapeHtml || (v => String(v == null ? "" : v));
    const viewMode = config.viewMode || "chart";
    const model = buildDueCalendarModel(config.series || [], lang);
    const cardId = config.id || ("cal-" + Math.random().toString(36).slice(2, 8));
    const tableRegionId = cardId + "-table";
    const canvasRegionId = cardId + "-canvas";

    container.replaceChildren();

    const toolbar = document.createElement("div");
    toolbar.className = "hwe-chart-toolbar";
    toolbar.setAttribute("role", "toolbar");
    toolbar.setAttribute("aria-label", config.title || "");

    const toggleGroup = document.createElement("div");
    toggleGroup.className = "hwe-segmented";
    toggleGroup.setAttribute("role", "group");

    const chartBtn = document.createElement("button");
    chartBtn.type = "button";
    chartBtn.className = "hwe-seg-btn" + (viewMode === "chart" ? " active" : "");
    chartBtn.textContent = t("action.view_calendar");
    chartBtn.setAttribute("aria-pressed", String(viewMode === "chart"));
    chartBtn.setAttribute("aria-controls", canvasRegionId);
    chartBtn.dataset.chartToggle = "chart";

    const tableBtn = document.createElement("button");
    tableBtn.type = "button";
    tableBtn.className = "hwe-seg-btn" + (viewMode === "table" ? " active" : "");
    tableBtn.textContent = t("action.view_table");
    tableBtn.setAttribute("aria-pressed", String(viewMode === "table"));
    tableBtn.setAttribute("aria-controls", tableRegionId);
    tableBtn.dataset.chartToggle = "table";

    toggleGroup.append(chartBtn, tableBtn);
    toolbar.append(toggleGroup);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "hwe-chart-actions";
    const drillable = (config.series || []).filter(s => s.result && s.result.snapshot);
    for (const item of drillable) {
      if (typeof config.onDrill === "function") {
        const dBtn = document.createElement("button");
        dBtn.type = "button";
        dBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        dBtn.textContent = t("action.drill") + ": " + t(item.labelKey, item.metric);
        dBtn.dataset.drillMetric = item.metric;
        dBtn.onclick = () => config.onDrill(item.metric, item.result);
        actionsWrap.append(dBtn);
      }
      if (typeof config.onExport === "function") {
        const eBtn = document.createElement("button");
        eBtn.type = "button";
        eBtn.className = "hwe-btn hwe-btn-ghost hwe-btn-sm";
        eBtn.textContent = t("action.export") + ": " + t(item.labelKey, item.metric);
        eBtn.dataset.exportMetric = item.metric;
        eBtn.onclick = () => config.onExport(item.metric, item.result.snapshot.snapshot_id);
        actionsWrap.append(eBtn);
      }
    }
    toolbar.append(actionsWrap);
    container.append(toolbar);

    const calPanel = document.createElement("div");
    calPanel.id = canvasRegionId;
    calPanel.className = "hwe-due-calendar";
    if (viewMode !== "chart") calPanel.hidden = true;

    const note = document.createElement("div");
    note.className = "hwe-policy-note";
    note.textContent = t("meta.due_cutoff_note") + (model.cutoffDate ? " (" + t("meta.cutoff_date") + ": " + model.cutoffDate + ")" : "");
    calPanel.append(note);

    const grid = document.createElement("div");
    grid.className = "hwe-due-grid";
    for (const day of model.dates) {
      const card = document.createElement("article");
      card.className = "hwe-due-day-card hwe-due-" + day.dueStatusKey;
      card.dataset.dueDate = day.dueDate;
      card.dataset.dueStatus = day.dueStatusKey;

      const head = document.createElement("div");
      head.className = "hwe-due-day-head";
      head.innerHTML =
        "<strong>" + esc(day.dueDate) + "</strong>" +
        "<span class=\"hwe-pill hwe-due-pill-" + esc(day.dueStatusKey) + "\">" + esc(day.dueStatusLabel) + "</span>";
      card.append(head);

      const list = document.createElement("ul");
      list.className = "hwe-due-entries";
      for (const entry of day.entries) {
        const isNeg = String(entry.value).startsWith("-");
        const li = document.createElement("li");
        li.dataset.metric = entry.metric;
        li.innerHTML =
          "<span><i class=\"hwe-swatch\" style=\"background:" + esc(entry.color) + "\"></i>" + esc(entry.direction) + "</span>" +
          "<strong class=\"" + (isNeg ? "hwe-num-neg" : "") + "\">" + esc(entry.value) + " " + esc(entry.currency) + "</strong>";
        list.append(li);
      }
      card.append(list);
      grid.append(card);
    }
    calPanel.append(grid);

    const tablePanel = document.createElement("div");
    tablePanel.id = tableRegionId;
    tablePanel.className = "hwe-table-wrap hwe-equiv-table-wrap";
    tablePanel.setAttribute("tabindex", "0");
    tablePanel.setAttribute("role", "region");
    tablePanel.setAttribute("aria-label", t("table.caption.calendar"));
    if (viewMode !== "table") tablePanel.hidden = true;

    const eqTable = document.createElement("table");
    eqTable.className = "hwe-table hwe-equiv-table";
    eqTable.innerHTML =
      "<caption>" + esc(config.title || t("table.caption.calendar")) + "</caption>" +
      "<thead><tr>" +
      "<th scope=\"col\">" + esc(t("col.direction")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.due_date")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.due_status")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.value")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.currency")) + "</th>" +
      "<th scope=\"col\">" + esc(t("col.action")) + "</th>" +
      "</tr></thead><tbody></tbody>";
    const eqBody = eqTable.querySelector("tbody");
    for (const row of model.tableRows) {
      const tr = document.createElement("tr");
      tr.dataset.metric = row.metric;
      tr.dataset.dueDate = row.dueDate;
      const isNeg = String(row.value).startsWith("-");
      tr.innerHTML =
        "<td>" + esc(row.direction) + "</td>" +
        "<td>" + esc(row.dueDate) + "</td>" +
        "<td>" + esc(row.dueStatusLabel) + "</td>" +
        "<td class=\"hwe-num" + (isNeg ? " hwe-num-neg" : "") + "\">" + esc(row.value) + "</td>" +
        "<td>" + esc(row.currency) + "</td>" +
        "<td></td>";
      if (row.snapshot && typeof config.onDrill === "function") {
        const dBtn = document.createElement("button");
        dBtn.type = "button";
        dBtn.className = "hwe-link-btn";
        dBtn.textContent = t("action.drill");
        dBtn.dataset.drillMetric = row.metric;
        dBtn.onclick = () => config.onDrill(row.metric, { snapshot: row.snapshot });
        tr.lastElementChild.append(dBtn);
      } else {
        tr.lastElementChild.textContent = "—";
      }
      eqBody.append(tr);
    }
    tablePanel.append(eqTable);
    container.append(calPanel, tablePanel);

    function setMode(nextMode) {
      const showChart = nextMode === "chart";
      calPanel.hidden = !showChart;
      tablePanel.hidden = showChart;
      chartBtn.classList.toggle("active", showChart);
      tableBtn.classList.toggle("active", !showChart);
      chartBtn.setAttribute("aria-pressed", String(showChart));
      tableBtn.setAttribute("aria-pressed", String(!showChart));
      if (typeof config.onViewModeChange === "function") config.onViewModeChange(nextMode);
    }
    chartBtn.onclick = () => setMode("chart");
    tableBtn.onclick = () => setMode("table");

    return { model, setMode, destroy: function () {} };
  }

  const api = {
    getFrappeChartCtor,
    buildSeriesModel,
    buildFunnelModel,
    buildCategoryModel,
    buildMultiMetricCategoryModel,
    buildStockHeatmapModel,
    buildDueCalendarModel,
    renderAccessibleChart,
    renderAccessibleFunnel,
    renderAccessibleCategoryChart,
    renderAccessibleMultiCategoryChart,
    renderAccessibleStockHeatmap,
    renderAccessibleDueCalendar
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.hardware_expansion_charts = api;
})(typeof globalThis !== "undefined" ? globalThis : window);
