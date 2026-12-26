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
    'apps/erpnext_zh/erpnext_zh/public/js/workbench_form.js',
    'apps/erpnext_zh/erpnext_zh/public/js/workbench_dashboard.js',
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
      ? { reservations: [{ sre_name: 'SRE1', voucher_type: 'Sales Order', voucher_no: 'SO1', sales_order: 'SO1', can_cancel: canCancel }] }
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
            val: v => {
              if (v !== undefined) this.values[f.fieldname] = v;
              return this.values[f.fieldname];
            },
            attr() {},
            on: (ev, fn) => {
              this._handlers = this._handlers || {};
              this._handlers[f.fieldname] = fn;
            },
          },
        };
      }
      this._triggerInput = name => {
        if (this._handlers && this._handlers[name]) this._handlers[name]();
      };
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
  // Also verify P1 #6: low-stock warning uses reservedQty + uncovered_draft_out_qty (NOT raw unsettled_out_qty)
  latestGridRow = {
    ...liveRow,
    qty: 20,
    reserved_stock_qty: 7,
    unsettled_out_qty: 10,
    unsettled_out_breakdown: { draft_out_total_qty: 10, covered_draft_out_qty: 7, uncovered_draft_out_qty: 3 },
    free_available_qty: 10,
  };
  calls.length = 0;
  msgprints.length = 0;
  confirms.length = 0;
  await app.openAdjustStockDialog(baseRow);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, 'hardware_erp.inventory_control.get_inventory_grid');
  assert.equal(lastDialog.values.target_qty, '20', 'Dialog must initialize target_qty from refreshed live snapshot');

  // Trigger preview with target=12 (>= 7 + 3 = 10, though < 7 + 10 = 17): MUST NOT emit warning!
  const targetFieldObj = lastDialog.opts.fields.find(f => f.fieldname === 'target_qty');
  const deltaFieldObj = lastDialog.opts.fields.find(f => f.fieldname === 'delta_preview_html');
  lastDialog.values.target_qty = '12';
  lastDialog._triggerInput?.('target_qty');
  assert.equal(
    String(deltaFieldObj._html || '').includes('注意：目标数量低于'),
    false,
    'P1 #6: targetQty=12 >= reserved(7)+uncovered(3)=10 must NOT trigger false warning even when raw unsettled_out_qty=10',
  );
  // Trigger preview with target=9 (< 7 + 3 = 10): MUST emit warning showing 10 (not 17)
  lastDialog.values.target_qty = '9';
  lastDialog._triggerInput?.('target_qty');
  assert.ok(
    String(deltaFieldObj._html || '').includes('注意：目标数量低于') && String(deltaFieldObj._html || '').includes('（10）'),
    'P1 #6: targetQty=9 < reserved(7)+uncovered(3)=10 must trigger warning with threshold 10',
  );

  // Reset latestGridRow back to liveRow (no breakdown -> uncovered fallback 0) and continue existing checks
  latestGridRow = liveRow;
  calls.length = 0;
  await app.openAdjustStockDialog(baseRow);
  assert.equal(lastDialog.values.target_qty, '7', 'Dialog must initialize target_qty from refreshed live snapshot');
  // Without breakdown, uncovered falls back to 0: reserved=2, unsettled_out=1 -> threshold=2; target=2 must NOT warn
  const deltaFieldFallback = lastDialog.opts.fields.find(f => f.fieldname === 'delta_preview_html');
  lastDialog.values.target_qty = '2';
  lastDialog._triggerInput?.('target_qty');
  assert.equal(
    String(deltaFieldFallback._html || '').includes('注意：目标数量低于'),
    false,
    'P1 #6: missing unsettled_out_breakdown must fall back uncovered_draft_out_qty to 0',
  );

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

test('V22-REQ-04: inventory ledger 6 control columns, KPI strip sync, and 4-section homologous drilldown modal', async () => {
  const src = fs.readFileSync(
    path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js'),
    'utf8',
  );
  const row = {
    row_id: 'WH1::ITEM-10',
    item_code: 'ITEM-10',
    item_name: '不锈钢法兰',
    warehouse: 'WH1',
    warehouse_name: '主仓库',
    qty: 20,
    uom: '件',
    tax_inclusive_rate: 113,
    amount: 2260,
    reserved_stock_qty: 7,
    unsettled_out_qty: 3,
    unsettled_out_breakdown: { draft_out_total_qty: 10, covered_draft_out_qty: 7, uncovered_draft_out_qty: 3 },
    pending_so_qty: 5,
    unsettled_in_qty: 4,
    pending_po_qty: 12,
    free_available_qty: 10,
    projected_available_qty: 21,
    prices: {},
  };
  let modalHtml = '';
  const routed = [];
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
  let lastDialog = null;
  let lastWrap = null;
  const page = {};
  const frappe = {
    pages: { 'hardware-inventory': page },
    boot: { lang: 'zh' },
    utils: { escape_html: String },
    defaults: { get_user_default: () => 'TestCo' },
    set_route: (...args) => routed.push(args),
    ui: {
      make_app_page: () => ({ main }),
      Dialog: class {
        constructor() {
          this.hidden = false;
          this.fields_dict = {
            body_html: {
              $wrapper: {
                html(v) { modalHtml = v; },
                find(sel) {
                  return {
                    on(ev, fn) {
                      lastWrap[sel] = fn;
                    },
                  };
                },
              },
            },
          };
          lastWrap = {};
          lastDialog = this;
        }
        show() {}
        hide() { this.hidden = true; }
      },
    },
    call: async ({ method }) => {
      if (method.endsWith('get_stock_lock_details')) {
        return {
          message: {
            summary: row,
            reservations: [
              { sre_name: 'SRE-001', sales_order: 'SO-001', customer: '客户甲', reserved_qty: 7, delivered_qty: 0, remaining_locked_qty: 7, status: 'Reserved', can_cancel: true },
            ],
            unsettled_out_docs: [
              { doctype: 'Delivery Note', doctype_label: '销售出库单', docname: 'DN-001', party: '客户甲', against_sales_order: 'SO-001', doc_qty: 4, lock_covered_qty: 4, net_uncovered_qty: 0, date: '2026-12-26', category: 'draft_out' },
              { doctype: 'Delivery Note', doctype_label: '销售出库单', docname: 'DN-002', party: '客户甲', against_sales_order: 'SO-001', doc_qty: 6, lock_covered_qty: 3, net_uncovered_qty: 3, date: '2026-12-26', category: 'draft_out' },
            ],
            unsettled_in_docs: [
              { doctype: 'Purchase Receipt', doctype_label: '采购入库单', docname: 'PR-001', party: '供应商甲', doc_qty: 4, qty: 4, date: '2026-12-26', category: 'draft_in' },
            ],
            pending_so_docs: [
              { doctype: 'Sales Order', doctype_label: '销售订单', docname: 'SO-002', party: '客户乙', qty: 5, date: '2026-12-26', category: 'pending_so' },
            ],
            pending_po_docs: [
              { doctype: 'Purchase Order', doctype_label: '采购订单', docname: 'PO-001', party: '供应商乙', qty: 12, date: '2026-12-26', category: 'pending_po' },
            ],
          },
        };
      }
      return {
        message: {
          company: 'TestCo',
          rows: [row],
          total_rows: 1,
          capabilities: { stock_edit_role_mode: 'director_direct', can_manage_inventory_ledger: true, can_export: true },
        },
      };
    },
  };

  vm.runInNewContext(src, { frappe });
  const wrapper = {};
  page.on_page_load(wrapper);
  await new Promise(resolve => setImmediate(resolve));
  const app = wrapper.hwInventoryApp;

  // Verify 6 control column headers & KPI strip totals
  for (const label of ['锁仓数量', '已出库未核算', '销售待发货', '已入库未核算', '采购在途', '可用数量']) {
    assert.ok(app.$thead.innerHTML.includes(label), `Table header must include ${label}`);
    assert.ok(app.$kpiStrip.innerHTML.includes(label), `KPI strip must include ${label}`);
  }
  assert.ok(app.$tbody.innerHTML.includes('hw-inv-badge is-pending-so'));
  assert.ok(app.$tbody.innerHTML.includes('hw-inv-badge is-pending-po'));

  // Open 4-section drilldown modal
  app.openLockDetailsDialog(row);
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(modalHtml.includes('data-section="reservations"'));
  assert.ok(modalHtml.includes('data-section="unsettled-out"'));
  assert.ok(modalHtml.includes('data-section="unsettled-in"'));
  assert.ok(modalHtml.includes('data-section="pending-orders"'));
  assert.ok(modalHtml.includes('原单数量') && modalHtml.includes('锁仓已覆盖') && modalHtml.includes('净占用自由库存'));
  assert.ok(modalHtml.includes('原单合计 10 · 锁仓已覆盖 7 · 净占用 3'));
  assert.ok(modalHtml.includes('DN-001') && modalHtml.includes('DN-002'));
  assert.ok(modalHtml.includes('PR-001') && modalHtml.includes('SO-002') && modalHtml.includes('PO-001'));

  // Clicking a document link hides modal and routes to Form
  lastWrap['[data-open-dt]'].call({ dataset: { openDt: 'Delivery Note', openDn: 'DN-002' } });
  assert.equal(lastDialog.hidden, true);
  assert.deepEqual(routed[0], ['Form', 'Delivery Note', 'DN-002']);

  // P1 #5: restricted anonymous summary rows & top permission notice
  const restrictedCall = frappe.call;
  frappe.call = async ({ method }) => {
    if (method.endsWith('get_stock_lock_details')) {
      return {
        message: {
          has_restricted_docs: true,
          summary: row,
          reservations: [
            { sre_name: 'SRE-001', sales_order: 'SO-001', customer: '客户甲', reserved_qty: 4, delivered_qty: 0, remaining_locked_qty: 4, status: 'Reserved', can_cancel: true },
            { is_restricted: true, sre_name: '（权限受限）', sales_order: '（权限受限）', customer: '—', reserved_qty: 3, delivered_qty: 0, remaining_locked_qty: 3, status: 'Reserved', can_cancel: false },
          ],
          unsettled_out_docs: [
            { doctype: 'Delivery Note', doctype_label: '销售出库单', docname: 'DN-001', party: '客户甲', against_sales_order: 'SO-001', doc_qty: 4, lock_covered_qty: 4, net_uncovered_qty: 0, date: '2026-12-26', category: 'draft_out' },
            { is_restricted: true, doctype_label: '受限单据（无权查看明细）', docname: '（权限受限）', party: '—', doc_qty: 6, lock_covered_qty: 3, net_uncovered_qty: 3, date: '—', category: 'restricted' },
          ],
          unsettled_in_docs: [
            { is_restricted: true, doctype_label: '受限单据（无权查看明细）', docname: '（权限受限）', party: '—', doc_qty: 4, qty: 4, date: '—', category: 'restricted' },
          ],
          pending_so_docs: [
            { is_restricted: true, doctype_label: '受限单据（无权查看明细）', docname: '（权限受限）', party: '—', qty: 5, date: '—', category: 'restricted' },
          ],
          pending_po_docs: [
            { is_restricted: true, doctype_label: '受限单据（无权查看明细）', docname: '（权限受限）', party: '—', qty: 12, date: '—', category: 'restricted' },
          ],
        },
      };
    }
    return restrictedCall({ method });
  };
  app.openLockDetailsDialog(row);
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(
    modalHtml.includes('部分关联单据受当前岗位权限限制，已以脱敏汇总行展示'),
    'P1 #5: modal must display top permission notice when has_restricted_docs=true',
  );
  assert.ok(modalHtml.includes('hw-inv-restricted-doc'), 'P1 #5: restricted row docname must render non-clickable italic span');
  assert.ok(modalHtml.includes('受限单据（无权查看明细）'));
  assert.doesNotMatch(modalHtml, /data-open-dn="（权限受限）"/, 'P1 #5: restricted row must NOT render data-open-dt/dn button');
  assert.ok(modalHtml.includes('原单合计 10 · 锁仓已覆盖 7 · 净占用 3'), 'P1 #5: subtotals must still strictly equal summary');

  // Round-2 P1 #5: non-SO reservation links to actual voucher_type/voucher_no, never renders Release Lock,
  // blank voucherNo renders non-clickable gray text, and cancel click handler refuses non-SO / blank voucherNo.
  let confirmCalls = 0;
  let cancelApiCalls = 0;
  frappe.confirm = () => { confirmCalls += 1; };
  frappe.call = async ({ method }) => {
    if (method.endsWith('manage_sales_order_reservation')) {
      cancelApiCalls += 1;
      return { message: { message: 'ok' } };
    }
    if (method.endsWith('get_stock_lock_details')) {
      return {
        message: {
          has_restricted_docs: false,
          summary: row,
          reservations: [
            { sre_name: 'SRE-SO', voucher_type: 'Sales Order', voucher_no: 'SO-100', sales_order: 'SO-100', customer: '客户甲', reserved_qty: 3, delivered_qty: 0, remaining_locked_qty: 3, status: 'Reserved', can_cancel: true },
            { sre_name: 'SRE-STE', voucher_type: 'Stock Entry', voucher_no: 'MAT-STE-200', sales_order: null, party: '—', reserved_qty: 2, delivered_qty: 0, remaining_locked_qty: 2, status: 'Reserved', can_cancel: true },
            { sre_name: 'SRE-EMPTY', voucher_type: 'Sales Order', voucher_no: '', sales_order: '', customer: '客户乙', reserved_qty: 2, delivered_qty: 0, remaining_locked_qty: 2, status: 'Reserved', can_cancel: true },
          ],
          unsettled_out_docs: [],
          unsettled_in_docs: [],
          pending_so_docs: [],
          pending_po_docs: [],
        },
      };
    }
    return restrictedCall({ method });
  };
  app.openLockDetailsDialog(row);
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(modalHtml.includes('data-open-dt="Sales Order" data-open-dn="SO-100"'), 'P1 #5: SO reservation must link to Sales Order');
  assert.ok(modalHtml.includes('data-open-dt="Stock Entry" data-open-dn="MAT-STE-200"'), 'P1 #5: non-SO reservation must link to its own voucher_type');
  assert.equal(modalHtml.includes('data-open-dn=""'), false, 'P1 #5: empty voucherNo must never render an empty link');
  assert.ok(modalHtml.includes('data-voucher-type="Sales Order" data-so="SO-100" data-sre="SRE-SO"'), 'P1 #5: valid SO reservation renders Release Lock');
  assert.equal(modalHtml.includes('data-sre="SRE-STE"'), false, 'P1 #5: non-SO reservation must render View Only, never Release Lock');
  assert.equal(modalHtml.includes('data-sre="SRE-EMPTY"'), false, 'P1 #5: blank voucherNo must render View Only, never Release Lock');

  routed.length = 0;
  lastWrap['[data-open-dt]'].call({ dataset: { openDt: 'Stock Entry', openDn: 'MAT-STE-200' } });
  assert.deepEqual(routed[0], ['Form', 'Stock Entry', 'MAT-STE-200'], 'P1 #5: clicking non-SO reservation routes to Stock Entry form');

  // Guard in cancel click handler blocks non-SO and blank SO even if invoked directly
  lastWrap['.hw-inv-cancel-sre'].call({}, { currentTarget: { dataset: { voucherType: 'Stock Entry', so: 'MAT-STE-200', sre: 'SRE-STE' } } });
  lastWrap['.hw-inv-cancel-sre'].call({}, { currentTarget: { dataset: { voucherType: 'Sales Order', so: '', sre: 'SRE-EMPTY' } } });
  assert.equal(confirmCalls, 0, 'P1 #5: cancel handler must never confirm non-SO or blank voucher');
  assert.equal(cancelApiCalls, 0, 'P1 #5: cancel handler must never call manage_sales_order_reservation for non-SO');
});

test('V22-REQ-05: Returned workflow state badge, orange return reason banner & mandatory return reason modal on all 9 approval doctypes', async () => {
  // 1. workbench_list.js indicator for Returned (zh & en) + Rejected preserved
  const listSrc = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/workbench_list.js'), 'utf8');
  const listFrappe = {
    boot: { lang: 'zh' },
    utils: { escape_html: String },
    listview_settings: {},
  };
  vm.runInNewContext(listSrc, { frappe: listFrappe, document: {} });
  const poList = { get_indicator_html: () => '<span data-filter="workflow_state,=,Pending">Pending</span>' };
  listFrappe.listview_settings['Purchase Order'].onload(poList);
  const zhReturned = poList.get_indicator_html({ docstatus: 0, workflow_state: 'Returned' }, true);
  assert.ok(zhReturned.includes('orange') && zhReturned.includes('已退回待修改'));
  listFrappe.boot.lang = 'en';
  const enReturned = poList.get_indicator_html({ docstatus: 0, workflow_state: 'Returned' }, true);
  assert.ok(enReturned.includes('orange') && enReturned.includes('Returned for Revision'));

  // 2. workbench_form.js mounts before_workflow_action on all 9 approval doctypes (P0 #1 atomic return)
  const formSrc = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/workbench_form.js'), 'utf8');
  const formHooks = new Map();
  const calls = [];
  const msgprints = [];
  const alerts = [];
  let unfreezeCount = 0;
  let lastDialog = null;
  const formFrappe = {
    boot: { lang: 'zh' },
    utils: { escape_html: String },
    dom: { unfreeze() { unfreezeCount += 1; } },
    msgprint: m => msgprints.push(m),
    show_alert: m => alerts.push(m),
    ui: {
      form: { on: (dt, handlers) => formHooks.set(dt, handlers) },
      Dialog: class {
        constructor(opts) {
          this.opts = opts;
          this.hidden = false;
          this.$wrapper = { on() {} };
          lastDialog = this;
        }
        show() {}
        hide() { this.hidden = true; }
        disable_primary_action() {}
        enable_primary_action() {}
      },
    },
    call: async req => {
      calls.push(req);
      return { message: { ok: true } };
    },
  };
  vm.runInNewContext(formSrc, {
    frappe: formFrappe,
    document: {},
    $: () => ({ ready: fn => fn() }),
    window: {},
  });

  const nineDoctypes = [
    'Purchase Order', 'Purchase Receipt', 'Purchase Invoice',
    'Sales Order', 'Delivery Note', 'Sales Invoice',
    'Stock Entry', 'Stock Reconciliation', 'Payment Entry',
  ];
  for (const dt of nineDoctypes) {
    assert.equal(typeof formHooks.get(dt)?.before_workflow_action, 'function', `${dt} must define before_workflow_action`);
  }
  assert.equal(formHooks.get('Quotation')?.before_workflow_action, undefined, 'Quotation is not in the 9 approval workflows');

  // Refresh sets orange indicator & orange intro banner for Returned with custom_return_reason
  const indicators = [];
  const intros = [];
  const returnedFrm = {
    doctype: 'Purchase Order',
    doc: { name: 'PO-009', docstatus: 0, workflow_state: 'Returned', custom_return_reason: '单价偏高请核对' },
    fields_dict: {},
    page: { set_indicator: (label, color) => indicators.push({ label, color }) },
    set_intro: (msg, color) => intros.push({ msg, color }),
    set_df_property() {},
  };
  formHooks.get('Purchase Order').refresh(returnedFrm);
  assert.deepEqual(indicators[0], { label: '已退回待修改', color: 'orange' });
  assert.equal(intros[0].color, 'orange');
  assert.ok(intros[0].msg.includes('单价偏高请核对') && intros[0].msg.includes('重新提交审批'));

  // Non-"退回" action returns undefined immediately without opening modal
  lastDialog = null;
  const approveRet = formHooks.get('Purchase Order').before_workflow_action({
    doctype: 'Purchase Order',
    doc: { name: 'PO-009', modified: '2026-12-26 10:00:00' },
    selected_workflow_action: '批准',
  });
  assert.equal(approveRet, undefined);
  assert.equal(lastDialog, null);

  // P0 #1: "退回" unfreezes, blocks blank & >500 chars, cancel leaves Promise pending (zero unhandled rejection)
  const cancelFrm = {
    doctype: 'Purchase Order',
    doc: { name: 'PO-009', modified: '2026-12-26 10:00:00' },
    selected_workflow_action: '退回',
  };
  const cancelPromise = formHooks.get('Purchase Order').before_workflow_action(cancelFrm);
  assert.equal(unfreezeCount, 1, 'before_workflow_action must call frappe.dom.unfreeze()');
  let cancelSettled = false;
  cancelPromise.then(() => { cancelSettled = true; }, () => { cancelSettled = true; });
  await lastDialog.opts.primary_action({ reason: '   ' });
  assert.equal(calls.length, 0, 'Blank reason must not call return_document_for_revision');
  assert.ok(msgprints.some(m => String(m.message || '').includes('不能为空')));

  await lastDialog.opts.primary_action({ reason: '字'.repeat(501) });
  assert.equal(calls.length, 0, 'Reason > 500 chars must not call return_document_for_revision');
  assert.ok(msgprints.some(m => String(m.message || '').includes('500')));

  lastDialog.opts.secondary_action();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(cancelSettled, false, 'Cancel must neither resolve nor reject (prevents unhandled rejection in Frappe workflow.js)');
  assert.equal(cancelFrm.selected_workflow_action, null, 'Cancel must clear selected_workflow_action');
  assert.equal(lastDialog.hidden, true);

  // Valid reason calls single atomic endpoint return_document_for_revision with expected_modified locked at dialog open, reloads doc, keeps Promise pending
  let reloaded = 0;
  const okFrm = {
    doctype: 'Sales Order',
    doc: { name: 'SO-009', modified: '2026-12-26 10:05:00.123456' },
    selected_workflow_action: '退回',
    reload_doc() { reloaded += 1; },
  };
  const okPromise = formHooks.get('Sales Order').before_workflow_action(okFrm);
  let okSettled = false;
  okPromise.then(() => { okSettled = true; }, () => { okSettled = true; });
  // Simulate background form refresh mutating frm.doc.modified while dialog is open
  okFrm.doc.modified = '2026-12-26 10:09:59.999999';
  await lastDialog.opts.primary_action({ reason: '请补充交货日期与客户折扣依据' });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(okSettled, false, 'Confirmed atomic return must keep Promise pending to prevent duplicate native apply_workflow');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].method, 'hardware_erp.enterprise_roles.return_document_for_revision');
  assert.deepEqual({ ...calls[0].args }, {
    doctype: 'Sales Order',
    docname: 'SO-009',
    reason: '请补充交货日期与客户折扣依据',
    expected_modified: '2026-12-26 10:05:00.123456',
  });
  assert.equal(okFrm.selected_workflow_action, null);
  assert.equal(reloaded, 1);
  assert.ok(alerts.some(a => a.indicator === 'green'));

  // Round-2 P1 #1: blank frm.doc.modified blocks dialog open, prompts refresh, clears action & stays pending
  lastDialog = null;
  msgprints.length = 0;
  const missingModFrm = {
    doctype: 'Purchase Order',
    doc: { name: 'PO-010', modified: '   ' },
    selected_workflow_action: '退回',
  };
  const missingModPromise = formHooks.get('Purchase Order').before_workflow_action(missingModFrm);
  let missingSettled = false;
  missingModPromise.then(() => { missingSettled = true; }, () => { missingSettled = true; });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(lastDialog, null, 'P1 #1: missing modified timestamp must not open return reason dialog');
  assert.equal(missingModFrm.selected_workflow_action, null, 'P1 #1: missing modified must clear selected_workflow_action');
  assert.equal(missingSettled, false, 'P1 #1: missing modified must keep Promise pending to stop native workflow');
  assert.ok(msgprints.some(m => String(m.title || '').includes('请先刷新单据')), 'P1 #1: must prompt user to refresh document');
  assert.equal(calls.length, 1, 'P1 #1: missing modified must not call backend');
});

test('V22-REQ-07: executive dashboard role-scoped mounting (full / inventory_only / none), 15 clickable metrics & drilldown navigation', async () => {
  const dashSrc = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/workbench_dashboard.js'), 'utf8');
  const wbSrc = fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/public/js/workbench.js'), 'utf8');

  const fullPayload = {
    company: '主业务公司',
    companies: [{ name: '主业务公司', company_name: '主业务公司' }],
    currency: 'CNY',
    month: '2026-12',
    slow_days: 90,
    as_of: '2026-12-26 10:00:00',
    access: { enabled: true, scope: 'full', sections: { sales: true, inventory: true, finance: true } },
    sections: {
      sales: {
        accessible: true,
        metrics: {
          today_sales: { metric_key: 'today_sales', value: 12000, display: '¥12,000.00', count: 2 },
          month_sales: { metric_key: 'month_sales', value: 85000, display: '¥85,000.00', count: 10 },
          actual_gross_profit: { metric_key: 'actual_gross_profit', value: 15000, display: '¥15,000.00', margin_pct: 17.6, missing_cost_count: 1, status: 'pending_verification' },
          customer_sales_ranking: { metric_key: 'customer_sales_ranking', items: [{ party: '客户A', party_name: '客户A', amount: 50000, doc_count: 3, share_pct: 58.8 }] },
          salesperson_performance: { metric_key: 'salesperson_performance', items: [{ salesperson: 'sales1', salesperson_name: '业务员甲', invoice_amount: 40000, order_amount: 45000, doc_count: 4, share_pct: 47.1 }] },
        },
      },
      inventory: {
        accessible: true,
        metrics: {
          inventory_total_value: { metric_key: 'inventory_total_value', value: 240000, display: '¥240,000.00', cost_value: 195000 },
          shortage_items: { metric_key: 'shortage_items', value: 2, display: '2 种', total_shortage_qty: 18 },
          slow_moving_items: { metric_key: 'slow_moving_items', value: 3, display: '3 种', amount: 9800 },
          inventory_turnover_days: { metric_key: 'inventory_turnover_days', value: null, display: '暂无动销（待核实）', status: 'pending_verification' },
          pending_delivery_orders: { metric_key: 'pending_delivery_orders', value: 4, display: '4 单', pending_amount: 32000 },
        },
      },
      finance: {
        accessible: true,
        metrics: {
          accounts_receivable: { metric_key: 'accounts_receivable', value: 45000, display: '¥45,000.00', count: 5 },
          accounts_payable: { metric_key: 'accounts_payable', value: 21000, display: '¥21,000.00', count: 3 },
          overdue_receivables: { metric_key: 'overdue_receivables', value: 8000, display: '¥8,000.00', count: 2, aging: { d1_30: 5000, d31_60: 3000, d61_90: 0, d90_plus: 0 } },
          today_payments: { metric_key: 'today_payments', received: 10000, paid: 4000, net: 6000, display: '¥6,000.00' },
          month_collection_rate: { metric_key: 'month_collection_rate', value: null, display: '暂无开票（待核实）', status: 'pending_verification' },
        },
      },
    },
  };

  const apiCalls = [];
  const routed = [];
  let drillHtml = '';
  let drillBindMap = {};
  let drillDialog = null;

  const makeEl = () => ({
    innerHTML: '',
    textContent: '',
    value: '',
    dataset: {},
    style: {},
    classes: new Set(),
    get classList() {
      return { toggle: (name, on) => (on ? this.classes.add(name) : this.classes.delete(name)), add() {} };
    },
    addEventListener(ev, fn) { this[ev] = fn; },
    querySelector(sel) {
      if (!this._children) this._children = new Map();
      if (!this._children.has(sel)) this._children.set(sel, makeEl());
      return this._children.get(sel);
    },
    querySelectorAll: () => [],
  });

  const sandboxWindow = {};
  const frappe = {
    boot: { lang: 'zh' },
    utils: { escape_html: String },
    defaults: { get_user_default: () => '主业务公司' },
    datetime: { get_today: () => '2026-12-26' },
    route_options: null,
    set_route: (...args) => routed.push(args),
    ui: {
      Dialog: class {
        constructor(opts) {
          this.opts = opts;
          this.hidden = false;
          this.title = opts.title;
          this.fields_dict = {
            body_html: {
              $wrapper: {
                html(v) { drillHtml = v; },
                find(sel) {
                  return { on(ev, fn) { drillBindMap[sel] = fn; } };
                },
              },
            },
          };
          drillBindMap = {};
          drillDialog = this;
        }
        set_title(t) { this.title = t; }
        show() {}
        hide() { this.hidden = true; }
      },
    },
    call: async req => {
      apiCalls.push(req);
      if (req.method === 'hardware_erp.executive_dashboard.get_executive_dashboard') {
        return { message: currentPayload };
      }
      if (req.method === 'hardware_erp.executive_dashboard.get_dashboard_drilldown') {
        return {
          message: {
            title: '逾期欠款明细',
            subtitle: '按逾期天数降序展示',
            formula_note: '已提交未结清且到期日早于今日',
            summary_cards: [{ label: '逾期总额', value: '¥8,000.00', tone: 'danger' }],
            subtabs: [
              { key: 'ar_overdue', label: '应收逾期', active: true },
              { key: 'ap_overdue', label: '应付逾期', active: false },
            ],
            columns: [
              { key: 'docname', label: '单号', type: 'doc_link' },
              { key: 'amount', label: '金额', type: 'money' },
            ],
            rows: [
              { docname: 'SINV-2026-0001', amount: 8000, route_target: { type: 'form', doctype: 'Sales Invoice', name: 'SINV-2026-0001' } },
            ],
            secondary_table: {
              title: '关联收款核销',
              columns: [{ key: 'docname', label: '收款单', type: 'doc_link' }],
              rows: [{ docname: 'PE-2026-0001', route_target: { type: 'inventory', warehouse: '主仓库', item_code: 'ITEM-1' } }],
            },
            page: 1,
            page_size: 50,
            total: 1,
          },
        };
      }
      return { message: {} };
    },
  };

  let currentPayload = fullPayload;
  vm.runInNewContext(dashSrc, { frappe, window: sandboxWindow });
  assert.equal(typeof sandboxWindow.hardware_dashboard?.mount, 'function');
  assert.equal(typeof sandboxWindow.hardware_dashboard?.openDrilldown, 'function');

  // 1. scope === "none" mounts nothing and makes ZERO API calls
  const noneHost = makeEl();
  const noneView = sandboxWindow.hardware_dashboard.mount(noneHost, { dashboard_access: { enabled: false, scope: 'none' } });
  assert.equal(noneView, null);
  assert.equal(apiCalls.length, 0, 'scope=none must make zero dashboard API calls');

  // 2. scope === "full" renders all 3 domains & all 15 clickable metrics + amber pending badges
  const fullHost = makeEl();
  const fullView = sandboxWindow.hardware_dashboard.mount(fullHost, { dashboard_access: { enabled: true, scope: 'full' } });
  await new Promise(resolve => setImmediate(resolve));
  const fullHtml = fullView.$body.innerHTML;
  assert.ok(fullHtml.includes('data-domain="sales"'));
  assert.ok(fullHtml.includes('data-domain="inventory"'));
  assert.ok(fullHtml.includes('data-domain="finance"'));
  const expected15Keys = [
    'today_sales', 'month_sales', 'actual_gross_profit', 'customer_sales_ranking', 'salesperson_performance',
    'inventory_total_value', 'shortage_items', 'slow_moving_items', 'inventory_turnover_days', 'pending_delivery_orders',
    'accounts_receivable', 'accounts_payable', 'overdue_receivables', 'today_payments', 'month_collection_rate',
  ];
  for (const key of expected15Keys) {
    assert.ok(fullHtml.includes(`data-metric-key="${key}"`), `Full dashboard must render clickable metric ${key}`);
  }
  assert.ok(fullHtml.includes('待核实'), 'Pending metrics must display 待核实 badge');
  assert.ok(fullHtml.includes('暂无动销'), 'Zero COGS turnover must display 暂无动销');
  assert.ok(fullHtml.includes('暂无开票'), 'Zero invoiced collection rate must display 暂无开票');
  assert.ok(fullHtml.includes('data-filter-party="客户A"'), 'Ranking rows must carry data-filter-party');
  assert.ok(fullHtml.includes('data-filter-party="sales1"') && fullHtml.includes('¥40,000.00'), 'Salesperson ranking must render invoice_amount and salesperson key');

  // 3. scope === "inventory_only" renders ONLY inventory domain (5 metrics, zero sales/finance DOM)
  currentPayload = {
    ...fullPayload,
    access: { enabled: true, scope: 'inventory_only', sections: { sales: false, inventory: true, finance: false } },
    sections: {
      sales: { accessible: false, metrics: {} },
      inventory: fullPayload.sections.inventory,
      finance: { accessible: false, metrics: {} },
    },
  };
  const invHost = makeEl();
  const invView = sandboxWindow.hardware_dashboard.mount(invHost, { dashboard_access: { enabled: true, scope: 'inventory_only' } });
  await new Promise(resolve => setImmediate(resolve));
  const invHtml = invView.$body.innerHTML;
  assert.equal(invHtml.includes('data-domain="sales"'), false, 'inventory_only must not render sales domain');
  assert.equal(invHtml.includes('data-domain="finance"'), false, 'inventory_only must not render finance domain');
  assert.ok(invHtml.includes('data-domain="inventory"'), 'inventory_only must render inventory domain');
  assert.equal(invView.$title.textContent, '库存经营看板');

  // 4. Drilldown modal renders summary_cards, subtabs, primary/secondary tables & routes to Form and Inventory
  sandboxWindow.hardware_dashboard.openDrilldown({ metricKey: 'overdue_receivables', company: '主业务公司', month: '2026-12', slowDays: 90 });
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(drillHtml.includes('应收逾期') && drillHtml.includes('应付逾期'));
  assert.ok(drillHtml.includes('SINV-2026-0001') && drillHtml.includes('PE-2026-0001'));
  assert.ok(drillHtml.includes('统计口径：'));

  drillBindMap['[data-route-target]'].call({
    dataset: { routeTarget: JSON.stringify({ type: 'form', doctype: 'Sales Invoice', name: 'SINV-2026-0001' }) },
    closest: () => ({ dataset: { rowIdx: '0' } }),
  });
  assert.equal(drillDialog.hidden, true);
  assert.deepEqual(routed[0], ['Form', 'Sales Invoice', 'SINV-2026-0001']);

  drillBindMap['[data-route-target]'].call({
    dataset: { routeTarget: JSON.stringify({ type: 'inventory', warehouse: '主仓库', item_code: 'ITEM-1' }) },
    closest: () => ({ dataset: { rowIdx: '0' } }),
  });
  assert.deepEqual(
    { ...frappe.route_options },
    { company: '主业务公司', warehouse: '主仓库', keyword: 'ITEM-1' },
  );
  assert.deepEqual(routed[1], ['hardware-inventory']);

  // 5. workbench.js mounts hw-dashboard-host above hw-grid only when enabled
  assert.ok(wbSrc.includes('hw-dashboard-host') && wbSrc.includes('window.hardware_dashboard'));
  assert.ok(wbSrc.indexOf('hw-dashboard-host') > wbSrc.indexOf('hw-intro'));
  assert.ok(wbSrc.indexOf('hw-dashboard-host') < wbSrc.indexOf('hw-grid'));

  // 6. P1 #14 & P2 #18: base currency never mislabeled with foreign row.currency, currency_breakdown shown,
  //    status=warn renders 风险预警 (NEVER 待核实), and secondary_table supports split tabs + pagination
  const multiWarnPayload = {
    ...fullPayload,
    company_currency: 'CNY',
    currency: 'CNY',
    sections: {
      ...fullPayload.sections,
      sales: {
        accessible: true,
        metrics: {
          ...fullPayload.sections.sales.metrics,
          today_sales: {
            metric_key: 'today_sales',
            value: 17200,
            display: '¥17,200.00',
            count: 2,
            status: 'ok',
            currency_breakdown: [
              { currency: 'CNY', amount: 10000, base_amount: 10000, doc_count: 1 },
              { currency: 'USD', amount: 1000, base_amount: 7200, doc_count: 1 },
            ],
          },
        },
      },
      inventory: {
        accessible: true,
        metrics: {
          ...fullPayload.sections.inventory.metrics,
          inventory_turnover_days: {
            metric_key: 'inventory_turnover_days',
            value: 125.4,
            display: '125.4 天',
            status: 'warn',
          },
        },
      },
      finance: {
        accessible: true,
        metrics: {
          ...fullPayload.sections.finance.metrics,
          month_collection_rate: {
            metric_key: 'month_collection_rate',
            value: 62.5,
            display: '62.5%',
            status: 'warn',
          },
        },
      },
    },
  };
  currentPayload = multiWarnPayload;
  const warnHost = makeEl();
  const warnView = sandboxWindow.hardware_dashboard.mount(warnHost, { dashboard_access: { enabled: true, scope: 'full' } });
  await new Promise(resolve => setImmediate(resolve));
  const warnHtml = warnView.$body.innerHTML;
  // P1 #14: multi-currency breakdown displayed on card with original USD & base CNY total
  assert.ok(warnHtml.includes('USD $1,000.00') && warnHtml.includes('本位币合计 ¥17,200.00'), 'P1 #14: card must show currency_breakdown');
  // P2 #18: status=warn on turnover (125.4 天) and collection rate (62.5%) must show 风险预警 and NEVER 待核实
  const turnoverCardMatch = warnHtml.match(/data-metric-key="inventory_turnover_days"[\s\S]*?<\/button>/);
  assert.ok(turnoverCardMatch, 'turnover card must render');
  assert.ok(turnoverCardMatch[0].includes('125.4 天') && turnoverCardMatch[0].includes('风险预警'), 'P2 #18: warn turnover must show 风险预警');
  assert.equal(turnoverCardMatch[0].includes('待核实'), false, 'P2 #18: warn turnover must NEVER show 待核实');

  const collCardMatch = warnHtml.match(/data-metric-key="month_collection_rate"[\s\S]*?<\/button>/);
  assert.ok(collCardMatch, 'collection rate card must render');
  assert.ok(collCardMatch[0].includes('62.5%') && collCardMatch[0].includes('风险预警'), 'P2 #18: warn collection rate must show 风险预警');
  assert.equal(collCardMatch[0].includes('待核实'), false, 'P2 #18: warn collection rate must NEVER show 待核实');

  // Drilldown P1 #14 + P2 #18: USD invoice row with CNY base amount must render ¥7,200.00 (NOT $7,200.00),
  // plus currency_breakdown banner and secondary_table split tabs & pagination
  const origCall = frappe.call;
  frappe.call = async req => {
    if (req.method === 'hardware_erp.executive_dashboard.get_dashboard_drilldown') {
      return {
        message: {
          title: '2026-12 本月回款率分子/分母核对明细',
          company_currency: 'CNY',
          currency: 'CNY',
          primary_title: '分子：本月收款单',
          currency_breakdown: [
            { currency: 'CNY', amount: 10000, base_amount: 10000, doc_count: 1 },
            { currency: 'USD', amount: 1000, base_amount: 7200, doc_count: 1 },
          ],
          columns: [
            { key: 'docname', label: '收款单号', type: 'doc_link' },
            { key: 'base_net_total', label: '本位币金额', type: 'currency' },
          ],
          rows: [
            { docname: 'PE-USD-001', currency: 'USD', base_net_total: 7200, route_target: { type: 'form', doctype: 'Payment Entry', name: 'PE-USD-001' } },
          ],
          total_rows: 1,
          page: 1,
          page_size: 50,
          secondary_table: {
            title: '分母明细：2026-12 销售发票（3 张）',
            page_size: 2,
            columns: [
              { key: 'docname', label: '销售发票', type: 'doc_link' },
              { key: 'base_grand_total', label: '发票本位币总额', type: 'currency' },
            ],
            rows: [
              { docname: 'SINV-1', currency: 'USD', base_grand_total: 7200 },
              { docname: 'SINV-2', currency: 'CNY', base_grand_total: 5000 },
              { docname: 'SINV-3', currency: 'CNY', base_grand_total: 3000 },
            ],
          },
        },
      };
    }
    return origCall(req);
  };
  sandboxWindow.hardware_dashboard.openDrilldown({ metricKey: 'month_collection_rate', company: '主业务公司', month: '2026-12' });
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(drillHtml.includes('¥7,200.00'), 'P1 #14: base-currency cell must use ¥ for CNY company');
  assert.equal(drillHtml.includes('$7,200.00'), false, 'P1 #14: must NEVER mislabel CNY base amount with foreign $ symbol');
  assert.ok(drillHtml.includes('多币种原币汇总：') && drillHtml.includes('USD $1,000.00'));
  // P2 #18: secondary_table split tabs, record count & pagination (page 1 shows SINV-1/SINV-2, page 2 shows SINV-3)
  assert.ok(drillHtml.includes('双表对照') && drillHtml.includes('共 3 条记录') && drillHtml.includes('第 1 / 2 页'));
  assert.ok(drillHtml.includes('SINV-1') && drillHtml.includes('SINV-2') && !drillHtml.includes('SINV-3'));
  drillBindMap['.hw-dash-sec-next']();
  assert.ok(drillHtml.includes('第 2 / 2 页') && drillHtml.includes('SINV-3') && !drillHtml.includes('SINV-1'));
  drillBindMap['.hw-dash-split-tab'].call({ dataset: { splitView: 'secondary' } });
  assert.equal(drillHtml.includes('data-table-role="primary"'), false, 'P2 #18: switching to secondary view hides primary table');
  assert.ok(drillHtml.includes('data-table-role="secondary"'));

  // 7. Round-2 P2 #17: month_sales & overdue_receivables drilldown subtabs reset page=1, send subtab, and update summary/rows/total
  const subtabCalls = [];
  frappe.call = async req => {
    if (req.method === 'hardware_erp.executive_dashboard.get_dashboard_drilldown') {
      subtabCalls.push({ ...req.args });
      if (req.args.metric_key === 'month_sales') {
        const sub = req.args.subtab || 'all';
        const bySubtab = {
          all: {
            summary_cards: [{ label: '净销售额合计', value: '¥85,000.00', tone: 'good' }],
            rows: req.args.page === 2
              ? [{ docname: 'SINV-PAGE-2', base_net_total: 10000 }]
              : [{ docname: 'SINV-ALL-1', base_net_total: 50000 }],
            total_rows: 60,
          },
          normal: {
            summary_cards: [{ label: '正常开票合计', value: '¥90,000.00', tone: 'good' }],
            rows: [{ docname: 'SINV-NORM-1', base_net_total: 90000 }],
            total_rows: 2,
          },
          return: {
            summary_cards: [{ label: '红字退货合计', value: '-¥5,000.00', tone: 'warn' }],
            rows: [{ docname: 'SINV-RET-1', base_net_total: -5000 }],
            total_rows: 1,
          },
          unpaid: {
            summary_cards: [{ label: '未结清合计', value: '¥0.00', tone: 'default' }],
            rows: [],
            total_rows: 0,
          },
        };
        const cur = bySubtab[sub] || bySubtab.all;
        return {
          message: {
            title: '2026-12 本月销售额明细',
            company_currency: 'CNY',
            currency: 'CNY',
            summary_cards: cur.summary_cards,
            subtabs: [
              { key: 'all', label: '全部', count: 60, active: true },
              { key: 'normal', label: '正常开票', count: 2 },
              { key: 'return', label: '红字退货', count: 1 },
              { key: 'unpaid', label: '未结清', count: 0 },
            ],
            active_subtab: sub,
            columns: [
              { key: 'docname', label: '发票单号', type: 'doc_link' },
              { key: 'base_net_total', label: '净销售额', type: 'currency' },
            ],
            rows: cur.rows,
            total_rows: cur.total_rows,
            page: req.args.page,
            page_size: 50,
          },
        };
      }
      if (req.args.metric_key === 'overdue_receivables') {
        const sub = req.args.subtab || 'receivable';
        return {
          message: {
            title: '逾期欠款明细',
            company_currency: 'CNY',
            currency: 'CNY',
            summary_cards: [{ label: sub === 'payable' ? '应付逾期总额' : '应收逾期总额', value: sub === 'payable' ? '¥3,200.00' : '¥8,000.00' }],
            subtabs: [
              { key: 'receivable', label: '应收逾期 (2)', active: sub === 'receivable' },
              { key: 'payable', label: '应付逾期 (1)', active: sub === 'payable' },
            ],
            active_subtab: sub,
            columns: [{ key: 'docname', label: '单号', type: 'doc_link' }],
            rows: [{ docname: sub === 'payable' ? 'PINV-OVERDUE-1' : 'SINV-OVERDUE-1' }],
            total_rows: sub === 'payable' ? 1 : 2,
            page: req.args.page,
            page_size: 50,
          },
        };
      }
    }
    return origCall(req);
  };

  sandboxWindow.hardware_dashboard.openDrilldown({ metricKey: 'month_sales', company: '主业务公司', month: '2026-12' });
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(drillHtml.includes('全部 (60)') && drillHtml.includes('正常开票 (2)') && drillHtml.includes('红字退货 (1)') && drillHtml.includes('未结清 (0)'));
  assert.ok(drillHtml.includes('SINV-ALL-1') && drillHtml.includes('共 60 条记录 · 第 1 / 2 页'));

  // Navigate to page 2 first, then switch subtab -> must reset page to 1 and send subtab='return'
  drillBindMap['.hw-dash-drill-next']();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(subtabCalls.at(-1).page, 2);
  assert.ok(drillHtml.includes('SINV-PAGE-2'));

  drillBindMap['.hw-dash-drill-tab:not(.hw-dash-split-tab)'].call({ dataset: { subtabIdx: '2', subtabKey: 'return', subtabMetric: '' } });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(subtabCalls.at(-1).page, 1, 'P2 #17: switching subtab must reset page to 1');
  assert.equal(subtabCalls.at(-1).subtab, 'return', 'P2 #17: switching subtab must pass subtab parameter');
  assert.ok(drillHtml.includes('红字退货合计') && drillHtml.includes('SINV-RET-1') && drillHtml.includes('共 1 条记录 · 第 1 / 1 页'));
  assert.match(drillHtml, /aria-selected="true"[^>]*data-subtab-key="return"/, 'P2 #17: active_subtab must take precedence over stale tab.active');

  // Switching to empty subtab ('unpaid') updates total count to 0 cleanly
  drillBindMap['.hw-dash-drill-tab:not(.hw-dash-split-tab)'].call({ dataset: { subtabIdx: '3', subtabKey: 'unpaid', subtabMetric: '' } });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(subtabCalls.at(-1).subtab, 'unpaid');
  assert.equal(subtabCalls.at(-1).page, 1);
  assert.ok(drillHtml.includes('未结清合计') && drillHtml.includes('共 0 条记录 · 第 1 / 1 页'));

  // Overdue receivables subtab switching ('receivable' -> 'payable')
  sandboxWindow.hardware_dashboard.openDrilldown({ metricKey: 'overdue_receivables', company: '主业务公司', month: '2026-12' });
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(drillHtml.includes('应收逾期总额') && drillHtml.includes('SINV-OVERDUE-1') && drillHtml.includes('共 2 条记录'));
  drillBindMap['.hw-dash-drill-tab:not(.hw-dash-split-tab)'].call({ dataset: { subtabIdx: '1', subtabKey: 'payable', subtabMetric: '' } });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(subtabCalls.at(-1).subtab, 'payable');
  assert.equal(subtabCalls.at(-1).page, 1);
  assert.ok(drillHtml.includes('应付逾期总额') && drillHtml.includes('PINV-OVERDUE-1') && drillHtml.includes('共 1 条记录'));
});
