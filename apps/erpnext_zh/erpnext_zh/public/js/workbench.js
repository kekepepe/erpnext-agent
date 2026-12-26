/* Native Desk extension: no business writes, role simulation or content replacement. */
(() => {
  const isEn = () => String(frappe.boot?.lang || "zh").toLowerCase().startsWith("en");
  const T = (zh, en) => (isEn() ? en : zh);
  const syncHtmlLang = () => {
    const htmlLang = isEn() ? "en" : "zh-CN";
    document.documentElement.lang = htmlLang;
    try { localStorage.setItem("hw_ui_lang", htmlLang); } catch { /* ignore */ }
  };
  syncHtmlLang();
  if (!isEn() && frappe._messages) {
    frappe._messages["Product Inventory"] = "库存状况表－商品库存";
    frappe._messages["hardware-inventory"] = "商品库存";
  }

  const escape = value => frappe.utils.escape_html(String(value ?? ""));
  const state = {context: null, pending: null};
  const disabled = () => sessionStorage.getItem("hardware-workbench-off") === "1";

  async function switchLanguage() {
    const target = isEn() ? "zh" : "en";
    const targetHtmlLang = target === "en" ? "en" : "zh-CN";
    try {
      await frappe.call({method: "erpnext_zh.workbench.set_language", args: {lang: target}});
      document.documentElement.lang = targetHtmlLang;
      try { localStorage.setItem("hw_ui_lang", targetHtmlLang); } catch { /* ignore */ }
      window.location.reload();
    } catch {
      frappe.msgprint(T("切换界面语言失败，请稍后重试。", "Failed to switch language. Please try again."));
    }
  }

  function context(force = false) {
    if (force) state.context = null;
    if (state.context) return Promise.resolve(state.context);
    if (!state.pending) {
      state.pending = Promise.resolve(frappe.call({method: "erpnext_zh.workbench.get_context"}))
        .then(r => state.context = r.message).finally(() => state.pending = null);
    }
    return state.pending;
  }
  function navigate(action) {
    if (frappe.get_route()[0] === "Form" && window.cur_frm?.is_dirty()) {
      return new Promise(resolve => frappe.confirm(
        T("有尚未保存的修改。确定放弃修改并离开？", "You have unsaved changes. Discard changes and leave?"),
        () => resolve(action()),
        () => resolve(false)
      ));
    }
    return action();
  }
  async function applyListFilters(list, item) {
    const entries = Object.entries(item.filters || {});
    const managedFields = new Set(
      (state.context?.groups || [])
        .flatMap(g => g.items)
        .filter(i => i.doctype === item.doctype)
        .flatMap(i => Object.keys(i.filters || {}))
    );
    if (list.filter_area) {
      list.filter_area.trigger_refresh = false;
      try {
        for (const field of managedFields) {
          const ctrl = list.page?.fields_dict?.[field];
          if (ctrl) await ctrl.set_value("");
          await list.filter_area.remove(field);
        }
        if (entries.length) {
          await list.filter_area.set(entries.map(([field, value]) => [item.doctype, field, "=", value]));
        }
      } finally {
        list.filter_area.trigger_refresh = true;
      }
    }
    list.start = 0;
    await list.refresh();
    sync_list(list);
  }
  function go(item) {
    return navigate(() => {
      state.selected = item.id;
      if (item.route) return window.location.assign(item.route);
      if (item.page) return frappe.set_route(item.page);
      if (item.report) return frappe.set_route("query-report", item.report);
      if (item.single) return frappe.set_route("Form", item.doctype, item.doctype);
      const route = frappe.get_route();
      if (route[0] === "List" && route[1] === item.doctype && window.cur_list?.doctype === item.doctype) {
        return applyListFilters(window.cur_list, item);
      }
      frappe.route_options = Object.assign({}, item.filters || {});
      return frappe.set_route("List", item.doctype, "List");
    });
  }
  function shell(data) {
    syncHtmlLang();
    document.querySelector(".hw-nav")?.remove();
    document.querySelector(".hw-toggle")?.remove();
    document.body.classList.toggle("hw-enabled", !disabled());
    const toggle = document.createElement("button");
    toggle.className = "hw-toggle";
    toggle.textContent = disabled() ? T("业务工作台", "Workbench") : T("业务导航", "Navigation");
    toggle.onclick = () => {
      if (disabled()) {sessionStorage.removeItem("hardware-workbench-off"); shell(data); frappe.set_route("hardware-workbench");}
      else document.body.classList.toggle("hw-menu-open");
    };
    document.body.append(toggle);
    if (disabled()) return;
    const nav = document.createElement("nav");
    nav.className = "hw-nav"; nav.setAttribute("aria-label", T("业务导航", "Business Navigation"));
    nav.innerHTML = `<div class="hw-brand"><b>${escape(T("五金业务工作台", "Hardware Workbench"))}</b><small>${escape(T("采购 · 库存 · 销售 · 收付款", "Purchase · Stock · Sales · Payments"))}</small></div><button class="hw-home">${escape(T("工作台", "Workbench"))}</button>`;
    const tools = document.createElement("button");
    tools.textContent = T("资料工具", "Data Tools");
    tools.onclick = () => {navigate(() => frappe.set_route("hardware-data-tools")); document.body.classList.remove("hw-menu-open");};
    nav.append(tools);
    nav.querySelector(".hw-home").onclick = () => {navigate(() => frappe.set_route("hardware-workbench")); document.body.classList.remove("hw-menu-open");};
    data.groups.forEach(group => {
      const section = document.createElement("details"); section.dataset.group = group.id;
      const title = document.createElement("summary"); title.textContent = group.label; section.append(title);
      group.items.forEach(item => {
        const button = document.createElement("button"); button.textContent = item.label;
        button.dataset.item = item.id;
        button.onclick = () => {go(item); document.body.classList.remove("hw-menu-open"); highlight();};
        section.append(button);
      });
      nav.append(section);
    });
    const langBtn = document.createElement("button");
    langBtn.className = "hw-lang-toggle";
    langBtn.textContent = T("切换英文", "Switch to Chinese");
    langBtn.onclick = () => switchLanguage();
    nav.append(langBtn);

    const fallback = document.createElement("button");
    fallback.className = "hw-fallback";
    fallback.textContent = T("返回原生导航", "Standard Navigation");
    fallback.onclick = () => {sessionStorage.setItem("hardware-workbench-off", "1"); document.body.classList.remove("hw-menu-open"); shell(data);};
    nav.append(fallback); document.body.append(nav);
    const route = frappe.get_route();
    if (route[0] === "List" && window.cur_list?.doctype === route[1] && window.cur_list.filter_area) sync_list(window.cur_list);
    else if (route[0] === "Form" && window.cur_frm?.doctype === route[1]) sync_form(window.cur_frm);
    else highlight();
  }
  function highlight() {
    const route = frappe.get_route();
    const matches = state.context?.groups.flatMap(g => g.items).filter(i =>
      i.page ? route[0] === i.page
        : i.report ? route[0] === "query-report" && route[1] === i.report
          : ["List", "Form"].includes(route[0]) && route[1] === i.doctype) || [];
    const selected = matches.find(i => i.id === state.selected) || (matches.length === 1 ? matches[0] : null);
    document.querySelectorAll(".hw-nav [data-item]").forEach(button => {
      const active = button.dataset.item === selected?.id;
      button.classList.toggle("active", active);
      if (active) {button.setAttribute("aria-current", "page"); button.parentElement.open = true;}
      else button.removeAttribute("aria-current");
    });
  }
  async function render(page) {
    syncHtmlLang();
    const host = page.main.get ? page.main.get(0) : page.main;
    host.classList.add("hw-page");
    host.innerHTML = `<div class="hw-state" role="status">${escape(T("正在读取业务工作台…", "Loading workbench..."))}</div>`;
    try {
      const data = await context(true); shell(data);
      const statusLabels = isEn() ? ["Draft", "Submitted", "Cancelled"] : ["草稿", "已提交", "已撤销"];
      const dashAccess = data.dashboard_access;
      const showDashboard = Boolean(dashAccess && dashAccess.enabled && dashAccess.scope && dashAccess.scope !== "none");
      host.innerHTML = `<section class="hw-intro"><div><h2>${escape(T("业务工作台", "Business Workbench"))}</h2><p>${escape(T("从左侧选择业务，或直接打开下方单据与报表。", "Choose a workflow from the sidebar, or open a document or report below."))}</p></div><span>${escape(T("当前账号：", "Current User: "))}${escape(data.user)}</span></section>
        ${showDashboard ? '<section class="hw-dashboard-host"></section>' : ""}
        <div class="hw-note">${escape(T("发票单据用于采购、销售记账，不代表已开具税务发票。退款请核对收付方向；退货从原单办理。", "Invoices record purchase or sales accounting and do not issue legal tax invoices. Verify payment direction for refunds and process returns from the source document."))}</div>
        <section class="hw-actions"></section><section class="hw-grid"></section>
        <section class="hw-recent"><h3>${escape(T("近期修改的单据", "Recently Modified Documents"))}</h3><p>${escape(T("仅显示当前账号有权查看的记录，按修改时间排序。", "Shows only records you are permitted to view, ordered by modification time."))}</p><div class="hw-table-wrap"><table><thead><tr><th>${escape(T("单据类型", "Document Type"))}</th><th>${escape(T("单据编号", "Document ID"))}</th><th>${escape(T("单据状态", "Status"))}</th><th>${escape(T("最后修改", "Last Modified"))}</th></tr></thead><tbody></tbody></table></div></section>`;
      if (showDashboard && window.hardware_dashboard && typeof window.hardware_dashboard.mount === "function") {
        const dashHost = host.querySelector(".hw-dashboard-host");
        if (dashHost) window.hardware_dashboard.mount(dashHost, data);
      }
      const tools = document.createElement("button");
      tools.className = "btn btn-default";
      tools.textContent = T("资料工具", "Data Tools");
      tools.onclick = () => frappe.set_route("hardware-data-tools");
      host.querySelector(".hw-actions").append(tools);
      if (data.can_view_actions) {
        const b = document.createElement("button"); b.className="btn btn-default";
        b.textContent = T("查看审批任务", "Approval Tasks");
        b.onclick=()=> {frappe.route_options={status:"Open"}; frappe.set_route("List","Workflow Action");};
        host.querySelector(".hw-actions").append(b);
      }
      if (!data.groups.length) host.querySelector(".hw-grid").textContent = T("当前账号暂无首版业务权限，请联系管理员。", "Your account has no business permissions assigned. Please contact an administrator.");
      data.groups.forEach(group => {
        const card = document.createElement("section"); card.className="hw-card";
        const h = document.createElement("h3"); h.textContent=group.label; card.append(h);
        group.items.forEach(item=> {
          const b=document.createElement("button"); b.textContent=item.label;
          b.onclick=()=>{go(item);}; card.append(b);
        }); host.querySelector(".hw-grid").append(card);
      });
      const tbody=host.querySelector("tbody");
      data.recent.forEach(doc=>{
        const tr=document.createElement("tr");
        tr.innerHTML=`<td>${escape(doc.label)}</td><td><button class="hw-doc">${escape(doc.name)}</button></td><td>${statusLabels[doc.docstatus] || "—"}</td><td>${escape(frappe.datetime.str_to_user(doc.modified))}</td>`;
        tr.querySelector("button").onclick=()=> {navigate(() => {state.selected=null; return frappe.set_route("Form",doc.doctype,doc.name);});}; tbody.append(tr);
      });
      if (!data.recent.length) tbody.innerHTML=`<tr><td colspan="4">${escape(T("暂无可查看的近期单据", "No recent documents available"))}</td></tr>`;
    } catch (error) {
      host.innerHTML=`<div class="hw-state" role="alert">${escape(T("工作台加载失败。请检查登录状态与权限后重试。", "Failed to load workbench. Check your login and permissions, then retry."))}</div>`;
      const retry=document.createElement("button"); retry.className="btn btn-default";
      retry.textContent = T("重新加载", "Reload");
      retry.onclick=()=>render(page); host.append(retry);
    }
  }
  function sync_list(list) {
    const candidates = state.context?.groups.flatMap(group => group.items).filter(item => item.doctype === list.doctype) || [];
    const matches = candidates.filter(item => Object.entries(item.filters || {}).every(([field, value]) =>
      list.filter_area.get().some(([dt, key, operator, actual]) => dt === list.doctype && key === field && operator === "=" && String(actual) === String(value))));
    state.selected = matches.length === 1 ? matches[0].id : null;
    highlight();
    window.hardware_data_tools?.listActions(list, candidates[0]);
  }
  function sync_form(frm) {
    const matches = state.context?.groups.flatMap(group => group.items).filter(item =>
      item.doctype === frm.doctype && Object.entries(item.filters || {}).every(([field,value]) => String(frm.doc[field] ?? 0) === String(value))) || [];
    state.selected = matches.length === 1 ? matches[0].id : null;
    highlight();
    window.hardware_data_tools?.formActions(frm, matches[0]);
  }
  window.hardware_workbench={render, sync_list, sync_form, context, go, switchLanguage};
  $(document).on("app_ready",()=>{
    syncHtmlLang();
    context().then(shell).catch(()=>{/* Native Desk remains usable if workbench loading fails. */});
    frappe.router.on("change", highlight);
    document.addEventListener("keydown",event=>{if(event.key==="Escape") document.body.classList.remove("hw-menu-open");});
  });
})();
