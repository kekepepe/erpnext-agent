"""Live ERPNext v16 L3 Business API HTTP adapter (zero direct DB access)."""

from __future__ import annotations

from typing import Any

import httpx

from .port import ErpAdapter, ErpAdapterError


class ErpNextBusinessApiAdapter(ErpAdapter):
    mode_name = "erpnext"

    def __init__(self, base_url: str, api_key: str = "", api_secret: str = "", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.api_secret = api_secret
        self.timeout = timeout

    def _headers(self, *, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key and self.api_secret:
            headers["Authorization"] = f"token {self.api_key}:{self.api_secret}"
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
                    headers=self._headers(idempotency_key=idempotency_key),
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ErpAdapterError(502, "ERPNEXT_UNREACHABLE", f"无法连接 ERPNext 业务接口：{exc}") from exc

        try:
            data = resp.json()
        except ValueError:
            raise ErpAdapterError(resp.status_code, "INVALID_UPSTREAM_RESPONSE", resp.text[:200]) from None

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

    def get_quotation_options(self, *, operator: str, role: str) -> dict[str, Any]:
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
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "price-quote",
            payload={
                "kind": "sales",
                "companyId": company_id,
                "partnerId": customer_id,
                "productId": product_id,
                "quantity": quantity,
                "postingDate": posting_date,
            },
        )

    def create_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return self._request("POST", "quotations", payload=payload, idempotency_key=idempotency_key)

    def get_quotation(self, *, operator: str, role: str, quotation_id: str) -> dict[str, Any]:
        return self._request("GET", f"quotations/{quotation_id}")

    def confirm_quotation_mode1(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        # Phase 1 safety: live ERPNext submission remains guarded by native Workflow + approval.py.
        doc = self.get_quotation(operator=operator, role=role, quotation_id=quotation_id)
        doc["status"] = "pending_erpnext_workflow_submit"
        doc["confirmedBy"] = operator
        doc["confirmNote"] = confirm_note
        return doc
