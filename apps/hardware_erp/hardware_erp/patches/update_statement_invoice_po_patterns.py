"""Refresh the shipped PO patterns while preserving administrator edits."""

import json

from hardware_erp.statement_invoice.profiles import DEFAULT

LEGACY_PATTERN = r"\b[a-z]{3,4}-\d{7}(?:-\d+)?\b"


def execute():
    import frappe

    profile_id = DEFAULT["profileId"]
    rows = frappe.db.sql(
        "SELECT config_json FROM hardware_erp_stmt_profile WHERE profile_id=%s FOR UPDATE",
        (profile_id,),
    )
    if not rows:
        return
    config = json.loads(rows[0][0])
    keys = ("poPattern", "statementPoTokenPattern")
    if all(config.get(key) == LEGACY_PATTERN for key in keys):
        config.update({key: DEFAULT[key] for key in keys})
        frappe.db.sql(
            "UPDATE hardware_erp_stmt_profile SET config_json=%s WHERE profile_id=%s",
            (json.dumps(config, ensure_ascii=False), profile_id),
        )
