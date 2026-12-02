#!/usr/bin/env python3
"""Native disposable fixture driver; run inside the Batch 1 backend container."""

import json
import os
from pathlib import Path
import sys

import frappe


COMPANY = "Phase Zero Hardware Trading Demo"
MAIN = "P0 Main Warehouse - PZH"
SECONDARY = "P0 Secondary Warehouse - PZH"
PURPOSE = "Material Transfer"
MARKER = "Batch 7 isolated realtime probe"


def execute(action, value):
    if action == "cancel":
        doc = frappe.get_doc("Stock Entry", value)
        if (doc.company, doc.purpose, doc.remarks) != (COMPANY, PURPOSE, MARKER):
            raise ValueError("Cancellation is limited to this synthetic fixture")
        doc.cancel()
        frappe.db.commit()
        return {"cancelled": doc.docstatus == 2}
    if action not in {"commit", "rollback", "savepoint"} or value != "P0-AC-GOGGLES":
        raise ValueError("Expected a Batch 7 synthetic fixture")
    if action == "savepoint":
        frappe.db.savepoint("batch_7_probe")
    doc = frappe.get_doc({
        "doctype": "Stock Entry", "stock_entry_type": PURPOSE, "purpose": PURPOSE, "company": COMPANY,
        "remarks": MARKER, "items": [{"item_code": value, "qty": 1, "s_warehouse": MAIN, "t_warehouse": SECONDARY}],
    })
    doc.insert()
    doc.submit()
    if action == "rollback":
        frappe.db.rollback()
        return {"rolled_back": True}
    if action == "savepoint":
        frappe.db.rollback(save_point="batch_7_probe")
        frappe.db.commit()
        return {"rolled_back": True}
    frappe.db.commit()
    return {"voucher": doc.name}


if __name__ == "__main__":
    if (os.environ.get("ERP_EXPANSION_REALTIME") != "1"
            or os.environ.get("ERP_EXPANSION_REPORTS_COMPANY") != COMPANY
            or not Path("sites/frontend/site_config.json").is_file()):
        raise RuntimeError("Run inside the Batch 1 bench")
    os.chdir("sites")
    frappe.init(site="frontend", sites_path=".")
    try:
        frappe.connect()
        frappe.set_user("Administrator")
        print(json.dumps(execute(*sys.argv[1:])))
    finally:
        frappe.destroy()
