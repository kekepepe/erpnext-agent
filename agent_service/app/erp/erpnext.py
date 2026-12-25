"""Live ERPNext v16 L3 Business API HTTP adapter (zero direct DB access)."""

from __future__ import annotations

from typing import Any

import httpx
import hashlib
import json
from urllib.parse import quote

from ..auth import get_current_actor_context
from .port import ErpAdapter, ErpAdapterError, enforce_current_policy


def _doc_id(value):
    if not value or "/" in value or ".." in value or "\\" in value:
        raise ErpAdapterError(422, "INVALID_ID", "单号无效。")
    return quote(value, safe="")


def _edit_key(doc_id, payload):
    return hashlib.sha256(json.dumps([doc_id, payload], sort_keys=True).encode()).hexdigest()


class ErpNextBusinessApiAdapter(ErpAdapter):
    mode_name = "erpnext"

    def __init__(self, base_url: str, api_key: str = "", api_secret: str = "", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.api_secret = api_secret
        self.timeout = timeout

    def _headers(self, *, method: str = "GET", idempotency_key: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        actor = get_current_actor_context()
        if actor and actor["authMode"] == "connector_token":
            if not actor.get("_frappeAuthHeader"):
                raise ErpAdapterError(401, "SESSION_REQUIRED", "缺少个人凭据。")
            headers["Authorization"] = actor["_frappeAuthHeader"]
        elif actor is not None:
            if not actor.get("_cookieHeader") or actor.get("authMode") != "erpnext_session":
                raise ErpAdapterError(401, "SESSION_REQUIRED", "必须使用当前 ERPNext 会话。")
            headers["Cookie"] = actor["_cookieHeader"]
            if method.upper() not in {"GET", "HEAD"} or idempotency_key:
                if not actor.get("_csrfToken"):
                    raise ErpAdapterError(403, "CSRF_REQUIRED", "缺少会话安全令牌。")
                headers["X-Frappe-CSRF-Token"] = actor["_csrfToken"]
        elif self.api_key and self.api_secret:
            headers["Authorization"] = f"token {self.api_key}:{self.api_secret}"
        else:
            raise ErpAdapterError(401, "SESSION_REQUIRED", "缺少 ERPNext 身份。")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _request(self, method: str, path: str, *, payload: dict | None = None, idempotency_key: str | None = None) -> dict:
        url = f"{self.base_url}/api/business/v1/{path.lstrip('/')}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.request(
                    method,
                    url,
                    headers=self._headers(method=method, idempotency_key=idempotency_key),
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ErpAdapterError(502, "ERPNEXT_UNREACHABLE", "无法连接 ERPNext 业务接口。") from exc

        try:
            data = resp.json()
        except ValueError:
            raise ErpAdapterError(resp.status_code, "INVALID_UPSTREAM_RESPONSE", "ERPNext 响应格式异常。") from None

        if resp.status_code >= 400:
            err = data.get("error") or {}
            raise ErpAdapterError(
                resp.status_code,
                err.get("code", "UPSTREAM_ERROR"),
                err.get("message", f"ERPNext 接口错误 HTTP {resp.status_code}"),
            )
        return data.get("data") if isinstance(data, dict) and "data" in data else data

    def health(self) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=2.5) as client:
                resp = client.get(f"{self.base_url}/api/method/ping")
            ok = resp.status_code == 200
        except httpx.HTTPError:
            ok = False
        return {
            "mode": self.mode_name,
            "connected": ok,
            "baseUrl": self.base_url,
            "note": "ERPNext v16 L3 Business API 已连通" if ok else "ERPNext 未启动或不可达",
        }

    def _credentials(self, method):
        actor = get_current_actor_context()
        if not actor or actor["authMode"] != "erpnext_session":
            raise ErpAdapterError(403, "SESSION_REQUIRED", "仅限本人浏览器会话。")
        return self._request(method, "connector-credentials", payload={})

    def issue_connector_credentials(self):
        return self._credentials("POST")

    def revoke_connector_credentials(self):
        return self._credentials("DELETE")

    @staticmethod
    def _require_personal_auth():
        actor = get_current_actor_context()
        if not actor or not (actor["authMode"] == "erpnext_session" and actor.get("_cookieHeader")
                             or actor["authMode"] == "connector_token" and actor.get("_frappeAuthHeader")):
            raise ErpAdapterError(401, "SESSION_REQUIRED", "请使用当前 ERP 身份。")

    def _trade_request(self, method, path, **kwargs):
        self._require_personal_auth()
        return self._request(method, path, **kwargs)

    def _session_query(self, tool, route, filters):
        from urllib.parse import urlencode

        self._require_personal_auth()
        enforce_current_policy(tool, company=filters.get("companyId"))
        params = {k: ",".join(v) if isinstance(v, list) else v for k, v in filters.items() if v not in ("", None, [])}
        result = self._request("GET", route + "?" + urlencode(params))
        key = "items" if route == "documents" else "rows"
        if not isinstance(result, dict) or not isinstance(result.get(key), list):
            raise ErpAdapterError(502, "SOURCE_UNAVAILABLE", "实站只读接口未提供有效数据。")
        return result

    def query_analytics(self, *, operator, role, payload):
        enforce_current_policy("query_erp_report", company=payload.get("companyId"))
        result = self._trade_request("POST", "analytics-query", payload=payload)
        if not isinstance(result, dict) or result.get("source") != "erpnext" or not isinstance(result.get("rows"), list):
            raise ErpAdapterError(502, "SOURCE_UNAVAILABLE", "实站报表未返回有效数据。")
        return result

    def search_documents(self, *, operator, role, **filters):
        return self._session_query("search_documents", "documents", filters)

    def get_stock(self, *, operator, role, **filters):
        result = self._session_query("get_stock", "stock", filters)
        for row in result["rows"]:
            # Older sites do not distinguish reservations from ordinary order demand.
            for field in ("impaCode", "shortName", "taxInclusiveRate", "amount", "reservedStockQty",
                          "unsettledOutQty", "unsettledInQty", "freeAvailableQty"):
                row.setdefault(field, None)
        return result

    def get_backorders(self, *, operator, role, **filters):
        result = self._session_query("get_backorders", "backorders", filters)
        for row in result["rows"]:
            for key in ("salesOrderLineId", "ownLockedQty", "unreservedDemandQty"):
                row.setdefault(key, None)
            if row["ownLockedQty"] is None:
                result["complete"] = False
        return result

    def get_shipments(self, *, operator, role, **filters):
        return self._session_query("get_shipments", "shipments", filters)

    def agent_catalog(self, *, operator, role):
        # Business API checks native Quotation read permission and the caller's session.
        return self._request("GET", "quotation-options")

    def get_quotation_options(self, *, operator: str, role: str) -> dict[str, Any]:
        actor = get_current_actor_context()
        if actor and actor["authMode"] == "connector_token":
            # Sessions.create also uses these options for company discovery.
            # Return only the company metadata when pricing is outside the grant.
            if not any(t["toolId"] == "resolve_price" and t["permitted"] for t in actor["_permissions"]["tools"]):
                options = self.agent_catalog(operator=operator, role=role)
                return {"companies": options["companies"], "defaults": options["defaults"],
                        "customers": [], "products": []}
        enforce_current_policy("resolve_price")
        return self._request("GET", "quotation-options")

    def resolve_price_quote(
        self,
        *,
        operator: str,
        role: str,
        company_id: str,
        customer_id: str,
        product_id: str,
        quantity: str,
        posting_date: str,
        uom: str | None = None,
        proposed_rate: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "kind": "sales",
            "companyId": company_id,
            "partnerId": customer_id,
            "productId": product_id,
            "quantity": quantity,
            "postingDate": posting_date,
        }
        if uom:
            body["uom"] = uom
        if proposed_rate is not None:
            body["proposedRate"] = proposed_rate
        enforce_current_policy("resolve_price", fields=("salesPrice", "priceList", "rate"), company=company_id)
        return self._request("POST", "price-quote", payload=body)

    def create_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        enforce_current_policy("create_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        return self._trade_request("POST", "quotations", payload=payload, idempotency_key=idempotency_key)

    def update_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        enforce_current_policy("update_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        return self._trade_request("PUT", f"quotations/{_doc_id(quotation_id)}", payload=payload,
                             idempotency_key=idempotency_key or _edit_key(quotation_id, payload))

    def get_quotation(self, *, operator: str, role: str, quotation_id: str) -> dict[str, Any]:
        enforce_current_policy("read_document")
        return self._trade_request("GET", f"quotations/{_doc_id(quotation_id)}")

    def submit_quotation_for_manager(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        submit_note: str = "",
    ) -> dict[str, Any]:
        raise ErpAdapterError(403, "L4_ACTION_FORBIDDEN", "请由有权人员在 ERP 原流程办理。")

    def reject_quotation_to_draft(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        reason: str = "",
    ) -> dict[str, Any]:
        raise ErpAdapterError(403, "L4_ACTION_FORBIDDEN", "请由有权人员在 ERP 原流程办理。")

    def confirm_quotation(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        require_manager_approval: bool = True,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        raise ErpAdapterError(403, "L4_ACTION_FORBIDDEN", "请由有权人员在 ERP 原流程办理。")

    def create_quick_product(
        self,
        *,
        operator: str,
        role: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        raise ErpAdapterError(501, "LIVE_QUICK_SKU_PENDING", "实站 ERPNext 快捷建品需先经管理员开通商品创建接口。")

    def lookup_draft_receipt(self, *, operator, role, doc_type, idempotency_key):
        route = "quotations" if doc_type == "quotation" else "orders?orderType=" + doc_type
        return self._trade_request("GET", route, idempotency_key=idempotency_key)

    def get_order_options(self, *, operator: str, role: str, order_type: str) -> dict[str, Any]:
        if order_type not in ("sales_order", "purchase_order"):
            raise ErpAdapterError(422, "INVALID_ORDER_TYPE", "无效订单类型。")
        return self._trade_request("GET", "order-options?orderType=" + order_type)

    def create_order_draft(
        self,
        *,
        operator: str,
        role: str,
        order_type: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        enforce_current_policy("create_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        return self._trade_request("POST", "orders", payload={**payload, "orderType": order_type}, idempotency_key=idempotency_key)

    def update_order_draft(self, *, operator: str, role: str, order_id: str, payload: dict[str, Any], idempotency_key=None) -> dict[str, Any]:
        enforce_current_policy("update_draft", fields=("grandTotal", "rate"), company=payload.get("companyId"))
        return self._trade_request("PUT", "orders/" + _doc_id(order_id), payload=payload,
                             idempotency_key=idempotency_key or _edit_key(order_id, payload))

    def get_order(self, *, operator: str, role: str, order_id: str) -> dict[str, Any]:
        enforce_current_policy("read_document")
        return self._trade_request("GET", "orders/" + _doc_id(order_id))

    def submit_order_for_manager(self, *, operator: str, role: str, order_id: str, submit_note: str = "") -> dict[str, Any]:
        raise ErpAdapterError(403, "L4_ACTION_FORBIDDEN", "请由有权人员在 ERP 原流程办理。")

    def reject_order_to_draft(self, *, operator: str, role: str, order_id: str, reason: str = "") -> dict[str, Any]:
        raise ErpAdapterError(403, "L4_ACTION_FORBIDDEN", "请由有权人员在 ERP 原流程办理。")

    def confirm_order(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        require_manager_approval: bool = True,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        raise ErpAdapterError(403, "L4_ACTION_FORBIDDEN", "请由有权人员在 ERP 原流程办理。")

    def set_order_line_shipped_qty(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        shipped_by_product: dict[str, str],
    ) -> dict[str, Any]:
        raise ErpAdapterError(403, "L4_ACTION_FORBIDDEN", "请由有权人员在 ERP 原流程办理。")

    def apply_order_amendment(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        new_lines: list[dict[str, Any]],
        reason: str = "",
    ) -> dict[str, Any]:
        raise ErpAdapterError(501, "LIVE_ORDER_ADAPTER_PENDING", "实站 ERPNext 订单 L3 路由待实站联调接入。")
