"""v2-Batch 2 Real ERPNext Session Auth Resolver.
Verifies real Frappe session cookies via GET /api/business/v1/whoami when embedded in ERPNext,
strictly preventing header spoofing in production session mode while preserving synthetic demo mode.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from copy import deepcopy
import time
from typing import Any

import httpx

from .erp.port import ErpAdapterError

ROLE_PRIORITY = (
    ("企业主管", "enterprise_director"),
    ("财务与采购负责人", "enterprise_finance_purchase"),
    ("仓库负责人", "enterprise_warehouse"),
    ("业务员", "enterprise_clerk"),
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
    return "unmapped"


ROLE_NAMES = {code: name for name, code in ROLE_PRIORITY}
ADMIN_ROLES = {"企业主管", "财务与采购负责人", "System Manager", "R1业务负责人"}
ActorContext = dict[str, Any]
CURRENT_ACTOR_CONTEXT: ContextVar[ActorContext | None] = ContextVar("actor", default=None)


def set_current_actor_context(actor: ActorContext) -> Token:
    return CURRENT_ACTOR_CONTEXT.set(actor)


def reset_current_actor_context(token: Token) -> None:
    CURRENT_ACTOR_CONTEXT.reset(token)


def get_current_actor_context() -> ActorContext | None:
    return CURRENT_ACTOR_CONTEXT.get()


def public_actor_dict(actor: ActorContext) -> dict[str, Any]:
    keys = ("authenticated", "authMode", "allowRoleSwitch", "operator", "displayName", "role",
            "roles", "canonicalRoles", "isAdmin", "scopes", "policyVersion")
    return {key: actor[key] for key in keys if key in actor}


def actor_roles(role: str) -> set[str]:
    actor = get_current_actor_context()
    if actor is not None:
        return set(actor["canonicalRoles"])
    return {ROLE_NAMES.get(role, role)} & set(ROLE_NAMES.values())


def _identity(operator, roles, *, cookie="", name="", csrf="", scopes=None):
    canonical = [name for name, _ in ROLE_PRIORITY if name in roles]
    return {
        "authenticated": True, "authMode": "erpnext_session" if cookie else "synthetic_demo",
        "allowRoleSwitch": not cookie, "operator": operator, "displayName": name or operator,
        "roles": roles, "canonicalRoles": canonical, "role": map_erp_roles_to_primary(canonical),
        "isAdmin": bool(ADMIN_ROLES.intersection(canonical)),
        "scopes": {key: (scopes or {}).get(key) for key in ("companies", "warehouses")},
        "_cookieHeader": cookie, "_csrfToken": csrf,
    }


class SessionAuthResolver:
    """Resolves authenticated actor from Frappe session cookie (real ERPNext) or synthetic demo headers."""

    def __init__(
        self,
        *,
        erpnext_base_url: str,
        erp_mode: str,
        cache_ttl_seconds: float = 0.0,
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

    def resolve_connector_token(self, header: str):
        try:
            actor = self._fetch_frappe_whoami("", authorization=header)
        except (httpx.HTTPError, ValueError) as exc:
            raise ErpAdapterError(502, "WHOAMI_UPSTREAM_ERROR", "无法核验个人身份。") from exc
        actor.update(authMode="connector_token", allowRoleSwitch=False, _frappeAuthHeader=header, _csrfToken="")
        return actor

    def _fetch_frappe_whoami(self, cookie_header: str, *, authorization="") -> dict[str, Any]:
        url = f"{self.erpnext_base_url}/api/business/v1/whoami"
        headers = {"Accept": "application/json"}
        if authorization:
            headers["Authorization"] = authorization
        else:
            headers["Cookie"] = cookie_header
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
        if (not isinstance(data, dict) or data.get("authenticated") is not True
                or not data.get("user") or data["user"] == "Guest"):
            raise ErpAdapterError(401, "SESSION_UNAUTHORIZED", "未检测到有效的 ERPNext 登录会话。")
        return _identity(str(data["user"]), list(data.get("roles") or []), cookie=cookie_header,
                         name=data.get("fullName"), csrf=data.get("csrfToken") or "", scopes=data.get("scopes"))

    def invalidate_cache(self, sid: str | None = None) -> None:
        if sid is None:
            self._cache.clear()
        else:
            self._cache.pop(sid, None)

    def resolve(self, *, cookie_header=None, x_operator=None, x_role=None,
                x_roles=None, x_warehouses=None) -> ActorContext:
        sid = self._extract_sid(cookie_header)
        sid_count = sum(part.partition("=")[0].strip() == "sid" for part in (cookie_header or "").split(";"))
        if sid_count or self.erp_mode == "erpnext":
            if not sid or sid_count != 1:
                raise ErpAdapterError(401, "SESSION_REQUIRED", "请先登录 ERPNext。")
            now = time.monotonic()
            cached = self._cache.get(sid)
            if cached and cached[0] > now:
                return {**deepcopy(cached[1]), "_cookieHeader": cookie_header}
            try:
                identity = self._fetch_frappe_whoami(cookie_header)
            except (httpx.HTTPError, ValueError) as exc:
                raise ErpAdapterError(502, "WHOAMI_UPSTREAM_ERROR", "无法校验 ERPNext 会话。") from exc
            if self.cache_ttl > 0:
                self._cache[sid] = (now + self.cache_ttl, deepcopy(identity))
            return identity

        op = ("sales_clerk_01" if x_operator is None else x_operator).strip()
        if not op or op.lower() == "guest":
            raise ErpAdapterError(401, "SESSION_REQUIRED", "请先登录。")
        if x_role is None and x_roles is None and op == "sales_clerk_01":
            x_role = "sales_clerk"
        raw = [r.strip() for r in (x_roles or "").split(",") if r.strip()]
        if x_role is not None:
            single = x_role.strip()
            if ROLE_NAMES.get(single, single) not in ROLE_NAMES.values():
                raw = []
            else:
                raw.insert(0, single)
        roles = list(dict.fromkeys(ROLE_NAMES.get(r, r) for r in raw))
        warehouses = None if x_warehouses is None else sorted({w.strip() for w in x_warehouses.split(",") if w.strip()})
        return _identity(op, roles, scopes={"warehouses": warehouses})
