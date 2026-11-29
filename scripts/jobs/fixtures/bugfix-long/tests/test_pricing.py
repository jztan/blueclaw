import unittest

from inventory.models import Item
from inventory.pricing import apply_discount, bulk_percent, line_total


class Pricing(unittest.TestCase):
    def test_discount(self):
        self.assertEqual(apply_discount(1000, 15), 850)
        self.assertEqual(apply_discount(999, 10), 899)

    def test_bulk_tiers(self):
        self.assertEqual(bulk_percent(9), 0)
        self.assertEqual(bulk_percent(10), 10)
        self.assertEqual(bulk_percent(49), 10)
        self.assertEqual(bulk_percent(50), 20)

    def test_line_total(self):
        item = Item("A1", "bolt", 200)
        self.assertEqual(line_total(item, 50), 160 * 50)
