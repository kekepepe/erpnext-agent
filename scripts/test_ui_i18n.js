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

test('CR-008: workbench_catalog.json places hardware-inventory first under stock and preserves Product Inventory report', () => {
  const catalog = JSON.parse(
    fs.readFileSync(path.join(ROOT, 'apps/erpnext_zh/erpnext_zh/workbench_catalog.json'), 'utf8')
  );
  const stockGroup = catalog.find(group => group.id === 'stock');
  assert.ok(stockGroup, 'stock group must exist in workbench_catalog.json');
  assert.equal(stockGroup.items[0].id, 'hardware-inventory');
  assert.equal(stockGroup.items[0].label, '商品库存');
  assert.equal(stockGroup.items[0].label_en, 'Product Inventory');
  assert.equal(stockGroup.items[0].page, 'hardware-inventory');
  assert.ok(
    stockGroup.items.some(item => item.id === 'product-inventory' && item.report === 'Product Inventory'),
    'product-inventory report entry must remain preserved',
  );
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
