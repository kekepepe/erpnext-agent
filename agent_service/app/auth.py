"""v2-Batch 2 Real ERPNext Session Auth Resolver.
Verifies real Frappe session cookies via GET /api/business/v1/whoami when embedded in ERPNext,
strictly preventing header spoofing in production session mode while preserving synthetic demo mode.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from .erp.port import ErpAdapterError

ROLE_PRIORITY = (
    ("System Manager", "system_manager"),
    ("R1业务负责人", "director"),
    ("R1销售经理", "sales_manager"),
    ("R1采购经理", "purchase_manager"),
    ("R1销售经办", "sales_clerk"),
    ("R1采购经办", "purchase_clerk"),
    ("R1库存经办", "warehouse_clerk"),
)


def map_erp_roles_to_primary(roles: list[str]) -> str:
    role_set = set(roles or [])
    for erp_role, canonical in ROLE_PRIORITY:
        if erp_role in role_set:
            return canonical
    return "sales_clerk"


class SessionAuthResolver:
    """Resolves authenticated actor from Frappe session cookie (real ERPNext) or synthetic demo headers."""

    def __init__(
        self,
        *,
        erpnext_base_url: str,
        erp_mode: str,
        cache_ttl_seconds: float = 30.0,
        http_client: Any = None,
    ) -> None:
        self.erpnext_base_url = erpnext_base_url.rstrip("/")
        self.erp_mode = erp_mode
        self.cache_ttl = cache_ttl_seconds
        self._http_client = http_client
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    @staticmethod
    def _extract_sid(cookie_header: str | None) -> str:
        if not cookie_header:
            return ""
        for part in cookie_header.split(";"):
            k, _, v = part.strip().partition("=")
            if k.strip() == "sid" and v.strip() and v.strip().lower() != "guest":
                return v.strip()
        return ""

    def _fetch_frappe_whoami(self, cookie_header: str) -> dict[str, Any]:
        url = f"{self.erpnext_base_url}/api/business/v1/whoami"
        headers = {"Accept": "application/json", "Cookie": cookie_header}
        if self._http_client is not None:
            resp = self._http_client.get(url, headers=headers, timeout=4.0)
        else:
            with httpx.Client(timeout=4.0) as client:
                resp = client.get(url, headers=headers)

        if resp.status_code in (401, 403):
            raise ErpAdapterError(401, "SESSION_UNAUTHORIZED", "ERPNext 登录会话已失效，请重新登录。")
        if resp.status_code >= 400:
            raise ErpAdapterError(502, "WHOAMI_UPSTREAM_ERROR", f"校验 ERPNext 登录身份失败（HTTP {resp.status_code}）。")

        body = resp.json()
        data = body.get("data") if isinstance(body, dict) and "data" in body else body
        if not isinstance(data, dict) or not data.get("user") or data.get("user") == "Guest":
            raise ErpAdapterError(401, "SESSION_UNAUTHORIZED", "未检测到有效的 ERPNext 登录会话。")
        roles = list(data.get("roles") or [])
        primary = str(data.get("primaryRole") or map_erp_roles_to_primary(roles))
        return {
            "authenticated": True,
            "authMode": "erpnext_session",
            "allowRoleSwitch": False,
            "operator": str(data["user"]),
            "displayName": str(data.get("fullName") or data["user"]),
            "role": primary,
            "roles": roles,
        }

    def resolve(
        self,
        *,
        cookie_header: str | None,
        x_operator: str | None,
        x_role: str | None,
    ) -> dict[str, Any]:
        sid = self._extract_sid(cookie_header)
        must_verify = bool(sid) or self.erp_mode == "erpnext"

        if must_verify:
            if not sid:
                raise ErpAdapterError(401, "SESSION_REQUIRED", "当前处于 ERPNext 真实会话鉴权模式，请先登录 ERPNext。")
            now = time.monotonic()
            cached = self._cache.get(sid)
            if cached and cached[0] > now:
                return dict(cached[1])
            identity = self._fetch_frappe_whoami(cookie_header or "")
            self._cache[sid] = (now + self.cache_ttl, identity)
            return dict(identity)

        op = (x_operator or "sales_clerk_01").strip() or "sales_clerk_01"
        role = (x_role or "sales_clerk").strip() or "sales_clerk"
        return {
            "authenticated": op != "Guest",
            "authMode": "synthetic_demo",
            "allowRoleSwitch": True,
            "operator": op,
            "displayName": op,
            "role": role,
            "roles": [role],
        }
