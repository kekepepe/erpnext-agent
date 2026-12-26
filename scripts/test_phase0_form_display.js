/* Offline contract checks for native presentation hooks; no browser or ERP writes. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const hooks = new Map();
const translations = {'P0 Claw Hammer': '测试羊角锤', 'To Receive and Bill': '待收货及开票'};
const context = {
    document: {}, Node: {TEXT_NODE: 3},
    $: () => ({ready: fn => fn()}),
    __: value => translations[value] || value,
    frappe: {
        boot: {lang: 'zh'},
        form: {link_formatters: {Item: (value, doc) => doc.item_name ? value + ': ' + doc.item_name : value}},
        utils: {escape_html: text => String(text).replaceAll('<', '&lt;').replaceAll('>', '&gt;')},
        ui: {form: {on: (dt, events) => hooks.set(dt, events)}},
        call: async () => ({message: '壹佰伍拾贰元整'}),
    },
};
vm.runInNewContext(fs.readFileSync('apps/erpnext_zh/erpnext_zh/public/js/form_display.js', 'utf8'), context);
const format = context.frappe.form.link_formatters.Item;
const row = {item_name: 'P0 Claw Hammer', item_code: 'P0-HT-HAMMER'};
assert.equal(format(row.item_code, row, {}), 'P0-HT-HAMMER: 测试羊角锤');
assert.equal(row.item_name, 'P0 Claw Hammer');
assert.equal(format('PRIVATE-1', {item_name: '<private user text>'}, {}), 'PRIVATE-1: <private user text>');
(async () => {
    const doc = {name: 'PUR-ORD-1', currency: 'CNY', rounded_total: 152, grand_total: 152, in_words: 'stored English'};
    const saved = JSON.stringify(doc);
    const field = {df: {}, disp_area: {}, refresh() {this.rendered = this.df.formatter(doc.in_words, this.df, {}, doc);}};
    const frm = {doc, fields_dict: {in_words: field}};
    await hooks.get('Purchase Order').refresh(frm);
    assert.equal(field.rendered, '壹佰伍拾贰元整');
    assert.equal(JSON.stringify(doc), saved);
    assert.equal(field.df.formatter('another document', {}, {}, {...doc, name:'OTHER'}), 'another document');
    assert.equal(field.df.formatter('changed amount', {}, {}, {...doc, rounded_total:0}), 'changed amount');
    assert.equal(field.df.formatter('<private>', {}, {}, {...doc, currency:'USD'}), '&lt;private&gt;');
    // A late reply after navigation must not install another document's formatter.
    const lateField = {df:{}, disp_area:{}, refresh() {throw Error('stale response rendered');}};
    frm.fields_dict.in_words = lateField;
    const pending = hooks.get('Purchase Order').refresh(frm);
    doc.name = 'NEXT';
    await pending;
    assert.equal(lateField.df.formatter, undefined);
    const status = {nodeType:3, textContent:' To Receive and Bill'};
    const privateText = {nodeType:3, textContent:'<private English text>'};
    const item = {dataset:{timestamp:'2026-10-09'}, querySelectorAll:()=>[{childNodes:[status,privateText]}]};
    const timelineFrm = {
        meta:{fields:[{fieldname:'status',options:'To Receive and Bill\nCompleted'}]},
        get_docinfo:()=>({info_logs:[{creation:'2026-10-09', content:'To Receive and Bill'}, {creation:'2026-10-09',content:'<private English text>'}], comments:[{content:'To Receive and Bill'}]}),
        timeline:{wrapper:{find:()=>({each:fn=>fn(0,item)})}},
    };
    hooks.get('Purchase Order').timeline_refresh(timelineFrm);
    assert.equal(status.textContent,' 待收货及开票');
    assert.equal(privateText.textContent,'<private English text>');
    assert.equal(timelineFrm.get_docinfo().comments[0].content,'To Receive and Bill');

    // CR-008 frontend contract checks: editable inventory workbench, counting UOMs, tail price tiers, Item/SO forms & page routing
    const invPageJson = JSON.parse(fs.readFileSync('apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.json', 'utf8'));
    assert.equal(invPageJson.name, 'hardware-inventory');
    assert.equal(invPageJson.page_name, 'hardware-inventory');
    assert.equal(invPageJson.title, '商品库存');
    assert.equal(invPageJson.module, 'Hardware Workbench');
    assert.equal(invPageJson.standard, 'Yes');

    const invSrc = fs.readFileSync('apps/erpnext_zh/erpnext_zh/hardware_workbench/page/hardware_inventory/hardware_inventory.js', 'utf8');
    const fixedMatch = invSrc.match(/const FIXED_COLUMNS = (\[[\s\S]*?\n  \]);/);
    assert.ok(fixedMatch, 'hardware_inventory.js must define FIXED_COLUMNS');
    const fixedCols = vm.runInNewContext(`(${fixedMatch[1]})`);
    assert.deepEqual(
        Array.from(fixedCols, c => c.labelZh),
        [
            '仓库', 'IMPA码', '商品名称', '简名', '英文名称', '规格', '型号', '品牌',
            '数量', '单位', '含税单价', '金额',
            '锁仓数量', '已出库未核算', '销售待发货', '已入库未核算', '采购在途', '可用数量',
        ],
        'hardware_inventory.js FIXED_COLUMNS must strictly follow V22-REQ-04 header order',
    );
    // Multi-tier price columns must appear strictly after FIXED_COLUMNS in header rendering
    const headerFnMatch = invSrc.match(/renderTableHeader\(\)\s*\{([\s\S]*?)\n    \}/);
    assert.ok(headerFnMatch, 'hardware_inventory.js must define renderTableHeader');
    const headerFn = headerFnMatch[1];
    assert.ok(
        headerFn.indexOf('for (const col of FIXED_COLUMNS)') < headerFn.indexOf('tiers.forEach('),
        'Multi-tier price columns must be rendered strictly after FIXED_COLUMNS',
    );
    assert.ok(
        headerFn.indexOf('tiers.forEach(') < headerFn.indexOf('hw-inv-col-actions'),
        'Compact action column must appear at the very end after multi-tier prices',
    );
    for (const tierLabel of ['零售价', '预设售价1', '预设售价2', '预设售价3', '预设售价4', '预设售价5']) {
        assert.ok(invSrc.includes(tierLabel), `hardware_inventory.js must include fallback tier ${tierLabel}`);
    }
    const uomMatch = invSrc.match(/const COUNTING_UOMS = (\[[^\]]+\]);/);
    assert.ok(uomMatch, 'hardware_inventory.js must define COUNTING_UOMS');
    const countingUoms = vm.runInNewContext(`(${uomMatch[1]})`);
    for (const u of ['只', '件', '套', '副', '对', '把', '支', '根', '片', '块', '张']) {
        assert.ok(countingUoms.includes(u), `COUNTING_UOMS must include ${u}`);
    }
    for (const apiMethod of [
        'hardware_erp.inventory_control.get_inventory_grid',
        'hardware_erp.inventory_control.save_inventory_row',
        'hardware_erp.inventory_control.create_warehouse',
        'hardware_erp.inventory_control.get_stock_lock_details',
        'hardware_erp.inventory_control.manage_sales_order_reservation',
        'erpnext_zh.hardware_workbench.report.product_inventory.product_inventory.download_inventory',
    ]) {
        assert.ok(invSrc.includes(apiMethod), `hardware_inventory.js must wire API ${apiMethod}`);
    }

    const tradeFormsSrc = fs.readFileSync('apps/erpnext_zh/erpnext_zh/public/js/trade_forms.js', 'utf8');
    for (const token of [
        'custom_impa_code', 'IMPA码', 'custom_tax_rate', 'custom_tax_inclusive_rate',
        'hardware_erp.inventory_control.manage_sales_order_reservation',
        '锁仓（预留库存）', '部分锁仓', '取消锁仓', '行级锁仓与可用库存状态',
    ]) {
        assert.ok(tradeFormsSrc.includes(token), `trade_forms.js must include ${token}`);
    }
    const tfUomMatch = tradeFormsSrc.match(/const COUNTING_UOMS = (\[[^\]]+\]);/);
    assert.ok(tfUomMatch, 'trade_forms.js must define COUNTING_UOMS');
    const tfCountingUoms = vm.runInNewContext(`(${tfUomMatch[1]})`);
    for (const u of ['只', '件', '套', '副', '对', '把', '支', '根', '片', '块', '张']) {
        assert.ok(tfCountingUoms.includes(u), `trade_forms.js COUNTING_UOMS must include ${u}`);
    }

    const workbenchSrc = fs.readFileSync('apps/erpnext_zh/erpnext_zh/public/js/workbench.js', 'utf8');
    assert.ok(workbenchSrc.includes('if (item.page) return frappe.set_route(item.page);'), 'workbench.js go() must support item.page');
    assert.ok(workbenchSrc.includes('i.page ? route[0] === i.page'), 'workbench.js highlight() must match item.page');
    assert.ok(workbenchSrc.includes('frappe._messages["hardware-inventory"] = "商品库存"'), 'workbench.js must register hardware-inventory title');

    const reportJsSrc = fs.readFileSync('apps/erpnext_zh/erpnext_zh/hardware_workbench/report/product_inventory/product_inventory.js', 'utf8');
    assert.ok(reportJsSrc.includes('IMPA码 / 商品名称 / 简名 / 规格 / 型号 / 品牌'), 'product_inventory.js must update keyword label');
    assert.ok(reportJsSrc.includes('下载商品库存 Excel'), 'product_inventory.js must keep Excel download button');
    assert.ok(reportJsSrc.includes('pending_so_qty') && reportJsSrc.includes('pending_po_qty'), 'product_inventory.js must highlight pending_so_qty and pending_po_qty');
    assert.ok(tradeFormsSrc.includes('pending_so_qty') && tradeFormsSrc.includes('pending_po_qty'), 'trade_forms.js must display pending_so_qty and pending_po_qty');

    // V22-REQ-05 & V22-REQ-07 registration and presentation contracts
    const hooksPy = fs.readFileSync('apps/erpnext_zh/erpnext_zh/hooks.py', 'utf8');
    assert.ok(hooksPy.includes('"workbench_dashboard"'), 'hooks.py must register workbench_dashboard in app_include_js');
    assert.ok(hooksPy.indexOf('"workbench_dashboard"') < hooksPy.indexOf('"workbench"'), 'workbench_dashboard should load before workbench');

    const wbListSrc = fs.readFileSync('apps/erpnext_zh/erpnext_zh/public/js/workbench_list.js', 'utf8');
    assert.ok(wbListSrc.includes('Returned') && wbListSrc.includes('已退回待修改'), 'workbench_list.js must style Returned workflow_state');

    const wbFormSrc = fs.readFileSync('apps/erpnext_zh/erpnext_zh/public/js/workbench_form.js', 'utf8');
    assert.ok(
        wbFormSrc.includes('before_workflow_action') &&
        wbFormSrc.includes('hardware_erp.enterprise_roles.return_document_for_revision') &&
        wbFormSrc.includes('const expectedModified = String(frm.doc?.modified || "").trim();') &&
        wbFormSrc.includes('expected_modified: expectedModified') &&
        wbFormSrc.includes('请先刷新单据') &&
        wbFormSrc.includes('return new Promise(() => {})'),
        'workbench_form.js must lock expectedModified on dialog open, guard blank modified, and call single-transaction return_document_for_revision',
    );
    assert.equal(
        wbFormSrc.includes('record_return_reason'),
        false,
        'workbench_form.js must no longer call legacy two-step record_return_reason',
    );
    assert.ok(wbFormSrc.includes('custom_return_reason') && wbFormSrc.includes('已退回待修改'), 'workbench_form.js must render Returned indicator and reason banner');

    assert.ok(
        invSrc.includes('uncovered_draft_out_qty') &&
        invSrc.includes('has_restricted_docs') &&
        invSrc.includes('is_restricted') &&
        invSrc.includes('voucherType === "Sales Order"') &&
        invSrc.includes('data-open-dt="${esc(voucherType)}" data-open-dn="${esc(voucherNo)}"') &&
        invSrc.includes('部分关联单据受当前岗位权限限制，已以脱敏汇总行展示'),
        'hardware_inventory.js must use uncovered_draft_out_qty, route reservations by voucherType/voucherNo, restrict release to Sales Order, and render restricted rows',
    );

    const dashSrc = fs.readFileSync('apps/erpnext_zh/erpnext_zh/public/js/workbench_dashboard.js', 'utf8');
    assert.ok(dashSrc.includes('hardware_erp.executive_dashboard.get_executive_dashboard'), 'workbench_dashboard.js must call get_executive_dashboard');
    assert.ok(dashSrc.includes('hardware_erp.executive_dashboard.get_dashboard_drilldown'), 'workbench_dashboard.js must call get_dashboard_drilldown');
    assert.ok(dashSrc.includes('window.hardware_dashboard'), 'workbench_dashboard.js must export window.hardware_dashboard');
    assert.ok(
        dashSrc.includes('company_currency') &&
        dashSrc.includes('currency_breakdown') &&
        dashSrc.includes('resolveMetricStatus') &&
        dashSrc.includes('hw-dash-drill-tab') &&
        dashSrc.includes('if (state.subtab) args.subtab = state.subtab;') &&
        dashSrc.includes('hw-dash-sec-pager'),
        'workbench_dashboard.js must enforce base currency formatting, currency_breakdown, 3-state status badges, subtab switching, and secondary_table pagination',
    );

    console.log('PASS: item code/title, native money formatter, zero/stale/currency guards, system Info status, private-content preservation, and CR-008/V22 inventory/approval/dashboard contracts');
})().catch(error => { console.error(error); process.exitCode=1; });
