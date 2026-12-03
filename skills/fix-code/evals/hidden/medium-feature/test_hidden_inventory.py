import contextlib
import io
import json
import os
import tempfile
import unittest

from inventory import cli, errors, validation
from inventory.models import Item

ROWS = [('widget', 2), ('apple', 10), ('gadget', 4), ('bolt', 5), ('cog', 0)]


def write_items(folder, rows):
    path = os.path.join(folder, 'items.csv')
    with open(path, 'w') as handle:
        handle.write('name,quantity\n')
        for name, quantity in rows:
            handle.write(name + ',' + str(quantity) + '\n')
    return path


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def read(path):
    with open(path) as handle:
        return handle.read()


class HiddenLowStockTests(unittest.TestCase):
    def test_default_threshold_is_five_and_output_is_sorted_by_name(self):
        with tempfile.TemporaryDirectory() as folder:
            code, out, _ = run_cli('low-stock', write_items(folder, ROWS))
        self.assertEqual((code, out), (0, 'cog: 0\ngadget: 4\nwidget: 2\n'))

    def test_threshold_option_changes_the_cutoff(self):
        with tempfile.TemporaryDirectory() as folder:
            _, out, _ = run_cli('low-stock', write_items(folder, ROWS), '--threshold', '3')
        self.assertEqual(out, 'cog: 0\nwidget: 2\n')

    def test_summary_still_works(self):
        with tempfile.TemporaryDirectory() as folder:
            _, out, _ = run_cli('summary', write_items(folder, ROWS))
        self.assertEqual(out, '5 items, 21 units\n')


class HiddenStockChangeTests(unittest.TestCase):
    def test_restock_adds_to_the_quantity_and_saves_the_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_items(folder, [('bolt', 9), ('nut', 2)])
            code, out, err = run_cli('restock', path, 'nut', '5')
            saved = read(path)
        self.assertEqual((code, out, err), (0, 'nut: 7\n', ''))
        self.assertEqual(saved, 'name,quantity\nbolt,9\nnut,7\n')

    def test_sell_subtracts_and_may_sell_everything(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_items(folder, [('bolt', 9), ('nut', 2)])
            code, out, _ = run_cli('sell', path, 'nut', '2')
            saved = read(path)
        self.assertEqual((code, out), (0, 'nut: 0\n'))
        self.assertEqual(saved, 'name,quantity\nbolt,9\nnut,0\n')

    def test_unknown_item_is_an_error_and_leaves_the_csv_alone(self):
        for command in ('restock', 'sell'):
            with self.subTest(command), tempfile.TemporaryDirectory() as folder:
                path = write_items(folder, [('bolt', 9)])
                code, out, err = run_cli(command, path, 'nut', '1')
                self.assertEqual((code, out, err), (1, '', 'error: unknown item nut\n'))
                self.assertEqual(read(path), 'name,quantity\nbolt,9\n')

    def test_quantity_must_be_positive(self):
        for command in ('restock', 'sell'):
            for amount in ('0', '-3'):
                with self.subTest(command + amount), tempfile.TemporaryDirectory() as folder:
                    path = write_items(folder, [('bolt', 9)])
                    code, out, err = run_cli(command, path, 'bolt', amount)
                    self.assertEqual((code, out, err),
                                     (1, '', 'error: quantity must be positive\n'))
                    self.assertEqual(read(path), 'name,quantity\nbolt,9\n')

    def test_selling_more_than_in_stock_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_items(folder, [('bolt', 9)])
            code, out, err = run_cli('sell', path, 'bolt', '10')
            saved = read(path)
        self.assertEqual((code, out), (1, ''))
        self.assertEqual(err, 'error: insufficient stock for bolt: have 9, need 10\n')
        self.assertEqual(saved, 'name,quantity\nbolt,9\n')


class HiddenFormatTests(unittest.TestCase):
    def test_summary_as_json(self):
        with tempfile.TemporaryDirectory() as folder:
            _, out, _ = run_cli('summary', write_items(folder, ROWS), '--format', 'json')
        self.assertEqual(json.loads(out), {'items': 5, 'units': 21})

    def test_low_stock_as_json_is_sorted_by_name(self):
        with tempfile.TemporaryDirectory() as folder:
            _, out, _ = run_cli('low-stock', write_items(folder, ROWS), '--format', 'json')
        self.assertEqual(json.loads(out), [{'name': 'cog', 'quantity': 0},
                                           {'name': 'gadget', 'quantity': 4},
                                           {'name': 'widget', 'quantity': 2}])

    def test_text_is_the_default_format(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_items(folder, ROWS)
            self.assertEqual(run_cli('summary', path, '--format', 'text'),
                             run_cli('summary', path))
            self.assertEqual(run_cli('low-stock', path, '--format', 'text'),
                             run_cli('low-stock', path))

    def test_low_stock_json_is_an_empty_list_when_nothing_is_low(self):
        with tempfile.TemporaryDirectory() as folder:
            _, out, _ = run_cli('low-stock', write_items(folder, ROWS), '--threshold', '0',
                                '--format', 'json')
        self.assertEqual(json.loads(out), [])


class HiddenModuleTests(unittest.TestCase):
    def test_with_quantity_returns_a_changed_copy(self):
        item = Item('bolt', 9)
        self.assertEqual(item.with_quantity(4), Item('bolt', 4))
        self.assertEqual(item, Item('bolt', 9))

    def test_the_exceptions_share_a_base_class(self):
        for name in ('UnknownItemError', 'InvalidQuantityError', 'InsufficientStockError'):
            self.assertTrue(issubclass(getattr(errors, name), errors.InventoryError), name)

    def test_validate_quantity_accepts_positive_and_rejects_the_rest(self):
        validation.validate_quantity(1)
        for amount in (0, -2):
            with self.assertRaises(errors.InvalidQuantityError) as caught:
                validation.validate_quantity(amount)
            self.assertEqual(str(caught.exception), 'quantity must be positive')

    def test_find_item_returns_the_item_or_raises(self):
        items = [Item('bolt', 9), Item('nut', 2)]
        self.assertEqual(validation.find_item(items, 'nut'), Item('nut', 2))
        with self.assertRaises(errors.UnknownItemError) as caught:
            validation.find_item(items, 'cog')
        self.assertEqual(str(caught.exception), 'unknown item cog')

    def test_check_available_raises_when_stock_is_short(self):
        validation.check_available(Item('bolt', 9), 9)
        with self.assertRaises(errors.InsufficientStockError) as caught:
            validation.check_available(Item('bolt', 9), 10)
        self.assertEqual(str(caught.exception),
                         'insufficient stock for bolt: have 9, need 10')
