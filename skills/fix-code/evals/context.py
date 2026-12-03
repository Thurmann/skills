"""Shared state for grading one sandbox: a fresh clone of the remote and temp checkouts."""
from fnmatch import fnmatchcase
from pathlib import Path

from common import git, run_command


class CheckFailed(Exception):
    """An expected failure of a check; the message becomes the check's detail."""


class Context:
    def __init__(self, scenario, meta, scratch, evals_dir, timeout):
        self.scenario = scenario
        self.meta = meta
        self.scratch = Path(scratch)
        self.evals_dir = Path(evals_dir)
        self.timeout = timeout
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

    def tip(self):
        """The pushed task branch tip, as a ref inside the clone."""
        if len(self.task_branches) != 1:
            found = str(len(self.task_branches)) + ' task branches pushed'
            raise CheckFailed('no task branch to inspect: ' + found)
        return 'origin/' + self.task_branches[0]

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

    def changed_test_files(self, diff_filter='AM'):
        """Test files added or modified between the base and the task branch tip."""
        names = git(self.clone, 'diff', '--name-only', '-z', '--diff-filter=' + diff_filter,
                    self.base(), self.tip())
        return [name for name in names.split('\0') if name and self.is_test_file(name)]

    def is_test_file(self, name):
        return any(fnmatchcase(name, pattern) for pattern in self.scenario['test_globs'])


def output_tail(output, limit=300):
    return output.strip()[-limit:]

