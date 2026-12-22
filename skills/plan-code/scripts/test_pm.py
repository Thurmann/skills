#!/usr/bin/env python3
"""Tests for pm.py run/status/new-plan through its CLI, with a fake claude executable."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pm_test_support import (  # noqa: E402
    PM, PROMPT, PR_API, PR_WEB, OK_STDOUT, STDIN_BODY, PmTestCase, RunBase,
)


class NewPlanTest(PmTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = self.tmp / "root"

    def test_creates_plan_dir_and_prints_absolute_path(self) -> None:
        proc = self.pm("new-plan", "--slug", "my-plan", "--root", str(self.root),
                       "--date", "2026-05-01")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = Path(proc.stdout.strip())
        expected = self.root / "plans" / "2026-05-01-my-plan"
        self.assertTrue(out.is_absolute(), proc.stdout)
        self.assertEqual(out.resolve(), expected.resolve())
        self.assertTrue(expected.is_dir())

    def test_second_call_with_same_slug_and_date_gets_suffix_2(self) -> None:
        args = ["new-plan", "--slug", "my-plan", "--root", str(self.root), "--date", "2026-05-01"]
        first = self.pm(*args)
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.pm(*args)
        self.assertEqual(second.returncode, 0, second.stderr)
        out = Path(second.stdout.strip())
        self.assertTrue(out.is_absolute(), second.stdout)
        expected = self.root / "plans" / "2026-05-01-my-plan-2"
        self.assertEqual(out.resolve(), expected.resolve())
        self.assertTrue(expected.is_dir())

    def test_invalid_slug_exits_2_and_creates_nothing(self) -> None:
        proc = self.pm("new-plan", "--slug", "Bad Slug", "--root", str(self.root),
                       "--date", "2026-05-01")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertFalse(self.root.exists())

    def test_plan_code_home_used_when_root_absent(self) -> None:
        env = dict(self.env, PLAN_CODE_HOME=str(self.root))
        proc = self.pm("new-plan", "--slug", "my-plan", "--date", "2026-05-01", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.root / "plans" / "2026-05-01-my-plan").is_dir())


class RunTest(RunBase):
    def test_invokes_claude_with_expected_argv(self) -> None:
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        session_id = self.status()["session_id"]
        self.assertEqual(self.argv_log()["argv"], [
            "-p", PROMPT, "--permission-mode", "auto",
            "--session-id", session_id, "--output-format", "json",
            "--add-dir", str(self.worktree_root),
        ])

    def test_runs_claude_in_repo_dir(self) -> None:
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(Path(self.argv_log()["cwd"]).resolve(), self.repo.resolve())

    def test_model_flag_is_appended_last(self) -> None:
        proc = self.run_instance("--model", "opus")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        session_id = self.status()["session_id"]
        self.assertEqual(self.argv_log()["argv"], [
            "-p", PROMPT, "--permission-mode", "auto",
            "--session-id", session_id, "--output-format", "json",
            "--add-dir", str(self.worktree_root), "--model", "opus",
        ])

    def test_success_writes_status_and_output(self) -> None:
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        st = self.status()
        self.assertEqual(st["name"], "api")
        self.assertEqual(Path(st["repo"]).resolve(), self.repo.resolve())
        self.assertEqual(st["state"], "done")
        self.assertEqual(st["exit_code"], 0)
        self.assertEqual(st["pr_urls"], [PR_API, PR_WEB])
        self.assertTrue(st["started_at"])
        self.assertTrue(st["finished_at"])
        uuid.UUID(st["session_id"])
        output = self.status_path().parent / "output.json"
        self.assertEqual(output.read_text(), OK_STDOUT)

    def test_success_prints_status_as_one_json_line(self) -> None:
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertEqual(json.loads(lines[0]), self.status())

    def test_exit_code_3_marks_failed(self) -> None:
        proc = self.run_instance(env_update={"FAKE_CLAUDE_EXIT": "3"})
        self.assertEqual(proc.returncode, 1, proc.stderr)
        st = self.status()
        self.assertEqual(st["state"], "failed")
        self.assertEqual(st["exit_code"], 3)

    def test_is_error_true_with_exit_0_marks_failed(self) -> None:
        stdout = json.dumps({"is_error": True, "result": "x"})
        proc = self.run_instance(env_update={"FAKE_CLAUDE_STDOUT": stdout})
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(self.status()["state"], "failed")

    def test_plain_text_output_takes_pr_urls_from_raw_text(self) -> None:
        text = "Finished. See https://github.com/acme/api/pull/7 for the change.\n"
        proc = self.run_instance(env_update={"FAKE_CLAUDE_STDOUT": text})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.status()["pr_urls"], ["https://github.com/acme/api/pull/7"])


class RunValidationTest(RunBase):
    def assert_rejected(self, proc, name: str = "api") -> None:
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertFalse(self.log.exists(), "fake claude must not be invoked")
        self.assertFalse(self.status_path(name).exists(), "no status.json may be written")

    def test_bad_instance_name_rejected(self) -> None:
        self.assert_rejected(self.run_instance(name="Bad_Name"), name="Bad_Name")

    def test_missing_repo_dir_rejected(self) -> None:
        self.assert_rejected(self.run_instance(repo=self.tmp / "no-such-repo"))

    def test_missing_brief_file_rejected(self) -> None:
        self.assert_rejected(self.run_instance(brief=self.tmp / "missing-brief.md"))

    def test_unknown_permission_mode_rejected(self) -> None:
        self.assert_rejected(self.run_instance("--permission-mode", "yolo"))

    def test_running_instance_status_blocks_run(self) -> None:
        path = self.status_path()
        path.parent.mkdir(parents=True)
        before = {"name": "api", "repo": str(self.repo), "state": "running",
                  "runner_pid": os.getpid()}
        path.write_text(json.dumps(before))
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertFalse(self.log.exists(), "fake claude must not be invoked")
        self.assertEqual(json.loads(path.read_text()), before)


class StatusTest(PmTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.plan = self.tmp / "plan"
        self.plan.mkdir()
        self.alpha = {
            "name": "alpha", "repo": "/work/alpha", "state": "done",
            "exit_code": 0, "pr_urls": [PR_API],
        }
        self.beta = {
            "name": "beta", "repo": "/work/beta", "state": "failed",
            "exit_code": 3, "pr_urls": [],
        }
        # Written beta first so the name ordering is not just creation order.
        self.write_status("beta", self.beta)
        self.write_status("alpha", self.alpha)

    def write_status(self, name: str, obj: dict) -> None:
        path = self.plan / "instances" / name / "status.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj))

    def test_plain_output_lists_instances_sorted_by_name(self) -> None:
        proc = self.pm("status", "--plan-dir", str(self.plan))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), [
            f"alpha\tdone\t/work/alpha\t{PR_API}",
            "beta\tfailed\t/work/beta\t-",
        ])

    def test_json_output_is_list_in_name_order(self) -> None:
        proc = self.pm("status", "--plan-dir", str(self.plan), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), [self.alpha, self.beta])

    def test_missing_instances_dir_prints_nothing(self) -> None:
        empty = self.tmp / "empty-plan"
        empty.mkdir()
        proc = self.pm("status", "--plan-dir", str(empty))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_missing_instances_dir_json_is_empty_list(self) -> None:
        empty = self.tmp / "empty-plan"
        empty.mkdir()
        proc = self.pm("status", "--plan-dir", str(empty), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), [])


class RunEdgeCaseTest(RunBase):
    def test_timeout_min_zero_rejected(self) -> None:
        proc = self.run_instance("--timeout-min", "0")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertFalse(self.log.exists(), "fake claude must not be invoked")
        self.assertFalse(self.status_path().exists(), "no status.json may be written")

    def test_missing_claude_bin_marks_failed(self) -> None:
        proc = self.run_instance(claude=self.tmp / "no-such-claude")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        st = self.status()
        self.assertEqual(st["state"], "failed")
        self.assertIsNone(st["exit_code"])

    def test_child_stdin_is_dev_null(self) -> None:
        stdin_fake = self.make_fake_claude(STDIN_BODY, "fake-stdin")
        seen = self.tmp / "stdin.txt"
        env = dict(self.child_env, FAKE_CLAUDE_STDIN_FILE=str(seen))
        proc = subprocess.Popen(
            [sys.executable, str(PM), "run", "--plan-dir", str(self.plan), "--name", "api",
             "--repo", str(self.repo), "--brief", str(self.brief),
             "--claude-bin", str(stdin_fake)],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True,
        )
        _, stderr = proc.communicate("SHOULD-NOT-ARRIVE\n", timeout=30)
        self.assertEqual(proc.returncode, 0, stderr)
        self.assertTrue(seen.is_file(), "fake claude was not invoked")
        self.assertEqual(seen.read_text(), "")


class InvalidStatusTest(PmTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.plan = self.tmp / "plan"
        (self.plan / "instances" / "broken").mkdir(parents=True)
        (self.plan / "instances" / "broken" / "status.json").write_text("{not json")

    def test_garbage_status_listed_as_invalid_plain(self) -> None:
        proc = self.pm("status", "--plan-dir", str(self.plan))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["broken\tinvalid\t\t-"])

    def test_garbage_status_listed_as_invalid_json(self) -> None:
        proc = self.pm("status", "--plan-dir", str(self.plan), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        entries = json.loads(proc.stdout)
        self.assertEqual(len(entries), 1, proc.stdout)
        self.assertEqual(entries[0]["name"], "broken")
        self.assertEqual(entries[0]["state"], "invalid")

    def test_non_object_status_listed_as_invalid(self) -> None:
        listy = self.plan / "instances" / "listy"
        listy.mkdir(parents=True)
        (listy / "status.json").write_text("[]")
        proc = self.pm("status", "--plan-dir", str(self.plan))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("listy\tinvalid\t\t-", proc.stdout.splitlines())


if __name__ == "__main__":
    unittest.main()
