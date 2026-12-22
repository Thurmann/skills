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
from types import FrameType
from typing import Any, NamedTuple, NoReturn
import uuid

NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
PERMISSION_MODES = ("acceptEdits", "auto", "bypassPermissions", "dontAsk", "manual")
PROMPT_PREFIX = "/fix-code mode=advanced\n\n"
PR_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")
RESULT_LIMIT = 4000
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


class StopRequested(Exception):
    """Raised by the stop signal handler so the wait in launch() ends early."""


class Outcome(NamedTuple):
    exit_code: int | None
    timed_out: bool
    stopped: bool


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


def is_running(status_path: Path) -> bool:
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(status, dict) or status.get("state") != "running":
        return False
    pid = status.get("runner_pid")
    return isinstance(pid, int) and pid_alive(pid)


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
    if is_running(plan_dir / "instances" / args.name / "status.json"):
        die(f"instance {args.name!r} is already running")


def build_command(args: argparse.Namespace, prompt: str, session_id: str) -> list[str]:
    command = [
        args.claude_bin, "-p", PROMPT_PREFIX + prompt,
        "--permission-mode", args.permission_mode,
        "--session-id", session_id,
        "--output-format", "json",
    ]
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


def raise_stop(signum: int, frame: FrameType | None) -> None:
    raise StopRequested(signum)


def install_stop_handlers() -> dict[int, Any]:
    return {sig: signal.signal(sig, raise_stop) for sig in STOP_SIGNALS}


def restore_handlers(previous: dict[int, Any]) -> None:
    for sig, handler in previous.items():
        signal.signal(sig, handler if handler is not None else signal.SIG_DFL)


def launch(command: list[str], repo: Path, instance: Path, timeout_s: int) -> Outcome:
    """Run the child in its own process group and wait for it, a timeout or a stop signal."""
    previous = install_stop_handlers()
    try:
        with (instance / "output.json").open("wb") as out, \
                (instance / "stderr.log").open("wb") as err:
            return run_child(command, repo, out, err, timeout_s)
    finally:
        restore_handlers(previous)


def run_child(command: list[str], repo: Path, out: Any, err: Any, timeout_s: int) -> Outcome:
    try:
        proc = subprocess.Popen(
            command, cwd=repo, stdout=out, stderr=err, start_new_session=True
        )
    except OSError as exc:
        err.write(f"{exc}\n".encode("utf-8"))
        return Outcome(None, False, False)
    except StopRequested:
        return Outcome(None, False, True)
    try:
        return Outcome(proc.wait(timeout=timeout_s), False, False)
    except subprocess.TimeoutExpired:
        kill_group(proc)
        return Outcome(None, True, False)
    except StopRequested:
        kill_group(proc)
        return Outcome(None, False, True)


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
    raw = (instance / "output.json").read_text(encoding="utf-8", errors="replace")
    text, is_error = parse_output(raw)
    status.update(
        state=final_state(outcome, is_error),
        exit_code=outcome.exit_code,
        finished_at=utc_now(),
        pr_urls=list(dict.fromkeys(PR_RE.findall(text))),
        result=text[:RESULT_LIMIT],
    )
    write_status(instance, status)


def cmd_run(args: argparse.Namespace) -> int:
    validate_run(args)
    plan_dir = Path(args.plan_dir).expanduser().absolute()
    repo = Path(args.repo).expanduser().absolute()
    instance = plan_dir / "instances" / args.name
    instance.mkdir(parents=True, exist_ok=True)
    prompt = Path(args.brief).expanduser().read_text(encoding="utf-8")
    session_id = str(uuid.uuid4())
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
    write_status(instance, status)
    outcome = launch(command, repo, instance, args.timeout_min * 60)
    finish(status, instance, outcome)
    print(json.dumps(status))
    return 0 if status["state"] == "done" else 1


def load_statuses(plan_dir: Path) -> list[dict[str, Any]]:
    paths = (plan_dir / "instances").glob("*/status.json")
    ordered = sorted(paths, key=lambda path: path.parent.name)
    return [json.loads(p.read_text(encoding="utf-8")) for p in ordered]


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
    run.set_defaults(func=cmd_run)

    status = sub.add_parser("status", help="list instance status in a plan directory")
    status.add_argument("--plan-dir", required=True)
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=cmd_status)
    return parser


if __name__ == "__main__":
    parsed = build_parser().parse_args()
    sys.exit(parsed.func(parsed))
