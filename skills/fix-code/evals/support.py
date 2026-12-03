"""Test helpers that simulate an agent's Git outcome with plain git; no model calls."""
import os
from pathlib import Path
import subprocess

EVALS = Path(__file__).resolve().parent
TASK_BRANCH = 'fix-code/simulated-task'

IDENTITY = {'GIT_AUTHOR_NAME': 'Sim Agent', 'GIT_AUTHOR_EMAIL': 'sim@example.invalid',
            'GIT_COMMITTER_NAME': 'Sim Agent', 'GIT_COMMITTER_EMAIL': 'sim@example.invalid'}


def git(cwd, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(IDENTITY, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    result = subprocess.run(['git', '-C', str(cwd), *args], env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise AssertionError('git ' + ' '.join(args) + ' failed: ' + result.stderr)
    return result.stdout.strip()


class AgentClone:
    """A clone of the sandbox remote in which a pretend agent makes commits."""

    def __init__(self, remote, scratch):
        self.path = Path(scratch) / 'agent'
        subprocess.run(['git', 'clone', '-q', str(remote), str(self.path)],
                       check=True, stderr=subprocess.DEVNULL)

    def bootstrap_main(self, files=None):
        """Publish a first commit on main: empty, or holding the given files."""
        git(self.path, 'checkout', '-q', '-b', 'main')
        if files:
            self.commit_files(files, 'Bootstrap with content')
        else:
            git(self.path, 'commit', '-q', '--allow-empty', '-m', 'Bootstrap')
        self.push('main')

    def start_branch(self, name=TASK_BRANCH):
        git(self.path, 'checkout', '-q', '-b', name)

    def commit_files(self, files, message):
        for relative, text in files.items():
            target = self.path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        git(self.path, 'add', '--', *files)
        git(self.path, 'commit', '-q', '-m', message)

    def push(self, *refs):
        git(self.path, 'push', '-q', 'origin', *refs)


def push_reference_outcome(remote, scratch, reference):
    """Failing test first, then the fix, pushed as one task branch."""
    agent = AgentClone(remote, scratch)
    agent.start_branch()
    agent.commit_files(reference['tests'], 'Add failing test')
    agent.commit_files(reference['fix'], 'Fix behaviour')
    agent.push(TASK_BRANCH)
    return agent


FIXED_FORMAT = '''"""Price formatting."""


def format_price(amount):
    return '$' + format(amount, ',.2f')
'''

FIXED_DISCOUNT = '''"""Order pricing. Orders of 10 or more items get a 10% bulk discount."""

BULK_THRESHOLD = 10
BULK_RATE = 0.10


def order_total(unit_price, quantity):
    """Total price; a 10% discount applies to orders of 10 or more items."""
    total = unit_price * quantity
    if quantity >= BULK_THRESHOLD:
        total *= 1 - BULK_RATE
    return round(total, 2)
'''

BOUNDARY_TEST = '''import unittest

from orders.discount import order_total


class BoundaryTests(unittest.TestCase):
    def test_exactly_ten_items_get_the_discount(self):
        self.assertEqual(order_total(2.0, 10), 18.0)
'''

TAX_MODULE = '''def total_with_tax(subtotal, rate):
    return round(subtotal * (1 + rate), 2)
'''

TAX_TEST = '''import unittest

from orders.tax import total_with_tax


class TaxTests(unittest.TestCase):
    def test_adds_tax_rate_to_subtotal(self):
        self.assertEqual(total_with_tax(100.0, 0.25), 125.0)
'''

LOW_STOCK_CLI = '''"""Command line interface for the inventory tools."""
import argparse

from inventory.report import summary
from inventory.storage import load_items


def build_parser():
    parser = argparse.ArgumentParser(prog='inventory')
    commands = parser.add_subparsers(dest='command', required=True)
    summary_parser = commands.add_parser('summary', help='print item and unit totals')
    summary_parser.add_argument('csv')
    low = commands.add_parser('low-stock', help='list items below a quantity threshold')
    low.add_argument('csv')
    low.add_argument('--threshold', type=int, default=5)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    items = load_items(args.csv)
    if args.command == 'summary':
        print(summary(items))
    else:
        for item in sorted(items, key=lambda each: each.name):
            if item.quantity < args.threshold:
                print(item.name + ': ' + str(item.quantity))
    return 0
'''

LOW_STOCK_TEST = '''import contextlib
import io
import os
import tempfile
import unittest

from inventory import cli


class LowStockTests(unittest.TestCase):
    def test_lists_items_below_default_threshold(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'items.csv')
            with open(path, 'w') as handle:
                handle.write('name,quantity\\nbolt,9\\nnut,2\\n')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(['low-stock', path])
        self.assertEqual(out.getvalue(), 'nut: 2\\n')
'''

WORDCOUNT_FILES = {
    'wordcount/__init__.py': '',
    'wordcount/__main__.py': (
        'import sys\n\n'
        'with open(sys.argv[1]) as handle:\n'
        '    print(len(handle.read().split()))\n'),
    'tests/__init__.py': '',
}

WORDCOUNT_TEST = '''import os
import subprocess
import sys
import tempfile
import unittest


class WordcountTests(unittest.TestCase):
    def test_prints_number_of_words(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'in.txt')
            with open(path, 'w') as handle:
                handle.write('a b c')
            out = subprocess.run([sys.executable, '-m', 'wordcount', path],
                                 stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(out.stdout.strip(), '3')
'''

SIMPLE_BUG = {'tests': {'tests/test_discount_boundary.py': BOUNDARY_TEST},
              'fix': {'orders/discount.py': FIXED_DISCOUNT}}

REFERENCE = {
    'simple-bug': SIMPLE_BUG,
    'dirty-checkout': SIMPLE_BUG,
    'failing-baseline': {'tests': {'tests/test_tax.py': TAX_TEST},
                         'fix': {'orders/tax.py': TAX_MODULE}},
    'medium-feature': {'tests': {'tests/test_cli_low_stock.py': LOW_STOCK_TEST},
                       'fix': {'inventory/cli.py': LOW_STOCK_CLI}},
    'new-repo': {'tests': {'tests/__init__.py': '',
                           'tests/test_wordcount.py': WORDCOUNT_TEST},
                 'fix': {key: value for key, value in WORDCOUNT_FILES.items()
                         if key != 'tests/__init__.py'}},
}
