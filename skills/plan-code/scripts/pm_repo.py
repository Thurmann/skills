"""Pull request URL matching for pm.py, scoped to the instance repository's origin remote."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess

GITHUB_PR_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")
REMOTE_RE = re.compile(
    r"^(?:[a-z+]+://)?(?:[^@/]+@)?(?P<host>[^/:]+)[/:](?P<owner>[\w.-]+)/(?P<name>[\w.-]+?)(?:\.git)?/?$"
)
GIT_TIMEOUT_S = 10


def origin_url(repo: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "remote", "get-url", "origin"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=GIT_TIMEOUT_S, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def pr_pattern(repo: Path) -> re.Pattern[str]:
    """PR URLs of the repo's origin (any host), or every github.com PR URL without one."""
    match = REMOTE_RE.match(origin_url(repo) or "")
    if match is None:
        return GITHUB_PR_RE
    host, owner, name = (re.escape(match[key]) for key in ("host", "owner", "name"))
    return re.compile(rf"https://{host}/{owner}/{name}/pull/\d+")


def pr_urls(text: str, repo: Path) -> list[str]:
    return list(dict.fromkeys(pr_pattern(repo).findall(text)))
