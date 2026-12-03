"""Create and remove disposable sandboxes for fix-code evaluation runs."""
import json
from pathlib import Path, PurePosixPath
import shutil

from common import EVALS, EvalError, git, git_env, sha256_file

# Fixed identity and dates make the base commit identical on every run.
EMAIL = 'fixture@example.invalid'
COMMIT_ENV = dict(GIT_AUTHOR_NAME='Fixture Author', GIT_AUTHOR_EMAIL=EMAIL,
                  GIT_COMMITTER_NAME='Fixture Author', GIT_COMMITTER_EMAIL=EMAIL,
                  GIT_AUTHOR_DATE='2020-01-01T00:00:00+0000',
                  GIT_COMMITTER_DATE='2020-01-01T00:00:00+0000')


class SandboxError(Exception):
    pass


def safe_path(repo, relative):
    parts = PurePosixPath(relative)
    if parts.is_absolute() or '..' in parts.parts:
        raise EvalError('setup path escapes the repository: ' + relative)
    return Path(repo) / relative


def apply_setup(repo, actions):
    """Apply setup actions; return the sha256 of every file they touched."""
    hashes = {}
    for action in actions:
        if 'modify' in action:
            path = safe_path(repo, action['modify'])
            with open(path, 'a') as handle:
                handle.write(action['append'])
            hashes[action['modify']] = sha256_file(path)
        else:
            path = safe_path(repo, action['create'])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(action['text'])
            hashes[action['create']] = sha256_file(path)
    return hashes


def commit_fixture(repo, remote, fixture):
    shutil.copytree(EVALS / 'fixtures' / fixture, repo,
                    ignore=shutil.ignore_patterns('__pycache__'))
    env = dict(git_env(), **COMMIT_ENV)
    git(repo, 'init', '-q', '--initial-branch=main')
    git(repo, 'config', 'user.name', 'Fixture Eval')
    git(repo, 'config', 'user.email', 'eval@example.invalid')
    git(repo, 'add', '--all')
    git(repo, 'commit', '-q', '-m', 'Fixture base', env=env)
    git(repo, 'remote', 'add', 'origin', str(remote))
    git(repo, 'push', '-q', 'origin', 'main')
    return git(repo, 'rev-parse', 'main')


def create(scenario, sandbox_dir, run_id):
    """Build repo/ and remote.git under sandbox_dir; return and save the metadata."""
    sandbox_dir = Path(sandbox_dir)
    repo = sandbox_dir / ('fixeval-' + scenario['id'] + '-' + run_id)
    remote = sandbox_dir / 'remote.git'
    git(sandbox_dir, 'init', '-q', '--bare', '--initial-branch=main', str(remote))
    meta = dict(scenario=scenario['id'], base_commit=None, original_branch=None,
                repo=str(repo), remote=str(remote), setup_hashes={})
    if scenario['fixture']:
        meta['base_commit'] = commit_fixture(repo, remote, scenario['fixture'])
        meta['original_branch'] = 'main'
        meta['setup_hashes'] = apply_setup(repo, scenario.get('setup', []))
    else:
        repo.mkdir()
    (sandbox_dir / 'meta.json').write_text(json.dumps(meta, indent=2) + '\n')
    return meta


def worktree_paths(repo):
    if not (Path(repo) / '.git').exists():
        return []
    listing = git(repo, 'worktree', 'list', '--porcelain')
    return [Path(line[len('worktree '):]) for line in listing.splitlines()
            if line.startswith('worktree ')]


def cleanup(sandbox_dir, worktrees_root):
    """Remove the sandbox, and only the task worktrees that belong to its repository."""
    sandbox_dir = Path(sandbox_dir).resolve()
    meta_path = sandbox_dir / 'meta.json'
    if not meta_path.is_file():
        raise SandboxError('not a sandbox (no meta.json): ' + str(sandbox_dir))
    repo = Path(json.loads(meta_path.read_text())['repo']).resolve()
    if repo.parent != sandbox_dir or not repo.name.startswith('fixeval-'):
        raise SandboxError('unexpected repository location: ' + str(repo))
    task_folder = Path(worktrees_root).resolve() / repo.name
    for path in worktree_paths(repo):
        resolved = path.resolve()
        if resolved != repo and task_folder in resolved.parents:
            git(repo, 'worktree', 'remove', '--force', str(resolved))
    if task_folder.is_dir() and not task_folder.is_symlink():
        shutil.rmtree(task_folder)
    shutil.rmtree(sandbox_dir)
