"""Warehouse inventory. Only ERPNext controllers post stock and reservations."""

import json
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

try:
    import frappe
    from frappe import whitelist
except ModuleNotFoundError:  # Run the numerical model offline.
    frappe = None

    def whitelist(**options):
        return lambda fn: fn


DEFAULT_WAREHOUSE_NAMES = ("主仓库", "电商仓库")
COUNTING_UOMS = ("只", "件", "套", "副", "对", "把", "支", "根", "片", "块", "张", "个", "盒",
                 "箱", "条", "台", "卷", "组", "瓶", "包", "袋")
DEFAULT_TAX_RATE = Decimal("13")
SYNTHETIC = ("Phase Zero Hardware Trading Demo", "R1合成发布验证公司")
SRE = "Stock Reservation Entry"
ACTIVE = ("Reserved", "Partially Reserved", "Partially Delivered")
CLOSED = ("Closed", "Completed", "Cancelled")
SETTINGS = dict(enable_stock_reservation=1, allow_partial_reservation=1, auto_reserve_stock=1,
                auto_reserve_stock_for_sales_order_on_purchase=1, allow_negative_stock=0)
ZERO = Decimal(0)
ITEM_KEYS = dict(impa_code="custom_impa_code", item_name="item_name", short_name="custom_trade_short_name",
                 english_name="custom_trade_name_en", specification="custom_trade_specification",
                 model="custom_trade_model", brand="brand", uom="stock_uom", item_group="item_group")
ITEM_FIELDS = ["name", "modified", *ITEM_KEYS.values(), "custom_tax_rate", "custom_tax_inclusive_rate",
               "custom_tax_price_set", "custom_trade_reference_cost", "disabled", "valuation_method"]


def number(value):
    try:
        result = Decimal(str(0 if value in ("", None) else value))
    except InvalidOperation:
        raise ValueError("请填写有效数值。") from None
    if not result.is_finite():
        raise ValueError("请填写有限数值。")
    return result


def nonnegative(value, label):
    try:
        result = number(value)
        if 0 <= result <= Decimal("999999999999"):
            return result
    except ValueError:
        pass
    raise ValueError(f"{label}必须是有效的非负有限数值。")


def normalize_impa(value):
    code = str(value or "").strip()
    if code and not re.fullmatch(r"[A-Za-z0-9._/-]{1,32}", code):
        raise ValueError("IMPA码限32位，仅允许英文字母、数字和 . _ / -。")
    return code


def resolve_inventory_edit_mode(user=None, roles=None, *, company=None):
    if roles is None:
        user = user or frappe.session.user
        if user == "Administrator":
            return "director_direct"
        roles = frappe.get_roles(user)
    roles = set(roles)
    if user == "Administrator" or "企业主管" in roles:
        return "director_direct"
    if roles & {"财务与采购负责人", "业务员"}:
        return "readonly"
    if "仓库负责人" in roles:
        return "warehouse_manager"
    if "System Manager" in roles:
        return "director_direct"
    if company and company not in SYNTHETIC:
        return "readonly"
    if roles & {"Stock Manager", "R1库存经办", "R1库存复核"}:
        return "warehouse_manager"
    return "readonly"


def compute_tax_inclusive_amount(qty, tax_inclusive_rate):
    if tax_inclusive_rate in (None, "") or qty in (None, ""):
        return None
    return (number(qty) * number(tax_inclusive_rate)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)


def tax_exclusive_from_inclusive(tax_inclusive_rate, tax_rate=DEFAULT_TAX_RATE):
    return (number(tax_inclusive_rate) / (1 + number(tax_rate) / 100)).quantize(
        Decimal(".0001"), rounding=ROUND_HALF_UP)


def tax_inclusive_from_exclusive(exclusive_rate, tax_rate=DEFAULT_TAX_RATE):
    return (number(exclusive_rate) * (1 + number(tax_rate) / 100)).quantize(
        Decimal(".01"), rounding=ROUND_HALF_UP)


def resolve_rate(item, valuation_rate=None):
    raw = item.get("custom_tax_inclusive_rate")
    if raw not in (None, "") and (number(raw) or item.get("custom_tax_price_set", True)):
        return number(raw), "custom"
    for cost in (valuation_rate, item.get("custom_trade_reference_cost")):
        if number(cost) > 0:
            return tax_inclusive_from_exclusive(cost), "cost_converted"
    return None, "unset"


def _line(row):
    return row.get("against_sales_order"), row.get("so_detail")


def _locked(reservations):
    locks = defaultdict(Decimal)
    for row in reservations:
        if row.get("docstatus", 1) != 1 or row.get("status", "Reserved") not in ACTIVE:
            continue
        key = (row.get("voucher_no"), row.get("voucher_detail_no"))
        locks[key] += max(ZERO, number(row["reserved_qty"]) - number(row.get("delivered_qty")))
    return locks


def _sort_key(item):
    idx, row = item
    return (str(row.get("date") or ""), str(row.get("name") or ""), str(row.get("detail") or ""), idx)


def compute_stock_control_ledger(qty=0, reservations=(), draft_out=(), draft_in=(),
                                 sales_orders=(), purchase_orders=()):
    """Single authoritative stock control model shared by summary metrics and drill-down rows."""
    qty = number(qty)
    locks = _locked(reservations)
    reserved = sum(locks.values(), ZERO)
    remaining_locks = defaultdict(Decimal, locks)
    outbound, inbound = defaultdict(Decimal), defaultdict(Decimal)
    out_docs, in_docs, pending_so_docs, pending_po_docs = [], [], [], []

    for _, row in sorted(enumerate(draft_out), key=_sort_key):
        doc_qty = abs(number(row["stock_qty"]))
        if not doc_qty:
            continue
        key = _line(row)
        outbound[key] += doc_qty
        if all(key):
            covered = min(remaining_locks[key], doc_qty)
            remaining_locks[key] -= covered
        else:
            covered = ZERO
        uncovered = doc_qty - covered
        out_docs.append(dict(row=row, category="draft_out", qty=doc_qty, doc_qty=doc_qty,
                             lock_covered_qty=covered, net_uncovered_qty=uncovered))

    for _, row in sorted(enumerate(draft_in), key=_sort_key):
        doc_qty = abs(number(row["stock_qty"]))
        if not doc_qty:
            continue
        po_item = row.get("purchase_order_item")
        if po_item:
            inbound[po_item] += doc_qty
        in_docs.append(dict(row=row, category="draft_in", qty=doc_qty, doc_qty=doc_qty))

    draft_out_qty = sum((d["doc_qty"] for d in out_docs), ZERO)
    covered_draft_out_qty = sum((d["lock_covered_qty"] for d in out_docs), ZERO)
    uncovered_draft_out_qty = sum((d["net_uncovered_qty"] for d in out_docs), ZERO)
    draft_in_qty = sum((d["qty"] for d in in_docs), ZERO)

    so_credit = defaultdict(Decimal, {k: max(locks[k], outbound[k]) for k in set(locks) | set(outbound)})
    pending_so_total_qty = ZERO
    for _, row in sorted(enumerate(sales_orders), key=_sort_key):
        rem = max(ZERO, number(row["remaining_qty"]))
        pending_so_total_qty += rem
        key = _line(row)
        used = min(so_credit[key], rem) if all(key) else ZERO
        if all(key):
            so_credit[key] -= used
        unreserved = rem - used
        if unreserved:
            pending_so_docs.append(dict(row=row, category="unreserved_so", qty=unreserved, doc_qty=rem))

    po_credit = defaultdict(Decimal, inbound)
    for _, row in sorted(enumerate(purchase_orders), key=_sort_key):
        rem = max(ZERO, number(row["remaining_qty"]))
        key = row.get("purchase_order_item")
        used = min(po_credit[key], rem) if key else ZERO
        if key:
            po_credit[key] -= used
        pending = rem - used
        if pending:
            pending_po_docs.append(dict(row=row, category="pending_po", qty=pending, doc_qty=rem))

    pending_so_qty = sum((d["qty"] for d in pending_so_docs), ZERO)
    pending_po_qty = sum((d["qty"] for d in pending_po_docs), ZERO)
    free_available_qty = max(ZERO, qty - reserved - uncovered_draft_out_qty)
    projected_available_qty = (
        qty - reserved - uncovered_draft_out_qty - pending_so_qty + draft_in_qty + pending_po_qty
    )
    summary = dict(
        qty=qty,
        reserved_stock_qty=reserved,
        unsettled_out_qty=draft_out_qty,
        unsettled_out_breakdown=dict(
            draft_out_qty=draft_out_qty,
            covered_draft_out_qty=covered_draft_out_qty,
            uncovered_draft_out_qty=uncovered_draft_out_qty,
            unreserved_so_qty=pending_so_qty,
        ),
        pending_so_qty=pending_so_qty,
        pending_so_total_qty=pending_so_total_qty,
        unsettled_in_qty=draft_in_qty,
        unsettled_in_breakdown=dict(
            draft_in_qty=draft_in_qty,
            pending_po_qty=pending_po_qty,
        ),
        pending_po_qty=pending_po_qty,
        free_available_qty=free_available_qty,
        projected_available_qty=projected_available_qty,
    )
    return dict(
        summary=summary,
        unsettled_out_docs=out_docs,
        unsettled_in_docs=in_docs,
        pending_so_docs=pending_so_docs,
        pending_po_docs=pending_po_docs,
    )


def compute_stock_control_metrics(qty=0, reservations=(), draft_out=(), draft_in=(),
                                  sales_orders=(), purchase_orders=()):
    """All quantities in stock units. Group drafts by order line before consuming coverage."""
    return compute_stock_control_ledger(
        qty=qty,
        reservations=reservations,
        draft_out=draft_out,
        draft_in=draft_in,
        sales_orders=sales_orders,
        purchase_orders=purchase_orders,
    )["summary"]


def _require(doctype, permission="read", doc=None):
    if doc is not None and (not isinstance(doc, str) or not doc.strip()):
        frappe.throw("请指定有效单据编号。")
    if frappe.session.user == "Guest" or not frappe.has_permission(doctype, permission, doc=doc):
        frappe.throw(f"当前账号无权操作 {doctype}。", frappe.PermissionError)


def _require_inventory_manager(company=None):
    mode = resolve_inventory_edit_mode(company=company)
    if mode == "readonly":
        frappe.local.response.update(http_status_code=403, error_code="INVENTORY_EDIT_FORBIDDEN")
        frappe.throw("当前岗位无权新增或编辑商品库存，仅管理员、主管与仓库负责人可操作。", frappe.PermissionError)
    return mode


def _records(doctype, fields, filters=None, **kw):
    return frappe.get_list(doctype, filters=filters or {}, fields=fields, limit_page_length=0, **kw)


def _default_company(names):
    default = frappe.db.get_single_value("Global Defaults", "default_company")
    user_default = frappe.defaults.get_user_default("Company")
    for name in (user_default, default, *names):
        if name in names and name not in SYNTHETIC:
            return name
    return default if default in names else next(iter(names), None)


def _warehouse_root(company):
    return frappe.db.get_value("Warehouse", {
        "company": company, "is_group": 1, "disabled": 0, "parent_warehouse": ["is", "not set"],
    }, "name")


def _insert_warehouse(name, company, parent=None):
    parent = parent or _warehouse_root(company)
    if not parent or not frappe.db.exists("Warehouse", dict(name=parent, company=company, is_group=1, disabled=0)):
        frappe.throw("找不到该公司启用的上级仓库。")
    return frappe.get_doc(dict(doctype="Warehouse", company=company, warehouse_name=name,
                               is_group=0, disabled=0, parent_warehouse=parent)).insert()


def ensure_default_warehouses(company=None):
    company = company or _default_company(frappe.get_all("Company", pluck="name", order_by="name"))
    if not company:
        return []  # The setup wizard has not created a company yet.
    result = []
    for name in DEFAULT_WAREHOUSE_NAMES:
        existing = frappe.db.get_value("Warehouse", dict(company=company, warehouse_name=name),
                                       ["name", "disabled", "is_group"], as_dict=True)
        if existing and (existing.disabled or existing.is_group):
            frappe.throw(f"{name}已存在但不是启用的叶子仓，请先人工核对。")
        result.append(existing.name if existing else _insert_warehouse(name, company).name)
    return result


def ensure_counting_uoms():
    for name in COUNTING_UOMS:
        if not frappe.db.exists("UOM", name):
            frappe.get_doc(dict(doctype="UOM", uom_name=name, must_be_whole_number=1, enabled=1)).insert()
    return list(COUNTING_UOMS)


def ensure_stock_reservation_settings():
    from frappe.permissions import add_permission, setup_custom_perms
    from frappe.core.doctype.custom_docperm.custom_docperm import update_custom_docperm

    settings = frappe.get_single("Stock Settings")
    if any(settings.get(k) != v for k, v in SETTINGS.items()):
        settings.update(SETTINGS)
        settings.save()
    for role in ("R1销售经办", "R1销售经理", "R1库存经办", "R1库存复核", "R1业务负责人"):
        if not frappe.db.exists("Role", role):
            continue
        setup_custom_perms(SRE)
        key = dict(parent=SRE, role=role, permlevel=0, if_owner=0)
        if not frappe.db.exists("Custom DocPerm", key):
            add_permission(SRE, role)
        rights = ["read", "write", "create", "submit", "cancel"]
        perm = frappe.db.get_value("Custom DocPerm", key, ["name", *rights], as_dict=True)
        missing = {k: 1 for k in rights if not perm[k]}
        if missing:
            update_custom_docperm(perm.name, missing)
            frappe.clear_cache(doctype=SRE)
    return {k: settings.get(k) for k in SETTINGS}


@whitelist(methods=["POST"])
def ensure_all_baseline(company=None):
    from . import trade_fields

    frappe.only_for("System Manager")
    company = company or _default_company(frappe.get_all("Company", pluck="name", order_by="name"))
    if company:
        _require("Company", doc=company)
    trade_fields.after_install()
    return dict(company=company, warehouses=ensure_default_warehouses(company), counting_uoms=ensure_counting_uoms(),
                settings=ensure_stock_reservation_settings())


def _scope(company=None, warehouse=None):
    if any(v is not None and not isinstance(v, str) for v in (warehouse, company)):
        frappe.throw("公司或仓库参数无效。")
    for dt in ("Warehouse", "Company", "Item"):
        _require(dt)
    companies = _records("Company", ["name", "company_name", "default_currency"], order_by="name")
    currencies = {c.name: c.default_currency for c in companies}
    if warehouse:
        _require("Warehouse", doc=warehouse)
        company = company or frappe.db.get_value("Warehouse", warehouse, "company")
    company = company or _default_company(currencies)
    if company not in currencies:
        frappe.throw("公司超出授权范围。", frappe.PermissionError)
    warehouses = _records("Warehouse", ["name", "warehouse_name", "company"],
                          dict(company=company, is_group=0, disabled=0), order_by="name")
    warehouses.sort(key=lambda w: DEFAULT_WAREHOUSE_NAMES.index(w.warehouse_name)
                    if w.warehouse_name in DEFAULT_WAREHOUSE_NAMES else len(DEFAULT_WAREHOUSE_NAMES))
    if warehouse and not any(w.name == warehouse for w in warehouses):
        frappe.throw("仓库与公司不匹配或超出授权范围。", frappe.PermissionError)
    return company, companies, currencies[company], warehouses


@whitelist(methods=["POST"])
def create_warehouse(warehouse_name, company, parent_warehouse=None):
    _require_inventory_manager(company)
    _require("Warehouse", "create")
    _require("Company", doc=company)
    name = (warehouse_name or "").strip()
    if not company or not name or frappe.db.exists("Warehouse", dict(company=company, warehouse_name=name)):
        frappe.throw("仓库名称不能为空或与本公司现有仓库重名。")
    if parent_warehouse:
        _require("Warehouse", doc=parent_warehouse)
    doc = _insert_warehouse(name, company, parent_warehouse)
    return dict(warehouse=dict(name=doc.name, warehouse_name=doc.warehouse_name, company=doc.company))


def _empty():
    return dict(reservations=[], sales_orders=[], purchase_orders=[], draft_in=[], draft_out=[])


def _query(q, lock):
    return (q.for_update() if lock else q).run(as_dict=True)


def _bins(warehouses, codes, lock=False):
    if not warehouses or not codes:
        return {}
    b = frappe.qb.DocType("Bin")
    q = (frappe.qb.from_(b).select(b.item_code, b.warehouse, b.actual_qty, b.valuation_rate, b.modified)
         .where(b.warehouse.isin(list(warehouses)) & b.item_code.isin(list(codes))))
    return {(r.warehouse, r.item_code): r for r in _query(q, lock)}


def _collect(warehouses, codes, *, exclude=None, lock=False, outbound_only=False):
    """Read all commitments for authorized warehouse/item sets. No per-row report queries.

    Guards need the full totals even when individual vouchers are private. Only
    the drill-down exposes their identifiers, after separate document checks.
    """
    data = defaultdict(_empty)
    if not warehouses or not codes:
        return data
    wh, skus = list(warehouses), list(codes)
    s = frappe.qb.DocType(SRE)
    q = (frappe.qb.from_(s).select(s.name.as_("sre_name"), s.warehouse, s.item_code, s.voucher_type,
                                  s.voucher_no, s.voucher_detail_no, s.reserved_qty, s.delivered_qty, s.status)
         .where((s.docstatus == 1) & s.status.isin(ACTIVE) & s.warehouse.isin(wh) & s.item_code.isin(skus)))
    for r in _query(q, lock):
        r.remaining_locked_qty = max(ZERO, number(r.reserved_qty) - number(r.delivered_qty))
        if r.remaining_locked_qty:
            data[r.warehouse, r.item_code]["reservations"].append(r)

    for dt in ("Delivery Note", "Purchase Receipt", "Stock Entry", "Stock Reconciliation",
               "Sales Order", "Purchase Order"):
        order = dt in ("Sales Order", "Purchase Order")
        if outbound_only and (order or dt == "Stock Reconciliation"):
            continue
        h = frappe.qb.DocType(dt)
        i = frappe.qb.DocType(dt + (" Detail" if dt == "Stock Entry" else " Item"))
        columns = {
            "Sales Order": (i.stock_qty, i.delivered_qty, i.conversion_factor),
            "Purchase Order": (i.stock_qty, i.received_qty, i.conversion_factor),
            "Delivery Note": (h.is_return, i.stock_qty, i.against_sales_order, i.so_detail),
            "Purchase Receipt": (h.is_return, i.stock_qty, i.purchase_order_item),
            "Stock Entry": (h.purpose, i.transfer_qty, i.s_warehouse, i.t_warehouse),
            "Stock Reconciliation": (i.qty, i.current_qty),
        }[dt]
        columns += ((h.transaction_date if order else h.posting_date).as_("date"),)
        if dt in ("Sales Order", "Delivery Note"):
            columns += (h.customer.as_("party"),)
        elif dt in ("Purchase Order", "Purchase Receipt"):
            columns += (h.supplier.as_("party"),)
        condition = (h.docstatus == int(order)) & i.item_code.isin(skus)
        if order:
            condition &= h.status.notin(CLOSED)
        if exclude and dt == exclude[0]:
            condition &= h.name != exclude[1]
        if dt == "Stock Entry":
            condition &= i.s_warehouse.isin(wh) | i.t_warehouse.isin(wh)
        else:
            columns += (i.warehouse,)
            condition &= i.warehouse.isin(wh)
        q = (frappe.qb.from_(i).inner_join(h).on(h.name == i.parent)
             .select(h.name, i.name.as_("detail"), i.item_code, *columns).where(condition))
        for r in _query(q, lock):
            r.doctype = dt
            if dt == "Stock Entry":
                r.stock_qty = abs(number(r.transfer_qty))
                if r.s_warehouse in wh and r.purpose in ("Material Transfer", "Material Issue"):
                    data[r.s_warehouse, r.item_code]["draft_out"].append(r)
                if r.t_warehouse in wh and r.purpose in ("Material Transfer", "Material Receipt"):
                    data[r.t_warehouse, r.item_code]["draft_in"].append(r)
                continue
            group = data[r.warehouse, r.item_code]
            if order:
                sales = dt == "Sales Order"
                done = r.delivered_qty if sales else r.received_qty
                r.remaining_qty = max(ZERO, number(r.stock_qty) - number(done) * number(r.conversion_factor or 1))
                if sales:
                    r.against_sales_order, r.so_detail = r.name, r.detail
                else:
                    r.purchase_order_item = r.detail
                if r.remaining_qty:
                    group["sales_orders" if sales else "purchase_orders"].append(r)
            elif dt == "Stock Reconciliation":
                r.stock_qty = number(r.qty) - number(r.current_qty)
                if r.stock_qty > 0:
                    group["draft_in"].append(r)
            else:
                r.stock_qty = abs(number(r.stock_qty))
                outgoing = (dt == "Delivery Note") != bool(r.is_return)
                group["draft_out" if outgoing else "draft_in"].append(r)
    return data


def _flag(value):
    return value in (1, "1", True, "true", "True")


def _payload(value):
    value = frappe.parse_json(value) if isinstance(value, str) else value
    if not isinstance(value, dict):
        frappe.throw("请求参数必须是对象。")
    return value


def _price_lists(currency):
    if not all(frappe.has_permission(dt, "read") for dt in ("Price List", "Item Price")):
        return set()
    return {r.name for r in _records("Price List", ["name"], dict(currency=currency, selling=1, enabled=1))}


def report_tiers(allowed_lists):
    path = Path(frappe.get_app_path("erpnext_zh", "price_tiers.json"))
    tiers = json.loads(path.read_text(encoding="utf-8"))
    numbers = {t["number"] for t in tiers}
    for name in sorted(allowed_lists):
        match = re.fullmatch(r"预设售价([1-9][0-9]*)档?", name)
        if match and (n := int(match[1])) not in numbers:
            tiers.append(dict(number=n, name=name, label=f"预设售价{n}"))
            numbers.add(n)
    return sorted(tiers, key=lambda t: t["number"])


def _prices(units, allowed):
    from frappe.utils import getdate

    if not units or not allowed:
        return {}
    today = getdate()
    prices = {}
    for r in _records("Item Price", ["name", "item_code", "price_list", "price_list_rate", "uom",
                                     "customer", "supplier", "batch_no", "valid_from", "valid_upto"],
                      dict(item_code=["in", list(units)], price_list=["in", sorted(allowed)]),
                      order_by="valid_from desc, uom desc, name asc"):
        if (r.customer or r.supplier or r.batch_no or r.uom and r.uom != units[r.item_code]
                or r.valid_from and getdate(r.valid_from) > today or r.valid_upto and getdate(r.valid_upto) < today):
            continue
        prices.setdefault((r.item_code, r.price_list), r)
    return prices


def _row(item, warehouse, bin_row, activity):
    metrics = compute_stock_control_metrics(bin_row.get("actual_qty"), **activity)
    price, source = resolve_rate(item, bin_row.get("valuation_rate"))
    return dict(row_id=f"{warehouse}::{item['name']}", warehouse=warehouse, item_code=item["name"],
                item_modified=str(item.get("modified") or ""), bin_modified=str(bin_row.get("modified") or ""),
                **{key: item.get(field) or "" for key, field in ITEM_KEYS.items()},
                tax_rate=number(item.get("custom_tax_rate") or DEFAULT_TAX_RATE),
                tax_inclusive_rate=price, rate_source=source,
                amount=compute_tax_inclusive_amount(metrics["qty"], price), **metrics)


def inventory_grid(filters, *, report=False):
    f = filters
    company, companies, currency, warehouses = _scope(f.get("company"), f.get("warehouse"))
    names = {w.name: w.warehouse_name for w in warehouses}
    selected = [f["warehouse"]] if f.get("warehouse") else list(names)
    try:
        page = max(1, int(f.get("page") or 1))
        size = min(500, max(1, int(f.get("page_size") or 100)))
    except (ValueError, TypeError):
        frappe.throw("分页参数无效。")
    item_filter = {"is_stock_item": 1}
    if not _flag(f.get("include_disabled")):
        item_filter["disabled"] = 0
    if f.get("item_code"):
        item_filter["name"] = str(f["item_code"])
    if f.get("item_group"):
        group = frappe.get_doc("Item Group", str(f["item_group"]))
        group.check_permission("read")
        descendants = _records("Item Group", ["name"], dict(lft=[">=", group.lft], rgt=["<=", group.rgt]))
        item_filter["item_group"] = ["in", [g.name for g in descendants]]
    keyword = str(f.get("keyword") or "").strip()
    search = [["Item", key, "like", f"%{keyword}%"] for key in (
        "item_code", "item_name", "custom_impa_code", "custom_trade_short_name", "custom_trade_name_en",
        "custom_trade_specification", "custom_trade_model", "brand")] if keyword else None
    items = {r.name: r for r in _records("Item", ITEM_FIELDS, item_filter, or_filters=search, order_by="name")}
    if f.get("valuation_method"):
        default_method = frappe.get_cached_value("Company", company, "valuation_method")
        items = {k: v for k, v in items.items() if (v.valuation_method or default_method) == f["valuation_method"]}
    include_zero = _flag(f.get("include_zero", 1))
    bins = {} if include_zero else _bins(selected, items)
    start = (page - 1) * size
    total, keys = 0, []
    for wh in selected:
        for code in items:
            if not include_zero and not bins.get((wh, code), {}).get("actual_qty"):
                continue
            if report or start <= total < start + size:
                keys.append((wh, code))
            total += 1
    units = {code: items[code].stock_uom for _, code in keys}
    whs = {wh for wh, _ in keys}
    if include_zero:
        bins = _bins(whs, units)
    activity = _collect(whs, units)
    allowed = _price_lists(currency)
    tiers = report_tiers(allowed)
    pricing = _prices(units, allowed & {t["name"] for t in tiers})
    rows = []
    for key in keys:
        wh, code = key
        row = _row(items[code], wh, bins.get(key, {}), activity[key])
        row.update(warehouse_name=names[wh], prices={
            t["name"]: pricing.get((code, t["name"]), {}).get("price_list_rate") for t in tiers})
        rows.append(row)
    result = dict(company=company, companies=companies, currency=currency, tax_rate=DEFAULT_TAX_RATE,
                  warehouses=warehouses, default_warehouse=next(iter(selected), None), price_tiers=tiers,
                  page=page, page_size=size, total_rows=total, rows=rows)
    if report:
        return result

    def options(dt, filters=None):
        if not frappe.has_permission(dt, "read"):
            return []
        return [r.name for r in _records(dt, ["name"], filters, order_by="name")]

    mode = resolve_inventory_edit_mode(company=company)
    if mode == "director_direct" and company in SYNTHETIC:
        mode = "warehouse_manager"
    can_manage_inventory_ledger = mode != "readonly"
    hint = {"director_direct": "主管可直接调整库存，保存后立即过账。",
            "warehouse_manager": "可维护库存，调整单需在仓储流程中确认。",
            "readonly": "可搜索、筛选和查看明细，仅管理员、主管与仓库负责人可新增或编辑商品库存。"}[mode]
    can = frappe.has_permission
    counts = list(COUNTING_UOMS)
    result.update(counting_uoms=counts, all_uoms=list(dict.fromkeys(counts + options("UOM", {"enabled": 1}))),
                  brands=options("Brand"), item_groups=options("Item Group", {"is_group": 0}),
                  capabilities=dict(can_manage_inventory_ledger=can_manage_inventory_ledger,
                                    can_create_item=can_manage_inventory_ledger and can("Item", "create"),
                                    can_edit_item=can_manage_inventory_ledger and can("Item", "write"),
                                    can_edit_price=can_manage_inventory_ledger and bool(
                                        allowed and (can("Item Price", "create") or can("Item Price", "write"))),
                                    can_adjust_stock=can_manage_inventory_ledger and can("Stock Entry", "create"),
                                    inventory_edit_mode=mode, stock_edit_role_mode=mode, role_hint=hint,
                                    can_direct_adjust_stock=mode == "director_direct" and can("Stock Entry", "submit"),
                                    can_create_warehouse=can_manage_inventory_ledger and can("Warehouse", "create"),
                                    can_manage_reservation=can_manage_inventory_ledger
                                    and can(SRE, "create") and can(SRE, "submit"),
                                    can_export=can("Stock Ledger Entry", "export")))
    return result


@whitelist()
def get_inventory_grid(filters=None):
    return inventory_grid(_payload(filters or {}))


def _save_prices(item, values, clear, currency):
    if not values:
        return
    if not isinstance(values, dict):
        frappe.throw("价格必须按档位填写。")
    allowed = _price_lists(currency)
    tiers = {t["name"] for t in report_tiers(allowed)}
    existing = _prices({item.name: item.stock_uom}, allowed & tiers)
    for name, value in values.items():
        current = existing.get((item.name, name))
        if value in (None, ""):
            if current and clear:
                _require("Item Price", "delete", current.name)
                frappe.delete_doc("Item Price", current.name)
            continue
        if name not in allowed & tiers:
            frappe.throw("价目表未启用或超出授权范围。", frappe.PermissionError)
        price = _validated(value, "档位价格")
        if current and price == number(current.price_list_rate):
            continue
        if current:
            _require("Item Price", "write", current.name)
            doc = frappe.get_doc("Item Price", current.name)
            doc.price_list_rate = float(price)
            doc.save()
        else:
            _require("Item Price", "create")
            frappe.get_doc(dict(doctype="Item Price", item_code=item.name, uom=item.stock_uom,
                                price_list=name, price_list_rate=float(price))).insert()


def _validated(value, label):
    try:
        return nonnegative(value, label)
    except ValueError as exc:
        frappe.throw(str(exc), frappe.ValidationError)


# Identity, not a serialized client flag. Valid only during this single new voucher's insert/submit.
_DIRECT = object()


def is_direct_adjustment(doc):
    return (doc.doctype == "Stock Entry" and doc.company not in SYNTHETIC
            and doc.flags.get("inventory_direct") is _DIRECT
            and doc.docstatus in (0, 1) and doc.purpose in ("Material Receipt", "Material Issue")
            and resolve_inventory_edit_mode(company=doc.company) == "director_direct")


def _require_adjustment(company=None):
    mode = _require_inventory_manager(company)
    _require("Stock Entry", "create")
    return mode


def _inventory_error(code, message, status=422, **details):
    frappe.local.response.update(http_status_code=status, error_code=code, **details)
    # Frappe's exception handler also reads the status from the exception itself.
    try:
        frappe.throw(message, frappe.ValidationError)
    except frappe.ValidationError as exc:
        exc.http_status_code = status
        raise


def _stock_voucher(item, company, wh, delta, valuation_rate, submit, remarks=None):
    mode = _require_adjustment(company)
    direct = mode == "director_direct" and company not in SYNTHETIC
    purpose = "Material Receipt" if delta > 0 else "Material Issue"
    line = dict(item_code=item.name, qty=float(abs(delta)), conversion_factor=1, stock_uom=item.stock_uom,
                uom=item.stock_uom, allow_zero_valuation_rate=int(not valuation_rate))
    if delta > 0:
        line.update(t_warehouse=wh, basic_rate=float(valuation_rate), valuation_rate=float(valuation_rate))
    else:
        line.update(s_warehouse=wh)
    doc = frappe.get_doc(dict(doctype="Stock Entry", company=company, purpose=purpose,
                              stock_entry_type=purpose, items=[line], remarks=remarks))
    try:
        if direct:
            doc.flags.inventory_direct = _DIRECT
        doc.insert()
        if direct or (submit and not doc.meta.get_workflow() and doc.has_permission("submit")):
            doc.check_permission("submit")
            doc.submit()
    finally:
        doc.flags.pop("inventory_direct", None)
    return dict(doctype=doc.doctype, name=doc.name, docstatus=int(doc.docstatus),
                status_label=("已直接过账" if direct else "已过账") if doc.docstatus == 1
                else "已生成待审草稿（已计入未核算）")


@whitelist(methods=["POST"])
def save_inventory_row(payload):
    _require_inventory_manager()
    p = _payload(payload)
    wh = p.get("warehouse")
    if not wh or not isinstance(wh, str):
        frappe.throw("请选择仓库。")
    company, _, currency, _ = _scope(p.get("company"), wh)
    # Legacy roles are scoped to synthetic companies, even for metadata-only edits.
    _require_inventory_manager(company)
    new = _flag(p.get("is_new"))
    if not new and p.get("qty") not in (None, ""):
        _inventory_error("STOCK_ADJUSTMENT_SEPARATED", "商品资料维护与库存数量调整已分离，请使用独立「调库」功能调整库存。")
    code = str(p.get("item_code") or "").strip()
    if new:
        _require("Item", "create")
        group = p.get("item_group") or frappe.db.get_value("Item Group", {"is_group": 0}, "name")
        item = frappe.get_doc(dict(doctype="Item", item_code=code or "HW-" + frappe.generate_hash(length=12),
                                   is_stock_item=1, item_group=group, stock_uom=p.get("uom") or "件"))
    else:
        if not code:
            frappe.throw("编辑商品必须指定商品编号。")
        _require("Item", "write", code)
        item = frappe.get_doc("Item", code, for_update=True)
        if not item.is_stock_item:
            frappe.throw("请选择库存商品。")
        expected = p.get("expected_item_modified")
        if expected and str(item.modified) != expected:
            _inventory_error("ITEM_CONFLICT", "该商品资料已被他人更新，请刷新后重试。", 409,
                             current_item_modified=str(item.modified))
    opening_qty = _validated(p.get("qty"), "期初库存数量") if new else ZERO
    if opening_qty:
        _require_adjustment(company)
    for key, field in ITEM_KEYS.items():
        if key in p and (key != "item_group" or p[key]):
            item.set(field, str(p[key] or "").strip())
    if p.get("brand") and item.brand and not frappe.db.exists("Brand", item.brand):
        _require("Brand", "create")
        frappe.get_doc(dict(doctype="Brand", brand=item.brand)).insert()
    if "tax_inclusive_rate" in p:
        value = p["tax_inclusive_rate"]
        item.custom_tax_price_set = int(value not in ("", None))
        item.custom_tax_inclusive_rate = float(_validated(value, "含税单价")) if item.custom_tax_price_set else 0
    if new:
        item.insert()
    else:
        item.save()
    _save_prices(item, p.get("prices"), _flag(p.get("clear_blank_prices")), currency)
    result_filter = dict(company=company, warehouse=wh, item_code=item.name, include_disabled=1)
    if not new:
        result = inventory_grid(result_filter, report=True)
        return dict(row=result["rows"][0], stock_voucher=None, message="商品资料已保存。")
    voucher = None
    if opening_qty:
        voucher = _stock_voucher(item, company, wh, opening_qty, _valuation(item, {}),
                                 _flag(p.get("submit_stock_adjustment")))
    result = inventory_grid(result_filter, report=True)
    return dict(row=result["rows"][0], stock_voucher=voucher,
                message="商品已保存" + ("，" + voucher["status_label"] if voucher else "。"))


def _valuation(item, balance):
    rate, source = resolve_rate(item, balance.get("valuation_rate"))
    return (tax_exclusive_from_inclusive(rate) if source == "custom" else
            number(balance.get("valuation_rate") or item.get("custom_trade_reference_cost")))


@whitelist(methods=["POST"])
def adjust_inventory_stock(payload):
    _require_inventory_manager()
    p = _payload(payload)
    wh, code = p.get("warehouse"), p.get("item_code")
    if not isinstance(wh, str) or not wh.strip() or not isinstance(code, str) or not code.strip():
        _inventory_error("INVALID_STOCK_ITEM", "请选择有效的仓库与库存商品。")
    company, _, _, _ = _scope(p.get("company"), wh)
    _require_adjustment(company)
    _require("Item", "read", code)
    if p.get("target_qty") is None or not str(p["target_qty"]).strip():
        _inventory_error("INVALID_TARGET_QTY", "请输入有效的目标库存数量，不允许留空。")
    if p.get("expected_qty") is None or not str(p["expected_qty"]).strip():
        _inventory_error("EXPECTED_QTY_REQUIRED", "缺少打开时的库存数量，请刷新后重试。")
    try:
        target = nonnegative(p["target_qty"], "目标库存数量")
    except ValueError as exc:
        _inventory_error("INVALID_TARGET_QTY", str(exc))
    try:
        expected = nonnegative(p["expected_qty"], "打开时的库存数量")
    except ValueError as exc:
        _inventory_error("INVALID_EXPECTED_QTY", str(exc))
    reason = p["adjustment_reason"].strip() if isinstance(p.get("adjustment_reason"), str) else ""
    note = p["adjustment_note"].strip() if isinstance(p.get("adjustment_note"), str) else ""
    if not reason:
        _inventory_error("ADJUSTMENT_REASON_REQUIRED", "请填写库存调整原因。")
    if reason == "其他" and not note:
        _inventory_error("ADJUSTMENT_NOTE_REQUIRED", "选择其他原因时，请填写库存调整备注。")
    item = frappe.get_doc("Item", code, for_update=True)
    if not item.is_stock_item or _flag(item.get("disabled")):
        _inventory_error("INVALID_STOCK_ITEM", "请选择启用的库存商品。")
    balance = _bins([wh], [code], lock=True).get((wh, code), {})
    current = number(balance.get("actual_qty"))
    modified = str(balance.get("modified") or "")
    version = p.get("expected_bin_modified")
    if current != expected or (version and modified and modified != version):
        _inventory_error("STOCK_CONFLICT",
                         f"库存已更新，打开时数量为 {expected:f}，最新现存数量为 {current:f}，请刷新后重试。", 409,
                         conflict=dict(current_qty=float(current), expected_qty=float(expected), bin_modified=modified))
    delta = target - current
    if not delta:
        _inventory_error("NO_STOCK_CHANGE", "目标库存与当前现存一致，无需调整。")
    if current > 0 and target == 0 and not _flag(p.get("confirm_zero_stock")):
        _inventory_error("ZERO_STOCK_CONFIRM_REQUIRED", "将库存清零属于高危操作，请完成清零二次确认后再提交。")
    remarks = f"库存调整原因：{reason}，备注：{note}，数量：{current:f} → {target:f}，差额：{delta:+f}"
    voucher = _stock_voucher(item, company, wh, delta, _valuation(item, balance),
                             _flag(p.get("submit_stock_adjustment")), remarks=remarks)
    result = inventory_grid(dict(company=company, warehouse=wh, item_code=code), report=True)
    return dict(row=result["rows"][0], stock_voucher=voucher, message="库存调整" + voucher["status_label"] + "。",
                adjustment=dict(reason=reason, note=note, before_qty=float(current),
                                after_qty=float(target), delta=float(delta)))


def _snapshot(key, *, lock=False, exclude=None, outbound_only=False):
    wh, code = key
    bins = _bins([wh], [code], lock)
    events = _collect([wh], [code], exclude=exclude, lock=lock, outbound_only=outbound_only)[key]
    return compute_stock_control_metrics(bins.get(key, {}).get("actual_qty"), **events), events


def _outbound_limit(summary, events, requested):
    # A draft for the same SO line has first claim on that line's lock. A second
    # draft may only use the remainder. Unlinked lines cannot borrow this credit.
    locks = _locked(events["reservations"])
    for row in events["draft_out"]:
        key = _line(row)
        locks[key] = max(ZERO, locks[key] - abs(number(row["stock_qty"])))
    credit = sum((min(qty, locks[key]) for key, qty in requested.items() if all(key)), ZERO)
    other = summary["reserved_stock_qty"] - credit
    pending = summary["unsettled_out_breakdown"]["uncovered_draft_out_qty"]
    return max(ZERO, summary["qty"] - other - pending), other, pending


def _conflict(key, summary, events, allowed, other, pending, own=()):
    names = sorted({r["voucher_no"] for r in events["reservations"]
                    if (r["voucher_no"], r["voucher_detail_no"]) not in own
                    and r.get("voucher_type") == "Sales Order"
                    and frappe.has_permission("Sales Order", "read", doc=r["voucher_no"])})
    refs = f"（{'、'.join(names[:3])}）" if names else ""
    frappe.throw(f"仓库 {key[0]} 商品 {key[1]} 账面库存 {summary['qty']:f}，"
                 f"已被其他销售订单{refs}锁仓 {other:f}，另有未核算待出库 {pending:f}，"
                 f"当前仅剩可用 {allowed:f}，无法共用已锁库存！", frappe.ValidationError)


def validate_outbound_stock_lock(doc, method=None):
    delivery = doc.doctype == "Delivery Note"
    if _flag(doc.get("is_return")) or (not delivery and doc.get("purpose") == "Material Receipt"):
        return
    groups = defaultdict(lambda: defaultdict(Decimal))
    for line in doc.items:
        wh = line.get("warehouse" if delivery else "s_warehouse")
        if not wh or not line.item_code:
            continue
        # At before_validate stock_qty/transfer_qty can still reflect the previous save.
        qty = number(line.get("qty")) * number(line.get("conversion_factor") or 1)
        stock_qty = line.get("stock_qty" if delivery else "transfer_qty")
        if method == "before_submit" or not qty:
            qty = number(stock_qty) or qty
        groups[wh, line.item_code][_line(line) if delivery else (None, None)] += abs(qty)
    for key in sorted(groups):
        summary, events = _snapshot(key, lock=True, exclude=(doc.doctype, doc.name), outbound_only=True)
        if doc.company in SYNTHETIC and not (events["reservations"] or events["draft_out"]):
            continue
        requested = groups[key]
        allowed, other, pending = _outbound_limit(summary, events, requested)
        if sum(requested.values()) > allowed:
            _conflict(key, summary, events, allowed, other, pending, requested)


def _check_free(key, qty, summary, events):
    if qty > summary["free_available_qty"]:
        _conflict(key, summary, events, summary["free_available_qty"], summary["reserved_stock_qty"],
                  summary["unsettled_out_breakdown"]["uncovered_draft_out_qty"])


def validate_reservation(doc, method=None):
    """Also protect native direct and purchase-triggered SRE creation."""
    if doc.voucher_type == "Sales Order":
        key = doc.warehouse, doc.item_code
        summary, events = _snapshot(key, lock=True, outbound_only=True)
        _check_free(key, number(doc.reserved_qty), summary, events)


def auto_reserve_sales_order_hook(doc, method=None):
    # Core enables the checkbox on *all* new orders during validate. Keep
    # historical synthetic orders opt-in, including when auto-reserve is on.
    if method == "before_validate":
        doc.flags.explicit_reservation = _flag(doc.get("reserve_stock"))
        return
    if method == "before_save":
        if doc.company in SYNTHETIC and doc.is_new() and not doc.flags.get("explicit_reservation"):
            doc.reserve_stock = 0
        return
    if not _flag(doc.get("reserve_stock")) or not frappe.get_single_value("Stock Settings", "enable_stock_reservation"):
        return
    requested = defaultdict(Decimal)
    for row in doc.items:
        if _flag(row.reserve_stock) and row.warehouse:
            requested[row.warehouse, row.item_code] += number(row.stock_qty)
    for key in sorted(requested):
        summary, events = _snapshot(key, lock=True, outbound_only=True)
        # Native partial allocation already subtracts SRE, but ignores drafts.
        if summary["unsettled_out_breakdown"]["uncovered_draft_out_qty"]:
            _check_free(key, requested[key], summary, events)


@whitelist()
def get_stock_lock_details(item_code, warehouse, company=None):
    if not item_code or not warehouse:
        frappe.throw("请指定商品和仓库。")
    _require("Item", doc=item_code)
    company, _, _, whs = _scope(company, warehouse)
    can_manage_inventory_ledger = resolve_inventory_edit_mode(company=company) != "readonly"
    summary, events = _snapshot((warehouse, item_code))
    ledger = compute_stock_control_ledger(summary.get("qty", 0), **events)
    effective_summary = summary or ledger["summary"]
    has_restricted_docs = False

    reservations = []
    hidden_res_reserved = ZERO
    hidden_res_delivered = ZERO
    hidden_res_remaining = ZERO
    hidden_res_count = 0
    for r in events["reservations"]:
        if r.get("docstatus", 1) != 1 or r.get("status", "Reserved") not in ACTIVE:
            continue
        reserved_q = number(r["reserved_qty"])
        delivered_q = number(r.get("delivered_qty"))
        remaining = max(ZERO, reserved_q - delivered_q)
        if not remaining:
            continue
        vtype = str(r.get("voucher_type") or "").strip()
        vno = str(r.get("voucher_no") or "").strip()
        sre_name = r.get("sre_name")
        can_read_sre = bool(sre_name) and bool(frappe.has_permission(SRE, "read", doc=sre_name))
        can_read_voucher = bool(vtype and vno) and bool(frappe.has_permission(vtype, "read", doc=vno))
        if not (can_read_sre and can_read_voucher):
            hidden_res_reserved += reserved_q
            hidden_res_delivered += delivered_q
            hidden_res_remaining += remaining
            hidden_res_count += 1
            has_restricted_docs = True
            continue
        is_so = vtype == "Sales Order"
        customer = frappe.db.get_value("Sales Order", vno, "customer") if is_so else None
        reservations.append(dict(
            is_restricted=False,
            sre_name=sre_name,
            doctype=vtype,
            doctype_label=frappe._(vtype),
            voucher_type=vtype,
            voucher_type_label=frappe._(vtype),
            voucher_no=vno,
            docname=vno,
            sales_order=vno if is_so else None,
            customer=customer,
            party=customer or "—",
            reserved_qty=r.get("reserved_qty"),
            delivered_qty=r.get("delivered_qty", 0),
            remaining_locked_qty=remaining,
            qty=remaining,
            status=r.get("status", "Reserved"),
            can_cancel=is_so and can_manage_inventory_ledger
            and frappe.has_permission(SRE, "cancel", doc=sre_name)))
    if hidden_res_count > 0 and hidden_res_remaining > 0:
        reservations.append(dict(
            is_restricted=True,
            sre_name="",
            doctype="",
            doctype_label="受限单据（无权查看明细）",
            voucher_type="",
            voucher_type_label="受限单据（无权查看明细）",
            voucher_no="（权限受限）",
            docname="（权限受限）",
            sales_order="（权限受限）",
            customer="—",
            party="—",
            reserved_qty=hidden_res_reserved,
            delivered_qty=hidden_res_delivered,
            remaining_locked_qty=hidden_res_remaining,
            qty=hidden_res_remaining,
            status="Restricted",
            restricted_count=hidden_res_count,
            can_cancel=False,
        ))

    def format_docs(entries, *, category_fallback, include_coverage=False):
        nonlocal has_restricted_docs
        results = []
        hidden_qty = ZERO
        hidden_doc_qty = ZERO
        hidden_covered = ZERO
        hidden_uncovered = ZERO
        hidden_count = 0
        for entry in entries:
            r = entry["row"]
            dt, docname = r.get("doctype"), r.get("name")
            if not dt or not docname or not frappe.has_permission(dt, "read", doc=docname):
                hidden_qty += number(entry["qty"])
                hidden_doc_qty += number(entry["doc_qty"])
                if include_coverage:
                    hidden_covered += number(entry["lock_covered_qty"])
                    hidden_uncovered += number(entry["net_uncovered_qty"])
                hidden_count += 1
                has_restricted_docs = True
                continue
            item = dict(
                is_restricted=False,
                doctype=dt,
                doctype_label=frappe._(dt),
                name=docname,
                docname=docname,
                party=r.get("party"),
                date=r.get("date"),
                category=entry["category"],
                qty=entry["qty"],
                doc_qty=entry["doc_qty"],
            )
            if include_coverage:
                item.update(
                    lock_covered_qty=entry["lock_covered_qty"],
                    net_uncovered_qty=entry["net_uncovered_qty"],
                )
            results.append(item)
        if hidden_count > 0 and (hidden_qty > 0 or hidden_doc_qty > 0):
            restricted = dict(
                is_restricted=True,
                doctype="",
                doctype_label="受限单据（无权查看明细）",
                name="（权限受限）",
                docname="（权限受限）",
                party="—",
                date="",
                category=category_fallback,
                qty=hidden_qty,
                doc_qty=hidden_doc_qty,
                restricted_count=hidden_count,
            )
            if include_coverage:
                restricted.update(
                    lock_covered_qty=hidden_covered,
                    net_uncovered_qty=hidden_uncovered,
                )
            results.append(restricted)
        return results

    unsettled_out_docs = format_docs(
        ledger["unsettled_out_docs"], category_fallback="draft_out", include_coverage=True
    )
    unsettled_in_docs = format_docs(ledger["unsettled_in_docs"], category_fallback="draft_in")
    pending_so_docs = format_docs(ledger["pending_so_docs"], category_fallback="unreserved_so")
    pending_po_docs = format_docs(ledger["pending_po_docs"], category_fallback="pending_po")

    return dict(
        item_code=item_code,
        item_name=frappe.db.get_value("Item", item_code, "item_name"),
        warehouse=warehouse,
        warehouse_name=next(w.warehouse_name for w in whs if w.name == warehouse),
        summary=effective_summary,
        has_restricted_docs=has_restricted_docs,
        reservations=reservations,
        unsettled_out_docs=unsettled_out_docs,
        unsettled_in_docs=unsettled_in_docs,
        pending_so_docs=pending_so_docs,
        pending_po_docs=pending_po_docs,
    )


def _order_lines(doc, lock=False):
    lines = []
    for row in doc.items:
        if not row.warehouse or not row.item_code:
            continue
        _require("Warehouse", doc=row.warehouse)
        _require("Item", doc=row.item_code)
        summary, events = _snapshot((row.warehouse, row.item_code), lock=lock)
        own = _locked(events["reservations"])[doc.name, row.name]
        remaining = number(row.stock_qty) - number(row.delivered_qty) * number(row.conversion_factor or 1)
        maximum = min(max(ZERO, remaining - own), summary["free_available_qty"]) if row.reserve_stock else ZERO
        lines.append(dict(so_detail=row.name, sales_order_item=row.name, item_code=row.item_code,
                          row_name=row.name, idx=row.idx, ordered_qty=row.stock_qty, actual_qty=summary["qty"],
                          delivered_qty=number(row.delivered_qty) * number(row.conversion_factor or 1),
                          other_reserved_qty=summary["reserved_stock_qty"] - own, max_reservable_qty=maximum,
                          warehouse=row.warehouse, item_name=row.item_name, stock_uom=row.stock_uom,
                          stock_qty=row.stock_qty, remaining_qty=max(ZERO, remaining),
                          reserved_qty=own, locked_qty=own, unreserved_qty=max(ZERO, remaining - own),
                          reserve_stock=row.reserve_stock, **summary))
    return lines


def _reserve(doc, items):
    from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import (
        create_stock_reservation_entries_for_so_items,
    )

    for perm in ("create", "submit"):
        _require(SRE, perm)
    if doc.docstatus != 1 or doc.status in CLOSED:
        frappe.throw("仅可对已提交且未关闭、未完成的销售订单锁仓。")
    if items is not None and (not isinstance(items, list) or any(not isinstance(i, dict) for i in items)):
        frappe.throw("锁仓请求必须为订单行列表。")
    requests = {}
    for item in items or []:
        detail = item.get("so_detail") or item.get("sales_order_item") or item.get("name")
        if not detail or detail in requests:
            frappe.throw("请指定不重复的销售订单行。")
        requests[detail] = item
    partial = frappe.get_single_value("Stock Settings", "allow_partial_reservation")
    planned, used = [], defaultdict(Decimal)
    for line in _order_lines(doc, lock=True):
        detail = line["so_detail"]
        if items and detail not in requests:
            continue
        request = requests.pop(detail, {})
        if not line["reserve_stock"] or not line["unreserved_qty"]:
            if items:
                frappe.throw("该订单行未启用锁仓或没有待锁数量。")
            continue
        key = line["warehouse"], line["item_code"]
        free = max(ZERO, line["free_available_qty"] - used[key])
        target = _validated(request.get("qty", request.get("qty_to_reserve", line["unreserved_qty"])), "锁仓数量")
        if not target or request.get("warehouse", key[0]) != key[0]:
            frappe.throw("请核对锁仓数量与订单行仓库。")
        qty = min(target, free, line["unreserved_qty"])
        if not partial and (qty < line["unreserved_qty"] or qty < target):
            frappe.throw(f"商品 {key[1]} 仅剩可用 {free:f}，未启用部分锁仓。")
        if qty:
            used[key] += qty
            planned.append(dict(sales_order_item=detail, warehouse=key[0], qty_to_reserve=float(qty),
                                conversion_factor=1))
    if requests or not planned:
        frappe.throw("订单行无效、未启用锁仓或没有可用库存。")
    create_stock_reservation_entries_for_so_items(doc, items_details=planned, notify=False)


@whitelist(methods=["POST"])
def manage_sales_order_reservation(sales_order, action="status", items=None, sre_name=None):
    if not sales_order:
        frappe.throw("请指定销售订单。")
    _require("Sales Order", doc=sales_order)
    _require(SRE)
    doc = frappe.get_doc("Sales Order", sales_order, for_update=action != "status")
    _require("Company", doc=doc.company)
    if (action in ("reserve", "cancel") and doc.company not in SYNTHETIC
            and resolve_inventory_edit_mode(company=doc.company) == "readonly"):
        frappe.throw("仅主管和仓库负责人可锁仓或解仓。", frappe.PermissionError)
    if action == "reserve":
        _reserve(doc, frappe.parse_json(items) if isinstance(items, str) else items)
    elif action == "cancel":
        filters = dict(voucher_type="Sales Order", voucher_no=doc.name, company=doc.company,
                       docstatus=1, status=["in", list(ACTIVE)])
        if sre_name:
            filters["name"] = str(sre_name)
        matches = _records(SRE, ["name", "warehouse"], filters)
        if not matches:
            frappe.throw("该订单没有可释放的有效锁仓。")
        for r in matches:
            _require("Warehouse", doc=r.warehouse)
            _require(SRE, "cancel", r.name)
            frappe.get_doc(SRE, r.name, for_update=True).cancel()
    elif action != "status":
        frappe.throw("不支持该锁仓操作。")
    return dict(sales_order=doc.name, action=action, lines=_order_lines(doc, lock=action != "status"),
                message={"reserve": "已按可用库存锁仓", "cancel": "已释放锁仓", "status": "已更新锁仓状态"}[action])
