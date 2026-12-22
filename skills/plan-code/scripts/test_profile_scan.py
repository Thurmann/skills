#!/usr/bin/env python3
"""Tests for profile_scan.py, run through its CLI against temporary git fixtures."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("profile_scan.py")
ADA = "ada@example.invalid"
OTHER = "other@example.invalid"
SECOND = "second@example.invalid"
DATE = "2025-03-04T10:00:00+00:00"
REAL_GIT = shutil.which("git")
REACT_FRAMEWORKS = sorted(
    ["React", "Vitest", "TypeScript", "Docker", "GitHub Actions", "FastAPI", "pytest"]
)


def real(path: str | Path) -> str:
    return os.path.realpath(str(path))


class ProfileScanTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.bin = self.tmp / "bin"
        self.gitbin = self.tmp / "gitbin"
        self.root = self.tmp / "ws"
        for folder in (self.home, self.bin, self.gitbin, self.root):
            folder.mkdir(parents=True)
        (self.gitbin / "git").symlink_to(REAL_GIT)
        self.gitconfig = self.tmp / "gitconfig"
        self.gitconfig.write_text("[user]\n\tname = Ada Dev\n\temail = ada@example.invalid\n")
        self.env = self.make_env()

    def make_env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(
            HOME=str(self.home),
            GIT_CONFIG_GLOBAL=str(self.gitconfig),
            GIT_CONFIG_NOSYSTEM="1",
            PATH=f"{self.bin}{os.pathsep}{self.gitbin}",
        )
        return env

    # Fixture helpers.

    def git(self, cwd: Path, *args: str) -> None:
        subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True
        )

    def repo(self, rel: str) -> Path:
        path = self.root / rel
        path.mkdir(parents=True, exist_ok=True)
        self.git(path, "init", "-q", "-b", "main")
        return path

    def commit(self, repo: Path, email: str, files: dict[str, str], date: str = DATE) -> None:
        for rel, text in files.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        self.git(repo, "add", "-A")
        env = dict(
            self.env,
            GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL=email, GIT_AUTHOR_DATE=date,
            GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL=email, GIT_COMMITTER_DATE=date,
        )
        subprocess.run(
            ["git", "commit", "-q", "-m", "work"],
            cwd=repo, env=env, check=True, capture_output=True, text=True,
        )

    def make_base(self) -> tuple[Path, Path]:
        """a: two ada commits (app.py; web/main.ts + web/style.css) and one other commit.
        b: only other commits. group/c: one ada commit at depth 2."""
        a = self.repo("a")
        self.commit(a, ADA, {"app.py": "print(1)\n"})
        self.commit(a, ADA, {"web/main.ts": "export {};\n", "web/style.css": "body {}\n"})
        self.commit(a, OTHER, {"x.go": "package main\n"})
        b = self.repo("b")
        self.commit(b, OTHER, {"README.md": "b\n"})
        c = self.repo("group/c")
        self.commit(c, ADA, {"notes.txt": "c\n"})
        return a, c

    def write_fake(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)

    def write_gh(self, user: dict | None = None, repos: list | None = None,
                 fail: bool = False) -> None:
        if fail:
            self.write_fake("gh", "import sys\nsys.exit(1)\n")
            return
        self.write_fake(
            "gh",
            "import sys\n"
            f"USER = {json.dumps(user)!r}\n"
            f"REPOS = {json.dumps(repos)!r}\n"
            "ARGS = sys.argv[1:]\n"
            "if ARGS == ['--version']:\n"
            "    print('gh version 2.0.0')\n"
            "elif ARGS[:2] == ['api', 'user']:\n"
            "    print(USER)\n"
            "elif ARGS[:2] == ['repo', 'list']:\n"
            "    print(REPOS)\n"
            "else:\n"
            "    sys.exit(1)\n",
        )

    # Run helpers.

    def run_scan(self, *args: str) -> subprocess.CompletedProcess[str]:
        cmd = [sys.executable, str(SCRIPT), *args]
        return subprocess.run(cmd, env=self.env, capture_output=True, text=True, timeout=120)

    def scan(self, *args: str) -> dict:
        result = self.run_scan("--root", str(self.root), *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def repo_paths(self, out: dict) -> list[str]:
        return [real(r["path"]) for r in out["repos"]]

    def repo_entry(self, out: dict, name: str) -> dict:
        matches = [r for r in out["repos"] if Path(r["path"]).name == name]
        self.assertEqual(len(matches), 1, f"repo {name!r} missing from {self.repo_paths(out)}")
        return matches[0]

    # Tests.

    def test_lists_repos_authored_by_identity_in_order(self) -> None:
        a, c = self.make_base()
        out = self.scan()
        self.assertEqual(self.repo_paths(out), [real(a), real(c)])
        entry_a = self.repo_entry(out, "a")
        self.assertEqual(entry_a["authored_commits"], 2)
        self.assertEqual(entry_a["last_authored"], "2025-03-04")
        self.assertEqual(self.repo_entry(out, "c")["authored_commits"], 1)

    def test_languages_count_only_files_touched_by_authored_commits(self) -> None:
        self.make_base()
        out = self.scan()
        expected = {"Python": 1, "TypeScript": 1, "CSS": 1}
        self.assertEqual(self.repo_entry(out, "a")["languages"], expected)
        self.assertEqual(out["languages"], expected)

    def test_identity_and_roots(self) -> None:
        self.make_base()
        out = self.scan()
        self.assertEqual(out["identity"], {"name": "Ada Dev", "emails": [ADA]})
        self.assertIn(real(self.root), [real(r) for r in out["roots"]])
        self.assertIn("generated_at", out)

    def test_extra_email_adds_identity_and_its_commits_count(self) -> None:
        self.make_base()
        s = self.repo("s")
        self.commit(s, SECOND, {"s.py": "s\n"})
        out = self.scan("--email", SECOND)
        self.assertEqual(out["identity"]["emails"], [ADA, SECOND])
        self.assertEqual(self.repo_entry(out, "s")["authored_commits"], 1)

    def test_author_email_match_is_case_insensitive(self) -> None:
        u = self.repo("u")
        self.commit(u, "ADA@Example.invalid", {"u.py": "u\n"})
        out = self.scan()
        self.assertEqual(self.repo_entry(out, "u")["authored_commits"], 1)

    def test_max_depth_skips_deeper_repos(self) -> None:
        a, _c = self.make_base()
        out = self.scan("--max-depth", "1")
        self.assertEqual(self.repo_paths(out), [real(a)])

    def test_skips_node_modules_hidden_worktrees_and_nested_repos(self) -> None:
        a = self.repo("a")
        self.commit(a, ADA, {"app.py": "print(1)\n"})
        self.commit(self.repo("node_modules/pkg"), ADA, {"p.js": "p\n"})
        self.commit(self.repo(".cache/r"), ADA, {"r.py": "r\n"})
        self.git(a, "worktree", "add", "-q", "-b", "wt-a", str(self.root / "wt-a"))
        self.commit(self.repo("a/vendor/nested"), ADA, {"n.py": "n\n"})
        out = self.scan()
        self.assertEqual(self.repo_paths(out), [real(a)])

    def test_detects_frameworks_and_aggregates_repo_counts(self) -> None:
        fw = self.repo("fw")
        package = {
            "dependencies": {"react": "18"},
            "devDependencies": {"vitest": "1", "typescript": "5"},
        }
        self.commit(fw, ADA, {
            "package.json": json.dumps(package),
            "Dockerfile": "FROM scratch\n",
            ".github/workflows/ci.yml": "name: ci\n",
            "pyproject.toml": '[project]\ndependencies = ["fastapi", "pytest"]\n',
        })
        fw2 = self.repo("fw2")
        self.commit(fw2, ADA, {"package.json": '{"dependencies":{"react":"18"}}'})
        out = self.scan()
        self.assertEqual(self.repo_entry(out, "fw")["frameworks"], REACT_FRAMEWORKS)
        self.assertEqual(out["frameworks"]["React"], 2)

    def test_dependency_match_is_exact_key(self) -> None:
        rd = self.repo("rd")
        self.commit(rd, ADA, {"package.json": '{"dependencies":{"react-dom":"18"}}'})
        out = self.scan()
        self.assertNotIn("React", self.repo_entry(out, "rd")["frameworks"])
        self.assertNotIn("React", out["frameworks"])

    def test_toolchains_from_path_skip_failing_tools(self) -> None:
        self.write_fake("node", "print('v22.1.0')\n")
        self.write_fake("python3", "print('Python 3.12.4')\n")
        self.write_fake("ruby", "import sys\nprint('boom', file=sys.stderr)\nsys.exit(1)\n")
        out = self.scan()
        self.assertEqual(out["toolchains"], {"node": "v22.1.0", "python3": "Python 3.12.4"})

    def test_github_is_null_without_flag(self) -> None:
        self.make_base()
        self.assertIsNone(self.scan()["github"])

    def test_github_summary_from_gh(self) -> None:
        self.make_base()
        self.write_gh(
            user={"login": "ada", "name": "Ada Dev", "created_at": "2015-01-01T00:00:00Z",
                  "public_repos": 7},
            repos=[
                {"name": "a", "primaryLanguage": {"name": "Python"},
                 "pushedAt": "2025-01-01T00:00:00Z", "isFork": False},
                {"name": "b", "primaryLanguage": {"name": "Python"},
                 "pushedAt": "2025-01-01T00:00:00Z", "isFork": False},
                {"name": "c", "primaryLanguage": None,
                 "pushedAt": "2025-01-01T00:00:00Z", "isFork": False},
                {"name": "d", "primaryLanguage": {"name": "Go"},
                 "pushedAt": "2025-01-01T00:00:00Z", "isFork": True},
            ],
        )
        github = self.scan("--github")["github"]
        self.assertEqual(github["login"], "ada")
        self.assertEqual(github["name"], "Ada Dev")
        self.assertEqual(github["created_at"], "2015-01-01T00:00:00Z")
        self.assertEqual(github["public_repos"], 7)
        self.assertEqual(github["repo_count"], 3)
        self.assertEqual(github["repo_languages"], {"Python": 2})

    def test_github_failure_is_reported_as_error_key(self) -> None:
        self.make_base()
        self.write_gh(fail=True)
        result = self.run_scan("--root", str(self.root), "--github")
        self.assertEqual(result.returncode, 0, result.stderr)
        github = json.loads(result.stdout)["github"]
        self.assertIsInstance(github, dict)
        self.assertIn("error", github)

    def test_missing_root_is_skipped(self) -> None:
        result = self.run_scan("--root", str(self.tmp / "does-not-exist"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["repos"], [])

    def test_first_and_last_authored_dates(self) -> None:
        p = self.repo("dates")
        self.commit(p, ADA, {"a.py": "a\n"}, date="2023-05-06T10:00:00+00:00")
        self.commit(p, ADA, {"b.py": "b\n"}, date="2025-03-04T10:00:00+00:00")
        entry = self.repo_entry(self.scan(), "dates")
        self.assertEqual(entry["first_authored"], "2023-05-06")
        self.assertEqual(entry["last_authored"], "2025-03-04")

    def test_repo_local_identity_used_without_global_or_email(self) -> None:
        self.gitconfig.write_text("")
        local = self.repo("local")
        self.git(local, "config", "user.name", "Local Name")
        self.git(local, "config", "user.email", "local@example.invalid")
        self.commit(local, "local@example.invalid", {"l.py": "l\n"})
        out = self.scan()
        self.assertEqual(self.repo_paths(out), [real(local)])
        self.assertEqual(out["identity"]["emails"], ["local@example.invalid"])
        self.assertEqual(out["identity"]["name"], "Local Name")

    def test_global_and_repo_local_emails_are_combined(self) -> None:
        local = self.repo("local")
        self.git(local, "config", "user.email", "LOCAL@example.invalid")
        self.commit(local, "LOCAL@example.invalid", {"l.py": "l\n"})
        out = self.scan()
        self.assertEqual(out["identity"]["emails"], [ADA, "LOCAL@example.invalid"])
        self.assertEqual(out["identity"]["name"], "Ada Dev")

    def test_repo_local_email_duplicate_of_global_is_dropped(self) -> None:
        self.gitconfig.write_text("[user]\n\tname = Ada Dev\n\temail = ADA@example.invalid\n")
        local = self.repo("local")
        self.git(local, "config", "user.email", "ada@example.invalid")
        self.commit(local, ADA, {"l.py": "l\n"})
        out = self.scan()
        self.assertEqual(out["identity"]["emails"], ["ADA@example.invalid"])

    def test_no_identity_email_exits_2(self) -> None:
        self.gitconfig.write_text("")
        result = self.run_scan("--root", str(self.root))
        self.assertEqual(result.returncode, 2)
        self.assertIn("--email", result.stderr)

    # Review round R1 fixes.

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores permissions")
    def test_unreadable_directory_is_skipped(self) -> None:
        a = self.repo("a")
        self.commit(a, ADA, {"app.py": "print(1)\n"})
        locked = self.repo("locked")
        self.commit(locked, ADA, {"l.py": "l\n"})
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)
        out = self.scan()
        self.assertIn(real(a), self.repo_paths(out))

    def test_no_root_uses_home_and_skips_privacy_folders(self) -> None:
        code_repo = self.home / "code" / "c-repo"
        for rel in ("Documents/d-repo", "Library/l-repo", "code/c-repo"):
            path = self.home / rel
            path.mkdir(parents=True)
            self.git(path, "init", "-q", "-b", "main")
            self.commit(path, ADA, {"f.py": "f\n"})
        result = self.run_scan()
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(self.repo_paths(out), [real(code_repo)])
        self.assertEqual([real(r) for r in out["roots"]], [real(self.home)])

    def test_kubectl_and_go_use_their_version_commands(self) -> None:
        self.write_fake("kubectl", "import sys\n"
                        "ARGS = sys.argv[1:]\n"
                        "if ARGS == ['version', '--client']:\n"
                        "    print('Client Version: v1.30.0')\n"
                        "else:\n"
                        "    sys.exit(1)\n")
        self.write_fake("go", "import sys\n"
                        "if sys.argv[1:] == ['version']:\n"
                        "    print('go version go1.22.0 darwin/arm64')\n"
                        "else:\n"
                        "    sys.exit(1)\n")
        out = self.scan()
        self.assertEqual(out["toolchains"]["kubectl"], "Client Version: v1.30.0")
        self.assertEqual(out["toolchains"]["go"], "go version go1.22.0 darwin/arm64")

    def test_global_identity_found_from_broken_repo_cwd(self) -> None:
        broken = self.tmp / "broken"
        broken.mkdir()
        (broken / ".git").write_text("gitdir: /nonexistent\n")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--root", str(self.root)],
            cwd=broken, env=self.env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["identity"]["emails"], [ADA])

    def test_run_leaves_no_pycache_next_to_script(self) -> None:
        copy = self.tmp / "copy"
        copy.mkdir()
        for name in ("profile_scan.py", "profile_detect.py"):
            shutil.copy2(SCRIPT.with_name(name), copy / name)
        self.commit(self.repo("a"), ADA, {"app.py": "print(1)\n"})
        env = {k: v for k, v in self.env.items() if k != "PYTHONDONTWRITEBYTECODE"}
        result = subprocess.run(
            [sys.executable, str(copy / "profile_scan.py"), "--root", str(self.root)],
            env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((copy / "__pycache__").exists())


if __name__ == "__main__":
    unittest.main()
