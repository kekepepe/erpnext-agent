"""Executive operating dashboard (V22-REQ-07).

Read-only, permission-enforced, Decimal-deterministic aggregation across 3 domains
(sales, inventory, finance) and 15 drillable KPIs. Zero direct DB bypasses.
"""

from __future__ import annotations

import calendar
import datetime
import re
import sys
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

try:
    import frappe
    from frappe import whitelist
except ModuleNotFoundError:  # Offline deterministic calculation tests.
    frappe = None

    def whitelist(**options):
        return lambda fn: fn


from .inventory_control import (
    ACTIVE,
    CLOSED,
    SRE,
    SYNTHETIC,
    ZERO,
    compute_stock_control_ledger,
    compute_tax_inclusive_amount,
    number,
    resolve_rate,
)

Q1 = Decimal("0.1")
Q2 = Decimal("0.01")
HUNDRED = Decimal("100")
_AMBIGUOUS = object()

FULL_DASHBOARD_ROLES = frozenset({"System Manager", "企业主管", "财务与采购负责人"})
INVENTORY_DASHBOARD_ROLES = frozenset({"仓库负责人", "Stock Manager"})
ALLOWED_SLOW_DAYS = (30, 60, 90, 180)
MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")

SECTION_REQUIRED_DOCTYPES = {
    "sales": ("Company", "Sales Invoice"),
    "inventory": ("Company", "Warehouse", "Item", "Bin"),
    "finance": ("Company", "Sales Invoice", "Purchase Invoice", "Payment Entry"),
}

METRIC_SECTIONS = {
    "today_sales": "sales",
    "month_sales": "sales",
    "actual_gross_profit": "sales",
    "customer_sales_ranking": "sales",
    "salesperson_performance": "sales",
    "inventory_total_value": "inventory",
    "shortage_items": "inventory",
    "slow_moving_items": "inventory",
    "inventory_turnover_days": "inventory",
    "pending_delivery_orders": "inventory",
    "accounts_receivable": "finance",
    "accounts_payable": "finance",
    "overdue_receivables": "finance",
    "today_payments": "finance",
    "month_collection_rate": "finance",
}


# ---------------------------------------------------------------------------
# Formatting, dates, and error helpers
# ---------------------------------------------------------------------------

def _q1(value) -> Decimal:
    return number(value).quantize(Q1, rounding=ROUND_HALF_UP)


def _q2(value) -> Decimal:
    return number(value).quantize(Q2, rounding=ROUND_HALF_UP)


def _to_float(value):
    return None if value is None else float(value)


def _fmt_money(value, currency="CNY") -> str:
    if value is None:
        return "待核实"
    amount = _q2(value)
    prefix = "¥" if str(currency or "CNY").upper() == "CNY" else f"{currency} "
    if amount < ZERO:
        return f"-{prefix}{abs(amount):,.2f}"
    return f"{prefix}{amount:,.2f}"


def _fmt_pct(value) -> str:
    if value is None:
        return "待核实"
    return f"{_q1(value):.1f}%"


def _fmt_qty(value) -> str:
    dec = number(value)
    if dec == dec.to_integral_value():
        return str(int(dec))
    return format(dec.normalize(), "f")


def _parse_date(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.date.fromisoformat(text[:10])
    except ValueError:
        return None


def _month_bounds(month_str=None, today=None):
    today_date = _parse_date(today) or datetime.date.today()
    if month_str in (None, ""):
        year, mon = today_date.year, today_date.month
        normalized = f"{year:04d}-{mon:02d}"
    else:
        if not isinstance(month_str, str):
            raise ValueError("月份格式无效，请使用 YYYY-MM。")
        match = MONTH_RE.fullmatch(month_str.strip())
        if not match:
            raise ValueError("月份格式无效，请使用 YYYY-MM。")
        year, mon = int(match.group(1)), int(match.group(2))
        normalized = f"{year:04d}-{mon:02d}"
    last_day = calendar.monthrange(year, mon)[1]
    return normalized, datetime.date(year, mon, 1), datetime.date(year, mon, last_day)


def _prev_month_bounds(month_start: datetime.date):
    if month_start.month == 1:
        year, mon = month_start.year - 1, 12
    else:
        year, mon = month_start.year, month_start.month - 1
    last_day = calendar.monthrange(year, mon)[1]
    return f"{year:04d}-{mon:02d}", datetime.date(year, mon, 1), datetime.date(year, mon, last_day)


def _validate_slow_days(slow_days=90) -> int:
    if slow_days in (None, ""):
        return 90
    try:
        value = int(slow_days)
    except (ValueError, TypeError):
        raise ValueError("呆滞与周转窗口仅支持 30、60、90、180 天。") from None
    if value not in ALLOWED_SLOW_DAYS:
        raise ValueError("呆滞与周转窗口仅支持 30、60、90、180 天。")
    return value


def _validate_pagination(page=1, page_size=50):
    try:
        p = int(page if page not in (None, "") else 1)
        ps = int(page_size if page_size not in (None, "") else 50)
    except (ValueError, TypeError):
        raise ValueError("分页参数无效。") from None
    if p < 1 or ps < 1:
        raise ValueError("分页参数必须为正整数。")
    return p, min(200, ps)


def _throw(message, *, status_code=422, error_code=None, permission=False):
    if frappe is None:
        exc = PermissionError(message) if permission else ValueError(message)
        exc.http_status_code = status_code
        raise exc
    response = getattr(getattr(frappe, "local", None), "response", None)
    if isinstance(response, dict):
        response["http_status_code"] = status_code
        if error_code:
            response["error_code"] = error_code
    exc_cls = frappe.PermissionError if permission else frappe.ValidationError
    try:
        frappe.throw(message, exc_cls)
    except Exception as exc:
        exc.http_status_code = status_code
        raise


def _form_target(doctype, name):
    return {"type": "form", "doctype": doctype, "name": name}


def _inventory_target(item_code, warehouse=""):
    return {"type": "inventory", "item_code": item_code, "warehouse": warehouse or ""}


def _outstanding_to_base(inv, company_currency="CNY") -> Decimal:
    """Convert invoice outstanding_amount to company currency without double-FX.

    In ERPNext, Sales/Purchase Invoice.outstanding_amount is stored in
    party_account_currency. Multiply by conversion_rate ONLY when
    party_account_currency is explicitly present and differs from company_currency.
    """
    raw_out = number(inv.get("outstanding_amount"))
    party_acc_cur = str(inv.get("party_account_currency") or "").strip()
    comp_cur = str(company_currency or "CNY").strip()
    if party_acc_cur and party_acc_cur != comp_cur:
        conv = number(inv.get("conversion_rate") or 1)
        return _q2(raw_out * conv)
    return _q2(raw_out)


def _original_outstanding(inv, base_out: Decimal, company_currency="CNY") -> Decimal:
    """Compute original transaction currency outstanding amount for currency_breakdown."""
    inv_cur = str(inv.get("currency") or company_currency or "CNY").strip()
    comp_cur = str(company_currency or "CNY").strip()
    if inv_cur == comp_cur:
        return _q2(base_out)
    party_acc_cur = str(inv.get("party_account_currency") or "").strip()
    if party_acc_cur and party_acc_cur == inv_cur:
        return _q2(inv.get("outstanding_amount"))
    conv = number(inv.get("conversion_rate") or 0)
    if conv > ZERO:
        return _q2(base_out / conv)
    return _q2(base_out)


def _paginate_secondary_table(secondary_table, page=1, page_size=50):
    if not secondary_table or not isinstance(secondary_table, dict):
        return secondary_table
    all_rows = list(secondary_table.get("rows") or ())
    total_rows = len(all_rows)
    start = (page - 1) * page_size
    paged = dict(secondary_table)
    paged["rows"] = all_rows[start : start + page_size]
    paged["page"] = page
    paged["page_size"] = page_size
    paged["total_rows"] = total_rows
    return paged


def build_dn_cost_map(dn_rows):
    """Build exact + unambiguous fallback Delivery Note incoming_rate lookup."""
    by_detail = {}
    wh_buckets = defaultdict(list)
    item_buckets = defaultdict(list)
    for row in dn_rows or ():
        rate = number(row.get("incoming_rate"))
        if rate <= ZERO:
            continue
        detail = row.get("name")
        parent = row.get("parent")
        wh = row.get("warehouse") or ""
        sku = row.get("item_code") or ""
        if detail:
            by_detail[("detail", parent, detail, wh, sku)] = rate
        if parent and sku:
            if wh:
                wh_buckets[(parent, wh, sku)].append(rate)
            item_buckets[(parent, sku)].append(rate)

    result = dict(by_detail)
    for key, vals in wh_buckets.items():
        result[key] = vals[0] if len(vals) == 1 else _AMBIGUOUS
    for key, vals in item_buckets.items():
        result[key] = vals[0] if len(vals) == 1 else _AMBIGUOUS
    return result


def build_sle_cost_map(sle_rows):
    """Build actual outbound unit cost lookup from SLE: abs(stock_value_difference) / abs(actual_qty).

    Never uses post-transaction valuation_rate. Ambiguous multi-line same-item entries
    without voucher_detail_no are marked _AMBIGUOUS instead of overwriting each other.
    """
    detail_totals = defaultdict(lambda: [ZERO, ZERO])
    wh_entries = defaultdict(list)
    voucher_item_entries = defaultdict(list)

    for row in sle_rows or ():
        qty = abs(number(row.get("actual_qty")))
        val_diff = abs(number(row.get("stock_value_difference")))
        if qty <= ZERO or val_diff <= ZERO:
            continue
        vtype = row.get("voucher_type") or ""
        vno = row.get("voucher_no") or ""
        vdetail = row.get("voucher_detail_no") or ""
        wh = row.get("warehouse") or ""
        sku = row.get("item_code") or ""
        if not vtype or not vno or not sku:
            continue
        unit_cost = val_diff / qty
        if vdetail:
            acc = detail_totals[(vtype, vno, vdetail, wh, sku)]
            acc[0] += val_diff
            acc[1] += qty
        if wh:
            wh_entries[(vtype, vno, wh, sku)].append((vdetail, unit_cost))
        voucher_item_entries[(vtype, vno, sku)].append((vdetail, wh, unit_cost))

    result = {}
    for key, (tot_val, tot_qty) in detail_totals.items():
        if tot_qty > ZERO and tot_val > ZERO:
            result[("detail", *key)] = tot_val / tot_qty

    for key, entries in wh_entries.items():
        details = {detail for detail, _ in entries}
        if len(entries) == 1:
            result[("wh", *key)] = entries[0][1]
        elif len(details) == 1 and all(details):
            vt, no, wh, sku = key
            result[("wh", *key)] = result[("detail", vt, no, next(iter(details)), wh, sku)]
        else:
            result[("wh", *key)] = _AMBIGUOUS

    for key, entries in voucher_item_entries.items():
        result[key] = entries[0][2] if len(entries) == 1 else _AMBIGUOUS

    return result


def _currency_breakdown(docs, *, amount_field, base_field, company_currency):
    grouped = defaultdict(lambda: {"amount": ZERO, "base_amount": ZERO, "doc_count": 0})
    for doc in docs:
        cur = str(doc.get("currency") or company_currency or "CNY")
        grouped[cur]["amount"] += number(doc.get(amount_field))
        grouped[cur]["base_amount"] += number(doc.get(base_field))
        grouped[cur]["doc_count"] += 1
    result = []
    for cur in sorted(grouped, key=lambda c: (c != company_currency, c)):
        entry = grouped[cur]
        result.append({
            "currency": cur,
            "amount": float(_q2(entry["amount"])),
            "base_amount": float(_q2(entry["base_amount"])),
            "doc_count": entry["doc_count"],
        })
    return result


# ---------------------------------------------------------------------------
# RBAC & permission resolution
# ---------------------------------------------------------------------------

def _frappe():
    return sys.modules.get("frappe") or frappe


def _has_read_permission(doctype, user=None) -> bool:
    f = _frappe()
    if f is None:
        return True
    active_user = user or getattr(getattr(f, "session", None), "user", None)
    if active_user == "Administrator":
        return True
    return bool(f.has_permission(doctype, "read"))


def resolve_dashboard_access(user=None, roles=None, *, check_permissions=False):
    """Resolve role-based dashboard access, optionally intersected with DocType read perms."""
    f = _frappe()
    if user is None and roles is None and f is not None:
        user = getattr(getattr(f, "session", None), "user", None)
    if user == "Guest":
        return {
            "enabled": False,
            "scope": "none",
            "sections": {"sales": False, "inventory": False, "finance": False},
        }
    if roles is None and f is not None:
        roles = f.get_roles(user) if user else f.get_roles()
    role_set = set(roles or ())

    if user == "Administrator" or FULL_DASHBOARD_ROLES.intersection(role_set):
        sections = {"sales": True, "inventory": True, "finance": True}
    elif INVENTORY_DASHBOARD_ROLES.intersection(role_set):
        sections = {"sales": False, "inventory": True, "finance": False}
    else:
        sections = {"sales": False, "inventory": False, "finance": False}

    if check_permissions and f is not None:
        for sec, required_doctypes in SECTION_REQUIRED_DOCTYPES.items():
            if sections[sec] and not all(_has_read_permission(dt, user=user) for dt in required_doctypes):
                sections[sec] = False

    if all(sections.values()):
        scope, enabled = "full", True
    elif sections["inventory"] and not sections["sales"] and not sections["finance"]:
        scope, enabled = "inventory_only", True
    elif any(sections.values()):
        scope, enabled = "partial", True
    else:
        scope, enabled = "none", False

    return {"enabled": enabled, "scope": scope, "sections": sections}


def _require_system_user():
    if frappe.session.user == "Guest":
        _throw("请先登录。", status_code=403, error_code="AUTH_REQUIRED", permission=True)
    if frappe.session.user != "Administrator":
        user_type = frappe.db.get_value("User", frappe.session.user, "user_type")
        if user_type != "System User":
            _throw("仅系统用户可以访问经营看板。", status_code=403, error_code="SYSTEM_USER_REQUIRED", permission=True)


# ---------------------------------------------------------------------------
# Pure deterministic calculation functions (15 metrics + drilldowns)
# ---------------------------------------------------------------------------

def _sales_owner_map(sales_team_rows):
    by_parent = defaultdict(list)
    for row in sales_team_rows or ():
        parent = row.get("parent")
        parenttype = row.get("parenttype") or "Sales Invoice"
        if parent and row.get("sales_person"):
            by_parent[(parenttype, parent)].append(row)
    return by_parent


def _resolve_doc_salesperson_label(doc, team_rows, user_names):
    if team_rows:
        names = [str(r.get("sales_person")) for r in team_rows if r.get("sales_person")]
        if names:
            return "、".join(dict.fromkeys(names))
    owner = str(doc.get("owner") or "")
    return str((user_names or {}).get(owner) or owner or "—")


def compute_today_sales(today_invoices, today_orders=(), *, currency="CNY", today="", user_names=None,
                        sales_team_rows=()):
    """Metric 1: Today's net Sales Invoice revenue + today's approved SO summary."""
    team_map = _sales_owner_map(sales_team_rows)
    net_total = ZERO
    gross_total = ZERO
    return_count = 0
    rows = []

    sorted_invoices = sorted(
        today_invoices or (),
        key=lambda d: (str(d.get("posting_date") or ""), str(d.get("name") or "")),
        reverse=True,
    )
    for inv in sorted_invoices:
        inv_net = _q2(inv.get("base_net_total"))
        inv_gross = _q2(inv.get("base_grand_total"))
        is_ret = bool(inv.get("is_return"))
        net_total += inv_net
        gross_total += inv_gross
        if is_ret:
            return_count += 1
        sp_label = _resolve_doc_salesperson_label(
            inv, team_map.get(("Sales Invoice", inv.get("name")), ()), user_names
        )
        rows.append({
            "doctype": "Sales Invoice",
            "docname": inv["name"],
            "route_target": _form_target("Sales Invoice", inv["name"]),
            "posting_date": str(inv.get("posting_date") or ""),
            "customer": inv.get("customer") or "",
            "customer_name": inv.get("customer_name") or inv.get("customer") or "",
            "salesperson_name": sp_label,
            "base_grand_total": float(inv_gross),
            "base_net_total": float(inv_net),
            "is_return": is_ret,
            "invoice_type": "红字贷项" if is_ret else "正常发票",
            "currency": currency,
            "original_currency": inv.get("currency") or currency,
        })

    order_total = _q2(sum((number(o.get("base_net_total")) for o in (today_orders or ())), ZERO))
    order_count = len(today_orders or ())
    net_total = _q2(net_total)
    gross_total = _q2(gross_total)
    breakdown = _currency_breakdown(
        sorted_invoices, amount_field="net_total", base_field="base_net_total", company_currency=currency
    )

    subtitle = f"今日发票 {len(rows)} 张 · 已批订单 {_fmt_money(order_total, currency)}（{order_count} 单）"
    display = _fmt_money(net_total, currency)
    metric = {
        "metric_key": "today_sales",
        "label": "今日销售额",
        "value": float(net_total),
        "display": display,
        "display_value": display,
        "unit": currency,
        "currency": currency,
        "status": "ok",
        "pending_verification": False,
        "count": len(rows),
        "return_count": return_count,
        "gross_total": float(gross_total),
        "today_order_amount": float(order_total),
        "sales_order_amount": float(order_total),
        "today_order_count": order_count,
        "subtitle": subtitle,
        "subtext": subtitle,
        "currency_breakdown": breakdown,
    }

    drilldown = {
        "title": "今日销售额明细",
        "subtitle": f"统计日 {today} 已提交销售发票（含红字贷项冲减），共 {len(rows)} 张。",
        "formula_note": "今日销售额 = 当日已提交 Sales Invoice 本位币净额合计（红字贷项为负自动冲减）。",
        "summary_cards": [
            {"label": "今日净销售额", "value": _fmt_money(net_total, currency), "tone": "good" if net_total > ZERO else "default"},
            {"label": "今日含税总额", "value": _fmt_money(gross_total, currency), "tone": "default"},
            {"label": "今日发票数", "value": f"{len(rows)} 张" + (f"（含红字 {return_count}）" if return_count else ""), "tone": "default"},
            {"label": "今日已批销售订单", "value": f"{_fmt_money(order_total, currency)}（{order_count} 单）", "tone": "default"},
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "docname", "label": "发票单号", "type": "doc_link", "align": "left"},
            {"key": "posting_date", "label": "开票日期", "type": "date", "align": "center"},
            {"key": "customer_name", "label": "客户名称", "type": "text", "align": "left"},
            {"key": "salesperson_name", "label": "归属业务员", "type": "text", "align": "left"},
            {"key": "invoice_type", "label": "发票类型", "type": "badge", "align": "center"},
            {"key": "base_grand_total", "label": "含税金额", "type": "currency", "align": "right"},
            {"key": "base_net_total", "label": "净销售额", "type": "currency", "align": "right"},
        ],
        "rows": rows,
        "secondary_table": None,
    }
    return metric, drilldown


def compute_month_sales(month_invoices, *, prev_month_invoices=None, currency="CNY", month="",
                        user_names=None, sales_team_rows=(), filter_party=None, subtab=None):
    """Metric 2: Selected month's net Sales Invoice revenue with MoM comparison."""
    active_tab = subtab or "all"
    if active_tab not in ("all", "normal", "return", "unpaid"):
        _throw("无效的月销售发票筛选条件。", error_code="INVALID_SUBTAB")

    def matches(inv):
        if filter_party and str(filter_party).strip() not in (inv.get("customer"), inv.get("customer_name")):
            return False
        if active_tab == "unpaid":
            return not inv.get("is_return") and number(inv.get("outstanding_amount")) > ZERO
        return active_tab == "all" or bool(inv.get("is_return")) == (active_tab == "return")

    month_invoices = [inv for inv in month_invoices or () if matches(inv)]
    if prev_month_invoices is not None:
        prev_month_invoices = [inv for inv in prev_month_invoices if matches(inv)]
    team_map = _sales_owner_map(sales_team_rows)
    net_total = ZERO
    gross_total = ZERO
    return_count = 0
    all_rows = []

    sorted_invoices = sorted(
        month_invoices or (),
        key=lambda d: (str(d.get("posting_date") or ""), str(d.get("name") or "")),
        reverse=True,
    )
    for inv in sorted_invoices:
        inv_net = _q2(inv.get("base_net_total"))
        inv_gross = _q2(inv.get("base_grand_total"))
        is_ret = bool(inv.get("is_return"))
        net_total += inv_net
        gross_total += inv_gross
        if is_ret:
            return_count += 1
        sp_label = _resolve_doc_salesperson_label(
            inv, team_map.get(("Sales Invoice", inv.get("name")), ()), user_names
        )
        all_rows.append({
            "doctype": "Sales Invoice",
            "docname": inv["name"],
            "route_target": _form_target("Sales Invoice", inv["name"]),
            "posting_date": str(inv.get("posting_date") or ""),
            "customer": inv.get("customer") or "",
            "customer_name": inv.get("customer_name") or inv.get("customer") or "",
            "salesperson_name": sp_label,
            "base_grand_total": float(inv_gross),
            "base_net_total": float(inv_net),
            "is_return": is_ret,
            "invoice_type": "红字贷项" if is_ret else "正常发票",
            "status": str(inv.get("status") or ""),
            "currency": currency,
            "original_currency": inv.get("currency") or currency,
        })

    net_total = _q2(net_total)
    gross_total = _q2(gross_total)
    prev_total = None
    mom_pct = None
    if prev_month_invoices is not None:
        prev_total = _q2(sum((number(i.get("base_net_total")) for i in prev_month_invoices), ZERO))
        if prev_total > ZERO:
            mom_pct = float(_q1(((net_total - prev_total) / prev_total) * HUNDRED))

    breakdown = _currency_breakdown(
        sorted_invoices, amount_field="net_total", base_field="base_net_total", company_currency=currency
    )

    status_filter_note = "仅纳入已提交(docstatus=1)销售发票（含红字贷项自动冲减），不含草稿与已取消单据。"
    mom_text = (
        f" · 环比 {'+' if mom_pct >= 0 else ''}{mom_pct:.1f}%"
        if mom_pct is not None
        else (" · 上月无基数" if prev_month_invoices is not None else "")
    )
    subtitle = (
        f"{month} 共 {len(all_rows)} 张已提交发票"
        + (f"（含 {return_count} 张红字冲减）" if return_count else "")
        + mom_text
    )
    display = _fmt_money(net_total, currency)
    metric = {
        "metric_key": "month_sales",
        "label": "本月销售额",
        "value": float(net_total),
        "display": display,
        "display_value": display,
        "unit": currency,
        "currency": currency,
        "status": "ok",
        "pending_verification": False,
        "count": len(all_rows),
        "return_count": return_count,
        "gross_total": float(gross_total),
        "prev_month_total": float(prev_total) if prev_total is not None else None,
        "mom_pct": mom_pct,
        "status_filter_note": status_filter_note,
        "subtitle": subtitle,
        "subtext": subtitle,
        "currency_breakdown": breakdown,
    }

    mom_card_val = (
        f"{'+' if mom_pct >= 0 else ''}{mom_pct:.1f}%"
        if mom_pct is not None
        else "上月基数为零"
    )

    drilldown = {
        "title": f"{month} 本月销售额明细",
        "subtitle": f"所选自然月 {month} 已提交销售发票净额合计（含红字贷项冲减）。{status_filter_note}",
        "formula_note": f"本月销售额 = 所选月份已提交(docstatus=1) Sales Invoice 本位币净额（base_net_total）合计；环比 = (本月净额 - 上月净额) ÷ 上月净额 × 100%。{status_filter_note}",
        "summary_cards": [
            {"label": "净销售额合计", "value": _fmt_money(net_total, currency), "tone": "good" if net_total > ZERO else "default"},
            {"label": "含税总额合计", "value": _fmt_money(gross_total, currency), "tone": "default"},
            {"label": "环比变动", "value": mom_card_val, "tone": "good" if (mom_pct is not None and mom_pct >= 0) else ("warn" if mom_pct is not None else "default")},
            {"label": "发票张数（含红字）", "value": f"{len(all_rows)} 张（红字 {sum(1 for r in all_rows if r['is_return'])}）", "tone": "warn" if return_count else "default"},
        ],
        "subtabs": [
            {"key": "all", "label": "全部"},
            {"key": "normal", "label": "正常发票"},
            {"key": "return", "label": "红字贷项"},
            {"key": "unpaid", "label": "未收清"},
        ],
        "active_subtab": active_tab,
        "columns": [
            {"key": "docname", "label": "发票单号", "type": "doc_link", "align": "left"},
            {"key": "posting_date", "label": "开票日期", "type": "date", "align": "center"},
            {"key": "customer_name", "label": "客户名称", "type": "text", "align": "left"},
            {"key": "salesperson_name", "label": "归属业务员", "type": "text", "align": "left"},
            {"key": "invoice_type", "label": "发票类型", "type": "badge", "align": "center"},
            {"key": "status", "label": "单据状态", "type": "badge", "align": "center"},
            {"key": "base_grand_total", "label": "含税金额", "type": "currency", "align": "right"},
            {"key": "base_net_total", "label": "净销售额", "type": "currency", "align": "right"},
        ],
        "rows": all_rows,
        "secondary_table": None,
    }
    return metric, drilldown


def compute_actual_gross_profit(month_invoices, invoice_items, *, dn_item_rates=None, sle_rates=None,
                                sle_rows=None, currency="CNY", month=""):
    """Metric 3: Actual gross profit with strict honesty redline on missing or ambiguous costs."""
    inv_map = {inv["name"]: inv for inv in (month_invoices or ())}
    dn_rates = dn_item_rates or {}
    sle_map = dict(sle_rates or {})
    if sle_rows is not None:
        sle_map.update(build_sle_cost_map(sle_rows))

    # Count SINV lines sharing the same (parent, warehouse, item_code) or (dn_no, warehouse, item_code)
    # to detect multi-line ambiguity when detail keys are absent.
    sii_wh_counts = defaultdict(int)
    sii_dn_wh_counts = defaultdict(int)
    for item in invoice_items or ():
        parent = item.get("parent")
        if parent not in inv_map:
            continue
        wh = item.get("warehouse") or ""
        sku = item.get("item_code") or ""
        sii_wh_counts[(parent, wh, sku)] += 1
        if item.get("delivery_note"):
            sii_dn_wh_counts[(item.get("delivery_note"), wh, sku)] += 1

    rows = []
    total_revenue = ZERO
    verified_revenue = ZERO
    verified_cost = ZERO
    missing_cost_lines = 0
    ambiguous_cost_lines = 0

    for item in invoice_items or ():
        parent = item.get("parent")
        inv = inv_map.get(parent)
        if not inv:
            continue
        revenue = _q2(item.get("base_net_amount"))
        qty_raw = item.get("stock_qty")
        if qty_raw is None:
            qty_raw = item.get("qty")
        qty = number(qty_raw)
        total_revenue += revenue

        unit_cost = None
        cost_source = "missing"
        is_ambiguous = False
        sii_name = item.get("name") or ""
        dn_detail = item.get("dn_detail") or ""
        dn_no = item.get("delivery_note") or ""
        wh = item.get("warehouse") or ""
        item_code = item.get("item_code") or ""

        inv_rate = number(item.get("incoming_rate"))
        if inv_rate > ZERO:
            unit_cost = inv_rate
            cost_source = "invoice_incoming_rate"
        else:
            dn_val = None
            if dn_detail:
                dn_val = dn_rates.get(("detail", dn_no, dn_detail, wh, item_code))
                if not wh:
                    dn_val = dn_rates.get(dn_detail, dn_val)  # Legacy exact-detail maps
            elif dn_no:
                key = (dn_no, wh, item_code) if wh else (dn_no, item_code)
                dn_val = dn_rates.get(key)
                if dn_val is not None and sii_dn_wh_counts[(dn_no, wh, item_code)] > 1:
                    dn_val = _AMBIGUOUS

            if dn_val is _AMBIGUOUS:
                is_ambiguous = True
                cost_source = "ambiguous_dn"
            elif dn_val is not None and number(dn_val) > ZERO:
                unit_cost = number(dn_val)
                cost_source = "delivery_note_incoming_rate"
            else:
                # Never weaken a known detail or warehouse constraint when its match is absent.
                sle_val = None
                for vtype, no, detail, counts in (
                    ("Sales Invoice", parent, sii_name, sii_wh_counts),
                    ("Delivery Note", dn_no, dn_detail, sii_dn_wh_counts),
                ):
                    if not no:
                        continue
                    if detail:
                        key = ("detail", vtype, no, detail, wh, item_code)
                    elif wh:
                        key = ("wh", vtype, no, wh, item_code)
                    else:
                        key = (vtype, no, item_code)
                    if key in sle_map:
                        multiple = not detail and counts[(no, wh, item_code)] > 1
                        sle_val = _AMBIGUOUS if multiple else sle_map[key]
                        break

                if sle_val is _AMBIGUOUS:
                    is_ambiguous = True
                    cost_source = "ambiguous_sle"
                elif sle_val is not None and number(sle_val) > ZERO:
                    unit_cost = number(sle_val)
                    cost_source = "stock_ledger_entry"

        if qty == ZERO and revenue == ZERO:
            line_cost = ZERO
            line_profit = ZERO
            line_margin = None
            cost_verified = True
            cost_source = "zero_qty"
        elif unit_cost is not None and unit_cost > ZERO:
            line_cost = _q2(unit_cost * qty)
            line_profit = _q2(revenue - line_cost)
            line_margin = float(_q1((line_profit / revenue) * HUNDRED)) if revenue > ZERO else None
            cost_verified = True
            verified_revenue += revenue
            verified_cost += line_cost
        else:
            line_cost = None
            line_profit = None
            line_margin = None
            cost_verified = False
            missing_cost_lines += 1
            if is_ambiguous:
                ambiguous_cost_lines += 1

        rows.append({
            "doctype": "Sales Invoice",
            "docname": parent,
            "route_target": _form_target("Sales Invoice", parent),
            "posting_date": str(inv.get("posting_date") or ""),
            "customer_name": inv.get("customer_name") or inv.get("customer") or "",
            "delivery_note": dn_no,
            "delivery_note_target": _form_target("Delivery Note", dn_no) if dn_no else None,
            "item_code": item_code,
            "item_name": item.get("item_name") or item_code,
            "stock_qty": float(qty),
            "revenue": float(revenue),
            "unit_cost": float(_q2(unit_cost)) if unit_cost is not None else None,
            "cost": float(line_cost) if line_cost is not None else None,
            "gross_profit": float(line_profit) if line_profit is not None else None,
            "margin_pct": line_margin,
            "cost_source": cost_source,
            "cost_status": "ok" if cost_verified else "pending_verification",
            "cost_status_label": (
                "已核实"
                if cost_verified
                else ("成本待核实（同品多行歧义）" if is_ambiguous else "缺成本待核实")
            ),
            "currency": currency,
        })

    rows.sort(key=lambda r: (r["cost_status"] == "ok", str(r["posting_date"]), str(r["docname"])), reverse=False)
    total_revenue = _q2(total_revenue)
    verified_revenue = _q2(verified_revenue)
    verified_cost = _q2(verified_cost)
    verified_profit = _q2(verified_revenue - verified_cost)

    badge_text = ""
    if not rows:
        value = None
        margin_pct = None
        status = "pending_verification"
        badge_text = "待核实"
        display = "暂无开票（待核实）"
        subtitle = f"{month} 暂无已提交销售发票明细"
    elif missing_cost_lines > 0:
        value = None
        margin_pct = None
        status = "pending_verification"
        badge_text = "待核实"
        display = f"待核实（{missing_cost_lines} 行缺成本）"
        subtitle = (
            f"共 {len(rows)} 行明细，其中 {missing_cost_lines} 行缺结转成本"
            + (f"（含 {ambiguous_cost_lines} 行同单同品多行歧义）" if ambiguous_cost_lines else "")
            + "，未按 0 成本虚增毛利"
        )
    else:
        value = float(verified_profit)
        if total_revenue > ZERO:
            margin_dec = _q1((verified_profit / total_revenue) * HUNDRED)
            margin_pct = float(margin_dec)
            status = "warn" if verified_profit < ZERO else "ok"
            badge_text = "毛利为负" if status == "warn" else ""
            display = _fmt_money(verified_profit, currency)
            subtitle = f"毛利率 {margin_dec:.1f}% · 收入 {_fmt_money(total_revenue, currency)} · 成本 {_fmt_money(verified_cost, currency)}"
        else:
            margin_pct = None
            status = "pending_verification"
            badge_text = "待核实"
            display = f"{_fmt_money(verified_profit, currency)}（毛利率待核实）"
            subtitle = f"本月净收入 {_fmt_money(total_revenue, currency)}，毛利率分母非正待核实"

    metric = {
        "metric_key": "actual_gross_profit",
        "label": "实际销售毛利",
        "value": value,
        "display": display,
        "display_value": display,
        "unit": currency,
        "currency": currency,
        "status": status,
        "pending_verification": status == "pending_verification",
        "badge_text": badge_text,
        "margin_pct": margin_pct,
        "revenue": float(total_revenue),
        "cost": float(verified_cost) if missing_cost_lines == 0 and rows else None,
        "verified_cost": float(verified_cost),
        "verified_gross_profit": float(verified_profit),
        "total_lines": len(rows),
        "missing_cost_lines": missing_cost_lines,
        "ambiguous_cost_lines": ambiguous_cost_lines,
        "subtitle": subtitle,
        "subtext": subtitle,
    }

    drilldown = {
        "title": f"{month} 实际销售毛利核对明细",
        "subtitle": "逐行展示本月已提交销售发票净收入、实际结转成本、毛利率及关联出库单；缺成本或同单同品多行歧义行标为待核实，严禁按 0 成本虚增毛利。",
        "formula_note": "行毛利 = 销售净收入(base_net_amount) - 实际结转单价(优先发票 incoming_rate → 出库单 incoming_rate → SLE 实际出库单位成本 |stock_value_difference|/|actual_qty|) × 库存数量。",
        "summary_cards": [
            {"label": "实际毛利额", "value": display, "tone": "good" if status == "ok" and (value or 0) > 0 else "warn"},
            {"label": "毛利率", "value": _fmt_pct(margin_pct), "tone": "good" if status == "ok" else "warn"},
            {"label": "销售净收入", "value": _fmt_money(total_revenue, currency), "tone": "default"},
            {
                "label": "成本核实状态",
                "value": f"缺成本 {missing_cost_lines}/{len(rows)} 行" if missing_cost_lines else f"全部 {len(rows)} 行已核实",
                "tone": "warn" if missing_cost_lines else "good",
            },
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "docname", "label": "销售发票", "type": "doc_link", "align": "left"},
            {"key": "delivery_note", "label": "关联出库单", "type": "doc_link", "doctype": "Delivery Note", "route_target_field": "delivery_note_target", "align": "left"},
            {"key": "posting_date", "label": "开票日期", "type": "date", "align": "center"},
            {"key": "customer_name", "label": "客户", "type": "text", "align": "left"},
            {"key": "item_name", "label": "商品", "type": "text", "align": "left"},
            {"key": "stock_qty", "label": "数量", "type": "number", "align": "right"},
            {"key": "revenue", "label": "净收入", "type": "currency", "align": "right"},
            {"key": "cost", "label": "结转成本", "type": "currency", "align": "right"},
            {"key": "gross_profit", "label": "毛利额", "type": "currency", "align": "right"},
            {"key": "margin_pct", "label": "毛利率", "type": "percent", "align": "right"},
            {"key": "cost_status_label", "label": "成本状态", "type": "badge", "align": "center"},
        ],
        "rows": rows,
        "secondary_table": None,
    }
    return metric, drilldown


def compute_customer_sales_ranking(month_invoices, *, currency="CNY", month="", filter_party=None):
    """Metric 4: Customer net sales ranking for the selected month."""
    grouped = {}
    invoices_by_customer = defaultdict(list)
    for inv in month_invoices or ():
        party = str(inv.get("customer") or "未指定客户")
        party_name = str(inv.get("customer_name") or party)
        amt = _q2(inv.get("base_net_total"))
        entry = grouped.setdefault(party, {"party": party, "party_name": party_name, "amount": ZERO, "doc_count": 0})
        entry["amount"] += amt
        entry["doc_count"] += 1
        invoices_by_customer[party].append(inv)

    ranked_raw = sorted(
        grouped.values(),
        key=lambda r: (r["amount"], r["doc_count"], r["party"]),
        reverse=True,
    )
    total = _q2(sum((r["amount"] for r in ranked_raw), ZERO))

    all_items = []
    drill_rows = []
    for idx, entry in enumerate(ranked_raw, start=1):
        amt = _q2(entry["amount"])
        share = float(_q1((amt / total) * HUNDRED)) if total > ZERO else None
        item = {
            "rank": idx,
            "party": entry["party"],
            "party_name": entry["party_name"],
            "amount": float(amt),
            "doc_count": entry["doc_count"],
            "invoice_count": entry["doc_count"],
            "share_pct": share,
            "currency": currency,
        }
        all_items.append(item)
        drill_rows.append({
            **item,
            "doctype": "Customer",
            "docname": entry["party"],
            "route_target": _form_target("Customer", entry["party"]),
        })

    top_label = f"榜首 {all_items[0]['party_name']}（{_fmt_money(all_items[0]['amount'], currency)}）" if all_items else "本月暂无成交客户"
    metric = {
        "metric_key": "customer_sales_ranking",
        "label": "客户销售排行",
        "value": len(all_items),
        "display": f"{len(all_items)} 家",
        "unit": "家",
        "currency": currency,
        "status": "ok",
        "pending_verification": False,
        "count": len(all_items),
        "total": float(total),
        "items": all_items[:5],
        "subtitle": f"总额 {_fmt_money(total, currency)} · {top_label}",
    }

    secondary_table = None
    if filter_party:
        fp = str(filter_party).strip()
        matched_party = next((r["party"] for r in all_items if r["party"] == fp or r["party_name"] == fp), fp)
        party_invs = sorted(
            invoices_by_customer.get(matched_party, ()),
            key=lambda d: (str(d.get("posting_date") or ""), str(d.get("name") or "")),
            reverse=True,
        )
        sec_rows = [
            {
                "doctype": "Sales Invoice",
                "docname": inv["name"],
                "route_target": _form_target("Sales Invoice", inv["name"]),
                "posting_date": str(inv.get("posting_date") or ""),
                "invoice_type": "红字贷项" if inv.get("is_return") else "正常发票",
                "base_grand_total": float(_q2(inv.get("base_grand_total"))),
                "base_net_total": float(_q2(inv.get("base_net_total"))),
                "currency": currency,
                "original_currency": inv.get("currency") or currency,
            }
            for inv in party_invs
        ]
        party_display = grouped.get(matched_party, {}).get("party_name") or matched_party
        secondary_table = _paginate_secondary_table({
            "title": f"客户「{party_display}」{month} 销售发票原单（{len(sec_rows)} 张）",
            "columns": [
                {"key": "docname", "label": "销售发票", "type": "doc_link", "align": "left"},
                {"key": "posting_date", "label": "开票日期", "type": "date", "align": "center"},
                {"key": "invoice_type", "label": "类型", "type": "badge", "align": "center"},
                {"key": "base_grand_total", "label": "含税金额", "type": "currency", "align": "right"},
                {"key": "base_net_total", "label": "净销售额", "type": "currency", "align": "right"},
            ],
            "rows": sec_rows,
        }, page=1, page_size=max(50, len(sec_rows)))

    drilldown = {
        "title": f"{month} 客户销售排行榜",
        "subtitle": f"按所选自然月已提交销售发票净额降序汇总，共 {len(all_items)} 家客户；点击客户可展开本月全部原单。",
        "formula_note": "客户净销售额 = 该客户本月已提交 Sales Invoice 本位币净额合计（含红字冲减）；当排行总额 <= 0 时占比标为待核实。",
        "summary_cards": [
            {"label": "成交客户数", "value": f"{len(all_items)} 家", "tone": "default"},
            {"label": "客户销售总额", "value": _fmt_money(total, currency), "tone": "good" if total > ZERO else "default"},
            {"label": "第一名客户", "value": all_items[0]["party_name"] if all_items else "—", "tone": "default"},
            {
                "label": "Top5 集中度",
                "value": _fmt_pct(sum((number(i["share_pct"]) for i in all_items[:5] if i["share_pct"] is not None), ZERO)) if total > ZERO else "待核实",
                "tone": "default",
            },
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "rank", "label": "排名", "type": "number", "align": "center"},
            {"key": "party_name", "label": "客户名称", "type": "doc_link", "align": "left"},
            {"key": "doc_count", "label": "发票张数", "type": "number", "align": "right"},
            {"key": "amount", "label": "净销售额", "type": "currency", "align": "right"},
            {"key": "share_pct", "label": "占比", "type": "percent", "align": "right"},
        ],
        "rows": drill_rows,
        "secondary_table": secondary_table,
    }
    return metric, drilldown


def _attribute_to_salespeople(doc, parenttype, amount_field, team_map, user_names):
    """Attribute document net amount in proportion to Sales Team allocated_percentage.

    Never substitutes commission base allocated_amount for net sales, and never splits
    equally when allocated_percentage sums to 0 (falls back to document owner with flag).
    """
    total_amt = _q2(doc.get(amount_field))
    team_rows = team_map.get((parenttype, doc.get("name")), ())
    valid_rows = [r for r in team_rows if str(r.get("sales_person") or "").strip()]
    pct_sum = sum((max(ZERO, number(r.get("allocated_percentage"))) for r in valid_rows), ZERO)
    if valid_rows and pct_sum > ZERO:
        result = []
        cumulative_pct = allocated = ZERO
        for row in valid_rows:
            sp = str(row.get("sales_person") or "").strip()
            pct = number(row.get("allocated_percentage"))
            if pct <= ZERO:
                continue
            # Round cumulative allocations to conserve cents on both invoices and credit notes.
            cumulative_pct += pct
            through_row = _q2(total_amt * cumulative_pct / pct_sum)
            amt = through_row - allocated
            allocated = through_row
            result.append((sp, sp, "Sales Person", amt, False))
        if result:
            return result

    owner = str(doc.get("owner") or "未指定")
    display_name = str((user_names or {}).get(owner) or owner)
    zero_pct_fallback = bool(valid_rows and pct_sum <= ZERO)
    return [(owner, display_name, "User", total_amt, zero_pct_fallback)]


def compute_salesperson_performance(month_invoices, month_orders=(), *, sales_team_rows=(), user_names=None,
                                    currency="CNY", month="", filter_party=None):
    """Metric 5: Salesperson performance by Sales Team allocated_percentage (fallback owner)."""
    team_map = _sales_owner_map(sales_team_rows)
    grouped = {}
    docs_by_sp = defaultdict(list)
    zero_pct_fallback_docs = set()

    for inv in month_invoices or ():
        for sp_key, sp_name, sp_doctype, amt, zfb in _attribute_to_salespeople(
            inv, "Sales Invoice", "base_net_total", team_map, user_names
        ):
            if zfb:
                zero_pct_fallback_docs.add(("Sales Invoice", inv["name"]))
            entry = grouped.setdefault(sp_key, {
                "salesperson": sp_key,
                "salesperson_name": sp_name,
                "source_doctype": sp_doctype,
                "invoice_amount": ZERO,
                "order_amount": ZERO,
                "doc_count": 0,
                "order_count": 0,
            })
            entry["invoice_amount"] += amt
            entry["doc_count"] += 1
            docs_by_sp[sp_key].append({
                "doctype": "Sales Invoice",
                "docname": inv["name"],
                "route_target": _form_target("Sales Invoice", inv["name"]),
                "doc_type_label": "销售发票（红字）" if inv.get("is_return") else "销售发票",
                "doc_date": str(inv.get("posting_date") or ""),
                "customer_name": inv.get("customer_name") or inv.get("customer") or "",
                "amount": float(amt),
                "currency": currency,
            })

    for so in month_orders or ():
        for sp_key, sp_name, sp_doctype, amt, zfb in _attribute_to_salespeople(
            so, "Sales Order", "base_net_total", team_map, user_names
        ):
            if zfb:
                zero_pct_fallback_docs.add(("Sales Order", so["name"]))
            entry = grouped.setdefault(sp_key, {
                "salesperson": sp_key,
                "salesperson_name": sp_name,
                "source_doctype": sp_doctype,
                "invoice_amount": ZERO,
                "order_amount": ZERO,
                "doc_count": 0,
                "order_count": 0,
            })
            entry["order_amount"] += amt
            entry["order_count"] += 1
            docs_by_sp[sp_key].append({
                "doctype": "Sales Order",
                "docname": so["name"],
                "route_target": _form_target("Sales Order", so["name"]),
                "doc_type_label": "销售订单",
                "doc_date": str(so.get("transaction_date") or ""),
                "customer_name": so.get("customer_name") or so.get("customer") or "",
                "amount": float(amt),
                "currency": currency,
            })

    ranked_raw = sorted(
        grouped.values(),
        key=lambda r: (r["invoice_amount"], r["order_amount"], r["salesperson"]),
        reverse=True,
    )
    total_invoice = _q2(sum((r["invoice_amount"] for r in ranked_raw), ZERO))
    total_order = _q2(sum((r["order_amount"] for r in ranked_raw), ZERO))

    all_items = []
    drill_rows = []
    for idx, entry in enumerate(ranked_raw, start=1):
        inv_amt = _q2(entry["invoice_amount"])
        ord_amt = _q2(entry["order_amount"])
        share = float(_q1((inv_amt / total_invoice) * HUNDRED)) if total_invoice > ZERO else None
        item = {
            "rank": idx,
            "salesperson": entry["salesperson"],
            "salesperson_name": entry["salesperson_name"],
            "filter_party": entry["salesperson"],
            "sales_person": entry["salesperson"],
            "sales_person_name": entry["salesperson_name"],
            "amount": float(inv_amt),
            "invoice_amount": float(inv_amt),
            "order_amount": float(ord_amt),
            "doc_count": entry["doc_count"],
            "invoice_count": entry["doc_count"],
            "order_count": entry["order_count"],
            "share_pct": share,
            "currency": currency,
        }
        all_items.append(item)
        drill_rows.append({
            **item,
            "doctype": entry["source_doctype"],
            "docname": entry["salesperson"],
            "route_target": _form_target(entry["source_doctype"], entry["salesperson"]),
        })

    fallback_note = (
        f"（其中 {len(zero_pct_fallback_docs)} 笔单据销售团队分摊比例合计为 0%，已回退按制单归属人 owner 统计）"
        if zero_pct_fallback_docs
        else ""
    )
    metric = {
        "metric_key": "salesperson_performance",
        "label": "业务员业绩",
        "value": len(all_items),
        "display": f"{len(all_items)} 人",
        "unit": "人",
        "currency": currency,
        "status": "ok",
        "pending_verification": False,
        "count": len(all_items),
        "total": float(total_invoice),
        "total_order": float(total_order),
        "fallback_owner_count": len(zero_pct_fallback_docs),
        "items": all_items[:5],
        "subtitle": f"开票 {_fmt_money(total_invoice, currency)} · 订单 {_fmt_money(total_order, currency)}{fallback_note}",
    }

    secondary_table = None
    if filter_party:
        fp = str(filter_party).strip()
        matched_sp = next(
            (r["salesperson"] for r in all_items if r["salesperson"] == fp or r["salesperson_name"] == fp),
            fp,
        )
        sp_docs = sorted(
            docs_by_sp.get(matched_sp, ()),
            key=lambda d: (d["doc_date"], d["docname"]),
            reverse=True,
        )
        sp_display = grouped.get(matched_sp, {}).get("salesperson_name") or matched_sp
        secondary_table = _paginate_secondary_table({
            "title": f"业务员「{sp_display}」{month} 销售单据明细（{len(sp_docs)} 笔）",
            "columns": [
                {"key": "docname", "label": "单据编号", "type": "doc_link", "align": "left"},
                {"key": "doc_type_label", "label": "单据类型", "type": "badge", "align": "center"},
                {"key": "doc_date", "label": "单据日期", "type": "date", "align": "center"},
                {"key": "customer_name", "label": "客户名称", "type": "text", "align": "left"},
                {"key": "amount", "label": "归属金额", "type": "currency", "align": "right"},
            ],
            "rows": sp_docs,
        }, page=1, page_size=max(50, len(sp_docs)))

    drilldown = {
        "title": f"{month} 业务员业绩排行",
        "subtitle": f"优先按单据「销售团队(Sales Team)」分摊比例(allocated_percentage / 100 × 单据净额)归属；未配置或分摊比例合计为 0% 时回退制单归属人(owner)汇总。{fallback_note}",
        "formula_note": "业务员开票额 = 本月已提交 Sales Invoice 本位币净额 × 分摊比例合计（不用佣金基数 allocated_amount 替代）；当开票总额 <= 0 时占比标为待核实。",
        "summary_cards": [
            {"label": "有业绩人数", "value": f"{len(all_items)} 人", "tone": "default"},
            {"label": "本月开票总额", "value": _fmt_money(total_invoice, currency), "tone": "good" if total_invoice > ZERO else "default"},
            {"label": "本月已批订单总额", "value": _fmt_money(total_order, currency), "tone": "default"},
            {"label": "榜首业务员", "value": all_items[0]["salesperson_name"] if all_items else "—", "tone": "default"},
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "rank", "label": "排名", "type": "number", "align": "center"},
            {"key": "salesperson_name", "label": "业务员", "type": "doc_link", "align": "left"},
            {"key": "doc_count", "label": "开票张数", "type": "number", "align": "right"},
            {"key": "invoice_amount", "label": "开票净额", "type": "currency", "align": "right"},
            {"key": "order_amount", "label": "已批订单额", "type": "currency", "align": "right"},
            {"key": "share_pct", "label": "开票占比", "type": "percent", "align": "right"},
        ],
        "rows": drill_rows,
        "secondary_table": secondary_table,
    }
    return metric, drilldown


def compute_inventory_total_value(bins, items_by_code, warehouse_names, *, currency="CNY"):
    """Metric 6: Total inventory value (13% tax-inclusive + book cost value)."""
    rows = []
    total_tax_inclusive = ZERO
    total_cost = ZERO
    skus = set()
    unpriced_skus = set()
    wh_agg = {}

    rate_source_labels = {
        "custom": "维护含税价",
        "cost_converted": "成本折算13%含税",
        "unset": "未维护单价",
    }

    for b in bins or ():
        qty = number(b.get("actual_qty"))
        if qty <= ZERO:
            continue
        wh = b["warehouse"]
        code = b["item_code"]
        item = items_by_code.get(code) or {"name": code, "item_name": code}
        rate, source = resolve_rate(item, b.get("valuation_rate"))
        tax_amt = compute_tax_inclusive_amount(qty, rate)
        raw_sv = b.get("stock_value")
        cost_val = _q2(raw_sv) if raw_sv is not None else _q2(qty * number(b.get("valuation_rate")))

        skus.add(code)
        total_cost += cost_val
        if tax_amt is not None:
            total_tax_inclusive += tax_amt
        else:
            unpriced_skus.add(code)

        wh_label = warehouse_names.get(wh) or wh
        w_entry = wh_agg.setdefault(wh, {
            "doctype": "Warehouse",
            "docname": wh,
            "route_target": _inventory_target("", wh),
            "warehouse": wh,
            "warehouse_name": wh_label,
            "sku_set": set(),
            "tax_inclusive_amount": ZERO,
            "cost_value": ZERO,
        })
        w_entry["sku_set"].add(code)
        w_entry["cost_value"] += cost_val
        if tax_amt is not None:
            w_entry["tax_inclusive_amount"] += tax_amt

        rows.append({
            "doctype": "Item",
            "docname": code,
            "route_target": _inventory_target(code, wh),
            "warehouse": wh,
            "warehouse_name": wh_label,
            "impa_code": item.get("custom_impa_code") or "",
            "item_code": code,
            "item_name": item.get("item_name") or code,
            "actual_qty": float(qty),
            "stock_uom": item.get("stock_uom") or "",
            "tax_inclusive_rate": float(_q2(rate)) if rate is not None else None,
            "rate_source": source,
            "rate_source_label": rate_source_labels.get(source, source),
            "tax_inclusive_amount": float(tax_amt) if tax_amt is not None else None,
            "cost_value": float(cost_val),
        })

    rows.sort(
        key=lambda r: (
            r["tax_inclusive_amount"] is not None,
            r["tax_inclusive_amount"] if r["tax_inclusive_amount"] is not None else -1.0,
            r["cost_value"],
        ),
        reverse=True,
    )
    total_tax_inclusive = _q2(total_tax_inclusive)
    total_cost = _q2(total_cost)

    wh_rows = []
    for entry in sorted(wh_agg.values(), key=lambda e: e["tax_inclusive_amount"], reverse=True):
        wh_rows.append({
            "doctype": "Warehouse",
            "docname": entry["warehouse"],
            "route_target": _inventory_target("", entry["warehouse"]),
            "warehouse_name": entry["warehouse_name"],
            "sku_count": len(entry["sku_set"]),
            "tax_inclusive_amount": float(_q2(entry["tax_inclusive_amount"])),
            "cost_value": float(_q2(entry["cost_value"])),
        })

    subtitle = (
        f"账面成本 {_fmt_money(total_cost, currency)} · {len(skus)} 个在库SKU"
        + (f" · {len(unpriced_skus)} 个未维护含税价" if unpriced_skus else "")
    )
    display = _fmt_money(total_tax_inclusive, currency)
    metric = {
        "metric_key": "inventory_total_value",
        "label": "库存总价值",
        "value": float(total_tax_inclusive),
        "display": display,
        "display_value": display,
        "unit": currency,
        "currency": currency,
        "status": "warn" if unpriced_skus else "ok",
        "pending_verification": False,
        "badge_text": "部分未定价" if unpriced_skus else "",
        "cost_value": float(total_cost),
        "sku_count": len(skus),
        "row_count": len(rows),
        "unpriced_count": len(unpriced_skus),
        "unset_price_count": len(unpriced_skus),
        "subtitle": subtitle,
        "subtext": subtitle,
    }

    drilldown = {
        "title": "库存总价值明细（13%含税台账口径 & 账面成本）",
        "subtitle": "汇总授权启用叶子仓所有在库商品（actual_qty > 0），含税金额与「商品库存」台账完全同源。",
        "formula_note": "含税金额 = 现存数量 × 13%含税单价（复用 inventory_control.resolve_rate）；账面成本 = Bin.stock_value。",
        "summary_cards": [
            {"label": "13%含税库存总额", "value": _fmt_money(total_tax_inclusive, currency), "tone": "good"},
            {"label": "账面结存成本总额", "value": _fmt_money(total_cost, currency), "tone": "default"},
            {"label": "在库 SKU 数", "value": f"{len(skus)} 个", "tone": "default"},
            {
                "label": "未维护含税价 SKU",
                "value": f"{len(unpriced_skus)} 个",
                "tone": "warn" if unpriced_skus else "good",
            },
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "warehouse_name", "label": "仓库", "type": "text", "align": "left"},
            {"key": "impa_code", "label": "IMPA码", "type": "text", "align": "left"},
            {"key": "item_name", "label": "商品名称", "type": "doc_link", "align": "left"},
            {"key": "actual_qty", "label": "现存数量", "type": "number", "align": "right"},
            {"key": "tax_inclusive_rate", "label": "含税单价", "type": "currency", "align": "right"},
            {"key": "rate_source_label", "label": "单价口径", "type": "badge", "align": "center"},
            {"key": "tax_inclusive_amount", "label": "13%含税金额", "type": "currency", "align": "right"},
            {"key": "cost_value", "label": "账面成本", "type": "currency", "align": "right"},
        ],
        "rows": rows,
        "secondary_table": _paginate_secondary_table({
            "title": "分仓库存价值汇总",
            "columns": [
                {"key": "warehouse_name", "label": "仓库", "type": "doc_link", "align": "left"},
                {"key": "sku_count", "label": "在库SKU数", "type": "number", "align": "right"},
                {"key": "tax_inclusive_amount", "label": "13%含税总额", "type": "currency", "align": "right"},
                {"key": "cost_value", "label": "账面成本总额", "type": "currency", "align": "right"},
            ],
            "rows": wh_rows,
        }, page=1, page_size=max(50, len(wh_rows))) if wh_rows else None,
    }
    return metric, drilldown


def compute_shortage_items(bins, reservations, draft_out, open_so_lines, *, open_po_lines=(),
                           draft_in=(), item_reorders=(), items_by_code=None, warehouse_names=None,
                           subtab=None, currency="CNY"):
    """Metric 7: True shortage items via V22-REQ-02/04 row-level lock + same-order draft coverage.

    Strictly separates real order fulfillment shortage (order_shortage_qty / order_shortage_count)
    from safety stock reorder alerts (below_reorder_count / reorder_gap_qty), and deducts draft
    Purchase Receipts from in-transit PO quantity.
    """
    items_map = items_by_code or {}
    wh_names = warehouse_names or {}

    actual_by_key = defaultdict(Decimal)
    for b in bins or ():
        wh = b.get("warehouse")
        sku = b.get("item_code")
        if wh and sku:
            actual_by_key[(wh, sku)] += number(b.get("actual_qty"))

    # Group reservations, draft_out, draft_in, SO lines, PO lines by (warehouse, item_code)
    res_by_key = defaultdict(list)
    total_locked = defaultdict(Decimal)
    line_locked = defaultdict(Decimal)
    for r in reservations or ():
        if r.get("docstatus", 1) != 1 or r.get("status", "Reserved") not in ACTIVE:
            continue
        rem = max(ZERO, number(r.get("reserved_qty")) - number(r.get("delivered_qty")))
        if rem <= ZERO:
            continue
        wh, sku = r.get("warehouse"), r.get("item_code")
        if not wh or not sku:
            continue
        res_by_key[(wh, sku)].append(r)
        total_locked[(wh, sku)] += rem
        if r.get("voucher_type", "Sales Order") == "Sales Order" and r.get("voucher_no") and r.get("voucher_detail_no"):
            line_locked[(wh, sku, r["voucher_no"], r["voucher_detail_no"])] += rem

    draft_out_by_key = defaultdict(list)
    line_draft_out = defaultdict(Decimal)
    for d in draft_out or ():
        wh, sku = d.get("warehouse"), d.get("item_code")
        qty = abs(number(d.get("stock_qty")))
        if not wh or not sku or qty <= ZERO:
            continue
        draft_out_by_key[(wh, sku)].append(d)
        so_no, so_det = d.get("against_sales_order"), d.get("so_detail")
        if so_no and so_det:
            line_draft_out[(wh, sku, so_no, so_det)] += qty

    draft_in_by_key = defaultdict(list)
    draft_in_po_parent = defaultdict(Decimal)
    for d in draft_in or ():
        wh, sku = d.get("warehouse"), d.get("item_code")
        qty = abs(number(d.get("stock_qty")))
        if not wh or not sku or qty <= ZERO:
            continue
        draft_in_by_key[(wh, sku)].append(d)
        if not d.get("purchase_order_item") and d.get("purchase_order"):
            draft_in_po_parent[(wh, sku, d["purchase_order"])] += qty

    po_by_key = defaultdict(list)
    for p in open_po_lines or ():
        wh, sku = p.get("warehouse"), p.get("item_code")
        if not wh or not sku:
            continue
        rem = max(ZERO, number(p.get("stock_qty")) - number(p.get("received_qty")) * number(p.get("conversion_factor") or 1))
        if rem <= ZERO:
            continue
        po_item = p.get("purchase_order_item") or p.get("po_detail") or p.get("name")
        po_parent = p.get("purchase_order") or p.get("parent")
        po_by_key[(wh, sku)].append({
            "name": po_parent or "",
            "detail": po_item or "",
            "purchase_order_item": po_item,
            "purchase_order": po_parent,
            "remaining_qty": rem,
        })

    # Normalize Item Reorder rows (Frappe child table uses `parent` as item_code)
    normalized_reorders = []
    for r in item_reorders or ():
        wh = r.get("warehouse")
        sku = r.get("item_code") or r.get("parent")
        level = number(r.get("warehouse_reorder_level"))
        if wh and sku and level > ZERO:
            normalized_reorders.append({
                "warehouse": wh,
                "item_code": sku,
                "warehouse_reorder_level": level,
                "warehouse_reorder_qty": number(r.get("warehouse_reorder_qty")),
            })

    so_by_key = defaultdict(list)
    for line in open_so_lines or ():
        wh, sku = line.get("warehouse"), line.get("item_code")
        if not wh or not sku:
            continue
        demand = max(
            ZERO,
            number(line.get("stock_qty")) - number(line.get("delivered_qty")) * number(line.get("conversion_factor") or 1),
        )
        if demand <= ZERO:
            continue
        so_name = line.get("sales_order") or line.get("parent") or ""
        so_detail = line.get("so_detail") or line.get("name") or ""
        so_by_key[(wh, sku)].append({
            "sales_order": so_name,
            "so_detail": so_detail,
            "against_sales_order": so_name,
            "name": so_name,
            "detail": so_detail,
            "customer_name": line.get("customer_name") or line.get("customer") or "",
            "delivery_date": str(line.get("delivery_date") or ""),
            "demand_qty": demand,
            "remaining_qty": demand,
            "item_name": line.get("item_name") or "",
        })

    all_keys = (
        set(actual_by_key)
        | set(res_by_key)
        | set(draft_out_by_key)
        | set(draft_in_by_key)
        | set(so_by_key)
        | set(po_by_key)
        | {(r["warehouse"], r["item_code"]) for r in normalized_reorders}
    )

    # Explicitly initialize all keys (including reorder-only keys with no Bin/SO) and run
    # inventory_control.compute_stock_control_ledger for V22-REQ-02/04 parity.
    free_available = {}
    po_pending = {}
    draft_in_qty_map = {}
    uncovered_draft_out_map = {}
    for key in all_keys:
        actual = actual_by_key.setdefault(key, ZERO)
        ledger = compute_stock_control_ledger(
            qty=actual,
            reservations=res_by_key.get(key, ()),
            draft_out=draft_out_by_key.get(key, ()),
            draft_in=draft_in_by_key.get(key, ()),
            sales_orders=so_by_key.get(key, ()),
            purchase_orders=po_by_key.get(key, ()),
        )
        summary = ledger["summary"]
        free_available[key] = summary["free_available_qty"]
        uncovered_draft_out_map[key] = summary["unsettled_out_breakdown"]["uncovered_draft_out_qty"]
        draft_in_qty_map[key] = summary["unsettled_in_qty"]

        # Detail-linked receipts were deducted by the ledger. A header-only receipt can
        # consume the remaining balance of its own PO, never another order for this SKU.
        remaining_by_po = defaultdict(Decimal)
        for pending in ledger["pending_po_docs"]:
            remaining_by_po[pending["row"]["purchase_order"]] += pending["qty"]
        po_pending[key] = sum((
            max(ZERO, remaining - draft_in_po_parent[(*key, parent)])
            for parent, remaining in remaining_by_po.items()
        ), ZERO)

    # Compute true order fulfillment shortages with row-level lock + same-order draft coverage
    order_shortage_rows = []
    shortage_order_line_rows = []
    for key in sorted(so_by_key):
        wh, sku = key
        lines = so_by_key[key]
        actual = actual_by_key.get(key, ZERO)
        locked_total = total_locked.get(key, ZERO)
        uncovered_total = uncovered_draft_out_map.get(key, ZERO)
        free_pool = free_available.get(key, ZERO)

        total_demand = ZERO
        total_own_locked = ZERO
        total_own_draft = ZERO
        total_unreserved_by_lock = ZERO
        line_entries = []

        for l in lines:
            demand = l["demand_qty"]
            so_no, so_det = l["sales_order"], l["so_detail"]
            l_lock = line_locked[(wh, sku, so_no, so_det)] if (so_no and so_det) else ZERO
            l_draft = line_draft_out[(wh, sku, so_no, so_det)] if (so_no and so_det) else ZERO

            own_lock = min(demand, l_lock)
            # Same-order draft outbound beyond SRE lock covers this order line's demand.
            own_draft = min(max(ZERO, demand - own_lock), max(ZERO, l_draft - l_lock))
            unreserved_need = max(ZERO, demand - own_lock - own_draft)

            total_demand += demand
            total_own_locked += own_lock
            total_own_draft += own_draft
            total_unreserved_by_lock += max(ZERO, demand - own_lock)
            line_entries.append({
                **l,
                "own_locked_qty": own_lock,
                "own_draft_covered_qty": own_draft,
                "unreserved_need": unreserved_need,
            })

        # Physical stock available for non-locked SO lines excludes other locks and
        # uncovered draft outbound that does NOT belong to these open SO lines.
        other_uncovered_draft = max(ZERO, uncovered_total - total_own_draft)
        stock_for_non_locked_so = max(ZERO, actual - locked_total - other_uncovered_draft)
        fulfillable = total_own_locked + min(total_unreserved_by_lock, stock_for_non_locked_so)
        shortage = max(ZERO, total_demand - fulfillable)
        if shortage <= ZERO:
            continue

        unreserved_orders = [l["sales_order"] for l in line_entries if l["unreserved_need"] > ZERO and l["sales_order"]]
        all_orders = [l["sales_order"] for l in line_entries if l["sales_order"]]
        primary_so = unreserved_orders[0] if unreserved_orders else (all_orders[0] if all_orders else "")
        item = items_map.get(sku) or {}
        item_name = item.get("item_name") or (line_entries[0]["item_name"] if line_entries else sku)
        wh_label = wh_names.get(wh) or wh

        order_shortage_rows.append({
            "doctype": "Sales Order" if primary_so else "Item",
            "docname": primary_so or sku,
            "route_target": _form_target("Sales Order", primary_so) if primary_so else _inventory_target(sku, wh),
            "item_route_target": _inventory_target(sku, wh),
            "warehouse": wh,
            "warehouse_name": wh_label,
            "item_code": sku,
            "item_name": item_name,
            "sales_orders": "、".join(dict.fromkeys(unreserved_orders or all_orders)),
            "actual_qty": float(actual),
            "demand_qty": float(total_demand),
            "own_locked_qty": float(total_own_locked),
            "own_draft_covered_qty": float(total_own_draft),
            "free_available_qty": float(free_pool),
            "fulfillable_qty": float(fulfillable),
            "shortage_qty": float(shortage),
            "order_shortage_qty": float(shortage),
            "pending_po_qty": float(po_pending.get(key, ZERO)),
            "draft_in_qty": float(draft_in_qty_map.get(key, ZERO)),
            "shortage_type": "order_shortage",
            "shortage_type_label": "订单履约缺口",
        })

        for l in line_entries:
            shortage_order_line_rows.append({
                "doctype": "Sales Order",
                "docname": l["sales_order"],
                "route_target": _form_target("Sales Order", l["sales_order"]),
                "item_route_target": _inventory_target(sku, wh),
                "so_detail": l["so_detail"],
                "customer_name": l["customer_name"],
                "delivery_date": l["delivery_date"],
                "warehouse": wh,
                "warehouse_name": wh_label,
                "item_code": sku,
                "item_name": item_name,
                "demand_qty": float(l["demand_qty"]),
                "own_locked_qty": float(l["own_locked_qty"]),
                "own_draft_covered_qty": float(l["own_draft_covered_qty"]),
                "unreserved_need": float(l["unreserved_need"]),
                "sku_shortage_qty": float(shortage),
            })

    # Safety stock alerts (Item Reorder) — strictly separated from order shortages!
    safety_rows = []
    for r in normalized_reorders:
        wh, sku = r["warehouse"], r["item_code"]
        level = r["warehouse_reorder_level"]
        key = (wh, sku)
        actual = actual_by_key.get(key, ZERO)
        free_pool = free_available.get(key, ZERO)
        if free_pool >= level:
            continue
        gap = level - free_pool
        item = items_map.get(sku) or {}
        safety_rows.append({
            "doctype": "Item",
            "docname": sku,
            "route_target": _inventory_target(sku, wh),
            "item_route_target": _inventory_target(sku, wh),
            "warehouse": wh,
            "warehouse_name": wh_names.get(wh) or wh,
            "item_code": sku,
            "item_name": item.get("item_name") or sku,
            "sales_orders": f"安全库存线 {_fmt_qty(level)}",
            "actual_qty": float(actual),
            "reorder_level": float(level),
            "demand_qty": float(level),
            "own_locked_qty": float(total_locked.get(key, ZERO)),
            "own_draft_covered_qty": 0.0,
            "free_available_qty": float(free_pool),
            "fulfillable_qty": float(free_pool),
            "shortage_qty": float(gap),
            "reorder_gap_qty": float(gap),
            "pending_po_qty": float(po_pending.get(key, ZERO)),
            "draft_in_qty": float(draft_in_qty_map.get(key, ZERO)),
            "shortage_type": "safety_stock",
            "shortage_type_label": "低于安全库存",
        })

    order_shortage_rows.sort(key=lambda r: (r["shortage_qty"], r["item_code"]), reverse=True)
    safety_rows.sort(key=lambda r: (r["reorder_gap_qty"], r["item_code"]), reverse=True)
    shortage_order_line_rows.sort(key=lambda r: (r["delivery_date"] or "9999-12-31", r["docname"], r["item_code"]))

    order_shortage_skus = {r["item_code"] for r in order_shortage_rows}
    below_reorder_skus = {r["item_code"] for r in safety_rows}
    total_order_shortage_qty = sum((number(r["order_shortage_qty"]) for r in order_shortage_rows), ZERO)
    total_reorder_gap_qty = sum((number(r["reorder_gap_qty"]) for r in safety_rows), ZERO)

    has_risk = bool(order_shortage_skus or below_reorder_skus)
    status = "warn" if has_risk else "ok"
    badge_text = "存在订单缺口" if order_shortage_skus else ("低于安全线" if below_reorder_skus else "")

    subtitle = (
        f"订单真实缺口 {_fmt_qty(total_order_shortage_qty)}（{len(order_shortage_skus)} 个SKU）"
        + (f" · 低于安全线预警 {len(below_reorder_skus)} 个SKU（差额 {_fmt_qty(total_reorder_gap_qty)}）" if below_reorder_skus else "")
    )
    display = f"{len(order_shortage_skus)} 个SKU"
    metric = {
        "metric_key": "shortage_items",
        "label": "缺货商品",
        "value": len(order_shortage_skus),
        "display": display,
        "display_value": display,
        "unit": "SKU",
        "currency": currency,
        "status": status,
        "pending_verification": False,
        "badge_text": badge_text,
        "count": len(order_shortage_skus),
        "sku_count": len(order_shortage_skus),
        "row_count": len(order_shortage_rows),
        "order_shortage_count": len(order_shortage_skus),
        "order_shortage_qty": float(total_order_shortage_qty),
        "total_shortage_qty": float(total_order_shortage_qty),
        "below_reorder_count": len(below_reorder_skus),
        "safety_stock_alert_count": len(safety_rows),
        "reorder_gap_qty": float(total_reorder_gap_qty),
        "subtitle": subtitle,
        "subtext": subtitle,
    }

    active_tab = subtab if subtab in ("order_shortage", "safety_stock", "all") else "order_shortage"
    if active_tab == "safety_stock":
        tab_rows = safety_rows
    elif active_tab == "all":
        tab_rows = order_shortage_rows + safety_rows
    else:
        tab_rows = order_shortage_rows

    secondary_table = (
        _paginate_secondary_table({
            "title": f"缺货关联逐订单行明细（共 {len(shortage_order_line_rows)} 行）",
            "columns": [
                {"key": "docname", "label": "销售订单", "type": "doc_link", "route_target_field": "route_target", "align": "left"},
                {"key": "customer_name", "label": "客户", "type": "text", "align": "left"},
                {"key": "delivery_date", "label": "承诺交期", "type": "date", "align": "center"},
                {"key": "warehouse_name", "label": "仓库", "type": "text", "align": "left"},
                {"key": "item_name", "label": "商品台账", "type": "doc_link", "route_target_field": "item_route_target", "align": "left"},
                {"key": "demand_qty", "label": "未发需求", "type": "number", "align": "right"},
                {"key": "own_locked_qty", "label": "本行锁仓", "type": "number", "align": "right"},
                {"key": "own_draft_covered_qty", "label": "同单出库草稿覆盖", "type": "number", "align": "right"},
                {"key": "unreserved_need", "label": "待补需求", "type": "number", "align": "right"},
            ],
            "rows": shortage_order_line_rows,
        }, page=1, page_size=max(50, len(shortage_order_line_rows)))
        if shortage_order_line_rows and active_tab != "safety_stock"
        else None
    )

    drilldown = {
        "title": "缺货商品与安全库存预警明细",
        "subtitle": "真实订单缺口与低于安全库存预警严格分列核算；同订单行已锁仓或已开出库草稿覆盖的数量绝不重复扣减误报缺货；采购在途已扣除入库草稿。",
        "formula_note": "订单真实缺口 = max(0, 订单未发需求 - 本单锁仓 - 非锁仓可分配库存(已计入同单出库草稿覆盖))；安全线差额 = max(0, 安全库存线 - 仓内自由可用)；采购在途 = 未收采购订单量 - 关联入库草稿量。",
        "summary_cards": [
            {"label": "订单真实缺口 SKU", "value": f"{len(order_shortage_skus)} 个", "tone": "danger" if order_shortage_skus else "good"},
            {"label": "订单真实缺口数量", "value": _fmt_qty(total_order_shortage_qty), "tone": "danger" if total_order_shortage_qty > ZERO else "good"},
            {"label": "低于安全线 SKU", "value": f"{len(below_reorder_skus)} 个", "tone": "warn" if below_reorder_skus else "default"},
            {"label": "安全线差额合计", "value": _fmt_qty(total_reorder_gap_qty), "tone": "warn" if total_reorder_gap_qty > ZERO else "default"},
        ],
        "subtabs": [
            {"key": "order_shortage", "label": f"订单履约缺口 ({len(order_shortage_rows)})"},
            {"key": "safety_stock", "label": f"安全库存预警 ({len(safety_rows)})"},
        ],
        "active_subtab": active_tab,
        "columns": [
            {"key": "warehouse_name", "label": "仓库", "type": "text", "align": "left"},
            {"key": "item_name", "label": "商品（台账）", "type": "doc_link", "route_target_field": "item_route_target", "align": "left"},
            {"key": "sales_orders", "label": "关联订单/安全线", "type": "doc_link", "route_target_field": "route_target", "align": "left"},
            {"key": "demand_qty", "label": "需求/安全线", "type": "number", "align": "right"},
            {"key": "own_locked_qty", "label": "本单已锁", "type": "number", "align": "right"},
            {"key": "own_draft_covered_qty", "label": "同单草稿覆盖", "type": "number", "align": "right"},
            {"key": "free_available_qty", "label": "自由可用", "type": "number", "align": "right"},
            {"key": "shortage_qty", "label": "缺口/差额", "type": "number", "align": "right"},
            {"key": "pending_po_qty", "label": "净采购在途", "type": "number", "align": "right"},
            {"key": "shortage_type_label", "label": "类型", "type": "badge", "align": "center"},
        ],
        "rows": tab_rows,
        "secondary_table": secondary_table,
    }
    return metric, drilldown


def compute_slow_moving_items(bins, sle_activity, items_by_code, warehouse_names, *, today, slow_days=90,
                              currency="CNY", subtab=None):
    """Metric 8: Slow-moving inventory separating young stock and unknown-age stock."""
    today_date = _parse_date(today) or datetime.date.today()
    cutoff = today_date - datetime.timedelta(days=slow_days)
    activity = sle_activity or {}

    slow_rows = []
    young_rows = []
    unknown_age_rows = []
    slow_skus = set()
    young_skus = set()
    unknown_age_skus = set()
    tied_value = ZERO
    tied_cost = ZERO

    for b in bins or ():
        qty = number(b.get("actual_qty"))
        if qty <= ZERO:
            continue
        wh, code = b["warehouse"], b["item_code"]
        info = activity.get((wh, code)) or {}
        first_in = _parse_date(info.get("first_in_date"))
        last_out = _parse_date(info.get("last_sales_out_date"))

        # Active genuine sales outbound strictly inside the last slow_days days
        if last_out is not None and last_out > cutoff:
            continue

        item = (items_by_code or {}).get(code) or {"name": code, "item_name": code}
        rate, _ = resolve_rate(item, b.get("valuation_rate"))
        tax_amt = compute_tax_inclusive_amount(qty, rate)
        raw_sv = b.get("stock_value")
        cost_val = _q2(raw_sv) if raw_sv is not None else _q2(qty * number(b.get("valuation_rate")))
        row_tied = tax_amt if tax_amt is not None else cost_val
        age_days = (today_date - first_in).days if first_in is not None else None
        idle_days = (today_date - last_out).days if last_out is not None else age_days

        row = {
            "doctype": "Item",
            "docname": code,
            "route_target": _inventory_target(code, wh),
            "warehouse": wh,
            "warehouse_name": (warehouse_names or {}).get(wh) or wh,
            "item_code": code,
            "item_name": item.get("item_name") or code,
            "actual_qty": float(qty),
            "tied_value": float(_q2(row_tied)),
            "cost_value": float(cost_val),
            "first_in_date": str(first_in) if first_in else "无入库记录",
            "last_sales_out_date": str(last_out) if last_out else "无销售出库记录",
            "stock_age_days": age_days,
            "idle_days": idle_days,
            "currency": currency,
        }

        if info.get("restricted_sales_source"):
            row["status_label"] = "动销待核实（权限受限）"
            row["last_sales_out_date"] = None
            unknown_age_rows.append(row)
            unknown_age_skus.add(code)
        elif first_in is None:
            row["status_label"] = "库龄未知"
            unknown_age_rows.append(row)
            unknown_age_skus.add(code)
        elif first_in > cutoff:
            row["status_label"] = f"库龄未满{slow_days}天"
            young_rows.append(row)
            young_skus.add(code)
        else:
            row["status_label"] = f"超{slow_days}天无动销"
            slow_rows.append(row)
            slow_skus.add(code)
            tied_value += _q2(row_tied)
            tied_cost += cost_val

    slow_rows.sort(key=lambda r: (r["tied_value"], r["stock_age_days"] or 0), reverse=True)
    young_rows.sort(key=lambda r: (r["tied_value"], r["stock_age_days"] or 0), reverse=True)
    unknown_age_rows.sort(key=lambda r: (r["tied_value"], r["item_code"]), reverse=True)
    tied_value = _q2(tied_value)
    tied_cost = _q2(tied_cost)

    if slow_skus:
        status = "warn"
        badge_text = f"{slow_days}天未动"
    elif unknown_age_skus:
        status = "pending_verification"
        badge_text = "库龄或动销待核实"
    else:
        status = "ok"
        badge_text = ""

    subtitle = (
        f"占用 {_fmt_money(tied_value, currency)} · {len(young_skus)} 个新入库未满{slow_days}天"
        + (f" · {len(unknown_age_skus)} 个库龄或动销待核实" if unknown_age_skus else "")
    )
    display = f"{len(slow_skus)} 个SKU"
    metric = {
        "metric_key": "slow_moving_items",
        "label": "呆滞商品",
        "value": len(slow_skus),
        "display": display,
        "display_value": display,
        "unit": "SKU",
        "currency": currency,
        "status": status,
        "pending_verification": status == "pending_verification",
        "badge_text": badge_text,
        "count": len(slow_skus),
        "row_count": len(slow_rows),
        "tied_value": float(tied_value),
        "tied_up_amount": float(tied_value),
        "tied_cost_value": float(tied_cost),
        "young_stock_count": len(young_skus),
        "unknown_age_count": len(unknown_age_skus),
        "slow_days": slow_days,
        "subtitle": subtitle,
        "subtext": subtitle,
    }

    active_tab = subtab if subtab in ("slow_moving", "young_stock", "unknown_age") else "slow_moving"
    rows = (
        young_rows if active_tab == "young_stock"
        else unknown_age_rows if active_tab == "unknown_age"
        else slow_rows
    )

    drilldown = {
        "title": f"呆滞商品明细（阈值：{slow_days} 天）",
        "subtitle": f"仅计真实销售出库（销售出库单/直接扣库销售发票，不含内部调库/报废）；新入库未满 {slow_days} 天与无入库记录（库龄未知）均单独分列。",
        "formula_note": f"呆滞判定：actual_qty > 0 且 last_sales_out_date <= {cutoff}（或无销售出库）且 first_in_date <= {cutoff}；库龄未知或销售流水受限单独列入待核实。",
        "summary_cards": [
            {"label": "呆滞 SKU 数", "value": f"{len(slow_skus)} 个", "tone": "warn" if slow_skus else "good"},
            {"label": "呆滞占用金额", "value": _fmt_money(tied_value, currency), "tone": "warn" if tied_value > ZERO else "good"},
            {"label": f"库龄未满{slow_days}天", "value": f"{len(young_skus)} 个SKU", "tone": "default"},
            {"label": "库龄或动销待核实", "value": f"{len(unknown_age_skus)} 个SKU", "tone": "warn" if unknown_age_skus else "default"},
        ],
        "subtabs": [
            {"key": "slow_moving", "label": f"呆滞商品 ({len(slow_rows)})"},
            {"key": "young_stock", "label": f"新入库未满{slow_days}天 ({len(young_rows)})"},
            {"key": "unknown_age", "label": f"库龄或动销待核实 ({len(unknown_age_rows)})"},
        ],
        "active_subtab": active_tab,
        "columns": [
            {"key": "warehouse_name", "label": "仓库", "type": "text", "align": "left"},
            {"key": "item_name", "label": "商品名称", "type": "doc_link", "align": "left"},
            {"key": "actual_qty", "label": "现存数量", "type": "number", "align": "right"},
            {"key": "tied_value", "label": "占用金额", "type": "currency", "align": "right"},
            {"key": "last_sales_out_date", "label": "最近销售出库日", "type": "date", "align": "center"},
            {"key": "stock_age_days", "label": "库龄(天)", "type": "number", "align": "right"},
            {"key": "status_label", "label": "判定状态", "type": "badge", "align": "center"},
        ],
        "rows": rows,
        "secondary_table": None,
    }
    return metric, drilldown


def compute_inventory_turnover_days(bins, window_sles, *, slow_days=90, items_by_code=None,
                                    warehouse_names=None, currency="CNY",
                                    allow_sales_invoice=True, allow_delivery_note=True,
                                    restricted_source_count=0, sle_permission_denied=False):
    """Metric 9: Rolling inventory turnover days with RBAC source protection and average-value parity."""
    items_map = items_by_code or {}
    wh_names = warehouse_names or {}

    closing_value = ZERO
    ending_by_sku = defaultdict(Decimal)
    for b in bins or ():
        sv = _q2(b.get("stock_value")) if b.get("stock_value") is not None else _q2(
            number(b.get("actual_qty")) * number(b.get("valuation_rate"))
        )
        closing_value += sv
        if b.get("item_code"):
            ending_by_sku[b["item_code"]] += sv
    closing_value = _q2(closing_value)

    period_net_change = ZERO
    net_change_by_sku = defaultdict(Decimal)
    period_cogs = ZERO
    cogs_by_sku = defaultdict(Decimal)
    voucher_rows = []
    restricted_count = int(restricted_source_count or 0)

    for sle in window_sles or ():
        val_diff = number(sle.get("stock_value_difference"))
        sku = sle.get("item_code") or ""
        period_net_change += val_diff
        if sku:
            net_change_by_sku[sku] += val_diff

        if sle.get("restricted_sales_source"):
            restricted_count += 1
            continue

        if not sle.get("is_sales_cogs"):
            continue

        vtype = str(sle.get("voucher_type") or "")
        # Strict sales-only filter: NEVER count Stock Entry (Material Issue / Transfer) as sales COGS!
        if vtype not in ("Delivery Note", "Sales Invoice"):
            continue
        # Strict RBAC guard: NEVER expose or aggregate Sales Invoice / Delivery Note without permission!
        if vtype == "Sales Invoice" and not allow_sales_invoice:
            restricted_count += 1
            continue
        if vtype == "Delivery Note" and not allow_delivery_note:
            restricted_count += 1
            continue

        cogs_contrib = -val_diff
        period_cogs += cogs_contrib
        if sku:
            cogs_by_sku[sku] += cogs_contrib
        vno = sle.get("voucher_no") or sle.get("name") or ""
        wh = sle.get("warehouse") or ""
        voucher_rows.append({
            "doctype": vtype,
            "docname": vno,
            "route_target": _form_target(vtype, vno),
            "posting_date": str(sle.get("posting_date") or ""),
            "voucher_type": vtype,
            "warehouse_name": wh_names.get(wh) or wh,
            "item_code": sku,
            "item_name": (items_map.get(sku) or {}).get("item_name") or sku,
            "qty": float(abs(number(sle.get("actual_qty")))),
            "cogs_amount": float(_q2(cogs_contrib)),
            "currency": currency,
        })

    voucher_rows.sort(key=lambda r: (r["posting_date"], r["docname"]), reverse=True)
    opening_value = max(ZERO, _q2(closing_value - period_net_change))
    average_value = _q2((opening_value + closing_value) / Decimal(2))
    period_cogs = _q2(period_cogs)

    badge_text = ""
    if sle_permission_denied or restricted_count > 0:
        value = None
        daily_cogs = ZERO
        status = "pending_verification"
        badge_text = "待核实"
        display = "待核实（部分销售单据受权限限制）"
        subtitle = (
            f"存在 {restricted_count} 条受权限限制的销售出库成本来源已脱敏，无法完整核算周转天数"
            if restricted_count > 0
            else "当前账号无库存台账(Stock Ledger Entry)读权限，周转天数待核实"
        )
    elif period_cogs <= ZERO:
        value = None
        daily_cogs = ZERO
        status = "pending_verification"
        badge_text = "待核实"
        display = "暂无动销（待核实）"
        subtitle = f"近{slow_days}天真实销售出库成本 {_fmt_money(period_cogs, currency)} · 平均库存 {_fmt_money(average_value, currency)}"
    elif average_value <= ZERO:
        value = None
        daily_cogs = period_cogs / Decimal(slow_days)
        status = "pending_verification"
        badge_text = "待核实"
        display = "待核实（平均库存为零）"
        subtitle = f"近{slow_days}天销售成本 {_fmt_money(period_cogs, currency)} · 平均库存成本为零，无法计算周转天数"
    else:
        daily_cogs = period_cogs / Decimal(slow_days)
        turnover_dec = _q1(average_value / daily_cogs)
        value = float(turnover_dec)
        status = "ok" if turnover_dec <= Decimal("90") else "warn"
        badge_text = "周转偏慢" if status == "warn" else ""
        display = f"{turnover_dec:.1f} 天"
        subtitle = f"平均库存 {_fmt_money(average_value, currency)} · 近{slow_days}天COGS {_fmt_money(period_cogs, currency)}"

    # Do not publish the operands of an otherwise hidden cost difference.
    restricted = sle_permission_denied or restricted_count > 0
    if restricted:
        opening_value = average_value = closing_value = None

    # SKU contribution table — strictly uses average inventory value matching top-level formula!
    sku_rows = []
    all_skus = sorted(
        set(cogs_by_sku)
        | {k for k, v in ending_by_sku.items() if v > ZERO}
        | {k for k, v in net_change_by_sku.items() if v != ZERO}
    )
    for sku in (() if restricted else all_skus):
        s_cogs = _q2(cogs_by_sku[sku])
        s_end = _q2(ending_by_sku[sku])
        s_open = max(ZERO, _q2(s_end - net_change_by_sku[sku]))
        s_avg = _q2((s_open + s_end) / Decimal(2))
        if s_cogs == ZERO and s_avg == ZERO and s_end == ZERO:
            continue
        s_days = (
            float(_q1(s_avg / (s_cogs / Decimal(slow_days))))
            if (restricted_count == 0 and not sle_permission_denied and s_cogs > ZERO and s_avg > ZERO)
            else None
        )
        sku_rows.append({
            "doctype": "Item",
            "docname": sku,
            "route_target": _inventory_target(sku),
            "item_code": sku,
            "item_name": (items_map.get(sku) or {}).get("item_name") or sku,
            "opening_stock_value": float(s_open),
            "ending_stock_value": float(s_end),
            "average_stock_value": float(s_avg),
            "period_cogs": float(s_cogs),
            "turnover_days": s_days,
            "currency": currency,
        })
    sku_rows.sort(key=lambda r: (r["period_cogs"], r["average_stock_value"]), reverse=True)

    metric = {
        "metric_key": "inventory_turnover_days",
        "label": "库存周转天数",
        "value": value,
        "display": display,
        "display_value": display,
        "unit": "天",
        "currency": currency,
        "status": status,
        "pending_verification": status == "pending_verification",
        "badge_text": badge_text,
        "slow_days": slow_days,
        "opening_inventory_value": _to_float(opening_value),
        "closing_inventory_value": _to_float(closing_value),
        "average_inventory_value": _to_float(average_value),
        "period_cogs": None if restricted else float(period_cogs),
        "daily_cogs": None if restricted else float(_q2(daily_cogs)),
        "restricted_source_count": restricted_count,
        "subtitle": subtitle,
        "subtext": subtitle,
    }

    doc_col_label = "出库单号" if not allow_sales_invoice else "出库/发票单号"
    drilldown = {
        "title": f"库存周转天数测算明细（近 {slow_days} 天滚动口径）",
        "subtitle": (
            "透明呈现期初/期末/平均库存成本与期间真实销售出库成本（COGS，仅含授权可见销售出库单/直接扣库发票，不含内部调库报废）；受权限限制来源已脱敏。"
        ),
        "formula_note": f"周转天数 = 平均库存成本值 ÷ (近 {slow_days} 天真实销售出库成本 COGS ÷ {slow_days})；平均库存 = (期初成本 + 期末成本) ÷ 2；各 SKU 周转贡献统一使用平均库存成本。",
        "summary_cards": [
            {"label": "库存周转天数", "value": display, "tone": "good" if status == "ok" else "warn"},
            {"label": "平均库存成本", "value": _fmt_money(average_value, currency), "tone": "default"},
            {"label": "期初 / 期末成本", "value": f"{_fmt_money(opening_value, currency)} / {_fmt_money(closing_value, currency)}", "tone": "default"},
            {"label": f"近{slow_days}天销售成本(COGS)", "value": _fmt_money(None if restricted else period_cogs, currency), "tone": "default"},
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "docname", "label": doc_col_label, "type": "doc_link", "align": "left"},
            {"key": "posting_date", "label": "过账日期", "type": "date", "align": "center"},
            {"key": "warehouse_name", "label": "仓库", "type": "text", "align": "left"},
            {"key": "item_name", "label": "商品名称", "type": "text", "align": "left"},
            {"key": "qty", "label": "数量", "type": "number", "align": "right"},
            {"key": "cogs_amount", "label": "结转成本", "type": "currency", "align": "right"},
        ],
        "rows": voucher_rows,
        "secondary_table": _paginate_secondary_table({
            "title": f"SKU 周转贡献明细（共 {len(sku_rows)} 项，平均库存口径）",
            "columns": [
                {"key": "item_name", "label": "商品名称", "type": "doc_link", "align": "left"},
                {"key": "average_stock_value", "label": "平均库存成本", "type": "currency", "align": "right"},
                {"key": "ending_stock_value", "label": "期末库存成本", "type": "currency", "align": "right"},
                {"key": "period_cogs", "label": f"近{slow_days}天COGS", "type": "currency", "align": "right"},
                {"key": "turnover_days", "label": "参考周转天数", "type": "number", "align": "right"},
            ],
            "rows": sku_rows,
        }, page=1, page_size=max(50, len(sku_rows))) if sku_rows else None,
    }
    return metric, drilldown


def compute_pending_delivery_orders(open_orders, open_so_lines, reservations, draft_out, *,
                                    today, currency="CNY"):
    """Metric 10: Submitted, unclosed, partially/undelivered Sales Orders (strictly authorized lines only)."""
    today_date = _parse_date(today) or datetime.date.today()

    line_locked = defaultdict(Decimal)
    for r in reservations or ():
        if r.get("docstatus", 1) != 1 or r.get("status", "Reserved") not in ACTIVE:
            continue
        rem = max(ZERO, number(r.get("reserved_qty")) - number(r.get("delivered_qty")))
        if rem > ZERO and r.get("voucher_type", "Sales Order") == "Sales Order":
            line_locked[(r.get("voucher_no"), r.get("voucher_detail_no"))] += rem

    draft_so_names = {
        d.get("against_sales_order")
        for d in (draft_out or ())
        if d.get("against_sales_order")
    }

    lines_by_so = defaultdict(list)
    for line in open_so_lines or ():
        parent = line.get("sales_order") or line.get("parent")
        if parent:
            lines_by_so[parent].append(line)

    rows = []
    total_pending_amount = ZERO
    total_pending_qty = ZERO
    fully_locked_count = 0
    to_prepare_count = 0
    overdue_count = 0

    for order in open_orders or ():
        if order.get("docstatus", 1) != 1 or order.get("status") in CLOSED:
            continue
        if number(order.get("per_delivered")) >= HUNDRED:
            continue
        so_name = order["name"]
        so_lines = lines_by_so.get(so_name, ())
        # RBAC P0 #3: If all lines of a Sales Order were filtered out by warehouse/item permissions,
        # NEVER fall back to whole-order base_net_total/grand_total — exclude the order completely!
        if not so_lines:
            continue

        order_rem_qty = ZERO
        order_locked_qty = ZERO
        order_pending_amt = ZERO
        for line in so_lines:
            stock_qty = number(line.get("stock_qty"))
            rem = max(ZERO, stock_qty - number(line.get("delivered_qty")) * number(line.get("conversion_factor") or 1))
            if rem <= ZERO:
                continue
            order_rem_qty += rem
            so_detail = line.get("so_detail") or line.get("name")
            order_locked_qty += min(rem, line_locked[(so_name, so_detail)])
            line_net = number(line.get("base_net_amount") if line.get("base_net_amount") is not None else line.get("base_amount"))
            if stock_qty > ZERO:
                order_pending_amt += line_net * (rem / stock_qty)
        if order_rem_qty <= ZERO:
            continue
        order_pending_amt = _q2(order_pending_amt)

        deliv_date = _parse_date(order.get("delivery_date"))
        is_overdue = bool(deliv_date and deliv_date < today_date)
        fully_locked = bool(order_rem_qty > ZERO and order_locked_qty >= order_rem_qty)
        has_draft_dn = so_name in draft_so_names

        if fully_locked:
            fully_locked_count += 1
            lock_label = "全额锁仓可发"
        else:
            to_prepare_count += 1
            lock_label = "部分锁仓（待备货）" if order_locked_qty > ZERO else "待备货/未锁仓"

        if is_overdue:
            overdue_count += 1

        total_pending_amount += order_pending_amt
        total_pending_qty += order_rem_qty

        rows.append({
            "doctype": "Sales Order",
            "docname": so_name,
            "route_target": _form_target("Sales Order", so_name),
            "customer": order.get("customer") or "",
            "customer_name": order.get("customer_name") or order.get("customer") or "",
            "transaction_date": str(order.get("transaction_date") or ""),
            "delivery_date": str(deliv_date) if deliv_date else "",
            "is_overdue": is_overdue,
            "overdue_label": "已超交期" if is_overdue else "正常",
            "pending_qty": float(order_rem_qty),
            "pending_amount": float(order_pending_amt),
            "own_locked_qty": float(order_locked_qty),
            "fully_locked": fully_locked,
            "lock_status_label": lock_label,
            "has_draft_dn": has_draft_dn,
            "draft_dn_label": "已开出库草稿" if has_draft_dn else "未开出库草稿",
            "currency": currency,
        })

    rows.sort(key=lambda r: (not r["is_overdue"], r["delivery_date"] or "9999-12-31", r["docname"]))
    total_pending_amount = _q2(total_pending_amount)

    subtitle = (
        f"待发 {_fmt_money(total_pending_amount, currency)} · 待备货 {to_prepare_count} 单 · 全额锁仓 {fully_locked_count} 单 · 逾期 {overdue_count} 单"
    )
    display = f"{len(rows)} 单"
    metric = {
        "metric_key": "pending_delivery_orders",
        "label": "待发货订单",
        "value": len(rows),
        "display": display,
        "display_value": display,
        "unit": "单",
        "currency": currency,
        "status": "warn" if overdue_count > 0 else "ok",
        "pending_verification": False,
        "badge_text": f"超期 {overdue_count}" if overdue_count > 0 else "",
        "count": len(rows),
        "pending_amount": float(total_pending_amount),
        "pending_qty": float(total_pending_qty),
        "fully_locked_count": fully_locked_count,
        "to_prepare_count": to_prepare_count,
        "overdue_count": overdue_count,
        "subtitle": subtitle,
        "subtext": subtitle,
    }

    drilldown = {
        "title": "待发货销售订单明细",
        "subtitle": f"已提交未关闭且在授权仓库存在未发明细行的销售订单，共 {len(rows)} 单，按交期紧迫度排序。",
        "formula_note": "待发金额严格仅汇总当前用户授权可见明细行的未发本位币净额；未全额锁仓的订单计入「待备货订单」。",
        "summary_cards": [
            {"label": "待发货订单数", "value": f"{len(rows)} 单", "tone": "default"},
            {"label": "待发总金额", "value": _fmt_money(total_pending_amount, currency), "tone": "default"},
            {"label": "待备货 / 全额锁仓", "value": f"{to_prepare_count} 单 / {fully_locked_count} 单", "tone": "warn" if to_prepare_count else "good"},
            {"label": "已超交期订单", "value": f"{overdue_count} 单", "tone": "danger" if overdue_count else "good"},
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "docname", "label": "销售订单", "type": "doc_link", "align": "left"},
            {"key": "customer_name", "label": "客户名称", "type": "text", "align": "left"},
            {"key": "delivery_date", "label": "承诺交期", "type": "date", "align": "center"},
            {"key": "overdue_label", "label": "交期状态", "type": "badge", "align": "center"},
            {"key": "pending_qty", "label": "待发数量", "type": "number", "align": "right"},
            {"key": "pending_amount", "label": "待发金额", "type": "currency", "align": "right"},
            {"key": "lock_status_label", "label": "锁仓状态", "type": "badge", "align": "center"},
            {"key": "draft_dn_label", "label": "出库草稿", "type": "badge", "align": "center"},
        ],
        "rows": rows,
        "secondary_table": None,
    }
    return metric, drilldown


def _compute_ar_ap(invoices, *, kind, currency="CNY", filter_party=None):
    is_ar = kind == "ar"
    doctype = "Sales Invoice" if is_ar else "Purchase Invoice"
    party_field = "customer" if is_ar else "supplier"
    party_name_field = "customer_name" if is_ar else "supplier_name"
    party_label = "客户" if is_ar else "供应商"
    metric_key = "accounts_receivable" if is_ar else "accounts_payable"
    label = "应收账款" if is_ar else "应付账款"

    total = ZERO
    gross_positive = ZERO
    return_deduction = ZERO
    return_count = 0
    all_rows = []
    party_agg = {}
    currency_docs = []

    for inv in invoices or ():
        is_ret = bool(inv.get("is_return"))
        base_out = _outstanding_to_base(inv, currency)
        if base_out == ZERO:
            continue
        base_grand = _q2(inv.get("base_grand_total"))
        # Red-letter return invoices always offset/deduct AR/AP (guard against unsigned positive input)
        if is_ret and base_out > ZERO and base_grand <= ZERO:
            base_out = -base_out
        orig_out = _original_outstanding(inv, base_out, currency)
        base_settled = _q2(base_grand - base_out)
        party = str(inv.get(party_field) or "")
        party_name = str(inv.get(party_name_field) or party)

        total += base_out
        if is_ret or base_out < ZERO:
            return_count += 1
            return_deduction += abs(base_out)
        else:
            gross_positive += base_out

        inv_cur = str(inv.get("currency") or currency)
        currency_docs.append({
            "currency": inv_cur,
            "outstanding_amount": orig_out,
            "base_outstanding": base_out,
        })
        p_entry = party_agg.setdefault(party, {
            "doctype": "Customer" if is_ar else "Supplier",
            "docname": party,
            "route_target": _form_target("Customer" if is_ar else "Supplier", party),
            "party": party,
            "party_name": party_name,
            "doc_count": 0,
            "base_outstanding": ZERO,
        })
        p_entry["doc_count"] += 1
        p_entry["base_outstanding"] += base_out

        all_rows.append({
            "doctype": doctype,
            "docname": inv["name"],
            "route_target": _form_target(doctype, inv["name"]),
            "party": party,
            "party_name": party_name,
            "posting_date": str(inv.get("posting_date") or ""),
            "due_date": str(inv.get("due_date") or ""),
            "base_grand_total": float(base_grand),
            "base_settled": float(base_settled),
            "base_outstanding": float(base_out),
            "original_outstanding": float(orig_out),
            "is_return": is_ret,
            "invoice_type": ("红字贷项" if is_ar else "红字借项") if is_ret else "正常发票",
            "currency": currency,
            "original_currency": inv_cur,
        })

    all_rows.sort(key=lambda r: (r["base_outstanding"], r["due_date"] or ""), reverse=True)
    total = _q2(total)
    gross_positive = _q2(gross_positive)
    return_deduction = _q2(return_deduction)
    breakdown = _currency_breakdown(
        currency_docs, amount_field="outstanding_amount", base_field="base_outstanding", company_currency=currency
    )

    party_rows = []
    for entry in sorted(party_agg.values(), key=lambda e: e["base_outstanding"], reverse=True):
        party_rows.append({
            "doctype": entry["doctype"],
            "docname": entry["docname"],
            "route_target": entry["route_target"],
            "party": entry["party"],
            "party_name": entry["party_name"],
            "doc_count": entry["doc_count"],
            "base_outstanding": float(_q2(entry["base_outstanding"])),
            "currency": currency,
        })

    subtitle = (
        f"{len(all_rows)} 张未结清发票 · {len(party_rows)} 家{party_label}"
        + (f" · 红字抵减 {_fmt_money(return_deduction, currency)}" if return_deduction > ZERO else "")
    )
    display = _fmt_money(total, currency)
    metric = {
        "metric_key": metric_key,
        "label": label,
        "value": float(total),
        "display": display,
        "display_value": display,
        "unit": currency,
        "currency": currency,
        "status": "ok",
        "pending_verification": False,
        "count": len(all_rows),
        "party_count": len(party_rows),
        "gross_outstanding": float(gross_positive),
        "return_deduction": float(return_deduction),
        "return_count": return_count,
        "subtitle": subtitle,
        "subtext": subtitle,
        "currency_breakdown": breakdown,
    }
    if is_ar:
        metric["customer_count"] = len(party_rows)
    else:
        metric["supplier_count"] = len(party_rows)

    filtered_rows = all_rows
    if filter_party:
        fp = str(filter_party).strip()
        filtered_rows = [r for r in all_rows if r["party"] == fp or r["party_name"] == fp]

    filtered_total = _q2(sum((number(r["base_outstanding"]) for r in filtered_rows), ZERO))
    red_label = "红字贷项抵减" if is_ar else "红字借项抵减"

    drilldown = {
        "title": f"{label}明细",
        "subtitle": f"已提交且未结清的 {doctype} 净余额汇总（正常未结余额减去未冲减红字发票余额），按本位币核算。",
        "formula_note": (
            f"{label}净额 = 未结清正常 {doctype} 本位币余额 - 未冲减红字发票本位币余额；"
            "outstanding_amount 仅在 party_account_currency 存在且 != 本位币时乘 conversion_rate 折算，绝不重复折算。"
        ),
        "summary_cards": [
            {"label": f"{label}净额", "value": _fmt_money(filtered_total, currency), "tone": "default"},
            {"label": "正常未结余额", "value": _fmt_money(gross_positive, currency), "tone": "default"},
            {"label": red_label, "value": _fmt_money(return_deduction, currency), "tone": "default"},
            {"label": f"发票 / {party_label}", "value": f"{len(filtered_rows)} 张 / {len(party_rows)} 家", "tone": "default"},
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "docname", "label": "发票单号", "type": "doc_link", "align": "left"},
            {"key": "party_name", "label": f"{party_label}名称", "type": "text", "align": "left"},
            {"key": "invoice_type", "label": "类型", "type": "badge", "align": "center"},
            {"key": "posting_date", "label": "开票日期", "type": "date", "align": "center"},
            {"key": "due_date", "label": "到期日期", "type": "date", "align": "center"},
            {"key": "base_grand_total", "label": "发票原额", "type": "currency", "align": "right"},
            {"key": "base_settled", "label": "已收金额" if is_ar else "已付金额", "type": "currency", "align": "right"},
            {"key": "base_outstanding", "label": "未收余额" if is_ar else "未付余额", "type": "currency", "align": "right"},
        ],
        "rows": filtered_rows,
        "secondary_table": _paginate_secondary_table({
            "title": f"按{party_label}汇总",
            "columns": [
                {"key": "party_name", "label": f"{party_label}名称", "type": "doc_link", "align": "left"},
                {"key": "doc_count", "label": "未结发票数", "type": "number", "align": "right"},
                {"key": "base_outstanding", "label": f"{label}净额", "type": "currency", "align": "right"},
            ],
            "rows": party_rows,
        }, page=1, page_size=max(50, len(party_rows))) if party_rows else None,
    }
    return metric, drilldown


def compute_accounts_receivable(open_sales_invoices, *, currency="CNY", filter_party=None):
    """Metric 11: Accounts Receivable."""
    return _compute_ar_ap(open_sales_invoices, kind="ar", currency=currency, filter_party=filter_party)


def compute_accounts_payable(open_purchase_invoices, *, currency="CNY", filter_party=None):
    """Metric 12: Accounts Payable."""
    return _compute_ar_ap(open_purchase_invoices, kind="ap", currency=currency, filter_party=filter_party)


def _overdue_rows_and_aging(invoices, *, doctype, party_field, party_name_field, today_date, currency):
    rows = []
    buckets = {"d1_30": ZERO, "d31_60": ZERO, "d61_90": ZERO, "d90_plus": ZERO}
    total = ZERO
    parties = set()
    currency_docs = []

    for inv in invoices or ():
        if inv.get("is_return"):
            continue
        due = _parse_date(inv.get("due_date"))
        if due is None or due >= today_date:
            continue
        base_out = _outstanding_to_base(inv, currency)
        if base_out <= ZERO:
            continue
        days = (today_date - due).days
        if days < 1:
            continue
        orig_out = _original_outstanding(inv, base_out, currency)
        inv_cur = str(inv.get("currency") or currency)
        total += base_out
        currency_docs.append({
            "currency": inv_cur,
            "outstanding_amount": orig_out,
            "base_outstanding": base_out,
        })
        party = str(inv.get(party_field) or "")
        party_name = str(inv.get(party_name_field) or party)
        parties.add(party)
        if days <= 30:
            bucket_key, bucket_label = "d1_30", "1–30天"
        elif days <= 60:
            bucket_key, bucket_label = "d31_60", "31–60天"
        elif days <= 90:
            bucket_key, bucket_label = "d61_90", "61–90天"
        else:
            bucket_key, bucket_label = "d90_plus", "90天以上"
        buckets[bucket_key] += base_out

        rows.append({
            "doctype": doctype,
            "docname": inv["name"],
            "route_target": _form_target(doctype, inv["name"]),
            "party": party,
            "party_name": party_name,
            "posting_date": str(inv.get("posting_date") or ""),
            "due_date": str(due),
            "overdue_days": days,
            "aging_bucket": bucket_label,
            "base_outstanding": float(base_out),
            "original_outstanding": float(orig_out),
            "currency": currency,
            "original_currency": inv_cur,
        })

    rows.sort(key=lambda r: (r["overdue_days"], r["base_outstanding"]), reverse=True)
    aging = {k: float(_q2(v)) for k, v in buckets.items()}
    breakdown = _currency_breakdown(
        currency_docs, amount_field="outstanding_amount", base_field="base_outstanding", company_currency=currency
    )
    return rows, _q2(total), len(parties), aging, breakdown


def compute_overdue_receivables(open_sales_invoices, open_purchase_invoices=(), *, today, currency="CNY",
                                subtab=None):
    """Metric 13: Overdue Receivables with strict 4-bucket aging (d1_30, d31_60, d61_90, d90_plus)."""
    today_date = _parse_date(today) or datetime.date.today()
    ar_rows, ar_total, ar_customers, ar_aging, ar_breakdown = _overdue_rows_and_aging(
        open_sales_invoices,
        doctype="Sales Invoice",
        party_field="customer",
        party_name_field="customer_name",
        today_date=today_date,
        currency=currency,
    )
    ap_rows, ap_total, ap_suppliers, ap_aging, _ = _overdue_rows_and_aging(
        open_purchase_invoices,
        doctype="Purchase Invoice",
        party_field="supplier",
        party_name_field="supplier_name",
        today_date=today_date,
        currency=currency,
    )

    subtitle = f"{len(ar_rows)} 张逾期应收 · {ar_customers} 家客户"
    display = _fmt_money(ar_total, currency)
    metric = {
        "metric_key": "overdue_receivables",
        "label": "逾期欠款",
        "value": float(ar_total),
        "display": display,
        "display_value": display,
        "unit": currency,
        "currency": currency,
        "status": "warn" if ar_total > ZERO else "ok",
        "pending_verification": False,
        "badge_text": "已逾期" if ar_total > ZERO else "",
        "count": len(ar_rows),
        "customer_count": ar_customers,
        "aging": ar_aging,
        "overdue_payable_total": float(ap_total),
        "overdue_payable_count": len(ap_rows),
        "subtitle": subtitle,
        "subtext": subtitle,
        "currency_breakdown": ar_breakdown,
    }

    active_tab = "payable" if subtab == "payable" else "receivable"
    showing_ap = active_tab == "payable"
    rows = ap_rows if showing_ap else ar_rows
    aging = ap_aging if showing_ap else ar_aging
    active_total = ap_total if showing_ap else ar_total
    party_col_label = "供应商名称" if showing_ap else "客户名称"

    drilldown = {
        "title": "逾期欠款明细" + ("（逾期应付）" if showing_ap else "（逾期应收）"),
        "subtitle": f"截止 {today_date} 已严格超过到期日（due_date < {today_date}，不含 0 天未逾期）且仍有正数未结余额的已提交发票，按逾期天数降序排列。",
        "formula_note": "逾期应收 = 已提交非红字 Sales Invoice（本位币未收余额 > 0 且 逾期天数 >= 1）合计；严格按 1–30 / 31–60 / 61–90 / 90+ 四档账龄分列。",
        "summary_cards": [
            {"label": "逾期总额", "value": _fmt_money(active_total, currency), "tone": "danger" if active_total > ZERO else "good"},
            {"label": "1–30天", "value": _fmt_money(aging["d1_30"], currency), "tone": "default"},
            {"label": "31–60天", "value": _fmt_money(aging["d31_60"], currency), "tone": "warn" if aging["d31_60"] > 0 else "default"},
            {"label": "61–90天", "value": _fmt_money(aging["d61_90"], currency), "tone": "warn" if aging["d61_90"] > 0 else "default"},
            {"label": "90天以上", "value": _fmt_money(aging["d90_plus"], currency), "tone": "danger" if aging["d90_plus"] > 0 else "default"},
        ],
        "subtabs": [
            {"key": "receivable", "label": f"逾期应收 ({len(ar_rows)})"},
            {"key": "payable", "label": f"逾期应付 ({len(ap_rows)})"},
        ],
        "active_subtab": active_tab,
        "columns": [
            {"key": "docname", "label": "发票单号", "type": "doc_link", "align": "left"},
            {"key": "party_name", "label": party_col_label, "type": "text", "align": "left"},
            {"key": "due_date", "label": "到期日期", "type": "date", "align": "center"},
            {"key": "overdue_days", "label": "逾期天数", "type": "number", "align": "right"},
            {"key": "aging_bucket", "label": "账龄区间", "type": "badge", "align": "center"},
            {"key": "base_outstanding", "label": "逾期金额", "type": "currency", "align": "right"},
        ],
        "rows": rows,
        "secondary_table": None,
    }
    return metric, drilldown


def _payment_base_amount(pe):
    ptype = pe.get("payment_type")
    if ptype == "Receive":
        val = pe.get("base_received_amount")
        if val in (None, "") or number(val) == ZERO:
            val = pe.get("base_paid_amount")
        return _q2(val)
    val = pe.get("base_paid_amount")
    if val in (None, "") or number(val) == ZERO:
        val = pe.get("base_received_amount")
    return _q2(val)


def compute_today_payments(today_payments, *, payment_refs=None, today="", currency="CNY", subtab=None):
    """Metric 14: Today's submitted Receive / Pay Payment Entries and net cash flow."""
    refs_map = defaultdict(list)
    for ref in payment_refs or ():
        if ref.get("parent") and ref.get("reference_name"):
            refs_map[ref["parent"]].append(str(ref["reference_name"]))

    received = ZERO
    paid = ZERO
    all_rows = []
    receive_rows = []
    pay_rows = []

    for pe in sorted(today_payments or (), key=lambda d: str(d.get("name") or ""), reverse=True):
        ptype = pe.get("payment_type")
        if ptype not in ("Receive", "Pay"):
            continue
        amt = _payment_base_amount(pe)
        is_receive = ptype == "Receive"
        if is_receive:
            received += amt
        else:
            paid += amt
        refs = refs_map.get(pe["name"], [])
        row = {
            "doctype": "Payment Entry",
            "docname": pe["name"],
            "route_target": _form_target("Payment Entry", pe["name"]),
            "posting_date": str(pe.get("posting_date") or today),
            "payment_type": ptype,
            "payment_type_label": "收款" if is_receive else "付款",
            "party": pe.get("party") or "",
            "party_name": pe.get("party_name") or pe.get("party") or "",
            "mode_of_payment": pe.get("mode_of_payment") or "—",
            "amount": float(amt),
            "signed_amount": float(amt if is_receive else -amt),
            "references": "、".join(dict.fromkeys(refs)) if refs else (pe.get("reference_no") or "—"),
            "currency": currency,
        }
        all_rows.append(row)
        (receive_rows if is_receive else pay_rows).append(row)

    received = _q2(received)
    paid = _q2(paid)
    net = _q2(received - paid)

    subtitle = f"实收 {_fmt_money(received, currency)} · 实付 {_fmt_money(paid, currency)} · 共 {len(all_rows)} 笔"
    display = _fmt_money(net, currency)
    metric = {
        "metric_key": "today_payments",
        "label": "今日收付款",
        "value": float(net),
        "display": display,
        "display_value": display,
        "unit": currency,
        "currency": currency,
        "status": "ok",
        "pending_verification": False,
        "received": float(received),
        "paid": float(paid),
        "net": float(net),
        "count": len(all_rows),
        "receive_count": len(receive_rows),
        "pay_count": len(pay_rows),
        "subtitle": subtitle,
        "subtext": subtitle,
    }

    active_tab = subtab if subtab in ("all", "receive", "pay") else "all"
    rows = receive_rows if active_tab == "receive" else pay_rows if active_tab == "pay" else all_rows

    drilldown = {
        "title": f"今日收付款明细（{today}）",
        "subtitle": f"今日已提交收款与付款单据汇总，实收 {len(receive_rows)} 笔、实付 {len(pay_rows)} 笔。",
        "formula_note": "今日净流入 = 今日已提交 Receive 收款本位币合计 - 今日已提交 Pay 付款本位币合计。",
        "summary_cards": [
            {"label": "今日实收", "value": _fmt_money(received, currency), "tone": "good" if received > ZERO else "default"},
            {"label": "今日实付", "value": _fmt_money(paid, currency), "tone": "warn" if paid > ZERO else "default"},
            {"label": "今日净流入", "value": _fmt_money(net, currency), "tone": "good" if net >= ZERO else "danger"},
            {"label": "单据笔数", "value": f"{len(all_rows)} 笔", "tone": "default"},
        ],
        "subtabs": [
            {"key": "all", "label": f"全部 ({len(all_rows)})"},
            {"key": "receive", "label": f"今日实收 ({len(receive_rows)})"},
            {"key": "pay", "label": f"今日实付 ({len(pay_rows)})"},
        ],
        "active_subtab": active_tab,
        "columns": [
            {"key": "docname", "label": "收付款单号", "type": "doc_link", "align": "left"},
            {"key": "payment_type_label", "label": "方向", "type": "badge", "align": "center"},
            {"key": "party_name", "label": "往来单位", "type": "text", "align": "left"},
            {"key": "mode_of_payment", "label": "结算方式", "type": "text", "align": "center"},
            {"key": "amount", "label": "本位币金额", "type": "currency", "align": "right"},
            {"key": "references", "label": "关联单号", "type": "text", "align": "left"},
        ],
        "rows": rows,
        "secondary_table": None,
    }
    return metric, drilldown


def compute_month_collection_rate(month_payments, month_invoices, *, payment_refs=None, month="",
                                  currency="CNY"):
    """Metric 15: Monthly collection rate with unified tax-inclusive denominator & real reference allocation."""
    refs_map = defaultdict(list)
    for ref in payment_refs or ():
        if ref.get("parent") and ref.get("reference_name"):
            refs_map[ref["parent"]].append(str(ref["reference_name"]))

    received = ZERO
    payment_rows = []
    receive_pe_names = set()
    for pe in sorted(month_payments or (), key=lambda d: (str(d.get("posting_date") or ""), str(d.get("name") or "")), reverse=True):
        if pe.get("payment_type") != "Receive":
            continue
        amt = _payment_base_amount(pe)
        received += amt
        receive_pe_names.add(pe["name"])
        refs = refs_map.get(pe["name"], [])
        payment_rows.append({
            "doctype": "Payment Entry",
            "docname": pe["name"],
            "route_target": _form_target("Payment Entry", pe["name"]),
            "posting_date": str(pe.get("posting_date") or ""),
            "party_name": pe.get("party_name") or pe.get("party") or "",
            "mode_of_payment": pe.get("mode_of_payment") or "—",
            "amount": float(amt),
            "references": "、".join(dict.fromkeys(refs)) if refs else (pe.get("reference_no") or "—"),
            "currency": currency,
        })

    invoiced = ZERO
    invoiced_net = ZERO
    month_outstanding = ZERO
    invoice_rows = []
    month_invoice_map = {}
    currency_docs = []

    for inv in sorted(month_invoices or (), key=lambda d: (str(d.get("posting_date") or ""), str(d.get("name") or "")), reverse=True):
        base_grand = _q2(inv.get("base_grand_total"))
        base_net = _q2(inv.get("base_net_total"))
        base_out = _outstanding_to_base(inv, currency)
        invoiced += base_grand
        invoiced_net += base_net
        month_outstanding += base_out
        month_invoice_map[inv["name"]] = inv
        inv_cur = str(inv.get("currency") or currency)
        currency_docs.append({
            "currency": inv_cur,
            "grand_total": inv.get("grand_total") if inv.get("grand_total") is not None else base_grand,
            "base_grand_total": base_grand,
        })
        invoice_rows.append({
            "doctype": "Sales Invoice",
            "docname": inv["name"],
            "route_target": _form_target("Sales Invoice", inv["name"]),
            "posting_date": str(inv.get("posting_date") or ""),
            "customer_name": inv.get("customer_name") or inv.get("customer") or "",
            "invoice_type": "红字贷项" if inv.get("is_return") else "正常发票",
            "base_grand_total": float(base_grand),
            "base_net_total": float(base_net),
            "base_outstanding": float(base_out),
            "currency": currency,
            "original_currency": inv_cur,
        })

    received = _q2(received)
    invoiced = _q2(invoiced)
    invoiced_net = _q2(invoiced_net)
    month_outstanding = _q2(month_outstanding)

    # Strictly compute same_month_allocated from submitted Receive Payment Entry References
    # allocated to this month's Sales Invoices. NEVER fake via (invoiced - outstanding)!
    same_month_allocated = None
    if payment_refs is not None:
        alloc_total = ZERO
        refs_valid = True
        for ref in payment_refs:
            parent = ref.get("parent")
            if parent not in receive_pe_names:
                continue
            ref_dt = ref.get("reference_doctype")
            if ref_dt and ref_dt != "Sales Invoice":
                continue
            ref_name = ref.get("reference_name")
            if ref_name not in month_invoice_map:
                continue
            raw_alloc = ref.get("allocated_amount")
            if raw_alloc is None or raw_alloc == "":
                refs_valid = False
                break
            inv = month_invoice_map[ref_name]
            party_acc_cur = str(inv.get("party_account_currency") or "").strip()
            alloc_dec = number(raw_alloc)
            if party_acc_cur and party_acc_cur != str(currency or "CNY").strip():
                ex_rate = number(ref.get("exchange_rate") or inv.get("conversion_rate") or 1)
                alloc_total += _q2(alloc_dec * ex_rate)
            else:
                alloc_total += _q2(alloc_dec)
        if refs_valid:
            same_month_allocated = _q2(alloc_total)

    breakdown = _currency_breakdown(
        currency_docs, amount_field="grand_total", base_field="base_grand_total", company_currency=currency
    )

    badge_text = ""
    if invoiced <= ZERO:
        value = None
        same_month_rate = None
        status = "pending_verification"
        badge_text = "待核实"
        display = "暂无开票（待核实）"
        subtitle = f"本月实收 {_fmt_money(received, currency)} · 本月含税开票应收净额为 0（不含税净额 {_fmt_money(invoiced_net, currency)}）"
    else:
        rate_dec = _q1((received / invoiced) * HUNDRED)
        value = float(rate_dec)
        same_month_rate = (
            float(_q1((same_month_allocated / invoiced) * HUNDRED))
            if same_month_allocated is not None
            else None
        )
        status = "ok" if rate_dec >= Decimal("80") else "warn"
        badge_text = "回款偏低" if status == "warn" else ""
        display = f"{rate_dec:.1f}%"
        same_month_text = (
            f"当月核销实收 {same_month_rate:.1f}%"
            if same_month_rate is not None
            else "当月核销实收待核实"
        )
        subtitle = (
            f"本月实收 {_fmt_money(received, currency)} ÷ 含税开票应收净额 {_fmt_money(invoiced, currency)}"
            f"（不含税净额 {_fmt_money(invoiced_net, currency)}） · {same_month_text}"
        )

    metric = {
        "metric_key": "month_collection_rate",
        "label": "本月回款率",
        "value": value,
        "display": display,
        "display_value": display,
        "unit": "%",
        "currency": currency,
        "status": status,
        "pending_verification": status == "pending_verification",
        "badge_text": badge_text,
        "received": float(received),
        "invoiced": float(invoiced),
        "invoiced_net": float(invoiced_net),
        "month_outstanding": float(month_outstanding),
        "same_month_allocated": float(same_month_allocated) if same_month_allocated is not None else None,
        "same_month_rate": same_month_rate,
        "same_month_paid_pct": same_month_rate,
        "payment_count": len(payment_rows),
        "invoice_count": len(invoice_rows),
        "subtitle": subtitle,
        "subtext": subtitle,
        "currency_breakdown": breakdown,
    }

    drilldown = {
        "title": f"{month} 本月回款率分子/分母核对明细",
        "subtitle": "主指标与附表统一采用「本月含税开票应收净额（含红字冲减）」为分母，并附不含税开票净额参考；当月实收核销率严格依据 Payment Entry Reference 实际核销金额计算。",
        "formula_note": "本月回款率 = 本月实收货款 ÷ 本月含税开票应收净额（含红字冲减）× 100%；当月实收核销率 = 本月已提交 Receive 收款单核销至本月发票的实收合计 ÷ 本月含税开票应收净额（绝不用开票减未收余额冒充当月实收）。",
        "summary_cards": [
            {"label": "本月回款率", "value": display, "tone": "good" if status == "ok" else "warn"},
            {"label": "当月实收核销率", "value": _fmt_pct(same_month_rate), "tone": "default"},
            {"label": "分子：本月实收货款", "value": _fmt_money(received, currency), "tone": "good" if received > ZERO else "default"},
            {
                "label": "分母：含税开票应收净额",
                "value": _fmt_money(invoiced, currency),
                "subtext": f"参考不含税开票净额 {_fmt_money(invoiced_net, currency)}",
                "tone": "default",
            },
        ],
        "subtabs": [],
        "active_subtab": "",
        "columns": [
            {"key": "docname", "label": "收款单号", "type": "doc_link", "align": "left"},
            {"key": "posting_date", "label": "收款日期", "type": "date", "align": "center"},
            {"key": "party_name", "label": "付款客户", "type": "text", "align": "left"},
            {"key": "mode_of_payment", "label": "结算方式", "type": "text", "align": "center"},
            {"key": "amount", "label": "实收金额", "type": "currency", "align": "right"},
            {"key": "references", "label": "核销发票", "type": "text", "align": "left"},
        ],
        "rows": payment_rows,
        "secondary_table": _paginate_secondary_table({
            "title": f"分母明细：{month} 销售发票含税应收净额（{len(invoice_rows)} 张，含红字冲减）",
            "columns": [
                {"key": "docname", "label": "销售发票", "type": "doc_link", "align": "left"},
                {"key": "posting_date", "label": "开票日期", "type": "date", "align": "center"},
                {"key": "customer_name", "label": "客户名称", "type": "text", "align": "left"},
                {"key": "invoice_type", "label": "类型", "type": "badge", "align": "center"},
                {"key": "base_grand_total", "label": "含税应收额", "type": "currency", "align": "right"},
                {"key": "base_net_total", "label": "不含税净额(参考)", "type": "currency", "align": "right"},
                {"key": "base_outstanding", "label": "当前未收余额", "type": "currency", "align": "right"},
            ],
            "rows": invoice_rows,
        }, page=1, page_size=max(50, len(invoice_rows))),
    }
    return metric, drilldown


# ---------------------------------------------------------------------------
# Authorized ERPNext data loaders (zero raw SQL, zero permission bypasses)
# ---------------------------------------------------------------------------

def _get_list(doctype, fields, filters=None, order_by=None, *, group_by=None):
    if not _has_read_permission(doctype):
        return []
    kw = {"filters": filters or {}, "fields": list(fields), "limit_page_length": 0}
    if order_by:
        kw["order_by"] = order_by
    if group_by:
        kw["group_by"] = group_by
    return frappe.get_list(doctype, **kw)


def _complete_trade_list(doctype, fields, filters, order_by=None, *, lines_by_parent=None):
    """Only aggregate whole vouchers. List permissions alone do not check child links."""
    headers = _get_list(doctype, fields, filters, order_by=order_by)
    if not headers:
        return []
    lines = {}
    header_warehouses = {}
    warehouses, items = set(), set()
    for header in headers:
        name = header["name"]
        doc = frappe.get_doc(doctype, name)
        if (doc.get("company") != filters["company"] or doc.get("docstatus") != 1
                or not doc.has_permission("read")):
            continue
        children = doc.get("items") or ()
        if not children:
            continue
        lines[name] = children
        if doc.get("set_warehouse"):
            header_warehouses[name] = doc.get("set_warehouse")
            warehouses.add(header_warehouses[name])
        for row in children:
            if row.get("warehouse"):
                warehouses.add(row.get("warehouse"))
            if row.get("item_code"):
                items.add(row.get("item_code"))
    allowed_warehouses = {
        r["name"] for r in _get_list("Warehouse", ["name"], {
            "company": filters["company"], "name": ["in", sorted(warehouses)],
        })
    } if warehouses else set()
    allowed_items = {
        r["name"] for r in _get_list("Item", ["name"], {"name": ["in", sorted(items)]})
    } if items else set()

    # Empty links on service lines may be legitimate, but cannot establish scope
    # for an account restricted to a specific warehouse or product.
    restrictions = frappe.permissions.get_user_permissions(frappe.session.user) or {}
    authorized = []
    for header in headers:
        children = lines.get(header["name"])
        warehouse = header_warehouses.get(header["name"])
        if warehouse and warehouse not in allowed_warehouses:
            continue
        if not children or any(
            (r.get("warehouse") not in allowed_warehouses if r.get("warehouse") else restrictions.get("Warehouse"))
            or (r.get("item_code") not in allowed_items if r.get("item_code") else restrictions.get("Item"))
            for r in children
        ):
            continue
        authorized.append(header)
        if lines_by_parent is not None:
            lines_by_parent[header["name"]] = children
    return authorized


def _sales_cost_sources(company, invoice_items):
    """Resolve links and cost evidence only from authorized vouchers and ledger rows."""
    dn_names = sorted({r["delivery_note"] for r in invoice_items if r.get("delivery_note")})
    dn_lines = {}
    if dn_names:
        _complete_trade_list("Delivery Note", ["name"], {
            "company": company, "docstatus": 1, "name": ["in", dn_names],
        }, lines_by_parent=dn_lines)

    candidates = defaultdict(set)
    missing_items = set()
    for row in invoice_items:
        dn = row.get("delivery_note")
        if dn not in dn_lines:
            row["delivery_note"] = row["dn_detail"] = ""
        if number(row.get("incoming_rate")) <= ZERO and row.get("item_code"):
            candidates["Sales Invoice"].add(row["parent"])
            if row.get("delivery_note"):
                candidates["Delivery Note"].add(dn)
            missing_items.add(row["item_code"])

    sle_rows = []
    for voucher_type, names in candidates.items():
        # Keep voucher types separate even if a DN and an SI share the same name.
        sle_rows.extend(_get_list("Stock Ledger Entry", [
            "voucher_type", "voucher_no", "voucher_detail_no", "warehouse", "item_code",
            "actual_qty", "stock_value_difference",
        ], {
            "company": company, "is_cancelled": 0, "voucher_type": voucher_type,
            "voucher_no": ["in", sorted(names)], "item_code": ["in", sorted(missing_items)],
        }))
    dn_rows = (row for name in candidates.get("Delivery Note", ()) for row in dn_lines[name])
    return build_dn_cost_map(dn_rows), build_sle_cost_map(sle_rows)


def _resolve_company_scope(company=None):
    if company is not None and not isinstance(company, str):
        _throw("公司参数无效。", status_code=422, error_code="INVALID_COMPANY")
    if not _has_read_permission("Company"):
        _throw("当前账号无权查看公司资料。", status_code=403, error_code="COMPANY_FORBIDDEN", permission=True)
    companies = _get_list("Company", ["name", "company_name", "default_currency"], order_by="name")
    by_name = {c["name"]: c for c in companies}
    if company:
        if company not in by_name:
            _throw("公司超出授权范围。", status_code=403, error_code="COMPANY_FORBIDDEN", permission=True)
        selected = company
    else:
        default_company = frappe.db.get_single_value("Global Defaults", "default_company")
        user_default = frappe.defaults.get_user_default("Company")
        selected = None
        for candidate in (user_default, default_company, *by_name.keys()):
            if candidate in by_name and candidate not in SYNTHETIC:
                selected = candidate
                break
        if not selected:
            selected = default_company if default_company in by_name else next(iter(by_name), None)
    if not selected:
        _throw("未找到授权可见的业务公司。", status_code=403, error_code="NO_COMPANY", permission=True)
    company_list = [{"name": c["name"], "company_name": c.get("company_name") or c["name"]} for c in companies]
    currency = by_name[selected].get("default_currency") or "CNY"
    return selected, company_list, currency


def _load_user_names(owners):
    clean = sorted({str(o) for o in owners if o})
    if not clean:
        return {}
    result = {}
    for owner in clean:
        full_name = frappe.db.get_value("User", owner, "full_name")
        result[owner] = full_name or owner
    return result


def _load_sales_team(parenttype, parents):
    if not parents:
        return []
    st = frappe.qb.DocType("Sales Team")
    return (
        frappe.qb.from_(st)
        .select(st.parent, st.parenttype, st.sales_person, st.allocated_percentage, st.allocated_amount)
        .where((st.parenttype == parenttype) & st.parent.isin(list(parents)))
        .orderby(st.parent, st.idx)
        .run(as_dict=True)
    )


def _load_sales_data(company, month_start, month_end, today_date):
    _, prev_start, prev_end = _prev_month_bounds(month_start)
    inv_fields = [
        "name", "posting_date", "due_date", "customer", "customer_name", "owner",
        "currency", "party_account_currency", "conversion_rate", "net_total", "base_net_total",
        "grand_total", "base_grand_total", "outstanding_amount", "is_return", "status",
    ]
    invoice_lines = {}
    two_month_invoices = _complete_trade_list(
        "Sales Invoice",
        inv_fields,
        {"company": company, "docstatus": 1, "posting_date": ["between", [str(prev_start), str(month_end)]]},
        order_by="posting_date desc, name desc", lines_by_parent=invoice_lines,
    )
    month_invoices = []
    prev_month_invoices = []
    for inv in two_month_invoices:
        pdate = _parse_date(inv.get("posting_date"))
        if pdate is None:
            continue
        if month_start <= pdate <= month_end:
            month_invoices.append(inv)
        elif prev_start <= pdate <= prev_end:
            prev_month_invoices.append(inv)

    if prev_start <= today_date <= month_end:
        today_invoices = [i for i in two_month_invoices if _parse_date(i.get("posting_date")) == today_date]
    else:
        today_invoices = _complete_trade_list(
            "Sales Invoice",
            inv_fields,
            {"company": company, "docstatus": 1, "posting_date": str(today_date)},
            order_by="name desc",
        )

    so_fields = [
        "name", "transaction_date", "customer", "customer_name", "owner",
        "currency", "base_net_total", "base_grand_total", "status",
    ]
    month_orders = _complete_trade_list(
        "Sales Order",
        so_fields,
        {"company": company, "docstatus": 1, "transaction_date": ["between", [str(month_start), str(month_end)]]},
        order_by="transaction_date desc, name desc",
    )
    if month_start <= today_date <= month_end:
        today_orders = [o for o in month_orders if _parse_date(o.get("transaction_date")) == today_date]
    else:
        today_orders = _complete_trade_list(
            "Sales Order",
            so_fields,
            {"company": company, "docstatus": 1, "transaction_date": str(today_date)},
            order_by="name desc",
        )

    inv_names = [i["name"] for i in month_invoices]
    all_inv_names = list(dict.fromkeys(inv_names + [i["name"] for i in today_invoices]))
    so_names = [o["name"] for o in month_orders]

    invoice_items = []
    for name in inv_names:
        for line in invoice_lines[name]:
            row = {key: line.get(key) for key in (
                "name", "idx", "item_code", "item_name", "qty", "stock_qty", "base_net_amount",
                "incoming_rate", "delivery_note", "dn_detail", "warehouse",
            )}
            row["parent"] = name
            invoice_items.append(row)
    dn_item_rates, sle_rates = _sales_cost_sources(company, invoice_items)

    sales_team_rows = []
    if all_inv_names:
        sales_team_rows.extend(_load_sales_team("Sales Invoice", all_inv_names))
    if so_names:
        sales_team_rows.extend(_load_sales_team("Sales Order", so_names))

    owners = [d.get("owner") for d in (*month_invoices, *today_invoices, *month_orders, *today_orders)]
    user_names = _load_user_names(owners)

    return {
        "month_invoices": month_invoices,
        "prev_month_invoices": prev_month_invoices,
        "today_invoices": today_invoices,
        "month_orders": month_orders,
        "today_orders": today_orders,
        "invoice_items": invoice_items,
        "dn_item_rates": dn_item_rates,
        "sle_rates": sle_rates,
        "sales_team_rows": sales_team_rows,
        "user_names": user_names,
    }


def _load_inventory_data(company, today_date, slow_days):
    can_read_bin = _has_read_permission("Bin")
    can_read_item = _has_read_permission("Item")
    can_read_sle = _has_read_permission("Stock Ledger Entry")
    can_read_dn = _has_read_permission("Delivery Note")
    can_read_sinv = _has_read_permission("Sales Invoice") and resolve_dashboard_access()["sections"]["sales"]
    can_read_sre = _has_read_permission(SRE)

    warehouses = _get_list(
        "Warehouse",
        ["name", "warehouse_name", "company"],
        {"company": company, "is_group": 0, "disabled": 0},
        order_by="name",
    )
    wh_names = {w["name"]: (w.get("warehouse_name") or w["name"]) for w in warehouses}
    wh_list = list(wh_names)
    wh_set = set(wh_list)
    if not wh_list or not can_read_item:
        return {
            "warehouse_names": {},
            "bins": [],
            "items_by_code": {},
            "reservations": [],
            "draft_out": [],
            "draft_in": [],
            "open_orders": [],
            "open_so_lines": [],
            "open_po_lines": [],
            "item_reorders": [],
            "sle_activity": {},
            "window_sles": [],
            "allow_sales_invoice": can_read_sinv,
            "allow_delivery_note": can_read_dn,
            "sle_permission_denied": not can_read_sle,
        }

    raw_bins = []
    if can_read_bin:
        b = frappe.qb.DocType("Bin")
        raw_bins = (
            frappe.qb.from_(b)
            .select(b.item_code, b.warehouse, b.actual_qty, b.valuation_rate, b.stock_value)
            .where(b.warehouse.isin(wh_list))
            .run(as_dict=True)
        )

    raw_reservations = []
    if can_read_sre:
        s = frappe.qb.DocType(SRE)
        raw_reservations = (
            frappe.qb.from_(s)
            .select(
                s.name, s.warehouse, s.item_code, s.voucher_type, s.voucher_no,
                s.voucher_detail_no, s.reserved_qty, s.delivered_qty, s.status, s.docstatus,
            )
            .where((s.docstatus == 1) & s.status.isin(list(ACTIVE)) & s.warehouse.isin(wh_list))
            .run(as_dict=True)
        )

    raw_open_orders = _get_list(
        "Sales Order",
        ["name", "transaction_date", "delivery_date", "customer", "customer_name", "status", "per_delivered", "base_net_total", "base_grand_total", "docstatus"],
        {"company": company, "docstatus": 1, "status": ["not in", list(CLOSED)], "per_delivered": ["<", 100]},
        order_by="delivery_date asc, name asc",
    )
    raw_open_so_lines = []
    if raw_open_orders:
        order_map = {o["name"]: o for o in raw_open_orders}
        soi = frappe.qb.DocType("Sales Order Item")
        for row in (
            frappe.qb.from_(soi)
            .select(
                soi.name.as_("so_detail"), soi.parent.as_("sales_order"), soi.item_code, soi.item_name,
                soi.warehouse, soi.stock_qty, soi.delivered_qty, soi.conversion_factor,
                soi.base_net_amount, soi.base_amount,
            )
            .where(soi.parent.isin(list(order_map)) & soi.warehouse.isin(wh_list))
            .run(as_dict=True)
        ):
            hdr = order_map[row["sales_order"]]
            row["customer"] = hdr.get("customer")
            row["customer_name"] = hdr.get("customer_name")
            row["delivery_date"] = hdr.get("delivery_date")
            raw_open_so_lines.append(row)

    raw_open_po_lines = []
    open_pos = _get_list(
        "Purchase Order",
        ["name"],
        {"company": company, "docstatus": 1, "status": ["not in", list(CLOSED)]},
    )
    if open_pos:
        poi = frappe.qb.DocType("Purchase Order Item")
        raw_open_po_lines = (
            frappe.qb.from_(poi)
            .select(
                poi.name.as_("purchase_order_item"),
                poi.parent.as_("purchase_order"),
                poi.parent,
                poi.item_code,
                poi.warehouse,
                poi.stock_qty,
                poi.received_qty,
                poi.conversion_factor,
            )
            .where(poi.parent.isin([p["name"] for p in open_pos]) & poi.warehouse.isin(wh_list))
            .run(as_dict=True)
        )

    # Draft outbound vouchers (Delivery Note non-return, Purchase Receipt return, Stock Entry issue/transfer)
    raw_draft_out = []
    draft_dns = _get_list("Delivery Note", ["name"], {"company": company, "docstatus": 0, "is_return": 0})
    if draft_dns:
        dni = frappe.qb.DocType("Delivery Note Item")
        for row in (
            frappe.qb.from_(dni)
            .select(dni.parent, dni.item_code, dni.warehouse, dni.stock_qty, dni.against_sales_order, dni.so_detail)
            .where(dni.parent.isin([d["name"] for d in draft_dns]) & dni.warehouse.isin(wh_list))
            .run(as_dict=True)
        ):
            raw_draft_out.append(row)
    draft_pr_ret = _get_list("Purchase Receipt", ["name"], {"company": company, "docstatus": 0, "is_return": 1})
    if draft_pr_ret:
        pri = frappe.qb.DocType("Purchase Receipt Item")
        for row in (
            frappe.qb.from_(pri)
            .select(pri.parent, pri.item_code, pri.warehouse, pri.stock_qty)
            .where(pri.parent.isin([d["name"] for d in draft_pr_ret]) & pri.warehouse.isin(wh_list))
            .run(as_dict=True)
        ):
            raw_draft_out.append(row)
    draft_ses = _get_list(
        "Stock Entry",
        ["name", "purpose"],
        {"company": company, "docstatus": 0, "purpose": ["in", ["Material Issue", "Material Transfer"]]},
    )
    if draft_ses:
        sed = frappe.qb.DocType("Stock Entry Detail")
        for row in (
            frappe.qb.from_(sed)
            .select(sed.parent, sed.item_code, sed.s_warehouse.as_("warehouse"), sed.transfer_qty.as_("stock_qty"))
            .where(sed.parent.isin([d["name"] for d in draft_ses]) & sed.s_warehouse.isin(wh_list))
            .run(as_dict=True)
        ):
            raw_draft_out.append(row)

    # Draft inbound Purchase Receipts (non-return) for V22-REQ-04 PO in-transit deduction
    raw_draft_in = []
    draft_prs = _get_list("Purchase Receipt", ["name"], {"company": company, "docstatus": 0, "is_return": 0})
    if draft_prs:
        pri = frappe.qb.DocType("Purchase Receipt Item")
        for row in (
            frappe.qb.from_(pri)
            .select(
                pri.parent, pri.item_code, pri.warehouse, pri.stock_qty,
                pri.purchase_order, pri.purchase_order_item,
            )
            .where(pri.parent.isin([d["name"] for d in draft_prs]) & pri.warehouse.isin(wh_list))
            .run(as_dict=True)
        ):
            raw_draft_in.append(row)

    # Item Reorder safety thresholds (normalized with explicit item_code = parent)
    ir = frappe.qb.DocType("Item Reorder")
    raw_item_reorders = []
    for row in (
        frappe.qb.from_(ir)
        .select(ir.parent, ir.warehouse, ir.warehouse_reorder_level, ir.warehouse_reorder_qty)
        .where(ir.warehouse.isin(wh_list) & (ir.warehouse_reorder_level > 0))
        .run(as_dict=True)
    ):
        row["item_code"] = row.get("item_code") or row.get("parent")
        raw_item_reorders.append(row)

    # Window SLEs (strictly bounded by company, authorized warehouses, and rolling date window)
    window_start = today_date - datetime.timedelta(days=slow_days - 1)
    raw_window_sles = []
    if can_read_sle:
        # Only sales movements need voucher-level drilldown. Aggregate all other
        # stock changes in SQL for the opening balance, with native SLE permissions.
        window_filters = {
            "company": company, "is_cancelled": 0, "warehouse": ["in", wh_list],
            "posting_date": ["between", [str(window_start), str(today_date)]],
        }
        sales_types = ["Sales Invoice", "Delivery Note"]
        raw_window_sles = _get_list("Stock Ledger Entry", [
            "name", "item_code", "warehouse", "posting_date", "voucher_type", "voucher_no", "actual_qty",
        ], {**window_filters, "voucher_type": ["in", sales_types]})
        raw_window_sles.extend(_get_list("Stock Ledger Entry", [
            "warehouse", "item_code", {"SUM": "stock_value_difference", "as": "stock_value_difference"},
        ], {**window_filters, "voucher_type": ["not in", sales_types]},
            group_by="warehouse, item_code", order_by="warehouse, item_code"))

    # RBAC P0 #3: Resolve current user's authorized Item set via _get_list("Item", ...),
    # then strictly intersect Bin and ALL inventory datasets with (allowed_items, wh_set).
    candidate_item_codes = sorted({
        *(b["item_code"] for b in raw_bins if b.get("item_code")),
        *(l["item_code"] for l in raw_open_so_lines if l.get("item_code")),
        *(p["item_code"] for p in raw_open_po_lines if p.get("item_code")),
        *(r["item_code"] for r in raw_item_reorders if r.get("item_code")),
        *(r["item_code"] for r in raw_reservations if r.get("item_code")),
        *(d["item_code"] for d in raw_draft_out if d.get("item_code")),
        *(d["item_code"] for d in raw_draft_in if d.get("item_code")),
        *(s["item_code"] for s in raw_window_sles if s.get("item_code")),
    })
    items_by_code = {}
    if candidate_item_codes:
        item_fields = [
            "name", "item_name", "custom_impa_code", "stock_uom",
            "custom_tax_inclusive_rate", "custom_tax_price_set", "custom_trade_reference_cost",
        ]
        for row in _get_list("Item", item_fields, {"name": ["in", candidate_item_codes]}):
            items_by_code[row["name"]] = row

    allowed_items = set(items_by_code)

    bins = [b for b in raw_bins if b.get("warehouse") in wh_set and b.get("item_code") in allowed_items]
    reservations = [r for r in raw_reservations if r.get("warehouse") in wh_set and r.get("item_code") in allowed_items]
    open_so_lines = [l for l in raw_open_so_lines if l.get("warehouse") in wh_set and l.get("item_code") in allowed_items]
    authorized_so_names = {l["sales_order"] for l in open_so_lines if l.get("sales_order")}
    open_orders = [o for o in raw_open_orders if o["name"] in authorized_so_names]
    open_po_lines = [p for p in raw_open_po_lines if p.get("warehouse") in wh_set and p.get("item_code") in allowed_items]
    draft_out = [d for d in raw_draft_out if d.get("warehouse") in wh_set and d.get("item_code") in allowed_items]
    draft_in = [d for d in raw_draft_in if d.get("warehouse") in wh_set and d.get("item_code") in allowed_items]
    item_reorders = [r for r in raw_item_reorders if r.get("warehouse") in wh_set and r.get("item_code") in allowed_items]
    filtered_window_sles = [s for s in raw_window_sles if s.get("warehouse") in wh_set and s.get("item_code") in allowed_items]

    # Classify window SLEs with strict RBAC (never query/leak Sales Invoice without permission)
    # and strict sales-only COGS (never count Stock Entry Material Issue/Transfer as sales COGS).
    dn_map = {}
    sinv_map = {}
    window_dn_names = sorted({
        r["voucher_no"] for r in filtered_window_sles
        if r.get("voucher_type") == "Delivery Note" and r.get("voucher_no")
    })
    window_sinv_names = sorted({
        r["voucher_no"] for r in filtered_window_sles
        if r.get("voucher_type") == "Sales Invoice" and r.get("voucher_no")
    })
    if can_read_dn and window_dn_names:
        dn_map = {
            d["name"]: d
            for d in _complete_trade_list(
                "Delivery Note",
                ["name", "is_return"],
                {"company": company, "docstatus": 1, "name": ["in", window_dn_names]},
            )
        }
    if can_read_sinv and window_sinv_names:
        sinv_map = {
            s["name"]: s
            for s in _complete_trade_list(
                "Sales Invoice",
                ["name", "update_stock", "is_return"],
                {"company": company, "docstatus": 1, "name": ["in", window_sinv_names]},
            )
        }

    cost_ids = [
        row["name"] for row in filtered_window_sles if row.get("name") and (
            (row.get("voucher_type") == "Delivery Note" and row.get("voucher_no") in dn_map)
            or (row.get("voucher_type") == "Sales Invoice" and row.get("voucher_no") in sinv_map)
        )
    ]
    allowed_costs = {
        row["name"]: row["stock_value_difference"]
        for row in _get_list("Stock Ledger Entry", ["name", "stock_value_difference"],
                             {**window_filters, "name": ["in", cost_ids]})
        if row.get("stock_value_difference") is not None
    } if cost_ids else {}
    window_sles = []
    for row in filtered_window_sles:
        entry = dict(row)
        vtype = entry.get("voucher_type")
        vno = entry.get("voucher_no")
        qty = number(entry.get("actual_qty"))
        entry["is_sales_cogs"] = False
        entry["restricted_sales_source"] = False

        if vtype in ("Delivery Note", "Sales Invoice"):
            parent = (dn_map if vtype == "Delivery Note" else sinv_map).get(vno)
            if parent is not None and entry.get("name") in allowed_costs:
                entry["stock_value_difference"] = allowed_costs[entry["name"]]
                is_return = bool(parent.get("is_return"))
                updates_stock = vtype == "Delivery Note" or bool(parent.get("update_stock"))
                entry["is_sales_cogs"] = updates_stock and (
                    (qty < ZERO and not is_return) or (qty > ZERO and is_return)
                )
            else:
                entry["voucher_type"] = "Restricted"
                entry["voucher_no"] = ""
                entry["restricted_sales_source"] = True
                entry.pop("stock_value_difference", None)
        window_sles.append(entry)

    # The visible window already contains every recent sale needed for classification.
    # Historical lookups return at most one date per warehouse/SKU and source type.
    sle_activity = defaultdict(dict)
    positive_items = sorted({b["item_code"] for b in bins if number(b.get("actual_qty")) > ZERO})
    if can_read_sle and positive_items:
        filters = {
            "company": company, "is_cancelled": 0, "warehouse": ["in", wh_list],
            "item_code": ["in", positive_items],
        }
        for row in _get_list("Stock Ledger Entry", [
            "warehouse", "item_code", {"MIN": "posting_date", "as": "first_in_date"},
        ], {**filters, "actual_qty": [">", 0], "posting_date": ["<=", str(today_date)]},
                group_by="warehouse, item_code", order_by="warehouse, item_code"):
            sle_activity[row["warehouse"], row["item_code"]]["first_in_date"] = _parse_date(row.get("first_in_date"))

        for entry in window_sles:
            if number(entry.get("actual_qty")) >= ZERO:
                continue
            info = sle_activity[entry["warehouse"], entry["item_code"]]
            if entry.get("restricted_sales_source"):
                info["restricted_sales_source"] = True
            elif entry["is_sales_cogs"]:
                day = _parse_date(entry.get("posting_date"))
                if day and day > (info.get("last_sales_out_date") or datetime.date.min):
                    info["last_sales_out_date"] = day

        for source, allowed in (("Delivery Note", can_read_dn), ("Sales Invoice", can_read_sinv)):
            if not allowed:
                continue
            parent_filters = {"company": company, "docstatus": 1, "is_return": 0}
            if source == "Sales Invoice":
                parent_filters["update_stock"] = 1
            parents = frappe.qb.get_query(
                source, fields=["name"], filters=parent_filters, ignore_permissions=False,
            )
            sle = frappe.qb.DocType("Stock Ledger Entry")
            grouped = frappe.qb.get_query(
                "Stock Ledger Entry", fields=[
                    "warehouse", "item_code", {"MAX": "posting_date", "as": "last_sales_out_date"},
                ], filters={**filters, "actual_qty": ["<", 0], "voucher_type": source,
                            "posting_date": ["<", str(window_start)]},
                group_by="warehouse, item_code", ignore_permissions=False,
            ).where(sle.voucher_no.isin(parents))
            for row in grouped.run(as_dict=True):
                day = _parse_date(row.get("last_sales_out_date"))
                info = sle_activity[row["warehouse"], row["item_code"]]
                if day and day > (info.get("last_sales_out_date") or datetime.date.min):
                    info["last_sales_out_date"] = day

    return {
        "warehouse_names": wh_names,
        "bins": bins,
        "items_by_code": items_by_code,
        "reservations": reservations,
        "draft_out": draft_out,
        "draft_in": draft_in,
        "open_orders": open_orders,
        "open_so_lines": open_so_lines,
        "open_po_lines": open_po_lines,
        "item_reorders": item_reorders,
        "sle_activity": sle_activity,
        "window_sles": window_sles,
        "allow_sales_invoice": can_read_sinv,
        "allow_delivery_note": can_read_dn,
        "sle_permission_denied": not can_read_sle,
    }


def _load_finance_data(company, month_start, month_end, today_date, *, month_invoices=None):
    ar_fields = [
        "name", "customer", "customer_name", "posting_date", "due_date",
        "currency", "party_account_currency", "conversion_rate",
        "grand_total", "base_grand_total", "outstanding_amount", "is_return", "status",
    ]
    open_sales_invoices = _complete_trade_list(
        "Sales Invoice",
        ar_fields,
        {"company": company, "docstatus": 1, "outstanding_amount": ["!=", 0]},
        order_by="due_date asc, name asc",
    )

    ap_fields = [
        "name", "supplier", "supplier_name", "posting_date", "due_date",
        "currency", "party_account_currency", "conversion_rate",
        "grand_total", "base_grand_total", "outstanding_amount", "is_return", "status",
    ]
    open_purchase_invoices = _complete_trade_list(
        "Purchase Invoice",
        ap_fields,
        {"company": company, "docstatus": 1, "outstanding_amount": ["!=", 0]},
        order_by="due_date asc, name asc",
    )

    pe_fields = [
        "name", "posting_date", "payment_type", "party_type", "party", "party_name",
        "mode_of_payment", "paid_amount", "base_paid_amount", "received_amount",
        "base_received_amount", "reference_no",
    ]
    month_payments = _get_list(
        "Payment Entry",
        pe_fields,
        {
            "company": company,
            "docstatus": 1,
            "payment_type": ["in", ["Receive", "Pay"]],
            "posting_date": ["between", [str(month_start), str(month_end)]],
        },
        order_by="posting_date desc, name desc",
    )
    if month_start <= today_date <= month_end:
        today_payments = [p for p in month_payments if _parse_date(p.get("posting_date")) == today_date]
    else:
        today_payments = _get_list(
            "Payment Entry",
            pe_fields,
            {
                "company": company,
                "docstatus": 1,
                "payment_type": ["in", ["Receive", "Pay"]],
                "posting_date": str(today_date),
            },
            order_by="name desc",
        )

    pe_names = list(dict.fromkeys([p["name"] for p in month_payments] + [p["name"] for p in today_payments]))
    payment_refs = []
    if pe_names:
        per = frappe.qb.DocType("Payment Entry Reference")
        payment_refs = (
            frappe.qb.from_(per)
            .select(per.parent, per.reference_doctype, per.reference_name, per.allocated_amount, per.exchange_rate)
            .where(per.parent.isin(pe_names))
            .run(as_dict=True)
        )

    if month_invoices is None:
        month_invoices = _complete_trade_list(
            "Sales Invoice",
            [
                "name", "posting_date", "customer", "customer_name",
                "currency", "party_account_currency", "conversion_rate",
                "grand_total", "base_net_total", "base_grand_total", "outstanding_amount", "is_return",
            ],
            {"company": company, "docstatus": 1, "posting_date": ["between", [str(month_start), str(month_end)]]},
            order_by="posting_date desc, name desc",
        )

    # A payment may refer to an otherwise hidden mixed-warehouse invoice.
    # Check its identifier even when the invoice is already settled or from another month.
    visible_refs = {
        "Sales Invoice": {r["name"] for r in (*month_invoices, *open_sales_invoices)},
        "Purchase Invoice": {r["name"] for r in open_purchase_invoices},
    }
    for dt, allowed in visible_refs.items():
        missing = {r["reference_name"] for r in payment_refs
                   if r.get("reference_doctype") == dt and r.get("reference_name")} - allowed
        if missing:
            allowed.update(r["name"] for r in _complete_trade_list(
                dt, ["name"], {"company": company, "docstatus": 1, "name": ["in", sorted(missing)]}
            ))
    payment_refs = [r for r in payment_refs if r.get("reference_doctype") not in visible_refs
                    or r.get("reference_name") in visible_refs[r["reference_doctype"]]]

    return {
        "open_sales_invoices": open_sales_invoices,
        "open_purchase_invoices": open_purchase_invoices,
        "month_payments": month_payments,
        "today_payments": today_payments,
        "payment_refs": payment_refs,
        "month_invoices": month_invoices,
    }


def _now_and_today():
    if frappe is not None:
        try:
            from frappe.utils import getdate, now_datetime
            now_dt = now_datetime()
            return getdate(), now_dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
    now_dt = datetime.datetime.now()
    return now_dt.date(), now_dt.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# Whitelisted API endpoints
# ---------------------------------------------------------------------------

@whitelist()
def get_executive_dashboard(company=None, month=None, slow_days=90):
    """Return all accessible executive dashboard sections and 15 KPI metrics."""
    _require_system_user()
    today_date, as_of = _now_and_today()
    try:
        month_str, month_start, month_end = _month_bounds(month, today=today_date)
        slow_days_int = _validate_slow_days(slow_days)
    except ValueError as exc:
        _throw(str(exc), status_code=422, error_code="INVALID_PARAMETER")

    access = resolve_dashboard_access(check_permissions=True)
    if access["enabled"] or company is not None or _has_read_permission("Company"):
        selected_company, companies, currency = _resolve_company_scope(company)
    else:
        selected_company, companies, currency = None, [], "CNY"

    sections = {
        "sales": {"accessible": False, "metrics": {}},
        "inventory": {"accessible": False, "metrics": {}},
        "finance": {"accessible": False, "metrics": {}},
    }

    sales_data = None
    if access["sections"]["sales"]:
        sales_data = _load_sales_data(selected_company, month_start, month_end, today_date)
        m_today, _ = compute_today_sales(
            sales_data["today_invoices"],
            sales_data["today_orders"],
            currency=currency,
            today=str(today_date),
            user_names=sales_data["user_names"],
            sales_team_rows=sales_data["sales_team_rows"],
        )
        m_month, _ = compute_month_sales(
            sales_data["month_invoices"],
            prev_month_invoices=sales_data.get("prev_month_invoices"),
            currency=currency,
            month=month_str,
            user_names=sales_data["user_names"],
            sales_team_rows=sales_data["sales_team_rows"],
        )
        m_gp, _ = compute_actual_gross_profit(
            sales_data["month_invoices"],
            sales_data["invoice_items"],
            dn_item_rates=sales_data["dn_item_rates"],
            sle_rates=sales_data["sle_rates"],
            currency=currency,
            month=month_str,
        )
        m_cust, _ = compute_customer_sales_ranking(
            sales_data["month_invoices"],
            currency=currency,
            month=month_str,
        )
        m_sp, _ = compute_salesperson_performance(
            sales_data["month_invoices"],
            sales_data["month_orders"],
            sales_team_rows=sales_data["sales_team_rows"],
            user_names=sales_data["user_names"],
            currency=currency,
            month=month_str,
        )
        sections["sales"] = {
            "accessible": True,
            "metrics": {
                "today_sales": m_today,
                "month_sales": m_month,
                "actual_gross_profit": m_gp,
                "customer_sales_ranking": m_cust,
                "salesperson_performance": m_sp,
            },
        }

    if access["sections"]["inventory"]:
        inv_data = _load_inventory_data(selected_company, today_date, slow_days_int)
        m_val, _ = compute_inventory_total_value(
            inv_data["bins"],
            inv_data["items_by_code"],
            inv_data["warehouse_names"],
            currency=currency,
        )
        m_short, _ = compute_shortage_items(
            inv_data["bins"],
            inv_data["reservations"],
            inv_data["draft_out"],
            inv_data["open_so_lines"],
            open_po_lines=inv_data["open_po_lines"],
            draft_in=inv_data.get("draft_in", ()),
            item_reorders=inv_data["item_reorders"],
            items_by_code=inv_data["items_by_code"],
            warehouse_names=inv_data["warehouse_names"],
            currency=currency,
        )
        m_slow, _ = compute_slow_moving_items(
            inv_data["bins"],
            inv_data["sle_activity"],
            inv_data["items_by_code"],
            inv_data["warehouse_names"],
            today=today_date,
            slow_days=slow_days_int,
            currency=currency,
        )
        m_turn, _ = compute_inventory_turnover_days(
            inv_data["bins"],
            inv_data["window_sles"],
            slow_days=slow_days_int,
            items_by_code=inv_data["items_by_code"],
            warehouse_names=inv_data["warehouse_names"],
            currency=currency,
            allow_sales_invoice=inv_data.get("allow_sales_invoice", True),
            allow_delivery_note=inv_data.get("allow_delivery_note", True),
            sle_permission_denied=inv_data.get("sle_permission_denied", False),
        )
        m_pend, _ = compute_pending_delivery_orders(
            inv_data["open_orders"],
            inv_data["open_so_lines"],
            inv_data["reservations"],
            inv_data["draft_out"],
            today=today_date,
            currency=currency,
        )
        sections["inventory"] = {
            "accessible": True,
            "inventory_value": m_val,
            "metrics": {
                "inventory_total_value": m_val,
                "shortage_items": m_short,
                "slow_moving_items": m_slow,
                "inventory_turnover_days": m_turn,
                "pending_delivery_orders": m_pend,
            },
        }

    if access["sections"]["finance"]:
        fin_data = _load_finance_data(
            selected_company,
            month_start,
            month_end,
            today_date,
            month_invoices=sales_data["month_invoices"] if sales_data is not None else None,
        )
        m_ar, _ = compute_accounts_receivable(fin_data["open_sales_invoices"], currency=currency)
        m_ap, _ = compute_accounts_payable(fin_data["open_purchase_invoices"], currency=currency)
        m_od, _ = compute_overdue_receivables(
            fin_data["open_sales_invoices"],
            fin_data["open_purchase_invoices"],
            today=today_date,
            currency=currency,
        )
        m_pay, _ = compute_today_payments(
            fin_data["today_payments"],
            payment_refs=fin_data["payment_refs"],
            today=str(today_date),
            currency=currency,
        )
        m_col, _ = compute_month_collection_rate(
            fin_data["month_payments"],
            fin_data["month_invoices"],
            payment_refs=fin_data["payment_refs"],
            month=month_str,
            currency=currency,
        )
        sections["finance"] = {
            "accessible": True,
            "metrics": {
                "accounts_receivable": m_ar,
                "accounts_payable": m_ap,
                "overdue_receivables": m_od,
                "today_payments": m_pay,
                "month_collection_rate": m_col,
            },
        }

    return {
        "company": selected_company,
        "companies": companies,
        "currency": currency,
        "month": month_str,
        "today": str(today_date),
        "slow_days": slow_days_int,
        "as_of": as_of,
        "scope": access["scope"],
        "access": access,
        "sections": sections,
        "domains": sections,
    }


@whitelist()
def get_dashboard_drilldown(metric_key, company=None, month=None, slow_days=90,
                            filter_party=None, subtab=None, page=1, page_size=50,
                            secondary_page=1, secondary_page_size=50):
    """Return paginated drilldown rows (including paginated secondary_table) for one whitelisted KPI."""
    _require_system_user()
    if not isinstance(metric_key, str) or metric_key not in METRIC_SECTIONS:
        _throw("不支持的经营指标标识。", status_code=422, error_code="INVALID_METRIC_KEY")

    section = METRIC_SECTIONS[metric_key]
    access = resolve_dashboard_access(check_permissions=True)
    if not access["sections"].get(section):
        _throw("当前岗位无权查看该经营指标明细。", status_code=403, error_code="DASHBOARD_SECTION_FORBIDDEN", permission=True)

    today_date, as_of = _now_and_today()
    try:
        month_str, month_start, month_end = _month_bounds(month, today=today_date)
        slow_days_int = _validate_slow_days(slow_days)
        page_int, page_size_int = _validate_pagination(page, page_size)
        sec_page_int, sec_page_size_int = _validate_pagination(secondary_page, secondary_page_size)
    except ValueError as exc:
        _throw(str(exc), status_code=422, error_code="INVALID_PARAMETER")

    selected_company, _, currency = _resolve_company_scope(company)

    if section == "sales":
        sales_data = _load_sales_data(selected_company, month_start, month_end, today_date)
        if metric_key == "today_sales":
            _, drill = compute_today_sales(
                sales_data["today_invoices"],
                sales_data["today_orders"],
                currency=currency,
                today=str(today_date),
                user_names=sales_data["user_names"],
                sales_team_rows=sales_data["sales_team_rows"],
            )
        elif metric_key == "month_sales":
            _, drill = compute_month_sales(
                sales_data["month_invoices"],
                prev_month_invoices=sales_data.get("prev_month_invoices"),
                currency=currency,
                month=month_str,
                user_names=sales_data["user_names"],
                sales_team_rows=sales_data["sales_team_rows"],
                filter_party=filter_party,
                subtab=subtab,
            )
        elif metric_key == "actual_gross_profit":
            _, drill = compute_actual_gross_profit(
                sales_data["month_invoices"],
                sales_data["invoice_items"],
                dn_item_rates=sales_data["dn_item_rates"],
                sle_rates=sales_data["sle_rates"],
                currency=currency,
                month=month_str,
            )
        elif metric_key == "customer_sales_ranking":
            _, drill = compute_customer_sales_ranking(
                sales_data["month_invoices"],
                currency=currency,
                month=month_str,
                filter_party=filter_party,
            )
        else:
            _, drill = compute_salesperson_performance(
                sales_data["month_invoices"],
                sales_data["month_orders"],
                sales_team_rows=sales_data["sales_team_rows"],
                user_names=sales_data["user_names"],
                currency=currency,
                month=month_str,
                filter_party=filter_party,
            )
    elif section == "inventory":
        inv_data = _load_inventory_data(selected_company, today_date, slow_days_int)
        if metric_key == "inventory_total_value":
            _, drill = compute_inventory_total_value(
                inv_data["bins"],
                inv_data["items_by_code"],
                inv_data["warehouse_names"],
                currency=currency,
            )
        elif metric_key == "shortage_items":
            _, drill = compute_shortage_items(
                inv_data["bins"],
                inv_data["reservations"],
                inv_data["draft_out"],
                inv_data["open_so_lines"],
                open_po_lines=inv_data["open_po_lines"],
                draft_in=inv_data.get("draft_in", ()),
                item_reorders=inv_data["item_reorders"],
                items_by_code=inv_data["items_by_code"],
                warehouse_names=inv_data["warehouse_names"],
                subtab=subtab,
                currency=currency,
            )
        elif metric_key == "slow_moving_items":
            _, drill = compute_slow_moving_items(
                inv_data["bins"],
                inv_data["sle_activity"],
                inv_data["items_by_code"],
                inv_data["warehouse_names"],
                today=today_date,
                slow_days=slow_days_int,
                currency=currency,
                subtab=subtab,
            )
        elif metric_key == "inventory_turnover_days":
            _, drill = compute_inventory_turnover_days(
                inv_data["bins"],
                inv_data["window_sles"],
                slow_days=slow_days_int,
                items_by_code=inv_data["items_by_code"],
                warehouse_names=inv_data["warehouse_names"],
                currency=currency,
                allow_sales_invoice=inv_data.get("allow_sales_invoice", True),
                allow_delivery_note=inv_data.get("allow_delivery_note", True),
                sle_permission_denied=inv_data.get("sle_permission_denied", False),
            )
        else:
            _, drill = compute_pending_delivery_orders(
                inv_data["open_orders"],
                inv_data["open_so_lines"],
                inv_data["reservations"],
                inv_data["draft_out"],
                today=today_date,
                currency=currency,
            )
    else:
        fin_data = _load_finance_data(selected_company, month_start, month_end, today_date)
        if metric_key == "accounts_receivable":
            _, drill = compute_accounts_receivable(
                fin_data["open_sales_invoices"], currency=currency, filter_party=filter_party
            )
        elif metric_key == "accounts_payable":
            _, drill = compute_accounts_payable(
                fin_data["open_purchase_invoices"], currency=currency, filter_party=filter_party
            )
        elif metric_key == "overdue_receivables":
            _, drill = compute_overdue_receivables(
                fin_data["open_sales_invoices"],
                fin_data["open_purchase_invoices"],
                today=today_date,
                currency=currency,
                subtab=subtab,
            )
        elif metric_key == "today_payments":
            _, drill = compute_today_payments(
                fin_data["today_payments"],
                payment_refs=fin_data["payment_refs"],
                today=str(today_date),
                currency=currency,
                subtab=subtab,
            )
        else:
            _, drill = compute_month_collection_rate(
                fin_data["month_payments"],
                fin_data["month_invoices"],
                payment_refs=fin_data["payment_refs"],
                month=month_str,
                currency=currency,
            )

    all_rows = drill["rows"]
    total_rows = len(all_rows)
    start = (page_int - 1) * page_size_int
    paged_rows = all_rows[start : start + page_size_int]
    secondary_table = _paginate_secondary_table(
        drill["secondary_table"], page=sec_page_int, page_size=sec_page_size_int
    )

    return {
        "metric_key": metric_key,
        "company": selected_company,
        "currency": currency,
        "month": month_str,
        "today": str(today_date),
        "slow_days": slow_days_int,
        "as_of": as_of,
        "title": drill["title"],
        "subtitle": drill["subtitle"],
        "formula_note": drill["formula_note"],
        "summary_cards": drill["summary_cards"],
        "subtabs": drill["subtabs"],
        "active_subtab": drill["active_subtab"],
        "filter_party": filter_party or "",
        "columns": drill["columns"],
        "rows": paged_rows,
        "secondary_table": secondary_table,
        "total_rows": total_rows,
        "page": page_int,
        "page_size": page_size_int,
    }
