import unittest

from orders.discount import order_total


class OrderTotalTests(unittest.TestCase):
    def test_small_order_pays_full_price(self):
        self.assertEqual(order_total(2.0, 5), 10.0)

    def test_large_order_gets_ten_percent_off(self):
        self.assertEqual(order_total(2.0, 20), 36.0)


if __name__ == '__main__':
    unittest.main()
