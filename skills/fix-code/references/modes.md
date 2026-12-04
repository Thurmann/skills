# Precheck and execution modes

Every task runs in exactly one mode: **Simple**, **Medium**, or **Advanced**. The mode decides how many agents run, which tester and reviewer passes run, which model coordinates, and whether the task starts in place or in a worktree. The Git rules, verification honesty, PR delivery, and the full test suite, test-first, and code quality gates are identical in every mode.

## Precheck

Run the precheck before framing or design work. Classify inline (a few sentences, no separate agent) when: the human named a mode; the request is plainly trivial (a single obvious edit such as text, a color, a constant, a config line, or an ignore rule); or the caller already runs on the cheapest efficient model. Otherwise delegate to the cheapest efficient model at low effort.

1. If the human prompt names a mode (`mode=simple|medium|advanced` or equivalent plain language), use it, classify inline, and skip further classification. Still record a scope prediction.
2. Otherwise delegate one short classification, giving it only the request text, the repository name, a top-level file listing, and the primary language/stack (no transcript, no in-depth source reading).
3. Ask for this compact answer:

```text
mode: simple | medium | advanced
reason: <one sentence>
predicted_files: <number of source/logic files; exclude tests, docs, config examples, lockfiles, generated files, and mirrored or vendored copies>
predicted_areas: <modules/components expected to change>
risk_flags: <none | security | auth | data/migration | concurrency>
notes: <optional: public API, build/deploy, or other context>
confidence: high | medium | low
```

4. Classify with these signals:
   - **Simple:** small, localized edits in 1-4 logic files of an existing repository, no new interfaces or dependencies, no risk flags. A new repository or project is never Simple. Examples: change a web element's color, fix a simple logic error, add a small self-contained feature or option, or a one-line change repeated in a few files.
   - **Medium:** the default for everything that is neither Simple nor Advanced, e.g. about 5-15 logic files, a feature within the existing architecture even across several modules, multi-file refactoring, difficult logic, one risk flag, or a tiny new repository or project (3 or fewer predicted logic files, no risk flags, and no persistent data model such as a database schema).
   - **Advanced:** ONLY a new repository or project beyond that tiny scope, a whole-repository refactor, a new architecture or data model, or two or more distinct risk flags (security, auth, data/migration, concurrency). Size or "cross-cutting" alone is not Advanced.
5. Give an honest best guess and confidence; do not pick a higher mode to be safe. The caller (not the classifier) applies exactly one uncertainty adjustment: low confidence together with a risk flag moves up one mode. Any risk flag rules out Simple.
6. Report the mode, reason, and prediction in one line before further work. The prediction is the baseline for later escalation checks.

The precheck is a routing decision, not a design; do not spend strong-model tokens on it. If model selection is unavailable, the caller classifies with the same rules and says so. The report records the precheck result next to the actual changed logic-file count.

## Simple

Optimized for speed and the lowest token usage.

- Workspace: new branch in the existing checkout (in place), via `start --in-place`. No worktree, except for changes to the fix-code skill itself, which always use a worktree (see the self-change rule in SKILL.md).
- One agent does the whole task in one pass: frame, isolate, edit, verify, commit, `finish` (push and restore), and open the PR. Use the cheapest efficient model that can use the required coding and Git tools. If the caller already is that model, it does the work itself. Otherwise delegate the whole task to one implementer with a self-contained brief, except for a tiny change (a few lines in one or two files whose location is already known), which the caller does itself because a fresh agent's startup costs more than it saves. Report which applied.
- No coordinator plan beyond a few lines, no tester, no reviewer. No multi-agent fan-out, persistent plan record, or progress files.
- Test first, kept minimal: where a practical test path exists, add the smallest test for the change and see it fail before the edit (see the test-first gate in SKILL.md).
- Keep context small: read only the files needed, and skip broad exploration.
- Verify with the narrowest check that proves the behavior (the targeted test, a build, or one CLI/UI check), and also run the complete test suite after the change (see the full test suite gate in SKILL.md, including the CI-environment run). Small context never means skipping the full suite.
- **Escalate** to Medium (or Advanced if it qualifies) and report why if any of these appear: the change needs more than about 6 logic files (4 + 50%), a new interface or dependency, a risk flag, a failing fix that is not obvious after one repair, or an unclear root cause. Keep the existing branch and commits; continue under the new mode's rules. If the task is still in place, relocate it to a worktree first, for Medium as well as Advanced (see Mode changes).

## Medium

Optimized for balancing cost and correctness.

- Workspace: start in place (except for changes to the fix-code skill itself: worktree from the start, see the self-change rule in SKILL.md; a new repository works in the worktree `bootstrap` creates). The coordinator watches for the reviewer rule's "bigger than predicted" triggers while working, and as soon as one fires it commits and `relocate`s to a worktree, then continues (and runs the reviewer).
- The coordinator writes a short plan itself: acceptance criteria, units of work, the test seams for each unit (see the test-first gate in SKILL.md), checks, and the conventions brief from [code quality](code-quality.md). The coordinator runs on the architect-class model (see SKILL.md) and diagnoses itself after two failed repairs with the same unresolved cause.
- Delegate each bounded subtask to cheap implementer subagents with exact files, worktree, branch, finish condition, and a runnable acceptance check. Run subtasks one at a time by default. Units that own disjoint files may run in parallel on unit branches; integrate each with `integrate-unit` and rerun its checks. The worktree and agent reuse rules of the lifecycle in Advanced item 4 apply to Medium units too (Medium keeps no progress files). As in Simple, the coordinator makes a small edit whose location is already known itself and says so in the report.
- Each implementer writes its unit's tests first and records that they fail for the expected reason before writing the code (see the test-first gate in SKILL.md). There is no separate tester.
- Verify each unit before starting the next, then run the changed flow end to end and the complete test suite.
- **Reviewer rule:** before committing the final change, compare the actual diff with the precheck prediction. Run a fresh reviewer on the diff and evidence if any of these are true:
  - the changed logic-file count (same definition as the prediction) exceeds the prediction by more than half, or by 3 or more files;
  - the diff touches modules/components that were not in `predicted_areas`;
  - a risk flag appeared that the precheck did not list;
  - the coordinator needed a diagnosis after two failed repairs with the same unresolved cause.
  Otherwise, skip the reviewer and state that the change stayed within the prediction.
  When it runs, the reviewer also checks that tests stay at the plan's named seams, are not coupled to implementation details, and use independent expected values.
- Escalate to Advanced if the work grows into cross-cutting architecture, a new data model, or whole-repository refactoring.

## Advanced

These rules are non-negotiable; only an explicit human instruction may relax one, and the report must say so.

- Workspace: always a separate worktree from the start.

1. **Progress directory first.** Right after isolating, create `.fix-code-progress/` at the worktree root with a `.gitignore` containing the single line `*`. That keeps it out of `git status`, commits, and the PR without touching the repository's own `.gitignore`. It holds the plan and every agent's progress, so a task can be resumed from the worktree alone.
2. **The coordinator plans first.** Before any implementation edit, the coordinator (on the architect-class model) produces the plan: architecture or design decisions, interfaces, risks, staged units with observable acceptance criteria, the named test seams for each unit (see the test-first gate in SKILL.md), and the verification path. Store it as `.fix-code-progress/plan.md`, and record later decisions and specification clarifications there too.
3. **Conventions brief.** As part of the plan, the coordinator writes the conventions brief described in [code quality](code-quality.md) into `plan.md`. Every tester and implementer brief carries it.
4. **Progress tracking.** Keep one Markdown file per agent and unit in the progress directory, such as `tester-<unit>.md` and `implementer-<unit>.md` (progress stays per unit, even when a worktree is reused), plus `index.md` listing every unit with its owner role, the worktree it runs in, and status (`pending`, `in progress`, `blocked`, `done`). Unit briefs give the absolute path of the task worktree's progress directory. Each tester and implementer updates its own file after every meaningful step and before returning: unit and assigned files, status, steps done, commits made, checks run with results, the next step, and open questions. The coordinator updates `index.md` when it assigns, accepts, or blocks a unit.

   **Unit and agent lifecycle.** A unit's worktree and agent persist for the unit's lifetime. After `integrate-unit` without `--cleanup`, the unit branch equals the task head and can keep working; run `rebase-unit` to pick up newly integrated work first. A worktree whose unit is done may take the next queued unit of the same role whose allowed files do not overlap any active unit. A reused worktree keeps its original guard unit slug and branch: keep passing that `--unit` slug, and `index.md` maps each logical unit to it. Assign a tester unit B before B's implementation is integrated, since `rebase-unit` and `spawn-unit` would otherwise show it the implementation; if that is no longer possible, the tester must not read B's product files. Testers never take implementer units and vice versa, and an implementer worktree never contains the tests of the unit it implements before they are integrated. Parallelism is unchanged: run as many lanes as there are disjoint parallel units. Resume the same agent for later rounds where the runtime supports it (for example SendMessage in Claude Code). When it cannot be resumed, or its context has grown long, start a fresh agent of the same role in the same worktree, briefed with its progress file. Use `integrate-unit --cleanup` only when a worktree has no further work, and before the PR at the latest.
5. **Testers write failing tests first.** Before any implementation is integrated, Tester subagents, each on its own unit branch (`spawn-unit`, for example `tester-<unit>`) created from the task branch, write tests for each unit from the plan's acceptance criteria, interfaces, and named seams, never from an implementation. Each tester runs its tests against the unchanged code, records that every new test fails for the expected reason (see the test-first gate in SKILL.md), and rewrites any test that passes or fails for an unrelated reason before handoff. The tester commits the failing tests on its unit branch and records the test paths in its progress file. Testers do not edit product code. If the specification is ambiguous, the tester reports the question to the coordinator rather than guessing; the coordinator resolves it and updates the plan.
6. **Cheap subagents implement, without reading the tests.** Bounded units go to cheap implementer subagents, each on its own unit branch and worktree created from the task branch. Implementers can start alongside the testers when their units own disjoint files; dependent units wait until the units they need are integrated. The coordinator does not write implementation or tests. An implementer's brief contains the plan, the unit's acceptance criteria, the conventions brief, and the allowed files, but not the tester's test files or progress files, and it must not open, run, or edit them or the tester worktrees. Tester units are not integrated until the implementation passes their tests. Implementers may add their own unit tests in separate files and run their own targeted checks; the coordinator owns full-suite runs. The coordinator integrates each finished implementer unit (`integrate-unit`), runs `rebase-unit` on the matching tester unit, and runs the tester's tests and the full suite in the tester worktree. It reports a failure to the implementer as the failing test's name, the acceptance criterion it covers, and the observed versus expected behavior, without the test source. When a failure reveals a gap or contradiction in the specification rather than a code bug, the coordinator clarifies the plan first; then the tester fixes the test or the implementer fixes the code. Repair rounds continue in the same implementer worktree with the same agent (see the lifecycle above). Neither role edits the other's files, and nobody weakens a test to make it pass. Once the tester's tests pass, the coordinator integrates the tester unit and runs the full suite on the task branch.
7. **Resuming.** A large or interrupted task resumes from `plan.md` and the progress files in `.fix-code-progress/`. The coordinator first checks each file's claims against `git log` and the worktree (Git is the truth; a progress file is a claim). It also runs `check` on every unit state listed under `units` in the task state. A unit is done only when `index.md` says done and Git confirms it: the unit's commits are on the task branch and its branch has no unintegrated commits. Being integrated once does not mean done, because reused units integrate repeatedly. Then it restarts each unfinished unit from its recorded next step in that unit's existing worktree, with a fresh agent of the same role and a brief that includes that unit's progress file.
8. **Fallback.** If the runtime or caller cannot run a separate tester agent (for example, a bridge with fixed phases) or cannot create unit worktrees, the work runs sequentially on the task branch: the implementing agent writes, runs, and commits the failing tests as a separate first step before any product code, and the report states that tester/implementer separation was not enforced. When the caller supplies the plan (for example, a bridge's architect phase, which is the coordinator's planning step; a bridge runs its coordinating phases on the coordinator model), the implementing agent saves it as `plan.md` in the progress directory before editing.
9. **Independent review is mandatory.** A fresh reviewer subagent with an architect-class model inspects the full diff against the base, the plan, and the verification evidence: the baseline and final full-suite results, the tests' fail-before/pass-after evidence, adherence to the conventions brief and code quality standards, and that tests stay at the plan's named seams, are not coupled to implementation details, and use independent expected values. It must not be the coordinator or an agent that wrote the tests or the code. Fix actionable findings on the task branch with new commits, rerun affected checks, and have the reviewer confirm the fixes. Do not open a non-draft PR before the review passes. If the review cannot run, open a draft PR and state the blocker.
10. Use [change-type guidance](change-types.md) for new-repository and large-feature specifics, including end-to-end slices and milestone delivery.

## Mode changes

- Escalation to a higher mode is always allowed. Announce it with the trigger and continue on the same branch; work already done must satisfy the new mode's review rules. If the task is still in place, commit and `relocate` to a worktree first, for Medium as well as Advanced (an escalation trigger counts as "bigger than predicted" under the Medium workspace rule). On escalation to Advanced, create the progress directory and put the plan, extended by the coordinator, in its `plan.md` before further edits.
- Never downgrade automatically. Only an explicit human instruction can lower the mode.
- The final report names the final mode in a `Mode: <mode>` line (see the report step in SKILL.md) and states the precheck result, any escalation and its trigger, and whether a reviewer ran and why.
