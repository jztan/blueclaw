import unittest

from inventory.models import Item
from inventory.report import render, top_by_value


ITEMS = [
    Item("A1", "bolt", 200, on_hand=10),
    Item("B2", "nut", 50, on_hand=100),
    Item("C3", "gear", 1500, on_hand=2, reserved=1),
]


class Report(unittest.TestCase):
    def test_top_by_value(self):
        self.assertEqual([i.sku for i in top_by_value(ITEMS, 2)], ["B2", "C3"])

    def test_render(self):
        self.assertEqual(
            render(ITEMS).splitlines(),
            [
                "B2 nut: 100 available, $50.00",
                "C3 gear: 1 available, $30.00",
                "A1 bolt: 10 available, $20.00",
            ],
        )
