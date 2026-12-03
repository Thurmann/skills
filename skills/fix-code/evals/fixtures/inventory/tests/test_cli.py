import contextlib
import io
import tempfile
import unittest

from inventory import cli
from tests.csv_fixture import write_items


class SummaryCommandTests(unittest.TestCase):
    def test_prints_the_summary_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write_items(folder, [('bolt', 9), ('nut', 2)])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(['summary', path])
        self.assertEqual(out.getvalue(), '2 items, 11 units\n')


if __name__ == '__main__':
    unittest.main()
