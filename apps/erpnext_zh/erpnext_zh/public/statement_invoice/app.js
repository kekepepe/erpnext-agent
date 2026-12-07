(() => {
  "use strict";
  const TEXT = {
    workbench: ["返回工作台", "Back to Workbench"],
    history: ["历史批次", "Batch History"],
    profiles: ["方案配置", "Profile Settings"],
    switchLanguage: ["切换英文", "Switch to Chinese"],
    newBatch: ["创建批次", "New Batch"],
    profile: ["解析方案", "Conversion Profile"],
    prefix: ["发票编号前缀", "Invoice Number Prefix"],
    date: ["发票日期（年月日，共八位）", "Invoice Date (YYYYMMDD)"],
    tag: ["文件名前缀", "File Name Prefix"],
    statement: ["对账单表格", "Statement Workbook"],
    orders: ["原始订单或压缩包", "Original Orders or ZIP Archive"],
    template: ["发票模板表格", "Invoice Template Workbook"],
    pick: ["选择文件", "Choose Files"],
    skip: ["重跑时复用已通过的表格", "Reuse passing workbooks on rerun"],
    dual: ["启用双引擎复核", "Use Independent Verification"],
    dualUnavailable: ["当前环境仅支持单引擎核对。", "Only single-engine verification is available."],
    start: ["开始批量转换", "Start Conversion"],
    results: ["转换结果", "Conversion Results"],
    search: ["搜索采购单号、客户或发票号", "Search by order, customer, or invoice"],
    zip: ["下载整批压缩包", "Download Batch ZIP"],
    report: ["导出核对清单", "Export Reconciliation Report"],
    rerun: ["补传订单并重跑", "Upload Orders and Rerun"],
    delete: ["删除批次", "Delete Batch"],
    deleteQuestion: ["确定删除该批次及其全部文件？", "Delete this batch and all its files?"],
    close: ["关闭", "Close"],
    previous: ["上一页", "Previous"],
    next: ["下一页", "Next"],
    rules: ["规则配置", "Rule Configuration"],
    defaultTemplate: ["默认模板", "Default Template"],
    active: ["启用方案", "Enable Profile"],
    save: ["保存方案", "Save Profile"],
    saved: ["方案已保存。", "Profile saved."],
    required: ["请上传对账单、订单和所需模板。", "Provide the statement, orders, and required template."],
    invalidFiles: ["请检查文件格式、数量和大小。", "Check the file formats, count, and sizes."],
    requestError: ["操作未完成。请检查登录状态、权限和文件后重试。", "Check your session, permissions, and files, then retry."],
    progressError: ["读取进度失败，稍后自动重试。", "Progress is unavailable. Retrying shortly."],
    languageError: ["切换语言失败，请稍后重试。", "Language change failed. Try again later."],
    noTemplate: ["方案暂无默认模板", "No Default Template"],
    hasTemplate: ["可沿用方案模板", "Default Template Available"],
    noFiles: ["拖放文件到此处", "Drop Files Here"],
    fileCount: ["份文件", "files"],
    megabytes: ["兆字节", "MB"],
    newProfile: ["从示例新建", "New from Example"],
    none: ["暂无记录", "No Records"],
    sequence: ["账单序号", "Sequence"],
    po: ["采购单号", "Purchase Order"],
    vessel: ["客户或船名", "Customer or Vessel"],
    invoice: ["发票号", "Invoice"],
    lines: ["明细行", "Lines"],
    statementTotal: ["对账单金额", "Statement Total"],
    pdfTotal: ["原单金额", "Source Total"],
    xlsxTotal: ["表格金额", "Workbook Total"],
    status: ["状态", "Status"],
    verification: ["独立复核", "Independent Check"],
    notes: ["差异说明", "Findings"],
    download: ["下载", "Download"],
    total: ["全部", "All"],
    OK: ["通过", "Passed"],
    CHECK_REQUIRED: ["需人工复核", "Review Required"],
    SKIPPED: ["解析失败", "Parse Failed"],
    MISSING_PDF: ["缺少原单", "Missing Source"],
    SKIPPED_NOT_IN_STATEMENT: ["账单外原单", "Outside Statement"],
    PASSED: ["通过", "Passed"],
    DIFF: ["有差异", "Differences"],
    queued: ["等待处理", "Queued"],
    running: ["正在处理", "Processing"],
    statementStage: ["解析对账单", "Reading Statement"],
    ordersStage: ["解析原单、生成和核对表格", "Converting and Checking Orders"],
    package: ["打包文件", "Packaging Results"],
    completed: ["转换完成", "Completed"],
    completed_with_warnings: ["转换完成，有待核对项", "Completed with Findings"],
    failed: ["转换失败，请核对批次文件后重试。", "Conversion failed. Check the batch files and retry."],
    blankSequences: ["空白序号", "Blank Sequences"],
    reused: ["复用表格数", "Workbooks Reused"],
    dualDifferences: ["独立复核差异数", "Independent Check Differences"],
    PDF_TOTAL: ["原单明细和总额不一致", "Source lines and totals differ"],
    XLSX_TOTAL: ["生成表格的单号或金额不一致", "Workbook order number or total differs"],
    XLSX_UNSAFE: ["表格有公式或错误值", "Workbook contains formulas or errors"],
    STATEMENT_TOTAL: ["对账单金额与原单不一致", "Statement and source totals differ"],
    VESSEL_MISMATCH: ["客户或船名不一致", "Customer or vessel differs"],
    LINE_ARITHMETIC: ["明细算术核对不一致", "Line arithmetic differs"],
    INDEPENDENT_DIFF: ["独立复核存在差异", "Independent verification found differences"],
    NO_SPLIT_AMOUNT: ["无单笔拆分金额", "No Individual Split Amount"],
    DUPLICATE_PDF: ["同一采购单匹配多份原单", "Multiple source files matched this order"],
    PO_MISMATCH: ["文件名与原单正文单号不一致", "Filename and source order number differ"],
    VESSEL_MISSING: ["原单缺少客户或船名", "No source customer or vessel found"],
    TOTAL_MISSING: ["原单缺少总额", "No source total found"],
    INVALID_PDF: ["原单文件无法读取", "Unreadable source file"],
    PAGE_LIMIT: ["原单超出解析容量", "Source exceeds parsing limits"],
    PDF_PARSE: ["原单版式或文字无法解析", "The source layout or text could not be read"],
  };
  const $ = id => document.getElementById(id);
  const isEn = () => document.documentElement.lang === "en";
  const t = key => TEXT[key]?.[Number(isEn())] || TEXT.requestError[Number(isEn())];
  const base = "/api/business/v1/statement-invoices";
  const token = document.querySelector("meta[name=csrf-token]").content;
  const statuses = ["total", "OK", "CHECK_REQUIRED", "SKIPPED", "MISSING_PDF", "SKIPPED_NOT_IN_STATEMENT"];
  const columns = ["sequence", "po", "vessel", "invoice", "lines", "statementTotal", "pdfTotal", "xlsxTotal",
    "status", "verification", "notes", "download"];
  const files = {};
  const state = { id: null, filter: "", page: 1, historyPage: 1, epoch: 0, timer: null, batch: null, options: null };
  const create = $("create");
  const profiles = $("profileForm");

  async function request(path, { method = "GET", body, key, raw = false } = {}) {
    const headers = { "X-Frappe-CSRF-Token": token, "X-UI-Lang": document.documentElement.lang };
    if (key) headers["Idempotency-Key"] = key;
    const response = await fetch(raw ? path : base + path, { method, body, headers, credentials: "same-origin" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error?.message || "");
    return raw ? payload.message : payload.data;
  }

  function notice(message = "") {
    $("notice").textContent = message;
    $("notice").hidden = !message;
  }

  function feedback(container, message) {
    if (!container || container.tagName !== "DIALOG" || !container.open) return notice(message);
    let line = container.querySelector(".notice");
    if (!line) {
      line = document.createElement("p");
      line.className = "notice";
      line.setAttribute("role", "alert");
      container.querySelector(".heading").after(line);
    }
    line.textContent = message;
    line.hidden = !message;
  }

  function translate() {
    document.title = isEn() ? "Statement Invoice Converter" : "对账单转表格";
    document.querySelector("h1").textContent = document.title;
    document.querySelectorAll("[data-t]").forEach(el => { el.textContent = t(el.dataset.t); });
    document.querySelectorAll("[data-placeholder]").forEach(el => { el.placeholder = t(el.dataset.placeholder); });
    document.querySelectorAll("[data-aria]").forEach(el => el.setAttribute("aria-label", t(el.dataset.aria)));
    $("columns").replaceChildren(...columns.map(key => {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = t(key);
      return th;
    }));
  }

  function fileSummary(zone) {
    const selected = files[zone.dataset.drop] || [];
    const size = selected.reduce((sum, file) => sum + file.size, 0);
    zone.querySelector("output").textContent = selected.length
      ? `${selected.length} ${t("fileCount")} · ${(size / 1048576).toFixed(2)} ${t("megabytes")}`
      : t("noFiles");
  }

  function wireDrop(zone) {
    const id = zone.dataset.drop;
    const picker = $(id);
    function select(list) {
      const all = Array.from(list);
      const orders = ["pdfs", "replacement"].includes(id);
      const zip = all.length === 1 && /\.zip$/i.test(all[0].name);
      const validOrders = zip || all.every(file => /\.pdf$/i.test(file.name) && file.size <= state.options?.maxPdfBytes);
      const valid = state.options && (orders ? all.length <= state.options.maxPdfs && validOrders
        : all.length <= 1 && all.every(file => /\.xlsx$/i.test(file.name) && file.size <= state.options.maxXlsxBytes));
      if (!valid || all.some(file => !file.size) || all.reduce((sum, file) => sum + file.size, 0) > state.options.maxUploadBytes) {
        feedback(zone.closest("dialog"), t("invalidFiles"));
        return;
      }
      files[id] = all;
      const form = zone.closest("form");
      if (form) form.dataset.requestKey = "";
      feedback(zone.closest("dialog"), "");
      fileSummary(zone);
    }
    picker.addEventListener("change", () => { select(picker.files); picker.value = ""; });
    zone.querySelector(".pick").addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); picker.click(); }
    });
    zone.addEventListener("dragover", event => { event.preventDefault(); zone.classList.add("drag"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
    zone.addEventListener("drop", event => {
      event.preventDefault();
      zone.classList.remove("drag");
      select(event.dataTransfer.files);
    });
    fileSummary(zone);
  }

  function refreshOptions() {
    const select = create.elements.profileId;
    const previous = select.value;
    select.replaceChildren(...state.options.profiles.map(item => new Option(isEn() ? item.nameEn : item.name, item.profileId)));
    select.onchange = () => {
      const selected = state.options.profiles.find(profile => profile.profileId === select.value);
      $("templateHint").textContent = selected ? t(selected.hasTemplate ? "hasTemplate" : "noTemplate") : "";
    };
    if (state.options.profiles.some(item => item.profileId === previous)) select.value = previous;
    select.onchange();
    $("submit").disabled = !state.options.profiles.length;
    $("manage").hidden = !state.options.canManageProfiles;
    create.elements.enableDualVerify.disabled = !state.options.pdftotextAvailable;
    $("dualHint").hidden = state.options.pdftotextAvailable;
  }

  async function submit(form, handler) {
    const button = form.querySelector(".primary");
    if (button.disabled) return;
    button.disabled = true;
    feedback(form.closest("dialog"), "");
    try {
      await handler();
      form.dataset.requestKey = "";
    } catch (error) {
      const value = error.message || "";
      const localized = isEn() ? !/[\u4e00-\u9fff]/.test(value) : !/[A-Za-z]/.test(value);
      feedback(form.closest("dialog"), value && localized ? value : t("requestError"));
    } finally {
      button.disabled = false;
    }
  }

  function addUploads(formData, ids) {
    for (const id of ids) {
      for (const file of files[id] || []) formData.append(id === "replacement" ? "pdfs" : id === "defaultTemplate" ? "template" : id, file);
    }
  }

  function requestKey(form) {
    return form.dataset.requestKey ||= crypto.randomUUID();
  }

  function renderResult(batch) {
    const active = ["queued", "running"].includes(batch.status);
    const path = base + "/batches/" + encodeURIComponent(batch.batchId);
    $("results").hidden = false;
    $("batchLabel").textContent = `${batch.invoiceDate} · ${batch.batchTag}`;
    const stageKeys = {statement: "statementStage", orders: "ordersStage", package: "package", queued: "queued"};
    $("stage").textContent = active ? t(stageKeys[batch.progressStage] || batch.status) : t(batch.status);
    const progress = $("progress");
    progress.max = batch.progressTotal || 1;
    if (active && !batch.progressTotal) progress.removeAttribute("value");
    else progress.value = batch.progressDone || 0;
    $("download").href = path + "/download/zip";
    $("report").href = path + "/download/report";
    $("download").hidden = $("report").hidden = !batch.zipReady;
    $("rerun").hidden = $("delete").hidden = !batch.canChange || active;
    const summary = batch.summary;
    const notes = [];
    if (summary.blankSequences?.length) notes.push(`${t("blankSequences")} · ${summary.blankSequences.join(", ")}`);
    if (summary.reused) notes.push(`${t("reused")} · ${summary.reused}`);
    if (summary.dualDifferences) notes.push(`${t("dualDifferences")} · ${summary.dualDifferences}`);
    if (summary.dualUnavailable) notes.push(t("dualUnavailable"));
    $("summaryNotes").textContent = notes.join("  |  ");
    $("summaryNotes").hidden = notes.length === 0;
    $("stats").replaceChildren(...statuses.map(status => {
      const button = document.createElement("button");
      const key = status === "total" ? "" : status;
      button.setAttribute("aria-pressed", String(key === state.filter));
      button.textContent = t(status);
      const count = document.createElement("b");
      count.textContent = summary[status] ?? 0;
      button.append(count);
      button.onclick = () => { state.filter = key; state.page = 1; loadBatch(); };
      return button;
    }));
    const rows = batch.items.map(item => {
      const row = document.createElement("tr");
      const values = [item.statement_sequence, item.po_no, item.vessel, item.invoice_no, item.line_count,
        item.statement_total, item.pdf_total, item.xlsx_total, t(item.status),
        item.dual_verify_status === "SKIPPED" ? "—" : t(item.dual_verify_status), item.notes.map(t).join(" · ")];
      for (const value of values) row.insertCell().textContent = value ?? "—";
      row.cells[8].className = "badge " + item.status;
      const download = row.insertCell();
      if (item.output_filename) {
        const link = document.createElement("a");
        link.href = path + "/download/file/" + encodeURIComponent(item.output_filename);
        link.textContent = t("download");
        download.append(link);
      }
      return row;
    });
    if (!rows.length) {
      const row = document.createElement("tr");
      const cell = row.insertCell();
      cell.colSpan = columns.length;
      cell.textContent = t("none");
      rows.push(row);
    }
    $("items").replaceChildren(...rows);
    $("page").textContent = state.page;
    $("prior").disabled = state.page === 1;
    $("next").disabled = !batch.hasMore;
  }

  async function loadBatch() {
    clearTimeout(state.timer);
    const version = ++state.epoch;
    const q = new URLSearchParams({page: state.page, q: $("query").value.trim()});
    if (state.filter) q.set("status", state.filter);
    try {
      const data = await request(`/batches/${encodeURIComponent(state.id)}?${q}`);
      if (version !== state.epoch) return;
      if ($("notice").textContent === t("progressError")) notice();
      state.batch = data;
      renderResult(data);
      if (["queued", "running"].includes(data.status)) state.timer = setTimeout(loadBatch, 1500);
    } catch {
      if (version !== state.epoch) return;
      if (["queued", "running"].includes(state.batch?.status)) {
        notice(t("progressError"));
        state.timer = setTimeout(loadBatch, 3000);
      } else notice(t("requestError"));
    }
  }

  function openBatch(id) {
    state.id = id;
    state.batch = {status: "queued"};
    state.filter = "";
    state.page = 1;
    $("query").value = "";
    loadBatch();
  }

  async function history() {
    const dialog = $("historyDialog");
    if (!dialog.open) dialog.showModal();
    try {
      const data = await request(`/batches?page=${state.historyPage}&pageSize=10`);
      const buttons = data.batches.map(batch => {
        const button = document.createElement("button");
        button.textContent = `${batch.createdAt.slice(0, 16)} · ${batch.batchTag} · ${t(batch.status)}`;
        button.onclick = () => { dialog.close(); openBatch(batch.batchId); };
        return button;
      });
      $("historyList").replaceChildren(...(buttons.length ? buttons : [document.createTextNode(t("none"))]));
      $("historyPrior").disabled = state.historyPage === 1;
      $("historyNext").disabled = !data.hasMore;
    } catch {
      feedback(dialog, t("requestError"));
    }
  }

  async function openProfiles() {
    const dialog = $("profileDialog");
    try {
      const data = await request("/profiles");
      const select = $("profileSelect");
      const getName = row => isEn() ? row.nameEn : row.name;
      select.replaceChildren(...data.map(row => new Option(getName(row), row.profileId)));
      select.append(new Option(t("newProfile"), ""));
      select.onchange = () => {
        const row = data.find(item => item.profileId === select.value);
        const config = structuredClone((row || data[0]).config);
        if (!row) config.profileId = "";
        profiles.elements.config.value = JSON.stringify(config, null, 2);
        profiles.elements.isActive.checked = row?.isActive ?? true;
        files.defaultTemplate = [];
        fileSummary(dialog.querySelector(".drop"));
      };
      select.onchange();
      feedback(dialog, "");
      dialog.showModal();
    } catch {
      notice(t("requestError"));
    }
  }

  create.onsubmit = event => {
    event.preventDefault();
    submit(create, async () => {
      const selection = state.options.profiles.find(p => p.profileId === create.elements.profileId.value);
      if (!files.statement?.length || !files.pdfs?.length || !(selection?.hasTemplate || files.template?.length)) {
        return notice(t("required"));
      }
      const body = new FormData(create);
      body.set("skipExisting", String(create.elements.skipExisting.checked));
      body.set("enableDualVerify", String(create.elements.enableDualVerify.checked));
      addUploads(body, ["statement", "pdfs", "template"]);
      const result = await request("/batches", {method: "POST", body, key: requestKey(create)});
      openBatch(result.batchId);
    });
  };

  $("rerunForm").onsubmit = event => {
    event.preventDefault();
    submit(event.currentTarget, async () => {
      if (!files.replacement?.length) return feedback($("rerunDialog"), t("invalidFiles"));
      const form = $("rerunForm");
      const body = new FormData();
      body.set("skipExisting", String(form.elements.skipExisting.checked));
      addUploads(body, ["replacement"]);
      const result = await request(`/batches/${encodeURIComponent(state.id)}/rerun`, {method: "POST", body, key: requestKey(form)});
      $("rerunDialog").close();
      openBatch(result.batchId);
    });
  };

  profiles.onsubmit = event => {
    event.preventDefault();
    submit(profiles, async () => {
      const body = new FormData(profiles);
      body.set("isActive", String(profiles.elements.isActive.checked));
      addUploads(body, ["defaultTemplate"]);
      await request("/profiles", {method: "PUT", body});
      $("profileDialog").close();
      state.options = await request("/options");
      refreshOptions();
      notice(t("saved"));
    });
  };

  $("delete").onclick = async () => {
    if (!window.confirm(t("deleteQuestion"))) return;
    try {
      await request(`/batches/${encodeURIComponent(state.id)}`, {method: "DELETE"});
      state.epoch++;
      clearTimeout(state.timer);
      state.id = null;
      state.batch = null;
      $("results").hidden = true;
    } catch {
      notice(t("requestError"));
    }
  };
  $("language").onclick = async () => {
    const lang = isEn() ? "zh" : "en";
    try {
      const data = await request("/api/method/erpnext_zh.workbench.set_language", {method: "POST",
        body: new URLSearchParams({lang}), raw: true});
      document.documentElement.lang = data.html_lang;
      try { localStorage.setItem("hw_ui_lang", data.html_lang); } catch { /* storage unavailable */ }
      translate();
      if (state.options) refreshOptions();
      document.querySelectorAll(".drop").forEach(fileSummary);
      if (state.batch?.items) renderResult(state.batch);
      notice();
    } catch {
      notice(t("languageError"));
    }
  };

  $("prior").onclick = () => { state.page--; loadBatch(); };
  $("next").onclick = () => { state.page++; loadBatch(); };
  $("query").oninput = () => { state.page = 1; loadBatch(); };
  $("history").onclick = () => { state.historyPage = 1; history(); };
  $("historyPrior").onclick = () => { state.historyPage--; history(); };
  $("historyNext").onclick = () => { state.historyPage++; history(); };
  $("manage").onclick = openProfiles;
  $("rerun").onclick = () => {
    files.replacement = [];
    $("rerunForm").dataset.requestKey = "";
    fileSummary($("rerunDialog").querySelector(".drop"));
    feedback($("rerunDialog"), "");
    $("rerunDialog").showModal();
  };
  document.querySelectorAll("[data-close]").forEach(btn => btn.onclick = () => btn.closest("dialog").close());
  document.querySelectorAll("form").forEach(form => form.addEventListener("change", () => { form.dataset.requestKey = ""; }));
  translate();
  document.querySelectorAll(".drop").forEach(wireDrop);
  const today = new Date();
  const ymd = `${today.getFullYear()}${String(today.getMonth() + 1).padStart(2, "0")}${String(today.getDate()).padStart(2, "0")}`;
  create.elements.invoiceDate.value = ymd;
  create.elements.invoicePrefix.value = ymd.slice(0, 6);
  create.elements.batchTag.value = ymd.slice(4, 6);
  request("/options").then(options => {
    state.options = options;
    create.elements.enableDualVerify.checked = options.pdftotextAvailable;
    refreshOptions();
  }).catch(() => notice(t("requestError")));
})();
