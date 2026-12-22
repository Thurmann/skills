#!/usr/bin/env python3
"""Tests for pm.py stop handling (SIGTERM/SIGINT/SIGHUP), child_pid and stale runs."""

from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pm_test_support import (  # noqa: E402
    PM, SLEEP_BODY, pid_alive, dead_pid, wait_until, PmTestCase, RunBase,
)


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


if __name__ == "__main__":
    unittest.main()
