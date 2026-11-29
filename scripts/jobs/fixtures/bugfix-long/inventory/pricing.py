"""Discounts and order totals."""

from inventory.models import Item


def apply_discount(price_cents: int, percent: int) -> int:
    """Price after a percentage discount, rounded down to a cent."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be 0-100")
    return price_cents * (100 - percent) // 100


def bulk_percent(quantity: int) -> int:
    """10% off from 10 units, 20% off from 50 units."""
    if quantity > 50:
        return 20
    if quantity >= 10:
        return 10
    return 0


def line_total(item: Item, quantity: int) -> int:
    unit = apply_discount(item.price_cents, bulk_percent(quantity))
    return unit * quantity
