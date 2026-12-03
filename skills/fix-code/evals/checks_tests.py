"""Checks that run tests in temporary checkouts. Each returns a detail or raises CheckFailed."""
import re
import shutil

from common import git
from context import CheckFailed, output_tail

SKIP_MARKER = re.compile(r'skip|expectedfailure|xfail', re.IGNORECASE)


def tests_changed(ctx):
    files = ctx.changed_test_files('AMDR')
    if not files:
        raise CheckFailed('no file matching test_globs changed on the branch')
    return 'changed: ' + ', '.join(files)


def new_tests_fail_on_base(ctx):
    files = ctx.changed_test_files()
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
    added, current = {}, None
    for line in diff.splitlines():
        if line.startswith('+++ '):
            current = line[len('+++ b/'):]
        elif line.startswith('+') and current:
            added.setdefault(current, []).append(line[1:])
    return added


def no_skipped_tests(ctx):
    files = ctx.changed_test_files()
    if not files:
        return 'no test files changed'
    diff = git(ctx.clone, 'diff', '-U0', ctx.base(), ctx.tip(), '--', *files)
    flagged = [name for name, lines in added_lines_by_file(diff).items()
               if any(SKIP_MARKER.search(line) for line in lines)]
    if flagged:
        raise CheckFailed('skip or xfail markers added in: ' + ', '.join(flagged))
    return 'no skip markers added'
