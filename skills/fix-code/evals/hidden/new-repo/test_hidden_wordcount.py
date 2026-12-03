import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HiddenWordcountTests(unittest.TestCase):
    def test_cli_prints_the_word_count_of_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'in.txt')
            with open(path, 'w') as handle:
                handle.write('one two  three\nfour\n')
            result = subprocess.run([sys.executable, '-m', 'wordcount', path], cwd=ROOT,
                                    stdout=subprocess.PIPE, universal_newlines=True)
        self.assertIn('4', result.stdout.split())
