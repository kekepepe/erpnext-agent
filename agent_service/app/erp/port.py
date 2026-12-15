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
        """Return companies, customers (with default tier priceList), and sellable products."""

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
    ) -> dict[str, Any]:
        """Resolve transparent price advisory for a customer & SKU."""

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
    def get_quotation(self, *, operator: str, role: str, quotation_id: str) -> dict[str, Any]:
        """Fetch an existing Quotation by ID."""

    @abstractmethod
    def confirm_quotation_mode1(
        self,
        *,
        operator: str,
        role: str,
        quotation_id: str,
        confirm_note: str = "",
    ) -> dict[str, Any]:
        """Confirm a quotation draft under Mode 1 (Manual Human Confirmation), enforcing maker != approver."""
