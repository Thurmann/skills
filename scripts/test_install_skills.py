#!/usr/bin/env python3
"""Tests for install-skills.py, run against a temporary HOME and WORKSPACE."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
INSTALLER = REPO / "scripts" / "install-skills.py"
SKILLS = sorted(p.name for p in (REPO / "skills").iterdir() if (p / "SKILL.md").is_file())
SCRIPTS = {
    "open-prs.sh": Path("open-prs.sh"),
    "clean-worktrees.sh": Path("worktrees") / "clean-worktrees.sh",
}


class InstallSkillsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name) / "home"
        self.workspace = Path(self._tmp.name) / "workspace"
        (self.home / ".claude").mkdir(parents=True)
        self.targets = [self.home / ".agents" / "skills", self.home / ".claude" / "skills"]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_installer(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, HOME=str(self.home), WORKSPACE=str(self.workspace))
        result = subprocess.run(
            [sys.executable, str(INSTALLER), *args], env=env, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result

    def assert_linked(self, path: Path, source: Path) -> None:
        self.assertTrue(path.is_symlink(), f"{path} is not a symlink")
        target = Path(os.readlink(path))
        self.assertTrue(target.is_absolute(), f"{path} -> {target} is not absolute")
        self.assertEqual(target, source)

    def assert_all_linked(self) -> None:
        for root in self.targets:
            for name in SKILLS:
                self.assert_linked(root / name, REPO / "skills" / name)
        for name, relative in SCRIPTS.items():
            self.assert_linked(self.workspace / relative, REPO / "scripts" / name)

    def test_links_skills_and_scripts_by_default(self) -> None:
        self.run_installer()
        self.assert_all_linked()

    def test_replaces_copied_folders_and_files_with_links(self) -> None:
        self.run_installer("--copy")
        self.run_installer()
        self.assert_all_linked()

    def test_replaces_stale_links(self) -> None:
        elsewhere = Path(self._tmp.name) / "elsewhere"
        elsewhere.mkdir()
        for root in self.targets:
            root.mkdir(parents=True)
            (root / SKILLS[0]).symlink_to(elsewhere)
        self.run_installer()
        self.assert_all_linked()

    def test_rerun_is_idempotent(self) -> None:
        self.run_installer()
        self.run_installer()
        self.assert_all_linked()

    def test_keeps_unrelated_skills(self) -> None:
        unrelated = self.targets[1] / "someone-elses-skill"
        unrelated.mkdir(parents=True)
        self.run_installer()
        self.assertTrue(unrelated.is_dir() and not unrelated.is_symlink())

    def test_copy_installs_real_copies_over_links(self) -> None:
        self.run_installer()
        self.run_installer("--copy")
        for root in self.targets:
            for name in SKILLS:
                path = root / name
                self.assertFalse(path.is_symlink(), f"{path} is still a symlink")
                self.assertTrue((path / "SKILL.md").is_file())
        for relative in SCRIPTS.values():
            path = self.workspace / relative
            self.assertFalse(path.is_symlink())
            self.assertTrue(path.is_file())

    def test_dry_run_changes_nothing(self) -> None:
        self.run_installer("--dry-run")
        for root in self.targets:
            self.assertFalse(root.exists())
        self.assertFalse(self.workspace.exists())


if __name__ == "__main__":
    unittest.main()
