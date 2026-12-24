#!/usr/bin/env python3
"""通过本地 Phase 0 API 核对或初始化库存台账。"""

import argparse
import os
import sys
from pathlib import Path

from phase0_api import ERPNextAPI, validate_disposable_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/hardware_erp"))
from hardware_erp.inventory_control import COUNTING_UOMS, DEFAULT_WAREHOUSE_NAMES, SETTINGS, SYNTHETIC


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="应用配置，默认只读审计")
    parser.add_argument("--company", help="指定本地公司，默认优先业务公司")
    args = parser.parse_args()
    api = ERPNextAPI(validate_disposable_url(os.getenv("PHASE0_BASE_URL", "http://localhost:8080")))
    if not os.getenv("PHASE0_PASSWORD"):
        raise SystemExit("请在本地环境中设置 PHASE0_PASSWORD。")
    api.login(os.getenv("PHASE0_USERNAME", "Administrator"), os.environ["PHASE0_PASSWORD"])
    if args.apply:
        result = api.call("hardware_erp.inventory_control.ensure_all_baseline",
                          {"company": args.company} if args.company else {})
        args.company = result.get("company")
        print(f"已应用库存配置，默认仓库 {len(result['warehouses'])} 个。")
    companies = sorted(c["name"] for c in api.list_docs("Company", ["name"], [], limit=0))
    default = (api.get_doc("Global Defaults", "Global Defaults") or {}).get("default_company")
    company = args.company or next((c for c in [default, *companies] if c in companies and c not in SYNTHETIC), default)
    if not company or company not in companies:
        raise SystemExit("未找到授权公司，请用 --company 指定。")
    warehouses = api.list_docs("Warehouse", ["warehouse_name"], [
        ["company", "=", company], ["is_group", "=", 0], ["disabled", "=", 0]], limit=0)
    uoms = api.list_docs("UOM", ["name"], [["enabled", "=", 1]], limit=0)
    settings = api.get_doc("Stock Settings", "Stock Settings") or {}
    fields = api.list_docs("Custom Field", ["fieldname"], [["dt", "=", "Item"]], limit=0)
    checks = {
        "默认仓库": set(DEFAULT_WAREHOUSE_NAMES) - {r["warehouse_name"] for r in warehouses},
        "计数单位": set(COUNTING_UOMS) - {r["name"] for r in uoms},
        "商品字段": {"custom_impa_code", "custom_tax_rate", "custom_tax_inclusive_rate", "custom_tax_price_set"}
                    - {r["fieldname"] for r in fields},
        "锁仓设置": {key for key, value in SETTINGS.items() if settings.get(key) != value},
    }
    print("库存配置核对" if args.apply else "仅审计，未修改配置")
    for label, missing in checks.items():
        print(label, "待补齐 " + "、".join(sorted(missing)) if missing else "通过")
    if any(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
