#!/usr/bin/env python3
"""Tests for pm.py, run through its CLI with a fake claude executable."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

PM = Path(__file__).resolve().with_name("pm.py")
BRIEF = "Implement the approved plan.\nKeep the public API stable.\n"
PROMPT = "/fix-code mode=advanced\n\n" + BRIEF
PR_API = "https://github.com/acme/api/pull/12"
PR_WEB = "https://github.com/acme/web/pull/3"
OK_STDOUT = json.dumps({
    "type": "result",
    "is_error": False,
    "result": (
        "Opened https://github.com/acme/api/pull/12 and "
        "https://github.com/acme/api/pull/12 again, plus https://github.com/acme/web/pull/3"
    ),
})
FAKE_BODY = """
import json
import os
import sys
from pathlib import Path

Path(os.environ["FAKE_CLAUDE_LOG"]).write_text(
    json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()})
)
sys.stdout.write(os.environ.get("FAKE_CLAUDE_STDOUT", ""))
sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "0")))
"""
SLEEP_BODY = """
import os
import time
from pathlib import Path

Path(os.environ["FAKE_CLAUDE_PID_FILE"]).write_text(str(os.getpid()))
time.sleep(60)
"""


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


STDIN_BODY = """
import os
import sys
from pathlib import Path

Path(os.environ["FAKE_CLAUDE_STDIN_FILE"]).write_text(sys.stdin.read())
sys.stdout.write(os.environ.get("FAKE_CLAUDE_STDOUT", ""))
"""


def dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def wait_until(predicate, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return predicate()


class PmTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(PM.is_file(), f"pm.py is missing: {PM}")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if k != "PLAN_CODE_HOME"}

    def pm(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(PM), *args],
            capture_output=True, text=True, check=False,
            env=self.env if env is None else env,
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


class RunBase(PmTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.repo = self.tmp / "api-repo"
        self.repo.mkdir()
        self.brief = self.tmp / "brief.md"
        self.brief.write_text(BRIEF)
        self.plan = self.tmp / "plan"
        self.plan.mkdir()
        self.log = self.tmp / "argv.json"
        self.fake = self.make_fake_claude()
        self.child_env = dict(
            self.env, FAKE_CLAUDE_LOG=str(self.log),
            FAKE_CLAUDE_STDOUT=OK_STDOUT, FAKE_CLAUDE_EXIT="0",
        )

    def make_fake_claude(self, body: str = FAKE_BODY, name: str = "fake-claude") -> Path:
        path = self.tmp / name
        path.write_text(f"#!{sys.executable}\n{body}")
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path

    def run_instance(self, *extra: str, name: str = "api", repo: Path | None = None,
                     brief: Path | None = None, env_update: dict[str, str] | None = None,
                     claude: Path | None = None):
        env = dict(self.child_env, **(env_update or {}))
        return self.pm(
            "run", "--plan-dir", str(self.plan), "--name", name,
            "--repo", str(self.repo if repo is None else repo),
            "--brief", str(self.brief if brief is None else brief),
            "--claude-bin", str(self.fake if claude is None else claude), *extra,
            env=env,
        )

    def status_path(self, name: str = "api") -> Path:
        return self.plan / "instances" / name / "status.json"

    def status(self, name: str = "api") -> dict:
        return json.loads(self.status_path(name).read_text())

    def argv_log(self) -> dict:
        self.assertTrue(self.log.is_file(), "fake claude was not invoked")
        return json.loads(self.log.read_text())


class RunTest(RunBase):
    def test_invokes_claude_with_expected_argv(self) -> None:
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        session_id = self.status()["session_id"]
        self.assertEqual(self.argv_log()["argv"], [
            "-p", PROMPT, "--permission-mode", "auto",
            "--session-id", session_id, "--output-format", "json",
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
            "--model", "opus",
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


class StaleRunTest(RunBase):
    def write_running(self, **extra: object) -> dict:
        path = self.status_path()
        path.parent.mkdir(parents=True)
        obj = {"name": "api", "repo": str(self.repo), "state": "running", **extra}
        path.write_text(json.dumps(obj))
        return obj

    def dead_pid(self) -> int:
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        return child.pid

    def test_dead_runner_pid_is_stale_and_run_proceeds(self) -> None:
        self.write_running(runner_pid=self.dead_pid())
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.log.is_file(), "fake claude must be invoked")
        self.assertEqual(self.status()["state"], "done")

    def test_running_without_runner_pid_is_stale_and_run_proceeds(self) -> None:
        self.write_running()
        proc = self.run_instance()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.log.is_file(), "fake claude must be invoked")
        self.assertEqual(self.status()["state"], "done")


class StopTest(RunBase):
    def setUp(self) -> None:
        super().setUp()
        self.pid_file = self.tmp / "claude.pid"
        self.sleepy = self.make_fake_claude(SLEEP_BODY, "fake-sleep")
        self.pm_proc = None
        self.child_pid = None

    def tearDown(self) -> None:
        if self.pm_proc is not None and self.pm_proc.poll() is None:
            self.pm_proc.kill()
            self.pm_proc.wait()
        if self.child_pid is not None and pid_alive(self.child_pid):
            os.kill(self.child_pid, signal.SIGKILL)

    def start_sleepy_run(self) -> None:
        env = dict(self.child_env, FAKE_CLAUDE_PID_FILE=str(self.pid_file))
        self.pm_proc = subprocess.Popen(
            [sys.executable, str(PM), "run", "--plan-dir", str(self.plan), "--name", "api",
             "--repo", str(self.repo), "--brief", str(self.brief),
             "--claude-bin", str(self.sleepy)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.assertTrue(wait_until(self.pid_file.exists), "fake claude did not start")
        self.child_pid = int(self.pid_file.read_text())
        self.assertTrue(wait_until(self.running_with_runner), "status never showed runner_pid")

    def running_with_runner(self) -> bool:
        if not self.status_path().is_file():
            return False
        st = self.status()
        return st.get("state") == "running" and st.get("runner_pid") == self.pm_proc.pid

    def stop_with(self, sig: signal.Signals) -> str:
        self.pm_proc.send_signal(sig)
        stdout, stderr = self.pm_proc.communicate(timeout=10)
        self.assertEqual(self.pm_proc.returncode, 1, stderr)
        st = self.status()
        self.assertEqual(st["state"], "stopped")
        self.assertIsNone(st["exit_code"])
        self.assertTrue(st["finished_at"])
        self.assertEqual(json.loads(stdout.strip().splitlines()[-1])["state"], "stopped")
        self.assertTrue(wait_until(lambda: not pid_alive(self.child_pid), timeout=5),
                        "fake claude is still alive after stop")
        return stdout

    def test_sigterm_stops_run_and_child(self) -> None:
        self.start_sleepy_run()
        self.stop_with(signal.SIGTERM)

    def test_sigint_stops_run_and_child(self) -> None:
        self.start_sleepy_run()
        self.stop_with(signal.SIGINT)

    def test_sighup_stops_run_and_child(self) -> None:
        self.start_sleepy_run()
        self.stop_with(signal.SIGHUP)

    def test_running_status_records_child_pid(self) -> None:
        self.start_sleepy_run()
        self.assertTrue(wait_until(lambda: isinstance(self.status().get("child_pid"), int)),
                        "status never showed child_pid")
        self.assertEqual(self.status()["child_pid"], self.child_pid)
        self.assertEqual(self.status()["state"], "running")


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


class ReviewRunTest(RunBase):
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


class StaleStatusTest(PmTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.plan = self.tmp / "plan"
        self.plan.mkdir()
        self.repo = self.tmp / "ghost-repo"

    def write_running(self, name: str, **extra: object) -> Path:
        path = self.plan / "instances" / name / "status.json"
        path.parent.mkdir(parents=True)
        obj = {"name": name, "repo": str(self.repo), "state": "running", **extra}
        path.write_text(json.dumps(obj))
        return path

    def test_dead_runner_pid_is_stale_in_plain_output(self) -> None:
        path = self.write_running("ghost", runner_pid=dead_pid())
        before = path.read_bytes()
        proc = self.pm("status", "--plan-dir", str(self.plan))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), [f"ghost\tstale\t{self.repo}\t-"])
        self.assertEqual(path.read_bytes(), before)

    def test_dead_runner_pid_is_stale_in_json_and_file_unchanged(self) -> None:
        path = self.write_running("ghost", runner_pid=dead_pid())
        before = path.read_bytes()
        proc = self.pm("status", "--plan-dir", str(self.plan), "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)[0]["state"], "stale")
        self.assertEqual(path.read_bytes(), before)

    def test_missing_runner_pid_is_stale(self) -> None:
        path = self.write_running("ghost")
        before = path.read_bytes()
        plain = self.pm("status", "--plan-dir", str(self.plan))
        self.assertEqual(plain.stdout.splitlines(), [f"ghost\tstale\t{self.repo}\t-"])
        as_json = self.pm("status", "--plan-dir", str(self.plan), "--json")
        self.assertEqual(json.loads(as_json.stdout)[0]["state"], "stale")
        self.assertEqual(path.read_bytes(), before)

    def test_live_runner_pid_stays_running(self) -> None:
        self.write_running("ghost", runner_pid=os.getpid())
        proc = self.pm("status", "--plan-dir", str(self.plan))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), [f"ghost\trunning\t{self.repo}\t-"])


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
