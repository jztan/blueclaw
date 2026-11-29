"""Money is kept in integer cents."""


def parse_money(text: str) -> int:
    """'$12.50' or '12.5' -> 1250 cents."""
    cleaned = text.strip().lstrip("$").replace(",", "")
    return round(float(cleaned) * 100)


def format_money(cents: int) -> str:
    return f"${cents // 100:,}.{cents % 100:02d}"
