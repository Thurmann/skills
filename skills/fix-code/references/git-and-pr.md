# Fresh branches, preserved history, PR delivery

## Existing repository

Inspect `git status --short`, current branch, remotes, and default-branch metadata. Fetch the chosen base when network/auth permit; fetch updates remote-tracking refs, not local main. Prefer the latest remote default ref such as `origin/main`. Never `pull`/checkout/rebase the user's main to update it. Do not assume origin, GitHub, or main when metadata says otherwise.

Use the bundled helper by its actual absolute path, `<skill>/scripts/git_guard.py`. `start` has two forms, chosen by the workspace rule in SKILL.md. Both create a new `fix-code/<slug>-<unique-id>` branch, record protected local refs and base ancestry, store guard state under the Git common directory, and return JSON paths. Branch names are always new; no existing branch is reused. Pass `--protect <default-branch-name>` when a non-origin default is not otherwise discoverable or the selected base differs from that default. Never point the helper at existing user files.

Separate worktree (Advanced, or a bridge-prepared task):

```text
python3 <skill>/scripts/git_guard.py start --repo <repo> --name <task-slug> --base <verified-base-ref>
```

By default the worktree is `~/workspace/worktrees/<repository-directory-name>/fix-code-<slug>-<unique-id>/task`, even when the source checkout is elsewhere. The `fix-code-<slug>-<unique-id>` directory is the task folder: the guard records it in the state as `task_dir`, and unit worktrees go into it too, so every worktree of one change sits in one folder that `clean-worktrees.sh` removes as a whole. Optional `--worktree <new-path>` selects a destination outside and separate from the original checkout (no task folder then; units keep the flat default below); the helper rejects destinations inside or above the source checkout. The original checkout is not touched.

In place (Simple, or Medium before growth):

```text
python3 <skill>/scripts/git_guard.py start --repo <repo> --name <task-slug> --base <verified-base-ref> --in-place
```

Runs `git switch -c` in the existing main checkout. Preconditions: run from the main checkout root (not a linked worktree), tracked files clean, and no merge/rebase/cherry-pick/revert in progress. Otherwise it refuses; use the worktree form instead. Untracked files are left alone, but it also refuses when the switch to the base would overwrite or remove an untracked or ignored file (any file that differs between HEAD and the base, or a path under or above one). Move such files aside or use the worktree form. It records the original branch/head and the pre-existing untracked files in state.

Medium growth, relocating an in-place task to a worktree after committing:

```text
python3 <skill>/scripts/git_guard.py relocate --state <state-json> [--worktree <new-path>]
```

Requires tracked files clean (commit first). Moves the task branch to a separate worktree (by default `<task-folder>/task`, as for `start`) and returns the original checkout to its original branch/head. Same destination rules as `start`. It refuses if new untracked, non-ignored files appeared since the task started ("commit or remove new task files first"), if the switch back would overwrite or remove untracked or ignored files, or if the original branch no longer exists; nothing is switched in these cases.

Publish an in-place task, after its final commit and before creating the PR:

```text
python3 <skill>/scripts/git_guard.py finish --state <state-json> [--remote origin]
```

Runs `check`, verifies that the switch back is safe, pushes only the task branch (`git push --no-follow-tags --recurse-submodules=no -u <remote> HEAD:refs/heads/<task-branch>`, overriding tag and submodule push settings), then returns the checkout to its original branch/head and keeps the task branch. Same preconditions and refusals as `relocate`; it also refuses worktree states and unknown remotes, and pushes nothing when it refuses. If the push fails, the checkout stays on the task branch: report the failure and retry `finish` once it is resolved. After `finish`, the checkout is back on its original branch, so never push `HEAD` from it: do follow-up work (for example review fixes) only after `relocate`, from the task worktree. To push the task branch again without new edits, name it as the source: `git push <remote> <task-branch>:refs/heads/<task-branch>`.

To return the checkout without pushing (for example when publication is blocked):

```text
python3 <skill>/scripts/git_guard.py restore --state <state-json>
```

Returns the checkout to its original branch/head and keeps the task branch. Same preconditions and refusals as `relocate`.

If the task later needs a worktree (for example, follow-up work after `restore`), run `relocate` on the restored state: it leaves the checkout alone, creates the worktree for the task branch, and updates the state. Then work in that worktree.

Use the emitted paths in all later calls:

```text
python3 <skill>/scripts/git_guard.py check --state <state-json>
```

Advanced mode keeps its persistent task record (the architect's plan, decisions, and specification clarifications) as `plan.md` in its progress directory, `.fix-code-progress/` at the worktree root, next to the per-agent progress files (see [modes](modes.md)). The directory ignores itself through its own `.gitignore` containing `*`, so it survives across sessions with the worktree and never shows up in `git status`. Never stage it, and never add it to the repository's own `.gitignore`. Apart from that directory, do not create task records, notes, or scratch files inside the worktree.

`check` is used the same way for in-place and worktree tasks. It requires the exact task branch in the recorded workspace, protects existing default/base branch refs, and verifies the last checkpoint remains an ancestor of HEAD. It also rejects detached HEAD, merge/rebase/cherry-pick/revert operations in progress, changed push routing (remote URLs, `url.*.insteadOf`/`pushInsteadOf`, `remote.pushDefault`, `branch.*.pushRemote`; states written by older helpers check remote URLs only), and linked task worktrees that disappeared. Run before and after commits and before publishing. Do not edit state to bypass a failure. The helper does not prohibit arbitrary Git commands; compliance with the skill's restrictions remains mandatory.

## Parallel unit branches

Only one agent writes in a worktree at a time. A unit's worktree and agent persist for the unit's lifetime and a worktree whose unit is done may take the next queued unit of the same role with disjoint allowed files (see the unit and agent lifecycle in [modes](modes.md), Advanced item 4). To run writers in parallel (Advanced testers and implementers, or independent Medium units), give each its own unit:

```text
python3 <skill>/scripts/git_guard.py spawn-unit --state <task-state> --name <unit-name> [--worktree <new-path>]
```

This creates the local branch `<task-branch>--<unit-slug>` from the task branch's current HEAD in its own worktree, by default `<task-folder>/<unit-slug>` next to the task worktree (for a task without a task folder, such as one started with `--worktree`: `~/workspace/worktrees/<repository-directory-name>/fix-code-<slug>-<unique-id>--<unit-slug>`), and writes a unit state next to the task state; the task state lists it under `units`. The unit's writer runs `check --state <unit-state>` before and after its commits, like any task. Unit branches are local only: never push them or open PRs for them.

```text
python3 <skill>/scripts/git_guard.py rebase-unit --state <task-state> --unit <unit-slug>
python3 <skill>/scripts/git_guard.py integrate-unit --state <task-state> --unit <unit-slug> [--cleanup]
```

`rebase-unit` rebases the unit's commits onto the current task HEAD without changing the task branch; use it to test a unit against already-integrated work. Tracked files in the unit worktree must be clean. `integrate-unit` does the same rebase, then fast-forwards the task branch to the unit (`merge --ff-only`, never a merge commit), so each unit commit appears individually in a linear history. Without `--cleanup`, the unit branch then equals the task head and keeps working: run `rebase-unit` to pick up newly integrated work before continuing. `--cleanup` removes the unit worktree and deletes the unit branch with a safe `branch -d`; use it only when the worktree has no further work, and before the PR at the latest. On a rebase conflict, the command aborts the rebase and changes nothing: resolve it in the unit worktree with `git rebase <task-branch>`, then rerun the command. Until then the unit's `check` reports a possible rewrite; the command records the rebased head. Integrate units one at a time, rerun the affected checks after each integration, and run the full suite on the task branch before pushing.

This is the only rebase the skill allows: local, never-pushed unit branches onto the task branch. The task branch only moves forward (ordinary commits and fast-forwards); it is never rebased or force-pushed.

Task work needs uncommitted changes from the original checkout only when the human explicitly identifies them as input. Do not silently copy the dirty tree; agree on a scoped transfer or leave it in place and report the dependency.

If updates from the base are required later, merge the base into the task branch with a new merge commit only when necessary, inspect conflicts, and reverify. Never rebase the task branch. Do not merge the task branch into main. A new independent task gets a new branch even when another task is unfinished.

## New repositories start with main as the default

Creating a new repository is in scope only when the task requests it. Honor its requested owner/path/name and visibility; for an unspecified remote visibility, use private if available rather than public. Confirm identity when the account/owner cannot be inferred. A request to create a skill is not authorization to create a remote project.

If the host already provides an initialized default branch, treat it as an existing repository: protect that branch and branch from it normally. Do not replace its history or bypass existing protections.

For a genuinely empty local repository, use:

```text
python3 <skill>/scripts/git_guard.py bootstrap --repo <new-empty-directory> --name <task-slug>
```

This initializes a completely NEW repository with `main` as its default branch, creates one empty root commit using the user's configured Git identity, then creates a fresh implementation branch in a separate worktree from `main`. The empty baseline gives the first PR a common ancestor. This one-time initialization is authorized without an additional permission prompt. After that baseline exists, `main` is protected: all project files, implementation commits, fixes, and tests belong on the task branch.

When creating the authorized remote, publish the recorded empty `main` baseline first using the explicit refspec `refs/heads/main:refs/heads/main`, then publish the explicit task branch. Set the hosted repository's default branch to `main` and verify it before opening the first PR against `main`. Do not ask for additional permission to initialize the new repository, publish these branches, set the initial default, or open the PR. The baseline push is allowed only to initialize a genuinely empty remote; never advance or overwrite an existing remote `main`. Do not merge the PR or add implementation commits to `main`. If registering a remote would change recorded guard routing, publish to the verified explicit remote URL instead of modifying guard state.

After creating the authorized remote repository, create the `AI` and `fix-code` labels in it (same commands and colors as in the PR bullet below) before opening the first PR.

`bootstrap` refuses an existing Git repository or a nonempty destination. It may leave its newly initialized repository behind if Git identity/commit creation fails; inspect and recover it without deleting user files or inventing author identity.

## Commits and remote publication

- Before each commit, guard-check; inspect `git diff`, staged files, and `git diff --check`. Stage named task paths, not the entire user's checkout. Follow repository conventions and avoid secrets/generated bulk unrelated to the request.
- Use ordinary new commits. Never `commit --amend`, rebase (except the guard-run unit-branch rebase above), reset, force push (including `--force-with-lease`), or rewrite/squash existing commits. No branch deletion or replacement as a shortcut; the only deletion is `integrate-unit --cleanup` of an integrated unit branch.
- After the commit, guard-check again. Reinspect the actual diff against the recorded base and the verification evidence.
- Confirm the forge/account/remote are the intended delivery target. Push an explicit refspec to the chosen remote for the task branch only, with `-u` so the local task branch tracks the PR branch: `git push -u <remote> HEAD:refs/heads/<task-branch>` (for an in-place task, `finish` runs this push with tag and submodule pushing disabled). The upstream is for status only (ahead/behind, no-upstream checks); never pull through it, and keep naming the explicit refspec on every push. Never bare `git push`, `--all`, `--mirror`, or a wildcard. The one-time initial publication of `refs/heads/main` to a new empty remote is the single additional permitted ref and must match the helper's recorded empty baseline; it does not authorize later pushes to main.
- Check existing PRs for this exact branch before creating one. Authorized retries update/reuse that PR; they do not create duplicates. A merged or closed change requires a new branch for new work.
- Use the connected forge tool when sufficient. Otherwise use an authenticated provider CLI, such as `gh pr create` with explicit head/base and a temporary body file. Keep PR text out of shell interpolation. Worktree edits, ordinary commits, task-branch pushes, and PR creation/updates are already authorized by the fix-code task unless the user limits its scope; do not pause for additional permission for them. Ask for provider authentication only when actually missing; complete local implementation and verification first.
- Label every PR the skill creates with `AI` and `fix-code`. Before creating the PR, list the target repo's labels (`gh label list --repo <owner/repo> --json name --limit 1000`) and create only the missing ones with `gh label create <name> --repo <owner/repo> --color <hex> --description <text>` (`AI`: `5319e7`, "Created with AI assistance"; `fix-code`: `0e8a16`, "Created by the fix-code skill"). Never use `--force`; never edit or delete existing labels. Pass `--label AI --label fix-code` to `gh pr create`. When reusing an existing PR for the task branch, add any missing labels with `gh pr edit <pr> --repo <owner/repo> --add-label AI --add-label fix-code`. If labels cannot be created or applied (for example, missing permission), still create or keep the PR and report that it is unlabeled. With a non-GitHub forge, use its equivalent or report that labels were not applied.
- Open a normal PR when verified and appropriate, or draft when checks are incomplete or the user requests it. Describe problem, behavior, meaningful checks, and limitations. Attach the PR to the chat using the runtime's attachment tool when available.
- Re-check the created PR's URL/head/base. Never merge it, approve it on the user's behalf, deploy, or enable auto-merge. Report creation failures precisely and preserve the local branch/worktree; do not say the task is fully delivered without a PR.

## Failure handling

A protected-ref change or lost checkpoint may have been caused by another human/chat. Stop mutations, report observed old/new refs, and preserve evidence. Do not auto-reset or repair the other actor's history. If the base cannot be identified, request only that choice while continuing read-only investigation. Use provider-specific PR equivalents where appropriate; never silently publish to a different account/repository.
