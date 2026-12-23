"""L3 ERP Adapter Port: Agent core depends ONLY on this contract, never on ERPNext DocType internals."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class ErpAdapterError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def enforce_current_policy(tool: str, *, fields=(), company=None) -> None:
    """Apply the request policy even to legacy flows that supply a service role."""
    from ..auth import get_current_actor_context
    from ..agent.permissions import require_tool

    actor = get_current_actor_context()
    if not actor:
        return
    if not actor.get("canonicalRoles"):
        raise ErpAdapterError(403, "FORBIDDEN", "未分配业务岗位。")
    permissions = actor.get("_permissions")
    if permissions:
        require_tool(permissions, tool)
        companies = permissions["scopes"]["companies"]
        if (company and companies is not None and company not in companies
                or set(fields).intersection(permissions["blockedFields"])):
            raise ErpAdapterError(403, "FORBIDDEN", "超出公司或字段授权范围。")


class ErpAdapter(ABC):
    mode_name: str = "unknown"

    @abstractmethod
    def health(self) -> dict[str, Any]:
        """Return adapter readiness info."""

    def query_analytics(self, *, operator, role, payload):
        raise ErpAdapterError(501, "ANALYTICS_UNAVAILABLE", "业务报表接口未接通。")

    def search_documents(self, *, operator, role, **filters):
        raise ErpAdapterError(501, "DOCUMENTS_UNAVAILABLE", "单据查询未接通。")

    def get_stock(self, *, operator, role, **filters):
        raise ErpAdapterError(501, "STOCK_UNAVAILABLE", "分仓库存未接通。")

    def get_backorders(self, *, operator, role, **filters):
        raise ErpAdapterError(501, "BACKORDERS_UNAVAILABLE", "欠货查询未接通。")

    def get_shipments(self, *, operator, role, **filters):
        raise ErpAdapterError(501, "SHIPMENTS_UNAVAILABLE", "发货查询未接通。")

    def lookup_draft_receipt(self, *, operator, role, doc_type, idempotency_key):
        """Read-only recovery. Missing receipt is never a reason to repeat a write."""
        return None

    def get_inventory_options(self, *, operator: str, role: str) -> dict[str, Any]:
        raise ErpAdapterError(501, "STOCK_UNAVAILABLE", "当前数据源尚未提供授权库存快照。")

    @abstractmethod
    def get_quotation_options(self, *, operator: str, role: str) -> dict[str, Any]:
        """Return companies, customers (with default tier priceList), and sellable products (with UOM conversions)."""

    @abstractmethod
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
        """Resolve transparent price advisory for a customer & SKU (with UOM conversion & minimum-sale check)."""

    @abstractmethod
    def create_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a Quotation draft (docstatus=0) with idempotency and permission checks."""

    @abstractmethod
    def update_quotation_draft(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Manually edit an editable draft Quotation (blocked once submitted for manager review or confirmed)."""

    @abstractmethod
    def get_quotation(self, *, operator: str, role: str, quotation_id: str) -> dict[str, Any]:
        """Fetch an existing Quotation by ID."""

    @abstractmethod
    def submit_quotation_for_manager(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        submit_note: str = "",
    ) -> dict[str, Any]:
        """Stage 1: Operator finishes reviewing/editing draft and submits it to manager (locks draft)."""

    @abstractmethod
    def reject_quotation_to_draft(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        reason: str = "",
    ) -> dict[str, Any]:
        """Manager returns pending_manager quotation back to draft for operator edits."""

    @abstractmethod
    def confirm_quotation(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        require_manager_approval: bool = True,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        """Confirm quotation (2-stage manager approval when enabled; single-person self-confirm when disabled)."""

    @abstractmethod
    def create_quick_product(
        self,
        *,
        operator: str,
        role: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Inline quick creation of a new sellable SKU during quotation review."""

    def confirm_quotation_mode1(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        """Backward-compatible Batch 1 Mode 1 confirm helper."""
        return self.confirm_quotation(
            operator=operator,
            role=role,
            quotation_id=quotation_id,
            require_manager_approval=True,
            confirm_note=confirm_note,
        )

    # --- Batch 3: Sales Orders & Purchase Orders ---

    @abstractmethod
    def get_order_options(self, *, operator: str, role: str, order_type: str) -> dict[str, Any]:
        """Return companies, partners (customers or suppliers), and products for SO or PO."""

    @abstractmethod
    def create_order_draft(
        self,
        *,
        operator: str,
        role: str,
        order_type: str,
        idempotency_key: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a Sales Order or Purchase Order draft with bilingual names and pricing/cost checks."""

    @abstractmethod
    def update_order_draft(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Manually edit an editable Sales Order or Purchase Order draft."""

    @abstractmethod
    def get_order(self, *, operator: str, role: str, order_id: str) -> dict[str, Any]:
        """Fetch an existing Sales Order or Purchase Order."""

    @abstractmethod
    def submit_order_for_manager(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        submit_note: str = "",
    ) -> dict[str, Any]:
        """Stage 1: Operator submits SO/PO draft to manager (locks draft)."""

    @abstractmethod
    def reject_order_to_draft(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        reason: str = "",
    ) -> dict[str, Any]:
        """Manager returns pending_manager SO/PO back to draft."""

    @abstractmethod
    def confirm_order(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        require_manager_approval: bool = True,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        """Confirm SO/PO (2-stage or single-person self-confirm per policy)."""

    @abstractmethod
    def set_order_line_shipped_qty(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        shipped_by_product: dict[str, str],
    ) -> dict[str, Any]:
        """Record shipped quantities per product on a Sales Order (prepares Batch 4 & enforces Amendment locks)."""

    @abstractmethod
    def apply_order_amendment(
        self,
        *,
        operator: str,
        role: str,
        order_id: str,
        new_lines: list[dict[str, Any]],
        reason: str = "",
    ) -> dict[str, Any]:
        """Apply a validated customer amendment to a Sales Order, strictly refusing qty < shippedQty or deleting shipped rows."""
