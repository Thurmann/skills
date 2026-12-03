#!/usr/bin/env python3
"""Exercise unit branches in disposable repositories; no network calls."""
from pathlib import Path
import unittest

from test_git_guard import GuardFixture


class UnitBranchTests(GuardFixture):
    def spawn(self, task, name, expected=0):
        return self.guard('spawn-unit', '--state', task['state'], '--name', name,
                          '--worktree', self.root/'units'/name, expected=expected)

    def integrate(self, task, name, *extra, expected=0):
        return self.guard('integrate-unit', '--state', task['state'], '--unit', name,
                          *extra, expected=expected)

    def unit_commit(self, unit, filename, text):
        worktree = Path(unit['worktree'])
        (worktree/filename).write_text(text)
        self.git(worktree, 'add', filename)
        self.git(worktree, 'commit', '-m', 'Unit work on ' + filename)

    def branches(self):
        return self.git(self.repo, 'for-each-ref', '--format=%(refname)', 'refs/heads')

    def has_git_marker(self, worktree, marker):
        path = Path(self.git(worktree, 'rev-parse', '--git-path', marker))
        return (path if path.is_absolute() else Path(worktree)/path).exists()

    def test_spawn_creates_separate_unit_branch_and_worktree(self):
        task = self.start()
        task_head = self.git(task['worktree'], 'rev-parse', 'HEAD')
        main = self.git(self.repo, 'rev-parse', 'main')
        unit = self.spawn(task, 'tester')
        self.assertEqual(unit['unit'], 'tester')
        self.assertEqual(unit['task_branch'], task['branch'])
        self.assertEqual(unit['branch'], task['branch'] + '--tester')
        self.assertNotEqual(unit['worktree'], task['worktree'])
        self.assertEqual(self.git(unit['worktree'], 'symbolic-ref', '--short', 'HEAD'),
                         unit['branch'])
        self.guard('check', '--state', unit['state'])
        self.assertEqual(self.git(task['worktree'], 'rev-parse', 'HEAD'), task_head)
        self.assertEqual(self.git(task['worktree'], 'symbolic-ref', '--short', 'HEAD'),
                         task['branch'])
        self.assertEqual(self.git(self.repo, 'rev-parse', 'main'), main)

    def test_parallel_units_integrate_as_linear_fast_forwards(self):
        task = self.start()
        base = self.git(task['worktree'], 'rev-parse', 'HEAD')
        alpha = self.spawn(task, 'alpha')
        beta = self.spawn(task, 'beta')
        self.unit_commit(alpha, 'alpha.txt', 'alpha\n')
        self.unit_commit(beta, 'beta.txt', 'beta\n')
        alpha_head = self.git(alpha['worktree'], 'rev-parse', 'HEAD')
        first = self.integrate(task, 'alpha')
        self.assertEqual(first['integrated_commits'], 1)
        self.assertEqual(self.git(task['worktree'], 'rev-parse', 'HEAD'), alpha_head)
        second = self.integrate(task, 'beta')
        self.assertEqual(second['integrated_commits'], 1)
        self.assertEqual(self.git(task['worktree'], 'ls-tree', '--name-only', 'HEAD').split(),
                         ['alpha.txt', 'app.txt', 'beta.txt'])
        self.assertEqual(self.git(self.repo, 'rev-list', '--merges', base + '..' + task['branch']),
                         '')
        parents = self.git(self.repo, 'rev-list', '--parents', base + '..' + task['branch'])
        self.assertEqual(len(parents.splitlines()), 2)
        for line in parents.splitlines():
            self.assertEqual(len(line.split()), 2)
        self.assertEqual(self.git(self.repo, 'rev-parse', 'main'), base)

    def test_conflicting_unit_is_refused_and_resolved_manually(self):
        task = self.start()
        alpha = self.spawn(task, 'alpha')
        beta = self.spawn(task, 'beta')
        self.unit_commit(alpha, 'app.txt', 'alpha\n')
        self.unit_commit(beta, 'app.txt', 'beta\n')
        self.integrate(task, 'alpha')
        task_before = self.git(task['worktree'], 'rev-parse', 'HEAD')
        beta_before = self.git(beta['worktree'], 'rev-parse', 'HEAD')
        result = self.integrate(task, 'beta', expected=2)
        self.assertIn('app.txt', result['error'])
        self.assertEqual(self.git(task['worktree'], 'rev-parse', 'HEAD'), task_before)
        self.assertEqual(self.git(beta['worktree'], 'rev-parse', 'HEAD'), beta_before)
        self.assertFalse(self.has_git_marker(beta['worktree'], 'rebase-merge'))
        self.assertFalse(self.has_git_marker(beta['worktree'], 'rebase-apply'))
        # Manual resolution in the unit worktree, then rerun the integration.
        self.command(['git', '-C', beta['worktree'], 'rebase', task['branch']], expected=1)
        (Path(beta['worktree'])/'app.txt').write_text('alpha\nbeta\n')
        self.git(beta['worktree'], 'add', 'app.txt')
        self.git(beta['worktree'], '-c', 'core.editor=true', 'rebase', '--continue')
        self.integrate(task, 'beta')
        self.assertEqual(self.git(task['worktree'], 'rev-parse', 'HEAD'),
                         self.git(beta['worktree'], 'rev-parse', 'HEAD'))
        self.assertEqual((Path(task['worktree'])/'app.txt').read_text(), 'alpha\nbeta\n')

    def test_rebase_unit_moves_unit_without_moving_task(self):
        task = self.start()
        alpha = self.spawn(task, 'alpha')
        beta = self.spawn(task, 'beta')
        self.unit_commit(alpha, 'alpha.txt', 'alpha\n')
        self.unit_commit(beta, 'beta.txt', 'beta\n')
        self.integrate(task, 'alpha')
        task_head = self.git(task['worktree'], 'rev-parse', 'HEAD')
        result = self.guard('rebase-unit', '--state', task['state'], '--unit', 'beta')
        self.assertEqual(result['onto'], task_head)
        self.assertEqual(self.git(task['worktree'], 'rev-parse', 'HEAD'), task_head)
        self.assertEqual(self.git(beta['worktree'], 'rev-parse', 'HEAD^'), task_head)
        self.integrate(task, 'beta')
        self.assertEqual(self.git(task['worktree'], 'rev-parse', 'HEAD'),
                         self.git(beta['worktree'], 'rev-parse', 'HEAD'))

    def test_integrate_cleanup_removes_unit_worktree_and_branch(self):
        task = self.start()
        alpha = self.spawn(task, 'alpha')
        self.unit_commit(alpha, 'alpha.txt', 'alpha\n')
        result = self.integrate(task, 'alpha', '--cleanup')
        self.assertTrue(result['cleaned_up'])
        self.assertFalse(Path(alpha['worktree']).exists())
        self.assertNotIn('refs/heads/' + alpha['branch'], self.branches().split())
        self.guard('check', '--state', task['state'])

    def test_refuses_unit_state_as_task_state(self):
        task = self.start()
        unit = self.spawn(task, 'alpha')
        result = self.guard('spawn-unit', '--state', unit['state'], '--name', 'beta', expected=2)
        self.assertIn('Pass the task state, not a unit state.', result['error'])

    def test_refuses_duplicate_unit_name(self):
        task = self.start()
        self.spawn(task, 'alpha')
        result = self.spawn(task, 'alpha', expected=2)
        self.assertIn('Unit already exists', result['error'])

    def test_refuses_dirty_unit_worktree(self):
        task = self.start()
        alpha = self.spawn(task, 'alpha')
        (Path(alpha['worktree'])/'app.txt').write_text('uncommitted\n')
        result = self.integrate(task, 'alpha', expected=2)
        self.assertIn('commit the unit work first', result['error'])

    def test_refuses_dirty_task_worktree_on_integrate(self):
        task = self.start()
        alpha = self.spawn(task, 'alpha')
        self.unit_commit(alpha, 'alpha.txt', 'alpha\n')
        task_head = self.git(task['worktree'], 'rev-parse', 'HEAD')
        (Path(task['worktree'])/'app.txt').write_text('uncommitted\n')
        result = self.integrate(task, 'alpha', expected=2)
        self.assertIn('commit the task work first', result['error'])
        self.assertEqual(self.git(task['worktree'], 'rev-parse', 'HEAD'), task_head)

    def test_refuses_unknown_unit(self):
        task = self.start()
        result = self.integrate(task, 'nobody', expected=2)
        self.assertIn('Unknown unit', result['error'])

    def test_main_stays_protected_through_unit_flow(self):
        main = self.git(self.repo, 'rev-parse', 'main')
        task = self.start()
        alpha = self.spawn(task, 'alpha')
        self.unit_commit(alpha, 'alpha.txt', 'alpha\n')
        self.integrate(task, 'alpha', '--cleanup')
        self.guard('check', '--state', task['state'])
        self.assertEqual(self.git(self.repo, 'rev-parse', 'main'), main)
        self.assertEqual(self.git(self.repo, 'branch', '--show-current'), 'main')


class TaskFolderTests(GuardFixture):
    """Default worktrees of one task share a task folder, so it can be removed as one."""

    def setUp(self):
        super().setUp()
        self.env['HOME'] = str(self.root/'home')
        self.repo_folder = self.root/'home'/'workspace'/'worktrees'/'source'

    def default_start(self, *extra):
        return self.guard('start', '--repo', self.repo, '--name', 'fixture change',
                          '--base', 'main', *extra)

    def test_default_task_worktree_is_inside_its_task_folder(self):
        task = self.default_start()
        worktree = Path(task['worktree'])
        self.assertEqual(worktree.name, 'task')
        self.assertEqual(worktree.parent.parent, self.repo_folder.resolve())
        self.assertEqual(worktree.parent.name, 'fix-code-' + task['branch'].split('/', 1)[1])

    def test_default_units_share_the_task_folder(self):
        task = self.default_start()
        alpha = self.guard('spawn-unit', '--state', task['state'], '--name', 'Impl Alpha')
        tester = self.guard('spawn-unit', '--state', task['state'], '--name', 'tester')
        folder = Path(task['worktree']).parent
        self.assertEqual(Path(alpha['worktree']), folder/'impl-alpha')
        self.assertEqual(Path(tester['worktree']), folder/'tester')
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['impl-alpha', 'task', 'tester'])

    def test_relocate_default_uses_a_task_folder(self):
        task = self.guard('start', '--repo', self.repo, '--name', 'fixture change',
                          '--base', 'main', '--in-place')
        moved = self.guard('relocate', '--state', task['state'])
        worktree = Path(moved['worktree'])
        self.assertEqual(worktree.name, 'task')
        self.assertEqual(worktree.parent.parent, self.repo_folder.resolve())
        unit = self.guard('spawn-unit', '--state', task['state'], '--name', 'alpha')
        self.assertEqual(Path(unit['worktree']), worktree.parent/'alpha')

    def test_custom_task_worktree_keeps_flat_unit_default(self):
        task = self.default_start('--worktree', self.root/'elsewhere')
        unit = self.guard('spawn-unit', '--state', task['state'], '--name', 'alpha')
        self.assertEqual(Path(unit['worktree']).resolve(), self.repo_folder.resolve() /
                         ('fix-code-' + task['branch'].split('/', 1)[1] + '--alpha'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
