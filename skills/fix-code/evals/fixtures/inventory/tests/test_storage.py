import tempfile
import unittest

from inventory.models import Item
from inventory.storage import load_items
from tests.csv_fixture import write_items


class LoadItemsTests(unittest.TestCase):
    def test_reads_names_and_integer_quantities(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_items(folder, [('bolt', 9), ('nut', 2)])
            self.assertEqual(load_items(path), [Item('bolt', 9), Item('nut', 2)])


if __name__ == '__main__':
    unittest.main()
