#!/usr/bin/env python3
"""Collect local and GitHub facts about the logged-in user, for plan-code.

Prints one JSON object on stdout. Reads git metadata, the manifest files listed in
profile_detect.py, toolchain version lines and, with --github, the user's own GitHub
profile through gh. Nothing else is read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True  # no __pycache__ next to the skill
sys.path.insert(0, str(Path(__file__).resolve().parent))

import profile_detect as detect  # noqa: E402

SKIP_DIRS = {"node_modules", ".venv", "venv"}
# top-level home folders skipped when the home directory is the fallback root
HOME_SKIPS = frozenset({"Library", "Applications", "Desktop", "Documents", "Downloads",
                        "Movies", "Music", "Pictures", "Public"})
GIT_TIMEOUT_S = 300
HEADER_RE = re.compile(r"^@@([0-9a-f]{40})\t([^\t]*)\t(\d{4}-\d{2}-\d{2})$")


def git_config(key: str, repo: Path | None = None) -> str | None:
    """Read one git setting: the global one, or the value git uses inside the repo."""
    if repo is None:
        argv = ["git", "config", "--global", "--get", key]
    else:
        argv = ["git", "-C", str(repo), "config", "--get", key]
    proc = detect.run(argv, GIT_TIMEOUT_S, cwd=Path.home())
    if proc is None or proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def unique_emails(candidates: Iterable[str | None]) -> list[str]:
    """De-duplicate case-insensitively, keeping the first spelling and the order."""
    seen: dict[str, str] = {}
    for candidate in candidates:
        email = (candidate or "").strip()
        if email:
            seen.setdefault(email.lower(), email)
    return list(seen.values())


def first_local_name(repos: list[Path]) -> str | None:
    names = (git_config("user.name", repo) for repo in repos)
    return next((name for name in names if name), None)


def identity(extra_emails: list[str], repos: list[Path]) -> dict:
    """Global name and emails, then --email values, then each repo's local email."""
    local_emails = [git_config("user.email", repo) for repo in repos]
    emails = unique_emails([git_config("user.email"), *extra_emails, *local_emails])
    return {"name": git_config("user.name") or first_local_name(repos), "emails": emails}


def is_real_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def is_entry(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _wanted_child(entry: os.DirEntry[str]) -> bool:
    if entry.name.startswith(".") or entry.name in SKIP_DIRS:
        return False
    return detect.safe_check(lambda: entry.is_dir(follow_symlinks=False))


def subdirs(directory: Path) -> list[Path]:
    """Return child directories that are not hidden, skipped or symlinks."""
    try:
        with os.scandir(directory) as entries:
            return [Path(entry.path) for entry in entries if _wanted_child(entry)]
    except OSError:
        return []


def find_repos(root: Path, max_depth: int, skip_top: frozenset[str]) -> list[Path]:
    """Find directories with a .git directory, up to max_depth below root."""
    repos: list[Path] = []
    stack = [(root, 0)]
    while stack:
        directory, depth = stack.pop()
        marker = directory / ".git"
        if detect.safe_check(lambda: is_real_dir(marker)):
            repos.append(directory)
            continue
        if detect.safe_check(lambda: is_entry(marker)):
            continue  # linked worktree or submodule: skipped, not descended into
        if depth < max_depth:
            children = subdirs(directory)
            if depth == 0:
                children = [child for child in children if child.name not in skip_top]
            stack.extend((child, depth + 1) for child in children)
    return repos


def git_log(repo: Path, emails: list[str]) -> str:
    """Return header and file-name lines for the user's commits on HEAD."""
    argv = [
        "git", "-c", "core.quotePath=false", "-C", str(repo), "log", "HEAD", "-i",
        "--fixed-strings", "--format=@@%H%x09%ae%x09%as", "--name-only",
    ]
    argv += [f"--author={email}" for email in emails]
    proc = detect.run(argv, GIT_TIMEOUT_S)
    if proc is None or proc.returncode != 0:
        return ""  # empty repo or no HEAD
    return proc.stdout


def parse_log(text: str, emails: set[str], max_commits: int) -> dict:
    """Count the user's commits and their languages from git log output (newest first)."""
    stats: dict = {"authored_commits": 0, "first_authored": None,
                   "last_authored": None, "languages": Counter()}
    counting = False
    for line in text.splitlines():
        header = HEADER_RE.match(line)
        if header:
            counting = _take_header(header, emails, stats)
            counting = counting and stats["authored_commits"] <= max_commits
        elif counting and line.strip():
            language = detect.language_for(line.strip())
            if language:
                stats["languages"][language] += 1
    stats["languages"] = dict(sorted(stats["languages"].items()))
    return stats


def _take_header(match: re.Match[str], emails: set[str], stats: dict) -> bool:
    """Update stats for one commit header; return True when the commit is the user's."""
    _sha, email, date = match.groups()
    if email.lower() not in emails:
        return False
    first, last = stats["first_authored"], stats["last_authored"]
    stats["authored_commits"] += 1
    stats["first_authored"] = date if first is None else min(first, date)
    stats["last_authored"] = date if last is None else max(last, date)
    return True


def analyze_repo(repo: Path, emails: list[str], max_commits: int) -> dict | None:
    """Return the facts for one repo, or None when the user has no commits in it."""
    stats = parse_log(git_log(repo, emails), {email.lower() for email in emails}, max_commits)
    if stats["authored_commits"] == 0:
        return None
    return {
        "path": str(repo),
        "authored_commits": stats["authored_commits"],
        "first_authored": stats["first_authored"],
        "last_authored": stats["last_authored"],
        "languages": stats["languages"],
        "frameworks": detect.detect_frameworks(repo),
    }


def existing_roots(paths: list[str]) -> list[str]:
    roots = [Path(path).expanduser().absolute() for path in paths]
    unique = dict.fromkeys(str(root) for root in roots if detect.safe_check(root.is_dir))
    return list(unique)


def default_roots() -> list[str]:
    workspace = Path.home() / "workspace"
    return [str(workspace if detect.safe_check(workspace.is_dir) else Path.home())]


def collect_repos(roots: list[str], max_depth: int, skip_top: frozenset[str]) -> list[Path]:
    found: dict[str, Path] = {}
    for root in roots:
        for repo in find_repos(Path(root), max_depth, skip_top):
            found.setdefault(str(repo.absolute()), repo.absolute())
    return [found[key] for key in sorted(found)]


def build_report(args: argparse.Namespace, roots: list[str], repos: list[Path],
                 ident: dict) -> dict:
    facts = (analyze_repo(repo, ident["emails"], args.max_commits) for repo in repos)
    analyzed = sorted((item for item in facts if item),
                      key=lambda item: (-item["authored_commits"], item["path"]))
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "identity": ident,
        "roots": roots,
        "repos": analyzed,
        "languages": _sum_counts(repo["languages"] for repo in analyzed),
        "frameworks": _sum_counts(repo["frameworks"] for repo in analyzed),
        "toolchains": detect.toolchains(),
        "github": detect.github_facts() if args.github else None,
    }


def _sum_counts(items: Iterable[Iterable[str] | dict[str, int]]) -> dict[str, int]:
    """Sum per-repo counts: a dict adds its values, a list of names adds one per name."""
    total: Counter[str] = Counter()
    for item in items:
        total.update(item)
    return dict(sorted(total.items()))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", action="append", help="directory to scan (repeatable)")
    parser.add_argument("--email", action="append", default=[],
                        help="extra author email to count (repeatable)")
    parser.add_argument("--max-depth", type=int, default=3,
                        help="directory depth to scan below each root (default 3)")
    parser.add_argument("--github", action="store_true", help="add the gh GitHub profile")
    parser.add_argument("--max-commits", type=int, default=500,
                        help="recent authored commits used for languages (default 500)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.max_depth < 0 or args.max_commits < 1:
        parser.error("--max-depth must be >= 0 and --max-commits >= 1")
    roots = existing_roots(args.root or default_roots())
    fallback_home = args.root is None and roots == [str(Path.home())]
    repos = collect_repos(roots, args.max_depth, HOME_SKIPS if fallback_home else frozenset())
    ident = identity(args.email, repos)
    if not ident["emails"]:
        sys.stderr.write("no git identity email found; pass --email EMAIL\n")
        return 2
    print(json.dumps(build_report(args, roots, repos, ident), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
