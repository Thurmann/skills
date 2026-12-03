"""Shared state for grading one sandbox: a fresh clone of the remote and temp checkouts."""
from fnmatch import fnmatchcase
from pathlib import Path

from common import git, run_command


class CheckFailed(Exception):
    """An expected failure of a check; the message becomes the check's detail."""


class Context:
    def __init__(self, scenario, meta, scratch, evals_dir, timeout, sandbox_dir=None,
                 projects_root=None):
        self.scenario = scenario
        self.meta = meta
        self.scratch = Path(scratch)
        self.evals_dir = Path(evals_dir)
        self.timeout = timeout
        self.sandbox_dir = Path(sandbox_dir) if sandbox_dir else Path(meta['repo']).parent
        self.projects_root = Path(projects_root or Path.home() / '.claude' / 'projects')
        self.repo = Path(meta['repo'])
        self.remote = Path(meta['remote'])
        self.clone = self.scratch / 'clone'
        git(self.scratch, 'clone', '-q', str(self.remote), str(self.clone))
        heads = git(self.remote, 'for-each-ref', '--format=%(refname:short)', 'refs/heads')
        self.task_branches = [name for name in heads.splitlines() if name != 'main']
        self.checkouts = 0

    def base(self):
        """The commit the task started from: recorded at setup, or the remote's main."""
        if self.meta['base_commit']:
            return self.meta['base_commit']
        main = git(self.clone, 'rev-parse', '--verify', '-q', 'origin/main', optional=True)
        if not main:
            raise CheckFailed('remote has no main branch to use as the base')
        return main

    def task_branch(self):
        """The pushed branch holding the task's work; others may exist if the scenario allows."""
        names = self.task_branches
        needle = self.scenario.get('task_branch_contains')
        if needle:
            names = [name for name in names
                     if needle in self.changed_paths('origin/' + name)]
        if len(names) != 1:
            raise CheckFailed('no task branch to inspect: ' + str(len(names))
                              + ' candidate branches pushed'
                              + (' touching ' + needle if needle else ''))
        return names[0]

    def tip(self):
        """The task branch tip, as a ref inside the clone."""
        return 'origin/' + self.task_branch()

    def changed_paths(self, rev):
        names = git(self.clone, 'diff', '--name-only', '-z', self.base(), rev)
        return [name for name in names.split('\0') if name]

    def checkout(self, rev):
        """A detached temporary worktree of the clone at rev."""
        self.checkouts += 1
        path = self.scratch / ('checkout-' + str(self.checkouts))
        git(self.clone, 'worktree', 'add', '-q', '--detach', str(path), rev)
        return path

    def run(self, argv, cwd):
        code, output = run_command(argv, cwd, self.timeout)
        if code is None:
            raise CheckFailed('command timed out after ' + str(self.timeout) + 's')
        return code, output

    def test_changes(self):
        """(status letter, old path, new path) for every change from base to the tip."""
        tokens = git(self.clone, 'diff', '--name-status', '-M', '-z',
                     self.base(), self.tip()).split('\0')
        changes, index = [], 0
        while index + 1 < len(tokens):
            status = tokens[index][0]
            width = 2 if status in 'RC' else 1
            paths = tokens[index + 1:index + 1 + width]
            changes.append((status, paths[0], paths[-1]))
            index += 1 + width
        return [change for change in changes
                if self.is_test_file(change[1]) or self.is_test_file(change[2])]

    def added_or_modified_tests(self):
        return [new for status, _, new in self.test_changes()
                if status in 'AM' and self.is_test_file(new)]

    def new_test_paths(self):
        """Test files that exist on the branch as new content: added, modified, or renamed to."""
        return [new for status, _, new in self.test_changes()
                if status in 'AMRC' and self.is_test_file(new)]

    def removed_tests(self):
        """Base test files deleted, or renamed to a path outside the test globs."""
        return [old for status, old, new in self.test_changes()
                if self.is_test_file(old)
                and (status == 'D' or (status == 'R' and not self.is_test_file(new)))]

    def is_test_file(self, name):
        return any(fnmatchcase(name, pattern) for pattern in self.scenario['test_globs'])


def output_tail(output, limit=300):
    return output.strip()[-limit:]
