# Change-type guidance

This guidance applies within the selected [execution mode](modes.md). Where it mentions design or review, the mode decides who does it: the single agent in Simple, the coordinator in Medium, and the architect and reviewer in Advanced.

## Bug

Capture expected/actual behavior and a runnable reproduction. Explore relevant code cheaply; confirm the causal mechanism and smallest sound fix before editing. Add a failing regression first when there is a practical test path. Check failure before the fix and success afterward on the same surface; preserve commands and meaningful evidence. UI bugs need the actual flow or a truthful statement that UI proof was unavailable. Do not replace missing runtime evidence with confident prose.

## Feature

Turn the request into observable acceptance criteria, then into tests that fail before the change (see the test-first gate in SKILL.md). Settle the data model, interfaces, state changes, and integration with existing patterns. Prefer the repository's established stack. Have cheap workers implement small vertical units with behavioral checks, preserving unrelated behavior. Use the actual UI/CLI/API for the changed flow and check the integration boundaries. Do not add unrelated infrastructure or create a new repo when the user asked for a feature in an existing one.

## New repository / whole project

Inspect the requested destination before creation. Settle the goal, core user flow, smallest coherent architecture, dependency choices, and verification path. Resolve genuine product questions early while continuing scaffold-independent work. For a completely new empty repository, use the Git reference to initialize an empty `main` baseline, make it the local and hosted default, and perform implementation on a fresh task branch with a PR targeting `main`. These initialization and branch-delivery actions need no separate permission.

Build a working end-to-end slice first, then expand through verified milestones. The final branch must contain runnable setup, dependencies/lockfiles appropriate to the stack, configuration examples without secrets, and enough launch/test documentation to reproduce the result. Use a persistent decision/task record for long work rather than relying on a huge coordinator transcript. Keep that record in the Advanced progress directory (`.fix-code-progress/plan.md`, ignored by Git; see the Git reference); when it is useful to the deliverable, add the relevant content to a project file and commit that file.

Whole-project work is not permission to buy services, deploy, expose secrets, or change production data. Prefer local/test services until the task authorizes more. Validate installation, app launch, primary flows, and relevant failure paths. The deliverable is the requested project plus a PR, not just a scaffold or plan. Large projects can use sequential PRs on fresh branches when milestones are independently reviewable and the user wants incremental delivery; preserve base/dependency relationships explicitly and never merge them automatically.

## Review and finish

Match the targeted verification to risk, not line count. A one-line permission change deserves care; an obvious text edit may need only one targeted check beyond the full test suite, which runs for every change. When the mode requires a reviewer, it inspects the diff/artifacts, not only author summaries. Fix real findings on the same task branch with new commits and rerun affected checks. If a check cannot run, show that limitation and choose draft delivery rather than inventing success.
