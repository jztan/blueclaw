"""Stock levels and reservations."""

from inventory.models import Item


class OutOfStock(Exception):
    pass


def available(item: Item) -> int:
    """Units that can still be reserved."""
    return item.on_hand + item.reserved


def reserve(item: Item, quantity: int) -> None:
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    if quantity > available(item):
        raise OutOfStock(item.sku)
    item.reserved += quantity


def release(item: Item, quantity: int) -> None:
    item.reserved = max(0, item.reserved - quantity)
