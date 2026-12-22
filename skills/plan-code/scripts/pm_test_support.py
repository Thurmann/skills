#!/usr/bin/env python3
"""Shared fixtures for the pm.py test suites: a fake claude and CLI run helpers."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest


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
            HOME=str(self.tmp / "home"),
        )
        self.worktree_root = self.tmp / "home" / "workspace" / "worktrees"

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
