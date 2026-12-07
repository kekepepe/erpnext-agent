"""Authenticated standalone statement converter."""

import frappe

from erpnext_zh.hooks import _asset
from hardware_erp.statement_invoice.profiles import ALLOWED_ROLES

no_cache = 1
sitemap = 0


def get_context(context):
    user = frappe.session.user
    language = str(getattr(frappe.local, "lang", None) or "zh")
    en = language.lower().startswith("en")
    if user == "Guest":
        frappe.local.flags.redirect_location = "/login?redirect-to=/statement-invoice"
        raise frappe.Redirect(401)
    if (frappe.db.get_value("User", user, "user_type") != "System User"
            or not ALLOWED_ROLES.intersection(frappe.get_roles())):
        frappe.throw("Your role cannot open this page." if en else "当前岗位无权打开此页面。", frappe.PermissionError)
    context.no_header = context.no_footer = 1
    context.html_lang = "en" if en else "zh-CN"
    context.title = "Statement Invoice Converter" if en else "对账单转表格"
    context.csrf_token = frappe.sessions.get_csrf_token()
    context.statement_js = _asset("statement_invoice/app.js")
    context.statement_css = _asset("statement_invoice/style.css")
