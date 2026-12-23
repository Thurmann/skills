# Skills and tools

This repository is the source of truth for personal skills and related tools. The [technical specification](Tech_Spec.md) describes its architecture, data flow and every feature.

- `skills/<skill-name>/` contains portable agent skills.
- `bridge/slack-bridge-core/` — the shared fix-code Slack bridge code (protocol, queue, runner, Git, routing, config, CLI) and cloud deployment scripts in `deploy/`; see [`deploy/README.md`](bridge/slack-bridge-core/deploy/README.md) for the cloud setup.
- `bridge/slack-fix-code-personal-bridge/` — the personal variant: runs locally with your authenticated `gh` account.
- `bridge/slack-fix-code-personal-cloud-bridge/` — the personal variant on an unattended cloud VM, with a personal GitHub token file.
- `bridge/slack-fix-code-company-bridge/` — the company variant: GitHub App installation tokens via a token file, and Claude via Vertex AI or Microsoft Foundry.
- `scripts/install-skills.py` symlinks the skills into Codex and, when present, Claude Code, and the helper scripts below into `$WORKSPACE`.
- `scripts/clean-worktrees.sh` removes fix-code worktrees under `$WORKSPACE/worktrees` (default `~/workspace/worktrees`), showing each worktree's branch, status, and added/last-changed dates. fix-code puts each change's task and unit worktrees in one task folder (`<repo>/fix-code-<slug>-<id>/`); the script lists that folder as one entry and removes all its worktrees, their branches, and the folder together. Run it with `--help` for options.
- `scripts/open-prs.sh [dir ...]` lists the open GitHub pull requests of every repository found recursively under the given folders (default: the current directory), grouped by repository, with each `PR#N` as a clickable terminal link. Requires an authenticated `gh` CLI.

## Skills

- [`fix-code`](skills/fix-code/SKILL.md) — fix bugs, implement features, or build repositories in Simple, Medium, or Advanced mode (chosen by a cheap precheck), with isolated Git branches and pull requests. Its eval set is in `skills/fix-code/evals/`.
- [`plan-code`](skills/plan-code/SKILL.md) — interview the user about architecture and design choices (tailored to a saved profile of their background), save the plan, and hand it to fix-code; coordinates one fix-code run per repository for multi-repo plans.
- [`quiz-gen`](skills/quiz-gen/SKILL.md) — create or improve quizzes in the PracticeCore JSON format for PracticeCLI and the browser, including MultiAnswer and Match questions, per-answer explanations and typed-answer leniency.
- [`travel-vlog`](skills/travel-vlog/SKILL.md) — plan, edit, render, and verify chronological travel vlogs made from real footage.

## Install the skills

Run the installer from the main checkout (not a worktree, since the links point at the checkout the installer runs from):

```bash
./scripts/install-skills.py
```

It symlinks each skill folder into `~/.agents/skills`, where Codex reads user skills, and into `~/.claude/skills` when Claude Code is present. Existing copies or stale links of the same name are replaced; unrelated installed skills are kept. It also links `clean-worktrees.sh` into `$WORKSPACE/worktrees/` and `open-prs.sh` into `$WORKSPACE/` (default `~/workspace`), so `~/workspace/open-prs.sh` checks every repository in the workspace.

Because the installed skills are links, edits in this checkout are live immediately, including uncommitted edits and whatever branch is checked out. Re-run the installer only when a skill is added or removed. Use `--copy` to install frozen copies instead, and `--dry-run` to preview. The dotfiles bootstrap (`sh bootstrap.sh skills`) runs this installer on a new machine.

Start a new agent session after installation so it discovers the updated skills. Keep project footage, proxies, render outputs, and personal production records out of this repository.

## Validate

Run `scripts/validate-skills.sh`. It requires Codex's `skill-creator` validator at `${CODEX_HOME:-~/.codex}/skills/.system/skill-creator/scripts/quick_validate.py` and exits 2 when that file is missing; with it present, the validator runs when Python has PyYAML, otherwise skill frontmatter is checked with Ruby's standard YAML parser. Details are in [`Tech_Spec.md`](Tech_Spec.md#validate-skillssh).

## Licensing

No repository license has been selected yet. Choose one before publishing if you want to grant reuse rights.
