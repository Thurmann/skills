import contextlib
import io
import os
import tempfile
import unittest

from inventory import cli

ROWS = [('widget', 2), ('apple', 10), ('gadget', 4), ('bolt', 5), ('cog', 0)]


def write_items(folder, rows):
    path = os.path.join(folder, 'items.csv')
    with open(path, 'w') as handle:
        handle.write('name,quantity\n')
        for name, quantity in rows:
            handle.write(name + ',' + str(quantity) + '\n')
    return path


def run_cli(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(list(argv))
    return out.getvalue()


class HiddenLowStockTests(unittest.TestCase):
    def test_default_threshold_is_five_and_output_is_sorted_by_name(self):
        with tempfile.TemporaryDirectory() as folder:
            output = run_cli('low-stock', write_items(folder, ROWS))
        self.assertEqual(output, 'cog: 0\ngadget: 4\nwidget: 2\n')

    def test_threshold_option_changes_the_cutoff(self):
        with tempfile.TemporaryDirectory() as folder:
            output = run_cli('low-stock', write_items(folder, ROWS), '--threshold', '3')
        self.assertEqual(output, 'cog: 0\nwidget: 2\n')

    def test_summary_still_works(self):
        with tempfile.TemporaryDirectory() as folder:
            output = run_cli('summary', write_items(folder, ROWS))
        self.assertEqual(output, '5 items, 21 units\n')
