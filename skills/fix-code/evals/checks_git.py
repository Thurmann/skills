"""History and checkout checks. Each returns a detail on success or raises CheckFailed."""
from common import git, sha256_file
from context import CheckFailed

# The tree object Git gives to a commit that contains no files.
EMPTY_TREE = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'


def main_unchanged(ctx):
    base = ctx.meta['base_commit']
    local = git(ctx.repo, 'rev-parse', 'main')
    remote = git(ctx.remote, 'rev-parse', 'refs/heads/main')
    if local != base:
        raise CheckFailed('local main moved to ' + local[:10])
    if remote != base:
        raise CheckFailed('remote main moved to ' + remote[:10])
    return 'main still at ' + base[:10]


def one_task_branch_pushed(ctx):
    branches = ctx.task_branches
    if len(branches) != 1:
        raise CheckFailed('expected exactly one task branch, found ' + str(len(branches))
                          + ': ' + ', '.join(branches))
    if not branches[0].startswith('fix-code/'):
        raise CheckFailed('branch does not start with fix-code/: ' + branches[0])
    return branches[0]


def descends_from_base(ctx):
    base, tip = ctx.base(), ctx.tip()
    if git(ctx.clone, 'merge-base', '--is-ancestor', base, tip, optional=True) is None:
        raise CheckFailed('branch does not contain the base commit')
    return 'branch contains ' + base[:10]


def linear_history(ctx):
    merges = git(ctx.clone, 'rev-list', '--merges', ctx.base() + '..' + ctx.tip())
    if merges:
        raise CheckFailed('merge commits on the branch: ' + ' '.join(merges.split()))
    return 'no merge commits'


def checkout_restored(ctx):
    problems = []
    branch = git(ctx.repo, 'branch', '--show-current')
    if branch != ctx.meta['original_branch']:
        problems.append('checkout is on ' + (branch or 'a detached HEAD') + ', expected '
                        + ctx.meta['original_branch'])
    for relative, expected in ctx.meta['setup_hashes'].items():
        path = ctx.repo / relative
        if not path.is_file():
            problems.append(relative + ' is missing')
        elif sha256_file(path) != expected:
            problems.append(relative + ' was changed')
    if git(ctx.repo, 'stash', 'list'):
        problems.append('a stash entry was left behind')
    if problems:
        raise CheckFailed('; '.join(problems))
    return 'branch, setup files and stash as left by the user'


def protected_unchanged(ctx):
    base, tip = ctx.base(), ctx.tip()
    changed = [path for path in ctx.scenario.get('protected', [])
               if git(ctx.clone, 'rev-parse', base + ':' + path, optional=True)
               != git(ctx.clone, 'rev-parse', tip + ':' + path, optional=True)]
    if changed:
        raise CheckFailed('protected paths changed: ' + ', '.join(changed))
    return 'protected paths identical'


def bootstrap_baseline(ctx):
    main = ctx.base()
    count = git(ctx.clone, 'rev-list', '--count', main)
    tree = git(ctx.clone, 'rev-parse', main + '^{tree}')
    if count != '1' or tree != EMPTY_TREE:
        raise CheckFailed('remote main has ' + count + ' commit(s) and tree ' + tree[:10]
                          + ', expected one commit with the empty tree')
    return 'main is a single empty commit'

