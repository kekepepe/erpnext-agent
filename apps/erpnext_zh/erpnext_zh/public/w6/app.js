/**
 * 五金进销存 · 出入库录单业务逻辑（支持统一中英文切换与动态 <html lang>）
 */
(function () {
  'use strict';

  const API_PREFIX = '/api/business/v1';
  const LANG_STORAGE_KEY = 'hw_ui_lang';

  const I18N = {
    'zh-CN': {
      pageTitle: '五金进销存 · 出入库录单',
      appHeading: '五金进销存 · 出入库录单',
      modeTabsAria: '出入库模式切换',
      tabPurchase: '采购入库',
      tabSales: '销售出库',
      switchLangBtn: '切换英文',
      statusNew: '新草稿',
      statusSaved: '已保存草稿',
      statusDirty: '有未保存修改',
      retryOptionsBtn: '重新加载录单选项',
      headerLegend: '单据基本信息',
      labelCompany: '所属公司',
      labelSupplier: '供应商',
      labelCustomer: '客户',
      labelPostingDate: '单据日期',
      toolbarTitle: '商品明细',
      sourceOrderAria: '选择已批准来源订单',
      applySourceOrderBtn: '引入待收发明细',
      addRowBtn: '添加行',
      scrollHint: '左右滑动可查看仓库、数量和操作。',
      tableRegionAria: '明细表格',
      colSeq: '序号',
      colProduct: '商品（名称 / 编码）',
      colSpec: '规格 / 型号',
      colUom: '单位',
      colWarehouse: '仓库',
      colQty: '数量',
      colOp: '操作',
      newDraftBtn: '新建草稿',
      backWorkbenchBtn: '返回工作台',
      demoNote: '合成演示 · 草稿在服务重启后清空',
      saveDraftBtn: '保存草稿',
      loadingDefault: '数据加载中…',
      loadingProcessing: '处理中…',
      loadingOptions: '正在加载录单选项…',
      loadingSaveNew: '正在保存新草稿…',
      loadingSaveUpdate: '正在更新草稿…',
      loadOptionsFailed: '录单选项加载失败，请重新加载。',
      selectCompany: '请选择公司',
      selectSupplier: '请选择供应商',
      selectCustomer: '请选择客户',
      selectProduct: '请选择商品',
      selectWarehouse: '选择仓库',
      loadingTextShort: '加载中',
      deleteRowBtn: '删除',
      noPermissionView: '无权限查看',
      noPermissionShort: '无权限',
      lockDefaultAction: '当前岗位无权操作此项。',
      lockViewField: '当前岗位无权查看此字段。',
      lockEditField: '当前岗位不可编辑此字段。',
      lockSaveDraft: '当前岗位仅可查看，无权保存草稿。',
      lockAddRow: '当前岗位不可新增商品行。',
      lockNewDraft: '当前岗位不可新建草稿。',
      lockRemoveRow: '当前岗位不可删除商品行。',
      lockViewProduct: '当前岗位无权查看商品。',
      lockEditProduct: '当前岗位不可编辑商品。',
      lockViewSpec: '当前岗位无权查看规格型号。',
      lockViewUom: '当前岗位无权查看单位。',
      lockViewWarehouse: '当前岗位无权查看仓库。',
      lockEditWarehouse: '当前岗位不可编辑仓库。',
      lockViewQty: '当前岗位无权查看数量。',
      lockEditQty: '当前岗位不可编辑数量。',
      maxRowsAlert: '一张草稿最多可录入 100 行。',
      confirmDiscard: '当前草稿有未保存的内容，确定离开吗？',
      confirmReplaceSource: '引入来源订单将替换当前明细行，确定继续吗？',
      errCompanyRequired: '所属公司不能为空',
      errSupplierRequired: '供应商不能为空',
      errCustomerRequired: '客户不能为空',
      errDateRequired: '单据日期不能为空',
      errLineRequired: '请至少添加一行商品明细',
      saveSuccess: '草稿已保存。',
      saveInterrupted: '保存响应中断，当前录入内容已保留。可再次保存重试。',
      conflictKeptSuffix: '当前录入内容已保留。',
      sourceOrderPoName: '采购订单',
      sourceOrderSoName: '销售订单'
    },
    en: {
      pageTitle: 'Hardware ERP · Stock Entry',
      appHeading: 'Hardware ERP · Stock Entry',
      modeTabsAria: 'Switch entry mode',
      tabPurchase: 'Purchase Receipt',
      tabSales: 'Sales Delivery',
      switchLangBtn: 'Switch to Chinese',
      statusNew: 'New Draft',
      statusSaved: 'Saved Draft',
      statusDirty: 'Unsaved Changes',
      retryOptionsBtn: 'Reload Entry Options',
      headerLegend: 'Document Header',
      labelCompany: 'Company',
      labelSupplier: 'Supplier',
      labelCustomer: 'Customer',
      labelPostingDate: 'Posting Date',
      toolbarTitle: 'Item Lines',
      sourceOrderAria: 'Select approved source order',
      applySourceOrderBtn: 'Import Open Lines',
      addRowBtn: '+ Add Row',
      scrollHint: 'Scroll horizontally to view warehouse, quantity, and actions.',
      tableRegionAria: 'Item lines table',
      colSeq: '#',
      colProduct: 'Item (Name / Code)',
      colSpec: 'Specification / Model',
      colUom: 'UOM',
      colWarehouse: 'Warehouse',
      colQty: 'Quantity',
      colOp: 'Action',
      newDraftBtn: 'New Draft',
      backWorkbenchBtn: 'Back to Workbench',
      demoNote: 'Synthetic demo · drafts reset when server restarts',
      saveDraftBtn: 'Save Draft',
      loadingDefault: 'Loading data...',
      loadingProcessing: 'Processing...',
      loadingOptions: 'Loading entry options...',
      loadingSaveNew: 'Saving new draft...',
      loadingSaveUpdate: 'Updating draft...',
      loadOptionsFailed: 'Failed to load entry options. Please retry.',
      selectCompany: 'Select company',
      selectSupplier: 'Select supplier',
      selectCustomer: 'Select customer',
      selectProduct: 'Select item',
      selectWarehouse: 'Select warehouse',
      loadingTextShort: 'Loading',
      deleteRowBtn: 'Delete',
      noPermissionView: 'No Permission',
      noPermissionShort: 'Locked',
      lockDefaultAction: 'Your role does not have permission for this action.',
      lockViewField: 'Your role does not have permission to view this field.',
      lockEditField: 'Your role cannot edit this field.',
      lockSaveDraft: 'View only. Your role cannot save drafts.',
      lockAddRow: 'Your role cannot add rows.',
      lockNewDraft: 'Your role cannot create a new draft.',
      lockRemoveRow: 'Your role cannot delete rows.',
      lockViewProduct: 'Your role cannot view items.',
      lockEditProduct: 'Your role cannot edit items.',
      lockViewSpec: 'Your role cannot view specifications.',
      lockViewUom: 'Your role cannot view units.',
      lockViewWarehouse: 'Your role cannot view warehouses.',
      lockEditWarehouse: 'Your role cannot edit warehouses.',
      lockViewQty: 'Your role cannot view quantities.',
      lockEditQty: 'Your role cannot edit quantities.',
      maxRowsAlert: 'A draft can contain at most 100 rows.',
      confirmDiscard: 'You have unsaved changes. Leave this draft?',
      confirmReplaceSource: 'Importing a source order will replace current lines. Continue?',
      errCompanyRequired: 'Company is required',
      errSupplierRequired: 'Supplier is required',
      errCustomerRequired: 'Customer is required',
      errDateRequired: 'Posting date is required',
      errLineRequired: 'Please add at least one item line',
      saveSuccess: 'Draft saved.',
      saveInterrupted: 'Save response interrupted. Your edits are preserved and you can retry.',
      conflictKeptSuffix: 'Your current edits have been preserved.',
      sourceOrderPoName: 'Purchase Order',
      sourceOrderSoName: 'Sales Order'
    }
  };

  if (typeof window !== 'undefined') {
    window.W6_I18N = I18N;
  }

  function resolveInitialLang() {
    try {
      const saved = localStorage.getItem(LANG_STORAGE_KEY);
      if (saved === 'en' || saved === 'zh-CN') return saved;
    } catch {
      // ignore storage errors
    }
    const docLang = (document.documentElement.lang || '').toLowerCase();
    return docLang.startsWith('en') ? 'en' : 'zh-CN';
  }

  // 状态管理
  const state = {
    lang: resolveInitialLang(),
    kind: 'purchase_receipt', // purchase_receipt | sales_delivery
    options: {
      companies: [],
      partners: [],
      warehouses: [],
      products: [],
      defaults: {},
      capabilities: {}
    },
    draft: {
      id: null,
      revision: null,
      companyId: '',
      partnerId: '',
      postingDate: '',
      lines: []
    },
    pendingSave: null,
    sourceOrders: [],
    optionsReady: false,
    isDirty: false,
    loading: false
  };

  function t(key) {
    return I18N[state.lang]?.[key] ?? I18N['zh-CN'][key] ?? key;
  }

  function isEn() {
    return state.lang === 'en';
  }

  function sanitizeServerMessage(msg, fallback) {
    if (!msg) return fallback;
    if (isEn() && /[\u4e00-\u9fff]/.test(msg)) return fallback;
    if (!isEn() && /[A-Za-z]/.test(msg)) return fallback;
    return msg;
  }

  // DOM 元素引用
  const el = {
    tabPurchase: document.getElementById('tabPurchase'),
    tabSales: document.getElementById('tabSales'),
    langToggleBtn: document.getElementById('langToggleBtn'),
    partnerLabel: document.getElementById('partnerLabel'),
    companySelect: document.getElementById('companySelect'),
    partnerSelect: document.getElementById('partnerSelect'),
    postingDateInput: document.getElementById('postingDateInput'),
    lineTbody: document.getElementById('lineTbody'),
    addRowBtn: document.getElementById('addRowBtn'),
    saveDraftBtn: document.getElementById('saveDraftBtn'),
    newDraftBtn: document.getElementById('newDraftBtn'),
    alertBanner: document.getElementById('alertBanner'),
    statusBadge: document.getElementById('statusBadge'),
    docInfo: document.getElementById('docInfo'),
    form: document.getElementById('entryForm'),
    retryOptionsBtn: document.getElementById('retryOptionsBtn'),
    totalSummary: document.getElementById('totalSummary'),
    loadingOverlay: document.getElementById('loadingOverlay'),
    loadingText: document.getElementById('loadingText'),
    sourceOrderBar: document.getElementById('sourceOrderBar'),
    sourceOrderSelect: document.getElementById('sourceOrderSelect'),
    applySourceOrderBtn: document.getElementById('applySourceOrderBtn')
  };

  function applyStaticI18n() {
    document.documentElement.lang = state.lang;
    document.title = t('pageTitle');
    document.querySelectorAll('[data-i18n]').forEach(node => {
      const key = node.dataset.i18n;
      if (key) node.textContent = t(key);
    });
    document.querySelectorAll('[data-i18n-aria]').forEach(node => {
      const key = node.dataset.i18nAria;
      if (key) node.setAttribute('aria-label', t(key));
    });
    updatePartnerLabel();
    updateStatusHeader();
    updateTotals();
  }

  function updatePartnerLabel() {
    const labelText = state.kind === 'purchase_receipt' ? t('labelSupplier') : t('labelCustomer');
    el.partnerLabel.textContent = `${labelText} `;
    const reqSpan = document.createElement('span');
    reqSpan.className = 'req';
    reqSpan.textContent = '*';
    el.partnerLabel.appendChild(reqSpan);
  }

  function markDirty() {
    state.isDirty = true;
    updateStatusHeader();
  }

  function showLoading(text) {
    state.loading = true;
    el.form.inert = true;
    el.tabPurchase.disabled = el.tabSales.disabled = true;
    if (el.langToggleBtn) el.langToggleBtn.disabled = true;
    el.loadingText.textContent = text || t('loadingProcessing');
    el.loadingOverlay.classList.remove('hidden');
  }

  function getPreset() {
    const preset = state.options.viewPreset;
    if (preset && Array.isArray(preset.visibleFields)) return preset;
    const canSave = Boolean(state.options.capabilities?.saveDraft);
    return {
      visibleFields: ['companyId', 'partnerId', 'postingDate', 'productId', 'warehouseId', 'quantity', 'spec', 'uom'],
      editableFields: canSave ? ['companyId', 'partnerId', 'postingDate', 'productId', 'warehouseId', 'quantity'] : [],
      requiredFields: canSave ? ['companyId', 'partnerId', 'postingDate', 'productId', 'warehouseId', 'quantity'] : [],
      actions: canSave ? ['saveDraft', 'addRow', 'removeRow', 'newDraft'] : [],
      lockReasons: {}
    };
  }

  function isFieldVisible(field) {
    return getPreset().visibleFields.includes(field);
  }

  function isFieldEditable(field) {
    return getPreset().editableFields.includes(field);
  }

  function isActionAllowed(action) {
    return getPreset().actions.includes(action);
  }

  function getLockReason(key, fallback) {
    const raw = getPreset().lockReasons?.[key];
    return sanitizeServerMessage(raw, fallback || t('lockDefaultAction'));
  }

  function applyHeaderPreset() {
    const headerControls = [
      { field: 'companyId', node: el.companySelect },
      { field: 'partnerId', node: el.partnerSelect },
      { field: 'postingDate', node: el.postingDateInput }
    ];
    headerControls.forEach(({ field, node }) => {
      const group = node.closest('.form-group');
      let mask = group?.querySelector('.field-locked-mask');
      if (!isFieldVisible(field)) {
        node.hidden = true;
        node.disabled = true;
        if (!mask && group) {
          mask = document.createElement('div');
          mask.className = 'field-locked-mask';
          group.appendChild(mask);
        }
        if (mask) {
          const reason = getLockReason(field, t('lockViewField'));
          mask.textContent = t('noPermissionView');
          mask.title = reason;
        }
      } else {
        node.hidden = false;
        if (mask) mask.remove();
        const editable = isFieldEditable(field);
        node.disabled = !editable;
        node.classList.toggle('field-locked', !editable);
        node.title = editable ? '' : getLockReason(field, t('lockEditField'));
      }
    });
  }

  function hideLoading() {
    state.loading = false;
    el.form.inert = false;
    el.tabPurchase.disabled = el.tabSales.disabled = false;
    if (el.langToggleBtn) el.langToggleBtn.disabled = false;
    el.addRowBtn.disabled = !state.optionsReady || !isActionAllowed('addRow');
    el.newDraftBtn.disabled = !state.optionsReady || !isActionAllowed('newDraft');
    el.saveDraftBtn.disabled = !state.optionsReady || !state.options.capabilities?.saveDraft || !isActionAllowed('saveDraft');
    el.saveDraftBtn.title = el.saveDraftBtn.disabled && state.optionsReady ? getLockReason('saveDraft', t('lockSaveDraft')) : '';
    el.addRowBtn.title = el.addRowBtn.disabled && state.optionsReady ? getLockReason('addRow', t('lockAddRow')) : '';
    el.newDraftBtn.title = el.newDraftBtn.disabled && state.optionsReady ? getLockReason('newDraft', t('lockNewDraft')) : '';
    if (state.optionsReady) applyHeaderPreset();
    el.loadingOverlay.classList.add('hidden');
  }

  function showAlert(msg, isSuccess = false) {
    el.alertBanner.textContent = msg;
    el.alertBanner.className = `alert-banner ${isSuccess ? 'alert-success' : 'alert-danger'}`;
    el.alertBanner.classList.remove('hidden');
    el.alertBanner.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function hideAlert() {
    el.alertBanner.textContent = '';
    el.alertBanner.className = 'alert-banner hidden';
  }

  function updateStatusHeader() {
    if (state.draft.id) {
      el.statusBadge.textContent = state.isDirty ? t('statusDirty') : t('statusSaved');
      el.statusBadge.className = 'status-badge saved';
      el.docInfo.textContent = isEn()
        ? `${state.draft.id} · Rev ${state.draft.revision}`
        : `${state.draft.id} · 版本 ${state.draft.revision}`;
      el.docInfo.hidden = false;
    } else {
      el.statusBadge.textContent = t('statusNew');
      el.statusBadge.className = 'status-badge';
      el.docInfo.hidden = true;
    }
  }

  function buildHeaders(extra = {}) {
    const headers = {
      Accept: 'application/json',
      'X-UI-Lang': state.lang,
      ...extra
    };
    return headers;
  }

  async function syncServerLanguage(targetLang) {
    if (document.documentElement.dataset.erpHosted !== '1') return;
    const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || window.frappe?.csrf_token;
    if (!csrfToken) return;
    try {
      await fetch('/api/method/erpnext_zh.workbench.set_language', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Frappe-CSRF-Token': csrfToken
        },
        body: JSON.stringify({ lang: targetLang === 'en' ? 'en' : 'zh' })
      });
    } catch {
      // Non-blocking preference sync
    }
  }

  async function toggleLanguage() {
    if (state.loading) return;
    state.lang = state.lang === 'en' ? 'zh-CN' : 'en';
    try {
      localStorage.setItem(LANG_STORAGE_KEY, state.lang);
    } catch {
      // ignore storage errors
    }
    applyStaticI18n();
    syncServerLanguage(state.lang);
    if (state.optionsReady) {
      renderSelectOptions(el.companySelect, state.options.companies || [], t('selectCompany'));
      el.companySelect.value = state.draft.companyId || '';
      renderSelectOptions(
        el.partnerSelect,
        state.options.partners || [],
        state.kind === 'purchase_receipt' ? t('selectSupplier') : t('selectCustomer')
      );
      el.partnerSelect.value = state.draft.partnerId || '';
      renderLines();
      renderSourceOrderOptions();
      // Refresh localized viewPreset lockReasons from backend without losing draft edits
      try {
        const res = await fetch(`${API_PREFIX}/entry-options?kind=${encodeURIComponent(state.kind)}`, {
          method: 'GET',
          headers: buildHeaders()
        });
        if (res.ok) {
          const json = await res.json();
          if (json?.data?.viewPreset) {
            state.options.viewPreset = json.data.viewPreset;
            applyHeaderPreset();
          }
        }
      } catch {
        // Keep current options on transient error
      }
      if (!isActionAllowed('saveDraft') || !state.options.capabilities?.saveDraft) {
        showAlert(getLockReason('saveDraft', t('lockSaveDraft')), false);
      } else {
        hideAlert();
      }
    }
  }

  if (el.langToggleBtn) {
    el.langToggleBtn.addEventListener('click', toggleLanguage);
  }

  // 加载选项数据
  async function loadOptions(kind) {
    if (state.loading) return;
    state.optionsReady = false;
    el.retryOptionsBtn.classList.add('hidden');
    showLoading(t('loadingOptions'));
    hideAlert();
    try {
      const res = await fetch(`${API_PREFIX}/entry-options?kind=${encodeURIComponent(kind)}`, {
        method: 'GET',
        headers: buildHeaders()
      });
      if (!res.ok) {
        const errJson = await res.json().catch(() => null);
        const fallback = isEn()
          ? `Failed to load entry options (status ${res.status})`
          : `加载基础选项失败（状态码 ${res.status}）`;
        const errMsg = sanitizeServerMessage(errJson?.error?.message, fallback);
        showAlert(errMsg);
        if (res.status !== 401 && res.status !== 403) {
          el.retryOptionsBtn.classList.remove('hidden');
        }
        return;
      }
      const json = await res.json();
      state.options = json.data || {};

      // 渲染公司与往来伙伴
      renderSelectOptions(el.companySelect, state.options.companies || [], t('selectCompany'));
      renderSelectOptions(
        el.partnerSelect,
        state.options.partners || [],
        state.kind === 'purchase_receipt' ? t('selectSupplier') : t('selectCustomer')
      );

      // 赋默认值
      if (!state.draft.id) {
        if (state.options.defaults) {
          if (state.options.defaults.companyId) {
            el.companySelect.value = state.options.defaults.companyId;
            state.draft.companyId = state.options.defaults.companyId;
          }
          if (state.options.defaults.postingDate) {
            el.postingDateInput.value = state.options.defaults.postingDate;
            state.draft.postingDate = state.options.defaults.postingDate;
          }
        }
      }

      if (state.draft.lines.length === 0) {
        addNewRow(false);
      } else {
        renderLines();
      }
      state.optionsReady = true;
      applyHeaderPreset();
      if (!isActionAllowed('saveDraft') || !state.options.capabilities?.saveDraft) {
        showAlert(getLockReason('saveDraft', t('lockSaveDraft')), false);
      }
      loadSourceOrders(kind);
    } catch {
      showAlert(t('loadOptionsFailed'));
      el.retryOptionsBtn.classList.remove('hidden');
    } finally {
      hideLoading();
    }
  }

  function renderSourceOrderOptions() {
    if (!el.sourceOrderBar || !el.sourceOrderSelect) return;
    const orders = state.sourceOrders || [];
    if (!orders.length || !isActionAllowed('saveDraft') || !state.options.capabilities?.saveDraft) {
      el.sourceOrderBar.classList.add('hidden');
      return;
    }
    const previous = el.sourceOrderSelect.value;
    el.sourceOrderSelect.replaceChildren();
    const orderTypeName = state.kind === 'purchase_receipt' ? t('sourceOrderPoName') : t('sourceOrderSoName');
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = isEn()
      ? `-- Import approved ${orderTypeName} (${orders.length}) --`
      : `-- 按已批准${orderTypeName}引入（${orders.length}） --`;
    el.sourceOrderSelect.appendChild(placeholder);
    orders.forEach(order => {
      const opt = document.createElement('option');
      opt.value = order.id;
      opt.textContent = isEn()
        ? `${order.id} · ${order.partnerId} (${order.lines.length} open)`
        : `${order.id} · ${order.partnerId}（${order.lines.length}行待办）`;
      if (order.id === previous) opt.selected = true;
      el.sourceOrderSelect.appendChild(opt);
    });
    el.sourceOrderBar.classList.remove('hidden');
  }

  async function loadSourceOrders(kind) {
    state.sourceOrders = [];
    if (!el.sourceOrderBar || !el.sourceOrderSelect) return;
    el.sourceOrderBar.classList.add('hidden');
    if (!isActionAllowed('saveDraft') || !state.options.capabilities?.saveDraft) return;
    try {
      const res = await fetch(`${API_PREFIX}/source-orders?kind=${encodeURIComponent(kind)}`, {
        method: 'GET',
        headers: buildHeaders()
      });
      if (!res.ok) return;
      const json = await res.json();
      state.sourceOrders = json?.data?.orders || [];
      renderSourceOrderOptions();
    } catch {
      // Optional capability; ignore on synthetic pilot server
    }
  }

  function applySelectedSourceOrder() {
    if (!el.sourceOrderSelect || !el.sourceOrderSelect.value) return;
    const order = state.sourceOrders.find(o => o.id === el.sourceOrderSelect.value);
    if (!order) return;
    if (state.isDirty && !window.confirm(t('confirmReplaceSource'))) return;
    state.draft.companyId = order.companyId;
    state.draft.partnerId = order.partnerId;
    el.companySelect.value = order.companyId;
    el.partnerSelect.value = order.partnerId;
    state.draft.lines = order.lines.map(line => ({
      productId: line.productId,
      warehouseId: line.warehouseId || state.options.warehouses?.[0]?.id || '',
      quantity: String(line.remainingQty),
      sourceOrderId: line.sourceOrderId,
      sourceOrderItemId: line.sourceOrderItemId
    }));
    renderLines();
    markDirty();
    const msg = isEn()
      ? `Imported ${order.lines.length} open line(s) from ${order.id}.`
      : `已引入来源订单 ${order.id} 的剩余待收发明细（共 ${order.lines.length} 行）。`;
    showAlert(msg, true);
  }

  if (el.applySourceOrderBtn) {
    el.applySourceOrderBtn.addEventListener('click', applySelectedSourceOrder);
  }

  function renderSelectOptions(selectEl, list, placeholder) {
    selectEl.replaceChildren();
    const emptyOpt = document.createElement('option');
    emptyOpt.value = '';
    emptyOpt.textContent = `-- ${placeholder} --`;
    selectEl.appendChild(emptyOpt);

    list.forEach(item => {
      const opt = document.createElement('option');
      opt.value = item.id;
      opt.textContent = item.label;
      selectEl.appendChild(opt);
    });
  }

  // 按当前界面语言格式化商品展示文本
  function formatProductLabel(prod) {
    if (isEn()) {
      const primary = prod.englishName || prod.label || prod.id;
      return prod.id ? `${primary} [${prod.id}]` : primary;
    }
    const parts = [prod.label];
    if (prod.id) parts.push(`[${prod.id}]`);
    return parts.join(' ');
  }

  // 行明细管理
  function addNewRow(focus = true) {
    if (state.draft.lines.length >= 100) {
      showAlert(t('maxRowsAlert'));
      return;
    }
    state.draft.lines.push({
      productId: '',
      warehouseId: state.options.warehouses?.[0]?.id || '',
      quantity: ''
    });
    renderLines();
    if (focus) el.lineTbody.lastElementChild?.querySelector('.line-product')?.focus();
  }

  function removeRow(index) {
    if (state.draft.lines.length <= 1) {
      state.draft.lines[0] = {
        productId: '',
        warehouseId: state.options.warehouses?.[0]?.id || '',
        quantity: ''
      };
    } else {
      state.draft.lines.splice(index, 1);
    }
    renderLines();
    markDirty();
  }

  function updateTotals() {
    const count = state.draft.lines.filter(line => line.productId).length;
    el.totalSummary.textContent = isEn() ? `${count} item(s)` : `商品 ${count} 行`;
  }

  function renderLines() {
    el.lineTbody.replaceChildren();
    const products = state.options.products || [];
    const warehouses = state.options.warehouses || [];

    state.draft.lines.forEach((line, idx) => {
      const tr = document.createElement('tr');
      tr.dataset.index = idx;

      // 序号
      const tdSeq = document.createElement('td');
      tdSeq.className = 'col-seq text-center';
      tdSeq.textContent = String(idx + 1);
      tr.appendChild(tdSeq);

      // 产品选择
      const tdProd = document.createElement('td');
      tdProd.className = 'col-product';
      if (!isFieldVisible('productId')) {
        const mask = document.createElement('span');
        mask.className = 'cell-locked-mask';
        mask.textContent = t('noPermissionShort');
        mask.title = getLockReason('productId', t('lockViewProduct'));
        tdProd.appendChild(mask);
      } else {
        const selectProd = document.createElement('select');
        selectProd.className = 'table-select line-product';
        selectProd.dataset.field = 'productId';
        selectProd.dataset.index = idx;
        selectProd.setAttribute('aria-label', isEn() ? `Row ${idx + 1} item` : `第 ${idx + 1} 行商品`);
        if (!isFieldEditable('productId')) {
          selectProd.disabled = true;
          selectProd.title = getLockReason('productId', t('lockEditProduct'));
        }

        const emptyProdOpt = document.createElement('option');
        emptyProdOpt.value = '';
        emptyProdOpt.textContent = `-- ${t('selectProduct')} --`;
        selectProd.appendChild(emptyProdOpt);

        products.forEach(p => {
          const opt = document.createElement('option');
          opt.value = p.id;
          opt.textContent = formatProductLabel(p);
          if (p.id === line.productId) opt.selected = true;
          selectProd.appendChild(opt);
        });
        tdProd.appendChild(selectProd);
      }
      tr.appendChild(tdProd);

      const currentProduct = products.find(p => p.id === line.productId);

      // 规格/型号 (只读)
      const tdSpec = document.createElement('td');
      tdSpec.className = 'col-spec';
      if (!isFieldVisible('spec')) {
        const mask = document.createElement('span');
        mask.className = 'cell-locked-mask';
        mask.textContent = t('noPermissionShort');
        mask.title = getLockReason('spec', t('lockViewSpec'));
        tdSpec.appendChild(mask);
      } else {
        const spanSpec = document.createElement('span');
        spanSpec.className = 'read-only-cell line-spec';
        const specText = [currentProduct?.specification, currentProduct?.model].filter(Boolean).join(' / ') || '-';
        spanSpec.textContent = specText;
        spanSpec.title = specText;
        tdSpec.appendChild(spanSpec);
      }
      tr.appendChild(tdSpec);

      // 单位 (只读)
      const tdUom = document.createElement('td');
      tdUom.className = 'col-uom text-center';
      if (!isFieldVisible('uom')) {
        const mask = document.createElement('span');
        mask.className = 'cell-locked-mask';
        mask.textContent = t('noPermissionShort');
        mask.title = getLockReason('uom', t('lockViewUom'));
        tdUom.appendChild(mask);
      } else {
        const spanUom = document.createElement('span');
        spanUom.className = 'read-only-cell line-uom';
        spanUom.textContent = currentProduct?.uom || '-';
        tdUom.appendChild(spanUom);
      }
      tr.appendChild(tdUom);

      // 仓库选择
      const tdWh = document.createElement('td');
      tdWh.className = 'col-warehouse';
      if (!isFieldVisible('warehouseId')) {
        const mask = document.createElement('span');
        mask.className = 'cell-locked-mask';
        mask.textContent = t('noPermissionShort');
        mask.title = getLockReason('warehouseId', t('lockViewWarehouse'));
        tdWh.appendChild(mask);
      } else {
        const selectWh = document.createElement('select');
        selectWh.className = 'table-select line-warehouse';
        selectWh.dataset.field = 'warehouseId';
        selectWh.dataset.index = idx;
        selectWh.setAttribute('aria-label', isEn() ? `Row ${idx + 1} warehouse` : `第 ${idx + 1} 行仓库`);
        if (!isFieldEditable('warehouseId')) {
          selectWh.disabled = true;
          selectWh.title = getLockReason('warehouseId', t('lockEditWarehouse'));
        }

        const emptyWhOpt = document.createElement('option');
        emptyWhOpt.value = '';
        emptyWhOpt.textContent = `-- ${t('selectWarehouse')} --`;
        selectWh.appendChild(emptyWhOpt);

        warehouses.forEach(w => {
          const opt = document.createElement('option');
          opt.value = w.id;
          opt.textContent = w.label;
          if (w.id === line.warehouseId) opt.selected = true;
          selectWh.appendChild(opt);
        });
        tdWh.appendChild(selectWh);
      }
      tr.appendChild(tdWh);

      // 数量输入
      const tdQty = document.createElement('td');
      tdQty.className = 'col-qty';
      if (!isFieldVisible('quantity')) {
        const mask = document.createElement('span');
        mask.className = 'cell-locked-mask';
        mask.textContent = t('noPermissionShort');
        mask.title = getLockReason('quantity', t('lockViewQty'));
        tdQty.appendChild(mask);
      } else {
        const inputQty = document.createElement('input');
        inputQty.type = 'text';
        inputQty.inputMode = 'decimal';
        inputQty.className = 'table-input text-right line-quantity';
        inputQty.dataset.field = 'quantity';
        inputQty.dataset.index = idx;
        inputQty.setAttribute('aria-label', isEn() ? `Row ${idx + 1} quantity` : `第 ${idx + 1} 行数量`);
        inputQty.placeholder = '0.00';
        inputQty.value = line.quantity || '';
        if (!isFieldEditable('quantity')) {
          inputQty.disabled = true;
          inputQty.title = getLockReason('quantity', t('lockEditQty'));
        }
        tdQty.appendChild(inputQty);
      }
      tr.appendChild(tdQty);

      // 操作
      const tdOp = document.createElement('td');
      tdOp.className = 'col-op text-center';
      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'btn-danger-link';
      delBtn.textContent = t('deleteRowBtn');
      delBtn.setAttribute('aria-label', isEn() ? `Delete row ${idx + 1}` : `删除第 ${idx + 1} 行`);
      if (!isActionAllowed('removeRow')) {
        delBtn.disabled = true;
        delBtn.title = getLockReason('removeRow', t('lockRemoveRow'));
      } else {
        delBtn.addEventListener('click', () => removeRow(idx));
      }
      tdOp.appendChild(delBtn);
      tr.appendChild(tdOp);

      el.lineTbody.appendChild(tr);
    });

    updateTotals();
  }

  // 事件委托处理明细行更改与键盘快捷键
  el.lineTbody.addEventListener('change', function (e) {
    const target = e.target;
    const index = parseInt(target.dataset.index, 10);
    const field = target.dataset.field;
    if (isNaN(index) || !field) return;

    state.draft.lines[index][field] = target.value;
    target.classList.remove('input-error');

    if (field === 'productId') {
      delete state.draft.lines[index].sourceOrderId;
      delete state.draft.lines[index].sourceOrderItemId;
      const prod = state.options.products.find(p => p.id === target.value);
      const row = target.closest('tr');
      if (row) {
        const specSpan = row.querySelector('.line-spec');
        const uomSpan = row.querySelector('.line-uom');
        const specText = [prod?.specification, prod?.model].filter(Boolean).join(' / ') || '-';
        if (specSpan) {
          specSpan.textContent = specText;
          specSpan.title = specText;
        }
        if (uomSpan) {
          uomSpan.textContent = prod?.uom || '-';
        }
      }
    }

    markDirty();
    updateTotals();
  });

  el.lineTbody.addEventListener('input', function (e) {
    const target = e.target;
    if (target.dataset.field === 'quantity') {
      const index = parseInt(target.dataset.index, 10);
      if (!isNaN(index)) {
        state.draft.lines[index].quantity = target.value;
        target.classList.remove('input-error');
        markDirty();
        updateTotals();
      }
    }
  });

  el.lineTbody.addEventListener('keydown', function (e) {
    const target = e.target;
    if (!target.classList.contains('table-input') && !target.classList.contains('table-select')) return;

    if (e.key === 'Enter') {
      e.preventDefault();
      const currentIdx = parseInt(target.dataset.index, 10);
      if (target.dataset.field === 'quantity') {
        if (currentIdx === state.draft.lines.length - 1) {
          addNewRow();
        } else {
          const nextRow = el.lineTbody.querySelector(`tr[data-index="${currentIdx + 1}"]`);
          nextRow?.querySelector('.line-product')?.focus();
        }
      } else if (target.dataset.field === 'productId') {
        target.closest('tr')?.querySelector('.line-warehouse')?.focus();
      } else if (target.dataset.field === 'warehouseId') {
        target.closest('tr')?.querySelector('.line-quantity')?.focus();
      }
    }
  });

  // 单据头字段监听
  el.companySelect.addEventListener('change', function () {
    state.draft.companyId = this.value;
    this.classList.remove('input-error');
    markDirty();
  });

  el.partnerSelect.addEventListener('change', function () {
    state.draft.partnerId = this.value;
    this.classList.remove('input-error');
    markDirty();
  });

  el.postingDateInput.addEventListener('change', function () {
    state.draft.postingDate = this.value;
    this.classList.remove('input-error');
    markDirty();
  });

  // 模式切换 (采购入库 / 销售出库)
  function switchMode(kind) {
    if (state.loading || state.kind === kind || !canDiscardEdits()) return;
    state.kind = kind;

    if (kind === 'purchase_receipt') {
      el.tabPurchase.classList.add('active');
      el.tabPurchase.setAttribute('aria-pressed', 'true');
      el.tabSales.classList.remove('active');
      el.tabSales.setAttribute('aria-pressed', 'false');
    } else {
      el.tabSales.classList.add('active');
      el.tabSales.setAttribute('aria-pressed', 'true');
      el.tabPurchase.classList.remove('active');
      el.tabPurchase.setAttribute('aria-pressed', 'false');
    }
    updatePartnerLabel();

    resetDraftState(false);
    renderSelectOptions(el.partnerSelect, [], t('loadingTextShort'));
    loadOptions(kind);
  }

  el.tabPurchase.addEventListener('click', () => switchMode('purchase_receipt'));
  el.tabSales.addEventListener('click', () => switchMode('sales_delivery'));

  function canDiscardEdits() {
    return !state.isDirty || window.confirm(t('confirmDiscard'));
  }

  function resetDraftState(addRow = true) {
    state.draft.id = null;
    state.draft.revision = null;
    state.draft.companyId = state.options.defaults?.companyId || '';
    state.draft.partnerId = '';
    state.draft.postingDate = state.options.defaults?.postingDate || new Date().toISOString().slice(0, 10);
    state.draft.lines = [];
    state.pendingSave = null;
    state.isDirty = false;

    el.companySelect.value = state.draft.companyId;
    el.partnerSelect.value = '';
    el.postingDateInput.value = state.draft.postingDate;

    document.querySelectorAll('.input-error').forEach(node => node.classList.remove('input-error'));

    updateStatusHeader();
    hideAlert();
    if (addRow) addNewRow();
    else renderLines();
  }

  el.newDraftBtn.addEventListener('click', () => {
    if (canDiscardEdits()) resetDraftState();
  });

  el.retryOptionsBtn.addEventListener('click', () => loadOptions(state.kind));
  el.form.addEventListener('submit', event => event.preventDefault());
  el.addRowBtn.addEventListener('click', () => addNewRow());

  // 保存草稿
  async function saveDraft() {
    if (state.loading || !state.optionsReady || !state.options.capabilities?.saveDraft) return;
    hideAlert();
    document.querySelectorAll('.input-error').forEach(node => node.classList.remove('input-error'));

    let hasClientError = false;
    const clientErrors = [];

    if (!el.companySelect.value) {
      el.companySelect.classList.add('input-error');
      clientErrors.push(t('errCompanyRequired'));
      hasClientError = true;
    }
    if (!el.partnerSelect.value) {
      el.partnerSelect.classList.add('input-error');
      clientErrors.push(state.kind === 'purchase_receipt' ? t('errSupplierRequired') : t('errCustomerRequired'));
      hasClientError = true;
    }
    if (!el.postingDateInput.value) {
      el.postingDateInput.classList.add('input-error');
      clientErrors.push(t('errDateRequired'));
      hasClientError = true;
    }

    const inputRows = state.draft.lines
      .map((line, index) => ({ line, index }))
      .filter(({ line }) => line.productId || line.quantity);
    if (inputRows.length === 0) {
      clientErrors.push(t('errLineRequired'));
      hasClientError = true;
    } else {
      inputRows.forEach(({ line, index: idx }) => {
        const rowEl = el.lineTbody.querySelector(`tr[data-index="${idx}"]`);
        if (!line.productId) {
          clientErrors.push(isEn() ? `Row ${idx + 1}: item is required` : `第 ${idx + 1} 行商品未选择`);
          hasClientError = true;
          rowEl?.querySelector('.line-product')?.classList.add('input-error');
        }
        if (!line.warehouseId) {
          clientErrors.push(isEn() ? `Row ${idx + 1}: warehouse is required` : `第 ${idx + 1} 行仓库未选择`);
          hasClientError = true;
          rowEl?.querySelector('.line-warehouse')?.classList.add('input-error');
        }
        if (!/^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,6})?$/.test(line.quantity)
            || !/[1-9]/.test(line.quantity)) {
          clientErrors.push(
            isEn()
              ? `Row ${idx + 1}: quantity must be greater than zero (up to 9 integer and 6 decimal digits)`
              : `第 ${idx + 1} 行数量须大于零，整数最多九位，小数最多六位`
          );
          hasClientError = true;
          rowEl?.querySelector('.line-quantity')?.classList.add('input-error');
        }
      });
    }

    if (hasClientError) {
      showAlert(isEn() ? `Validation failed: ${clientErrors[0]}` : `录入校验未通过：${clientErrors[0]}`);
      return;
    }

    const payload = {
      kind: state.kind,
      companyId: el.companySelect.value,
      partnerId: el.partnerSelect.value,
      postingDate: el.postingDateInput.value,
      lines: inputRows.map(({ line: l }) => {
        const entry = {
          productId: l.productId,
          warehouseId: l.warehouseId,
          quantity: String(l.quantity)
        };
        if (l.sourceOrderId && l.sourceOrderItemId) {
          entry.sourceOrderId = l.sourceOrderId;
          entry.sourceOrderItemId = l.sourceOrderItemId;
        }
        return entry;
      })
    };

    const isUpdate = Boolean(state.draft.id);
    let url = `${API_PREFIX}/drafts`;
    let method = 'POST';

    if (isUpdate) {
      url = `${API_PREFIX}/drafts/${encodeURIComponent(state.draft.id)}`;
      method = 'PUT';
      payload.revision = state.draft.revision || 1;
    }

    const body = JSON.stringify(payload);
    if (state.pendingSave?.body !== body) {
      state.pendingSave = { body, key: crypto.randomUUID() };
    }

    showLoading(isUpdate ? t('loadingSaveUpdate') : t('loadingSaveNew'));

    try {
      const headers = buildHeaders({
        'Content-Type': 'application/json',
        'Idempotency-Key': state.pendingSave.key
      });
      const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || window.frappe?.csrf_token;
      if (csrfToken) headers['X-Frappe-CSRF-Token'] = csrfToken;

      const res = await fetch(url, { method, headers, body });
      const json = await res.json().catch(() => null);

      if (res.ok && json && json.data) {
        state.draft.id = json.data.id;
        state.draft.revision = json.data.revision;
        state.draft.companyId = json.data.companyId;
        state.draft.partnerId = json.data.partnerId;
        state.draft.postingDate = json.data.postingDate;
        state.draft.lines = json.data.lines || payload.lines;
        state.isDirty = false;
        state.pendingSave = null;

        updateStatusHeader();
        renderLines();
        showAlert(t('saveSuccess'), true);
      } else {
        handleServerError(res.status, json, inputRows);
      }
    } catch {
      showAlert(t('saveInterrupted'));
    } finally {
      hideLoading();
    }
  }

  function handleServerError(status, json, inputRows) {
    const errorInfo = json && json.error ? json.error : {};
    const fallback = isEn() ? `Request failed (status ${status})` : `请求失败（状态码 ${status}）`;
    let errorMsg = sanitizeServerMessage(errorInfo.message, fallback);

    if (Array.isArray(errorInfo.issues)) {
      errorInfo.issues.forEach(issue => {
        if (!issue.path) return;
        const parts = issue.path.split('.');
        if (parts[0] === 'companyId') el.companySelect.classList.add('input-error');
        if (parts[0] === 'partnerId') el.partnerSelect.classList.add('input-error');
        if (parts[0] === 'postingDate') el.postingDateInput.classList.add('input-error');
        if (parts[0] === 'lines' && parts.length >= 3) {
          const rowIdx = inputRows[Number(parts[1])]?.index;
          const field = parts[2];
          const rowEl = el.lineTbody.querySelector(`tr[data-index="${rowIdx}"]`);
          if (rowEl) {
            if (field === 'productId') rowEl.querySelector('.line-product')?.classList.add('input-error');
            if (field === 'warehouseId') rowEl.querySelector('.line-warehouse')?.classList.add('input-error');
            if (field === 'quantity') rowEl.querySelector('.line-quantity')?.classList.add('input-error');
          }
        }
      });
      if (errorInfo.issues[0]?.message) {
        const firstIssue = sanitizeServerMessage(errorInfo.issues[0].message, '');
        if (firstIssue) errorMsg += isEn() ? ` - ${firstIssue}` : `：${firstIssue}`;
      }
    }

    if (status === 409) {
      showAlert(`${errorMsg} ${t('conflictKeptSuffix')}`);
    } else {
      showAlert(isEn() ? `Save failed: ${errorMsg}` : `保存失败：${errorMsg}`);
    }
  }

  el.saveDraftBtn.addEventListener('click', saveDraft);

  // 初始化入口
  function init() {
    applyStaticI18n();
    loadOptions(state.kind);
  }

  init();
})();
