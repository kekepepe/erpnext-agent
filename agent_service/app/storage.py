"""SQLite storage for Agent-side state (strictly decoupled from ERP accounting DB)."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_alias_text(raw: str) -> str:
    cleaned = re.sub(r"[\s\-_/.,，。;；:：()（）\[\]【】*×]+", " ", (raw or "").strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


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

                CREATE TABLE IF NOT EXISTS agent_sku_aliases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id TEXT NOT NULL DEFAULT '',
                    raw_text TEXT NOT NULL,
                    normalized_text TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    uom TEXT NOT NULL DEFAULT '',
                    conversion_factor TEXT NOT NULL DEFAULT '1',
                    confirm_count INTEGER NOT NULL DEFAULT 1,
                    last_confirmed_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(customer_id, normalized_text)
                );

                CREATE TABLE IF NOT EXISTS agent_approval_packages (
                    quotation_id TEXT PRIMARY KEY,
                    approval_mode INTEGER NOT NULL DEFAULT 1,
                    require_manager_approval INTEGER NOT NULL DEFAULT 1,
                    stage TEXT NOT NULL DEFAULT 'draft',
                    ai_original_json TEXT NOT NULL,
                    human_diff_json TEXT NOT NULL DEFAULT '[]',
                    advisory_json TEXT NOT NULL DEFAULT '{}',
                    decision_options_json TEXT NOT NULL DEFAULT '[]',
                    selected_option_id TEXT NOT NULL DEFAULT '',
                    submitted_by TEXT NOT NULL DEFAULT '',
                    submitted_at TEXT NOT NULL DEFAULT '',
                    confirmed_by TEXT NOT NULL DEFAULT '',
                    confirmed_at TEXT NOT NULL DEFAULT '',
                    reject_reason TEXT NOT NULL DEFAULT '',
                    export_pdf_path TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_by TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_custom_products (
                    id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS customer_order_profiles (
                    id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    file_types_json TEXT NOT NULL DEFAULT '["xlsx","csv","pdf","txt"]',
                    header_row_hint INTEGER NOT NULL DEFAULT 0,
                    column_map_json TEXT NOT NULL,
                    default_currency TEXT NOT NULL DEFAULT 'CNY',
                    default_language TEXT NOT NULL DEFAULT 'en',
                    notes TEXT NOT NULL DEFAULT '',
                    updated_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_order_records (
                    id TEXT PRIMARY KEY,
                    order_type TEXT NOT NULL,
                    erp_order_id TEXT NOT NULL,
                    partner_id TEXT NOT NULL,
                    partner_name TEXT NOT NULL,
                    external_po_no TEXT NOT NULL DEFAULT '',
                    currency TEXT NOT NULL DEFAULT 'CNY',
                    approval_mode INTEGER NOT NULL DEFAULT 2,
                    status TEXT NOT NULL,
                    parse_mode TEXT NOT NULL DEFAULT 'rule_fallback',
                    profile_id TEXT NOT NULL DEFAULT '',
                    source_filename TEXT NOT NULL DEFAULT '',
                    source_attachment_path TEXT NOT NULL DEFAULT '',
                    source_message TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL,
                    export_xlsx_path TEXT NOT NULL DEFAULT '',
                    export_pdf_path TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL,
                    submitted_by TEXT NOT NULL DEFAULT '',
                    confirmed_by TEXT NOT NULL DEFAULT '',
                    confirmed_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_order_approval_packages (
                    order_id TEXT PRIMARY KEY,
                    order_type TEXT NOT NULL,
                    approval_mode INTEGER NOT NULL DEFAULT 2,
                    require_manager_approval INTEGER NOT NULL DEFAULT 1,
                    stage TEXT NOT NULL DEFAULT 'draft',
                    ai_original_json TEXT NOT NULL,
                    human_diff_json TEXT NOT NULL DEFAULT '[]',
                    advisory_json TEXT NOT NULL DEFAULT '{}',
                    decision_options_json TEXT NOT NULL DEFAULT '[]',
                    selected_option_id TEXT NOT NULL DEFAULT '',
                    submitted_by TEXT NOT NULL DEFAULT '',
                    submitted_at TEXT NOT NULL DEFAULT '',
                    confirmed_by TEXT NOT NULL DEFAULT '',
                    confirmed_at TEXT NOT NULL DEFAULT '',
                    reject_reason TEXT NOT NULL DEFAULT '',
                    amendment_history_json TEXT NOT NULL DEFAULT '[]',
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

    # --- Settings / Policies ---

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT value_json FROM agent_settings WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any, operator: str = "system") -> Any:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_settings (key, value_json, updated_by, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (key, json.dumps(value, ensure_ascii=False), operator, now),
            )
        return value

    def get_approval_policy(self) -> dict[str, Any]:
        policy = self.get_setting("approval_policy", None)
        if not isinstance(policy, dict):
            return {"requireManagerApproval": True}
        return {"requireManagerApproval": bool(policy.get("requireManagerApproval", True))}

    def set_approval_policy(self, require_manager_approval: bool, operator: str) -> dict[str, Any]:
        value = {"requireManagerApproval": bool(require_manager_approval)}
        self.set_setting("approval_policy", value, operator=operator)
        return value

    # --- Custom Quick-Created Products ---

    def save_custom_product(self, product: dict[str, Any], created_by: str) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_custom_products (id, payload_json, created_by, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (product["id"], json.dumps(product, ensure_ascii=False), created_by, now),
            )
        return product

    def list_custom_products(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT payload_json FROM agent_custom_products ORDER BY created_at ASC").fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    # --- SKU Aliases (Memory Flywheel) ---

    def upsert_sku_alias(
        self,
        *,
        raw_text: str,
        product_id: str,
        customer_id: str = "",
        uom: str = "",
        conversion_factor: str = "1",
        confirmed_by: str = "",
    ) -> dict[str, Any] | None:
        norm = normalize_alias_text(raw_text)
        if not norm or not product_id:
            return None
        now = utc_now_iso()
        cust = (customer_id or "").strip()
        with self._connect() as conn:
            existing = conn.execute(
                """
                SELECT * FROM agent_sku_aliases
                WHERE customer_id = ? AND normalized_text = ?
                LIMIT 1
                """,
                (cust, norm),
            ).fetchone()
            if existing:
                new_count = int(existing["confirm_count"]) + 1 if existing["product_id"] == product_id else 1
                conn.execute(
                    """
                    UPDATE agent_sku_aliases
                    SET raw_text = ?, product_id = ?, uom = ?, conversion_factor = ?,
                        confirm_count = ?, last_confirmed_by = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        raw_text.strip(),
                        product_id,
                        uom or existing["uom"],
                        str(conversion_factor or existing["conversion_factor"] or "1"),
                        new_count,
                        confirmed_by,
                        now,
                        existing["id"],
                    ),
                )
                alias_id = existing["id"]
            else:
                cur = conn.execute(
                    """
                    INSERT INTO agent_sku_aliases (
                        customer_id, raw_text, normalized_text, product_id, uom,
                        conversion_factor, confirm_count, last_confirmed_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        cust,
                        raw_text.strip(),
                        norm,
                        product_id,
                        uom or "",
                        str(conversion_factor or "1"),
                        confirmed_by,
                        now,
                        now,
                    ),
                )
                alias_id = cur.lastrowid
            row = conn.execute("SELECT * FROM agent_sku_aliases WHERE id = ?", (alias_id,)).fetchone()
        return self._alias_row_to_dict(row) if row else None

    def find_sku_alias(self, raw_text: str, customer_id: str = "") -> dict[str, Any] | None:
        norm = normalize_alias_text(raw_text)
        if not norm:
            return None
        cust = (customer_id or "").strip()
        with self._connect() as conn:
            if cust:
                row = conn.execute(
                    """
                    SELECT * FROM agent_sku_aliases
                    WHERE customer_id = ? AND normalized_text = ?
                    LIMIT 1
                    """,
                    (cust, norm),
                ).fetchone()
                if row:
                    return self._alias_row_to_dict(row)
            row = conn.execute(
                """
                SELECT * FROM agent_sku_aliases
                WHERE customer_id = '' AND normalized_text = ?
                LIMIT 1
                """,
                (norm,),
            ).fetchone()
            if row:
                return self._alias_row_to_dict(row)
            # Fallback: any customer alias matching exact normalized text
            row = conn.execute(
                """
                SELECT * FROM agent_sku_aliases
                WHERE normalized_text = ?
                ORDER BY confirm_count DESC, updated_at DESC
                LIMIT 1
                """,
                (norm,),
            ).fetchone()
            if row:
                return self._alias_row_to_dict(row)
            # Substring containment fallback (e.g. chat clause includes extra words/qty around a known alias)
            candidates = conn.execute(
                """
                SELECT * FROM agent_sku_aliases
                WHERE length(normalized_text) >= 4
                ORDER BY CASE WHEN customer_id = ? THEN 0 WHEN customer_id = '' THEN 1 ELSE 2 END,
                         length(normalized_text) DESC,
                         confirm_count DESC
                LIMIT 200
                """,
                (cust,),
            ).fetchall()
            for cand in candidates:
                if cand["normalized_text"] in norm:
                    return self._alias_row_to_dict(cand)
        return None

    def list_sku_aliases(self, customer_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if customer_id:
                rows = conn.execute(
                    """
                    SELECT * FROM agent_sku_aliases
                    WHERE customer_id = ? OR customer_id = ''
                    ORDER BY confirm_count DESC, updated_at DESC LIMIT ?
                    """,
                    (customer_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_sku_aliases ORDER BY confirm_count DESC, updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._alias_row_to_dict(r) for r in rows]

    def delete_sku_alias(self, alias_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM agent_sku_aliases WHERE id = ?", (alias_id,))
            return cur.rowcount > 0

    @staticmethod
    def _alias_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "customerId": row["customer_id"],
            "rawText": row["raw_text"],
            "normalizedText": row["normalized_text"],
            "productId": row["product_id"],
            "uom": row["uom"],
            "conversionFactor": row["conversion_factor"],
            "confirmCount": int(row["confirm_count"]),
            "lastConfirmedBy": row["last_confirmed_by"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    # --- Approval Packages (3-Mode Human-in-the-Loop) ---

    def save_approval_package(self, pkg: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_approval_packages (
                    quotation_id, approval_mode, require_manager_approval, stage,
                    ai_original_json, human_diff_json, advisory_json, decision_options_json,
                    selected_option_id, submitted_by, submitted_at, confirmed_by, confirmed_at,
                    reject_reason, export_pdf_path, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pkg["quotationId"],
                    int(pkg.get("approvalMode", 1)),
                    1 if pkg.get("requireManagerApproval", True) else 0,
                    pkg.get("stage", "draft"),
                    json.dumps(pkg.get("aiOriginal", {}), ensure_ascii=False),
                    json.dumps(pkg.get("humanDiff", []), ensure_ascii=False),
                    json.dumps(pkg.get("advisory", {}), ensure_ascii=False),
                    json.dumps(pkg.get("decisionOptions", []), ensure_ascii=False),
                    pkg.get("selectedOptionId", ""),
                    pkg.get("submittedBy", ""),
                    pkg.get("submittedAt", ""),
                    pkg.get("confirmedBy", ""),
                    pkg.get("confirmedAt", ""),
                    pkg.get("rejectReason", ""),
                    pkg.get("exportPdfPath", ""),
                    now,
                ),
            )
        return self.get_approval_package(pkg["quotationId"])  # type: ignore[return-value]

    def get_approval_package(self, quotation_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_approval_packages WHERE quotation_id = ? LIMIT 1",
                (quotation_id,),
            ).fetchone()
        return self._approval_row_to_dict(row) if row else None

    @staticmethod
    def _approval_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "quotationId": row["quotation_id"],
            "approvalMode": int(row["approval_mode"]),
            "requireManagerApproval": bool(row["require_manager_approval"]),
            "stage": row["stage"],
            "aiOriginal": json.loads(row["ai_original_json"]),
            "humanDiff": json.loads(row["human_diff_json"]),
            "advisory": json.loads(row["advisory_json"]),
            "decisionOptions": json.loads(row["decision_options_json"]),
            "selectedOptionId": row["selected_option_id"],
            "submittedBy": row["submitted_by"],
            "submittedAt": row["submitted_at"],
            "confirmedBy": row["confirmed_by"],
            "confirmedAt": row["confirmed_at"],
            "rejectReason": row["reject_reason"],
            "exportPdfPath": row["export_pdf_path"],
            "updatedAt": row["updated_at"],
        }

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

    # --- Customer Order Profiles (Multi-Format PO Parsing) ---

    def upsert_order_profile(self, profile: dict[str, Any], operator: str = "") -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM customer_order_profiles WHERE id = ?", (profile["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO customer_order_profiles (
                    id, customer_id, name, file_types_json, header_row_hint,
                    column_map_json, default_currency, default_language, notes,
                    updated_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile["id"],
                    profile["customerId"],
                    profile["name"],
                    json.dumps(profile.get("fileTypes", ["xlsx", "csv", "pdf", "txt"]), ensure_ascii=False),
                    int(profile.get("headerRowHint", 0)),
                    json.dumps(profile.get("columnMap", {}), ensure_ascii=False),
                    profile.get("defaultCurrency", "CNY"),
                    profile.get("defaultLanguage", "en"),
                    profile.get("notes", ""),
                    operator,
                    created_at,
                    now,
                ),
            )
        return self.get_order_profile(profile["id"])  # type: ignore[return-value]

    def get_order_profile(self, profile_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM customer_order_profiles WHERE id = ? LIMIT 1", (profile_id,)
            ).fetchone()
        return self._profile_row_to_dict(row) if row else None

    def list_order_profiles(self, customer_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if customer_id:
                rows = conn.execute(
                    "SELECT * FROM customer_order_profiles WHERE customer_id = ? ORDER BY updated_at DESC",
                    (customer_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM customer_order_profiles ORDER BY updated_at DESC"
                ).fetchall()
        return [self._profile_row_to_dict(r) for r in rows]

    def delete_order_profile(self, profile_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM customer_order_profiles WHERE id = ?", (profile_id,))
            return cur.rowcount > 0

    @staticmethod
    def _profile_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "customerId": row["customer_id"],
            "name": row["name"],
            "fileTypes": json.loads(row["file_types_json"]),
            "headerRowHint": int(row["header_row_hint"]),
            "columnMap": json.loads(row["column_map_json"]),
            "defaultCurrency": row["default_currency"],
            "defaultLanguage": row["default_language"],
            "notes": row["notes"],
            "updatedBy": row["updated_by"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    # --- Sales Orders & Purchase Orders ---

    def save_order_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM agent_order_records WHERE id = ?", (rec["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_order_records (
                    id, order_type, erp_order_id, partner_id, partner_name, external_po_no,
                    currency, approval_mode, status, parse_mode, profile_id,
                    source_filename, source_attachment_path, source_message, payload_json,
                    export_xlsx_path, export_pdf_path, created_by, submitted_by,
                    confirmed_by, confirmed_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["orderType"],
                    rec["erpOrderId"],
                    rec["partnerId"],
                    rec["partnerName"],
                    rec.get("externalPoNo", ""),
                    rec.get("currency", "CNY"),
                    int(rec.get("approvalMode", 2)),
                    rec["status"],
                    rec.get("parseMode", "rule_fallback"),
                    rec.get("profileId", ""),
                    rec.get("sourceFilename", ""),
                    rec.get("sourceAttachmentPath", ""),
                    rec.get("sourceMessage", ""),
                    json.dumps(rec["payload"], ensure_ascii=False),
                    rec.get("exportXlsxPath", ""),
                    rec.get("exportPdfPath", ""),
                    rec["createdBy"],
                    rec.get("submittedBy", ""),
                    rec.get("confirmedBy", ""),
                    rec.get("confirmedAt", ""),
                    created_at,
                    now,
                ),
            )
        return self.get_order_record(rec["id"])  # type: ignore[return-value]

    def get_order_record(self, order_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_order_records WHERE id = ? OR erp_order_id = ? LIMIT 1",
                (order_id, order_id),
            ).fetchone()
        return self._order_row_to_dict(row) if row else None

    def list_order_records(self, order_type: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if order_type:
                rows = conn.execute(
                    "SELECT * FROM agent_order_records WHERE order_type = ? ORDER BY updated_at DESC LIMIT ?",
                    (order_type, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_order_records ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._order_row_to_dict(r) for r in rows]

    @staticmethod
    def _order_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "orderType": row["order_type"],
            "erpOrderId": row["erp_order_id"],
            "partnerId": row["partner_id"],
            "partnerName": row["partner_name"],
            "externalPoNo": row["external_po_no"],
            "currency": row["currency"],
            "approvalMode": int(row["approval_mode"]),
            "status": row["status"],
            "parseMode": row["parse_mode"],
            "profileId": row["profile_id"],
            "sourceFilename": row["source_filename"],
            "sourceAttachmentPath": row["source_attachment_path"],
            "sourceMessage": row["source_message"],
            "payload": json.loads(row["payload_json"]),
            "exportXlsxPath": row["export_xlsx_path"],
            "exportPdfPath": row["export_pdf_path"],
            "createdBy": row["created_by"],
            "submittedBy": row["submitted_by"],
            "confirmedBy": row["confirmed_by"],
            "confirmedAt": row["confirmed_at"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def save_order_approval_package(self, pkg: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_order_approval_packages (
                    order_id, order_type, approval_mode, require_manager_approval, stage,
                    ai_original_json, human_diff_json, advisory_json, decision_options_json,
                    selected_option_id, submitted_by, submitted_at, confirmed_by, confirmed_at,
                    reject_reason, amendment_history_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pkg["orderId"],
                    pkg["orderType"],
                    int(pkg.get("approvalMode", 2)),
                    1 if pkg.get("requireManagerApproval", True) else 0,
                    pkg.get("stage", "draft"),
                    json.dumps(pkg.get("aiOriginal", {}), ensure_ascii=False),
                    json.dumps(pkg.get("humanDiff", []), ensure_ascii=False),
                    json.dumps(pkg.get("advisory", {}), ensure_ascii=False),
                    json.dumps(pkg.get("decisionOptions", []), ensure_ascii=False),
                    pkg.get("selectedOptionId", ""),
                    pkg.get("submittedBy", ""),
                    pkg.get("submittedAt", ""),
                    pkg.get("confirmedBy", ""),
                    pkg.get("confirmedAt", ""),
                    pkg.get("rejectReason", ""),
                    json.dumps(pkg.get("amendmentHistory", []), ensure_ascii=False),
                    now,
                ),
            )
        return self.get_order_approval_package(pkg["orderId"])  # type: ignore[return-value]

    def get_order_approval_package(self, order_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_order_approval_packages WHERE order_id = ? LIMIT 1",
                (order_id,),
            ).fetchone()
        return self._order_pkg_row_to_dict(row) if row else None

    @staticmethod
    def _order_pkg_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "orderId": row["order_id"],
            "orderType": row["order_type"],
            "approvalMode": int(row["approval_mode"]),
            "requireManagerApproval": bool(row["require_manager_approval"]),
            "stage": row["stage"],
            "aiOriginal": json.loads(row["ai_original_json"]),
            "humanDiff": json.loads(row["human_diff_json"]),
            "advisory": json.loads(row["advisory_json"]),
            "decisionOptions": json.loads(row["decision_options_json"]),
            "selectedOptionId": row["selected_option_id"],
            "submittedBy": row["submitted_by"],
            "submittedAt": row["submitted_at"],
            "confirmedBy": row["confirmed_by"],
            "confirmedAt": row["confirmed_at"],
            "rejectReason": row["reject_reason"],
            "amendmentHistory": json.loads(row["amendment_history_json"]),
            "updatedAt": row["updated_at"],
        }
