"""Language and framework tables, toolchain and GitHub helpers for profile_scan.py.

Framework detection reads only the manifest files listed below, at the repo root.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path, PurePosixPath

MAX_MANIFEST_BYTES = 512 * 1024
TOOL_TIMEOUT_S = 5
VERSION_ARGS = {"go": ["version"], "kubectl": ["version", "--client"]}
GH_TIMEOUT_S = 60
MACOS_JAVA_STUB = "/usr/bin/java"
MACOS_JAVA_HOME = "/usr/libexec/java_home"
TOOLS = (
    "python3", "node", "go", "rustc", "java", "ruby", "docker", "kubectl",
    "terraform", "dotnet", "swift", "gh",
)

LANGUAGE_EXTENSIONS = {
    "Python": ("py",),
    "JavaScript": ("js", "jsx", "mjs", "cjs"),
    "TypeScript": ("ts", "tsx"),
    "Go": ("go",),
    "Rust": ("rs",),
    "Java": ("java",),
    "Kotlin": ("kt",),
    "C#": ("cs",),
    "Ruby": ("rb",),
    "PHP": ("php",),
    "Swift": ("swift",),
    "C": ("c", "h"),
    "C++": ("cpp", "cc", "hpp"),
    "Scala": ("scala",),
    "Shell": ("sh", "bash", "zsh"),
    "SQL": ("sql",),
    "HTML": ("html",),
    "CSS": ("css", "scss", "sass"),
    "Vue": ("vue",),
    "Svelte": ("svelte",),
    "Dart": ("dart",),
    "Terraform": ("tf",),
}

EXT_LANGUAGES = {
    ext: lang for lang, exts in LANGUAGE_EXTENSIONS.items() for ext in exts
}

PACKAGE_JSON_FRAMEWORKS = {
    "react": "React",
    "next": "Next.js",
    "vue": "Vue",
    "svelte": "Svelte",
    "@angular/core": "Angular",
    "express": "Express",
    "fastify": "Fastify",
    "@nestjs/core": "NestJS",
    "jest": "Jest",
    "vitest": "Vitest",
    "@playwright/test": "Playwright",
    "typescript": "TypeScript",
    "tailwindcss": "Tailwind CSS",
    "electron": "Electron",
    "react-native": "React Native",
}

PYTHON_RULES = (
    ("django", "Django"),
    ("flask", "Flask"),
    ("fastapi", "FastAPI"),
    ("pytest", "pytest"),
    ("pandas", "pandas"),
    ("numpy", "NumPy"),
    ("sqlalchemy", "SQLAlchemy"),
    ("pydantic", "Pydantic"),
)
SPRING_RULES = (("spring-boot", "Spring Boot"),)

# manifest file -> (lowercase substring, framework name) pairs
TEXT_RULES = {
    "pyproject.toml": PYTHON_RULES,
    "requirements.txt": PYTHON_RULES,
    "Cargo.toml": (("tokio", "Tokio"), ("axum", "Axum")),
    "pom.xml": SPRING_RULES,
    "build.gradle": SPRING_RULES,
    "build.gradle.kts": SPRING_RULES,
    "Gemfile": (("rails", "Rails"),),
}

# root file that alone marks a framework or toolchain
FILE_MARKERS = {
    "go.mod": "Go modules",
    "Cargo.toml": "Cargo",
    "Dockerfile": "Docker",
    "docker-compose.yml": "Docker Compose",
    "docker-compose.yaml": "Docker Compose",
    "compose.yaml": "Docker Compose",
}


def language_for(path: str) -> str | None:
    """Return the language of a repo-relative file path, or None if not mapped."""
    return EXT_LANGUAGES.get(PurePosixPath(path).suffix[1:].lower())


def detect_frameworks(repo: Path) -> list[str]:
    """Return the sorted framework names found in the manifests at the repo root."""
    names = _package_json_names(repo)
    names |= _text_rule_names(repo)
    names |= _marker_names(repo)
    return sorted(names)


def safe_check(check: Callable[[], bool]) -> bool:
    """Run a filesystem check; a path that cannot be read counts as False."""
    try:
        return check()
    except OSError:
        return False


def _is_file(path: Path) -> bool:
    return safe_check(path.is_file)


def _read(path: Path) -> str:
    if not _is_file(path):
        return ""
    try:
        with path.open("rb") as handle:
            return handle.read(MAX_MANIFEST_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _package_json_names(repo: Path) -> set[str]:
    try:
        data = json.loads(_read(repo / "package.json") or "null")
    except ValueError:
        return set()
    if not isinstance(data, dict):
        return set()
    keys: set[str] = set()
    for section in ("dependencies", "devDependencies"):
        block = data.get(section)
        if isinstance(block, dict):
            keys |= set(block)
    return {PACKAGE_JSON_FRAMEWORKS[key] for key in keys if key in PACKAGE_JSON_FRAMEWORKS}


def _text_rule_names(repo: Path) -> set[str]:
    names: set[str] = set()
    for filename, rules in TEXT_RULES.items():
        text = _read(repo / filename).lower()
        names |= {name for token, name in rules if token in text}
    return names


def _marker_names(repo: Path) -> set[str]:
    names = {name for filename, name in FILE_MARKERS.items() if _is_file(repo / filename)}
    if _has_match(repo, ("*.tf",)):
        names.add("Terraform")
    if _has_match(repo / ".github" / "workflows", ("*.yml", "*.yaml")):
        names.add("GitHub Actions")
    return names


def _has_match(directory: Path, patterns: tuple[str, ...]) -> bool:
    return safe_check(lambda: any(
        next(directory.glob(pattern), None) is not None for pattern in patterns))


def run(argv: list[str], timeout: float,
        cwd: Path | None = None) -> subprocess.CompletedProcess[str] | None:
    """Run argv without a shell and without stdin; None when it cannot run or times out."""
    try:
        return subprocess.run(
            argv, capture_output=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=False, stdin=subprocess.DEVNULL, cwd=cwd,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def macos_jdk_installed() -> bool:
    """macOS's /usr/bin/java stub opens an "install a JDK" dialog when none is installed."""
    proc = run([MACOS_JAVA_HOME], TOOL_TIMEOUT_S)
    return proc is not None and proc.returncode == 0


def tool_version(tool: str) -> str | None:
    path = shutil.which(tool)
    if path is None or (path == MACOS_JAVA_STUB and not macos_jdk_installed()):
        return None
    proc = run([path, *VERSION_ARGS.get(tool, ["--version"])], TOOL_TIMEOUT_S)
    if proc is None or proc.returncode != 0:
        return None
    lines = (proc.stdout + "\n" + proc.stderr).splitlines()
    return next((line.strip() for line in lines if line.strip()), None)


def toolchains() -> dict[str, str]:
    versions = {tool: tool_version(tool) for tool in TOOLS}
    return {tool: value for tool, value in versions.items() if value}


class GhError(Exception):
    """A gh call failed; the message is shown in the report."""


def gh_json(args: list[str]) -> object:
    proc = run(["gh", *args], GH_TIMEOUT_S)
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
