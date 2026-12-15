"""SQLite storage for Agent-side state (kept strictly decoupled from ERP accounting DB)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class AgentStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_model_providers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    provider_type TEXT NOT NULL,
                    protocol TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    encrypted_api_key TEXT NOT NULL,
                    key_masked TEXT NOT NULL,
                    capabilities_json TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_quotation_records (
                    id TEXT PRIMARY KEY,
                    erp_quotation_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    price_list TEXT NOT NULL,
                    approval_mode INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL,
                    parse_mode TEXT NOT NULL,
                    source_message TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    export_xlsx_path TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL,
                    confirmed_by TEXT NOT NULL DEFAULT '',
                    confirmed_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    operator TEXT NOT NULL,
                    role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target_type TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    # --- Model providers ---

    def list_providers(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_model_providers ORDER BY is_active DESC, updated_at DESC"
            ).fetchall()
        return [self._provider_row_to_dict(r) for r in rows]

    def get_provider(self, provider_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_model_providers WHERE id = ?", (provider_id,)
            ).fetchone()
        return self._provider_row_to_dict(row) if row else None

    def get_active_provider(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_model_providers WHERE is_active = 1 ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
        return self._provider_row_to_dict(row) if row else None

    def upsert_provider(self, record: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            if record.get("is_active"):
                conn.execute("UPDATE agent_model_providers SET is_active = 0")
            existing = conn.execute(
                "SELECT created_at FROM agent_model_providers WHERE id = ?", (record["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_model_providers (
                    id, name, provider_type, protocol, base_url, model_id,
                    encrypted_api_key, key_masked, capabilities_json, is_active,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record["name"],
                    record["provider_type"],
                    record["protocol"],
                    record["base_url"],
                    record["model_id"],
                    record["encrypted_api_key"],
                    record["key_masked"],
                    json.dumps(record.get("capabilities", ["text"]), ensure_ascii=False),
                    1 if record.get("is_active") else 0,
                    created_at,
                    now,
                ),
            )
        return self.get_provider(record["id"])  # type: ignore[return-value]

    def set_active_provider(self, provider_id: str) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM agent_model_providers WHERE id = ?", (provider_id,)
            ).fetchone()
            if not existing:
                return None
            conn.execute("UPDATE agent_model_providers SET is_active = 0")
            conn.execute(
                "UPDATE agent_model_providers SET is_active = 1, updated_at = ? WHERE id = ?",
                (now, provider_id),
            )
        return self.get_provider(provider_id)

    def delete_provider(self, provider_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM agent_model_providers WHERE id = ?", (provider_id,))
            return cur.rowcount > 0

    @staticmethod
    def _provider_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "providerType": row["provider_type"],
            "protocol": row["protocol"],
            "baseUrl": row["base_url"],
            "modelId": row["model_id"],
            "encryptedApiKey": row["encrypted_api_key"],
            "keyMasked": row["key_masked"],
            "capabilities": json.loads(row["capabilities_json"]),
            "isActive": bool(row["is_active"]),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    # --- Quotations ---

    def save_quotation_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM agent_quotation_records WHERE id = ?", (rec["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_quotation_records (
                    id, erp_quotation_id, customer_id, customer_name, price_list,
                    approval_mode, status, parse_mode, source_message, payload_json,
                    export_xlsx_path, created_by, confirmed_by, confirmed_at,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["erpQuotationId"],
                    rec["customerId"],
                    rec["customerName"],
                    rec["priceList"],
                    int(rec.get("approvalMode", 1)),
                    rec["status"],
                    rec.get("parseMode", "local_rule_fallback"),
                    rec.get("sourceMessage", ""),
                    json.dumps(rec["payload"], ensure_ascii=False),
                    rec.get("exportXlsxPath", ""),
                    rec["createdBy"],
                    rec.get("confirmedBy", ""),
                    rec.get("confirmedAt", ""),
                    created_at,
                    now,
                ),
            )
        return self.get_quotation_record(rec["id"])  # type: ignore[return-value]

    def get_quotation_record(self, record_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_quotation_records WHERE id = ? OR erp_quotation_id = ? LIMIT 1",
                (record_id, record_id),
            ).fetchone()
        return self._quotation_row_to_dict(row) if row else None

    def list_quotation_records(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_quotation_records ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._quotation_row_to_dict(r) for r in rows]

    @staticmethod
    def _quotation_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "erpQuotationId": row["erp_quotation_id"],
            "customerId": row["customer_id"],
            "customerName": row["customer_name"],
            "priceList": row["price_list"],
            "approvalMode": int(row["approval_mode"]),
            "status": row["status"],
            "parseMode": row["parse_mode"],
            "sourceMessage": row["source_message"],
            "payload": json.loads(row["payload_json"]),
            "exportXlsxPath": row["export_xlsx_path"],
            "createdBy": row["created_by"],
            "confirmedBy": row["confirmed_by"],
            "confirmedAt": row["confirmed_at"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    # --- Audit ---

    def record_audit(
        self,
        operator: str,
        role: str,
        action: str,
        target_type: str,
        target_id: str,
        status: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_audit_logs (
                    operator, role, action, target_type, target_id, status, detail_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    operator,
                    role,
                    action,
                    target_type,
                    target_id,
                    status,
                    json.dumps(detail or {}, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )

    def list_audit_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_audit_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "id": r["id"],
                "operator": r["operator"],
                "role": r["role"],
                "action": r["action"],
                "targetType": r["target_type"],
                "targetId": r["target_id"],
                "status": r["status"],
                "detail": json.loads(r["detail_json"]),
                "createdAt": r["created_at"],
            }
            for r in rows
        ]
