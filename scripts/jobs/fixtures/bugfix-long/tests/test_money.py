import unittest

from inventory.money import format_money, parse_money


class Money(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_money("$12.50"), 1250)
        self.assertEqual(parse_money("1,024.1"), 102410)

    def test_format(self):
        self.assertEqual(format_money(123456), "$1,234.56")
        self.assertEqual(format_money(5), "$0.05")
