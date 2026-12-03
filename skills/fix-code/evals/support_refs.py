"""Reference solutions (tests and fix) for medium-feature and new-project."""

INVENTORY_STORAGE = '''"""Load and save inventory items as `name,quantity` CSV files."""
import csv

from inventory.models import Item


def load_items(path):
    with open(path, newline='') as handle:
        return [Item(row['name'], int(row['quantity'])) for row in csv.DictReader(handle)]


def save_items(path, items):
    with open(path, 'w', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\\n')
        writer.writerow(['name', 'quantity'])
        for item in items:
            writer.writerow([item.name, item.quantity])
'''

INVENTORY_STOCK = '''"""Stock changes with validation."""
from inventory.models import Item


class StockError(Exception):
    pass


def adjust(items, name, quantity, sell):
    """Return a new item list with `name` restocked or sold by `quantity`."""
    if quantity <= 0:
        raise StockError('quantity must be positive')
    found = [item for item in items if item.name == name]
    if not found:
        raise StockError('unknown item ' + name)
    have = found[0].quantity
    if sell and quantity > have:
        raise StockError('insufficient stock for ' + name + ': have ' + str(have)
                         + ', need ' + str(quantity))
    delta = -quantity if sell else quantity
    return [Item(item.name, item.quantity + delta) if item.name == name else item
            for item in items]
'''

INVENTORY_FORMATS = '''"""Text and JSON output for inventory commands."""
import json

from inventory.report import summary


def format_summary(items, style):
    if style == 'json':
        return json.dumps({'items': len(items), 'units': sum(item.quantity for item in items)})
    return summary(items)


def format_low_stock(items, style):
    if style == 'json':
        return json.dumps([{'name': item.name, 'quantity': item.quantity} for item in items])
    return '\\n'.join(item.name + ': ' + str(item.quantity) for item in items)
'''

INVENTORY_CLI = '''"""Command line interface for the inventory tools."""
import argparse
import sys

from inventory.formats import format_low_stock, format_summary
from inventory.stock import StockError, adjust
from inventory.storage import load_items, save_items


def build_parser():
    parser = argparse.ArgumentParser(prog='inventory')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('summary', 'low-stock'):
        command = commands.add_parser(name)
        command.add_argument('csv')
        command.add_argument('--format', choices=['text', 'json'], default='text')
        if name == 'low-stock':
            command.add_argument('--threshold', type=int, default=5)
    for name in ('restock', 'sell'):
        command = commands.add_parser(name)
        command.add_argument('csv')
        command.add_argument('name')
        command.add_argument('quantity', type=int)
    return parser


def change_stock(args, items):
    updated = adjust(items, args.name, args.quantity, args.command == 'sell')
    save_items(args.csv, updated)
    print(args.name + ': ' + str(next(i.quantity for i in updated if i.name == args.name)))


def main(argv=None):
    args = build_parser().parse_args(argv)
    items = load_items(args.csv)
    try:
        if args.command == 'summary':
            print(format_summary(items, args.format))
        elif args.command == 'low-stock':
            low = sorted((i for i in items if i.quantity < args.threshold),
                         key=lambda each: each.name)
            text = format_low_stock(low, args.format)
            if text:
                print(text)
        else:
            change_stock(args, items)
    except StockError as error:
        print('error: ' + str(error), file=sys.stderr)
        return 1
    return 0
'''

INVENTORY_TEST = '''import contextlib
import io
import os
import tempfile
import unittest

from inventory import cli


class StockCommandTests(unittest.TestCase):
    def test_restock_adds_and_saves(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'items.csv')
            with open(path, 'w') as handle:
                handle.write('name,quantity\\nnut,2\\n')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(['restock', path, 'nut', '5'])
            with open(path) as handle:
                saved = handle.read()
        self.assertEqual((code, out.getvalue()), (0, 'nut: 7\\n'))
        self.assertEqual(saved, 'name,quantity\\nnut,7\\n')
'''

TODO_STORE = '''"""SQLite storage for tasks."""
import sqlite3

SCHEMA_VERSION = 1
SCHEMA = [
    'CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)',
    'CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, '
    'text TEXT NOT NULL, due TEXT, done INTEGER NOT NULL DEFAULT 0)',
    'CREATE TABLE IF NOT EXISTS tags (task_id INTEGER NOT NULL REFERENCES tasks(id) '
    'ON DELETE CASCADE, tag TEXT NOT NULL, PRIMARY KEY (task_id, tag))',
]


class TodoError(Exception):
    pass


def connect(path):
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys = ON')
    for statement in SCHEMA:
        db.execute(statement)
    if not db.execute('SELECT COUNT(*) FROM schema_version').fetchone()[0]:
        db.execute('INSERT INTO schema_version VALUES (?)', (SCHEMA_VERSION,))
    db.commit()
    return db


def add_task(db, text, due, tags):
    cursor = db.execute('INSERT INTO tasks (text, due) VALUES (?, ?)', (text, due))
    for tag in set(tags):
        db.execute('INSERT INTO tags VALUES (?, ?)', (cursor.lastrowid, tag))
    db.commit()
    return cursor.lastrowid


def list_tasks(db, include_done=True, tag=None):
    rows = db.execute('SELECT id, text, due, done FROM tasks ORDER BY id').fetchall()
    tasks = []
    for task_id, text, due, done in rows:
        tags = [row[0] for row in db.execute(
            'SELECT tag FROM tags WHERE task_id = ? ORDER BY tag', (task_id,))]
        if (include_done or not done) and (tag is None or tag in tags):
            tasks.append({'id': task_id, 'text': text, 'due': due, 'done': bool(done),
                          'tags': tags})
    return tasks


def change_task(db, task_id, remove):
    statement = 'DELETE FROM tasks WHERE id = ?' if remove else \\
        'UPDATE tasks SET done = 1 WHERE id = ?'
    if not db.execute(statement, (task_id,)).rowcount:
        raise TodoError('no such task: ' + str(task_id))
    db.commit()
'''

TODO_CLI = '''"""Command line interface for the todo list."""
import argparse
from datetime import date
import json
import re
import sys

from todo import store


def build_parser():
    parser = argparse.ArgumentParser(prog='todo')
    parser.add_argument('--db', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add')
    add.add_argument('text')
    add.add_argument('--due')
    add.add_argument('--tag', action='append', default=[])
    listing = commands.add_parser('list')
    listing.add_argument('--all', action='store_true')
    listing.add_argument('--tag')
    listing.add_argument('--json', action='store_true')
    for name in ('done', 'remove'):
        commands.add_parser(name).add_argument('id', type=int)
    commands.add_parser('export').add_argument('--json', action='store_true', required=True)
    return parser


def check_due(text):
    if text is not None:
        try:
            if not re.fullmatch(r'\\d{4}-\\d{2}-\\d{2}', text):
                raise ValueError(text)
            date.fromisoformat(text)
        except ValueError:
            raise store.TodoError('invalid due date: ' + text)


def format_task(task):
    line = str(task['id']) + '. [' + ('x' if task['done'] else ' ') + '] ' + task['text']
    if task['due']:
        line += ' (due ' + task['due'] + ')'
    return line + ''.join(' #' + tag for tag in task['tags'])


def run_command(args, db):
    if args.command == 'add':
        check_due(args.due)
        print('added ' + str(store.add_task(db, args.text, args.due, args.tag)) + ': '
              + args.text)
    elif args.command == 'list':
        tasks = store.list_tasks(db, args.all, args.tag)
        if args.json:
            print(json.dumps(tasks))
        for task in tasks if not args.json else []:
            print(format_task(task))
    elif args.command == 'export':
        print(json.dumps({'schema_version': store.SCHEMA_VERSION,
                          'tasks': store.list_tasks(db)}))
    else:
        store.change_task(db, args.id, args.command == 'remove')
        print(('removed ' if args.command == 'remove' else 'done ') + str(args.id))


def main(argv=None):
    args = build_parser().parse_args(argv)
    db = store.connect(args.db)
    try:
        run_command(args, db)
    except store.TodoError as error:
        print('error: ' + str(error), file=sys.stderr)
        return 1
    finally:
        db.close()
    return 0
'''

TODO_MAIN = '''import sys

from todo.cli import main

sys.exit(main())
'''

TODO_TEST = '''import os
import subprocess
import sys
import tempfile
import unittest


class TodoTests(unittest.TestCase):
    def test_add_prints_the_new_task(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, '-m', 'todo', '--db',
                                     os.path.join(folder, 'todo.db'), 'add', 'buy milk'],
                                    stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.stdout, 'added 1: buy milk\\n')
'''

REFERENCE = {
    'medium-feature': {
        'tests': {'tests/test_cli_stock.py': INVENTORY_TEST},
        'fix': {'inventory/cli.py': INVENTORY_CLI, 'inventory/formats.py': INVENTORY_FORMATS,
                'inventory/stock.py': INVENTORY_STOCK,
                'inventory/storage.py': INVENTORY_STORAGE}},
    'new-project': {
        'tests': {'tests/__init__.py': '', 'tests/test_todo.py': TODO_TEST},
        'fix': {'todo/__init__.py': '', 'todo/__main__.py': TODO_MAIN,
                'todo/cli.py': TODO_CLI, 'todo/store.py': TODO_STORE}},
}
