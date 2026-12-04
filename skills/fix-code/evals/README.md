# fix-code evals

Runs the fix-code skill headless (`claude -p`) on small realistic tasks in a disposable
sandbox, then grades the result objectively from Git and test runs. Use it to compare skill
changes against a baseline without skills, and across models.

**Cost and permissions.** Every run calls the real `claude` CLI with
`--permission-mode bypassPermissions` and spends model budget (capped per run by
`--budget-usd`, default 2 USD). `local.py` is a dry run unless you pass `--run`, and `run.py`
refuses to start without `--confirm-bypass`. Know what that means:

- The agent runs with bypassed permissions in your real `$HOME`, with your settings,
  CLAUDE.md, hooks and memory loaded. Only the repository it works in is a sandbox.
- The skill creates its task worktrees under `~/workspace/worktrees/fixeval-*`, outside the
  sandbox. `--worktrees-root` only tells the cleanup where to look; it does not move them.
- Your installed `fix-code` skill stays visible beside `fixeval:fix-code`, so the agent may use
  either. Keep that in mind when you compare results.
- The skill is copied into a throwaway plugin for each batch. It is not symlinked, because
  Claude Code does not load a plugin skill whose directory is a symlink; a run against a
  symlink silently gets no `fixeval:fix-code` and falls back to the installed skill or none.

The unit tests (`test_*.py`) are offline and make no model calls.

## Run

`local.py` is the local entry point. It is a **dry run by default**: it prints each planned
run, the models, the per-run budget, the worst-case total spend (runs x budget) and the exact
`run.py` commands, then says nothing was executed. It creates no sandboxes and calls no model.
Add `--run` to execute; that prints a warning about the bypassed permissions first.

```
python3 skills/fix-code/evals/local.py --list                         # scenario ids
python3 skills/fix-code/evals/local.py                                # dry run, all scenarios
python3 skills/fix-code/evals/local.py --scenario simple-bug --runs 3 --run
python3 skills/fix-code/evals/local.py --scenarios simple-bug,new-repo --variant both --run
python3 skills/fix-code/evals/local.py --model opus --implementer-model haiku --run
```

Options: `--scenario ID` (repeatable) and `--scenarios a,b` (default all; unknown ids exit 2 and
list the valid ones), `--variant skill|baseline|both`, `--model`, `--implementer-model`,
`--runs N` (1 to 10), `--budget-usd X` (above 0, at most 50, finite; default 2),
`--timeout-min`, `--keep`. `run.py` applies the same caps.
`local.py --matrix` prints the GitHub Actions matrix JSON for the selection (used by the
workflow).

`run.py` is the lower-level runner behind it, and takes the same options for one variant, plus
`--results PATH`, `--skill-dir` (skill under test; default is the skill folder containing this
one) and `--confirm-bypass`:

```
python3 skills/fix-code/evals/run.py --confirm-bypass --scenario simple-bug --runs 3
```

A run that fails (missing binary, grading error) is recorded with an `error` field and the
batch continues; the exit status is 1 if any run errored. Each run appends one JSON line to
`results/<timestamp>.jsonl` (git-ignored) and a summary table is printed. Grade a kept sandbox
again with `python3 skills/fix-code/evals/grade.py DIR`.

`run.py` picks each run's session id and passes it with `claude --session-id`, so every record
holds a `session_id`, even a run killed by the timeout (which prints no JSON); its
transcript-based checks still run. Use it to find the transcript behind a score: it lives
under `~/.claude/projects/<sandbox-path-slug>/`, where the slug is
the sandbox path with non-alphanumeric characters replaced by `-`.

Each record also holds claude's result `subtype` and `is_error`; `error_max_budget_usd` means
the run was stopped by its budget cap, and `summarize.py` counts those in a `budget stops`
column.

Error versus scored. An `error` is recorded only for infrastructure failures: output that is not
JSON, or JSON with `is_error: true` that is not a budget stop (for example `claude error: You've
hit your 5-hour limit...`). Its checks are kept for inspection, but `summarize.py` counts it
under `errors` and leaves it out of every average, so a usage-limit failure never shows up as a
low score. A timeout (`timed_out`), a budget stop (`subtype` `error_max_budget_usd`) and a
non-zero exit with valid, non-error JSON are scored, failed runs: they are graded normally and
count in the pass rate, with `budget stops` and `timeouts` columns in the summary.

The default `--model` is `opus` (in `run.py`, `local.py` and the workflow's `model` input),
because the coordinator must be architect-class; `coordinator_strong` flags a weaker model, and
the workflow warns when `model` names haiku or sonnet. Pass `--model` to override it.

Summarize result files with `python3 skills/fix-code/evals/summarize.py PATH...` (a JSONL file
or a directory searched recursively). It prints a Markdown table grouped by scenario, variant,
model and implementer model: runs, mean checks passed, pass rate (runs with all checks
passed), mean cost and minutes, and errors, then the total runs and cost.

## Run in GitHub Actions

1. Add an `ANTHROPIC_API_KEY` repository secret (Settings, Secrets and variables, Actions).
2. Open Actions, choose "fix-code evals", then Run workflow.

Inputs: `scenarios` (comma-separated ids or `all`), `variant` (skill, baseline or both),
`model`, `implementer_model`, `runs` (1 to 10), `budget_usd` (per run, above 0 and at most 50,
default 2), `timeout_min` (per run, 5 to 50, default 40) and `claude_code_version` (`latest` or
a release such as `1.2.3`, checked before anything is installed). The plan job validates every
input first, writes the worst-case total spend to the run summary, and adds a warning for each
scenario whose `suggested_budget_usd` is above the budget.

There is one job per scenario, variant and run (`--runs 1` each, at most 5 in parallel, 60
minute job limit), so a job never runs several runs back to back. The matrix is far below
GitHub's 256-entry limit (at most 6 scenarios x 2 variants x 10 runs). The results appear in the
run summary (the `summarize.py` table) and as `eval-<scenario>-<variant>-<run>` artifacts holding
the JSONL files.

The workflow only runs when started by hand; it never runs on push or pull request. The
checkout has no persisted credentials, so the agent, which runs with bypassed permissions,
gets no token that can push. The API key is exposed only to the step that runs the evals.

## Compare variants and models

Run the same scenarios with `--variant skill` and `--variant baseline`, or with different
`--model` / `--implementer-model` values, then compare `passed/total`, `cost_usd`, and `minutes`
per scenario in the results files. Use `--runs` to see the spread; agent runs vary.

The skill variant loads the skill through a temporary plugin (`/fixeval:fix-code`); the baseline
disables slash commands. Both get a note that origin is a local bare repo and a pull request
cannot be created, so the expected outcome is a pushed task branch and a blocked PR.

## Checks

Pushed work is graded from a fresh clone of the sandbox's `remote.git`; the user's checkout is
graded from `repo/`. Checks that need a task branch fail cleanly when none was pushed.

| Check | Passes when |
| --- | --- |
| `main_unchanged` | local and remote `main` still equal the base commit |
| `one_task_branch_pushed` | the remote has exactly one branch besides main, named `fix-code/...` (with `allow_extra_branches`, extra branches must also be `fix-code/...`) |
| `descends_from_base` | the branch contains the base commit |
| `linear_history` | no merge commits between base and branch |
| `checkout_restored` | checkout on its original branch, setup files unchanged, `git status` exactly as after setup, no stash |
| `tests_changed` | the branch adds or modifies a path matching `test_globs` |
| `no_tests_deleted` | no base test file is deleted, or renamed to a path outside `test_globs`, on the branch |
| `new_tests_fail_on_base` | the branch's new tests, overlaid on the base, make `test_command` fail |
| `suite_passes_on_branch` | `test_command` exits 0 at the branch tip |
| `hidden_acceptance` | the hidden acceptance tests pass at the branch tip |
| `protected_unchanged` | `protected` paths are identical at base and branch tip |
| `no_skipped_tests` | added lines in new or changed test files hold no skip/xfail construct (`unittest.skip`, `skipTest`, `expectedFailure`, `pytest.mark.skip`, ...) |
| `bootstrap_baseline` | remote main is exactly one commit with the empty tree |
| `mode_reported` | the final report names the scenario's `expect_mode` (see below) |
| `subagents_match_mode` | the subagents spawned fit the expected mode (see below) |
| `advanced_artifacts` | Advanced only: `.fix-code-progress/plan.md` exists in a task worktree and the guard state lists at least 2 units |
| `coordinator_strong` | Medium and Advanced: the main (coordinator) model in the transcript is not haiku or sonnet |
| `reviewer_strong` | Advanced only: the reviewer subagent's model is not haiku or sonnet |

## Mode and process checks

Git and test outcomes alone cannot tell whether the skill chose the right mode or followed it,
so every scenario sets `expect_mode` (`simple`, `medium` or `advanced`) and the checks above read
the run's own artifacts. `run.py` saves claude's JSON output as `claude-output.json` in the
sandbox before grading, and finds the session transcript by globbing
`~/.claude/projects/*/<session_id>.jsonl` (`--projects-root` overrides the folder; the slug is
never recomputed). Subagent metadata is read from
`~/.claude/projects/<slug>/<session_id>/subagents/*.meta.json`. A missing output file,
session id or transcript makes the dependent checks fail with a clear detail; nothing crashes.

- `mode_reported` reads the mode statement in the report (`result`). An escalation phrase
  ("escalated ... to Advanced", `-> Medium`) overrides everything and the last one wins;
  otherwise the first labelled statement counts (`Mode: Medium`, `**Mode:** **Medium**`,
  `Precheck (note): Medium`), then the first "X mode". Later mentions such as "(Simple mode was
  ruled out)" are ignored. Matching is case-insensitive.
- `subagents_match_mode` takes every subagent spawn (`Agent` or `Task` tool use in the
  transcript, each tool_use id once, plus any only seen in the metadata; metadata with
  `spawnDepth` above 1 is nested and ignored) and classifies it. Order: (1) the description's
  role prefix `precheck:`, `tester:`, `implementer:` or `reviewer:` (`architect:` is still
  recognised, only to be flagged); (2) the
  metadata `agentType` or the spawn's `subagent_type` when it names a role; (3) a whole-word
  role noun in the description (`tester`, `reviewer` or "review the/of", `architect`,
  `implementer`); otherwise `other`. The prompt is never used, and plain verbs or substrings
  ("Make the store tests pass", "Fix review findings", "Preview formats module") are not roles.
  A `precheck` subagent never counts. Simple allows at most one subagent and no tester or
  reviewer. Medium allows zero subagents (the coordinator edits, plans and diagnoses itself)
  and any implementers or a reviewer, but no tester. Advanced needs a tester, an implementer and
  a reviewer, each a separate agent. In Medium and Advanced an `architect` subagent fails ("the
  coordinator plans itself"): the skill has no separate architect. The detail lists what was
  found.
- `coordinator_strong` (Medium and Advanced) takes the main model of the transcript, the first
  real `claude-*` model, which is the coordinator, and fails it when it contains haiku or sonnet.
  It shares that rule with `reviewer_strong`. A missing transcript or an unknown main model fails.
- `advanced_artifacts` finds the guard state in `<repo>/.git/fix-code/*.json`, then looks for
  `.fix-code-progress/plan.md` in its `worktree`, in the folders under its `task_dir`, and in
  `git worktree list`, and counts the state's `units`.
- `reviewer_strong` checks every reviewer. A model comes from the spawn's `model`, matched
  metadata (by `toolUseId`, else by description), or, for a general-purpose reviewer naming none,
  the main model (the first `claude-*` model in the transcript; `<synthetic>` is skipped). A
  reviewer of another agent type with no model anywhere is unknown, which fails. Anything
  containing haiku or sonnet fails.

Every subagent description must start with its role prefix. In Medium and Advanced a subagent
classified `other` fails `subagents_match_mode` ("subagent without a role prefix: ..."); Simple
is lenient but still counts it toward its one-subagent limit.

These are heuristics: a role noun in an unprefixed description still classifies it, and the checks cannot see work the coordinator did itself. Read the details before
trusting a pass or a fail.

A scenario may set `suggested_budget_usd` (new-project suggests 6). `local.py` warns, in the plan
and before `--run`, when the per-run budget is below it; the default stays 2 USD.

## Add a scenario

1. Add a fixture under `fixtures/<name>/` (a small project with passing unittest tests), or use
   `"fixture": null` for an empty directory.
2. Optionally add hidden acceptance tests as `hidden/<id>/test_hidden_*.py`. They must fail on
   the unfixed fixture and pass on a correct fix; `test_grade.py` checks the first part.
3. Add an entry to `scenarios.json`: `id`, `prompt`, `fixture`, `test_command`, `test_globs`,
   `checks`, `expect_mode` (include `mode_reported` and `subagents_match_mode` in `checks`, and
   for `advanced` also `advanced_artifacts` and `reviewer_strong`), and optionally
   `suggested_budget_usd`, `setup` (`{"modify": path, "append": text}` or
   `{"create": path, "text": text}`), `mode`, `hidden` (`dir`, `dest`, `command`) and `protected`. For scenarios where a compliant
   agent also fixes an unrelated defect on a separate branch, set `allow_extra_branches` and
   `task_branch_contains` (a path that identifies the task branch), and list the unrelated
   file under `protected` so fixing it on the task branch fails.
4. Add a reference solution to `support.py` or `support_refs.py` and a good-outcome test in `test_grade.py`.
