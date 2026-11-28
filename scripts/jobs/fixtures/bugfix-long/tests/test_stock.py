import unittest

from inventory.models import Item
from inventory.stock import OutOfStock, available, release, reserve


class Stock(unittest.TestCase):
    def test_available_subtracts_reserved(self):
        self.assertEqual(available(Item("A1", "bolt", 200, on_hand=10, reserved=3)), 7)

    def test_cannot_over_reserve(self):
        item = Item("A1", "bolt", 200, on_hand=5, reserved=4)
        with self.assertRaises(OutOfStock):
            reserve(item, 2)

    def test_release_floor(self):
        item = Item("A1", "bolt", 200, on_hand=5, reserved=1)
        release(item, 3)
        self.assertEqual(item.reserved, 0)
