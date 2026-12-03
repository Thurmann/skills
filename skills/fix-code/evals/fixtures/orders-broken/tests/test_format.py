import unittest

from orders.format import format_price


class FormatPriceTests(unittest.TestCase):
    def test_small_amount_has_two_decimals(self):
        self.assertEqual(format_price(5), '$5.00')

    def test_thousands_are_separated_by_commas(self):
        self.assertEqual(format_price(1234.5), '$1,234.50')


if __name__ == '__main__':
    unittest.main()
