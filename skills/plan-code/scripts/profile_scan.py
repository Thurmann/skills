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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import profile_detect as detect  # noqa: E402

SKIP_DIRS = {"node_modules", ".venv", "venv"}
GIT_TIMEOUT_S = 300
GH_TIMEOUT_S = 60
HEADER_RE = re.compile(r"^@@([0-9a-f]{40})\t([^\t]*)\t(\d{4}-\d{2}-\d{2})$")


class GhError(Exception):
    """A gh call failed; the message is shown in the report."""


def git_global(key: str) -> str | None:
    proc = detect.run(["git", "config", "--global", "--get", key], GIT_TIMEOUT_S)
    if proc is None or proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def identity(extra_emails: list[str]) -> dict:
    """Return the global git name and the de-duplicated list of emails."""
    candidates = [git_global("user.email"), *extra_emails]
    emails: dict[str, str] = {}
    for email in candidates:
        if email and email.strip():
            emails.setdefault(email.strip().lower(), email.strip())
    return {"name": git_global("user.name"), "emails": list(emails.values())}


def is_real_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def subdirs(directory: Path) -> list[Path]:
    """Return child directories that are not hidden, skipped or symlinks."""
    try:
        with os.scandir(directory) as entries:
            return [
                Path(entry.path) for entry in entries
                if not entry.name.startswith(".") and entry.name not in SKIP_DIRS
                and entry.is_dir(follow_symlinks=False)
            ]
    except OSError:
        return []


def find_repos(root: Path, max_depth: int) -> list[Path]:
    """Find directories with a .git directory, up to max_depth below root."""
    repos: list[Path] = []
    stack = [(root, 0)]
    while stack:
        directory, depth = stack.pop()
        marker = directory / ".git"
        if is_real_dir(marker):
            repos.append(directory)
            continue
        if marker.exists() or marker.is_symlink():
            continue  # linked worktree or submodule: skipped, not descended into
        if depth < max_depth:
            stack.extend((child, depth + 1) for child in subdirs(directory))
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
    stats: dict = {"authored_commits": 0, "last_authored": None, "languages": Counter()}
    counting = False
    for line in text.splitlines():
        header = HEADER_RE.match(line)
        if header:
            counting = _take_header(header, emails, stats) and (
                stats["authored_commits"] <= max_commits)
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
    stats["authored_commits"] += 1
    if stats["last_authored"] is None:
        stats["last_authored"] = date
    return True


def analyze_repo(repo: Path, emails: list[str], max_commits: int) -> dict | None:
    """Return the facts for one repo, or None when the user has no commits in it."""
    stats = parse_log(git_log(repo, emails), {email.lower() for email in emails}, max_commits)
    if stats["authored_commits"] == 0:
        return None
    return {
        "path": str(repo),
        "authored_commits": stats["authored_commits"],
        "last_authored": stats["last_authored"],
        "languages": stats["languages"],
        "frameworks": detect.detect_frameworks(repo),
    }


def gh_json(args: list[str]) -> object:
    proc = detect.run(["gh", *args], GH_TIMEOUT_S)
    if proc is None:
        raise GhError("gh is not available or timed out")
    if proc.returncode != 0:
        raise GhError(f"gh exited with status {proc.returncode}")
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise GhError("gh returned invalid JSON") from exc


def primary_language(repo: dict) -> str | None:
    language = repo.get("primaryLanguage")
    if isinstance(language, dict) and isinstance(language.get("name"), str):
        return language["name"]
    return None


def summarize_repos(items: object) -> tuple[int, dict[str, int]]:
    if not isinstance(items, list):
        raise GhError("unexpected output from gh repo list")
    own = [item for item in items if isinstance(item, dict) and not item.get("isFork")]
    languages = Counter(name for name in map(primary_language, own) if name)
    return len(own), dict(sorted(languages.items()))


def github_facts() -> dict:
    try:
        user = gh_json(["api", "user"])
        if not isinstance(user, dict):
            raise GhError("unexpected output from gh api user")
        count, languages = summarize_repos(
            gh_json(["repo", "list", "--limit", "100",
                     "--json", "name,primaryLanguage,pushedAt,isFork"]))
    except GhError as exc:
        return {"error": str(exc)}
    return {
        "login": user.get("login"),
        "name": user.get("name"),
        "created_at": user.get("created_at"),
        "public_repos": user.get("public_repos"),
        "repo_count": count,
        "repo_languages": languages,
    }


def existing_roots(paths: list[str]) -> list[str]:
    roots = [Path(path).expanduser().absolute() for path in paths]
    unique = dict.fromkeys(str(root) for root in roots if root.is_dir())
    return list(unique)


def default_roots() -> list[str]:
    workspace = Path.home() / "workspace"
    return [str(workspace if workspace.is_dir() else Path.home())]


def collect_repos(roots: list[str], max_depth: int) -> list[Path]:
    found: dict[str, Path] = {}
    for root in roots:
        for repo in find_repos(Path(root), max_depth):
            found.setdefault(str(repo.absolute()), repo.absolute())
    return [found[key] for key in sorted(found)]


def build_report(args: argparse.Namespace, ident: dict) -> dict:
    roots = existing_roots(args.root or default_roots())
    facts = (analyze_repo(repo, ident["emails"], args.max_commits)
             for repo in collect_repos(roots, args.max_depth))
    repos = sorted((item for item in facts if item),
                   key=lambda item: (-item["authored_commits"], item["path"]))
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "identity": ident,
        "roots": roots,
        "repos": repos,
        "languages": _sum_counts(repo["languages"] for repo in repos),
        "frameworks": _sum_counts(repo["frameworks"] for repo in repos),
        "toolchains": detect.toolchains(),
        "github": github_facts() if args.github else None,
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
    ident = identity(args.email)
    if not ident["emails"]:
        sys.stderr.write("no git identity email found; pass --email EMAIL\n")
        return 2
    print(json.dumps(build_report(args, ident), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
