"""Create and remove disposable sandboxes for fix-code evaluation runs."""


class SandboxError(Exception):
    pass


def create(scenario, sandbox_dir, run_id):
    raise NotImplementedError


def cleanup(sandbox_dir, worktrees_root):
    raise NotImplementedError
