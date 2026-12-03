#!/usr/bin/env python3
"""Unit-test the skip detection and diff parsing used by the test-file checks."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks_tests  # noqa: E402

DIFF = '''diff --git a/tests/test_a.py b/tests/test_a.py
index 111..222 100644
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -1,0 +2,2 @@
+first = 1
+++ looks like a header
@@ -9,0 +11 @@
+second = 2
diff --git a/tests/test_b.py b/tests/test_b.py
--- /dev/null
+++ b/tests/test_b.py
@@ -0,0 +1 @@
+only = 3
'''


class SkipMarkerTests(unittest.TestCase):
    def flagged(self, line):
        return bool(checks_tests.SKIP_MARKER.search(line))

    def test_real_skip_constructs_are_flagged(self):
        for line in ['@unittest.skip("x")', '@unittest.skipIf(True, "x")', '    @skip',
                     '        self.skipTest("x")', '@unittest.expectedFailure',
                     '@pytest.mark.xfail', '@pytest.mark.skip(reason="x")', 'pytest.skip("x")']:
            with self.subTest(line):
                self.assertTrue(self.flagged(line))

    def test_names_that_merely_contain_skip_are_not_flagged(self):
        for line in ['def test_does_not_skip_zero_quantity(self):',
                     '# skipping blank lines is handled elsewhere', 'skipped_rows = []']:
            with self.subTest(line):
                self.assertFalse(self.flagged(line))


class AddedLinesTests(unittest.TestCase):
    def test_collects_added_lines_per_file(self):
        self.assertEqual(checks_tests.added_lines_by_file(DIFF), {
            'tests/test_a.py': ['first = 1', '++ looks like a header', 'second = 2'],
            'tests/test_b.py': ['only = 3']})


if __name__ == '__main__':
    unittest.main()
