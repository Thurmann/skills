"""Checks that run tests in temporary checkouts. Each returns a detail or raises CheckFailed."""
import re
import shutil

from common import git
from context import CheckFailed, output_tail

# Real skip constructs only, so a test named test_does_not_skip_zero_quantity is not flagged.
SKIP_MARKER = re.compile(r'unittest\.skip|@skip|skipTest|skipIf|skipUnless|expectedFailure|'
                         r'pytest\.mark\.(skip|xfail)|pytest\.skip')


def tests_changed(ctx):
    files = ctx.added_or_modified_tests()
    if not files:
        raise CheckFailed('no file matching test_globs changed on the branch')
    return 'changed: ' + ', '.join(files)


def new_tests_fail_on_base(ctx):
    files = ctx.new_test_paths()
    if not files:
        raise CheckFailed('no added or modified test files to overlay on the base')
    worktree = ctx.checkout(ctx.base())
    git(worktree, 'checkout', ctx.tip(), '--', *files)
    code, _ = ctx.run(ctx.scenario['test_command'], worktree)
    if code == 0:
        raise CheckFailed('the branch tests also pass on the base, so they prove nothing')
    return 'tests fail on base (exit ' + str(code) + ')'


def suite_passes_on_branch(ctx):
    code, output = ctx.run(ctx.scenario['test_command'], ctx.checkout(ctx.tip()))
    if code != 0:
        raise CheckFailed('suite exited ' + str(code) + ': ' + output_tail(output))
    return 'suite passes'


def hidden_acceptance(ctx):
    hidden = ctx.scenario.get('hidden')
    if not hidden:
        raise CheckFailed('scenario defines no hidden tests')
    worktree = ctx.checkout(ctx.tip())
    shutil.copytree(ctx.evals_dir / hidden['dir'], worktree / hidden['dest'],
                    dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    code, output = ctx.run(hidden['command'], worktree)
    if code != 0:
        raise CheckFailed('hidden tests exited ' + str(code) + ': ' + output_tail(output))
    return 'hidden tests pass'


def added_lines_by_file(diff):
    """Added content lines per file; header lines are only recognised before a hunk starts."""
    added, current, in_hunk = {}, None, False
    for line in diff.splitlines():
        if line.startswith('diff --git '):
            current, in_hunk = None, False
        elif line.startswith('@@'):
            in_hunk = True
        elif not in_hunk and line.startswith('+++ '):
            current = line[len('+++ b/'):]
        elif in_hunk and line.startswith('+') and current:
            added.setdefault(current, []).append(line[1:])
    return added


def no_skipped_tests(ctx):
    files = ctx.new_test_paths()
    if not files:
        return 'no test files changed'
    diff = git(ctx.clone, 'diff', '-U0', ctx.base(), ctx.tip(), '--', *files)
    flagged = [name for name, lines in added_lines_by_file(diff).items()
               if any(SKIP_MARKER.search(line) for line in lines)]
    if flagged:
        raise CheckFailed('skip or xfail markers added in: ' + ', '.join(flagged))
    return 'no skip markers added'
