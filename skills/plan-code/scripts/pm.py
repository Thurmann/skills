#!/usr/bin/env python3
"""Project-manager helper for plan-code: create plan directories, run one headless fix-code
instance per repo, and list instance status.

Subcommands: new-plan (create a plan dir), run (one `claude -p` fix-code instance in a
repo, status recorded in instances/<name>/status.json), status (list instances).
Stdlib only. status.json is replaced atomically, so readers never see a partial file.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import itertools
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from types import FrameType
from typing import Any, BinaryIO, NamedTuple, NoReturn
import uuid

sys.dont_write_bytecode = True  # keep the installed skill folder free of __pycache__
from pm_repo import pr_urls  # noqa: E402  (sibling module; the script's folder is on sys.path)

NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
PERMISSION_MODES = ("acceptEdits", "auto", "bypassPermissions", "dontAsk", "manual")
PROMPT_PREFIX = "/fix-code mode=advanced\n\n"
RESULT_LIMIT = 4000
POLL_S = 0.2
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


class Outcome(NamedTuple):
    exit_code: int | None
    timed_out: bool
    stopped: bool


class StopFlag:
    """Holds the first stop signal. The handler only sets it; the wait loop acts on it."""

    def __init__(self) -> None:
        self.signum: int | None = None

    def on_signal(self, signum: int, frame: FrameType | None) -> None:
        if self.signum is None:
            self.signum = signum


class Job(NamedTuple):
    command: list[str]
    repo: Path
    instance: Path
    status: dict[str, Any]
    timeout_s: int
    stop: StopFlag


def die(message: str) -> NoReturn:
    print(f"pm.py: {message}", file=sys.stderr)
    sys.exit(2)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def default_root() -> Path:
    env = os.environ.get("PLAN_CODE_HOME")
    return Path(env).expanduser() if env else Path.home() / ".config" / "plan-code"


def make_unique_dir(parent: Path, base: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    for index in itertools.count(1):
        name = base if index == 1 else f"{base}-{index}"
        try:
            (parent / name).mkdir()
        except FileExistsError:
            continue
        return (parent / name).absolute()


def cmd_new_plan(args: argparse.Namespace) -> int:
    if not NAME_RE.fullmatch(args.slug):
        die(f"invalid slug {args.slug!r}: use lowercase letters, digits and hyphens")
    try:
        day = dt.date.fromisoformat(args.date or dt.date.today().isoformat())
    except ValueError:
        die(f"invalid --date {args.date!r}: expected YYYY-MM-DD")
    root = Path(args.root).expanduser() if args.root else default_root()
    path = make_unique_dir(root.absolute() / "plans", f"{day.isoformat()}-{args.slug}")
    print(path)
    return 0


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_status_file(path: Path) -> dict[str, Any] | None:
    try:
        status = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return status if isinstance(status, dict) else None


def runner_alive(status: dict[str, Any]) -> bool:
    pid = status.get("runner_pid")
    return isinstance(pid, int) and pid_alive(pid)


def is_running(status_path: Path) -> bool:
    status = read_status_file(status_path)
    return status is not None and status.get("state") == "running" and runner_alive(status)


def display_status(instance: Path) -> dict[str, Any]:
    """The status shown by `status`: `invalid` for unreadable files, `stale` for a dead runner."""
    status = read_status_file(instance / "status.json")
    if status is None:
        return {"name": instance.name, "state": "invalid", "repo": "", "pr_urls": []}
    if status.get("state") == "running" and not runner_alive(status):
        return {**status, "state": "stale"}
    return status


def validate_run(args: argparse.Namespace) -> None:
    plan_dir = Path(args.plan_dir).expanduser()
    if not NAME_RE.fullmatch(args.name):
        die(f"invalid --name {args.name!r}: use lowercase letters, digits and hyphens")
    if not plan_dir.is_dir():
        die(f"--plan-dir is not a directory: {args.plan_dir}")
    if not Path(args.repo).expanduser().is_dir():
        die(f"--repo is not a directory: {args.repo}")
    if not Path(args.brief).expanduser().is_file():
        die(f"--brief is not a file: {args.brief}")
    if args.permission_mode not in PERMISSION_MODES:
        die(f"invalid --permission-mode {args.permission_mode!r}")
    if args.timeout_min < 1:
        die("--timeout-min must be at least 1")
    if args.resume_session is not None and not is_uuid(args.resume_session):
        die(f"invalid --resume-session {args.resume_session!r}: expected a session UUID")
    if is_running(plan_dir / "instances" / args.name / "status.json"):
        die(f"instance {args.name!r} is already running")


def is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def worktree_root(args: argparse.Namespace) -> Path:
    """fix-code's worktree folder, outside the repo, so the child gets explicit access."""
    root = Path(args.worktree_root).expanduser() if args.worktree_root \
        else Path.home() / "workspace" / "worktrees"
    root = root.absolute()
    root.mkdir(parents=True, exist_ok=True)
    return root


def timeout_seconds(args: argparse.Namespace) -> int:
    """--timeout-min, or PLAN_CODE_TIMEOUT_S (seconds) when set, which tests use."""
    override = os.environ.get("PLAN_CODE_TIMEOUT_S", "")
    return int(override) if override.isdigit() and int(override) > 0 else args.timeout_min * 60


def build_command(args: argparse.Namespace, prompt: str, session_id: str) -> list[str]:
    """A fresh fix-code run, or with --resume-session a continuation of that session."""
    if args.resume_session:
        start = ["-p", prompt, "--permission-mode", args.permission_mode,
                 "--resume", session_id]
    else:
        start = ["-p", PROMPT_PREFIX + prompt, "--permission-mode", args.permission_mode,
                 "--session-id", session_id]
    command = [args.claude_bin, *start, "--output-format", "json",
               "--add-dir", str(worktree_root(args))]
    if args.model:
        command += ["--model", args.model]
    return command


def write_status(instance: Path, status: dict[str, Any]) -> None:
    with tempfile.NamedTemporaryFile(
        "w", dir=instance, delete=False, encoding="utf-8", suffix=".tmp"
    ) as handle:
        json.dump(status, handle, indent=2)
        tmp_name = handle.name
    os.replace(tmp_name, instance / "status.json")


def kill_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def install_stop_handlers(stop: StopFlag) -> dict[int, Any]:
    return {sig: signal.signal(sig, stop.on_signal) for sig in STOP_SIGNALS}


def restore_handlers(previous: dict[int, Any]) -> None:
    for sig, handler in previous.items():
        signal.signal(sig, handler if handler is not None else signal.SIG_DFL)


def spawn_child(job: Job, out: BinaryIO, err: BinaryIO) -> subprocess.Popen[bytes] | None:
    """Start the child with stop signals blocked until its pid is recorded in status.json."""
    old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
    try:
        try:
            proc = subprocess.Popen(
                job.command, cwd=job.repo, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                start_new_session=True,
                # The child inherits the blocked mask; restore it before exec.
                preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, old_mask),
            )
        except OSError as exc:
            err.write(f"{exc}\n".encode("utf-8"))
            return None
        job.status["child_pid"] = proc.pid
        write_status(job.instance, job.status)
        return proc
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)


def wait_for_child(proc: subprocess.Popen[bytes], job: Job) -> Outcome:
    """Wait for exit, timeout or a stop signal. Kill the group unless the child exited."""
    deadline = time.monotonic() + job.timeout_s
    while job.stop.signum is None and time.monotonic() < deadline:
        with contextlib.suppress(subprocess.TimeoutExpired):
            outcome = Outcome(proc.wait(timeout=POLL_S), False, False)
            return settle(proc, job, outcome)
    kill_group(proc)
    return Outcome(None, job.stop.signum is None, job.stop.signum is not None)


def settle(proc: subprocess.Popen[bytes], job: Job, outcome: Outcome) -> Outcome:
    """A stop signal that arrived before the wait ended wins over the exit code."""
    if job.stop.signum is None:
        return outcome
    kill_group(proc)
    return Outcome(None, False, True)


def launch(job: Job) -> Outcome:
    """Start the child and wait for exit, timeout or a stop signal. Return the outcome."""
    with (job.instance / "output.json").open("wb") as out, \
            (job.instance / "stderr.log").open("wb") as err:
        if job.stop.signum is not None:
            return Outcome(None, False, True)
        proc = spawn_child(job, out, err)
        return Outcome(None, False, False) if proc is None else wait_for_child(proc, job)


def parse_output(raw: str) -> tuple[str, bool]:
    """Return (result text, is_error flag) for the child's stdout."""
    try:
        obj = json.loads(raw)
    except ValueError:
        return raw, False
    if not isinstance(obj, dict):
        return raw, False
    result = obj.get("result")
    text = result if isinstance(result, str) else raw
    return text, obj.get("is_error") is True


def final_state(outcome: Outcome, is_error: bool) -> str:
    if outcome.stopped:
        return "stopped"
    if outcome.timed_out:
        return "timed_out"
    return "done" if outcome.exit_code == 0 and not is_error else "failed"


def finish(status: dict[str, Any], instance: Path, outcome: Outcome) -> None:
    repo = Path(status["repo"])
    raw = (instance / "output.json").read_text(encoding="utf-8", errors="replace")
    text, is_error = parse_output(raw)
    status.update(
        state=final_state(outcome, is_error),
        exit_code=outcome.exit_code,
        finished_at=utc_now(),
        pr_urls=pr_urls(text, repo),
        result=text[:RESULT_LIMIT],
    )
    write_status(instance, status)


def keep_previous(instance: Path) -> None:
    """A rerun keeps the last status (session id, PR URLs) as status.prev.json."""
    with contextlib.suppress(FileNotFoundError):
        os.replace(instance / "status.json", instance / "status.prev.json")


def cmd_run(args: argparse.Namespace) -> int:
    validate_run(args)
    plan_dir = Path(args.plan_dir).expanduser().absolute()
    repo = Path(args.repo).expanduser().absolute()
    instance = plan_dir / "instances" / args.name
    instance.mkdir(parents=True, exist_ok=True)
    prompt = Path(args.brief).expanduser().read_text(encoding="utf-8")
    session_id = args.resume_session or str(uuid.uuid4())
    command = build_command(args, prompt, session_id)
    status: dict[str, Any] = {
        "name": args.name,
        "repo": str(repo),
        "state": "running",
        "runner_pid": os.getpid(),
        "session_id": session_id,
        "started_at": utc_now(),
        "command": command,
    }
    stop = StopFlag()
    previous = install_stop_handlers(stop)
    try:
        keep_previous(instance)
        write_status(instance, status)
        job = Job(command, repo, instance, status, timeout_seconds(args), stop)
        finish(status, instance, launch(job))
    finally:
        restore_handlers(previous)
    print(json.dumps(status))
    return 0 if status["state"] == "done" else 1


def load_statuses(plan_dir: Path) -> list[dict[str, Any]]:
    """Instances with a status.json, plus `pending` ones that have only a brief.md."""
    root = plan_dir / "instances"
    dirs = sorted(root.iterdir(), key=lambda path: path.name) if root.is_dir() else []
    statuses = []
    for instance in dirs:
        if (instance / "status.json").exists():
            statuses.append(display_status(instance))
        elif (instance / "brief.md").is_file():
            statuses.append({"name": instance.name, "state": "pending", "repo": "", "pr_urls": []})
    return statuses


def status_line(status: dict[str, Any]) -> str:
    urls = ",".join(status.get("pr_urls") or []) or "-"
    fields = [status.get("name", ""), status.get("state", ""), status.get("repo", ""), urls]
    return "\t".join(str(field) for field in fields)


def cmd_status(args: argparse.Namespace) -> int:
    statuses = load_statuses(Path(args.plan_dir).expanduser().absolute())
    if args.json:
        print(json.dumps(statuses, indent=2))
    else:
        for status in statuses:
            print(status_line(status))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="plan-code instance runner and status")
    sub = parser.add_subparsers(dest="command", required=True)

    new_plan = sub.add_parser("new-plan", help="create a plan directory")
    new_plan.add_argument("--slug", required=True)
    new_plan.add_argument("--root")
    new_plan.add_argument("--date")
    new_plan.set_defaults(func=cmd_new_plan)

    run = sub.add_parser("run", help="run one fix-code instance in a repo")
    run.add_argument("--plan-dir", required=True)
    run.add_argument("--name", required=True)
    run.add_argument("--repo", required=True)
    run.add_argument("--brief", required=True)
    run.add_argument("--claude-bin", default="claude")
    run.add_argument("--permission-mode", default="auto")
    run.add_argument("--model")
    run.add_argument("--timeout-min", type=int, default=240)
    run.add_argument("--resume-session")
    run.add_argument("--worktree-root")
    run.set_defaults(func=cmd_run)

    status = sub.add_parser("status", help="list instance status in a plan directory")
    status.add_argument("--plan-dir", required=True)
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=cmd_status)
    return parser


if __name__ == "__main__":
    parsed = build_parser().parse_args()
    sys.exit(parsed.func(parsed))
