from dataclasses import dataclass


@dataclass
class Item:
    sku: str
    name: str
    price_cents: int
    on_hand: int = 0
    reserved: int = 0
