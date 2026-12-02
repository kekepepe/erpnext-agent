#!/usr/bin/env python3
"""Loopback-only Business API for rehearsing synthetic receipt and shipment drafts."""

import argparse
import json
import re
from secrets import compare_digest, token_urlsafe
import sys
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4


PREFIX = "/api/business/v1"
FRONTEND = Path(__file__).resolve().parents[1] / "prototypes" / "w6"
ROOT = FRONTEND.parents[1]
EXPANSION_ASSETS = (ROOT / "apps" / "erpnext_zh" / "erpnext_zh" / "public" / "expansion").resolve()
EXPANSION_ASSET_PREFIX = "/assets/erpnext_zh/expansion/"
EXPANSION_ROUTES = {
    "/expansion-home": ("", "五金进销存 · 经营首页（合成预览）"),
    "/expansion-sales": ("sales_analytics", "五金进销存 · 销售分析看板（合成预览）"),
    "/expansion-purchase": ("purchase_analytics", "五金进销存 · 采购履约看板（合成预览）"),
    "/expansion-inventory": ("inventory_analytics", "五金进销存 · 库存看板（合成预览）"),
    "/expansion-finance": ("finance_analytics", "五金进销存 · 财务与对账看板（合成预览）"),
    "/expansion-realtime": ("realtime_workbench", "五金进销存 · 实时工作台（合成预览）"),
}
EXPANSION_CONTENT_TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".json": "application/json",
    ".svg": "image/svg+xml",
}
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
COMPANIES = [{"id": "demo-company", "label": "五金演示公司"}]
PARTNERS = {
    "purchase_receipt": [
        {"id": "demo-supplier-01", "label": "合成供应商一"},
        {"id": "demo-supplier-02", "label": "合成供应商二"},
    ],
    "sales_delivery": [
        {"id": "demo-customer-01", "label": "合成客户一"},
        {"id": "demo-customer-02", "label": "合成客户二"},
    ],
}
WAREHOUSES = [
    {"id": "demo-warehouse-main", "label": "合成主仓"},
    {"id": "demo-warehouse-aux", "label": "合成分仓"},
]
PRODUCTS = [
    {"id": "DEMO-BOLT-01", "label": "六角螺栓", "englishName": "Hex bolt",
     "specification": "M8 × 30 mm", "model": "HB-830", "uom": "件"},
    {"id": "DEMO-NUT-01", "label": "六角螺母", "englishName": "Hex nut",
     "specification": "M8", "model": "HN-08", "uom": "件"},
    {"id": "DEMO-CHAIN-01", "label": "不锈钢链条", "englishName": "Stainless steel chain",
     "specification": "Ø 4 mm", "model": "SC-04", "uom": "米"},
]
QUANTITY = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,6})?")
DRAFT_ROUTE = re.compile(r"/drafts/(DEMO-[0-9a-f]{32})")
IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._-]{1,128}")


class ApiError(Exception):
    def __init__(self, status, code, message, issues=None):
        super().__init__(message)
        self.status = status
        self.error = {"code": code, "message": message, "issues": issues or []}


def entry_options(kind):
    if not isinstance(kind, str) or kind not in PARTNERS:
        raise ApiError(400, "INVALID_KIND", "请选择采购入库或销售出库。")
    return {
        "companies": COMPANIES, "partners": PARTNERS[kind],
        "warehouses": WAREHOUSES, "products": PRODUCTS,
        "defaults": {"companyId": COMPANIES[0]["id"], "postingDate": date.today().isoformat()},
        "capabilities": {"saveDraft": True},
    }


def check_fields(value, fields, path, issues):
    for field in sorted(value.keys() - fields):
        issues.append({"path": f"{path}{field}", "message": "此字段不在录单范围内。"})


def validate_draft(body, updating):
    if not isinstance(body, dict):
        raise ApiError(400, "INVALID_REQUEST", "草稿应为 JSON 对象。")
    options = entry_options(body.get("kind"))
    issues = []

    def check_id(value, path, choices):
        if not isinstance(value, str) or value not in {entry["id"] for entry in choices}:
            issues.append({"path": path, "message": "请选择有效选项。"})

    def issue(path, message):
        issues.append({"path": path, "message": message})

    fields = {"kind", "companyId", "partnerId", "postingDate", "lines"}
    check_fields(body, fields | {"revision"} if updating else fields, "", issues)
    check_id(body.get("companyId"), "companyId", options["companies"])
    check_id(body.get("partnerId"), "partnerId", options["partners"])
    posting_date = body.get("postingDate")
    try:
        if not isinstance(posting_date, str) or date.fromisoformat(posting_date).isoformat() != posting_date:
            raise ValueError
    except ValueError:
        issue("postingDate", "请输入有效的单据日期。")

    revision = body.get("revision")
    if updating and (type(revision) is not int or revision < 1):
        issue("revision", "缺少有效的草稿版本。")

    lines = body.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        issue("lines", "请输入 1 至 100 行商品。")
    else:
        for index, line in enumerate(lines):
            path = f"lines.{index}"
            if not isinstance(line, dict):
                issue(path, "商品行格式无效。")
                continue
            check_fields(line, {"productId", "warehouseId", "quantity"}, f"{path}.", issues)
            check_id(line.get("productId"), f"{path}.productId", options["products"])
            check_id(line.get("warehouseId"), f"{path}.warehouseId", options["warehouses"])
            quantity = line.get("quantity")
            if (not isinstance(quantity, str) or not QUANTITY.fullmatch(quantity)
                    or not quantity.replace(".", "").strip("0")):
                issue(f"{path}.quantity", "数量须大于零，整数最多九位，小数最多六位。")
    if issues:
        raise ApiError(422, "VALIDATION_ERROR", "请修正录单内容。", issues)


class DraftStore:
    def __init__(self):
        self.lock = threading.Lock()
        self.drafts = {}
        self.requests = {}

    def get(self, draft_id):
        try:
            return self.drafts[draft_id]
        except KeyError:
            raise ApiError(404, "DRAFT_NOT_FOUND", "找不到草稿。") from None

    def save(self, body, key, draft_id=None):
        if not key or not IDEMPOTENCY_KEY.fullmatch(key):
            raise ApiError(400, "INVALID_IDEMPOTENCY_KEY", "缺少有效的保存标识。")
        with self.lock:
            operation = (draft_id, key)
            if operation in self.requests:
                previous, result = self.requests[operation]
                if body != previous:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "保存标识已用于其他内容。")
                return result

            validate_draft(body, updating=draft_id is not None)
            if draft_id is None:
                draft_id = f"DEMO-{uuid4().hex}"
                revision = 1
            else:
                current = self.get(draft_id)
                if current["kind"] != body["kind"]:
                    raise ApiError(409, "KIND_CONFLICT", "已保存草稿的单据类型不能更改。")
                if current["revision"] != body["revision"]:
                    raise ApiError(409, "STALE_REVISION", "草稿已更新，请核对最新版本后重试。")
                revision = current["revision"] + 1

            result = {**body, "id": draft_id, "revision": revision, "status": "draft"}
            self.drafts[draft_id] = result
            self.requests[operation] = (body, result)
            return result


class PilotServer(ThreadingHTTPServer):
    def __init__(self, address, report_actor=None, report_token=None,
                 report_health="ok", report_delay_ms=0, realtime_db=None):
        super().__init__(address, PilotHandler)
        self.store = DraftStore()
        self.reports = None
        self.refresh = None
        self.todo_actions = None
        self.realtime_outage = False
        if realtime_db and not report_actor:
            raise ValueError("Synthetic realtime requires a report actor")
        self.report_context = None
        self.report_delay_ms = max(0, int(report_delay_ms or 0))
        if report_actor:
            sys.path.insert(0, str(ROOT / "apps/hardware_erp"))
            from hardware_erp.expansion_reports import MemorySnapshots, Reports, SyntheticReports
            from hardware_erp.expansion_realtime_actions import SyntheticTodoActionStore

            data = ROOT / "phase0/expansion"
            registry = json.loads((data / "metrics.registry.json").read_text(encoding="utf-8"))
            fixture = json.loads((data / "metrics.fixtures.json").read_text(encoding="utf-8"))
            if report_actor not in fixture["actors"]:
                raise ValueError("Choose a registered synthetic actor")
            if report_health not in ("ok", "delayed", "source_unavailable"):
                raise ValueError("Invalid report health mode")
            self.report_actor = report_actor
            self.report_access = fixture["actors"][report_actor]
            self.report_token = report_token or token_urlsafe(32)
            self.todo_actions = SyntheticTodoActionStore()
            source = SyntheticReports(fixture, health=report_health)
            realtime_sources = []
            if realtime_db:
                from hardware_erp.expansion_realtime_synthetic import LiveSyntheticReports, SyntheticOutbox

                self.outbox = SyntheticOutbox(realtime_db, registry)
                source = LiveSyntheticReports(fixture, self.outbox, report_health)
            self.reports = Reports(registry, source, MemorySnapshots(), "synthetic")
            if realtime_db:
                from hardware_erp.expansion_realtime import RefreshFeed
                from hardware_erp.expansion_realtime_synthetic import SOURCES

                self.refresh = RefreshFeed(self.reports, self.outbox, self.outbox.secret, SOURCES)
                realtime_sources = sorted(SOURCES)
            role = self.report_access["role"]
            scope = self.report_access.get("scope", {})
            companies = scope.get("company") if isinstance(scope.get("company"), list) else []
            snap = fixture["snapshot"]
            self.report_context = {
                "enabled": True,
                "data_mode": "synthetic",
                "actor": report_actor,
                "actor_label": f"{report_actor} (合成岗位)",
                "role": role,
                "allowed_domains": list(registry["roles"].get(role, [])),
                "scope": {
                    key: (val if isinstance(val, list) else [])
                    for key, val in scope.items()
                },
                "defaults": {
                    "from_date": snap["from_date"],
                    "to_date": snap["to_date"],
                    "company": companies[0] if companies else "",
                },
                "can_export": "export" in self.report_access.get("actions", []),
                "report_endpoint": f"{PREFIX}/reports/query",
                "realtime_enabled": bool(realtime_db),
                "realtime_endpoint": f"{PREFIX}/realtime/subscriptions",
                "realtime_actions_endpoint": f"{PREFIX}/realtime/actions",
                "realtime_sources": realtime_sources,
                "realtime_metrics": [
                    m["id"] for m in registry["metrics"] if m["source"] in realtime_sources
                ],
                "realtime_poll_seconds": 30,
                "realtime_stale_seconds": 60,
                "health": report_health,
            }


class PilotHandler(BaseHTTPRequestHandler):
    def reply(self, status, body, content_type="application/json"):
        if content_type == "application/json":
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        if self.headers.get_content_type() != "application/json":
            raise ApiError(415, "JSON_REQUIRED", "请发送 JSON 格式的草稿。")
        raw_length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,7}", raw_length):
            raise ApiError(400, "INVALID_REQUEST", "缺少有效的请求长度。")
        length = int(raw_length)
        if length > 65536:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "单次录单内容过大。")
        try:
            return json.loads(self.rfile.read(length).decode())
        except (ValueError, RecursionError):
            raise ApiError(400, "INVALID_REQUEST", "草稿 JSON 格式无效。") from None

    def _require_report_token(self):
        if not compare_digest(self.headers.get("Authorization", "").encode(),
                              f"Bearer {self.server.report_token}".encode()):
            raise ApiError(401, "UNAUTHORIZED", "请使用本机合成报告的会话凭据。")

    def dispatch(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host:
            raise ApiError(403, "FORBIDDEN", "请从本机演示入口访问。")
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{host}":
            raise ApiError(403, "FORBIDDEN", "请求来源与本机演示入口不一致。")

        parsed = urlsplit(self.path)
        path = parsed.path
        if self.command == "GET" and path in ASSETS:
            name, content_type = ASSETS[path]
            return self.reply(200, (FRONTEND / name).read_bytes(), content_type)
        if self.command == "GET" and path in EXPANSION_ROUTES and self.server.reports:
            initial_panel, page_title = EXPANSION_ROUTES[path]
            html = (EXPANSION_ASSETS / "synthetic_home.html").read_text(encoding="utf-8")
            html = html.replace("__EXPANSION_REPORT_TOKEN__", self.server.report_token)
            html = html.replace("__EXPANSION_INITIAL_PANEL__", initial_panel)
            html = html.replace("__EXPANSION_PAGE_TITLE__", page_title)
            return self.reply(200, html.encode("utf-8"), "text/html")
        if self.command == "GET" and path.startswith(EXPANSION_ASSET_PREFIX):
            rel = path.removeprefix(EXPANSION_ASSET_PREFIX)
            target = (EXPANSION_ASSETS / rel).resolve()
            if not target.is_relative_to(EXPANSION_ASSETS) or not target.is_file():
                raise ApiError(404, "NOT_FOUND", "找不到静态资源。")
            content_type = EXPANSION_CONTENT_TYPES.get(target.suffix.lower())
            if not content_type:
                raise ApiError(404, "NOT_FOUND", "不支持的资源类型。")
            return self.reply(200, target.read_bytes(), content_type)

        route = path.removeprefix(PREFIX) if path.startswith(f"{PREFIX}/") else ""
        draft_match = DRAFT_ROUTE.fullmatch(route)
        if self.command == "GET" and route == "/entry-options":
            kinds = parse_qs(parsed.query).get("kind", [])
            data = entry_options(kinds[0] if len(kinds) == 1 else None)
            return self.reply(200, {"data": data})
        if self.command == "GET" and route == "/reports/context" and self.server.reports:
            self._require_report_token()
            return self.reply(200, {"data": self.server.report_context})
        if self.command == "POST" and route == "/realtime/subscriptions" and self.server.refresh:
            from hardware_erp.expansion_realtime import RefreshError

            self._require_report_token()
            if self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
                raise ApiError(403, "REALTIME_ORIGIN_FORBIDDEN", "请从本机演示入口访问。")
            if self.server.realtime_outage:
                return self.reply(503, {"error": {"code": "REALTIME_SOURCE_UNAVAILABLE"}})
            try:
                result = self.server.refresh.subscribe(
                    self.read_body(), [self.server.report_actor, self.server.report_token],
                    lambda metric: self.server.report_access,
                )
            except RefreshError as error:
                return self.reply(error.status, {"error": {"code": error.code}})
            return self.reply(200, {"data": result})
        if self.command == "GET" and route == "/realtime/actions" and self.server.todo_actions:
            from hardware_erp.expansion_realtime_actions import TodoActionError

            self._require_report_token()
            if self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
                raise ApiError(403, "REALTIME_ORIGIN_FORBIDDEN", "请从本机演示入口访问。")
            if self.server.realtime_outage:
                return self.reply(503, {"error": {"code": "REALTIME_SOURCE_UNAVAILABLE"}})
            try:
                result = self.server.todo_actions.get_snapshot(self.server.report_access)
            except TodoActionError as error:
                return self.reply(error.status, {"error": {"code": error.code, "message": error.message}})
            return self.reply(200, {"data": result})
        if self.command == "POST" and route == "/realtime/actions" and self.server.todo_actions:
            from hardware_erp.expansion_realtime_actions import TodoActionError

            self._require_report_token()
            if self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
                raise ApiError(403, "REALTIME_ORIGIN_FORBIDDEN", "请从本机演示入口访问。")
            if self.server.realtime_outage:
                return self.reply(503, {"error": {"code": "REALTIME_SOURCE_UNAVAILABLE"}})
            try:
                result = self.server.todo_actions.perform(
                    self.server.report_actor, self.server.report_access, self.read_body()
                )
            except TodoActionError as error:
                return self.reply(error.status, {"error": {"code": error.code, "message": error.message}})
            return self.reply(200, {"data": result})
        if self.command == "POST" and route == "/reports/query" and self.server.reports:
            from hardware_erp.expansion_reports import InvalidQuery

            self._require_report_token()
            if self.server.report_delay_ms:
                time.sleep(self.server.report_delay_ms / 1000.0)
            try:
                result = self.server.reports.query(self.server.report_actor, self.read_body(),
                                                   lambda metric: self.server.report_access)
            except InvalidQuery as error:
                raise ApiError(400, "INVALID_REPORT_QUERY", str(error)) from None
            status = {"no_permission": 403, "source_unavailable": 503}.get(result["status"], 200)
            return self.reply(status, {"data": result})
        if self.command == "GET" and draft_match:
            return self.reply(200, {"data": self.server.store.get(draft_match[1])})
        if (self.command == "POST" and route == "/drafts") or (self.command == "PUT" and draft_match):
            draft_id = draft_match[1] if draft_match else None
            data = self.server.store.save(self.read_body(), self.headers.get("Idempotency-Key"), draft_id)
            return self.reply(200 if draft_id else 201, {"data": data})
        raise ApiError(404, "NOT_FOUND", "找不到此功能。")

    def handle_route(self):
        try:
            self.dispatch()
        except ApiError as error:
            self.reply(error.status, {"error": error.error})
        except FileNotFoundError:
            self.reply(404, {"error": {"code": "NOT_FOUND", "message": "页面资源尚未就绪。", "issues": []}})

    do_GET = do_POST = do_PUT = handle_route


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8093)
    parser.add_argument("--reports-actor")
    parser.add_argument("--reports-health", choices=("ok", "delayed", "source_unavailable"), default="ok")
    parser.add_argument("--reports-delay-ms", type=int, default=0)
    parser.add_argument("--realtime-db", type=Path)
    args = parser.parse_args()
    if args.realtime_db and not args.reports_actor:
        parser.error("--realtime-db requires --reports-actor")
    with PilotServer(("127.0.0.1", args.port), args.reports_actor,
                     report_health=args.reports_health,
                     report_delay_ms=args.reports_delay_ms, realtime_db=args.realtime_db) as server:
        print(f"W6 合成录单试点运行于 http://127.0.0.1:{server.server_port}", flush=True)
        if args.reports_actor:
            print(f"合成报告岗位 {args.reports_actor}，本次运行的 Bearer 凭据 {server.report_token}", flush=True)
            print(f"合成经营首页运行于 http://127.0.0.1:{server.server_port}/expansion-home", flush=True)
            print(f"合成销售看板运行于 http://127.0.0.1:{server.server_port}/expansion-sales", flush=True)
            print(f"合成采购看板运行于 http://127.0.0.1:{server.server_port}/expansion-purchase", flush=True)
            print(f"合成库存看板运行于 http://127.0.0.1:{server.server_port}/expansion-inventory", flush=True)
            print(f"合成财务看板运行于 http://127.0.0.1:{server.server_port}/expansion-finance", flush=True)
            print(f"合成实时工作台运行于 http://127.0.0.1:{server.server_port}/expansion-realtime", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
