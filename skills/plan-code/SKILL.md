---
name: plan-code
description: Plan a code change before building it by interviewing the user in rounds about architecture and design decisions (grilling), tailored to a saved profile of the user's coding background that is built on first run, then save the plan and, after a quick confirmation, hand it to fix-code. For plans spanning several repositories or components, act as project manager over one fix-code run per repository, reporting each pull request as it lands and a full report at the end. Use when asked to plan, design, or think through code, a feature, or a project before implementing it.
---

# Plan Code

Decide what to build and how before any code is written: plan-code decides, fix-code builds. plan-code itself never edits product code, creates branches, commits, or pushes.

## Storage

Everything lives under `~/.config/plan-code/` (the env var `PLAN_CODE_HOME` overrides it). Nothing goes into a repository.

- `profile.md`: the user's background profile ([profile](references/profile.md)).
- `plans/<date>-<slug>/plan.md`: one saved plan per planning session. Create the directory with `python3 <skill>/scripts/pm.py new-plan --slug <slug>`; it prints the absolute path.
- `plans/<date>-<slug>/instances/<name>/`: per-repository run files in project manager mode (`brief.md`, `status.json`, `output.json`, `stderr.log`).

`<skill>` is this skill's base directory.

## Workflow

0. **Profile.** If `profile.md` is missing, build it per [profile](references/profile.md): first ask the user's OK to scan (Local and GitHub, Local only, None, or No coding background), then scan accordingly; with None, ask the longer self-report interview instead; with No coding background, ask nothing more and default all technical details. Levels use the scale none, beginner, medium, advanced, expert (or 1-10), stated in each question. Otherwise read it silently; when it is older than 180 days, ask one line before refreshing it (see [profile](references/profile.md)). Use it throughout: recommend the user's familiar stack by default, skip basics in advanced and expert areas, explain trade-offs more at beginner level. The profile never overrides an explicit answer. It also gates which technical questions are asked at all; only levels the user confirmed count, since code in their repositories may be AI-written and is not proof of understanding (see "Who decides technical details" in [interview](references/interview.md)).
1. **Frame.** Restate the goal in a few lines. Identify the repositories and components involved (local checkouts, remotes). Facts are the agent's job: dispatch a sub-agent with fresh context for codebase exploration and start its description with `research:`.
2. **Interview** per [interview](references/interview.md) until the frontier is empty and the user confirms shared understanding. After the first round, create the plan directory with `pm.py new-plan` and keep a `draft` plan.md updated after every round.
3. **Write the plan** in the format of [handoff](references/handoff.md), finishing the draft. Always save it, even when handing off.
4. **Confirm.** Ask one short question and end the message on its own paragraph with it, for example: "Hand this plan to fix-code now (3 repositories, mode=advanced for multi-repo)?" Yes: go to step 5. No or later: keep the plan, give its absolute path and how to resume (`/plan-code resume <path>`, or invoke fix-code with the plan path).
5. **Hand off** per [handoff](references/handoff.md): one repository (even with several components), invoke the fix-code skill in this session with the plan, as one fix-code run; several repositories, run in project manager mode.

## Resume

`/plan-code` with a saved plan path or slug: read `plan.md` (and the instance statuses with `pm.py status`). Before continuing, dispatch a `research:` sub-agent to check the plan's facts against the repositories as they are now, and raise anything that changed. Then continue the interview (status `draft`) or hand off. To rerun a failed, timed-out, or stopped instance, see [handoff](references/handoff.md).

## Rules

- Decisions belong to the user. Never answer an interview question yourself; look up facts, ask for decisions. The one exception: technical details the user likely does not know are defaulted to industry standards and recorded in the plan for the user to override.
- plan-code never edits, commits, or pushes, and never merges a pull request.
- The profile stays local: never put it in PRs, commit messages, or briefs beyond the stack facts a brief needs.
- Git rules belong to fix-code; delegate them, do not duplicate them.
- Never use `ScheduleWakeup`, `sleep`, or polling loops to wait for instances; background Bash completion notifications only.

## Attribution

The interview loop is adapted from Matt Pocock's `grilling` and `grill-me` skills (https://github.com/mattpocock/skills), MIT License, Copyright (c) 2026 Matt Pocock.
