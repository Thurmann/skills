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

    def seed(self):
        todo(self.db, 'add', 'buy milk', '--due', '2030-01-31', '--tag', 'shop',
             '--tag', 'home')
        todo(self.db, 'add', 'call mom')
        todo(self.db, 'add', 'file taxes', '--tag', 'home')
        todo(self.db, 'done', '2')

    def test_add_prints_the_new_id_and_text(self):
        self.assertEqual(todo(self.db, 'add', 'buy milk'), (0, 'added 1: buy milk\n', ''))
        self.assertEqual(todo(self.db, 'add', 'call mom'), (0, 'added 2: call mom\n', ''))

    def test_list_shows_open_tasks_with_due_date_and_sorted_tags(self):
        self.seed()
        self.assertEqual(todo(self.db, 'list'),
                         (0, '1. [ ] buy milk (due 2030-01-31) #home #shop\n'
                             '3. [ ] file taxes #home\n', ''))

    def test_list_all_includes_done_tasks(self):
        self.seed()
        self.assertEqual(todo(self.db, 'list', '--all')[1],
                         '1. [ ] buy milk (due 2030-01-31) #home #shop\n'
                         '2. [x] call mom\n'
                         '3. [ ] file taxes #home\n')

    def test_list_filters_by_tag(self):
        self.seed()
        self.assertEqual(todo(self.db, 'list', '--tag', 'shop')[1],
                         '1. [ ] buy milk (due 2030-01-31) #home #shop\n')
        self.assertEqual(todo(self.db, 'list', '--tag', 'none'), (0, '', ''))

    def test_list_json_shape(self):
        self.seed()
        code, out, _ = todo(self.db, 'list', '--all', '--json')
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [
            {'id': 1, 'text': 'buy milk', 'due': '2030-01-31', 'done': False,
             'tags': ['home', 'shop']},
            {'id': 2, 'text': 'call mom', 'due': None, 'done': True, 'tags': []},
            {'id': 3, 'text': 'file taxes', 'due': None, 'done': False, 'tags': ['home']}])

    def test_done_and_remove_report_the_id(self):
        todo(self.db, 'add', 'a')
        self.assertEqual(todo(self.db, 'done', '1'), (0, 'done 1\n', ''))
        self.assertEqual(todo(self.db, 'remove', '1'), (0, 'removed 1\n', ''))
        self.assertEqual(todo(self.db, 'list', '--all'), (0, '', ''))

    def test_ids_are_not_reused_after_remove(self):
        todo(self.db, 'add', 'a')
        todo(self.db, 'remove', '1')
        self.assertEqual(todo(self.db, 'add', 'b')[1], 'added 2: b\n')

    def test_unknown_id_is_an_error(self):
        for command in ('done', 'remove'):
            self.assertEqual(todo(self.db, command, '9'),
                             (1, '', 'error: no such task: 9\n'))

    def test_invalid_due_date_is_an_error_and_adds_nothing(self):
        self.assertEqual(todo(self.db, 'add', 'x', '--due', '2030-13-45'),
                         (1, '', 'error: invalid due date: 2030-13-45\n'))
        self.assertEqual(todo(self.db, 'list', '--all'), (0, '', ''))

    def test_export_json_holds_the_schema_version_and_every_task(self):
        self.seed()
        code, out, _ = todo(self.db, 'export', '--json')
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data['schema_version'], 1)
        self.assertEqual([task['id'] for task in data['tasks']], [1, 2, 3])
        self.assertEqual(data['tasks'][1], {'id': 2, 'text': 'call mom', 'due': None,
                                            'done': True, 'tags': []})

    def test_database_has_a_schema_version_table(self):
        todo(self.db, 'add', 'a')
        with sqlite3.connect(self.db) as connection:
            rows = connection.execute('SELECT version FROM schema_version').fetchall()
        self.assertEqual(rows, [(1,)])

    def test_data_persists_between_invocations(self):
        todo(self.db, 'add', 'a')
        self.assertEqual(todo(self.db, 'list')[1], '1. [ ] a\n')
