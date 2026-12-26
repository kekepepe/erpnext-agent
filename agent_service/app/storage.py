"""SQLite storage for Agent-side state (strictly decoupled from ERP accounting DB)."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .agent.audit import policy_change, sanitized
from .auth import get_current_actor_context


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
                CREATE TABLE IF NOT EXISTS agent_connector_tokens (
                    token_id TEXT PRIMARY KEY, token_prefix TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
                    owner_operator TEXT NOT NULL, owner_display_name TEXT, name TEXT NOT NULL, client_hint TEXT,
                    erp_mode TEXT NOT NULL, scope_json TEXT NOT NULL, encrypted_erp_cred TEXT,
                    status TEXT NOT NULL, expires_at TEXT NOT NULL, last_used_at TEXT, created_at TEXT NOT NULL,
                    revoked_at TEXT, revoked_by TEXT
                );
                CREATE TABLE IF NOT EXISTS agent_connector_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, audit_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL,
                    token_id TEXT, token_name TEXT, owner_operator TEXT, protocol TEXT, method TEXT, tool_id TEXT,
                    client_name TEXT, status TEXT, http_status INTEGER, summary TEXT, arguments_json TEXT,
                    confirmation_id TEXT, duration_ms INTEGER
                );
                CREATE INDEX IF NOT EXISTS connector_audit_owner ON agent_connector_audit_logs(owner_operator,id);
                CREATE TABLE IF NOT EXISTS agent_sessions (
                    session_id TEXT PRIMARY KEY, site_id TEXT NOT NULL, company_id TEXT NOT NULL,
                    owner_operator TEXT NOT NULL, access_json TEXT NOT NULL,
                    detail_json TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS agent_sessions_owner
                    ON agent_sessions(site_id, company_id, owner_operator, updated_at);
                CREATE TABLE IF NOT EXISTS agent_session_attachments (
                    attachment_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES agent_sessions,
                    metadata_json TEXT NOT NULL, content BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_session_results (
                    result_ref TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES agent_sessions,
                    run_id TEXT NOT NULL, tool_id TEXT NOT NULL, result_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_runs (
                    run_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES agent_sessions,
                    status TEXT NOT NULL, detail_json TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS agent_one_active_run
                    ON agent_runs(session_id) WHERE status = 'running';
                CREATE TABLE IF NOT EXISTS agent_run_events (
                    run_id TEXT NOT NULL REFERENCES agent_runs, seq INTEGER NOT NULL,
                    event_json TEXT NOT NULL, PRIMARY KEY(run_id, seq)
                );
                CREATE TABLE IF NOT EXISTS agent_confirmations (
                    confirmation_id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES agent_sessions,
                    run_id TEXT NOT NULL UNIQUE REFERENCES agent_runs, owner_operator TEXT NOT NULL,
                    action TEXT NOT NULL, doc_type TEXT NOT NULL, target_doc_id TEXT, target_version TEXT,
                    draft_ref TEXT NOT NULL, draft_version INTEGER NOT NULL, content_digest TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE, status TEXT NOT NULL, expires_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL, diff_json TEXT NOT NULL, impact_summary TEXT NOT NULL,
                    result_doc_id TEXT, result_version TEXT, read_back_verified INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, response_json TEXT, external_ref TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS agent_one_pending_confirmation
                    ON agent_confirmations(session_id) WHERE status IN ('pending', 'executing');
                CREATE UNIQUE INDEX IF NOT EXISTS agent_purchase_external
                    ON agent_confirmations(external_ref)
                    WHERE status IN ('executing', 'executed', 'pending_verification') AND external_ref IS NOT NULL;
                CREATE TABLE IF NOT EXISTS agent_permission_policies (
                    role TEXT PRIMARY KEY, policy_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_permission_audit_logs (
                    policy_version INTEGER PRIMARY KEY, entry_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_export_files (
                    filename TEXT PRIMARY KEY, operator TEXT NOT NULL, allowed_roles TEXT NOT NULL,
                    doc_types TEXT NOT NULL, scope_json TEXT NOT NULL, created_at TEXT NOT NULL
                );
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

                CREATE TABLE IF NOT EXISTS sales_order_backorders (
                    id TEXT PRIMARY KEY,
                    sales_order_id TEXT NOT NULL,
                    order_date TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    english_name TEXT NOT NULL DEFAULT '',
                    specification TEXT NOT NULL DEFAULT '',
                    uom TEXT NOT NULL DEFAULT '件',
                    ordered_qty TEXT NOT NULL,
                    shipped_qty TEXT NOT NULL DEFAULT '0',
                    backorder_qty TEXT NOT NULL,
                    cancelled_qty TEXT NOT NULL DEFAULT '0',
                    status TEXT NOT NULL DEFAULT 'waiting_restock',
                    shortage_reason TEXT NOT NULL DEFAULT '仓库现货不足，准备后续补货再发',
                    expected_reship_date TEXT NOT NULL DEFAULT '',
                    linked_po_id TEXT NOT NULL DEFAULT '',
                    updated_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(sales_order_id, product_id)
                );

                CREATE TABLE IF NOT EXISTS order_shipments (
                    id TEXT PRIMARY KEY,
                    sales_order_id TEXT NOT NULL,
                    batch_no INTEGER NOT NULL DEFAULT 1,
                    shipment_type TEXT NOT NULL DEFAULT 'partial_initial',
                    ship_date TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    items_json TEXT NOT NULL,
                    packing_list_xlsx_path TEXT NOT NULL DEFAULT '',
                    packing_list_pdf_path TEXT NOT NULL DEFAULT '',
                    remark TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS shipment_parcels (
                    id TEXT PRIMARY KEY,
                    sales_order_id TEXT NOT NULL,
                    shipment_id TEXT NOT NULL DEFAULT '',
                    carrier_name TEXT NOT NULL,
                    tracking_no TEXT NOT NULL,
                    parcel_seq TEXT NOT NULL DEFAULT '1/1',
                    packed_items_summary TEXT NOT NULL DEFAULT '',
                    shipping_fee TEXT NOT NULL DEFAULT '0.00',
                    shipped_at TEXT NOT NULL,
                    remark TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_shipment_parcels_tracking ON shipment_parcels(tracking_no);
                CREATE INDEX IF NOT EXISTS idx_shipment_parcels_so ON shipment_parcels(sales_order_id);

                CREATE TABLE IF NOT EXISTS after_sales_records (
                    id TEXT PRIMARY KEY,
                    sales_order_id TEXT NOT NULL,
                    original_shipment_id TEXT NOT NULL DEFAULT '',
                    record_type TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    quantity TEXT NOT NULL,
                    uom TEXT NOT NULL DEFAULT '件',
                    reason TEXT NOT NULL DEFAULT '',
                    carrier_name TEXT NOT NULL DEFAULT '',
                    tracking_no TEXT NOT NULL DEFAULT '',
                    operator TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_screenshot_purchases (
                    id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    external_order_no TEXT NOT NULL,
                    shop_name TEXT NOT NULL DEFAULT '',
                    supplier_id TEXT NOT NULL DEFAULT 'SUP-TAOBAO',
                    order_time TEXT NOT NULL DEFAULT '',
                    carrier_name TEXT NOT NULL DEFAULT '',
                    tracking_no TEXT NOT NULL DEFAULT '',
                    subtotal_amount TEXT NOT NULL DEFAULT '0.00',
                    freight_amount TEXT NOT NULL DEFAULT '0.00',
                    discount_amount TEXT NOT NULL DEFAULT '0.00',
                    paid_amount TEXT NOT NULL DEFAULT '0.00',
                    math_balanced INTEGER NOT NULL DEFAULT 1,
                    math_diff TEXT NOT NULL DEFAULT '0.00',
                    math_warning TEXT NOT NULL DEFAULT '',
                    parse_track TEXT NOT NULL DEFAULT 'local_ocr_rule',
                    ocr_text TEXT NOT NULL DEFAULT '',
                    image_filename TEXT NOT NULL DEFAULT '',
                    image_path TEXT NOT NULL DEFAULT '',
                    target_mode TEXT NOT NULL DEFAULT 'po_and_receipt',
                    status TEXT NOT NULL DEFAULT 'draft',
                    approval_mode INTEGER NOT NULL DEFAULT 2,
                    lines_json TEXT NOT NULL DEFAULT '[]',
                    linked_po_id TEXT NOT NULL DEFAULT '',
                    receipt_id TEXT NOT NULL DEFAULT '',
                    woken_backorders_json TEXT NOT NULL DEFAULT '[]',
                    created_by TEXT NOT NULL DEFAULT '',
                    submitted_by TEXT NOT NULL DEFAULT '',
                    confirmed_by TEXT NOT NULL DEFAULT '',
                    confirmed_at TEXT NOT NULL DEFAULT '',
                    reject_reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(platform, external_order_no)
                );

                CREATE TABLE IF NOT EXISTS agent_wakeup_todos (
                    id TEXT PRIMARY KEY,
                    backorder_id TEXT NOT NULL,
                    sales_order_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    backorder_qty TEXT NOT NULL,
                    restocked_qty TEXT NOT NULL,
                    source_receipt_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_alerts (
                    id TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    severity TEXT NOT NULL DEFAULT 'warning',
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    target_role TEXT NOT NULL DEFAULT 'purchase_clerk',
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    snoozed_until TEXT NOT NULL DEFAULT '',
                    snooze_reason TEXT NOT NULL DEFAULT '',
                    resolved_reason TEXT NOT NULL DEFAULT '',
                    resolved_by TEXT NOT NULL DEFAULT '',
                    resolved_at TEXT NOT NULL DEFAULT '',
                    linked_action_id TEXT NOT NULL DEFAULT '',
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    first_detected_at TEXT NOT NULL,
                    last_detected_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_alerts_status ON agent_alerts(status);
                CREATE INDEX IF NOT EXISTS idx_agent_alerts_cat ON agent_alerts(category);

                CREATE TABLE IF NOT EXISTS agent_unmatched_intents (
                    id TEXT PRIMARY KEY,
                    operator TEXT NOT NULL,
                    role TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    feedback_history_json TEXT NOT NULL DEFAULT '[]',
                    cluster_key TEXT NOT NULL DEFAULT 'adhoc',
                    status TEXT NOT NULL DEFAULT 'planned',
                    plan_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_unmatched_cluster ON agent_unmatched_intents(cluster_key);

                CREATE TABLE IF NOT EXISTS agent_execution_traces (
                    id TEXT PRIMARY KEY,
                    intent_id TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    role TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    cluster_key TEXT NOT NULL,
                    tool_sequence_json TEXT NOT NULL,
                    slots_json TEXT NOT NULL DEFAULT '{}',
                    result_summary TEXT NOT NULL DEFAULT '',
                    positive_feedback INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_traces_cluster ON agent_execution_traces(cluster_key);

                CREATE TABLE IF NOT EXISTS agent_personal_shortcuts (
                    id TEXT PRIMARY KEY,
                    owner_operator TEXT NOT NULL,
                    title TEXT NOT NULL,
                    prompt_template TEXT NOT NULL,
                    tool_sequence_json TEXT NOT NULL DEFAULT '[]',
                    plan_template_json TEXT NOT NULL DEFAULT '{}',
                    use_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_shortcuts_owner ON agent_personal_shortcuts(owner_operator);

                CREATE TABLE IF NOT EXISTS agent_workflow_candidates (
                    id TEXT PRIMARY KEY,
                    cluster_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    trigger_keywords_json TEXT NOT NULL DEFAULT '[]',
                    sample_prompt TEXT NOT NULL DEFAULT '',
                    tool_sequence_json TEXT NOT NULL DEFAULT '[]',
                    step_templates_json TEXT NOT NULL DEFAULT '[]',
                    evidence_json TEXT NOT NULL DEFAULT '{}',
                    sandbox_check_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending_boss',
                    review_note TEXT NOT NULL DEFAULT '',
                    reviewed_by TEXT NOT NULL DEFAULT '',
                    reviewed_at TEXT NOT NULL DEFAULT '',
                    promoted_workflow_id TEXT NOT NULL DEFAULT '',
                    report_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_wf_candidates_status ON agent_workflow_candidates(status);
                CREATE INDEX IF NOT EXISTS idx_wf_candidates_cluster ON agent_workflow_candidates(cluster_key);

                CREATE TABLE IF NOT EXISTS agent_evolved_workflows (
                    id TEXT PRIMARY KEY,
                    cluster_key TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '自进化工作流',
                    description TEXT NOT NULL,
                    trigger_keywords_json TEXT NOT NULL DEFAULT '[]',
                    sample_prompt TEXT NOT NULL DEFAULT '',
                    tool_sequence_json TEXT NOT NULL DEFAULT '[]',
                    step_templates_json TEXT NOT NULL DEFAULT '[]',
                    allowed_roles_json TEXT NOT NULL DEFAULT '[]',
                    version INTEGER NOT NULL DEFAULT 1,
                    previous_versions_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    approved_by TEXT NOT NULL DEFAULT '',
                    approved_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_evolved_wf_status ON agent_evolved_workflows(status);

                CREATE TABLE IF NOT EXISTS agent_reflection_reports (
                    id TEXT PRIMARY KEY,
                    trigger_mode TEXT NOT NULL DEFAULT 'sunday_schedule',
                    window_start TEXT NOT NULL,
                    window_end TEXT NOT NULL,
                    traces_scanned INTEGER NOT NULL DEFAULT 0,
                    clusters_evaluated INTEGER NOT NULL DEFAULT 0,
                    proposals_generated INTEGER NOT NULL DEFAULT 0,
                    silent_week INTEGER NOT NULL DEFAULT 1,
                    summary TEXT NOT NULL DEFAULT '',
                    details_json TEXT NOT NULL DEFAULT '{}',
                    triggered_by TEXT NOT NULL DEFAULT 'system_sunday_cron',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_ignored_clusters (
                    cluster_key TEXT PRIMARY KEY,
                    reason TEXT NOT NULL DEFAULT '',
                    ignored_by TEXT NOT NULL DEFAULT '',
                    ignored_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_computer_use_tasks (
                    id TEXT PRIMARY KEY,
                    operator TEXT NOT NULL,
                    role TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    target_url TEXT NOT NULL,
                    target_host TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'planned',
                    confirmation_token TEXT NOT NULL DEFAULT '',
                    policy_json TEXT NOT NULL DEFAULT '{}',
                    aria_tree_json TEXT NOT NULL DEFAULT '[]',
                    steps_json TEXT NOT NULL DEFAULT '[]',
                    snapshots_json TEXT NOT NULL DEFAULT '[]',
                    artifacts_json TEXT NOT NULL DEFAULT '[]',
                    audit_summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_cu_tasks_operator ON agent_computer_use_tasks(operator);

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
        if not (get_current_actor_context() or {}).get("_allowSanitizedLlm", True):
            return None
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

    @staticmethod
    def _quotation_version(value):
        # Synthetic revisions are integers. ERPNext uses the Frappe modified timestamp.
        raw = str(value or "").strip()
        if raw.isdecimal():
            return ("revision", int(raw))
        try:
            stamp = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(timezone.utc).replace(tzinfo=None)
        return ("modified", stamp)

    _QUOTATION_SYNC_PAYLOAD_KEYS = frozenset(
        {"docstatus", "status", "erpStatus", "validTill", "isCancelled", "isExpired", "isEffective", "warning", "erpStatusVersion"}
    )

    def sync_quotation_status_fields(
        self,
        record_id: str,
        status_fields: dict[str, Any],
        *,
        sync_status: str | None = None,
        expected_payload: dict[str, Any] | None = None,
        expected_status: str | None = None,
        expected_stage: str | None = None,
    ) -> dict[str, Any] | None:
        """Merge status only. Reject stale replies while holding the same lock as the stage update."""
        filtered = {k: v for k, v in status_fields.items() if k in self._QUOTATION_SYNC_PAYLOAD_KEYS}
        if not filtered and sync_status is None:
            return self.get_quotation_record(record_id)
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT id, erp_quotation_id, status, payload_json FROM agent_quotation_records WHERE id = ? OR erp_quotation_id = ? LIMIT 1",
                (record_id, record_id),
            ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["payload_json"])
            if expected_payload is not None:
                # Reject a racing status/edit even when updated_at has only second precision.
                keys = self._QUOTATION_SYNC_PAYLOAD_KEYS | {"revision", "version", "modified"}
                if expected_status is not None and row["status"] != expected_status:
                    return None
                if any(payload.get(k) != expected_payload.get(k) for k in keys):
                    return None
                incoming = self._quotation_version(filtered.get("erpStatusVersion"))
                versions = [self._quotation_version(payload.get(k)) for k in
                            ("revision", "version", "modified", "erpStatusVersion")]
                known = [v for v in versions if v is not None]
                if known:
                    comparable = [v for v in known if incoming and v[0] == incoming[0]]
                    if not comparable or max(comparable) > incoming:
                        return None
                if expected_stage is not None:
                    pkg = conn.execute(
                        "SELECT stage FROM agent_approval_packages WHERE quotation_id = ?", (row["erp_quotation_id"],)
                    ).fetchone()
                    if not pkg or pkg["stage"] != expected_stage:
                        return None
                    if sync_status and sync_status != expected_stage:
                        conn.execute(
                            "UPDATE agent_approval_packages SET stage = ?, updated_at = ? WHERE quotation_id = ?",
                            (sync_status, now, row["erp_quotation_id"]),
                        )
            changed = False
            for k, v in filtered.items():
                if payload.get(k) != v:
                    payload[k] = v
                    changed = True
            new_status = sync_status if sync_status is not None else row["status"]
            if new_status != row["status"]:
                changed = True
            if changed:
                conn.execute(
                    "UPDATE agent_quotation_records SET status = ?, payload_json = ?, updated_at = ? WHERE id = ?",
                    (new_status, json.dumps(payload, ensure_ascii=False), now, row["id"]),
                )
        return self.get_quotation_record(row["id"])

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

    def permission_snapshot(self, *, history=False):
        with self._connect() as conn:
            conn.execute("BEGIN")
            version = conn.execute("SELECT COALESCE(MAX(policy_version), 1) FROM agent_permission_audit_logs").fetchone()[0]
            policies = {row[0]: json.loads(row[1]) for row in conn.execute("SELECT role, policy_json FROM agent_permission_policies")}
            logs = [json.loads(row[0]) for row in conn.execute(
                "SELECT entry_json FROM agent_permission_audit_logs ORDER BY policy_version DESC LIMIT 100"
            )] if history else []
        return version, policies, logs

    def update_permission_policy(self, actor, role, defaults, patch, note):
        # Serialize read-modify-write, including the version and its matching audit entry.
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT policy_json FROM agent_permission_policies WHERE role=?", (role,)).fetchone()
            before = json.loads(row[0]) if row else defaults
            after = {**before, **patch}
            version = conn.execute("SELECT COALESCE(MAX(policy_version), 1)+1 FROM agent_permission_audit_logs").fetchone()[0]
            entry = policy_change(actor, role, version, before, after, note, utc_now_iso())
            conn.execute("INSERT OR REPLACE INTO agent_permission_policies VALUES (?, ?)", (role, json.dumps(after)))
            conn.execute("INSERT INTO agent_permission_audit_logs VALUES (?, ?)", (version, json.dumps(entry)))
        return {"policyVersion": version, "rolePolicy": after, "changeLog": entry}

    def register_export(self, filename, operator, roles, doc_types, scope):
        with self._connect() as conn:
            conn.execute("INSERT INTO agent_export_files VALUES (?, ?, ?, ?, ?, ?)",
                         (filename, operator, json.dumps(sorted(roles)), json.dumps(doc_types),
                          json.dumps(scope), utc_now_iso()))

            if scope.get("exportId"):
                key = (scope["sessionId"], scope["resultRef"])
                row = conn.execute("SELECT result_json FROM agent_session_results WHERE session_id=? AND result_ref=?",
                                   key).fetchone()
                if not row:
                    raise ValueError("Missing source table")
                stored = json.loads(row[0])
                meta = {k: v for k, v in scope.items() if k not in ("sessionId", "ownerOperator", "fields", "policyVersion")}
                stored["data"]["exports"].append(meta)
                conn.execute("UPDATE agent_session_results SET result_json=? WHERE session_id=? AND result_ref=?",
                             (json.dumps(stored), *key))

    def result_export(self, export_id):
        # Opaque server-generated IDs are the only download keys. Legacy DYN- files stay separate.
        if not re.fullmatch(r"exp_[0-9a-f]{32}", export_id):
            return None
        for ext in ("xlsx", "pdf"):
            name = f"{export_id}.{ext}"
            record = self.get_export(name)
            if record and record["scope"].get("exportId") == export_id:
                return {**record, "filename": name}
        return None

    def get_export(self, filename):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_export_files WHERE filename=?", (filename,)).fetchone()
        if row:
            return {"operator": row["operator"], "allowedRoles": json.loads(row["allowed_roles"]),
                    "docTypes": json.loads(row["doc_types"]), "scope": json.loads(row["scope_json"])}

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
                    json.dumps(sanitized(detail or {}, (get_current_actor_context() or {}).get("_blockedFields", ())), ensure_ascii=False),
                    utc_now_iso(),
                ),
            )

    def list_audit_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        actor = get_current_actor_context() or {}
        operator = None if actor.get("isAdmin") else actor.get("operator")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_audit_logs WHERE (? IS NULL OR operator = ?) ORDER BY id DESC LIMIT ?",
                (operator, operator, limit),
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
                "detail": sanitized(json.loads(r["detail_json"]), actor.get("_blockedFields", ())),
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

    # --- Batch 4: Backorder Pool, Shipments, Multi-Tracking Parcels & After-Sales ---

    def upsert_backorder(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id, created_at FROM sales_order_backorders WHERE sales_order_id = ? AND product_id = ? LIMIT 1",
                (rec["salesOrderId"], rec["productId"]),
            ).fetchone()
            bid = existing["id"] if existing else rec["id"]
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO sales_order_backorders (
                    id, sales_order_id, order_date, customer_id, customer_name,
                    product_id, product_name, english_name, specification, uom,
                    ordered_qty, shipped_qty, backorder_qty, cancelled_qty,
                    status, shortage_reason, expected_reship_date, linked_po_id,
                    updated_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bid,
                    rec["salesOrderId"],
                    rec["orderDate"],
                    rec["customerId"],
                    rec["customerName"],
                    rec["productId"],
                    rec["productName"],
                    rec.get("englishName", ""),
                    rec.get("specification", ""),
                    rec.get("uom", "件"),
                    str(rec["orderedQty"]),
                    str(rec.get("shippedQty", "0")),
                    str(rec["backorderQty"]),
                    str(rec.get("cancelledQty", "0")),
                    rec.get("status", "waiting_restock"),
                    rec.get("shortageReason", "仓库现货不足，准备后续补货再发"),
                    rec.get("expectedReshipDate", ""),
                    rec.get("linkedPoId", ""),
                    rec.get("updatedBy", ""),
                    created_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM sales_order_backorders WHERE id = ?", (bid,)).fetchone()
        return self._backorder_row_to_dict(row)  # type: ignore[arg-type]

    def get_backorder(self, backorder_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sales_order_backorders WHERE id = ? LIMIT 1", (backorder_id,)).fetchone()
        return self._backorder_row_to_dict(row) if row else None

    def query_backorders(
        self,
        *,
        sales_order_id: str | None = None,
        customer_id: str | None = None,
        order_date: str | None = None,
        month_day: str | None = None,
        product_id: str | None = None,
        only_open: bool = False,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if sales_order_id:
            clauses.append("sales_order_id = ?")
            params.append(sales_order_id)
        if customer_id:
            clauses.append("(customer_id = ? OR customer_name LIKE ?)")
            params.extend([customer_id, f"%{customer_id}%"])
        if order_date:
            clauses.append("order_date = ?")
            params.append(order_date)
        if month_day:
            clauses.append("order_date LIKE ?")
            params.append(f"%-{month_day}")
        if product_id:
            clauses.append("product_id = ?")
            params.append(product_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if only_open:
            clauses.append("status IN ('waiting_restock', 'po_in_transit', 'ready_to_reship')")

        sql = f"SELECT * FROM sales_order_backorders WHERE {' AND '.join(clauses)} ORDER BY order_date DESC, updated_at DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._backorder_row_to_dict(r) for r in rows]

    @staticmethod
    def _backorder_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "salesOrderId": row["sales_order_id"],
            "orderDate": row["order_date"],
            "customerId": row["customer_id"],
            "customerName": row["customer_name"],
            "productId": row["product_id"],
            "productName": row["product_name"],
            "englishName": row["english_name"],
            "specification": row["specification"],
            "uom": row["uom"],
            "orderedQty": row["ordered_qty"],
            "shippedQty": row["shipped_qty"],
            "backorderQty": row["backorder_qty"],
            "cancelledQty": row["cancelled_qty"],
            "status": row["status"],
            "shortageReason": row["shortage_reason"],
            "expectedReshipDate": row["expected_reship_date"],
            "linkedPoId": row["linked_po_id"],
            "updatedBy": row["updated_by"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def save_shipment(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO order_shipments (
                    id, sales_order_id, batch_no, shipment_type, ship_date, operator,
                    items_json, packing_list_xlsx_path, packing_list_pdf_path, remark, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["salesOrderId"],
                    int(rec.get("batchNo", 1)),
                    rec.get("shipmentType", "partial_initial"),
                    rec["shipDate"],
                    rec["operator"],
                    json.dumps(rec.get("items", []), ensure_ascii=False),
                    rec.get("packingListXlsxPath", ""),
                    rec.get("packingListPdfPath", ""),
                    rec.get("remark", ""),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM order_shipments WHERE id = ?", (rec["id"],)).fetchone()
        return self._shipment_row_to_dict(row)  # type: ignore[arg-type]

    def list_shipments(self, sales_order_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if sales_order_id:
                rows = conn.execute(
                    "SELECT * FROM order_shipments WHERE sales_order_id = ? ORDER BY batch_no ASC, created_at ASC",
                    (sales_order_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM order_shipments ORDER BY created_at DESC LIMIT 100").fetchall()
        return [self._shipment_row_to_dict(r) for r in rows]

    def get_shipment(self, shipment_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM order_shipments WHERE id = ? LIMIT 1", (shipment_id,)).fetchone()
        return self._shipment_row_to_dict(row) if row else None

    @staticmethod
    def _shipment_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "salesOrderId": row["sales_order_id"],
            "batchNo": int(row["batch_no"]),
            "shipmentType": row["shipment_type"],
            "shipDate": row["ship_date"],
            "operator": row["operator"],
            "items": json.loads(row["items_json"]),
            "packingListXlsxPath": row["packing_list_xlsx_path"],
            "packingListPdfPath": row["packing_list_pdf_path"],
            "remark": row["remark"],
            "createdAt": row["created_at"],
        }

    def add_parcel(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO shipment_parcels (
                    id, sales_order_id, shipment_id, carrier_name, tracking_no,
                    parcel_seq, packed_items_summary, shipping_fee, shipped_at,
                    remark, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["salesOrderId"],
                    rec.get("shipmentId", ""),
                    rec["carrierName"],
                    rec["trackingNo"].strip(),
                    rec.get("parcelSeq", "1/1"),
                    rec.get("packedItemsSummary", ""),
                    str(rec.get("shippingFee", "0.00")),
                    rec.get("shippedAt", now[:10]),
                    rec.get("remark", ""),
                    rec.get("createdBy", ""),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM shipment_parcels WHERE id = ?", (rec["id"],)).fetchone()
        return self._parcel_row_to_dict(row)  # type: ignore[arg-type]

    def list_parcels(self, *, sales_order_id: str | None = None, tracking_no: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if tracking_no:
                needle = tracking_no.strip()
                rows = conn.execute(
                    "SELECT * FROM shipment_parcels WHERE UPPER(tracking_no) = UPPER(?) OR tracking_no LIKE ? ORDER BY created_at DESC",
                    (needle, f"%{needle}%"),
                ).fetchall()
            elif sales_order_id:
                rows = conn.execute(
                    "SELECT * FROM shipment_parcels WHERE sales_order_id = ? ORDER BY created_at ASC",
                    (sales_order_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM shipment_parcels ORDER BY created_at DESC LIMIT 100").fetchall()
        return [self._parcel_row_to_dict(r) for r in rows]

    def delete_parcel(self, parcel_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM shipment_parcels WHERE id = ?", (parcel_id,))
            return cur.rowcount > 0

    @staticmethod
    def _parcel_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "salesOrderId": row["sales_order_id"],
            "shipmentId": row["shipment_id"],
            "carrierName": row["carrier_name"],
            "trackingNo": row["tracking_no"],
            "parcelSeq": row["parcel_seq"],
            "packedItemsSummary": row["packed_items_summary"],
            "shippingFee": row["shipping_fee"],
            "shippedAt": row["shipped_at"],
            "remark": row["remark"],
            "createdBy": row["created_by"],
            "createdAt": row["created_at"],
        }

    def add_after_sales_record(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO after_sales_records (
                    id, sales_order_id, original_shipment_id, record_type,
                    product_id, product_name, quantity, uom, reason,
                    carrier_name, tracking_no, operator, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["salesOrderId"],
                    rec.get("originalShipmentId", ""),
                    rec["recordType"],
                    rec["productId"],
                    rec["productName"],
                    str(rec["quantity"]),
                    rec.get("uom", "件"),
                    rec.get("reason", ""),
                    rec.get("carrierName", ""),
                    rec.get("trackingNo", ""),
                    rec["operator"],
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM after_sales_records WHERE id = ?", (rec["id"],)).fetchone()
        return self._after_sales_row_to_dict(row)  # type: ignore[arg-type]

    def list_after_sales_records(self, sales_order_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if sales_order_id:
                rows = conn.execute(
                    "SELECT * FROM after_sales_records WHERE sales_order_id = ? ORDER BY created_at DESC",
                    (sales_order_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM after_sales_records ORDER BY created_at DESC LIMIT 100").fetchall()
        return [self._after_sales_row_to_dict(r) for r in rows]

    @staticmethod
    def _after_sales_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "salesOrderId": row["sales_order_id"],
            "originalShipmentId": row["original_shipment_id"],
            "recordType": row["record_type"],
            "productId": row["product_id"],
            "productName": row["product_name"],
            "quantity": row["quantity"],
            "uom": row["uom"],
            "reason": row["reason"],
            "carrierName": row["carrier_name"],
            "trackingNo": row["tracking_no"],
            "operator": row["operator"],
            "createdAt": row["created_at"],
        }

    # --- Batch 5: Taobao / E-Commerce Screenshot Purchases & Backorder Wakeup Todos ---

    def find_screenshot_by_external_order(self, platform: str, external_order_no: str) -> dict[str, Any] | None:
        if not external_order_no.strip():
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM agent_screenshot_purchases
                WHERE LOWER(platform) = LOWER(?) AND UPPER(external_order_no) = UPPER(?)
                LIMIT 1
                """,
                (platform.strip(), external_order_no.strip()),
            ).fetchone()
        return self._screenshot_row_to_dict(row) if row else None

    def save_screenshot_purchase(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM agent_screenshot_purchases WHERE id = ?", (rec["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_screenshot_purchases (
                    id, platform, external_order_no, shop_name, supplier_id, order_time,
                    carrier_name, tracking_no, subtotal_amount, freight_amount, discount_amount,
                    paid_amount, math_balanced, math_diff, math_warning, parse_track, ocr_text,
                    image_filename, image_path, target_mode, status, approval_mode, lines_json,
                    linked_po_id, receipt_id, woken_backorders_json, created_by, submitted_by,
                    confirmed_by, confirmed_at, reject_reason, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["platform"],
                    rec["externalOrderNo"],
                    rec.get("shopName", ""),
                    rec.get("supplierId", "SUP-TAOBAO"),
                    rec.get("orderTime", ""),
                    rec.get("carrierName", ""),
                    rec.get("trackingNo", ""),
                    str(rec.get("subtotalAmount", "0.00")),
                    str(rec.get("freightAmount", "0.00")),
                    str(rec.get("discountAmount", "0.00")),
                    str(rec.get("paidAmount", "0.00")),
                    1 if rec.get("mathBalanced", True) else 0,
                    str(rec.get("mathDiff", "0.00")),
                    rec.get("mathWarning", ""),
                    rec.get("parseTrack", "local_ocr_rule"),
                    rec.get("ocrText", ""),
                    rec.get("imageFilename", ""),
                    rec.get("imagePath", ""),
                    rec.get("targetMode", "po_and_receipt"),
                    rec.get("status", "draft"),
                    int(rec.get("approvalMode", 2)),
                    json.dumps(rec.get("lines", []), ensure_ascii=False),
                    rec.get("linkedPoId", ""),
                    rec.get("receiptId", ""),
                    json.dumps(rec.get("wokenBackorders", []), ensure_ascii=False),
                    rec.get("createdBy", ""),
                    rec.get("submittedBy", ""),
                    rec.get("confirmedBy", ""),
                    rec.get("confirmedAt", ""),
                    rec.get("rejectReason", ""),
                    created_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_screenshot_purchases WHERE id = ?", (rec["id"],)).fetchone()
        return self._screenshot_row_to_dict(row)  # type: ignore[arg-type]

    def get_screenshot_purchase(self, record_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_screenshot_purchases WHERE id = ? LIMIT 1", (record_id,)
            ).fetchone()
        return self._screenshot_row_to_dict(row) if row else None

    def list_screenshot_purchases(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_screenshot_purchases ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._screenshot_row_to_dict(r) for r in rows]

    @staticmethod
    def _screenshot_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "platform": row["platform"],
            "externalOrderNo": row["external_order_no"],
            "shopName": row["shop_name"],
            "supplierId": row["supplier_id"],
            "orderTime": row["order_time"],
            "carrierName": row["carrier_name"],
            "trackingNo": row["tracking_no"],
            "subtotalAmount": row["subtotal_amount"],
            "freightAmount": row["freight_amount"],
            "discountAmount": row["discount_amount"],
            "paidAmount": row["paid_amount"],
            "mathBalanced": bool(row["math_balanced"]),
            "mathDiff": row["math_diff"],
            "mathWarning": row["math_warning"],
            "parseTrack": row["parse_track"],
            "ocrText": row["ocr_text"],
            "imageFilename": row["image_filename"],
            "imagePath": row["image_path"],
            "targetMode": row["target_mode"],
            "status": row["status"],
            "approvalMode": int(row["approval_mode"]),
            "lines": json.loads(row["lines_json"]),
            "linkedPoId": row["linked_po_id"],
            "receiptId": row["receipt_id"],
            "wokenBackorders": json.loads(row["woken_backorders_json"]),
            "createdBy": row["created_by"],
            "submittedBy": row["submitted_by"],
            "confirmedBy": row["confirmed_by"],
            "confirmedAt": row["confirmed_at"],
            "rejectReason": row["reject_reason"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def save_wakeup_todo(self, todo: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM agent_wakeup_todos WHERE id = ?", (todo["id"],)).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_wakeup_todos (
                    id, backorder_id, sales_order_id, customer_id, customer_name,
                    product_id, product_name, backorder_qty, restocked_qty,
                    source_receipt_id, status, message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    todo["id"],
                    todo["backorderId"],
                    todo["salesOrderId"],
                    todo["customerId"],
                    todo["customerName"],
                    todo["productId"],
                    todo["productName"],
                    str(todo["backorderQty"]),
                    str(todo["restockedQty"]),
                    todo["sourceReceiptId"],
                    todo.get("status", "open"),
                    todo["message"],
                    created_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_wakeup_todos WHERE id = ?", (todo["id"],)).fetchone()
        return self._wakeup_row_to_dict(row)  # type: ignore[arg-type]

    def get_wakeup_todo(self, todo_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_wakeup_todos WHERE id = ? LIMIT 1", (todo_id,)).fetchone()
        return self._wakeup_row_to_dict(row) if row else None

    def list_wakeup_todos(self, only_open: bool = True) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if only_open:
                rows = conn.execute(
                    "SELECT * FROM agent_wakeup_todos WHERE status = 'open' ORDER BY created_at DESC"
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM agent_wakeup_todos ORDER BY created_at DESC LIMIT 100").fetchall()
        return [self._wakeup_row_to_dict(r) for r in rows]

    @staticmethod
    def _wakeup_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "backorderId": row["backorder_id"],
            "salesOrderId": row["sales_order_id"],
            "customerId": row["customer_id"],
            "customerName": row["customer_name"],
            "productId": row["product_id"],
            "productName": row["product_name"],
            "backorderQty": row["backorder_qty"],
            "restockedQty": row["restocked_qty"],
            "sourceReceiptId": row["source_receipt_id"],
            "status": row["status"],
            "message": row["message"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    # --- Batch 6: Proactive Alerts & Rules ---

    DEFAULT_ALERT_RULES: dict[str, Any] = {
        "abcClasses": ["A", "B"],
        "includeFrequentlyUsed": True,
        "includeCWithMinStock": False,
        "safetyDays": 3,
        "restockTargetDays": 14,
        "urgentSlaHours": 2,
        "normalSlaHours": 24,
        "pendingApprovalSlaHours": 8,
        "enableBackorderOverdue": True,
    }

    def get_alert_rules(self) -> dict[str, Any]:
        saved = self.get_setting("alert_rules", None)
        merged = dict(self.DEFAULT_ALERT_RULES)
        if isinstance(saved, dict):
            merged.update(saved)
        return merged

    def set_alert_rules(self, rules: dict[str, Any], operator: str = "system") -> dict[str, Any]:
        merged = self.get_alert_rules()
        for key in self.DEFAULT_ALERT_RULES:
            if key in rules and rules[key] is not None:
                merged[key] = rules[key]
        self.set_setting("alert_rules", merged, operator=operator)
        return merged

    def upsert_alert_by_fingerprint(
        self,
        *,
        alert_id: str,
        fingerprint: str,
        category: str,
        severity: str,
        title: str,
        message: str,
        target_role: str,
        entity_type: str,
        entity_id: str,
        payload: dict[str, Any],
        now_iso: str,
    ) -> dict[str, Any]:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM agent_alerts WHERE fingerprint = ? LIMIT 1", (fingerprint,)
            ).fetchone()
            if existing:
                status = existing["status"]
                snoozed_until = existing["snoozed_until"] or ""
                snooze_reason = existing["snooze_reason"] or ""
                resolved_reason = existing["resolved_reason"] or ""
                resolved_by = existing["resolved_by"] or ""
                resolved_at = existing["resolved_at"] or ""
                # Wake expired snoozes; re-open resolved alerts if the condition re-occurs
                if status == "snoozed":
                    if not snoozed_until or snoozed_until <= now_iso:
                        status = "open"
                        snoozed_until = ""
                        snooze_reason = ""
                elif status == "resolved":
                    # Only auto-reopen if resolved by system previously (manual override stays closed unless different)
                    if resolved_by == "system" or not resolved_by:
                        status = "open"
                        resolved_reason = ""
                        resolved_by = ""
                        resolved_at = ""
                conn.execute(
                    """
                    UPDATE agent_alerts
                    SET category = ?, severity = ?, title = ?, message = ?, target_role = ?,
                        entity_type = ?, entity_id = ?, status = ?, snoozed_until = ?, snooze_reason = ?,
                        resolved_reason = ?, resolved_by = ?, resolved_at = ?,
                        payload_json = ?, last_detected_at = ?, updated_at = ?
                    WHERE fingerprint = ?
                    """,
                    (
                        category,
                        severity,
                        title,
                        message,
                        target_role,
                        entity_type,
                        entity_id,
                        status,
                        snoozed_until,
                        snooze_reason,
                        resolved_reason,
                        resolved_by,
                        resolved_at,
                        json.dumps(payload, ensure_ascii=False),
                        now_iso,
                        now_iso,
                        fingerprint,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM agent_alerts WHERE fingerprint = ? LIMIT 1", (fingerprint,)
                ).fetchone()
            else:
                conn.execute(
                    """
                    INSERT INTO agent_alerts (
                        id, fingerprint, category, severity, title, message, target_role,
                        entity_type, entity_id, status, snoozed_until, snooze_reason,
                        resolved_reason, resolved_by, resolved_at, linked_action_id,
                        payload_json, first_detected_at, last_detected_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', '', '', '', '', '', '', ?, ?, ?, ?)
                    """,
                    (
                        alert_id,
                        fingerprint,
                        category,
                        severity,
                        title,
                        message,
                        target_role,
                        entity_type,
                        entity_id,
                        json.dumps(payload, ensure_ascii=False),
                        now_iso,
                        now_iso,
                        now_iso,
                    ),
                )
                row = conn.execute("SELECT * FROM agent_alerts WHERE id = ? LIMIT 1", (alert_id,)).fetchone()
        return self._alert_row_to_dict(row)  # type: ignore[arg-type]

    def auto_resolve_absent_alerts(
        self,
        *,
        active_fingerprints: set[str],
        categories: set[str],
        now_iso: str,
        reason: str = "条件已自动解除（库存回补或单据已处理）",
    ) -> list[dict[str, Any]]:
        resolved_rows: list[dict[str, Any]] = []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_alerts WHERE status IN ('open', 'snoozed')"
            ).fetchall()
            for r in rows:
                if r["category"] not in categories:
                    continue
                if r["fingerprint"] in active_fingerprints:
                    continue
                conn.execute(
                    """
                    UPDATE agent_alerts
                    SET status = 'resolved', resolved_reason = ?, resolved_by = 'system',
                        resolved_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (reason, now_iso, now_iso, r["id"]),
                )
                updated = conn.execute("SELECT * FROM agent_alerts WHERE id = ?", (r["id"],)).fetchone()
                if updated:
                    resolved_rows.append(self._alert_row_to_dict(updated))
        return resolved_rows

    def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_alerts WHERE id = ? LIMIT 1", (alert_id,)).fetchone()
        return self._alert_row_to_dict(row) if row else None

    def list_alerts(
        self,
        *,
        status: str | None = None,
        category: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if category and category != "all":
            clauses.append("category = ?")
            params.append(category)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            f"SELECT * FROM agent_alerts {where} "
            "ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, "
            "last_detected_at DESC LIMIT ?"
        )
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._alert_row_to_dict(r) for r in rows]

    def snooze_alert(self, alert_id: str, *, snoozed_until: str, reason: str, operator: str) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_alerts
                SET status = 'snoozed', snoozed_until = ?, snooze_reason = ?, updated_at = ?
                WHERE id = ?
                """,
                (snoozed_until, f"{reason or '人工暂缓'}（操作人：{operator}）", now, alert_id),
            )
            row = conn.execute("SELECT * FROM agent_alerts WHERE id = ?", (alert_id,)).fetchone()
        return self._alert_row_to_dict(row) if row else None

    def resolve_alert(self, alert_id: str, *, reason: str, operator: str) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_alerts
                SET status = 'resolved', resolved_reason = ?, resolved_by = ?, resolved_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (reason or "人工标记已处理", operator, now, now, alert_id),
            )
            row = conn.execute("SELECT * FROM agent_alerts WHERE id = ?", (alert_id,)).fetchone()
        return self._alert_row_to_dict(row) if row else None

    def link_alert_action(self, alert_id: str, linked_action_id: str) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE agent_alerts SET linked_action_id = ?, updated_at = ? WHERE id = ?",
                (linked_action_id, now, alert_id),
            )
            row = conn.execute("SELECT * FROM agent_alerts WHERE id = ?", (alert_id,)).fetchone()
        return self._alert_row_to_dict(row) if row else None

    @staticmethod
    def _alert_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "fingerprint": row["fingerprint"],
            "category": row["category"],
            "severity": row["severity"],
            "title": row["title"],
            "message": row["message"],
            "targetRole": row["target_role"],
            "entityType": row["entity_type"],
            "entityId": row["entity_id"],
            "status": row["status"],
            "snoozedUntil": row["snoozed_until"],
            "snoozeReason": row["snooze_reason"],
            "resolvedReason": row["resolved_reason"],
            "resolvedBy": row["resolved_by"],
            "resolvedAt": row["resolved_at"],
            "linkedActionId": row["linked_action_id"],
            "payload": json.loads(row["payload_json"] or "{}"),
            "firstDetectedAt": row["first_detected_at"],
            "lastDetectedAt": row["last_detected_at"],
            "updatedAt": row["updated_at"],
        }

    # --- v2-Batch 4: Unmatched Intent Memory, Execution Traces & Personal Shortcuts ---

    def save_unmatched_intent(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM agent_unmatched_intents WHERE id = ?", (rec["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_unmatched_intents (
                    id, operator, role, prompt, feedback_history_json,
                    cluster_key, status, plan_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["operator"],
                    rec["role"],
                    rec["prompt"],
                    json.dumps(rec.get("feedbackHistory") or [], ensure_ascii=False),
                    rec.get("clusterKey", "adhoc"),
                    rec.get("status", "planned"),
                    json.dumps(rec.get("plan") or {}, ensure_ascii=False),
                    created_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_unmatched_intents WHERE id = ?", (rec["id"],)).fetchone()
        return self._unmatched_row_to_dict(row)  # type: ignore[arg-type]

    def get_unmatched_intent(self, intent_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_unmatched_intents WHERE id = ? LIMIT 1", (intent_id,)).fetchone()
        return self._unmatched_row_to_dict(row) if row else None

    def list_unmatched_intents(self, limit: int = 50, operator: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_unmatched_intents WHERE (? IS NULL OR operator = ?) "
                "ORDER BY updated_at DESC LIMIT ?", (operator, operator, limit)
            ).fetchall()
        return [self._unmatched_row_to_dict(r) for r in rows]

    @staticmethod
    def _unmatched_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "operator": row["operator"],
            "role": row["role"],
            "prompt": row["prompt"],
            "feedbackHistory": json.loads(row["feedback_history_json"] or "[]"),
            "clusterKey": row["cluster_key"],
            "status": row["status"],
            "plan": json.loads(row["plan_json"] or "{}"),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def save_execution_trace(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = rec.get("createdAt") or utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_execution_traces (
                    id, intent_id, operator, role, prompt, cluster_key,
                    tool_sequence_json, slots_json, result_summary, positive_feedback, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["intentId"],
                    rec["operator"],
                    rec["role"],
                    rec["prompt"],
                    rec["clusterKey"],
                    json.dumps(rec.get("toolSequence") or [], ensure_ascii=False),
                    json.dumps(rec.get("slots") or {}, ensure_ascii=False),
                    rec.get("resultSummary", ""),
                    1 if rec.get("positiveFeedback", True) else 0,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_execution_traces WHERE id = ?", (rec["id"],)).fetchone()
        return self._trace_row_to_dict(row)  # type: ignore[arg-type]

    def get_execution_trace(self, trace_id):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_execution_traces WHERE id=?", (trace_id,)).fetchone()
        return self._trace_row_to_dict(row) if row else None

    def list_execution_traces(self, limit: int = 200, operator: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_execution_traces WHERE (? IS NULL OR operator = ?) "
                "ORDER BY created_at DESC LIMIT ?", (operator, operator, limit)
            ).fetchall()
        return [self._trace_row_to_dict(r) for r in rows]

    @staticmethod
    def _trace_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "intentId": row["intent_id"],
            "operator": row["operator"],
            "role": row["role"],
            "prompt": row["prompt"],
            "clusterKey": row["cluster_key"],
            "toolSequence": json.loads(row["tool_sequence_json"] or "[]"),
            "slots": json.loads(row["slots_json"] or "{}"),
            "resultSummary": row["result_summary"],
            "positiveFeedback": bool(row["positive_feedback"]),
            "createdAt": row["created_at"],
        }

    def save_personal_shortcut(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at, use_count FROM agent_personal_shortcuts WHERE id = ?", (rec["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            use_count = existing["use_count"] if existing else int(rec.get("useCount", 0))
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_personal_shortcuts (
                    id, owner_operator, title, prompt_template, tool_sequence_json,
                    plan_template_json, use_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["ownerOperator"],
                    rec["title"],
                    rec["promptTemplate"],
                    json.dumps(rec.get("toolSequence") or [], ensure_ascii=False),
                    json.dumps(rec.get("planTemplate") or {}, ensure_ascii=False),
                    use_count,
                    created_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_personal_shortcuts WHERE id = ?", (rec["id"],)).fetchone()
        return self._shortcut_row_to_dict(row)  # type: ignore[arg-type]

    def get_personal_shortcut(self, shortcut_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_personal_shortcuts WHERE id = ? LIMIT 1", (shortcut_id,)
            ).fetchone()
        return self._shortcut_row_to_dict(row) if row else None

    def list_personal_shortcuts(self, owner_operator: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_personal_shortcuts WHERE owner_operator = ? ORDER BY use_count DESC, updated_at DESC",
                (owner_operator,),
            ).fetchall()
        return [self._shortcut_row_to_dict(r) for r in rows]

    def increment_shortcut_use(self, shortcut_id: str) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE agent_personal_shortcuts SET use_count = use_count + 1, updated_at = ? WHERE id = ?",
                (now, shortcut_id),
            )

    def delete_personal_shortcut(self, shortcut_id: str, owner_operator: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM agent_personal_shortcuts WHERE id = ? AND owner_operator = ?",
                (shortcut_id, owner_operator),
            )
            return cur.rowcount > 0

    @staticmethod
    def _shortcut_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "ownerOperator": row["owner_operator"],
            "title": row["title"],
            "promptTemplate": row["prompt_template"],
            "toolSequence": json.loads(row["tool_sequence_json"] or "[]"),
            "planTemplate": json.loads(row["plan_template_json"] or "{}"),
            "useCount": int(row["use_count"]),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    # --- v2-Batch 5: Weekly Sunday High-Threshold Self-Evolution & Boss Workshop ---

    def get_evolution_config(self) -> dict[str, Any]:
        default_cfg = {
            "enabled": True,
            "scheduleDay": "sunday",
            "scheduleHour": 20,
            "lookbackDays": 30,
            "activeRecentDays": 7,
            "minOccurrences": 5,
            "minDistinctUsers": 2,
            "minMultiUserOccurrences": 3,
            "minConsistency": 0.70,
            "minPositiveRate": 0.80,
            "emptyWeekSilent": True,
        }
        stored = self.get_setting("evolution_reflection_policy", {}) or {}
        merged = {**default_cfg, **stored}
        return {
            "enabled": bool(merged["enabled"]),
            "scheduleDay": str(merged["scheduleDay"] or "sunday"),
            "scheduleHour": max(0, min(23, int(merged["scheduleHour"]))),
            "lookbackDays": max(7, min(180, int(merged["lookbackDays"]))),
            "activeRecentDays": max(1, min(30, int(merged["activeRecentDays"]))),
            "minOccurrences": max(2, min(100, int(merged["minOccurrences"]))),
            "minDistinctUsers": max(1, min(20, int(merged["minDistinctUsers"]))),
            "minMultiUserOccurrences": max(2, min(100, int(merged["minMultiUserOccurrences"]))),
            "minConsistency": round(max(0.5, min(1.0, float(merged["minConsistency"]))), 2),
            "minPositiveRate": round(max(0.5, min(1.0, float(merged["minPositiveRate"]))), 2),
            "emptyWeekSilent": bool(merged["emptyWeekSilent"]),
        }

    def set_evolution_config(self, updates: dict[str, Any], operator: str = "") -> dict[str, Any]:
        current = self.get_evolution_config()
        merged = {**current, **{k: v for k, v in updates.items() if v is not None}}
        self.set_setting("evolution_reflection_policy", merged, operator=operator)
        return self.get_evolution_config()

    def save_workflow_candidate(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM agent_workflow_candidates WHERE id = ?", (rec["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_workflow_candidates (
                    id, cluster_key, title, description, trigger_keywords_json, sample_prompt,
                    tool_sequence_json, step_templates_json, evidence_json, sandbox_check_json,
                    status, review_note, reviewed_by, reviewed_at, promoted_workflow_id,
                    report_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["clusterKey"],
                    rec["title"],
                    rec.get("description", ""),
                    json.dumps(rec.get("triggerKeywords") or [], ensure_ascii=False),
                    rec.get("samplePrompt", ""),
                    json.dumps(rec.get("toolSequence") or [], ensure_ascii=False),
                    json.dumps(rec.get("stepTemplates") or [], ensure_ascii=False),
                    json.dumps(rec.get("evidence") or {}, ensure_ascii=False),
                    json.dumps(rec.get("sandboxCheck") or {}, ensure_ascii=False),
                    rec.get("status", "pending_boss"),
                    rec.get("reviewNote", ""),
                    rec.get("reviewedBy", ""),
                    rec.get("reviewedAt", ""),
                    rec.get("promotedWorkflowId", ""),
                    rec.get("reportId", ""),
                    created_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_workflow_candidates WHERE id = ?", (rec["id"],)).fetchone()
        return self._candidate_row_to_dict(row)  # type: ignore[arg-type]

    def get_workflow_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_workflow_candidates WHERE id = ? LIMIT 1", (candidate_id,)
            ).fetchone()
        return self._candidate_row_to_dict(row) if row else None

    def list_workflow_candidates(self, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM agent_workflow_candidates WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_workflow_candidates ORDER BY CASE status WHEN 'pending_boss' THEN 0 ELSE 1 END, updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._candidate_row_to_dict(r) for r in rows]

    @staticmethod
    def _candidate_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "clusterKey": row["cluster_key"],
            "title": row["title"],
            "description": row["description"],
            "triggerKeywords": json.loads(row["trigger_keywords_json"] or "[]"),
            "samplePrompt": row["sample_prompt"],
            "toolSequence": json.loads(row["tool_sequence_json"] or "[]"),
            "stepTemplates": json.loads(row["step_templates_json"] or "[]"),
            "evidence": json.loads(row["evidence_json"] or "{}"),
            "sandboxCheck": json.loads(row["sandbox_check_json"] or "{}"),
            "status": row["status"],
            "reviewNote": row["review_note"],
            "reviewedBy": row["reviewed_by"],
            "reviewedAt": row["reviewed_at"],
            "promotedWorkflowId": row["promoted_workflow_id"],
            "reportId": row["report_id"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    def save_evolved_workflow(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_evolved_workflows (
                    id, cluster_key, name, category, description, trigger_keywords_json,
                    sample_prompt, tool_sequence_json, step_templates_json, allowed_roles_json,
                    version, previous_versions_json, status, hit_count, approved_by, approved_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["clusterKey"],
                    rec["name"],
                    rec.get("category", "自进化工作流"),
                    rec.get("description", ""),
                    json.dumps(rec.get("triggerKeywords") or [], ensure_ascii=False),
                    rec.get("samplePrompt", ""),
                    json.dumps(rec.get("toolSequence") or [], ensure_ascii=False),
                    json.dumps(rec.get("stepTemplates") or [], ensure_ascii=False),
                    json.dumps(rec.get("allowedRoles") or [], ensure_ascii=False),
                    int(rec.get("version", 1)),
                    json.dumps(rec.get("previousVersions") or [], ensure_ascii=False),
                    rec.get("status", "active"),
                    int(rec.get("hitCount", 0)),
                    rec.get("approvedBy", ""),
                    rec.get("approvedAt") or now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_evolved_workflows WHERE id = ?", (rec["id"],)).fetchone()
        return self._evolved_wf_row_to_dict(row)  # type: ignore[arg-type]

    def get_evolved_workflow(self, workflow_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_evolved_workflows WHERE id = ? OR cluster_key = ? LIMIT 1",
                (workflow_id, workflow_id),
            ).fetchone()
        return self._evolved_wf_row_to_dict(row) if row else None

    def list_evolved_workflows(self, only_active: bool = False) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if only_active:
                rows = conn.execute(
                    "SELECT * FROM agent_evolved_workflows WHERE status = 'active' ORDER BY hit_count DESC, updated_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_evolved_workflows ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, updated_at DESC"
                ).fetchall()
        return [self._evolved_wf_row_to_dict(r) for r in rows]

    def increment_evolved_workflow_hit(self, workflow_id: str) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE agent_evolved_workflows SET hit_count = hit_count + 1, updated_at = ? WHERE id = ?",
                (now, workflow_id),
            )

    @staticmethod
    def _evolved_wf_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "clusterKey": row["cluster_key"],
            "name": row["name"],
            "category": row["category"],
            "description": row["description"],
            "triggerKeywords": json.loads(row["trigger_keywords_json"] or "[]"),
            "samplePrompt": row["sample_prompt"],
            "toolSequence": json.loads(row["tool_sequence_json"] or "[]"),
            "stepTemplates": json.loads(row["step_templates_json"] or "[]"),
            "allowedRoles": json.loads(row["allowed_roles_json"] or "[]"),
            "version": int(row["version"]),
            "previousVersions": json.loads(row["previous_versions_json"] or "[]"),
            "status": row["status"],
            "hitCount": int(row["hit_count"]),
            "approvedBy": row["approved_by"],
            "approvedAt": row["approved_at"],
            "updatedAt": row["updated_at"],
        }

    def save_reflection_report(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = rec.get("createdAt") or utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_reflection_reports (
                    id, trigger_mode, window_start, window_end, traces_scanned,
                    clusters_evaluated, proposals_generated, silent_week, summary,
                    details_json, triggered_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec.get("triggerMode", "sunday_schedule"),
                    rec["windowStart"],
                    rec["windowEnd"],
                    int(rec.get("tracesScanned", 0)),
                    int(rec.get("clustersEvaluated", 0)),
                    int(rec.get("proposalsGenerated", 0)),
                    1 if rec.get("silentWeek", True) else 0,
                    rec.get("summary", ""),
                    json.dumps(rec.get("details") or {}, ensure_ascii=False),
                    rec.get("triggeredBy", "system_sunday_cron"),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_reflection_reports WHERE id = ?", (rec["id"],)).fetchone()
        return self._reflection_row_to_dict(row)  # type: ignore[arg-type]

    def list_reflection_reports(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_reflection_reports ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._reflection_row_to_dict(r) for r in rows]

    @staticmethod
    def _reflection_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "triggerMode": row["trigger_mode"],
            "windowStart": row["window_start"],
            "windowEnd": row["window_end"],
            "tracesScanned": int(row["traces_scanned"]),
            "clustersEvaluated": int(row["clusters_evaluated"]),
            "proposalsGenerated": int(row["proposals_generated"]),
            "silentWeek": bool(row["silent_week"]),
            "summary": row["summary"],
            "details": json.loads(row["details_json"] or "{}"),
            "triggeredBy": row["triggered_by"],
            "createdAt": row["created_at"],
        }

    def add_ignored_cluster(self, cluster_key: str, *, reason: str, operator: str) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_ignored_clusters (cluster_key, reason, ignored_by, ignored_at)
                VALUES (?, ?, ?, ?)
                """,
                (cluster_key, reason or "老板驳回，不再重复提议", operator, now),
            )
            row = conn.execute(
                "SELECT * FROM agent_ignored_clusters WHERE cluster_key = ?", (cluster_key,)
            ).fetchone()
        return {
            "clusterKey": row["cluster_key"],
            "reason": row["reason"],
            "ignoredBy": row["ignored_by"],
            "ignoredAt": row["ignored_at"],
        }

    def list_ignored_clusters(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM agent_ignored_clusters ORDER BY ignored_at DESC").fetchall()
        return [
            {
                "clusterKey": r["cluster_key"],
                "reason": r["reason"],
                "ignoredBy": r["ignored_by"],
                "ignoredAt": r["ignored_at"],
            }
            for r in rows
        ]

    def remove_ignored_cluster(self, cluster_key: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM agent_ignored_clusters WHERE cluster_key = ?", (cluster_key,))
            return cur.rowcount > 0

    # --- v2-Batch 6: Tier 3 Governed Computer Use Sandbox ---

    def get_computer_use_policy(self) -> dict[str, Any]:
        default_policy = {
            "enabled": True,
            "allowedHosts": [
                "127.0.0.1",
                "localhost",
                "erp.local",
                "express.sf-express.com",
                "www.deppon.com",
            ],
            "requireScreenshotConfirm": True,
            "allowFileDownloadToPreview": True,
            "maxStepsPerTask": 12,
        }
        stored = self.get_setting("computer_use_policy", {}) or {}
        merged = {**default_policy, **stored}
        hosts = [str(h).strip().lower() for h in (merged.get("allowedHosts") or []) if str(h).strip()]
        return {
            "enabled": bool(merged.get("enabled", True)),
            "allowedHosts": sorted(set(hosts)) or default_policy["allowedHosts"],
            "requireScreenshotConfirm": True,  # Hard security invariant per V2_SCOPE.md
            "allowFileDownloadToPreview": bool(merged.get("allowFileDownloadToPreview", True)),
            "maxStepsPerTask": max(3, min(25, int(merged.get("maxStepsPerTask", 12)))),
        }

    def set_computer_use_policy(self, updates: dict[str, Any], operator: str = "") -> dict[str, Any]:
        cur = self.get_computer_use_policy()
        merged = {**cur, **{k: v for k, v in updates.items() if v is not None}}
        merged["requireScreenshotConfirm"] = True
        self.set_setting("computer_use_policy", merged, operator=operator)
        return self.get_computer_use_policy()

    def save_computer_use_task(self, rec: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT created_at FROM agent_computer_use_tasks WHERE id = ?", (rec["id"],)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT OR REPLACE INTO agent_computer_use_tasks (
                    id, operator, role, prompt, target_url, target_host, status,
                    confirmation_token, policy_json, aria_tree_json, steps_json,
                    snapshots_json, artifacts_json, audit_summary, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["operator"],
                    rec["role"],
                    rec["prompt"],
                    rec["targetUrl"],
                    rec["targetHost"],
                    rec.get("status", "planned"),
                    rec.get("confirmationToken", ""),
                    json.dumps(rec.get("policy") or {}, ensure_ascii=False),
                    json.dumps(rec.get("ariaTree") or [], ensure_ascii=False),
                    json.dumps(rec.get("steps") or [], ensure_ascii=False),
                    json.dumps(rec.get("snapshots") or [], ensure_ascii=False),
                    json.dumps(rec.get("artifacts") or [], ensure_ascii=False),
                    rec.get("auditSummary", ""),
                    created_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM agent_computer_use_tasks WHERE id = ?", (rec["id"],)).fetchone()
        return self._cu_task_row_to_dict(row)  # type: ignore[arg-type]

    def get_computer_use_task(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM agent_computer_use_tasks WHERE id = ? LIMIT 1", (task_id,)).fetchone()
        return self._cu_task_row_to_dict(row) if row else None

    def list_computer_use_tasks(self, limit: int = 30, operator: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_computer_use_tasks WHERE (? IS NULL OR operator = ?) "
                "ORDER BY updated_at DESC LIMIT ?", (operator, operator, limit)
            ).fetchall()
        return [self._cu_task_row_to_dict(r) for r in rows]

    @staticmethod
    def _cu_task_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "operator": row["operator"],
            "role": row["role"],
            "prompt": row["prompt"],
            "targetUrl": row["target_url"],
            "targetHost": row["target_host"],
            "status": row["status"],
            "confirmationToken": row["confirmation_token"],
            "policy": json.loads(row["policy_json"] or "{}"),
            "ariaTree": json.loads(row["aria_tree_json"] or "[]"),
            "steps": json.loads(row["steps_json"] or "[]"),
            "snapshots": json.loads(row["snapshots_json"] or "[]"),
            "artifacts": json.loads(row["artifacts_json"] or "[]"),
            "auditSummary": row["audit_summary"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
