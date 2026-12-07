#!/usr/bin/env python3
"""Validate unified UI language switching, dynamic <html lang>, and pure zh/en outputs on ERPNext."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from phase0_api import ERPNextAPI, validate_disposable_url

ROOT = Path(__file__).resolve().parents[1]
HAS_ASCII_ENGLISH = re.compile(r"[A-Za-z]")
HAS_CHINESE = re.compile(r"[\u4e00-\u9fff]")


def api_request(api: ERPNextAPI, method: str, path: str, body=None, ui_lang: str | None = None):
    data = None
    headers = {"Accept": "application/json"}
    if api.csrf_token:
        headers["X-Frappe-CSRF-Token"] = api.csrf_token
    if ui_lang:
        headers["X-UI-Lang"] = ui_lang
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{api.base_url}{path}", data=data, headers=headers, method=method)
    try:
        with api.opener.open(req, timeout=30) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {"raw": raw}
        return err.code, parsed


def main():
    base = validate_disposable_url(os.environ.get("PHASE0_BASE_URL", "http://localhost:8080"))
    role_password = os.environ.get("PHASE0_ROLE_PASSWORD", "p0-local-only")
    access = json.loads((ROOT / "phase0/release-access.json").read_text())

    # 1. Guest rejected on set_language
    guest = ERPNextAPI(base)
    try:
        guest.call("erpnext_zh.workbench.set_language", {"lang": "en"})
    except RuntimeError as exc:
        assert "HTTP 403" in str(exc), exc
    else:
        raise AssertionError("Guest unexpectedly allowed to call set_language")
    print("PASS 1: guest rejected on set_language")

    stock_mgr = ERPNextAPI(base)
    stock_mgr.login(access["users"]["stock_manager"]["email"], role_password)

    try:
        # 2. Default zh mode: <html lang="zh-CN">, pure Chinese catalog & lock reasons
        stock_mgr.call("erpnext_zh.workbench.set_language", {"lang": "zh"})
        zh_html = stock_mgr.get_text("/w6-entry")
        assert '<html lang="zh-CN"' in zh_html, "Expected <html lang=\"zh-CN\"> in zh mode"
        assert "<title>五金进销存 · 出入库录单</title>" in zh_html

        zh_ctx = stock_mgr.call("erpnext_zh.workbench.get_context", {})
        for group in zh_ctx["groups"]:
            assert not HAS_ASCII_ENGLISH.search(group["label"]), f"English in zh group: {group['label']}"
            for item in group["items"]:
                assert not HAS_ASCII_ENGLISH.search(item["label"]), f"English in zh item: {item['label']}"

        status, zh_opts = api_request(stock_mgr, "GET", "/api/business/v1/entry-options?kind=purchase_receipt", ui_lang="zh-CN")
        assert status == 200, zh_opts
        zh_reason = zh_opts["data"]["viewPreset"]["lockReasons"].get("saveDraft", "")
        assert zh_reason and HAS_CHINESE.search(zh_reason), zh_reason
        print("PASS 2: default zh mode has <html lang=\"zh-CN\">, pure Chinese catalog and Chinese lock reasons")

        # 3. Switch to en mode: <html lang="en">, pure English catalog, lock reasons & 403 error
        res = stock_mgr.call("erpnext_zh.workbench.set_language", {"lang": "en"})
        assert res == {"language": "en", "html_lang": "en"}, res

        en_html = stock_mgr.get_text("/w6-entry")
        assert '<html lang="en"' in en_html, "Expected <html lang=\"en\"> in en mode"
        assert "<title>Hardware ERP · Stock Entry</title>" in en_html

        en_ctx = stock_mgr.call("erpnext_zh.workbench.get_context", {})
        for group in en_ctx["groups"]:
            assert not HAS_CHINESE.search(group["label"]), f"Chinese in en group: {group['label']}"
            for item in group["items"]:
                assert not HAS_CHINESE.search(item["label"]), f"Chinese in en item: {item['label']}"

        status, en_opts = api_request(stock_mgr, "GET", "/api/business/v1/entry-options?kind=purchase_receipt", ui_lang="en")
        assert status == 200, en_opts
        en_reason = en_opts["data"]["viewPreset"]["lockReasons"].get("saveDraft", "")
        assert en_reason and not HAS_CHINESE.search(en_reason), f"Chinese in en lockReason: {en_reason}"

        status, en_err = api_request(
            stock_mgr,
            "POST",
            "/api/business/v1/drafts",
            {"kind": "purchase_receipt"},
            ui_lang="en",
        )
        assert status in (400, 403, 422), (status, en_err)
        err_msg = en_err.get("error", {}).get("message", "")
        assert err_msg and not HAS_CHINESE.search(err_msg), f"Chinese in en API error: {err_msg}"
        print("PASS 3: en mode has <html lang=\"en\">, pure English catalog, English lock reasons and English API errors")

    finally:
        # Always restore user language to default zh
        stock_mgr.call("erpnext_zh.workbench.set_language", {"lang": "zh"})

    print(f"ALL I18N & DYNAMIC <html lang> CHECKS PASSED on {base}")


if __name__ == "__main__":
    main()
