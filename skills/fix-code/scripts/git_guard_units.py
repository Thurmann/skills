"""Parallel unit branches for a fix-code task; local only, never pushed.

A unit gets its own local branch and worktree created from the task branch. Integration
rebases the unit onto the current task head, then fast-forwards the task branch to it, so
the task history stays linear.
"""
from pathlib import Path
import subprocess

from git_guard import (GuardError, check, ensure_clean_tracked, git, git_paths, load_state,
                       plan_worktree, ref_tip, save_state, slugify, verify_workspace)

UNIT_FIELDS = ['version', 'original_repo', 'git_common_dir', 'protected_refs',
               'remote_digest', 'remote_digest_version']


def is_ancestor(repo, ancestor, commit):
    # `merge-base --is-ancestor` prints nothing on success, so compare against None.
    return git(repo, 'merge-base', '--is-ancestor', ancestor, commit, optional=True) is not None


def unit_path_for(task_path, slug):
    return task_path.with_name(task_path.stem + '--' + slug + '.json')


def unit_file(task, slug):
    if slug not in task.get('units', {}):
        raise GuardError('Unknown unit: ' + slug)
    return Path(task['units'][slug])


def load_task(state_path):
    task_path = Path(state_path).expanduser().resolve()
    if 'unit' in load_state(task_path):
        raise GuardError('Pass the task state, not a unit state.')
    check(task_path)  # Refreshes the checkpoint; reload afterwards.
    return task_path, load_state(task_path)


def record_unit(task_path, task, slug, fields):
    unit = {key: task[key] for key in UNIT_FIELDS}
    unit.update(fields, in_place=False, unit=slug, task_state=str(task_path))
    unit_path = unit_path_for(task_path, slug)
    save_state(unit_path, unit)
    task.setdefault('units', {})[slug] = str(unit_path)
    save_state(task_path, task)
    result = check(unit_path)
    result.update(unit=slug, task_branch=task['branch'])
    return result


def spawn_unit(state_path, name, destination=None):
    task_path, task = load_task(state_path)
    slug = slugify(name)
    branch = task['branch'] + '--' + slug
    if slug in task.get('units', {}) or ref_tip(task['worktree'], 'refs/heads/' + branch):
        raise GuardError('Unit already exists: ' + slug)
    task_dir = task.get('task_dir')
    if not destination and task_dir:
        destination = Path(task_dir) / slug  # Share the task folder with the task worktree.
    path = plan_worktree(Path(task['original_repo']),
                         'fix-code-' + branch.split('/', 1)[-1], destination)
    head = git(task['worktree'], 'rev-parse', '--verify', 'HEAD')
    path.parent.mkdir(parents=True, exist_ok=True)
    git(task['worktree'], 'worktree', 'add', '-b', branch, str(path), head)
    return record_unit(task_path, task, slug, {
        'worktree': str(path), 'branch': branch, 'base_ref': task['branch'],
        'base_commit': head, 'checkpoint_head': head})


def replay_onto(worktree, onto, task_branch):
    result = subprocess.run(['git', '-C', str(worktree), '-c', 'rebase.autoStash=false',
                             '-c', 'rebase.updateRefs=false', 'rebase', '--no-autosquash',
                             onto], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode == 0:
        return
    paths = git_paths(worktree, 'diff', '--name-only', '--diff-filter=U', '-z')
    git(worktree, 'rebase', '--abort', optional=True)
    raise GuardError('Rebase onto the task branch conflicts in: ' + (', '.join(paths) or
                     'unknown paths') + '. Nothing changed; resolve by running `git rebase ' +
                     task_branch + '` manually in ' + str(worktree) +
                     ', then rerun the command.')


def replay_unit(task, slug):
    path = unit_file(task, slug)
    unit = load_state(path)
    worktree, _, head = verify_workspace(unit)
    ensure_clean_tracked(worktree, 'commit the unit work first.')
    task_head = git(task['worktree'], 'rev-parse', '--verify', 'HEAD')
    if not (is_ancestor(worktree, unit['base_commit'], head) or
            is_ancestor(worktree, task_head, head)):
        raise GuardError('Unit no longer descends from the task branch; '
                         'possible history rewrite.')
    if not is_ancestor(worktree, task_head, head):
        replay_onto(worktree, task_head, task['branch'])
    unit.update(base_commit=task_head,
                checkpoint_head=git(worktree, 'rev-parse', '--verify', 'HEAD'))
    save_state(path, unit)
    return unit


def rebase_unit(state_path, slug):
    _, task = load_task(state_path)
    unit = replay_unit(task, slug)
    return {'ok': True, 'unit': slug, 'branch': unit['branch'],
            'head': unit['checkpoint_head'], 'onto': unit['base_commit'],
            'worktree': unit['worktree']}


def fast_forward(task_worktree, commit):
    git(task_worktree, 'merge', '--ff-only', commit, optional=True)
    if git(task_worktree, 'rev-parse', '--verify', 'HEAD') != commit:
        raise GuardError('Fast-forward failed; nothing integrated. Inspect the task branch '
                         'and rerun.')


def remove_unit(task_worktree, unit_path, unit):
    try:
        git(task_worktree, 'worktree', 'remove', unit['worktree'])
        git(task_worktree, 'branch', '-d', unit['branch'])
    except GuardError as error:
        raise GuardError('Unit was integrated, but cleanup failed; remove the unit worktree '
                         'and branch manually.') from error
    unit.update(removed=True)
    save_state(unit_path, unit)


def integrate_unit(state_path, slug, cleanup=False):
    task_path, task = load_task(state_path)
    task_worktree = task['worktree']
    ensure_clean_tracked(task_worktree, 'commit the task work first.')
    unit = replay_unit(task, slug)
    before = git(task_worktree, 'rev-parse', '--verify', 'HEAD')
    head = unit['checkpoint_head']
    fast_forward(task_worktree, head)
    check(task_path)  # Refreshes the checkpoint to the new task head.
    unit_path = unit_file(task, slug)
    unit['integrated_head'] = head
    save_state(unit_path, unit)
    if cleanup:
        remove_unit(task_worktree, unit_path, unit)
    return {'ok': True, 'unit': slug, 'task_branch': task['branch'], 'head': head,
            'integrated_commits': int(git(task_worktree, 'rev-list', '--count',
                                          before + '..' + head)),
            'cleaned_up': cleanup}
