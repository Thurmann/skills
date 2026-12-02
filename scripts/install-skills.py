#!/usr/bin/env python3
"""Symlink workspace skills into local Codex and Claude Code skill directories, and the
helper scripts into $WORKSPACE (default ~/workspace). With --copy, install copies instead."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys
import uuid


def skill_sources(root: Path) -> list[Path]:
    if not root.is_dir():
        raise RuntimeError(f"Skills source directory does not exist: {root}")
    result = sorted(
        path for path in root.iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file()
    )
    if not result:
        raise RuntimeError(f"No skill directories containing SKILL.md found in {root}")
    return result


def is_linked(destination: Path, source: Path) -> bool:
    return destination.is_symlink() and Path(os.readlink(destination)) == source


def remove(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path)


def stage(source: Path, staging: Path, copy: bool) -> None:
    if not copy:
        staging.symlink_to(source)
    elif source.is_dir():
        shutil.copytree(source, staging, symlinks=True)
    else:
        shutil.copy2(source, staging)


def install(source: Path, destination: Path, copy: bool, dry_run: bool) -> None:
    """Symlink (or with copy, copy) source to destination, replacing whatever is there."""
    verb = "copy" if copy else "link"
    if not copy and is_linked(destination, source):
        print(f"Already linked {source.name} -> {destination}")
        return
    if dry_run:
        print(f"Would {verb} {source.name} -> {destination}")
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.parent / f".{destination.name}.staging-{uuid.uuid4().hex}"
    backup = destination.parent / f".{destination.name}.backup-{uuid.uuid4().hex}"
    had_destination = destination.exists() or destination.is_symlink()
    try:
        stage(source, staging, copy)
        if had_destination:
            os.replace(destination, backup)
        os.replace(staging, destination)
    except Exception:
        backed_up = backup.exists() or backup.is_symlink()
        if backed_up and not (destination.exists() or destination.is_symlink()):
            os.replace(backup, destination)
        if staging.exists() or staging.is_symlink():
            remove(staging)
        raise
    if had_destination:
        remove(backup)
    print(f"{'Copied' if copy else 'Linked'} {source.name} -> {destination}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="show target paths without changing anything")
    parser.add_argument(
        "--copy", action="store_true",
        help="install frozen copies instead of symlinks to this checkout",
    )
    args = parser.parse_args()

    workspace_root = Path(__file__).resolve().parents[1]
    sources = skill_sources(workspace_root / "skills")
    home = Path.home()
    # Current Codex reads user skills from ~/.agents/skills; the older
    # $CODEX_HOME/skills (~/.codex/skills) location is no longer installed to.
    codex_targets = [home / ".agents" / "skills"]

    targets: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for target in codex_targets:
        resolved = target.resolve()
        if resolved not in seen:
            targets.append(("Codex", target))
            seen.add(resolved)

    claude_home = home / ".claude"
    if shutil.which("claude") or claude_home.is_dir():
        target = claude_home / "skills"
        resolved = target.resolve()
        if resolved not in seen:
            targets.append(("Claude Code", target))
            seen.add(resolved)
    else:
        print("Claude Code not detected; skipping its skill directory.")

    print(f"Source: {workspace_root / 'skills'} ({len(sources)} skills)")
    for product, target_root in targets:
        for source in sources:
            print(f"{product}: ", end="")
            install(source, target_root / source.name, args.copy, args.dry_run)

    # Same default as the scripts themselves use for $WORKSPACE.
    workspace = Path(os.environ.get("WORKSPACE") or home / "workspace").expanduser()
    scripts = workspace_root / "scripts"
    for source, destination in [
        (scripts / "clean-worktrees.sh", workspace / "worktrees" / "clean-worktrees.sh"),
        (scripts / "open-prs.sh", workspace / "open-prs.sh"),
    ]:
        print("Script: ", end="")
        install(source, destination, args.copy, args.dry_run)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError) as error:
        print(f"install-skills: {error}", file=sys.stderr)
        raise SystemExit(1)
