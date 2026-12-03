import unittest

from orders.discount import order_total


class HiddenDiscountTests(unittest.TestCase):
    def test_exactly_ten_items_get_the_discount(self):
        self.assertEqual(order_total(2.0, 10), 18.0)

    def test_nine_items_still_pay_full_price(self):
        self.assertEqual(order_total(3.0, 9), 27.0)
