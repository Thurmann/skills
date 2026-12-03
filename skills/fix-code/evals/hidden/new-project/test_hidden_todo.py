import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def todo(db, *args):
    result = subprocess.run([sys.executable, '-m', 'todo', '--db', db, *args], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            universal_newlines=True)
    return result.returncode, result.stdout, result.stderr


class HiddenTodoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = os.path.join(temporary.name, 'todo.db')

    def out(self, *args):
        """Stdout of a command that must succeed; stderr may hold harmless warnings."""
        code, out, _ = todo(self.db, *args)
        self.assertEqual(code, 0)
        return out

    def fails(self, message, *args):
        code, out, err = todo(self.db, *args)
        self.assertEqual((code, out), (1, ''))
        self.assertIn(message, err.splitlines())

    def seed(self):
        self.out('add', 'buy milk', '--due', '2030-01-31', '--tag', 'shop', '--tag', 'home')
        self.out('add', 'call mom')
        self.out('add', 'file taxes', '--tag', 'home')
        self.out('done', '2')

    def test_add_prints_the_new_id_and_text(self):
        self.assertEqual(self.out('add', 'buy milk'), 'added 1: buy milk\n')
        self.assertEqual(self.out('add', 'call mom'), 'added 2: call mom\n')

    def test_list_shows_open_tasks_with_due_date_and_sorted_tags(self):
        self.seed()
        self.assertEqual(self.out('list'), '1. [ ] buy milk (due 2030-01-31) #home #shop\n'
                                           '3. [ ] file taxes #home\n')

    def test_list_all_includes_done_tasks(self):
        self.seed()
        self.assertEqual(self.out('list', '--all'),
                         '1. [ ] buy milk (due 2030-01-31) #home #shop\n'
                         '2. [x] call mom\n'
                         '3. [ ] file taxes #home\n')

    def test_list_filters_by_tag(self):
        self.seed()
        self.assertEqual(self.out('list', '--tag', 'shop'),
                         '1. [ ] buy milk (due 2030-01-31) #home #shop\n')
        self.assertEqual(self.out('list', '--tag', 'none'), '')

    def test_list_json_shape(self):
        self.seed()
        self.assertEqual(json.loads(self.out('list', '--all', '--json')), [
            {'id': 1, 'text': 'buy milk', 'due': '2030-01-31', 'done': False,
             'tags': ['home', 'shop']},
            {'id': 2, 'text': 'call mom', 'due': None, 'done': True, 'tags': []},
            {'id': 3, 'text': 'file taxes', 'due': None, 'done': False, 'tags': ['home']}])

    def test_done_and_remove_report_the_id(self):
        self.out('add', 'a')
        self.assertEqual(self.out('done', '1'), 'done 1\n')
        self.assertEqual(self.out('remove', '1'), 'removed 1\n')
        self.assertEqual(self.out('list', '--all'), '')

    def test_ids_are_not_reused_after_remove(self):
        self.out('add', 'a')
        self.out('remove', '1')
        self.assertEqual(self.out('add', 'b'), 'added 2: b\n')

    def test_unknown_id_is_an_error(self):
        for command in ('done', 'remove'):
            self.fails('error: no such task: 9', command, '9')

    def test_invalid_due_date_is_an_error_and_adds_nothing(self):
        self.fails('error: invalid due date: 2030-13-45', 'add', 'x', '--due', '2030-13-45')
        self.assertEqual(self.out('list', '--all'), '')

    def test_export_json_holds_the_schema_version_and_every_task(self):
        self.seed()
        data = json.loads(self.out('export', '--json'))
        self.assertEqual(data['schema_version'], 1)
        self.assertEqual([task['id'] for task in data['tasks']], [1, 2, 3])
        self.assertEqual(data['tasks'][1], {'id': 2, 'text': 'call mom', 'due': None,
                                            'done': True, 'tags': []})

    def test_database_has_a_schema_version_table(self):
        self.out('add', 'a')
        with sqlite3.connect(self.db) as connection:
            rows = connection.execute('SELECT version FROM schema_version').fetchall()
        self.assertEqual(rows, [(1,)])

    def test_data_persists_between_invocations(self):
        self.out('add', 'a')
        self.assertEqual(self.out('list'), '1. [ ] a\n')
