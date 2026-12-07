"""Framework-independent records for statement conversion."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def money(value):
    number = Decimal(str(value).replace(",", "").strip())
    if not number.is_finite() or abs(number) >= 10**15:
        raise ValueError("amount outside supported range")
    return number.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Entry:
    sequence: int
    po: str
    vessel: str
    amount: Decimal | None
    sub: int = 0

    @property
    def sort_order(self):
        return self.sequence * 1000 + self.sub


@dataclass(frozen=True)
class Line:
    number: str
    description: str
    quantity: Decimal
    unit: str
    price: Decimal
    amount: Decimal
    discount: Decimal = Decimal(0)


@dataclass(frozen=True)
class Order:
    po: str
    vessel: str
    total: Decimal
    currency_total: Decimal
    lines: tuple[Line, ...]
