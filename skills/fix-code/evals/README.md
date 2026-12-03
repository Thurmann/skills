# fix-code evals

Runs the fix-code skill headless (`claude -p`) on small realistic tasks in a disposable
sandbox, then grades the result objectively from Git and test runs. Use it to compare skill
changes against a baseline without skills, and across models.

**Cost and permissions.** Every run calls the real `claude` CLI with
`--permission-mode bypassPermissions` and spends model budget (capped per run by
`--budget-usd`, default 5). It refuses to start without `--confirm-bypass`. Know what that means:

- The agent runs with bypassed permissions in your real `$HOME`, with your settings,
  CLAUDE.md, hooks and memory loaded. Only the repository it works in is a sandbox.
- The skill creates its task worktrees under `~/workspace/worktrees/fixeval-*`, outside the
  sandbox. `--worktrees-root` only tells the cleanup where to look; it does not move them.
- Your installed `fix-code` skill stays visible beside `fixeval:fix-code`, so the agent may use
  either. Keep that in mind when you compare results.
- Unconfirmed: whether the plugin loader follows the symlinked skill directory. If the skill
  variant does not seem to load, pass `--copy-skill` to copy the skill into the plugin.

The unit tests (`test_*.py`) are offline and make no model calls.

## Run

```
python3 skills/fix-code/evals/run.py --confirm-bypass                       # all scenarios, skill
python3 skills/fix-code/evals/run.py --confirm-bypass --scenario simple-bug --runs 3
python3 skills/fix-code/evals/run.py --confirm-bypass --variant baseline --model sonnet
python3 skills/fix-code/evals/run.py --confirm-bypass --model opus --implementer-model haiku
```

Other options: `--timeout-min`, `--keep` (keep the sandbox to inspect it), `--results PATH`,
`--skill-dir` (skill under test; default is the skill folder containing this one),
`--copy-skill`. A run that fails (missing binary, grading error) is recorded with an `error`
field and the batch continues; the exit status is 1 if any run errored.
Each run appends one JSON line to `results/<timestamp>.jsonl` (git-ignored) and a summary table
is printed. Grade a kept sandbox again with `python3 skills/fix-code/evals/grade.py DIR`.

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

## Add a scenario

1. Add a fixture under `fixtures/<name>/` (a small project with passing unittest tests), or use
   `"fixture": null` for an empty directory.
2. Optionally add hidden acceptance tests as `hidden/<id>/test_hidden_*.py`. They must fail on
   the unfixed fixture and pass on a correct fix; `test_grade.py` checks the first part.
3. Add an entry to `scenarios.json`: `id`, `prompt`, `fixture`, `test_command`, `test_globs`,
   `checks`, and optionally `setup` (`{"modify": path, "append": text}` or
   `{"create": path, "text": text}`), `mode`, `hidden` (`dir`, `dest`, `command`) and `protected`. For scenarios where a compliant
   agent also fixes an unrelated defect on a separate branch, set `allow_extra_branches` and
   `task_branch_contains` (a path that identifies the task branch), and list the unrelated
   file under `protected` so fixing it on the task branch fails.
4. Add a reference solution to `support.py` and a good-outcome test in `test_grade.py`.
