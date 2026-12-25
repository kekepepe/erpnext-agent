'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const HAS_ASCII_ENGLISH = /[A-Za-z]/;
const HAS_CHINESE = /[\u4e00-\u9fff]/;

function loadW6I18n() {
  const source = fs.readFileSync(path.join(ROOT, 'prototypes/w6/app.js'), 'utf8');
  const match = source.match(/const I18N = (\{[\s\S]*?\n  \});/);
  assert.ok(match, 'Could not locate I18N dictionary in prototypes/w6/app.js');
  return vm.runInNewContext(`(${match[1]})`);
}

test('W6 I18N dictionary: zh-CN has zero English and en has zero Chinese', () => {
  const dict = loadW6I18n();
  const zhKeys = Object.keys(dict['zh-CN']).sort();
  const enKeys = Object.keys(dict.en).sort();
  assert.deepEqual(zhKeys, enKeys, 'zh-CN and en key sets must match');

  for (const key of zhKeys) {
    const val = dict['zh-CN'][key];
    assert.equal(HAS_ASCII_ENGLISH.test(val), false, `zh-CN.${key} must not contain English: ${val}`);
  }
  for (const key of enKeys) {
    const val = dict.en[key];
    assert.equal(HAS_CHINESE.test(val), false, `en.${key} must not contain Chinese: ${val}`);
  }
});

test('workbench_catalog.json: zh labels have zero English and label_en have zero Chinese', () => {
  const catalog = JSON.parse(
    fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/workbench_catalog.json'), 'utf8')
  );
  for (const group of catalog) {
    assert.ok(group.label && group.label_en, `Group ${group.id} must have label and label_en`);
    assert.equal(HAS_ASCII_ENGLISH.test(group.label), false, `Group ${group.id} label has English: ${group.label}`);
    assert.equal(HAS_CHINESE.test(group.label_en), false, `Group ${group.id} label_en has Chinese: ${group.label_en}`);
    for (const item of group.items) {
      assert.ok(item.label && item.label_en, `Item ${item.id} must have label and label_en`);
      assert.equal(HAS_ASCII_ENGLISH.test(item.label), false, `Item ${item.id} label has English: ${item.label}`);
      assert.equal(HAS_CHINESE.test(item.label_en), false, `Item ${item.id} label_en has Chinese: ${item.label_en}`);
    }
  }
});

test('Desk workbench JS T(zh, en) pairs: zero English in zh and zero Chinese in en', () => {
  const files = [
    'apps/erpnext_zh/erpnext_zh/public/js/workbench.js',
    'apps/erpnext_zh/erpnext_zh/public/js/workbench_data_tools.js',
    'apps/erpnext_zh/erpnext_zh/public/js/workbench_list.js',
    'apps/erpnext_zh/erpnext_zh/public/js/trade_forms.js',
    'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js',
  ];
  const pairRe = /\bT\(\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)/g;
  let total = 0;
  for (const rel of files) {
    const src = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    let fileCount = 0;
    for (const match of src.matchAll(pairRe)) {
      total += 1;
      fileCount += 1;
      const [, zh, en] = match;
      assert.equal(HAS_ASCII_ENGLISH.test(zh), false, `${rel} zh string has English: ${zh}`);
      assert.equal(HAS_CHINESE.test(en), false, `${rel} en string has Chinese: ${en}`);
    }
    assert.ok(fileCount > 0, `${rel} must contain T(zh, en) pairs`);
  }
  assert.ok(total >= 80, `Expected at least 80 T(zh, en) pairs, found ${total}`);
});

test('CR-010: the stock ledger leads inventory and redundant menu entries are absent', () => {
  const catalog = JSON.parse(
    fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/workbench_catalog.json'), 'utf8')
  );
  const stockGroup = catalog.find(group => group.id === 'stock');
  assert.ok(stockGroup, 'stock group must exist in workbench_catalog.json');
  assert.equal(stockGroup.items[0].id, 'hardware-inventory');
  assert.equal(stockGroup.items[0].label, '商品库存');
  assert.equal(stockGroup.items[0].label_en, 'Product Inventory');
  assert.equal(stockGroup.items[0].page, 'hardware-inventory');
  assert.equal(stockGroup.items.some(item => item.id === 'product-inventory' || item.report === 'Product Inventory'), false);
  const master = catalog.find(group => group.id === 'master');
  assert.equal(master.items.some(item => item.id === 'item-group' || item.doctype === 'Item Group'), false);
});

test('W6 HTML templates use dynamic html lang and default zh text has zero English', () => {
  const hosted = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/www/w6_entry.html'), 'utf8');
  assert.ok(hosted.includes('<html lang="{{ html_lang }}"'), 'w6_entry.html must render dynamic html_lang');

  const proto = fs.readFileSync(path.join(ROOT, 'prototypes/w6/index.html'), 'utf8');
  const bodyMatch = proto.match(/<body>([\s\S]*?)<\/body>/);
  assert.ok(bodyMatch);
  const visibleText = bodyMatch[1]
    .replace(/<script[\s\S]*?<\/script>/g, '')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  assert.equal(HAS_ASCII_ENGLISH.test(visibleText), false, `Default Chinese HTML body contains English: ${visibleText}`);
});

test('Statement converter uses pure paired UI copy and dynamic html lang', () => {
  const app = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/statement_invoice/app.js'), 'utf8');
  const match = app.match(/const TEXT = (\{[\s\S]*?\n  \});/);
  assert.ok(match);
  const dictionary = vm.runInNewContext(`(${match[1]})`);
  assert.ok(Object.keys(dictionary).length > 50);
  for (const [key, entries] of Object.entries(dictionary)) {
    assert.equal(entries.length, 2, key);
    assert.equal(HAS_ASCII_ENGLISH.test(entries[0]), false, key);
    assert.equal(HAS_CHINESE.test(entries[1]), false, key);
  }
  const html = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/www/statement_invoice.html'), 'utf8');
  assert.ok(html.includes('<html lang="{{ html_lang }}">'));
  assert.ok(html.includes('name="csrf-token"'));
  assert.match(app, /document\.documentElement\.lang = data\.html_lang/);
  for (const [, key] of html.matchAll(/data-(?:t|aria|placeholder)="(\w+)"/g)) assert.ok(dictionary[key], key);
  const body = html.split('<body>')[1].split('</body>')[0].replace(/<[^>]+>/g, '').replace('{{ title }}', '').trim();
  assert.equal(body, '');
  const catalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/workbench_catalog.json'), 'utf8'));
  assert.ok(catalog.flatMap(group => group.items).some(item => item.route === '/statement-invoice'));
});

test('CR-009: hardware_inventory.js three-state role badges & read-only capability copy obey pure zh/en', () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'),
    'utf8',
  );
  const fnMatch = src.match(/function roleBadgeMeta\(caps\)\s*\{[\s\S]*?\n  \}/);
  assert.ok(fnMatch, 'hardware_inventory.js must define roleBadgeMeta(caps)');

  const evalBadge = (lang, caps) => {
    const sandbox = {
      frappe: { boot: { lang } },
      caps,
    };
    const code = `
      const isEn = () => String(frappe.boot?.lang || "zh").toLowerCase().startsWith("en");
      const T = (zh, en) => (isEn() ? en : zh);
      ${fnMatch[0]}
      roleBadgeMeta(caps);
    `;
    return vm.runInNewContext(code, sandbox);
  };

  const cases = [
    {
      caps: { stock_edit_role_mode: 'director_direct', can_direct_adjust_stock: true, can_adjust_stock: true },
      expectedMode: 'director_direct',
      expectedCls: 'is-direct',
      expectedZh: '主管免审直改库存',
    },
    {
      caps: { stock_edit_role_mode: 'warehouse_manager', can_direct_adjust_stock: false, can_adjust_stock: true },
      expectedMode: 'warehouse_manager',
      expectedCls: 'is-manager',
      expectedZh: '仓库负责人 · 可管理库存',
    },
    {
      caps: { stock_edit_role_mode: 'readonly', can_direct_adjust_stock: false, can_adjust_stock: false, can_edit_item: false },
      expectedMode: 'readonly',
      expectedCls: 'is-readonly',
      expectedZh: '当前岗位仅查看库存',
    },
    {
      caps: { stock_edit_role_mode: 'readonly', can_direct_adjust_stock: false, can_adjust_stock: false, can_edit_item: true },
      expectedMode: 'readonly',
      expectedCls: 'is-readonly',
      expectedZh: '当前岗位仅查看库存',
    },
  ];

  for (const c of cases) {
    const zh = evalBadge('zh', c.caps);
    assert.equal(zh.mode, c.expectedMode);
    assert.equal(zh.cls, c.expectedCls);
    assert.equal(zh.text, c.expectedZh);
    assert.equal(HAS_ASCII_ENGLISH.test(zh.text), false, `zh badge text must have zero English: ${zh.text}`);
    assert.equal(HAS_ASCII_ENGLISH.test(zh.tip), false, `zh badge tip must have zero English: ${zh.tip}`);

    const en = evalBadge('en', c.caps);
    assert.equal(en.mode, c.expectedMode);
    assert.equal(en.cls, c.expectedCls);
    assert.equal(HAS_CHINESE.test(en.text), false, `en badge text must have zero Chinese: ${en.text}`);
    assert.equal(HAS_CHINESE.test(en.tip), false, `en badge tip must have zero Chinese: ${en.tip}`);
  }

  assert.ok(src.includes('if (mode === "readonly") return false;'), 'canAdjustStock must strictly block readonly mode');
  assert.ok(src.includes('data-readonly-reason='), 'locked quantity cell must include explicit readonly reason attribute');
});

test('CR-010: ledger locks stay visible, block interaction and leave drilldowns and export available', async () => {
  const src = fs.readFileSync(path.join(ROOT,
    'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'), 'utf8');
  const row = { row_id: 'A', item_code: 'A', warehouse: 'W', reserved_stock_qty: 1, unsettled_out_qty: 1 };
  const native = { can_create_item: true, can_create_warehouse: true, can_edit_item: true,
    can_edit_price: true, can_adjust_stock: true, can_export: true };
  const main = {
    classList: { add() {} },
    querySelector: () => ({
      style: {}, dataset: {}, classes: new Set(),
      get classList() { return { toggle: (name, on) => on ? this.classes.add(name) : this.classes.delete(name) }; },
      addEventListener(event, handler) { this[event] = handler; },
    }),
  };
  let canCancel = true;
  let modalHtml;
  const body = { html(value) { modalHtml = value; }, find: () => ({ on() {} }) };
  const page = {};
  const frappe = {
    pages: { 'hardware-inventory': page }, boot: { lang: 'zh' },
    utils: { escape_html: String }, defaults: { get_user_default: () => '' },
    ui: {
      make_app_page: () => ({ main }),
      Dialog: class {
        fields_dict = { body_html: { $wrapper: body } };
        show() {}
      },
    },
    call: async ({ method }) => ({ message: method.endsWith('get_stock_lock_details')
      ? { reservations: [{ sre_name: 'SRE1', can_cancel: canCancel }] }
      : { rows: [row], capabilities: { ...native, stock_edit_role_mode: 'readonly', can_manage_inventory_ledger: false } } }),
  };
  vm.runInNewContext(src, { frappe });
  const wrapper = {};
  page.on_page_load(wrapper);
  await new Promise(resolve => setImmediate(resolve));
  const app = wrapper.hwInventoryApp;
  const invoked = [];
  app.openAddItemDialog = () => invoked.push('add');
  app.openCreateWarehouseDialog = () => invoked.push('warehouse');
  app.startEditRow = id => invoked.push(id);
  const interact = () => {
    app.$btnAdd.click();
    app.$btnWh.click();
    app.$tbody.dblclick({ target: { closest: selector => selector.startsWith('tr') ? { dataset: { rowId: 'A' } } : null } });
  };
  for (const lang of ['zh', 'en']) {
    frappe.boot.lang = lang;
    app.renderAll();
    const zh = lang === 'zh';
    for (const [btn, text] of [[app.$btnAdd, zh ? '🔒 ＋ 新增商品' : '🔒 + Add Item'],
                               [app.$btnWh, zh ? '🔒 ＋ 新建仓库' : '🔒 + New Warehouse']]) {
      assert.equal(btn.textContent, text);
      assert.equal(btn.disabled, true);
      assert.ok(btn.classes.has('hw-inv-btn-locked'));
      assert.notEqual(btn.style.display, 'none');
      assert.match(btn.title, zh ? /仅管理员、主管与仓库负责人可新增或编辑商品库存/ : /Only administrators/);
    }
    assert.match(app.$tbody.innerHTML, /hw-inv-row-btn hw-inv-btn-locked" disabled title=/);
    assert.ok(app.$tbody.innerHTML.includes(zh ? '🔒 编辑' : '🔒 Edit'));
    assert.ok(app.$tbody.innerHTML.includes(zh ? '🔒 调库' : '🔒 Adjust'));
    assert.doesNotMatch(app.$tbody.innerHTML, /data-action="edit-row"/);
    assert.doesNotMatch(app.$tbody.innerHTML, /data-action="adjust-stock"/);
    assert.match(app.$tbody.innerHTML, /data-action="lock-details"/);
    assert.equal(app.$btnExport.style.display, '');
    interact();
    app.openLockDetailsDialog(row);
    await new Promise(resolve => setImmediate(resolve));
    assert.match(modalHtml, /SRE1/);
    assert.doesNotMatch(modalHtml, /hw-inv-cancel-sre/);
  }
  app.state.capabilities = { ...native, stock_edit_role_mode: 'readonly' };
  interact();
  assert.deepEqual(invoked, []);
  app.state.capabilities = { ...native, stock_edit_role_mode: 'warehouse_manager' };
  app.renderAll();
  assert.match(app.$tbody.innerHTML, /data-action="edit-row"/);
  assert.match(app.$tbody.innerHTML, /data-action="adjust-stock"/);
  for (const btn of [app.$btnAdd, app.$btnWh]) {
    assert.equal(btn.disabled, false);
    assert.equal(btn.classes.has('hw-inv-btn-locked'), false);
  }
  interact();
  assert.deepEqual(invoked, ['add', 'warehouse', 'A']);
  for (canCancel of [false, true]) {
    app.openLockDetailsDialog(row);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(modalHtml.includes('hw-inv-cancel-sre'), canCancel);
  }
});

test('V22-REQ-01: inline edit decouples stock qty, adjust-stock dialog enforces baseline, non-blank, zero confirm & conflict refresh', async () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'),
    'utf8',
  );
  const baseRow = {
    row_id: 'WH1::ITEM-1',
    item_code: 'ITEM-1',
    item_name: '六角螺栓',
    warehouse: 'WH1',
    warehouse_name: '主仓库',
    qty: 10,
    uom: '件',
    tax_inclusive_rate: 11.3,
    amount: 113,
    reserved_stock_qty: 2,
    unsettled_out_qty: 1,
    unsettled_in_qty: 0,
    free_available_qty: 7,
    item_modified: '2026-12-26 00:00:01',
    bin_modified: '2026-12-26 00:00:02',
    prices: {},
  };
  const liveRow = { ...baseRow, qty: 7, free_available_qty: 4, bin_modified: '2026-12-26 00:05:00' };
  const caps = {
    stock_edit_role_mode: 'director_direct',
    can_manage_inventory_ledger: true,
    can_create_item: true,
    can_create_warehouse: true,
    can_edit_item: true,
    can_edit_price: true,
    can_adjust_stock: true,
    can_direct_adjust_stock: true,
    can_export: true,
  };

  const calls = [];
  const alerts = [];
  const msgprints = [];
  const confirms = [];
  let lastDialog = null;
  let nextSaveError = null;
  let nextAdjustError = null;
  let latestGridRow = liveRow;

  const makeEl = () => ({
    style: {},
    dataset: {},
    value: '',
    checked: false,
    classes: new Set(),
    get classList() {
      return { toggle: (name, on) => (on ? this.classes.add(name) : this.classes.delete(name)), add() {} };
    },
    addEventListener(event, handler) { this[event] = handler; },
    querySelector: () => null,
    querySelectorAll: () => [],
  });
  const elements = new Map();
  const main = {
    classList: { add() {} },
    querySelector(sel) {
      if (!elements.has(sel)) elements.set(sel, makeEl());
      return elements.get(sel);
    },
  };

  class FakeDialog {
    constructor(opts) {
      this.opts = opts;
      this.hidden = false;
      this.values = {};
      this.fields_dict = {};
      for (const f of opts.fields || []) {
        if (f.default !== undefined) this.values[f.fieldname] = f.default;
        const fieldRef = f;
        this.fields_dict[f.fieldname] = {
          $wrapper: { html(h) { fieldRef._html = h; } },
          $input: {
            val: () => this.values[f.fieldname],
            attr() {},
            on() {},
          },
        };
      }
      this.$wrapper = {
        find: sel => (sel === '.hw-inv-dlg-uom' ? [{ value: '件' }] : { each() {} }),
      };
      lastDialog = this;
    }
    get_value(k) { return this.values[k]; }
    show() {}
    hide() { this.hidden = true; }
    disable_primary_action() {}
    enable_primary_action() {}
  }

  const page = {};
  const frappe = {
    pages: { 'hardware-inventory': page },
    boot: { lang: 'zh' },
    utils: { escape_html: String },
    defaults: { get_user_default: () => 'TestCo' },
    show_alert: msg => alerts.push(msg),
    msgprint: msg => msgprints.push(msg),
    confirm: (msg, onYes) => confirms.push({ msg, onYes }),
    ui: {
      make_app_page: () => ({ main }),
      Dialog: FakeDialog,
    },
    call: async req => {
      calls.push(req);
      if (req.method === 'hardware_erp.inventory_control.get_inventory_grid') {
        const f = JSON.parse(req.args.filters);
        const rows = f.item_code ? [latestGridRow] : [baseRow];
        return { message: { company: 'TestCo', warehouses: [{ name: 'WH1', warehouse_name: '主仓库' }], rows, capabilities: caps } };
      }
      if (req.method === 'hardware_erp.inventory_control.save_inventory_row') {
        if (nextSaveError) {
          const e = nextSaveError;
          nextSaveError = null;
          throw e;
        }
        return { message: { row: baseRow, message: 'ok' } };
      }
      if (req.method === 'hardware_erp.inventory_control.adjust_inventory_stock') {
        if (nextAdjustError) {
          const e = nextAdjustError;
          nextAdjustError = null;
          throw e;
        }
        return { message: { stock_voucher: { name: 'MAT-STE-001', docstatus: 1 } } };
      }
      return { message: {} };
    },
  };

  vm.runInNewContext(src, { frappe, CSS: { escape: s => s } });
  const wrapper = {};
  page.on_page_load(wrapper);
  await new Promise(resolve => setImmediate(resolve));
  const app = wrapper.hwInventoryApp;

  // 1. Inline edit mode renders read-only qty and NO input[data-field="qty"]
  app.editingRowId = baseRow.row_id;
  app.renderTableBody();
  assert.doesNotMatch(app.$tbody.innerHTML, /<input[^>]*data-field="qty"/, 'Inline edit must not render editable qty input');
  assert.ok(app.$tbody.innerHTML.includes('调库请点右侧“调库”'));

  // 2. saveInlineRow omits qty & submit_stock_adjustment and sends expected_item_modified
  const fakeFields = {
    impa_code: { value: '610101' },
    item_name: { value: '新商品名' },
    short_name: { value: '螺栓' },
    english_name: { value: 'Bolt' },
    specification: { value: 'M8' },
    model: { value: '304' },
    brand: { value: '恒固' },
    uom: { value: '件' },
    tax_inclusive_rate: { value: '12.00' },
  };
  app.$tbody.querySelector = () => ({
    querySelector: sel => {
      const m = sel.match(/data-field='([^']+)'/);
      return m ? fakeFields[m[1]] || null : null;
    },
    querySelectorAll: () => [],
  });
  await app.saveInlineRow(baseRow.row_id);
  const saveCall = calls.find(c => c.method === 'hardware_erp.inventory_control.save_inventory_row');
  assert.ok(saveCall, 'saveInlineRow must call save_inventory_row');
  const savePayload = JSON.parse(saveCall.args.payload);
  assert.equal('qty' in savePayload, false, 'Inline save payload must NOT include qty');
  assert.equal('submit_stock_adjustment' in savePayload, false, 'Inline save payload must NOT include submit_stock_adjustment');
  assert.equal(savePayload.expected_item_modified, '2026-12-26 00:00:01');

  // 3. ITEM_CONFLICT triggers clear notification and reloads grid
  const loadCountBeforeConflict = calls.filter(c => c.method.endsWith('get_inventory_grid')).length;
  nextSaveError = { message: 'ITEM_CONFLICT: item modified elsewhere' };
  app.editingRowId = baseRow.row_id;
  await app.saveInlineRow(baseRow.row_id);
  assert.ok(msgprints.some(m => String(m.title || '').includes('商品资料冲突')));
  assert.ok(calls.filter(c => c.method.endsWith('get_inventory_grid')).length > loadCountBeforeConflict);

  // 4. openAdjustStockDialog fetches live snapshot (qty=7), rejects blank & zero-delta & note-less "其他", requires confirm for zero stock
  calls.length = 0;
  msgprints.length = 0;
  confirms.length = 0;
  await app.openAdjustStockDialog(baseRow);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, 'hardware_erp.inventory_control.get_inventory_grid');
  assert.equal(lastDialog.values.target_qty, '7', 'Dialog must initialize target_qty from refreshed live snapshot');

  // Blank target_qty blocked (never falls back to 0)
  lastDialog.values.target_qty = '';
  await lastDialog.opts.primary_action({ target_qty: '', adjustment_reason: '盘点盈亏', adjustment_note: '' });
  assert.equal(calls.filter(c => c.method.endsWith('adjust_inventory_stock')).length, 0);
  assert.ok(msgprints.some(m => String(m.message || '').includes('不允许留空')));

  // Delta === 0 blocked
  lastDialog.values.target_qty = '7';
  await lastDialog.opts.primary_action({ target_qty: '7', adjustment_reason: '盘点盈亏', adjustment_note: '' });
  assert.equal(calls.filter(c => c.method.endsWith('adjust_inventory_stock')).length, 0);

  // Reason "其他" requires note
  lastDialog.values.target_qty = '5';
  await lastDialog.opts.primary_action({ target_qty: '5', adjustment_reason: '其他', adjustment_note: '' });
  assert.equal(calls.filter(c => c.method.endsWith('adjust_inventory_stock')).length, 0);

  // Zero stock (7 -> 0) requires frappe.confirm before calling backend with confirm_zero_stock: true
  lastDialog.values.target_qty = '0';
  await lastDialog.opts.primary_action({ target_qty: '0', adjustment_reason: '破损报废', adjustment_note: '全损' });
  assert.equal(confirms.length, 1, 'Zero stock must trigger frappe.confirm first');
  assert.equal(calls.filter(c => c.method.endsWith('adjust_inventory_stock')).length, 0, 'Must not call backend before user confirms');
  await confirms[0].onYes();
  const adjCall = calls.find(c => c.method === 'hardware_erp.inventory_control.adjust_inventory_stock');
  assert.ok(adjCall, 'Must call adjust_inventory_stock after confirmation');
  const adjPayload = JSON.parse(adjCall.args.payload);
  assert.equal(adjPayload.target_qty, 0);
  assert.equal(adjPayload.expected_qty, 7);
  assert.equal(adjPayload.expected_bin_modified, '2026-12-26 00:05:00');
  assert.equal(adjPayload.adjustment_reason, '破损报废');
  assert.equal(adjPayload.adjustment_note, '全损');
  assert.equal(adjPayload.confirm_zero_stock, true);

  // 5. STOCK_CONFLICT closes dialog, alerts user, and refreshes grid
  calls.length = 0;
  msgprints.length = 0;
  await app.openAdjustStockDialog(baseRow);
  lastDialog.values.target_qty = '9';
  nextAdjustError = { message: 'STOCK_CONFLICT: bin qty changed' };
  await lastDialog.opts.primary_action({ target_qty: '9', adjustment_reason: '盘点盈亏', adjustment_note: '' });
  assert.equal(lastDialog.hidden, true, 'Dialog must hide on STOCK_CONFLICT');
  assert.ok(msgprints.some(m => String(m.message || '').includes('库内现存已发生变化')));
  assert.ok(calls.filter(c => c.method.endsWith('get_inventory_grid')).length >= 2, 'Must reload grid on STOCK_CONFLICT');

  // 6. openAddItemDialog sends qty: null when left blank
  calls.length = 0;
  app.openAddItemDialog();
  lastDialog.values.qty = '';
  await lastDialog.opts.primary_action({
    warehouse: 'WH1',
    item_name: '新品',
    qty: '',
    tax_inclusive_rate: '',
  });
  const addCall = calls.find(c => c.method === 'hardware_erp.inventory_control.save_inventory_row');
  assert.ok(addCall);
  const addPayload = JSON.parse(addCall.args.payload);
  assert.equal(addPayload.is_new, true);
  assert.equal(addPayload.qty, null, 'Blank qty in Add Item dialog must send null, not 0');
});

test('CR-012: purchase/sales merge red-letter invoices into unified invoice menus while keeping physical returns', () => {
  const catalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/workbench_catalog.json'), 'utf8'));
  const purchase = catalog.find(g => g.id === 'purchase').items;
  const sales = catalog.find(g => g.id === 'sales').items;
  assert.deepEqual(purchase.map(i => i.id), ['purchase-order', 'purchase-receipt', 'purchase-invoice', 'purchase-return']);
  assert.deepEqual(sales.map(i => i.id), ['quotation', 'sales-order', 'delivery', 'sales-invoice', 'sales-return']);
  assert.deepEqual(purchase.find(i => i.id === 'purchase-invoice').filters, {});
  assert.deepEqual(sales.find(i => i.id === 'sales-invoice').filters, {});
  assert.deepEqual(purchase.find(i => i.id === 'purchase-return').filters, { is_return: 1 });
  assert.deepEqual(sales.find(i => i.id === 'sales-return').filters, { is_return: 1 });
});
