# Change-type guidance

This guidance applies within the selected [execution mode](modes.md). Where it mentions design or review, the mode decides who does it: the single agent in Simple, the coordinator in Medium and Advanced (on the architect-class model), and the reviewer where the mode runs one.

## Bug

Capture expected/actual behavior and a runnable reproduction. Confirm the causal mechanism and smallest sound fix before editing. Start with the regression test required by the test-first gate in SKILL.md, and keep the same command and surface for the failure before and the success after the fix; preserve meaningful evidence. UI bugs need the actual flow or a truthful statement that UI proof was unavailable. Do not replace missing runtime evidence with confident prose.

## Feature

Turn the request into observable acceptance criteria, then into tests that fail before the change (see the test-first gate in SKILL.md). Settle the data model, interfaces, state changes, and integration with existing patterns. Prefer the repository's established stack. Have cheap workers implement small vertical units with behavioral checks, preserving unrelated behavior. Use the actual UI/CLI/API for the changed flow and check the integration boundaries. Do not add unrelated infrastructure or create a new repo when the user asked for a feature in an existing one.

## New repository / whole project

Inspect the requested destination before creation. Settle the goal, core user flow, smallest coherent architecture, dependency choices, and verification path. Resolve genuine product questions early. For a completely new empty repository, use the Git reference to initialize an empty `main` baseline, make it the local and hosted default, and implement on a fresh task branch with a PR targeting `main`; none of this needs separate permission.

Build a working end-to-end slice first, then expand through verified milestones. The final branch must contain runnable setup, dependencies/lockfiles appropriate to the stack, configuration examples without secrets, and enough launch/test documentation to reproduce the result. In Advanced, keep the long-work decision/task record in the progress directory (`.fix-code-progress/plan.md`, ignored by Git; a tiny Medium new repository needs only the coordinator's short plan); when it is useful to the deliverable, add the relevant content to a project file and commit that file.

Whole-project work is not permission to buy services, deploy, expose secrets, or change production data. Prefer local/test services until the task authorizes more. Validate installation, app launch, primary flows, and relevant failure paths. The deliverable is the requested project plus a PR, not just a scaffold or plan. Large projects can use sequential PRs on fresh branches when milestones are independently reviewable and the user wants incremental delivery; preserve base/dependency relationships explicitly and never merge them automatically.

## Review and finish

Match the targeted verification to risk, not line count. A one-line permission change deserves care; an obvious text edit may need only one targeted check beyond the full test suite. When the mode requires a reviewer, it inspects the diff/artifacts, not only author summaries. Fix real findings on the same task branch with new commits and rerun affected checks. If a check cannot run, show that limitation and choose draft delivery rather than inventing success.
