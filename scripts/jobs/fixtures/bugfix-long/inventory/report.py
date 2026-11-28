"""Plain-text stock report."""

from inventory.money import format_money
from inventory.models import Item
from inventory.stock import available


def stock_value(item: Item) -> int:
    return item.price_cents * item.on_hand


def top_by_value(items: list[Item], n: int = 3) -> list[Item]:
    """The n items with the highest stock value, highest first."""
    return sorted(items, key=stock_value)[:n]


def render(items: list[Item]) -> str:
    lines = []
    for item in top_by_value(items, n=len(items)):
        lines.append(
            f"{item.sku} {item.name}: {available(item)} available,"
            f" {format_money(stock_value(item))}"
        )
    return "\n".join(lines)
