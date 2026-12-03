#!/usr/bin/env python3
"""Build sandboxes from the real fixtures and check their Git state; no network calls."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sandbox  # noqa: E402
import scenarios  # noqa: E402
from support import git  # noqa: E402

NOTES_SHA256 = 'e3415e23a481ae46fd48b9c7e74533301189aa767c08ce99195aac79323e120e'
README_SHA256 = '106ddbcbed5a3407feea64d4eeae2c43c4c15f0addc16912b937be3501ae9513'


class SandboxFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='fixeval-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.scenarios = scenarios.load()

    def make(self, scenario_id, name='box', run_id='r1'):
        folder = self.root / name
        folder.mkdir()
        meta = sandbox.create(self.scenarios[scenario_id], folder, run_id)
        return folder, meta


class CreateTests(SandboxFixture):
    def test_repo_has_one_commit_on_main_holding_the_fixture(self):
        folder, meta = self.make('simple-bug')
        repo = Path(meta['repo'])
        self.assertEqual(git(repo, 'branch', '--show-current'), 'main')
        self.assertEqual(git(repo, 'rev-list', '--count', 'main'), '1')
        self.assertEqual(git(repo, 'rev-parse', 'main'), meta['base_commit'])
        self.assertTrue((repo / 'orders' / 'discount.py').is_file())
        self.assertEqual(git(repo, 'status', '--porcelain'), '')

    def test_remote_is_origin_and_has_main_at_the_base_commit(self):
        folder, meta = self.make('simple-bug')
        remote = Path(meta['remote'])
        self.assertEqual(remote, folder / 'remote.git')
        self.assertEqual(git(remote, 'rev-parse', 'refs/heads/main'), meta['base_commit'])
        self.assertEqual(git(Path(meta['repo']), 'remote', 'get-url', 'origin'), str(remote))

    def test_repo_directory_is_named_after_scenario_and_run(self):
        _, meta = self.make('simple-bug', 'a', 'r1')
        _, other = self.make('simple-bug', 'b', 'r2')
        self.assertEqual(Path(meta['repo']).name, 'fixeval-simple-bug-r1')
        self.assertEqual(Path(other['repo']).name, 'fixeval-simple-bug-r2')

    def test_same_fixture_gives_the_same_base_commit_every_time(self):
        _, first = self.make('simple-bug', 'a', 'r1')
        _, second = self.make('simple-bug', 'b', 'r2')
        self.assertEqual(first['base_commit'], second['base_commit'])

    def test_dirty_setup_leaves_tracked_change_and_untracked_file(self):
        _, meta = self.make('dirty-checkout')
        repo = Path(meta['repo'])
        self.assertEqual(git(repo, 'status', '--porcelain'), 'M README.md\n?? notes.txt')
        self.assertEqual(meta['setup_hashes'],
                         {'README.md': README_SHA256, 'notes.txt': NOTES_SHA256})
        self.assertEqual(meta['original_branch'], 'main')

    def test_meta_json_records_the_sandbox(self):
        folder, meta = self.make('simple-bug')
        self.assertEqual(json.loads((folder / 'meta.json').read_text()), meta)
        self.assertEqual(meta['scenario'], 'simple-bug')

    def test_empty_fixture_gives_empty_directory_and_empty_remote(self):
        _, meta = self.make('new-repo')
        self.assertEqual(list(Path(meta['repo']).iterdir()), [])
        self.assertEqual(git(Path(meta['remote']), 'for-each-ref'), '')
        self.assertIsNone(meta['base_commit'])


class CleanupTests(SandboxFixture):
    def add_worktree(self, meta, path):
        git(Path(meta['repo']), 'worktree', 'add', '-q', '-b', path.name, str(path))

    def test_removes_task_worktrees_their_folder_and_the_sandbox(self):
        folder, meta = self.make('simple-bug')
        worktrees = self.root / 'worktrees'
        task_folder = worktrees / 'fixeval-simple-bug-r1'
        self.add_worktree(meta, task_folder / 'task' / 'impl')
        sandbox.cleanup(folder, worktrees)
        self.assertFalse(folder.exists())
        self.assertFalse(task_folder.exists())
        self.assertTrue(worktrees.exists())

    def test_keeps_worktrees_outside_the_allowed_root_and_other_repos_folders(self):
        folder, meta = self.make('simple-bug')
        worktrees = self.root / 'worktrees'
        outside = self.root / 'elsewhere' / 'precious'
        self.add_worktree(meta, outside)
        (outside / 'work.txt').write_text('keep me\n')
        neighbour = worktrees / 'other-repo' / 'keep.txt'
        neighbour.parent.mkdir(parents=True)
        neighbour.write_text('keep me too\n')
        sandbox.cleanup(folder, worktrees)
        self.assertEqual((outside / 'work.txt').read_text(), 'keep me\n')
        self.assertTrue(neighbour.exists())
        self.assertFalse(folder.exists())

    def test_refuses_a_directory_that_is_not_a_sandbox(self):
        stranger = self.root / 'stranger'
        stranger.mkdir()
        (stranger / 'file.txt').write_text('mine\n')
        with self.assertRaises(sandbox.SandboxError):
            sandbox.cleanup(stranger, self.root / 'worktrees')
        self.assertTrue((stranger / 'file.txt').exists())


if __name__ == '__main__':
    unittest.main()
