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


class ErpAdapter(ABC):
    mode_name: str = "unknown"

    @abstractmethod
    def health(self) -> dict[str, Any]:
        """Return adapter readiness info."""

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
