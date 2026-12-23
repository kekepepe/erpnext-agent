"""Opaque personal grants. Only the issue response contains the complete PAT."""
import hashlib
import json
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from ..auth import _identity
from ..erp.port import ErpAdapterError
from .permissions import evaluate_effective_permissions
from .registry import TOOL_REGISTRY
from .runtime import public_data
from .sessions import forbidden, invalid, now_iso, uid

PATHS = {"mcpEndpointPath": "/mcp", "openApiBasePath": "/api/connector/v1"}
STATUS_TOOL = "get_confirmation_status"
SCOPE_KEYS = ("allowedTools", "allowedWarehouses", "readOnly", "allowDraftRequest", "rateLimitPerMin")


def _hash(plain):
    return hashlib.sha256(plain.encode()).hexdigest()


def _scope(body):
    if set(body) - {*SCOPE_KEYS, "name", "clientHint", "expiresInDays"}:
        invalid("存在不支持的令牌设置。")
    for key in ("readOnly", "allowDraftRequest"):
        if key in body and type(body[key]) is not bool:
            invalid("权限开关必须为布尔值。")
    for key, value, upper, lower in (("有效期", body.get("expiresInDays", 30), 365, 1),
                                     ("每分钟请求数", body.get("rateLimitPerMin", 60), 300, 5)):
        if type(value) is not int or not lower <= value <= upper:
            invalid(f"{key}应在 {lower} 至 {upper} 之间。")
    allow = body.get("allowDraftRequest", False)
    scope = {"allowDraftRequest": allow, "readOnly": False if allow else body.get("readOnly", True),
             "rateLimitPerMin": body.get("rateLimitPerMin", 60)}
    for key in ("allowedTools", "allowedWarehouses"):
        values = body.get(key, [])
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() and len(v) <= 140
                                                  and public_data(v) == v and "," not in v for v in values):
            invalid("工具或仓库范围无效。")
        scope[key] = sorted({v.strip() for v in values})
    if set(scope["allowedTools"]) - {*TOOL_REGISTRY, STATUS_TOOL}:
        invalid("工具不在受控目录中。")
    return scope


def constraints(scope):
    task = {"readOnly": scope["readOnly"] or not scope["allowDraftRequest"]}
    if scope["allowedTools"]:
        task["allowedTools"] = scope["allowedTools"]
    if scope["allowedWarehouses"]:
        task["warehouses"] = scope["allowedWarehouses"]
    return task


def token_info(row):
    scope = json.loads(row["scope_json"])
    return {"tokenId": row["token_id"], "tokenPrefix": row["token_prefix"],
            "ownerOperator": row["owner_operator"], "ownerDisplayName": row["owner_display_name"],
            "name": row["name"], "clientHint": row["client_hint"], "status": row["status"],
            "createdAt": row["created_at"], "expiresAt": row["expires_at"], "lastUsedAt": row["last_used_at"],
            "revokedAt": row["revoked_at"], "revokedBy": row["revoked_by"],
            **{k: scope[k] for k in SCOPE_KEYS}}


def check_grant(row, mode):
    if not row:
        raise ErpAdapterError(401, "CONNECTOR_TOKEN_INVALID", "请提供有效的个人访问令牌。")
    if row["status"] != "active":
        raise ErpAdapterError(401, "CONNECTOR_TOKEN_REVOKED", "令牌已吊销。")
    if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
        raise ErpAdapterError(401, "CONNECTOR_TOKEN_EXPIRED", "令牌已到期。")
    if row["erp_mode"] != mode:
        raise ErpAdapterError(401, "CONNECTOR_MODE_MISMATCH", "令牌环境不匹配。")


class ConnectorTokens:
    def __init__(self, store, vault, erp, resolver):
        self.store, self.vault, self.erp, self.resolver = store, vault, erp, resolver
        self.windows = {}
        self.lock = threading.Lock()

    def issue_token(self, actor, body):
        scope = _scope(body)
        for key in ("name", "clientHint"):
            value = body.get(key, "")
            if not isinstance(value, str) or len(value) > 140 or key == "name" and not value.strip():
                invalid("请填写有效名称和客户端备注。")
        owner, mode = actor["operator"], self.erp.mode_name
        if public_data(owner) != owner:
            forbidden()
        encrypted = None
        if mode == "erpnext":
            if actor["authMode"] != "erpnext_session":
                forbidden()
            creds = self.erp.issue_connector_credentials()
            if creds.get("user") != owner or not creds.get("apiKey") or not creds.get("apiSecret"):
                forbidden()
            encrypted = self.vault.encrypt(json.dumps({k: creds[k] for k in ("apiKey", "apiSecret")}))
        elif mode == "synthetic" and actor["authMode"] == "synthetic_demo":
            scope.update(demoRoles=actor["roles"], demoWarehouses=actor["scopes"]["warehouses"],
                         demoCompanies=actor["scopes"]["companies"])
        else:
            forbidden()
        plain = "erp_pat_" + secrets.token_urlsafe(32)
        tid = uid("pat")
        expires = datetime.now(timezone.utc) + timedelta(days=body.get("expiresInDays", 30))
        with self.store._connect() as conn:
            conn.execute("""INSERT INTO agent_connector_tokens
                (token_id,token_prefix,token_hash,owner_operator,owner_display_name,name,client_hint,erp_mode,
                 scope_json,encrypted_erp_cred,status,expires_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (tid, plain[:16], _hash(plain), owner, public_data(actor["displayName"]), public_data(body["name"].strip()),
                 public_data(body.get("clientHint", "").strip()), mode, json.dumps(scope), encrypted,
                 "active", expires.isoformat(), now_iso()))
            row = conn.execute("SELECT * FROM agent_connector_tokens WHERE token_id=?", (tid,)).fetchone()
        return {**PATHS, "token": token_info(row), "plainToken": plain,
                "warning": "仅显示一次，请存入客户端密钥库。泄露后请立即吊销。"}

    def list_tokens(self, actor):
        with self.store._connect() as conn:
            rows = conn.execute("""SELECT * FROM agent_connector_tokens WHERE erp_mode=? AND
                (owner_operator=? OR ?) ORDER BY created_at DESC""",
                (self.erp.mode_name, actor["operator"], actor["isAdmin"])).fetchall()
        return {**PATHS, "isAdmin": actor["isAdmin"], "erpMode": self.erp.mode_name,
                "tokens": [token_info(r) for r in rows]}

    def revoke(self, actor, tid):
        with self.store._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM agent_connector_tokens WHERE token_id=? AND erp_mode=?",
                               (tid, self.erp.mode_name)).fetchone()
            if not row or not actor["isAdmin"] and row["owner_operator"] != actor["operator"]:
                forbidden()
            stamp, owner = row["revoked_at"] or now_iso(), row["revoked_by"] or actor["operator"]
            conn.execute("""UPDATE agent_connector_tokens SET status='revoked',revoked_at=?,revoked_by=?,
                            encrypted_erp_cred=NULL WHERE token_id=?""", (stamp, owner, tid))
        with self.lock:
            self.windows.pop(tid, None)
        return {"tokenId": tid, "status": "revoked", "revoked": True, "revokedAt": stamp, "revokedBy": owner}

    def _limit(self, tid, limit):
        with self.lock:
            now = time.monotonic()
            window = self.windows.setdefault(tid, deque())
            while window and window[0] <= now - 60:
                window.popleft()
            if len(window) >= limit:
                raise ErpAdapterError(429, "RATE_LIMITED", "请求过于频繁，请稍后重试。")
            window.append(now)

    def resolve_bearer_token(self, raw_token, audit):
        row = None
        if raw_token.startswith("erp_pat_"):
            with self.store._connect() as conn:
                row = conn.execute("SELECT * FROM agent_connector_tokens WHERE token_hash=?", (_hash(raw_token),)).fetchone()
        if row:
            audit.update(token_id=row["token_id"], token_name=row["name"], owner_operator=row["owner_operator"])
        check_grant(row, self.erp.mode_name)
        scope = json.loads(row["scope_json"])
        self._limit(row["token_id"], scope["rateLimitPerMin"])
        if self.erp.mode_name == "erpnext":
            try:
                cred = json.loads(self.vault.decrypt(row["encrypted_erp_cred"]))
                header = f'token {cred["apiKey"]}:{cred["apiSecret"]}'
            except Exception:
                raise ErpAdapterError(401, "CONNECTOR_TOKEN_INVALID", "个人凭据不可用。") from None
            actor = self.resolver.resolve_connector_token(header)
            if actor["operator"] != row["owner_operator"]:
                forbidden()
        else:
            actor = _identity(row["owner_operator"], scope["demoRoles"], name=row["owner_display_name"],
                              scopes={"warehouses": scope["demoWarehouses"], "companies": scope["demoCompanies"]})
        if not actor["canonicalRoles"] or public_data(actor["operator"]) != actor["operator"]:
            forbidden()
        actor.update(authMode="connector_token", allowRoleSwitch=False, _connectorToken=token_info(row))
        permissions = evaluate_effective_permissions(actor, self.store, constraints(scope))
        actor.update(_permissions=permissions, _blockedFields=permissions["blockedFields"],
                     scopes=permissions["scopes"], policyVersion=permissions["policyVersion"])
        with self.store._connect() as conn:
            if not conn.execute("""UPDATE agent_connector_tokens SET last_used_at=?
                    WHERE token_id=? AND status='active'""", (now_iso(), row["token_id"])).rowcount:
                raise ErpAdapterError(401, "CONNECTOR_TOKEN_REVOKED", "令牌已吊销。")
        return actor

    def audit(self, entry):
        with self.store._connect() as conn:
            conn.execute("""INSERT INTO agent_connector_audit_logs
                (audit_id,created_at,token_id,token_name,owner_operator,protocol,method,tool_id,client_name,
                 status,http_status,summary,arguments_json,confirmation_id,duration_ms)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (uid("audit"), now_iso(), entry.get("token_id"),
                entry.get("token_name"), entry.get("owner_operator"), entry["protocol"], public_data(entry["method"])[:100],
                public_data(entry.get("tool_id", ""))[:100], public_data(entry["client"])[:120], entry["status"],
                entry["http"], public_data(entry["summary"])[:300], json.dumps(entry.get("args", {}), ensure_ascii=False),
                entry.get("cid"), int((time.monotonic() - entry["start"]) * 1000)))

    def logs(self, actor, limit):
        with self.store._connect() as conn:
            rows = conn.execute("""SELECT l.* FROM agent_connector_audit_logs l
                LEFT JOIN agent_connector_tokens t ON l.token_id=t.token_id
                WHERE (t.erp_mode=? OR l.token_id IS NULL) AND (l.owner_operator=? OR ?)
                ORDER BY l.id DESC LIMIT ?""", (self.erp.mode_name, actor["operator"], actor["isAdmin"],
                                                max(1, min(200, limit)))).fetchall()
        return [{"id": r["id"], "auditId": r["audit_id"], "createdAt": r["created_at"], "tokenId": r["token_id"],
                 "tokenName": r["token_name"], "ownerOperator": r["owner_operator"], "protocol": r["protocol"],
                 "method": r["method"], "toolId": r["tool_id"], "clientName": r["client_name"], "status": r["status"],
                 "httpStatus": r["http_status"], "summary": r["summary"],
                 "argumentsPreview": json.dumps(public_data(json.loads(r["arguments_json"]), actor["_blockedFields"]),
                                                ensure_ascii=False)[:400],
                 "confirmationId": r["confirmation_id"], "durationMs": r["duration_ms"]} for r in rows]
