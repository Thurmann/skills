#!/usr/bin/env python3
"""pm.py behavior added after review: worktree access, repo-matched PR URLs, timeout,
resuming a session, keeping the previous status, and pending instances."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import unittest
import uuid

from pm_test_support import (
    BRIEF, PR_API, SLEEP_BODY, RunBase, pid_alive, wait_until,
)

GHE_PR = "https://ghe.example.com/acme/api/pull/7"
MIXED_STDOUT = json.dumps({
    "type": "result", "is_error": False,
    "result": f"Depends on https://github.com/acme/infra/pull/4. Opened {PR_API}. Also {GHE_PR}.",
})


class WorktreeAccessTest(RunBase):
    def test_worktree_root_flag_is_passed_as_add_dir(self) -> None:
        root = self.tmp / "trees"
        proc = self.run_instance("--worktree-root", str(root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        argv = self.argv_log()["argv"]
        self.assertEqual(argv[argv.index("--add-dir") + 1], str(root))
        self.assertTrue(root.is_dir())

    def test_default_worktree_root_is_created(self) -> None:
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.worktree_root.is_dir())


class RepoPrFilterTest(RunBase):
    def set_origin(self, url: str) -> None:
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", url], check=True)

    def run_mixed(self) -> list[str]:
        proc = self.run_instance(env_update={"FAKE_CLAUDE_STDOUT": MIXED_STDOUT})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return self.status()["pr_urls"]

    def test_https_origin_keeps_only_own_repo_prs(self) -> None:
        self.set_origin("https://github.com/acme/api.git")
        self.assertEqual(self.run_mixed(), [PR_API])

    def test_ssh_origin_keeps_only_own_repo_prs(self) -> None:
        self.set_origin("git@github.com:acme/api.git")
        self.assertEqual(self.run_mixed(), [PR_API])

    def test_enterprise_host_origin_matches_its_host(self) -> None:
        self.set_origin("https://ghe.example.com/acme/api")
        self.assertEqual(self.run_mixed(), [GHE_PR])

    def test_no_remote_keeps_all_github_prs(self) -> None:
        self.assertEqual(self.run_mixed(), ["https://github.com/acme/infra/pull/4", PR_API])


class TimeoutTest(RunBase):
    def test_timeout_marks_timed_out_and_kills_child(self) -> None:
        pid_file = self.tmp / "child.pid"
        sleeper = self.make_fake_claude(SLEEP_BODY, name="sleepy-claude")
        proc = self.run_instance(claude=sleeper, env_update={
            "FAKE_CLAUDE_PID_FILE": str(pid_file), "PLAN_CODE_TIMEOUT_S": "1",
        })
        self.assertEqual(proc.returncode, 1, proc.stderr)
        status = self.status()
        self.assertEqual(status["state"], "timed_out")
        self.assertIsNone(status["exit_code"])
        child = int(pid_file.read_text())
        self.assertTrue(wait_until(lambda: not pid_alive(child), 5))


class ResumeTest(RunBase):
    def test_resume_session_uses_resume_flag_and_raw_brief(self) -> None:
        session = str(uuid.uuid4())
        proc = self.run_instance("--resume-session", session)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.argv_log()["argv"], [
            "-p", BRIEF, "--permission-mode", "auto",
            "--resume", session, "--output-format", "json",
            "--add-dir", str(self.worktree_root),
        ])
        self.assertEqual(self.status()["session_id"], session)

    def test_invalid_resume_session_rejected(self) -> None:
        proc = self.run_instance("--resume-session", "not-a-uuid")
        self.assertEqual(proc.returncode, 2)
        self.assertFalse(self.log.exists())

    def test_rerun_keeps_previous_status(self) -> None:
        self.assertEqual(self.run_instance().returncode, 0)
        first = self.status()
        self.assertEqual(self.run_instance().returncode, 0)
        prev = json.loads((self.status_path().parent / "status.prev.json").read_text())
        self.assertEqual(prev["session_id"], first["session_id"])
        self.assertEqual(prev["pr_urls"], first["pr_urls"])
        self.assertNotEqual(self.status()["session_id"], first["session_id"])


class PendingTest(RunBase):
    def test_brief_without_status_is_listed_as_pending(self) -> None:
        waiting = self.plan / "instances" / "web"
        waiting.mkdir(parents=True)
        (waiting / "brief.md").write_text(BRIEF)
        proc = self.pm("status", "--plan-dir", str(self.plan))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "web\tpending\t\t-\n")


if __name__ == "__main__":
    unittest.main()
