#!/usr/bin/env python3
"""本机企业岗位审计与初始化。初始口令仅供本机或内网演练，公网部署前须强制首次改密及强密码策略。"""

import argparse
import json
import os
import sys
from pathlib import Path

from phase0_api import ERPNextAPI, validate_disposable_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staff-file", type=Path, help="本机人员清单，省略时仅处理岗位配置")
    parser.add_argument("--company", help="目标业务公司，默认取清单中的公司")
    parser.add_argument("--apply", action="store_true", help="写入配置并为新增人员设置初始密码，默认只读")
    args = parser.parse_args()
    if not args.company and not args.staff_file:
        parser.error("请指定 --company 或 --staff-file")
    if not os.environ.get("PHASE0_PASSWORD"):
        parser.error("请设置 PHASE0_PASSWORD")
    try:
        manifest = json.loads(args.staff_file.read_text(encoding="utf-8")) if args.staff_file else None
        company = args.company or manifest["company"]
        api = ERPNextAPI(validate_disposable_url(os.environ.get("PHASE0_BASE_URL", "http://localhost:8080")))
        api.login(os.environ.get("PHASE0_USERNAME", "Administrator"), os.environ["PHASE0_PASSWORD"])
        report = api.call("hardware_erp.enterprise_roles.apply_enterprise_configuration", {
            "config": dict(company=company, staff_manifest=manifest, apply=args.apply),
        })
        counts = {key: int(report[key]) for key in ("roles", "pages", "workflows", "users")}
        changes = {key: int(report["changes"][key]) for key in (*counts, "username_login", "permissions")}
        print(json.dumps(dict(applied=bool(report["applied"]), **counts, changes=changes)))
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        # Frappe error bodies may contain private request fields. Never echo them.
        print(f"配置核对失败（{type(error).__name__}），请检查本机服务、管理员权限与清单。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
