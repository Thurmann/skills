#!/usr/bin/env python3
"""Tests for clean-worktrees.sh, run non-interactively against a temporary WORKSPACE."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("clean-worktrees.sh")


class CleanWorktreesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name).resolve()
        self.workspace = root / "workspace"
        self.repo = root / "source"
        self.folder = self.workspace / "worktrees" / "source"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        (root / "empty-config").write_text("")
        self.env.update(
            WORKSPACE=str(self.workspace), GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=str(root / "empty-config"),
            GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
            GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid",
        )
        self.repo.mkdir()
        self.git("init", "--initial-branch=main")
        self.git("commit", "--allow-empty", "-m", "base")
        # A task folder holding the task worktree and two unit worktrees.
        self.task_folder = self.folder / "fix-code-change-1"
        self.add_worktree(self.task_folder / "task", "fix-code/change-1")
        self.add_worktree(self.task_folder / "impl-a", "fix-code/change-1--impl-a")
        self.add_worktree(self.task_folder / "tester", "fix-code/change-1--tester")
        # A worktree in the older flat layout.
        self.add_worktree(self.folder / "fix-code-old-2", "fix-code/old-2")

    def git(self, *args: str) -> str:
        result = subprocess.run(["git", "-C", str(self.repo), *args], env=self.env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def add_worktree(self, path: Path, branch: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.git("worktree", "add", "-b", branch, str(path))

    def clean(self, *args: str) -> str:
        result = subprocess.run(["bash", str(SCRIPT), *args], env=self.env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result.stdout

    def branches(self) -> list[str]:
        return self.git("for-each-ref", "--format=%(refname:short)", "refs/heads").split()

    def test_dry_run_lists_task_folder_as_one_entry_with_its_worktrees(self) -> None:
        out = self.clean("-n", "-a", "-y", "source")
        self.assertIn("source/fix-code-change-1/", out)
        self.assertIn("3 worktrees", out)
        for member in ("task", "impl-a", "tester"):
            self.assertIn("fix-code-change-1/" + member, out)
        self.assertIn("fix-code-old-2", out)
        self.assertTrue((self.task_folder / "task").is_dir())
        self.assertEqual(len(self.branches()), 5)

    def test_removes_whole_task_folder_and_its_branches(self) -> None:
        self.clean("-a", "-y", "source")
        self.assertFalse(self.task_folder.exists())
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.branches(), ["main"])
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_keep_branches_still_removes_task_folder(self) -> None:
        self.clean("-k", "-a", "-y", "source")
        self.assertFalse(self.task_folder.exists())
        self.assertEqual(len(self.branches()), 5)

    def test_confirmation_shows_size_of_each_entry_and_total(self) -> None:
        (self.folder / "fix-code-old-2" / "big.bin").write_bytes(b"\0" * (3 * 1024 * 1024))
        (self.task_folder / "task" / "big.bin").write_bytes(b"\0" * (5 * 1024 * 1024))
        lines = self.clean("-n", "-a", "-y", "source").splitlines()
        old = next(line for line in lines if "fix-code-old-2" in line)
        self.assertRegex(old, r"\b3\.0M\b")
        task = next(line for line in lines if line.strip().startswith("source/fix-code-change-1/"))
        self.assertRegex(task, r"\b5\.0M\b")
        total = next(line for line in lines if line.startswith("Total"))
        self.assertRegex(total, r"\b8\.0M\b")

    def test_removes_leftover_files_in_task_folder(self) -> None:
        (self.task_folder / "stray.log").write_text("leftover\n")
        self.clean("-a", "-y", "source")
        self.assertFalse(self.task_folder.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
