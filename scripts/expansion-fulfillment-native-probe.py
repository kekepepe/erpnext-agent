#!/usr/bin/env python3
"""Inject a read failure through the Batch 13 command on the isolated site."""

import json
import os
from pathlib import Path
import sys

import frappe

from hardware_erp.commerce.fulfillment import fulfill_command
from hardware_erp.commerce.fulfillment_native import authorize
from hardware_erp.commerce.model import CommerceError, ID_PATTERN
from hardware_erp.commerce.native import fixture, resolve_access, site_store


def execute(order_id, version, key):
    config = fixture()
    if config["company_id"] != "Phase Zero Hardware Trading Demo" or not ID_PATTERN.fullmatch(order_id):
        raise ValueError("Probe requires the isolated synthetic company")
    frappe.set_user("Administrator")
    access = resolve_access(frappe.session.user, config)
    store = site_store()
    order = store.order(access, order_id)
    if not order["external_order_no"].startswith("B13-"):
        raise ValueError("Probe requires this batch's order fixture")

    def unavailable(*_):
        raise CommerceError(503, "NATIVE_FULFILLMENT_UNAVAILABLE", "synthetic source error")

    def check(source, link, snapshot):
        authorize(source, link, snapshot, access)

    try:
        fulfill_command(store, access, order_id, "refresh", {"expected_version": version}, key, unavailable, check)
    except CommerceError as error:
        assert (error.status, error.code) == (503, "NATIVE_FULFILLMENT_UNAVAILABLE")
        return {"status": error.status, "code": error.code}
    raise AssertionError("Read probe did not fail")


if __name__ == "__main__":
    if os.environ.get("ERP_EXPANSION_COMMERCE") != "1" or not Path("sites/frontend/site_config.json").is_file():
        raise RuntimeError("Run inside the Batch 1 isolated backend")
    os.chdir("sites")
    frappe.init(site="frontend", sites_path=".")
    try:
        frappe.connect()
        print(json.dumps(execute(sys.argv[1], int(sys.argv[2]), sys.argv[3])))
    finally:
        frappe.destroy()
