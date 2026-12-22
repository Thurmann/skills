# Handoff

## Plan file

Save the plan as `plan.md` in the directory created by `pm.py new-plan`. Sections:

- Title, date, status: `draft`, `confirmed`, `handed-off`, or `done`.
- Goal, acceptance criteria, non-goals.
- Decisions, numbered D1.., each with the chosen option, why, and whether it was asked or "defaulted (industry standard)".
- Repositories and components table: name, local path, remote, role, fix-code mode, depends on.
- Cross-component contracts (request and response shapes, versioning, delivery order).
- Per-repository work briefs, one section per repository: scope, acceptance criteria, test seams, constraints, depends-on PRs.
- Risks, open questions.
- Instance status (filled in project manager mode).

If a repository has no local checkout, ask the user for its path or for permission to clone. Never clone implicitly.

## Single repository

Invoke the fix-code skill in this session with the request "Implement the approved plan at <absolute path>/plan.md" plus the repository's brief. fix-code treats the plan's decisions as settled requirements and its own precheck picks the mode unless the plan sets one. Set the plan status to `handed-off`, then to `done` with the PR URL.

## Project manager mode (several repositories or components)

One fix-code instance per repository, always `mode=advanced`. Components in the same repository share one instance and one PR.

Instances are separate top-level headless runs (`claude -p`), not subagents, because fix-code Advanced spawns its own tester, implementer, and reviewer subagents. Each run uses `--permission-mode auto`: routine edits, tests, the task-branch push and the PR are approved by the auto-mode classifier; anything that would need a prompt is denied, and the run reports it as a blocker instead of hanging.

### Brief

Write each brief to `<plan-dir>/instances/<name>/brief.md` (`<name>` is a lowercase slug of the repository). The child has no access to this conversation, so the brief contains:

- the repository's work brief;
- the relevant decisions and contracts, copied in full;
- the absolute plan path and the URLs of dependency PRs;
- the statement that no human can answer questions: decide within the plan, record assumptions in the PR, open a draft when blocked;
- the line that the PR description must reference the plan's title.

### Launch

Start each ready instance with a background Bash call (`run_in_background`):

```
python3 <skill>/scripts/pm.py run --plan-dir <dir> --name <name> --repo <local checkout> --brief <dir>/instances/<name>/brief.md
```

Optional: `--model`, `--timeout-min` (default 240), `--claude-bin`, `--permission-mode` (default `auto`). Independent instances start at once in parallel. An instance that depends on another repository's change starts when that dependency's PR exists, with the PR URL added to its brief. Never start two instances for the same repository.

`pm.py run` writes `<dir>/instances/<name>/status.json` before launching: `name`, `repo`, `state` (`running`), `session_id`, `runner_pid`, `started_at`, `command`. Right after the child starts it adds `child_pid` (the child's process group id). When the child ends it adds `exit_code` (null on timeout, stop, or when the child could not start; see `stderr.log`), `finished_at`, `pr_urls` (pull request URLs found in the result), and `result` (text, at most 4000 characters), and sets `state` to `done`, `failed`, `timed_out`, or `stopped`. `stopped` means the runner received SIGTERM, SIGINT, or SIGHUP and killed its child's process group. Stopping a background `pm.py run` (for example with the runtime's task stop) therefore stops its child too, but SIGKILL cannot be handled and leaves the child running. A new run for the same `--name` is refused only while `runner_pid` is alive.

`pm.py status` additionally shows two states that are never written to `status.json`: `stale` (the file says `running` but the runner is dead or missing; the file is unchanged) and `invalid` (unreadable or not a JSON object; listed under the instance directory name with an empty repo and no PR URLs). For a `stale` instance, check whether its child is still alive with `kill -0 <child_pid>` and is still this instance (`ps -o command= -p <child_pid>` contains the instance's `session_id`; otherwise the pid was reused, so leave it alone). If it is, tell the user, then stop its process group with `kill -TERM -<child_pid>` before rerunning. A stale instance can then be rerun.

`pm.py run` prints the final status as one JSON line; exit code 0 means `done`, 1 otherwise, 2 means invalid arguments (nothing started). Child output goes to `output.json` and `stderr.log` in the instance directory.

Check progress with `python3 <skill>/scripts/pm.py status --plan-dir <dir> [--json]`: one tab-separated line per instance (`name`, `state`, `repo`, PR URLs or `-`).

### Report as instances finish

Wait only through completion notifications: no `ScheduleWakeup`, `sleep`, or polling loops.

When a background run's notification arrives, read its status with `pm.py status` and report to the user immediately: instance name, state, PR URL(s) (viewable now while others still run), a one-line summary from `result`, and which instances are still running. Then start any instance that was waiting for it.

On `failed` or `timed_out`, report the cause from `result` and `stderr.log` and how to inspect it (`claude --resume <session_id>` in that repository). Ask whether to retry, continue the others, or stop. Never retry silently more than once. To retry a failed, timed_out, or stopped instance, run `pm.py run` again with the same `--name`; its status files are replaced.

### Final report

When all instances are finished, report:

- a table per instance: repository, state, mode, PR URL, draft or ready, verification summary from its report;
- the cross-repository merge order derived from the dependencies (never merge anything yourself);
- open questions and the plan path.

Update the plan's status and instance table.

### Without `claude`

On Codex or another runtime without `claude`, use that runtime's own documented headless mode if it has one. Otherwise hand off one repository at a time in this session and say so.
