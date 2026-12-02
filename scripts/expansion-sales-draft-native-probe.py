#!/usr/bin/env python3
"""Interrupt the isolated bridge after native commit and before channel linkage."""

import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import frappe

from hardware_erp.commerce import sales_draft_native as adapter
from hardware_erp.commerce.model import ID_PATTERN
from hardware_erp.commerce.native import fixture, resolve_access, site_store


class LostResponse(RuntimeError):
    pass


def execute(order_id, version):
    config = fixture()
    if config["company_id"] != "Phase Zero Hardware Trading Demo" or not ID_PATTERN.fullmatch(order_id):
        raise ValueError("Probe accepts only the isolated synthetic company and order")
    actor = "p0.approver@example.invalid"
    frappe.set_user(actor)
    store = site_store()
    access = resolve_access(actor, config)
    order = store.order(access, order_id)
    if not order["external_order_no"].startswith("B12-LOSS-"):
        raise ValueError("Probe accepts only a Batch 12 response-loss fixture")
    original = adapter.load_or_create
    committed = []

    def lose_response(*args, linked, **kwargs):
        assert not linked
        committed.append(original(*args, linked=linked, **kwargs))
        raise LostResponse()

    try:
        with patch.object(adapter, "load_or_create", lose_response):
            adapter.bridge(store, access, order_id, {"expected_version": version}, "batch-12-probe")
    except LostResponse:
        pass
    assert len(committed) == 1
    with store._transaction() as db:
        assert db.execute("SELECT 1 FROM sales_draft_link WHERE order_id = ?", (order_id,)).fetchone() is None
    return {"native_name": committed[0], "extension_link_written": False}


if __name__ == "__main__":
    if (os.environ.get("ERP_EXPANSION_COMMERCE") != "1"
            or not Path("sites/frontend/site_config.json").is_file()):
        raise RuntimeError("Run inside the Batch 1 isolated backend")
    os.chdir("sites")
    frappe.init(site="frontend", sites_path=".")
    try:
        frappe.connect()
        print(json.dumps(execute(sys.argv[1], int(sys.argv[2]))))
    finally:
        frappe.destroy()
