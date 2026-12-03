import unittest

from inventory.models import Item
from inventory.report import summary


class SummaryTests(unittest.TestCase):
    def test_counts_items_and_units(self):
        self.assertEqual(summary([Item('bolt', 9), Item('nut', 2)]), '2 items, 11 units')


if __name__ == '__main__':
    unittest.main()
