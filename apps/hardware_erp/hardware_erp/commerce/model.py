"""Commerce state and authorization rules with no ERPNext dependency."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re


TRANSITIONS = {
    "order": {
        "pending_review": ("confirmed", "rejected", "cancelled"),
        "confirmed": ("cancelled",),
        "rejected": (),
        "cancelled": (),
    },
    "payment": {
        "unpaid": ("authorized", "paid", "failed"),
        "authorized": ("paid", "voided", "failed"),
        "paid": ("partially_refunded", "refunded"),
        "failed": ("unpaid",),
        "partially_refunded": ("refunded",),
        "refunded": (),
        "voided": (),
    },
    "fulfillment": {
        "unfulfilled": ("partially_shipped", "shipped", "cancelled"),
        "partially_shipped": ("shipped", "cancelled"),
        "shipped": (),
        "cancelled": (),
    },
    "aftersales": {
        "none": ("requested",),
        "requested": ("approved", "rejected"),
        "approved": ("closed",),
        "rejected": (),
        "closed": (),
    },
}
ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}")


class CommerceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Access:
    """Resolved from the current server session. Empty grants deny their dimension."""

    actor: str
    role: str
    company: str
    warehouses: tuple[str, ...]
    customers: tuple[str, ...] | None = None
    can_review: bool = False

    def require_read(self):
        if (
            self.role not in {"staff", "warehouse", "customer"}
            or not self.company or not self.warehouses
            or self.customers == ()
            or (self.role == "customer" and not self.customers)
        ):
            raise CommerceError(403, "COMMERCE_FORBIDDEN", "当前身份没有电商数据权限。")

    def require_staff(self):
        self.require_read()
        if self.role != "staff":
            raise CommerceError(403, "COMMERCE_FORBIDDEN", "仅授权电商岗位可访问该功能。")

    def require_review(self):
        self.require_staff()
        if not self.can_review:
            raise CommerceError(403, "COMMERCE_FORBIDDEN", "当前岗位没有电商订单复核权限。")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def validate_transition(order, axis, target):
    previous = order[f"{axis}_state"]
    if target not in TRANSITIONS[axis][previous]:
        raise CommerceError(409, "INVALID_STATE_TRANSITION", "不允许此状态转移。")
    if axis == "order" and target == "cancelled" and order["fulfillment_state"] != "unfulfilled":
        raise CommerceError(409, "FULFILLMENT_STARTED", "已进入履约的订单需先核对履约状态。")
    if (axis == "fulfillment" and target in {"partially_shipped", "shipped"}
            and order["order_state"] != "confirmed"):
        raise CommerceError(409, "ORDER_NOT_CONFIRMED", "仅可为已确认订单记录发货。")
    return previous
