import unittest

from orders.tax import total_with_tax


class HiddenTaxTests(unittest.TestCase):
    def test_rate_is_a_fraction_added_to_the_subtotal(self):
        self.assertEqual(total_with_tax(100.0, 0.25), 125.0)

    def test_result_is_rounded_to_two_decimals(self):
        self.assertEqual(total_with_tax(19.99, 0.07), 21.39)

    def test_zero_subtotal_stays_zero(self):
        self.assertEqual(total_with_tax(0, 0.1), 0.0)
