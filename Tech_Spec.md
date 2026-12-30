# Technical specification

This repository is the source of truth for a personal set of portable agent skills (`fix-code`, `plan-code`, `quiz-gen`, `travel-vlog`), the Slack bridges that run the fix-code skill from Slack, and the helper scripts that install and maintain them. This file is the technical specification of the whole repository: its architecture, data flow, external interfaces, one chapter per feature, and the cross-cutting topics (scripts, build and CI, security). The READMEs stay the entry point for setup and usage and link here for technical detail.

## Overview

### Features

- [fix-code](#skill-fix-code): turns a request into a verified change on a fresh task branch and a pull request, in Simple, Medium or Advanced mode, guarded by the Git guard script; includes an opt-in eval harness.
- [plan-code](#skill-plan-code): interviews the user about design decisions, saves a plan, and hands it to fix-code, with one headless fix-code run per repository for multi-repository plans.
- [quiz-gen](#skill-quiz-gen): creates and improves quizzes in the PracticeCore JSON format for PracticeCLI and the browser.
- [travel-vlog](#skill-travel-vlog): guides production of chronological travel films from real footage in HyperFrames.
- [Slack bridge core](#slack-bridge-core): the shared engine that turns a Slack mention into a queued job, runs a provider CLI in an isolated worktree through the fix-code phases and publishes a pull request.
- Bridge variants: [personal](#slack-bridge-variant-personal) (local, `gh` login), [personal cloud](#slack-bridge-variant-personal-cloud) (unattended VM, token file) and [company](#slack-bridge-variant-company) (GitHub App tokens, Vertex AI or Foundry); each is a profile plus the Slack SDK.
- [Cloud deployment](#cloud-deployment): systemd unit, cloud-init, Azure provisioning and secret fetching for the cloud variants.
- [Scripts](#scripts): `install-skills.py` (link skills into the agent skill directories), `validate-skills.sh`, `clean-worktrees.sh`, `open-prs.sh`.
- [Build, test and CI](#build-test-and-ci): GitHub Actions workflows and how to run the suites locally.

### Repository layout

| Path | Contents |
| --- | --- |
| `skills/<name>/` | Self-contained skills: `SKILL.md`, optional `references/`, `scripts/`, `agents/openai.yaml` (Codex display metadata). Currently `fix-code` (with `scripts/git_guard.py` and the `evals/` harness), `plan-code` (with `scripts/pm.py` and the profile scan), `quiz-gen`, `travel-vlog`. |
| `bridge/slack-bridge-core/` | Shared bridge code in `src/` (no npm dependencies), `test/`, and `deploy/` (systemd, cloud-init, Azure, secret fetching). |
| `bridge/slack-fix-code-*-bridge/` | The three variants: `src/profile.js`, `src/cli.js`, `src/config.js`, config and `.env` examples, Slack app manifest, README. |
| `scripts/` | `install-skills.py`, `validate-skills.sh`, `clean-worktrees.sh`, `open-prs.sh` and their tests. |
| `.github/workflows/` | `ci.yml` (tests) and `evals.yml` (manual eval runs). |
| `README.md`, `CONTRIBUTING.md` | User entry point and contribution rules. |

### Architecture and main components

There is no application server. The skills are instructions that an agent (Codex or Claude Code) follows, plus small standard-library Python scripts. The only long-running program is the Slack bridge: a Node.js (`>=22.13.0`) process with no npm dependencies in the core. A variant package supplies a frozen profile and injects the Slack SDK classes into the core's `runCli`. Inside the core, `protocol.js` parses commands, `store.js` persists tasks, jobs and the reply outbox in SQLite, `bridge.js` runs the queue and the phases (precheck, architect, implementer, reviewer), `runner.js` and `providers/` spawn one provider CLI per phase, `git.js` and `repository-router.js` prepare worktrees and publish pull requests. The fix-code skill and its `git_guard.py` define and check the engineering rules inside each task worktree. See [Modules](#modules) and [Task flow and modes](#task-flow-and-modes).

### Data flow

```mermaid
flowchart TD
  U[Slack user] -->|"@mention"| SM["Slack Socket Mode"]
  SM --> CLI["variant cli.js (Slack SDK injected)"]
  CLI --> CORE
  subgraph CORE["slack-bridge-core"]
    PR["protocol.js: parse and authorize"] --> ST[("store.js: SQLite queue, tasks, outbox")]
    ST --> BR["bridge.js: phases precheck, architect, implementer, reviewer"]
    BR --> RUN["runner.js + providers/"]
  end
  RUN -->|"stdin prompt, JSONL out"| PCLI["provider CLI: claude, codex, gemini, opencode"]
  PCLI --> WT
  subgraph WT["task worktree"]
    FC["fix-code skill"]
    GG["git_guard.py checkpoints"]
  end
  BR -->|"git_guard.py start / check"| GG
  WT --> GH["gh / git (SSH or HTTPS)"]
  BR --> GH
  GH --> PRH["GitHub pull request"]
  PRH --> BR
  BR -->|"reply rows"| OB[("outbox")]
  OB -->|"chat.postMessage"| SL["Slack thread"]
  IS["scripts/install-skills.py"] -->|"symlink skills"| AD["~/.agents/skills, ~/.claude/skills"]
  AD -.->|"skills discovered by agents"| FC
  PL["plan-code: plan.md under ~/.config/plan-code"] -->|"approved plan, claude -p /fix-code"| FC
  QG["quiz-gen"] -->|"writes"| PJ["PracticeCore JSON"]
  PJ --> PCLIQ["PracticeCLI"]
  PJ --> BRW["browser quiz"]
```

A Slack mention reaches the variant over Socket Mode; the core persists the event, task, job and a queued reply in one SQLite transaction before acknowledging the envelope. One worker runs one job at a time: it prepares a worktree with the Git guard, runs the provider CLIs for the phases the mode needs, publishes the task branch and a pull request with `gh` and `git`, and queues replies that the outbox delivers back to the Slack thread. The skills side is independent of the bridge: `install-skills.py` links each skill folder into the agent skill directories, `plan-code` starts `claude -p "/fix-code ..."` per repository, and `quiz-gen` writes PracticeCore JSON that PracticeCLI and the browser consume.

### External interfaces

| Interface | Protocol and format | Used by |
| --- | --- | --- |
| Slack Socket Mode | WebSocket events (`app_mention`), acknowledged after intake is persisted; app-level token `xapp-` | Bridge variants (`@slack/socket-mode`) |
| Slack Web API | HTTPS: `chat.postMessage` (text plus blocks), `conversations.info`, `auth.test`; bot token `xoxb-` | Core outbox, repository routing, startup (`@slack/web-api`) |
| `gh` CLI and GitHub REST via `gh` | Subprocess; `gh api` JSON (`/user/repos`, `/installation/repositories`, `/repos/<owner>/<repo>`), `gh pr create/ready/list/comment`, `gh repo clone` | Core `git.js` and `repository-router.js`, `open-prs.sh`, plan-code, fix-code PR delivery |
| git | Subprocess over SSH or HTTPS remotes (GitHub.com only in the bridge); worktrees, fetch, push of the task branch | Core, `git_guard.py`, `clean-worktrees.sh` |
| Provider CLIs | One subprocess per phase: prompt on stdin, JSONL events on stdout (`claude`, `codex`, `gemini`, `opencode`); `claude -p` for plan-code instances | Core `runner.js`, `pm.py` |
| SQLite | `node:sqlite` file `bridge.sqlite` (WAL, mode 0600) with JSON records per table | Core `store.js` |
| Files under `~/.config` | `fix-code-bridge`, `fix-code-personal-cloud-bridge`, `fix-code-company-bridge` (`config.json`, `.env`), `plan-code` (profile and plans) | Variants, plan-code |
| Azure CLI | `az` subprocess: resource group, Key Vault, VM, role assignments, `az vm run-command`; secrets piped, never on argv | `azure-up.sh`, `provision.sh`, `fetch-secrets.sh` (AWS and GCP CLIs are alternative secret providers) |

The PracticeCore quiz format is owned by the PracticeCore repository: [practice file format](https://github.com/Thurmann/practicecore/blob/main/Tech_Spec.md#practice-file-format); quiz-gen keeps a self-contained reference copy ([practicecore-json.md](skills/quiz-gen/references/practicecore-json.md)).

## Skill: fix-code

### Purpose

`fix-code` turns a request to fix a bug, add a feature or build a new repository into a verified change on a fresh task branch and an opened pull request. A cheap precheck selects one of three modes (Simple, Medium, Advanced) that sets how many agents run, which model coordinates, and which tester and reviewer passes apply. Every mode shares the same Git rules, full-suite gate, test-first gate, code-quality standards and `Tech_Spec.md` rule. The skill is instructions plus one helper script, the Git guard; it installs no listener and sends no messages itself. [SKILL.md](skills/fix-code/SKILL.md) is the entry point and the references it links hold the detailed rules.

### Behavior and important logic

**Precheck and modes** ([modes.md](skills/fix-code/references/modes.md)). Every task starts with a precheck that returns `mode`, `reason`, predicted logic-file count and areas, risk flags and confidence. A human-named mode skips classification; trivial requests and cheap callers classify inline, otherwise one cheap low-effort subagent classifies. The caller applies one uncertainty adjustment (low confidence plus a risk flag moves up one mode) and any risk flag rules out Simple. The prediction is the baseline for later escalation checks.

| Mode | Fit | Agents | Workspace | Review |
| --- | --- | --- | --- | --- |
| Simple | small localized edit in about 1-4 logic files, no risk flag | one agent does everything | in place (`start --in-place`) | none |
| Medium | default; about 5-15 files, a feature within the architecture, or a tiny new repo | coordinator plus cheap implementer subagents, no tester | in place, `relocate` to a worktree once the change outgrows the prediction | reviewer only if the diff exceeds the precheck prediction |
| Advanced | new repo beyond tiny, whole-repository refactor, new architecture or data model, two or more risk flags | coordinator plus separate testers and implementers on unit branches, progress files | always a worktree | mandatory fresh architect-class reviewer |

Escalation to a higher mode is always allowed and keeps the branch. Downgrading needs an explicit human instruction. Advanced keeps an ignored `.fix-code-progress/` directory (its own `.gitignore` containing `*`) at the worktree root with `plan.md`, `index.md` and one progress file per agent and unit, so a task can resume from the worktree alone. The final report names the mode on its own line (`Mode: Simple|Medium|Advanced`).

**Git rules** ([SKILL.md](skills/fix-code/SKILL.md), [git-and-pr.md](skills/fix-code/references/git-and-pr.md)). Every independent change gets a new `fix-code/<slug>-<id>` branch before any edit. Nothing is edited, committed or pushed on `main`, the default branch or an existing base branch, and history is never rewritten: no amend, reset, force-push or implicit stash. The one rebase is the guard-run rebase of local unit branches onto the task branch. Writers never share a worktree: parallel writers get unit branches and worktrees (`spawn-unit`), and a finished unit is rebased onto the task branch and fast-forwarded in (`integrate-unit`), so history stays linear with no merge commits. Unit branches are never pushed. Changes to the fix-code skill itself always use a worktree, because the installed skill may link to that checkout. The skill never merges the PR or deploys. The guard detects violations at checkpoints; it is not a sandbox, so the command restrictions still apply (see [Git guard](#git-guard)).

**Gates** (every mode). The full-suite gate requires the complete suite (everything CI runs) as a baseline before the first product edit, again before the final commit and before pushing. A slow suite's baseline may reuse a complete, passing run from the same session and environment on a tree that differs from the base only by changes that cannot affect tests (release, changelog, documentation), and the PR says so; the before-push rerun is skipped when nothing that can affect tests changed since the last passing run. Every other test run (test-first fail and pass checks, iteration, unit verification, rechecks after review fixes) uses only the relevant tests, not the complete suite, but every task still ends with at least one complete run on its final code. In Simple mode that final run starts last, in the background, and the human may cancel it (the PR then says the full suite was cancelled and lists the relevant tests that passed), and repository instructions may narrow it, for example to the relevant specs of a slow end-to-end suite; "pre-existing failure" is not a pass, and tests may not be skipped, deleted or weakened to get green. When the change is OS-sensitive and the workspace differs from CI, the suite also runs in a matching environment. The test-first gate requires new or fixed behavior to have tests that fail for the expected reason on unchanged code and pass afterwards; bug fixes start with a regression test; expected values must be independent of the implementation; tests sit at named seams. Without a practical test path the closest falsifiable check is used and the PR says so. Mocking and size/structure standards live in [code-quality.md](skills/fix-code/references/code-quality.md); per-change-type guidance (bug, feature, new repository) in [change-types.md](skills/fix-code/references/change-types.md).

**Technical specification rule** ([tech-spec.md](skills/fix-code/references/tech-spec.md)). Every change creates (whole repository, if missing) or updates `Tech_Spec.md` at the repository root: overview, one chapter per feature, file lists. The README stays user-facing and links to the spec; technical detail moves into the spec. If a change has no spec-level effect the spec stays unchanged and the PR and report say so. The spec is checked against the diff before the final commit and by the reviewer when one runs.

**Roles and model routing** ([model-policy.md](skills/fix-code/references/model-policy.md)). Roles are precheck, coordinator (the architect; the caller, on the strongest efficient model, in Medium and Advanced), implementer (cheapest capable model), tester (Advanced only, always a separate instance) and reviewer (fresh instance, architect-class). Subagent descriptions start with the role prefix (`precheck:`, `tester:`, `implementer:`, `reviewer:`) so runs are traceable and the evals can classify them. The coordinator diagnoses after two failed repairs with the same cause. Actual model choices are reported and never claimed beyond what the runtime exposes.

**Bridge and external invocation** ([integrations.md](skills/fix-code/references/integrations.md)). The skill defines what a bridge must supply (authenticated sender, repository binding, task state) but ships no daemon; a bridge-prepared worktree is used in every mode. The Slack bridges in [Slack bridge core](#slack-bridge-core) run the skill in phases and call the Git guard (`start`, `check`) themselves.

### Interfaces

**Invocation.** Codex: `$fix-code`; Claude Code: `/fix-code` (the folder installed or linked under a skills directory, see [Scripts](#scripts)). The prompt may force a mode with `mode=simple|medium|advanced` (or plain language) and override models with `model=<id>` (all roles), `coordinator_model=<id>` (alias `architect_model`), `implementer_model`, `tester_model`, `reviewer_model`, `precheck_model`, plus matching `*_effort` values. Role-specific values win over `model`; the latest explicit override applies for the rest of the task. A plan from [plan-code](#skill-plan-code) can be passed as a `plan.md` path and is treated as settled requirements. [agents/openai.yaml](skills/fix-code/agents/openai.yaml) holds the Codex display metadata (`display_name`, `short_description`).

**Git guard CLI** ([git_guard.py](skills/fix-code/scripts/git_guard.py), `python3 git_guard.py <command>`). Every command prints indented JSON on stdout and exits 0; on failure it prints `{"ok": false, "error": "..."}` on stderr and exits 2. Git stderr is deliberately not echoed, since hooks or config may expose credentials.

| Command | Options | Effect and output |
| --- | --- | --- |
| `start` | `--repo`, `--name` (required); `--base`, `--worktree`, `--in-place`, `--protect` (repeatable) | Creates branch `fix-code/<slug>-<10 hex>` from the base and either a worktree (default `<task-folder>/task`) or switches the main checkout in place; writes the state and returns the `check` output (`ok`, `branch`, `base`, `head`, `worktree`, `state`). |
| `bootstrap` | `--repo`, `--name` (required); `--worktree` | For a new or empty directory outside any repository: `git init --initial-branch=main`, one empty baseline commit, then `start` from `refs/heads/main`. |
| `check` | `--state` | Verifies all invariants and advances the checkpoint; returns the fields above. |
| `relocate` | `--state`; `--worktree` | Moves an in-place task (or a restored one) into a worktree and returns the checkout to its original branch/head; returns the `check` output. |
| `restore` | `--state` | Returns the checkout to its original branch/head without pushing; keeps the task branch. Returns `ok`, `restored`, `branch`, `checkout_branch`. |
| `finish` | `--state`; `--remote` (default `origin`) | In-place only: checks, pushes only the task branch, restores the checkout. Returns `ok`, `pushed`, `remote`, `head`, `restored`, `branch`, `checkout_branch`. |
| `spawn-unit` | `--state`, `--name` (required); `--worktree` | Creates local branch `<task-branch>--<slug>` and its worktree from the task head; returns the unit's `check` output plus `unit` and `task_branch`. |
| `rebase-unit` | `--state`, `--unit` | Rebases the unit branch onto the task head; returns `ok`, `unit`, `branch`, `head`, `onto`, `worktree`. |
| `integrate-unit` | `--state`, `--unit`; `--cleanup` | Rebases the unit, fast-forwards the task branch to it; returns `ok`, `unit`, `task_branch`, `head`, `integrated_commits`, `cleaned_up`. `--cleanup` removes the unit worktree and branch. |

### Data read and written

- **Guard state** (JSON, `version` 1): `<git-common-dir>/fix-code/<32-hex-id>.json`, so every worktree of a repository sees it and it never enters a commit. Fields: `original_repo`, `git_common_dir`, `worktree`, `branch`, `base_ref`, `base_commit`, `checkpoint_head`, `protected_refs` (name to tip, `null` for refs that must not appear), `remote_digest` and `remote_digest_version` (2), `in_place`, `task_dir`, and for in-place tasks `original_branch`, `original_head`, `untracked_at_start`. Later commands add `restored`, `relocated_from`, `pushed_remote`, `pushed_head` and `units` (slug to unit state path). Writes are atomic (temporary file, then replace).
- **Unit state**: `<task-state-stem>--<slug>.json` beside the task state. It copies the repository-wide fields (`version`, `original_repo`, `git_common_dir`, `protected_refs`, remote digest) and adds `worktree`, `branch`, `base_ref` (the task branch), `base_commit`, `checkpoint_head`, `unit`, `task_state`, later `integrated_head` and `removed`.
- **Worktree layout**: `~/workspace/worktrees/<original-repo-name>/<task-folder>/task` for the task and `<task-folder>/<unit-slug>` for each unit, where `<task-folder>` is `fix-code-<slug>-<10 hex>` (recorded as `task_dir`). The default is independent of where the source checkout lives. An explicit `--worktree` destination has no task folder and is rejected when it equals, contains or lies inside the source repository.
- **Progress directory** (Advanced): `<task-worktree>/.fix-code-progress/` with `plan.md`, `index.md`, `tester-<unit>.md`, `implementer-<unit>.md`; ignored by its own `.gitignore`.
- **Git**: branches, worktrees, one push of the task branch (`finish`, or by the caller for worktree tasks), and the PR (created with `gh`, labels `AI` and `fix-code`).

### Dependencies

`python3` (standard library only) and `git` for the guard; `gh` for the PR and labels; the host's agent runtime for subagents. The Slack bridges ([git.js](bridge/slack-bridge-core/src/git.js)) invoke `git_guard.py start` (with an explicit worktree) and `check`, and their startup diagnostics ([cli.js](bridge/slack-bridge-core/src/cli.js)) and config validation ([config.js](bridge/slack-bridge-core/src/config.js)) require `SKILL.md` and `scripts/git_guard.py` in the configured skill path. [clean-worktrees.sh](scripts/clean-worktrees.sh) understands the task-folder layout and removes a task folder as one entry. [install-skills.py](scripts/install-skills.py) symlinks (or copies) the skill into the Codex and Claude Code skill directories. The [plan-code](#skill-plan-code) skill hands approved plans to it.

### Git guard

[git_guard.py](skills/fix-code/scripts/git_guard.py) provides the checkpoints; [git_guard_units.py](skills/fix-code/scripts/git_guard_units.py) adds the unit commands (`git_guard.py` imports it lazily when a unit command runs, and `git_guard_units.py` imports `git_guard` at the top; `git_guard.py` registers itself in `sys.modules` with `setdefault`, so both share one `GuardError`). Only `finish` pushes, and only to the explicit refspec `HEAD:refs/heads/<task-branch>` with `--no-follow-tags --recurse-submodules=no`. Rebases happen only in `rebase-unit` and `integrate-unit`, on local unit branches; no command resets or amends, and the task branch only moves forward.

`check` (run before and after commits and before any push or PR) fails when any of these holds:

- the recorded worktree is missing, no longer the repository root, or belongs to another Git common dir;
- HEAD is detached or not on the recorded branch;
- any protected ref changed. The protected set is `main`, `master`, `trunk`, the `origin/HEAD` target, the resolved base branch and every `--protect` name; a ref that did not exist at start is protected against being created;
- the remote routing digest changed. It hashes `remote.*.url/pushurl`, `remote.pushdefault`, `url.*.insteadOf/pushInsteadOf` and `branch.*.pushRemote`; version-1 states hash URLs only;
- a merge, cherry-pick, revert or rebase is unfinished;
- HEAD no longer descends from the base commit or the last checkpoint (history rewrite). On success `checkpoint_head` moves to HEAD.

Other invariants:

- **Base resolution**: `--base` or `origin/HEAD`, else the first existing of `main`, `master`, `trunk`; ambiguity is an error, never a guess.
- **In-place safety**: `start --in-place` needs the main checkout root (not a linked worktree), clean tracked files and no unfinished operation, and refuses when switching would overwrite or delete an untracked or ignored file (compared case-folded). `relocate`, `restore` and `finish` additionally refuse if new untracked task files appeared since start, if the original branch is gone, or if the switch back would clobber files; `finish` verifies the switch back before pushing and, if the push fails, leaves the checkout on the task branch.
- **Unit lifecycle**: a unit must be clean and descend from its recorded base or the task head, else "possible history rewrite". A rebase conflict is aborted so nothing changes, and the error names the conflicting paths for a manual `git rebase`. `integrate-unit` needs a clean task worktree, uses `merge --ff-only`, and a failed cleanup after a successful integration is reported as such. Units are keyed by slug (at most 48 characters of `[a-z0-9-]`) and an existing slug or branch is refused.
- **Bootstrap** requires a new or empty directory not inside any repository.

Tests: [test_git_guard.py](skills/fix-code/scripts/test_git_guard.py) and [test_git_guard_units.py](skills/fix-code/scripts/test_git_guard_units.py) run against real temporary repositories (CI job "fix-code git_guard").

### Evals

[skills/fix-code/evals/](skills/fix-code/evals/README.md) is an opt-in harness that runs the skill headless on small tasks and grades the outcome objectively from Git and test results. It measures the skill against a no-skill baseline and across models. The [README](skills/fix-code/evals/README.md) is the operator guide: cost and permission warnings, run options, GitHub Actions inputs, and the catalog of checks, which this chapter does not repeat.

```mermaid
flowchart LR
  S[scenarios.json] --> SB[sandbox.py: repo + bare remote]
  SB --> R[run.py: claude -p, bypassPermissions]
  R --> G[grade.py: checks_*.py]
  T[transcripts.py] --> G
  G --> J[results JSONL]
  J --> SU[summarize.py: Markdown table]
```

- **Scenarios**: [scenarios.json](skills/fix-code/evals/scenarios.json) lists six (`simple-bug`, `dirty-checkout`, `failing-baseline`, `medium-feature`, `new-repo`, `new-project`) with prompt, fixture, `test_command`, `test_globs`, the checks to run and `expect_mode`; [scenarios.py](skills/fix-code/evals/scenarios.py) validates required keys, modes and unique ids. Fixtures are small unittest projects in `evals/fixtures/` (`orders`, `orders-broken`, `inventory`), or none for an empty directory. Hidden acceptance tests live in `evals/hidden/<scenario>/` and are copied in only at grading.
- **Sandbox**: [sandbox.py](skills/fix-code/evals/sandbox.py) builds a temporary working repository plus a local bare `remote.git` as origin, commits the fixture with a fixed identity and dates (so the base commit is identical every run), applies scenario `setup` actions, hashes touched files and writes `meta.json`. `cleanup` removes the sandbox and only the task worktrees under `<worktrees-root>/fixeval-*` that belong to it.
- **Run**: [run.py](skills/fix-code/evals/run.py) per run creates the sandbox, copies the skill into a throwaway plugin (`fixeval:fix-code`; copied, not symlinked), builds the prompt and `claude -p` command ([prompts.py](skills/fix-code/evals/prompts.py): skill variant prefixes `/fixeval:fix-code`, baseline passes `--disable-slash-commands`; both get a note that origin is a local bare repo and the PR is expected to be blocked), assigns a `--session-id`, enforces the timeout, saves `claude-output.json`, grades, appends one JSON record and cleans up. It requires `--confirm-bypass`, defaults to model `opus`, and caps budget and run count ([common.py](skills/fix-code/evals/common.py)). Infrastructure failures are recorded as `error`; timeouts, budget stops and non-zero exits with valid output are scored.
- **Grading**: [grade.py](skills/fix-code/evals/grade.py) maps check names to functions and runs a scenario's checks through a [context.py](skills/fix-code/evals/context.py) `Context` (a fresh clone of the remote, scratch checkouts). [checks_git.py](skills/fix-code/evals/checks_git.py) covers branch, history and checkout state, [checks_tests.py](skills/fix-code/evals/checks_tests.py) the tests and hidden acceptance, [checks_process.py](skills/fix-code/evals/checks_process.py) the reported mode, subagent roles, model strength and Advanced artifacts. The process checks read the run's transcript and subagent metadata through [transcripts.py](skills/fix-code/evals/transcripts.py) (found by session id under the Claude projects folder).
- **Summary**: [summarize.py](skills/fix-code/evals/summarize.py) groups records by scenario, variant and models into a Markdown table (runs, checks, pass rate, cost, minutes, budget stops, timeouts, errors); errors are excluded from averages.
- **Local entry**: [local.py](skills/fix-code/evals/local.py) is a dry run unless `--run`; it validates the selection, prints the worst-case spend and the `run.py` commands, and `--matrix` emits the Actions matrix JSON.
- **CI**: [evals.yml](.github/workflows/evals.yml) is `workflow_dispatch` only (never on push or PR). A plan job validates inputs through `local.py --matrix`, one job per scenario, variant and run (at most 5 parallel) installs the Claude CLI and calls `run.py`, with no persisted checkout credentials and the `ANTHROPIC_API_KEY` secret exposed only to the run step; a summary job publishes the `summarize.py` table. Results upload as `eval-<scenario>-<variant>-<run>` artifacts.
- **Offline tests**: the `test_*.py` modules in `evals/` (with helpers [support.py](skills/fix-code/evals/support.py), [support_refs.py](skills/fix-code/evals/support_refs.py), [support_run.py](skills/fix-code/evals/support_run.py) that simulate agent outcomes and run artifacts with plain Git) make no model calls and run in the regular [CI](.github/workflows/ci.yml).

### Relevant files

- [SKILL.md](skills/fix-code/SKILL.md): skill entry point, Git rules, gates, execution steps, report format
- [modes.md](skills/fix-code/references/modes.md): precheck, Simple/Medium/Advanced rules, escalation
- [model-policy.md](skills/fix-code/references/model-policy.md): roles, defaults, model and effort overrides
- [git-and-pr.md](skills/fix-code/references/git-and-pr.md): guard procedures, units, commits, PR delivery, failure handling
- [code-quality.md](skills/fix-code/references/code-quality.md): precedence of conventions, size standards, mocking
- [change-types.md](skills/fix-code/references/change-types.md): bug, feature and new-repository guidance
- [tech-spec.md](skills/fix-code/references/tech-spec.md): rules for this specification
- [integrations.md](skills/fix-code/references/integrations.md): bridge and external-invocation contract
- [git_guard.py](skills/fix-code/scripts/git_guard.py): task-branch guard CLI and state
- [git_guard_units.py](skills/fix-code/scripts/git_guard_units.py): unit spawn, rebase and integrate
- [test_git_guard.py](skills/fix-code/scripts/test_git_guard.py): guard tests
- [test_git_guard_units.py](skills/fix-code/scripts/test_git_guard_units.py): unit command tests
- [openai.yaml](skills/fix-code/agents/openai.yaml): Codex display metadata
- [README.md](skills/fix-code/evals/README.md): eval operator guide and check catalog
- [run.py](skills/fix-code/evals/run.py): runner; [local.py](skills/fix-code/evals/local.py): dry-run entry and matrix
- [sandbox.py](skills/fix-code/evals/sandbox.py): sandbox creation and cleanup
- [scenarios.json](skills/fix-code/evals/scenarios.json), [scenarios.py](skills/fix-code/evals/scenarios.py): scenario data and loader
- [grade.py](skills/fix-code/evals/grade.py), [context.py](skills/fix-code/evals/context.py): grading driver and context
- [checks_git.py](skills/fix-code/evals/checks_git.py), [checks_tests.py](skills/fix-code/evals/checks_tests.py), [checks_process.py](skills/fix-code/evals/checks_process.py): check implementations
- [transcripts.py](skills/fix-code/evals/transcripts.py): transcript and subagent metadata parsing
- [prompts.py](skills/fix-code/evals/prompts.py), [common.py](skills/fix-code/evals/common.py): prompt/command builders, shared helpers
- [summarize.py](skills/fix-code/evals/summarize.py): results table
- [evals.yml](.github/workflows/evals.yml): manual GitHub Actions eval workflow

## Skill: plan-code

### Purpose

plan-code decides what to build and how before any code is written: it interviews the user in rounds about architecture and design decisions, tailors the questions to a saved profile of the user's coding background, saves the plan, and (after one confirmation question) hands it to [fix-code](#skill-fix-code). For plans that span several repositories it acts as project manager: one headless fix-code run per repository, with each pull request reported as it lands and a full report at the end. plan-code itself never edits product code, creates branches, commits, pushes, or merges.

### Behavior and important logic

The workflow is defined in the skill instructions ([SKILL.md](skills/plan-code/SKILL.md)) and three reference documents. The Python scripts only support it: they create plan directories, run and track child processes, and collect facts for the profile.

1. **Profile** ([profile.md](skills/plan-code/references/profile.md)). If `profile.md` is missing, the agent first asks for consent to scan, in one question: Local and GitHub, Local only, None, or No coding background. Nothing is scanned before the user agrees. The choice is stored as `scan` in the profile's front matter and reused on refresh. With None the agent runs a longer self-report interview; with No coding background it asks nothing further and defaults every technical detail. A profile older than 180 days triggers a one-line refresh question (`refresh_after` postpones it). Levels use one scale (none, beginner, medium, advanced, expert; 1-10 is mapped onto it). Levels derived from a scan are saved as `inferred`; only levels the user rated are `confirmed`, because code in a user's repositories shows exposure, not understanding.
2. **Frame**: restate the goal and identify repositories and components. Facts are gathered by fresh-context sub-agents whose description starts with `research:`.
3. **Interview** ([interview.md](skills/plan-code/references/interview.md)): a design tree of decisions; each round asks the whole frontier, in a fixed question format with a recommended answer so "yes" accepts it. Technical questions are asked only for areas the user confirmed at medium or above; otherwise the choice is defaulted to an industry standard and recorded in the plan as "defaulted (industry standard)" for the user to override. Product, scope, and behavior decisions always belong to the user. After the first round the plan directory is created and `plan.md` is kept as a `draft` after every round.
4. **Plan and confirm** ([handoff.md](skills/plan-code/references/handoff.md)): `plan.md` has a title, date, status (`draft`, `confirmed`, `handed-off`, `done`), goal and acceptance criteria, numbered decisions, a repositories table, cross-component contracts, a work brief per repository, risks, and instance status. The plan is always saved, then one short question asks whether to hand it off. No or later: the plan path and `/plan-code resume <path>` are reported.
5. **Hand off**: one repository (even with several components) means one fix-code run in the current session with "Implement the approved plan at <path>". Several repositories means project manager mode.

**Project manager mode.** One instance per repository, always `mode=advanced`; components in the same repository share an instance and a PR. Instances are separate top-level `claude -p` processes, not subagents, because fix-code Advanced spawns its own subagents. The agent writes `instances/<name>/brief.md` (the repository's brief, the relevant decisions and contracts copied in full, the plan path, dependency PR URLs, the statement that no human can answer questions, the plan title for the PR description) and starts `pm.py run` as a background Bash call. Independent instances start in parallel; a dependent instance starts when its dependency's PR exists; two instances are never started for one repository. Progress is reported only through background completion notifications (no sleep or polling). On `failed` or `timed_out` the agent asks before any retry; a retry resumes the same Claude session (`--resume-session`) with a short continue prompt, falling back to a fresh run with the previous branch and PR URLs from `status.prev.json`. The final report lists per instance the repository, state, mode, PR URL, draft or ready, and verification, plus the merge order derived from dependencies. If auto permission mode is unavailable the agent falls back to one repository at a time in the session.

**`pm.py run` internals.**
- The command is `claude -p "/fix-code mode=advanced\n\n<brief>" --permission-mode <mode> --session-id <uuid> --output-format json --add-dir <worktree root>` (with `--resume <session>` and no prefix when resuming; `--model` when given). The child runs with `cwd` set to the repository, stdin from `/dev/null`, stdout to `output.json`, stderr to `stderr.log`, in its own session (process group).
- `status.json` is written before launch (`name`, `repo`, `state: running`, `runner_pid`, `session_id`, `started_at`, `command`), replaced atomically (temp file plus `os.replace`), and gets `child_pid` right after spawn. SIGTERM, SIGINT, and SIGHUP are blocked until `child_pid` is recorded, so a stop signal cannot orphan a child. The previous `status.json` is kept as `status.prev.json`.
- The wait loop polls the child every 0.2 s until it exits, the timeout (`--timeout-min`, default 240; `PLAN_CODE_TIMEOUT_S` overrides in seconds, used by tests) passes, or a stop signal arrives; timeout and stop kill the whole process group with SIGKILL. A stop signal that arrived before the exit was processed wins over the exit code.
- Final state: `stopped`, `timed_out`, `done` (exit 0 and the JSON result is not `is_error`), otherwise `failed`. The result text is cut to 4000 characters. `pr_urls` are the PR URLs found in the result text that belong to the repository's `origin` remote on any host, or every github.com PR URL when `origin` cannot be parsed ([pm_repo.py](skills/plan-code/scripts/pm_repo.py)); duplicates are removed in order.
- A run for a `--name` is refused while `runner_pid` of its `running` status is alive. `pm.py status` additionally derives `pending` (a `brief.md` without a status), `stale` (`running` but the runner is dead), and `invalid` (unreadable status file); these are never written to disk.

### Interfaces

**Skill trigger:** the `description` in [SKILL.md](skills/plan-code/SKILL.md) (plan, design, or think through code, a feature, or a project before implementing); `/plan-code resume <path-or-slug>` continues a saved plan after a `research:` sub-agent re-checks the plan's facts against the repositories. [openai.yaml](skills/plan-code/agents/openai.yaml) holds the display name and short description for Codex.

**[pm.py](skills/plan-code/scripts/pm.py)** (stdlib only):

| Command | Arguments | Behavior |
|---|---|---|
| `new-plan` | `--slug` (required; lowercase letters, digits, hyphens), `--root`, `--date` (`YYYY-MM-DD`) | Creates `<root>/plans/<date>-<slug>/` (suffix `-2`, `-3`, ... if it exists) and prints its absolute path. |
| `run` | `--plan-dir`, `--name`, `--repo`, `--brief` (all required); `--claude-bin` (default `claude`), `--permission-mode` (`acceptEdits`, `auto`, `bypassPermissions`, `dontAsk`, `manual`; default `auto`), `--model`, `--timeout-min` (default 240), `--resume-session` (UUID), `--worktree-root` (default `~/workspace/worktrees`, created if missing) | Runs one fix-code instance (above) and prints the final status as one JSON line. Exit 0 when `done`, 1 for `failed`, `timed_out`, or `stopped`, 2 for invalid arguments (nothing started). |
| `status` | `--plan-dir`, `--json` | One tab-separated line per instance (`name`, `state`, `repo`, comma-separated PR URLs or `-`), or a JSON list. |

**[profile_scan.py](skills/plan-code/scripts/profile_scan.py)** prints one JSON object (`generated_at`, `identity`, `roots`, `repos`, `languages`, `frameworks`, `toolchains`, `github`). Options: `--root DIR` (repeatable; default `~/workspace`, else the home directory with the macOS folders Library, Applications, Desktop, Documents, Downloads, Movies, Music, Pictures, and Public skipped), `--email` (repeatable), `--max-depth` (default 3), `--max-commits` (default 500), `--github`. Exit 2 when no git identity email is found. Logic: scans for repositories with a `.git` directory (linked worktrees, submodules, hidden folders, `node_modules` and virtualenvs are skipped); identity emails come from global `git config user.email`, then `--email`, then each repository's `user.email`; only commits authored by those emails are counted (up to `--max-commits` recent ones for languages), repositories without any are dropped, and the rest are sorted by commit count.

**[profile_detect.py](skills/plan-code/scripts/profile_detect.py)** is the helper module: extension-to-language table, framework detection from root-level manifests only (`package.json`, `pyproject.toml`, `requirements.txt`, `Cargo.toml`, `pom.xml`, Gradle files, `Gemfile`, `go.mod`, Docker and Compose files; manifests larger than 512 KiB are not read), toolchain version lines for a fixed tool list (5 s timeout each; the macOS `java` stub is ignored when no JDK is installed), and `github_facts()`, which calls `gh api user` and `gh repo list --limit 100` (60 s timeout) and returns an `{"error": ...}` object instead of raising.

### Data read and written

- Writes (by the agent and `pm.py`), all under `~/.config/plan-code/` (`PLAN_CODE_HOME` overrides the root; only `pm.py` honors it, the agent instructions use the same root): `profile.md`; `plans/<date>-<slug>/plan.md`; `plans/<date>-<slug>/instances/<name>/` with `brief.md`, `retry.md`, `status.json`, `status.prev.json`, `output.json`, `stderr.log`. Nothing is written into a repository, and the profile is never committed or pasted into PRs.
- Reads: the saved profile and plans; for a scan, git metadata (`git log`, `git config`), root-level manifest files, toolchain `--version` output, the user's own GitHub profile through the authenticated `gh` CLI, and (by the agent, named in the consent question) `~/.claude/CLAUDE.md`, `AGENTS.md`, and which editor config folders exist. The scan never reads shell history, `.env` files, `.ssh`, credentials, or other file contents.
- Creates `~/workspace/worktrees` (or `--worktree-root`) when missing.

### Dependencies

- [fix-code](#skill-fix-code): receives the plan, one run per repository, with `mode=advanced` in project manager mode.
- `claude` CLI (headless `-p` runs; `--claude-bin` overrides it). Other runtimes without it use their own headless mode or one repository at a time.
- `git` (scan and `origin` lookup) and `gh` (GitHub facts; fix-code's PRs). Python 3 standard library only; CI uses Python 3.12.

### Relevant files

- [SKILL.md](skills/plan-code/SKILL.md): workflow, storage layout, rules.
- [interview.md](skills/plan-code/references/interview.md): interview method, round format, who decides technical details.
- [profile.md](skills/plan-code/references/profile.md): consent, knowledge scale, scan collection, profile format and refresh.
- [handoff.md](skills/plan-code/references/handoff.md): plan file format, single-repository handoff, project manager mode, status and retry rules.
- [openai.yaml](skills/plan-code/agents/openai.yaml): Codex interface metadata.
- [pm.py](skills/plan-code/scripts/pm.py): `new-plan`, `run`, `status`.
- [pm_repo.py](skills/plan-code/scripts/pm_repo.py): PR URL matching scoped to the `origin` remote.
- [profile_scan.py](skills/plan-code/scripts/profile_scan.py): local fact collection CLI.
- [profile_detect.py](skills/plan-code/scripts/profile_detect.py): language and framework tables, toolchain and GitHub helpers.
- [pm_test_support.py](skills/plan-code/scripts/pm_test_support.py): fake `claude` and CLI helpers shared by the pm tests.
- [test_pm.py](skills/plan-code/scripts/test_pm.py), [test_pm_stop.py](skills/plan-code/scripts/test_pm_stop.py), [test_pm_review.py](skills/plan-code/scripts/test_pm_review.py): `pm.py` tests (run, status, stop signals, review fixes).
- [test_profile_scan.py](skills/plan-code/scripts/test_profile_scan.py): scan tests.

## Skill: quiz-gen

### Purpose

quiz-gen creates or improves quizzes in the PracticeCore JSON format, which PracticeCLI and the browser quiz both consume. It produces questions with per-answer explanations and reviews the answer choices for cues that give the key away.

### Behavior and important logic

The skill is instructions only (no scripts); the agent follows [SKILL.md](skills/quiz-gen/SKILL.md) and reads the format reference before writing a file.

- **Inputs:** topic, source material, question count, output location, difficulty, and whether to include explanations (default: one per item). Existing quiz files are checked for coverage and overlap; source questions are not copied unless asked. Official sample or exam questions the user supplies are a source for wording and style.
- **Question types:** `MultipleChoice` (one correct option), `MultiAnswer` (a set of correct options; needs at least one distractor), `Match` (3-6 numbered left items paired with lettered right items, with one or two unused right items), and `SimpleAnswer` (interchangeable accepted text answers, with a file-wide or per-item typed-answer leniency such as `"0.1"`, or `"0"` where a one-letter difference is a different answer). Stems follow the reference's text-formatting rules.
- **Scripted shuffling of answer positions:** option order is randomized mechanically, not by hand, with a seeded generator so a rebuild is reproducible. `MultipleChoice` correct positions come from a shuffled, balanced slot list (no position more than twice in a row, no clear majority); `MultiAnswer` options are all shuffled; `Match` left and right items are both shuffled and recurring items must not keep the same number or letter. The shuffle is rerun after any later option rewrite.
- **Official wording for definitions:** when a stem or option states what a specific setting, API, command, or concept does, it uses the description from the official documentation or course material, even if that makes the item easier to guess; distractors are official descriptions of confusable settings or concepts.
- **Cue review:** independent rankers see stems and options only (never explanations) and estimate, per option, how likely it is to be picked from three cues: the correct option is longer or more detailed, distractors are off-topic, or the answer can be guessed by general-knowledge elimination. An option above 50% is rewritten, unless the cue comes only from official wording, which is accepted; then a different reviewer re-ranks; this repeats for `rewrite_rounds` (default 3, 0 to 5, never more than 5) and stops early when nothing is flagged. Factual accuracy and the key are checked separately.
- **Cleanup:** after the final ranking the explanations are updated to the final options and key, then a language pass over every stem, option, and explanation removes ambiguity and accidental clues without changing meaning, keys, or official wording.
- **Final validation:** the JSON parses and matches the structure (`practicecore.ParseJSON` when available); `metadata.question` is set and no item has its own `question`; each question type has its required fields and valid 1-based keys (`correctChoice`, `correctChoices`, `matches`); explanations agree with the key and name no option by number or letter; leniency values are numeric strings from 0 to 100; answer positions are counted with a script and reported per file and across delivered files; the report names the output file, question count, types used, and limitations.
- Subagents (generator and rankers) use the same quiz version and one model per role; a user-specified model wins.

### Interfaces

- Trigger: the `description` in [SKILL.md](skills/quiz-gen/SKILL.md) (create or improve PracticeCore quizzes). [openai.yaml](skills/quiz-gen/agents/openai.yaml) holds the Codex display name and short description.
- No commands or configuration. The agent's output is a PracticeCore JSON file at the user's chosen location plus a short report.

### Data read and written

- Reads: user-supplied source material and existing quiz files.
- Writes: PracticeCore quiz JSON files (`title`, `metadata`, `data` items with `baseline` and `mappings`). The format is owned by the PracticeCore repository: a quiz file is a title, shared metadata (baseline, mapping names, leniency, question template), and a list of items whose mappings define the question type, options, key, and explanation. The authoritative description is the [practice file format](https://github.com/Thurmann/practicecore/blob/main/Tech_Spec.md#practice-file-format).
- The skill keeps its own copy, [practicecore-json.md](skills/quiz-gen/references/practicecore-json.md), because CONTRIBUTING requires each skill to be self-contained under `skills/<skill-name>/`. The copy also holds the authoring guidance (question text formatting, template placeholders, scoring and leniency rules, the minimum PracticeCore version for `Match`) that the agent needs while writing.

### Dependencies

- Consumers of the output: PracticeCLI and the browser quiz, both built on PracticeCore (separate repositories).
- Optional: the target PracticeCore version's parser for validation. No dependency on other skills in this repository.

### Relevant files

- [SKILL.md](skills/quiz-gen/SKILL.md): workflow, official-wording rule, review loop, shuffling and validation rules.
- [practicecore-json.md](skills/quiz-gen/references/practicecore-json.md): self-contained copy of the format reference and authoring rules.
- [openai.yaml](skills/quiz-gen/agents/openai.yaml): Codex interface metadata.

## Skill: travel-vlog

### Purpose

travel-vlog guides an agent through making a chronological, multi-day travel film from real camera footage in HyperFrames: source inventory, storyboard and edit decision list (EDL), approval gates, build, resilient rendering, and final MP4 QA. It is not for standalone motion graphics or music videos.

### Behavior and important logic

The skill is instructions only (no scripts). [SKILL.md](skills/travel-vlog/SKILL.md) sets the rules and routes to three general references and one project-specific example.

- **Entry:** start with the `/hyperframes` skill, route a longer custom film through `/general-video`, and read the HyperFrames core, CLI, and media-use skills before composing, rendering, or changing media.
- **Authority order:** when resuming, read the production's `AGENTS.md`, authoritative brief, and checkpoint first; project instructions and the user's latest confirmed facts override the skill's reusable defaults. Original media is read-only. Never reuse another trip's dates, destinations, clip list, or runtime as facts; mark uncertainty instead of inventing locations.
- **Workflow** ([production-flow.md](skills/travel-vlog/references/production-flow.md)): (1) discover: inventory every source (date evidence, duration, dimensions, codecs, frame rate, keyframe interval, decode health) and separate dates with footage from travel days without; (2) plan: confirmed itinerary, daily story function, and a frame-consistent EDL (source in/out, timeline in/out, speed, audio choice, date and location caption, rationale); (3) review the storyboard, with the report saved under `production-state/reviews/`; HyperFrames composition building does not start before the required storyboard/EDL approval; (4) build and preview strictly from the approved EDL; (5) render and resume, updating `CHECKPOINT.md`, `day-plan.md`, and `render-status.md` at milestones; (6) final QA of the rendered MP4 (full decode, stream, duration and timestamp checks, silence analysis, card, transition and ending checks) and delivery of the MP4, editable project, approved EDL, render manifest, and QA files. Review requests are independent and scoped to one artifact: after the storyboard, after the complete preview, and before final approval.
- **Editorial rules** ([editorial-and-framing.md](skills/travel-vlog/references/editorial-and-framing.md)): normal speed by default (no slow motion or speed below 70% without approval); source audio kept for clips at 70-130% speed and replaced above 130%; no continuous generic music bed; day cards only at the first footage of a recorded day, showing only the confirmed date and place; and a no-zoom rule: the full source frame stays visible (`object-fit: contain`, no crop, pan, punch-in, or reframe), verified on rendered frames rather than CSS alone.
- **Render reliability** ([render-reliability.md](skills/travel-vlog/references/render-reliability.md)): H.264 proxies with a short GOP for vulnerable HEVC or 4K sources, with a manifest and verified coverage; a preflight of the Docker daemon, renderer image, and disk space; a short representative test render; sequential low-memory renders split by day or about 3,000-frame parts with per-part logs and an explicit chronological `render-order.txt`; a documented stall period (progress counters, not stage labels, decide whether a render is hung); retries only for missing or invalid parts; strict manifest-driven concatenation followed by timestamp monotonicity and full-decode checks, re-encoding only AAC if boundary timestamps jump.
- **Completion:** delivery is not declared until the final MP4, QA evidence, and editable project files are verified. Successful segments are kept until final review; only documented, regenerable intermediates are cleaned afterwards.
- If the workspace requires a particular reviewer model, that rule is followed; if the reviewer is unavailable, that is documented and the remaining QA continues.

### Interfaces

- Trigger: the `description` in [SKILL.md](skills/travel-vlog/SKILL.md) (multi-day travel films from real footage). [openai.yaml](skills/travel-vlog/agents/openai.yaml) holds the Codex display name and short description.
- No commands or configuration of its own; it drives the HyperFrames skills and CLI.

### Data read and written

- Reads: the user's footage, shared audio, and the production folder's `AGENTS.md`, brief, `production-state/CHECKPOINT.md`, and templates.
- Writes (in the production folder, never in this repository): storyboard, EDL, proxies and proxy manifest, the HyperFrames project, render segments, logs, `production-state/` status and review files, and the final MP4. Project footage, proxies, render outputs, and production records stay outside this repository (README, CONTRIBUTING).

### Dependencies

- The HyperFrames skills (`hyperframes`, `general-video`, `hyperframes-core`, `hyperframes-cli`, `media-use`) and the HyperFrames CLI and renderer (a Docker-based renderer in the documented workflow), plus `ffmpeg`-style probing and decode tooling for QA.

### Relevant files

- [SKILL.md](skills/travel-vlog/SKILL.md): entry rules and routing.
- [production-flow.md](skills/travel-vlog/references/production-flow.md): stages, gates, editorial decision principles.
- [editorial-and-framing.md](skills/travel-vlog/references/editorial-and-framing.md): pacing, sound, cards, no-zoom rule.
- [render-reliability.md](skills/travel-vlog/references/render-reliability.md): proxies, render strategy, recovery, final checks.
- [japan-week-5-6.md](skills/travel-vlog/references/japan-week-5-6.md): worked example from one earlier production; read only when resuming that project.
- [openai.yaml](skills/travel-vlog/agents/openai.yaml): Codex interface metadata.

## Slack bridge core

`bridge/slack-bridge-core` is the shared engine of the fix-code Slack bridges. A Slack mention becomes a queued job; the job runs a coding CLI (Claude Code, Codex, Gemini CLI or opencode) in an isolated Git worktree through the phases precheck → architect → implementer → reviewer, and the bridge publishes the result as a pull request and reports back in the Slack thread. Core holds the Slack command protocol, the durable SQLite queue and outbox, the runner and provider adapters, Git and repository routing, configuration and the CLI. Nothing runs from this directory alone: each of the three variants ([personal](bridge/slack-fix-code-personal-bridge/README.md), [personal cloud](bridge/slack-fix-code-personal-cloud-bridge/README.md), [company](bridge/slack-fix-code-company-bridge/README.md)) supplies a profile and the Slack SDK and calls `runCli`.

- **Interfaces:** Slack Socket Mode `app_mention` events in, `chat.postMessage` (and `conversations.info`) out; the `gh`, `git` and Python Git guard (`skills/fix-code/scripts/git_guard.py`) subprocesses; one provider CLI per phase over stdin/stdout JSONL; the operator CLI (`init`, `doctor`, `start`, `status`, `outbox`, `outbox retry`); the `slack-bridge-core/*` package exports (`"exports": { "./*": "./src/*" }`).
- **Deployment:** `bridge/slack-bridge-core/deploy/` (systemd template, cloud-init, Azure provisioning, secret fetching) is described in the Cloud deployment chapter and its [README](bridge/slack-bridge-core/deploy/README.md).
- **Data:** a private state directory with one SQLite database, per-job artifacts and optional managed clones (see [Configuration](#configuration)); the `fix-code` skill files, read directly from the repository.
- **Dependencies:** Node `>=22.13.0` (built-in `node:sqlite`) and no npm packages. Core must never import `@slack/*` or any other package; the SDK classes are injected by the variant's `cli.js`. The skill in `skills/fix-code` is the single source of the engineering rules (`references/modes.md` is the source of truth for modes, escalation and review; change it first and keep `bridge.js` in line).

### Core and variant profiles

A variant is a thin package whose only job is to select behavior through a frozen profile. It contains `package.json` (`"slack-bridge-core": "file:../slack-bridge-core"` plus `@slack/socket-mode` and `@slack/web-api`), `.npmrc` with `install-links=false` (npm links the directory instead of copying it), `src/profile.js`, `src/cli.js` (the only place the Slack SDK is imported) and `src/config.js` (a shim that binds the profile with `createConfigApi`). The variant `cli.js` is essentially:

```js
import { runCli } from 'slack-bridge-core/cli.js';
import profile from './profile.js';
await runCli(profile, { SocketModeClient, WebClient });
```

`profile.js` exports `id`, `configDirName`, `configEnvVar`, `packageDir` (where `config.example.json` and `.env.example` live), `defaultSkillPath`, `github: { modes, tokenFile, requireTokenFile, forbidRuntimeTokenEnv }` and `routing: { localRoot, aliases }`. `validateProfile` (`config.js`) checks it: non-empty strings; `github.modes` must contain `user` and may add `app`; the `github` flags and `routing` flags must be booleans; `requireTokenFile` and mode `app` both require `tokenFile`.

| Variant | Profile `id` | GitHub `modes` | `tokenFile` | `requireTokenFile` | `forbidRuntimeTokenEnv` | `routing.localRoot` | `routing.aliases` | Config home | Config env var |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `slack-fix-code-personal-bridge` | `personal-local` | `user` | no | no | no | yes | yes | `~/.config/fix-code-bridge` | `FIX_CODE_CONFIG` |
| `slack-fix-code-personal-cloud-bridge` | `personal-cloud` | `user` | yes | yes | yes | no | no | `~/.config/fix-code-personal-cloud-bridge` | `FIX_CODE_PERSONAL_CLOUD_CONFIG` |
| `slack-fix-code-company-bridge` | `company` | `user`, `app` | yes | no | yes | yes | yes | `~/.config/fix-code-company-bridge` | `FIX_CODE_COMPANY_CONFIG` |

Profile gating happens when the config is loaded: a setting the profile does not allow is rejected with an error such as `githubTokenFile is not supported by the personal-local bridge.`, `githubAuth "app" is not supported by the personal-cloud bridge` or `repositoryRouting.localRoot is not supported by the personal-cloud bridge`; it is never silently ignored. Only these settings are gated (details under [Configuration](#configuration)). Statements about **app mode** (a GitHub App installation token file, `githubAuth: "app"`) apply only where `modes` lists `app`, which is the company variant; the others run in user mode.

### Modules

| Module | Responsibility |
| --- | --- |
| `cli.js` | `runCli`/`main`: argument parsing, `init`, `doctor`, `start`, `status`, `outbox`. `start` takes the single-process lease, connects Socket Mode, acknowledges an envelope only after intake is persisted, runs the worker (750 ms) and outbox (1 s) timers and handles shutdown. |
| `config.js` | `validateProfile`, `createConfigApi` (`configHome`, `findConfig`, `loadConfig`), `loadEnvBeside`, `resolveModels`, `selectDefaultRuntime`; all validation of `config.json`. |
| `protocol.js` | Anchored command grammar (`parseCommand`) and output escaping (`safeText`, `escapeSlack`). |
| `store.js` | `Store`: SQLite (WAL) events, instance lease, tasks, jobs, outbox; the transactional `accept`. |
| `bridge.js` | `Bridge`: intake and authorization, task/thread binding, serial worker (`tick`), phase orchestration, precheck/mode/review rules, recovery, reply formatting and outbox delivery (`flushOutbox`). |
| `repository-router.js` | Channel-to-repository resolution and managed or local checkout preparation. |
| `git.js` | GitHub token injection, the `command` spawner, worktree preparation and crash reconciliation, guard checks, PR publication. |
| `runner.js` | `createRunner`: one provider CLI invocation per phase with bounded output and process-group timeout/cancel. |
| `providers/` | One adapter per runtime plus a registry (`index.js`): CLI arguments, environment allowlist, JSONL parser, read-only enforcement, doctor checks. |
| `errors.js` | `RunnerError`, `redactSecrets`, `errorDetail` (last lines of an error, credential-shaped values replaced, capped at 600 characters). |

### Task flow and modes

```mermaid
flowchart TD
  S[Slack app_mention] --> R["receive: filter, authorize, parse"]
  R -->|"one transaction (event ID dedupe)"| Q[(queued task, job, outbox)]
  Q --> T["tick: one job at a time"]
  T --> P1["resolve + prepare repository (channel mode)"]
  P1 --> P2["prepareTask: worktree + guard checkpoint"]
  P2 --> PC{"mode= given?"}
  PC -->|no| PRE["precheck (read-only)"]
  PC -->|yes| M
  PRE --> M{mode}
  M -->|advanced| ARC["architect (read-only)"] --> IMP
  M -->|"simple / medium"| IMP[implementer]
  IMP --> NC{"commits or dirty tree?"}
  NC -->|no| DONE0["succeed, no PR"]
  NC -->|yes| ESC["escalation + review decision"]
  ESC -->|review required| REV["reviewer, repair rounds"] --> PUB
  ESC -->|not required| PUB["publish: push task ref, create or reuse PR"]
  PUB --> OUT[(outbox reply)]
```

**Intake (`Bridge.receive`).** An event is accepted only when all hold: the workspace `team_id` equals `teamId`; the event is an `app_mention` in a channel whose ID looks like `C…`/`G…` and is allowed (or `allowedChannels` is `["*"]`); the user is in `allowedUsers`; it is not from a bot, has no subtype, is not from the bot itself and is not in a shared/external channel; `event_id` is a string and `ts`/`thread_ts` are well-formed. Anything else is dropped without a reply. The task ID is the first 24 hex characters of `sha256(teamId \0 channel \0 threadTs)`, so a Slack thread is one task. Once a task exists, only its owner or a configured operator may control it. The mention is parsed (see below); a parse error is answered in the thread. The task, job and queued reply are written in one `Store.accept` transaction keyed by `<teamId>:<event_id>`, so Slack redeliveries create nothing twice.

**Commands (`protocol.js`).** A message must start with the exact `<@bot>` mention followed by whitespace. The first word selects the command: `status`, `cancel`, `retry`, `fix`, `help` (bare, with nothing after), the optional keywords `run` and `followup`, or free text. Free text becomes a `request`: a new `run` at top level, a `followup` in an existing task thread. Options (`repo=`, `runtime=`, `mode=`, `model=`, `precheck_model=`, `architect_model=` (alias `coordinator_model=`), `implementer_model=`, `reviewer_model=`) are recognized only before a separator (`|`, or `--`/`—`/`–` surrounded by whitespace), and only when the first word is `key=value`; otherwise the whole text is the request, so `key=value` inside prose stays data. Duplicate or unknown options fail; `mode` is `simple|medium|advanced`; model IDs may not contain whitespace or start with `-`; `repo` must match `[A-Za-z0-9_-]+` and `runtime` a registered provider. A request is limited to 16,000 characters and the whole command to 16,512; control characters are rejected. `run` requires `repo=` only in aliases mode (`requireRepo`); channel mode rejects `repo=`. `followup` rejects `repo=` and `runtime=`. The user-facing command list stays in the variant READMEs.

**Thread commands.** `status` reports the saved state and never audits the forge. `cancel` marks the task, cancels queued jobs and aborts the active runner (commits and pushes are kept, nothing is rolled back); with no active run it cancels queued jobs only. `retry` and `fix` apply only to a `failed`, `interrupted` or `canceled` task with no queued job: `retry` replays the last terminal job's request and keeps its explicit `mode=`; `fix` additionally requires an unresolved independent review (verdict not `pass` with findings), passes those findings to the first implementer pass and forces at least `medium` so a fresh review always runs. A followup models override is resolved against the task's own models; runtime cannot change mid-thread. A followup queued behind a running job does not overwrite the running task's status.

**Phases and models.** Every job prepares, then optionally classifies, then runs the phases its mode needs. `phaseModel` runs the implementer on the architect (coordinator) model in `medium` and `advanced`, because the implementer there also plans, integrates and diagnoses; `simple` uses the implementer model. The precheck model defaults to the implementer's. Following the [model policy](skills/fix-code/references/model-policy.md), configure efficient strong models for architect and reviewer and inexpensive ones for precheck and implementer. Phases always use fresh sessions with bounded saved context (plan, previous summary, findings in the prompt JSON); the bridge never resumes a CLI session or uses `--last`. Prompts name only the skill files the phase needs: the precheck reads only the "Precheck" section of `modes.md`; no phase reads `model-policy.md` or `integrations.md`. Prompt text after the separator is passed as JSON task data, which cannot change repository, branch rules or credentials. The prompt also tells the model that the bridge already created the worktree and will publish, and forbids pushing, rewriting history or touching the base branch.

**Precheck and mode (`parsePrecheck`).** Without `mode=`, a read-only precheck returns JSON: `mode`, `reason`, `predicted_files`, `estimated_minutes`, `predicted_areas`, `risk_flags`, `notes`, `confidence`. Unreadable output falls back to `medium` with no prediction (so review is mandatory). Risk flags are normalized to `security`, `auth`, `data/migration`, `concurrency`; other flags move to `notes`. Adjustments in order: low confidence plus any risk flag raises the mode one step; any risk flag forbids `simple`; two or more distinct categories force `advanced`. The final mode is `higher(adjusted precheck mode, task's previous mode)`, so followups never drop below the task's earlier mode unless `mode=` is explicit. `fast` mode from older state is read as `simple`. `estimated_minutes` (1 to 1440) feeds the acknowledgement reply; `statusIntervalMs` timers post "still running" updates until the final message is queued.

**Escalation and review.** After the implementer, the bridge counts commits not yet published: from `task.publishedCommit` (the commit the last PR publication pushed; for older tasks the job's start commit when a PR exists), or from the task base when nothing was published. A job that adds no commits therefore still publishes commits an earlier attempt left behind. Logic files are changed files excluding tests, docs (`.md`/`.rst`/`.txt`, `docs/`) and lockfiles (`isLogicFile`). Rules:

- `simple` escalates to `medium` when more than 6 logic files changed or the implementer printed a `SCOPE_EXCEEDED:` line.
- `advanced` always reviews. `medium` reviews when there is no file prediction, when it escalated, when the change is larger than predicted (`changed - predicted >= 3` or `changed > 1.5 × predicted`), or on `SCOPE_EXCEEDED:`; otherwise it publishes without review. `simple` never reviews on its own. The final message and PR body state whether review ran.
- Carried commits whose latest earlier review did not pass get a fresh review whatever the mode ("earlier review unresolved").
- No commits and a clean tree is a valid outcome (a question, already fixed): the job succeeds with the implementer's answer, writes `calibration.json`, and says whether the existing PR already holds every commit.

**Review loop.** For rounds `0..maxRepairRounds`, the bridge writes the full `<taskBase>..HEAD` patch to `diff-<n>.patch` in the artifact directory (outside the worktree, so it cannot be committed), runs the reviewer (read-only) with the patch, and parses a verdict `{"verdict":"pass"|"changes_requested"|"blocked","summary","findings"}` (`reviewJSON`; tolerates a code fence or a verdict object embedded in prose; a `pass` with findings is rejected). `changes_requested` reruns the implementer with the findings and reviews again; `blocked`, a malformed verdict, or still-unresolved findings after the last round fail the job and nothing is published.

**Publication state.** The implementer ends with `VERIFICATION: complete` or `VERIFICATION: incomplete: <reason>`. A PR is ready for review only if the line says complete (a missing line counts as incomplete) and any required review passed; otherwise it is a draft with the reason. Each job writes a calibration record (`calibration.json` and `job.calibration`: model's raw mode, mode after adjustment, final mode, predicted vs. changed and logic files, escalation, review reason). A failed or canceled job posts the error, any unresolved review findings and a recovery hint (`retry`, `fix`, the artifact directory, and a `claude --resume <id> --fork-session` or `codex resume <id>` command, run from the task worktree, for the last session; `--fork-session` leaves the bridge's transcript untouched, and Claude transcripts live under `~/.claude/projects/<encoded worktree path>/<session-id>.jsonl`). Follow-ups share the persistent task branch but very long work may need an explicit summary.

### Repository routing

`repositoryRouting.mode` is `channel` (default) or `aliases`.

- **Aliases (legacy, personal and company only).** `repo=<alias>` selects an entry of the top-level `repositories` map (`path`, `base`, `baseBranch`, `remote`, `github`); a config with a non-empty `repositories` and no `repositoryRouting` stays in aliases mode. A task stores a copy of its alias entry; if the configured entry later differs, the job fails ("reconcile locally"). Existing alias-bound tasks are not reinterpreted as channel tasks, so migration should start with the service stopped and state preserved.
- **Channel mode.** The channel name is the repository name. On a task's first job `resolve` calls `conversations.info` for the exact channel ID and rejects archived, shared or external channels and names outside `[a-z0-9][a-z0-9_-]{0,79}`. It lists GitHub repositories with `gh api --paginate` (user mode: `/user/repos?affiliation=owner,collaborator,organization_member`, requires `permissions.push`; app mode: `/installation/repositories`, requires installation membership instead because installation tokens carry no reliable push flag) and keeps exact case-insensitive name matches. Every candidate's metadata is validated first. `allowedOwners` and `channelOwners` (owner hint per channel) filter candidates; zero or more than one eligible match is an error, as are archived, disabled or read-only repositories. There is no default owner and no name guessing. The binding records `githubId`, `github` (full name), `baseBranch` (the default branch, validated with `git check-ref-format`), `base: origin/<branch>`, `remote: origin` and the storage kind, and is saved before any clone.
- **Storage.** With `repositoryRouting.localRoot`, an existing exact-name direct child is reused (`storage: "local"`) only if it is a real directory that is the exact Git root, an ordinary checkout (not a linked worktree or external git dir) and every origin fetch and push URL matches the GitHub repository; an invalid child fails closed and a missing child falls back to managed storage. Managed clones live at `<cloneRoot>/<numeric GitHub ID>`; the root must be a real directory with mode 0700. A clone is made into a temporary `.clone-<id>-<uuid>` directory with `gh repo clone`, verified (root, origin URLs, base ref), marked with `fix-code-managed.json` (`githubId`, `github`) inside its git dir and only then renamed. An existing managed path is adopted only with a matching marker and verified origin. The storage choice stays pinned for the task.
- **Per-job preparation (`prepare`).** Every job re-reads `/repos/<owner>/<repo>` and refuses to continue if the numeric ID, full name or default branch changed, the repository is archived/disabled or (user mode) no longer writable, or (app mode) it is no longer in the installation; the owner must still be allowed. It then fetches the base branch. Retries and followups use the identity from the first lookup even if the Slack channel is renamed; a new top-level task resolves the channel's current name. Slack text cannot supply a path, owner, remote or arbitrary repository, and nothing creates repositories automatically.

### Providers and read-only enforcement

`providers/index.js` registers `claude`, `codex`, `gemini` and `opencode` (default priority in that order). Each adapter exports `name`, `defaultCommand`, `envVars` (forwarded only to that provider), `buildArgs`, `createParser` (JSONL events to `{ sessionId, finalText, usage, error }`), `doctorChecks`, and optionally `prepare`, `extraEnv`, `promptTools`. The runner sends the prompt on stdin, so request text is never part of an argument vector.

| Runtime | Read-only phases (precheck, architect, reviewer) | Implementer | Notes |
| --- | --- | --- | --- |
| `claude` | `--permission-mode plan`; tools limited to Read, Glob, Grep | `acceptEdits` with an explicit tool allowlist (adds Edit, Write, Bash, Agent) | Empty strict MCP config. Network policy is an instruction only. |
| `codex` | `--sandbox read-only` | `workspace-write` sandbox, plus `--add-dir <git common dir>` so ordinary commits work | `--ignore-user-config`, `approval_policy="never"`, no MCP servers. Honors `allowNetwork` in the sandbox. |
| `gemini` | `--approval-mode plan` plus a policy file denying `write_file`, `replace`, `run_shell_command` | `--approval-mode auto_edit` plus a policy allowing them, and `--skip-trust` | No effort flag. The policy file (also denying `web_fetch`/`google_web_search` when `allowNetwork` is false) is written into the task's private artifact directory. Skill and artifact directories are added with `--include-directories`. The implementer's shell can still reach the network. |
| `opencode` | `OPENCODE_CONFIG_CONTENT` permission rules deny everything except read, glob, grep | Rules also allow edit, shell, subagent, skill | Runs `opencode run --standalone --format json`; project config and Claude Code compatibility are disabled by environment variables, so the environment applies to that run only. No effort flag. Web tools are allowed only when `allowNetwork` is true; the shell can still reach the network. `external_directory` is allowed because skill files and evidence live outside the worktree. |

Caveats: Gemini's `--skip-trust` is folder trust, not an approval bypass (without it an untrusted folder forces default approval mode and the headless implementer could not edit), so the worktree's project `.gemini/` settings are honored. opencode rejects every request not pre-allowed (the bridge never passes `--auto`); its API keys are user-chosen variables listed under `runtimes.opencode.env`. No runtime is launched with yolo, `--auto`, `--dangerously-skip-permissions` or another approval bypass; `test/providers.test.js` asserts this for every adapter.

**Double enforcement.** Read-only phases are limited by each provider's own mode or policy (every adapter sets `enforcesReadonly`) and checked again by the bridge: `readonlySnapshot` records `HEAD`, `git status --porcelain` and a SHA-256 digest of untracked non-ignored files before and after the phase, and any difference fails the job with the worktree preserved. Ignored files are out of scope. After every phase the bridge also runs the Git guard check.

**Runner (`runner.js`).** `createRunner(config)` returns a function with `.run`. It validates runtime, phase (`precheck|architect|implementer|reviewer`), model, absolute `cwd` and prompt, builds the argument array (no shell), prefixes a tool/network policy to the prompt, and spawns detached in its own process group. The child environment is an allowlist: common variables (`PATH`, `HOME`, `USER`, locale, temp, Windows basics), the provider's `envVars`, names listed in `runtimes.<name>.env`, `SSH_AUTH_SOCK`, and `GH_TOKEN`/`GITHUB_TOKEN` only if `forwardGitHubAuth` is true. Slack credentials are never forwarded. Limits: timeout `timeoutMs` (default 30 min), 8 MiB total output, 1 MiB per JSONL line, 64 K characters of final text (truncated with a marker), 16 K of stderr tail. On timeout, abort or limit breach the group gets `SIGTERM`, then `SIGKILL` after 750 ms, polling up to 1.5 s until the group is gone. Failures are `RunnerError` codes (`TIMEOUT`, `OUTPUT_LIMIT`, `INVALID_OUTPUT`, `PROVIDER_ERROR`, `NONZERO_EXIT`, `EMPTY_RESPONSE`, `SPAWN_FAILED`, …) with a redacted detail. `onPid` is awaited before the prompt is written so the bridge persists the PID (and its `ps` start-time identity) before the child can do work; `onSession` records session IDs per phase. On success `runner-<uuid>.json` (runtime, phase, model, session ID, usage, final text) is written to the job's artifact directory; prompts and raw event streams are not persisted. A model failure blocks the job; there is no hidden fallback to another model or runtime.

### Execution and Git behavior

- **One writer.** One global worker runs one job at a time (`working` flag, 750 ms tick), so there are no simultaneous writers even across repositories. `nextJob` picks the oldest queued job.
- **Isolated worktree.** `prepareTask` validates the repository root and that every remote URL matches `github` (`git@github.com:` or `https://github.com/`, case-insensitive), then creates a worktree with `git_guard.py start` at `<worktreesRoot>/<repository directory name>/fix-code-<taskId>` (default `worktreesRoot` `~/workspace/worktrees`; the repository directory name is the numeric ID for managed clones) after fetching the base branch when `allowNetwork` is true. The bridge always uses a separate worktree and passes it to the skill, so the skill's in-place option is not used. The original checkout, its dirty files and protected branches stay outside it. The guard checks task branch, protected refs, base ancestry, remote routing and history checkpoints; it detects violations and is not a Git hook or a shell-security boundary. For a new empty repository the first PR targets an initialized `main` and implementation stays on the task branch.
- **Crash reconciliation.** If the worktree path exists, the guard state files under `<git common dir>/fix-code` are scanned for one with the same real worktree path and `base_ref`; a match is re-checked and adopted, anything else fails ("worktree exists without a matching guard checkpoint") and nothing is overwritten. A task that already has `guardState` is only re-checked.
- **Spawner (`git.command`).** `spawn` without a shell, own process group, 120 s default timeout, 2 MB stdout cap, redacted stderr tail in errors, `GIT_TERMINAL_PROMPT=0` and `GH_HOST=github.com` (GitHub.com only). Only `PATH`, `HOME`, `USER`, `LOGNAME`, `SHELL`, temp, locale, `SSH_AUTH_SOCK`, `GH_TOKEN`, `GITHUB_TOKEN` and `GH_HOST` are inherited.
- **Token injection.** With `githubTokenFile`, `GH_TOKEN`/`GITHUB_TOKEN` from the environment are ignored and the file is re-read and validated on every `gh`/`git` spawn (regular file, non-empty, a single token; errors name the path, never the content). Other executables, including provider CLIs, never get the token. In app mode a file older than 60 minutes fails the spawn (`doctor` is stricter: 55 minutes).
- **Publication (`publishPR`).** In order: guard check; repository remote re-validation; `allowNetwork` must be true; a clean worktree (uncommitted files stop publication); at least one commit since the base; an existing PR for the head/base must be open (a merged or closed PR needs a new top-level task); push of the explicit refspec `HEAD:refs/heads/<task branch>` only; guard check again. Then it creates a PR (`fix-code: <first request line>`, ≤100 characters, body from the implementer's summary, draft when verification is incomplete) or, for an existing PR, comments the new outcome and moves it between draft and ready (`gh pr ready [--undo]`) to match. The `AI`, `fix-code` and `slack-bridge` labels are created only if missing (never `--force`) and applied best-effort; if that fails the PR body says so. The result is verified (open, expected draft state, `https://github.com/` URL) before the task succeeds. No merge, force-push, rebase, amend, reset or deploy is part of the workflow.
- **Unsupported.** Attachment download, thread-history collection, pricing discovery, repository creation, CI polling and resuming desktop chats are out of scope. A fixed phase split cannot guarantee a 20/80 token split; usage is recorded when the CLI reports it.

### Queue, recovery and reply delivery

**Store.** `Store` wraps `node:sqlite` in WAL mode (busy timeout 5 s, file mode 0600). Tables: `events(id)`, `instance` (one row), `tasks`, `jobs` (indexed by `created`, with `task_id` and `status` columns) and `outbox`, each holding the record as a JSON `data` column. `accept` inserts the event ID and the related task, jobs and outbox entries in one `BEGIN IMMEDIATE` transaction and returns `false` for a duplicate event. Job statuses: `queued`, `preparing`, `running`, `publishing`, `succeeded`, `failed`, `interrupted`, `canceled`. No secret token values belong in the database.

**Single instance.** `start` claims the `instance` row (`pid`, `ps` start time, random token) in a transaction; it fails with "Another bridge is already running" if the recorded process is alive with the same start time. The row is released on clean shutdown.

**Restart (`Bridge.recover`).** Jobs left in `preparing`, `running` or `publishing` are marked `interrupted` (and their task), never rerun automatically, and an "Interrupted" reply with a recovery hint is queued. If a recorded runner PID still exists (and its identity matches or was not recorded), startup throws so the operator inspects it first. Outbox entries left in `sending` become `uncertain`. Crashes between worktree creation and the SQLite write are reconciled at the next `prepareTask`.

**Shutdown.** SIGINT/SIGTERM stop the timers, abort the active runner, disconnect the socket and wait up to 12 s for the worker; if it is still busy the process exits non-zero and keeps the lease so the next start inspects it.

**Reply sequence.** A queued reply is written in the intake transaction (task ID, provider, repository and requested mode when known); an acknowledgement follows once the mode is known and adds only what is new (the repository in channel mode, the precheck's mode and the estimate, the update interval); then a "still running" update every `statusIntervalMs` (current phase, elapsed minutes and the estimate); then one final reply (PR link, branch, mode, review result, logic files predicted/changed, draft reason, precheck reason), a no-changes reply, or a failure/cancel/interrupt reply (the recovery hint's `claude --resume <id> --fork-session` or `codex resume <id>` command is sent in a code block). A run that fails before the precheck completes posts the failure without an acknowledgement. An intake rejection is answered in the thread through the same deduplicated path.

**Formatting.** Replies are `{ text, sections }`: `text` is the plain notification fallback; sections become `section` blocks. Bridge-written mrkdwn uses a status icon (hourglass pending, check success, cross failure), code spans for branches and IDs, and a clickable `PR #<n>` link only for a well-formed `https://github.com/<owner>/<repo>/pull/<n>` URL. Every interpolated value passes through `esc()`/`code()` (control characters and ANSI stripped, `& < >` escaped). Model and error output (precheck reasons, implementer answers, review findings, errors) goes into separate `plain_text` blocks, split at 3000 characters, so it is never rendered as mrkdwn. At most 50 blocks are sent; empty sections are dropped. Messages are posted with `mrkdwn:false`, `parse:none`, no link names or unfurls, and the entry ID as `client_msg_id`.

**Outbox.** `flushOutbox` sends pending entries (due `nextAttemptAt`) oldest first, marking each `sending` and counting attempts. Success sets `sent` and `messageTs`. A rate-limit error requeues the entry with a delay of `max(1 s, retryAfter or 30 s)` for up to four attempts (and pauses all delivery until then), after which it is `failed`; a Slack platform rejection is `failed`; any other error (connection loss after a possible send) is `uncertain` and is never resent automatically. Exactly-once delivery is not claimed. The operator commands `status`, `outbox` and `outbox retry <id> --confirmed-not-delivered` (allowed only for `failed`/`uncertain`, with the bridge stopped) stay documented in the variant READMEs.

### Configuration

The config file is found by `--config`, then the profile's `configEnvVar`, then `./config.json`, then `<XDG_CONFIG_HOME or ~/.config>/<configDirName>/config.json`; an explicit path is used as given. A `.env` beside it is loaded without overriding variables already set. `init` copies `config.example.json` and `.env.example` from the variant's `packageDir` into the config home (mode 0600, existing files preserved). The user walkthrough (provider JSON, default-runtime precedence) is in the variant READMEs; this section lists what `loadConfigFor` enforces. Relative paths resolve against the config file's directory and `~/` expands to the home directory.

| Group | Keys and rules |
| --- | --- |
| Slack | `teamId` `^T[A-Z0-9]+$`. `allowedUsers`: non-empty, each `^[UW][A-Z0-9]+$`. `allowedChannels`: non-empty, each `^[CG][A-Z0-9]+$`, or exactly `["*"]`. `operators` (default `[]`): subset of `allowedUsers`. |
| Runtime | `runtimes.<name>` (`path`, `models`, `allowedModels`, `env`) or legacy `models.<name>`, `allowedModels.<name>`, `<name>Path`; names must be registered providers. A provider is configured only when it has models. Roles `precheck` (defaults to `implementer`), `architect`, `implementer`, `reviewer` must all be in `allowedModels` (IDs `^(?!-)[A-Za-z0-9._:/-]+$`). `env`: uppercase names, never `SLACK_*`, and never `GH_TOKEN`/`GITHUB_TOKEN` when the profile sets `forbidRuntimeTokenEnv`. `runtime` (optional, must be configured) and `runtimePriority` (unique registered names, default `claude, codex, gemini, opencode`; configured providers not listed are appended). At least one runtime is required. |
| Limits | `timeoutMs` default 1800000 (1000 to 86400000); `maxRepairRounds` default 2 (0 to 3); `statusIntervalMs` default 300000 (60000 to 86400000); `allowNetwork` required boolean (false blocks publication, GitHub metadata lookups and the fetch). |
| Tools and skill | `pythonPath` (`python3`), `ghPath` (`gh`); `skillPath` defaults to the profile's `defaultSkillPath` and must contain `SKILL.md` and `scripts/git_guard.py`. |
| GitHub | `githubTokenFile` (rejected if the profile has no `tokenFile`, required if `requireTokenFile`); `githubAuth` `user` (default) or `app` (must be in the profile's `modes`; `app` requires `githubTokenFile`, installation tokens expire after one hour; setting `githubAuth` at all is rejected by profiles with neither a token file nor `app`); `forwardGitHubAuth: true` is incompatible with `githubTokenFile`. |
| Routing | `repositoryRouting.mode` `channel` or `aliases` (default from the presence of `repositories`; `aliases` and a `repositories` map are rejected when the profile's `routing.aliases` is false). `allowedOwners` (valid GitHub owner names), `channelOwners` (channel ID to owner; the owner must be in `allowedOwners` when that is non-empty), `cloneRoot` (default `<stateDir>/repositories`; may not be the filesystem root, home, skill path, state dir or config dir), `localRoot` (profile-gated, must be an existing directory, stored as its real path). In aliases mode every `repositories.<alias>` needs an existing `path`, valid `base`, `baseBranch`, `remote` and `github` (`owner/name`); a task branch (`fix-code/*` other than `fix-code/base`) cannot be the base. In channel mode `repositories` is cleared. |
| State | `stateDir` (default `./state`). |

`worktreesRoot` (worktree location, default `~/workspace/worktrees`), `maxOutputBytes` and `maxFinalTextChars` are read by `git.js`/`runner.js` without validation or documentation elsewhere.

**State directory.** `stateDir` (mode 0700) holds `bridge.sqlite` (plus WAL files) and `artifacts/<task>/<job>/` with `precheck.json`, `plan.txt`, `implementation-<n>.txt`, `diff-<n>.patch`, `review-<n>.json`, `calibration.json`, `pull-request.md` or `pull-request-update.md`, Gemini's `gemini-policy-*.toml` and `runner-<uuid>.json` (session IDs for audit and for the resume command in failure replies); all files are 0600. Managed clones default to `<stateDir>/repositories`. Worktrees live outside the state directory, beside the other task worktrees, and the backing repository must be kept while its worktrees are in use.

**Operator CLI (`cli.js`).** `init | doctor | start | status | outbox [retry <id> --confirmed-not-delivered]`, with `--config <path>` and `--runtime <name>` (start, doctor). `doctor` makes no Slack or model calls and prints JSON checks (skill, Git helper, per-provider `--version`/login, at least one usable provider, default runtime, token file, `gh` auth or installation access, aliases, Slack token shapes); it exits 1 if a required check fails. `start` needs `SLACK_BOT_TOKEN` (`xoxb-`) and `SLACK_APP_TOKEN` (`xapp-`), verifies via `auth.test` that the bot belongs to `teamId`, and logs Slack SDK messages through a redacting logger.

### Security boundaries

- This is a tool for trusted users of a coding account, not a multi-tenant sandbox. Allowlists (team, users, channels, operators, owners) come from local configuration, never from Slack text.
- Slack requests supply only the task: not an executable, working directory, shell flags, recipient, owner or arbitrary repository. Output cannot choose its reply thread; replies use coordinates stored with the task. `repo=<alias>` works only in aliases mode.
- Provider CLIs get an environment allowlist and never receive Slack tokens; the GitHub token reaches only `gh`/`git` spawned by the bridge. Credentials in errors and logs pass through `redactSecrets`.
- Codex `workspace-write` allows writes to the linked Git common directory so commits work; Git prohibitions are instructions plus checkpoint detection, not an OS-enforced denial; Claude's tool settings give no filesystem or network isolation here; other processes under the same OS account may read accessible credential files. Use dedicated accounts or containers for stronger boundaries.
- Failures preserve branches, worktrees and evidence; nothing is deleted automatically. Remote effects (push, PR) cannot be committed atomically with SQLite, so a retry after a publication failure should first inspect the branch and PR; PR lookup prevents ordinary duplicates.

### Adding a variant

1. Copy the closest variant (without `node_modules`), rename it and change `src/profile.js` (`id`, config directory, env var, `github` and `routing` flags).
2. Add its config example, `.env.example`, Slack manifest, README and profile-rejection tests, then run `npm ci` (it needs `../slack-bridge-core` beside it).
3. Add it to the CI `bridge` matrix (`.github/workflows/ci.yml`), the root README and the profile table in this chapter.

Tests: `npm test` (`node --test test/*.test.js`) and `npm run check` (`node --check` over `src/` and `src/providers/`, `bash -n` over the deploy scripts). Core tests are slow because many create disposable Git repositories and fake runners.

### Relevant files

- [bridge.js](bridge/slack-bridge-core/src/bridge.js): intake, authorization, queue worker, phases, mode and review rules, recovery, replies, outbox delivery
- [cli.js](bridge/slack-bridge-core/src/cli.js): `runCli`, `init`/`doctor`/`start`/`status`/`outbox`, lease and shutdown
- [config.js](bridge/slack-bridge-core/src/config.js): profile validation, config loading and validation, model and runtime selection
- [errors.js](bridge/slack-bridge-core/src/errors.js): `RunnerError`, secret redaction, short error details
- [git.js](bridge/slack-bridge-core/src/git.js): command spawner, GitHub token injection, worktree preparation, PR publication
- [protocol.js](bridge/slack-bridge-core/src/protocol.js): command grammar, option parsing, output escaping
- [repository-router.js](bridge/slack-bridge-core/src/repository-router.js): channel-to-repository resolution, local and managed checkouts
- [runner.js](bridge/slack-bridge-core/src/runner.js): provider CLI execution, environment allowlist, limits, process-group cancel
- [store.js](bridge/slack-bridge-core/src/store.js): SQLite queue, tasks, jobs, outbox, instance lease
- [providers/index.js](bridge/slack-bridge-core/src/providers/index.js): provider registry and default priority
- [providers/claude.js](bridge/slack-bridge-core/src/providers/claude.js): Claude Code adapter
- [providers/codex.js](bridge/slack-bridge-core/src/providers/codex.js): Codex adapter
- [providers/gemini.js](bridge/slack-bridge-core/src/providers/gemini.js): Gemini CLI adapter and policy file
- [providers/opencode.js](bridge/slack-bridge-core/src/providers/opencode.js): opencode adapter and permission rules
- [package.json](bridge/slack-bridge-core/package.json): exports, engines, `test` and `check` scripts
- [test/](bridge/slack-bridge-core/test): core tests (`bridge`, `protocol`, `store`, `runner`, `providers`, `git`, `github-auth`, `repository-router`, `profile`, `errors`, `deploy`); for example [providers.test.js](bridge/slack-bridge-core/test/providers.test.js) asserts that no approval-bypass flag is ever passed

## Slack bridge variant: personal

### Purpose

The personal variant runs the bridge on your own Mac or workstation. GitHub access uses your signed-in `gh` login, so pull requests come from your account. It is a thin package over [Slack bridge core](#slack-bridge-core): all task flow, queue, runner and Git logic lives in the core, and the variant only supplies a profile and the Slack SDK classes.

### Profile

[profile.js](bridge/slack-fix-code-personal-bridge/src/profile.js) exports a frozen object that the core validates when `createConfigApi(profile)` is called (see [core and variant profiles](#core-and-variant-profiles)).

| Field | Value |
| --- | --- |
| `id` | `personal-local` |
| `configDirName` / `configEnvVar` | `fix-code-bridge` / `FIX_CODE_CONFIG` |
| `defaultSkillPath` | the repository's `skills/fix-code`, so the bridge never runs a stale private copy |
| `github` | `modes: ['user']`, `tokenFile: false`, `requireTokenFile: false`, `forbidRuntimeTokenEnv: false` |
| `routing` | `localRoot: true`, `aliases: true` |

### Behavior and configuration differences

- Config lookup is `--config`, then `FIX_CODE_CONFIG`, then `./config.json`, then `$XDG_CONFIG_HOME` (or `~/.config`) `/fix-code-bridge/config.json`. A `.env` beside the config is loaded without overriding variables already set.
- `githubTokenFile` and `githubAuth` are rejected at load: the profile has no token file and a single GitHub mode, so the only identity is the `gh` login. `GH_TOKEN` and `GITHUB_TOKEN` stay available to runtimes (`forbidRuntimeTokenEnv` is false) when listed under `runtimes.<name>.env`.
- Both routing modes work: `channel` (managed clones under `repositoryRouting.cloneRoot`, optionally reusing checkouts under `repositoryRouting.localRoot`) and `aliases` (the `repositories` map). See [repository routing](#repository-routing).
- The example config sets `stateDir` and `cloneRoot` under `./state`, `localRoot` to `~/workspace`, `allowNetwork: true`, `timeoutMs` 1800000, `maxRepairRounds` 2, and `runtimes` for `claude`, `codex`, `gemini` and `opencode` with per-role models and allowlists.

### Interfaces

- [config.js](bridge/slack-fix-code-personal-bridge/src/config.js) is a shim: it binds the core's `createConfigApi` to the profile and exports `configHome`, `findConfig`, `loadConfig`, `defaultSkill`, plus the core's `resolveModels`, `selectDefaultRuntime` and `loadEnvBeside`. Tests import it.
- [cli.js](bridge/slack-fix-code-personal-bridge/src/cli.js) is the executable entry point: it passes `SocketModeClient` (`@slack/socket-mode`) and `WebClient` (`@slack/web-api`) to the core's `runCli(profile, sdk)`, so the core never imports the Slack SDK. The subcommands come from the core: `init`, `doctor`, `start`, `status`, `outbox` and `outbox retry <id> --confirmed-not-delivered`, with `--config <path>` and `--runtime <name>`. `init` copies `config.example.json` and `.env.example` into the config home (mode `0600`, existing files preserved).
- npm scripts in [package.json](bridge/slack-fix-code-personal-bridge/package.json): `start`, `doctor`, `test` (`node --test test/*.test.js`) and `check` (`node --check` on `src/*.js` plus an import of `slack-bridge-core/cli.js`).
- Slack app: [slack-app-manifest.json](bridge/slack-fix-code-personal-bridge/slack-app-manifest.json) defines the app "Fix Code" with Socket Mode on, bot scopes `app_mentions:read`, `chat:write`, `channels:read`, `groups:read`, the `app_mention` bot event, and token rotation and org deploy off.

### Data read and written

Reads `config.json`, `.env` (variables `SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN`, see [.env.example](bridge/slack-fix-code-personal-bridge/.env.example)) and the `fix-code` skill. Writes `bridge.sqlite`, artifacts and managed clones under `stateDir`, and worktrees under `worktreesRoot` (default `~/workspace/worktrees`). Directories are created with mode `0700`; see [configuration](#configuration).

### Dependencies

`slack-bridge-core` (`file:../slack-bridge-core`), `@slack/socket-mode` `^2.0.0`, `@slack/web-api` `^7.0.0`; Node.js `>=22.13.0`. Requires `gh` on the host.

### Relevant files

- [profile.js](bridge/slack-fix-code-personal-bridge/src/profile.js): profile values
- [config.js](bridge/slack-fix-code-personal-bridge/src/config.js): config API bound to the profile
- [cli.js](bridge/slack-fix-code-personal-bridge/src/cli.js): entry point
- [package.json](bridge/slack-fix-code-personal-bridge/package.json): scripts and dependencies
- [config.example.json](bridge/slack-fix-code-personal-bridge/config.example.json): template copied by `init`
- [.env.example](bridge/slack-fix-code-personal-bridge/.env.example): Slack token placeholders
- [slack-app-manifest.json](bridge/slack-fix-code-personal-bridge/slack-app-manifest.json): Slack app definition
- [config.test.js](bridge/slack-fix-code-personal-bridge/test/config.test.js): config loading, lookup order, token-file rejection
- [README.md](bridge/slack-fix-code-personal-bridge/README.md): setup and usage

## Slack bridge variant: personal cloud

### Purpose

The personal cloud variant runs the same bridge unattended on a cloud VM. It acts as your GitHub identity through a token file and uses your model credentials, so runs continue while your laptop is off. It works only on managed clones.

### Profile

[profile.js](bridge/slack-fix-code-personal-cloud-bridge/src/profile.js):

| Field | Value |
| --- | --- |
| `id` | `personal-cloud` |
| `configDirName` / `configEnvVar` | `fix-code-personal-cloud-bridge` / `FIX_CODE_PERSONAL_CLOUD_CONFIG` |
| `github` | `modes: ['user']`, `tokenFile: true`, `requireTokenFile: true`, `forbidRuntimeTokenEnv: true` |
| `routing` | `localRoot: false`, `aliases: false` |

### Behavior and configuration differences

- `githubTokenFile` is required: a config without it is rejected at load. The path is resolved relative to the config file. `githubAuth: "app"` is rejected (user mode only).
- `forbidRuntimeTokenEnv` makes config loading reject `GH_TOKEN` and `GITHUB_TOKEN` in any `runtimes.<name>.env`. At run time, with a token file set, `commandEnv` in [git.js](bridge/slack-bridge-core/src/git.js) drops both variables from the child environment and sets `GH_TOKEN` from the file only for `gh` and `git`; runtimes, the Python Git helper and other subprocesses get none. The file is read on every spawn and must be a regular, non-empty file with exactly one token; in user mode there is no age limit.
- Local checkouts are unsupported: `repositoryRouting.mode: "aliases"`, a `repositories` map and `repositoryRouting.localRoot` are rejected, so only `channel` routing with managed clones applies.
- Example config: `stateDir` `/var/lib/slack-fix-code-personal-cloud-bridge`, `githubTokenFile` under `/run/fix-code-secrets/slack-fix-code-personal-cloud-bridge/gh-token`, `cloneRoot` under the state directory, and `runtimes.claude.env` and `runtimes.codex.env` forwarding `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` (these are also forwarded by the providers' built-in variable lists). Secrets reach the service through the systemd environment, not a `.env` file; see [cloud deployment](#cloud-deployment).
- `doctor` additionally checks the token file and runs `gh auth status` with the injected token.

### Interfaces

- [config.js](bridge/slack-fix-code-personal-cloud-bridge/src/config.js) and [cli.js](bridge/slack-fix-code-personal-cloud-bridge/src/cli.js) are identical in shape to the personal variant (config API shim; `runCli` wiring with the Slack SDK). Subcommands: `init`, `doctor`, `start`, `status`, `outbox [retry <id> --confirmed-not-delivered]`.
- npm scripts: as in the personal variant; `check` also runs `bash -n scripts/azure-up.sh`.
- Slack app manifest: app name "Fix Code (Cloud)", same scopes, event and Socket Mode settings as the other variants.
- [scripts/azure-up.sh](bridge/slack-fix-code-personal-cloud-bridge/scripts/azure-up.sh) provisions the whole Azure deployment (below).

### scripts/azure-up.sh

One-command Azure setup for this variant (Bash 3.2 compatible, safe to rerun). Flags: `--config`, `--bridge-config`, `--slack-env`, `--skip-secrets`, `--print-config`, `--dry-run`, `--yes-i-understand`.

- **Inputs:** optional `scripts/azure.env` (gitignored; parsed as `KEY=value` without evaluation, environment wins, secrets rejected). Names in [azure.env.example](bridge/slack-fix-code-personal-cloud-bridge/scripts/azure.env.example): `AZ_SUBSCRIPTION`, `LOCATION` (default `swedencentral`), `RESOURCE_GROUP`, `VM_NAME`, `VM_SIZE` (default `Standard_B2s`), `KEY_VAULT`, `REPO_URL`, `GITHUB_OWNERS`, `GIT_USER_NAME`, `GIT_USER_EMAIL`, `FOUNDRY_RESOURCE_ID`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL`, `INSTALL_CLAUDE_CLI`. Secrets come from the environment (`GITHUB_PAT`, `ANTHROPIC_API_KEY`; the PAT is prompted for with hidden input when unset) and from the local personal bridge's `.env` (`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`).
- **Config rendering:** it copies Slack IDs and limits (`teamId`, `allowedUsers`, `allowedChannels`, `operators`, `timeoutMs`, `maxRepairRounds`, `statusIntervalMs`, `repositoryRouting.allowedOwners` and `channelOwners`) from the local personal bridge's `config.json` into this variant's `config.example.json`, fills `allowedOwners` from `GITHUB_OWNERS` or the `gh` login, refuses leftover placeholders, and validates the result with the core's `createConfigApi(profile).loadConfig`.
- **Steps:** preflight (read-only: account, VM size and quota, existing resources, soft-deleted vault), plan with cost estimate and a double confirmation (`y`, then the resource group name); tagged resource group; RBAC Key Vault, on which the operator is granted `Key Vault Secrets Officer` to write the secrets; secrets `slack-bot-token`, `slack-app-token`, `github-pat` and optional `anthropic-api-key` piped to `az` (never on argv); an outbound-only Ubuntu VM with a system-assigned identity and the shared cloud-init (`--nsg-rule NONE`); role `Key Vault Secrets User` for the VM (and `Cognitive Services User` when `FOUNDRY_RESOURCE_ID` is set); wait for cloud-init; one `az vm run-command` script that writes `/etc/<variant>/{config.json,deploy.env,bridge.env}` (root:fixcode `0640`), sets the git identity, optionally installs the Claude CLI, enables and restarts `fix-code-bridge@<variant>` and polls until active.
- `GIT_USER_NAME` and `GIT_USER_EMAIL` default from `gh api user` (name, else login; email `<id>+<login>@users.noreply.github.com`).
- `deploy.env` gets `AZURE_KEY_VAULT`, `FIX_CODE_SECRET_PROVIDER=azure` and `REQUIRED_SECRETS="github-pat"`; `bridge.env` gets the Foundry variables when `FOUNDRY_RESOURCE_ID` is set.
- Relation to [cloud deployment](#cloud-deployment): it reuses `cloud-init/fix-code-bridge.yaml`, the systemd unit and `fetch-secrets.sh`, but does its own provisioning rather than calling `azure/provision.sh`.
- Test: [azure-up.test.js](bridge/slack-fix-code-personal-cloud-bridge/test/azure-up.test.js) runs the script against a fake `az`, `git` and `gh`: syntax and executable bit, `--print-config` output, rejection of an invalid local config and of secrets in the settings file, `--dry-run` only reading and never printing tokens, and a missing bot token failing before any Azure call.

### Data read and written

Reads the token file, `config.json`, and the secrets from the systemd environment. Writes state, clones and the service user's `HOME` under `/var/lib/slack-fix-code-personal-cloud-bridge` when deployed; worktrees go under `worktreesRoot` (default `~/workspace/worktrees`, relative to that `HOME`). `azure-up.sh` reads the local personal bridge files and writes Azure resources and the VM files above.

### Dependencies

Same packages as the personal variant. `azure-up.sh` needs `az`, `gh`, `git`, `python3` and `node` locally. Deployment uses the [cloud deployment](#cloud-deployment) files.

### Relevant files

- [profile.js](bridge/slack-fix-code-personal-cloud-bridge/src/profile.js): profile values
- [config.js](bridge/slack-fix-code-personal-cloud-bridge/src/config.js): config API bound to the profile
- [cli.js](bridge/slack-fix-code-personal-cloud-bridge/src/cli.js): entry point
- [package.json](bridge/slack-fix-code-personal-cloud-bridge/package.json): scripts and dependencies
- [config.example.json](bridge/slack-fix-code-personal-cloud-bridge/config.example.json): deployed-layout template
- [.env.example](bridge/slack-fix-code-personal-cloud-bridge/.env.example): Slack token placeholders
- [slack-app-manifest.json](bridge/slack-fix-code-personal-cloud-bridge/slack-app-manifest.json): Slack app definition
- [scripts/azure-up.sh](bridge/slack-fix-code-personal-cloud-bridge/scripts/azure-up.sh): one-command Azure setup
- [scripts/azure.env.example](bridge/slack-fix-code-personal-cloud-bridge/scripts/azure.env.example): optional settings
- [config.test.js](bridge/slack-fix-code-personal-cloud-bridge/test/config.test.js): profile, required token file, rejected routing and token env
- [cli-doctor.test.js](bridge/slack-fix-code-personal-cloud-bridge/test/cli-doctor.test.js): `doctor` with a token file
- [azure-up.test.js](bridge/slack-fix-code-personal-cloud-bridge/test/azure-up.test.js): `azure-up.sh` against fakes
- [README.md](bridge/slack-fix-code-personal-cloud-bridge/README.md): setup and usage

## Slack bridge variant: company

### Purpose

The company variant runs the bridge on a company-owned host. GitHub access can use a GitHub App installation token read from a file, and Claude can run through Vertex AI or Microsoft Foundry using the host's identity, so no personal login or model API key is needed.

### Profile

[profile.js](bridge/slack-fix-code-company-bridge/src/profile.js):

| Field | Value |
| --- | --- |
| `id` | `company` |
| `configDirName` / `configEnvVar` | `fix-code-company-bridge` / `FIX_CODE_COMPANY_CONFIG` |
| `github` | `modes: ['user', 'app']`, `tokenFile: true`, `requireTokenFile: false`, `forbidRuntimeTokenEnv: true` |
| `routing` | `localRoot: true`, `aliases: true` |

### Behavior and configuration differences

GitHub App mode (`githubAuth: "app"`), as enforced by the code:

- Config load requires `githubTokenFile` in app mode and rejects `forwardGitHubAuth: true` together with any token file. In user mode the token file is optional (a personal access token) and has no age check.
- [git.js](bridge/slack-bridge-core/src/git.js) `readGitHubToken` reads the file on every `gh`/`git` spawn (so a refreshed token needs no restart): it must exist, be a regular file and hold exactly one non-empty token. In app mode a file whose mtime is older than 60 minutes fails the spawn; errors name the path, never the token. `GH_TOKEN` and `GITHUB_TOKEN` from the environment are discarded; only `gh` and `git` receive a token.
- `doctor` fails the `GitHub token file` check once the file is older than 55 minutes (headroom before the 60-minute limit), then runs `gh api /installation/repositories?per_page=1` as the `GitHub App installation access` check. In user mode it runs `gh auth status` instead.
- Installation membership: in app mode channel routing lists `/installation/repositories` instead of `/user/repos`, and when a job is prepared [repository-router.js](bridge/slack-bridge-core/src/repository-router.js) re-checks that the bound repository id is still in the installation, failing with "no longer included in the GitHub App installation" otherwise. Archived, disabled, identity and default-branch checks are unchanged (see [repository routing](#repository-routing)).
- Not enforced by code, only README setup advice: minting the token (a root-run timer that writes the file atomically), App permissions, `gh auth setup-git`, the commit identity `<app-slug>[bot]`, and the `GITHUB_TOKEN_SOURCE=external` setting that tells [fetch-secrets.sh](bridge/slack-bridge-core/deploy/bin/fetch-secrets.sh) not to write `gh-token` (see [cloud deployment](#cloud-deployment)). The repository contains no token timer.

Claude via Vertex AI or Microsoft Foundry:

- The bridge has no Vertex or Foundry code. The mechanism is environment forwarding: a runtime child receives only a fixed common set, the provider's own variables (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` for Claude) and the names listed in `runtimes.<name>.env` (built in [runner.js](bridge/slack-bridge-core/src/runner.js)). `runtimes.claude.env` in the example lists `CLAUDE_CODE_USE_VERTEX`, `ANTHROPIC_VERTEX_PROJECT_ID`, `CLOUD_ML_REGION`, `CLAUDE_CODE_USE_FOUNDRY`, `ANTHROPIC_FOUNDRY_RESOURCE`, `AZURE_CLIENT_ID` and `ANTHROPIC_DEFAULT_OPUS_MODEL`, `..._SONNET_MODEL`, `..._HAIKU_MODEL`. The values live in the service environment (for example systemd `EnvironmentFile`), not in `config.json`.
- Config load validates only the shape of `env` entries: uppercase names, no `SLACK_*`, and (because `forbidRuntimeTokenEnv` is true) no `GH_TOKEN` or `GITHUB_TOKEN`.
- The Claude provider ([providers/claude.js](bridge/slack-bridge-core/src/providers/claude.js)) is unaware of the cloud; `doctor` only runs `claude --version`. Credentials come from the host identity (Application Default Credentials or Entra ID); the model pins, role grants and the advice not to set key files are README guidance, not checked.

Other differences: both routing modes work, and the example config sets `githubAuth: "app"`, `githubTokenFile` `/run/fix-code-bridge/gh-token`, and `allowedOwners` to a placeholder organization. The Slack app is named "Fix Code (Company)".

### Interfaces

Same `config.js` shim, `cli.js` wiring, subcommands (`init`, `doctor`, `start`, `status`, `outbox ...`) and npm scripts as the personal variant. Slack app manifest: "Fix Code (Company)", same scopes and event. Environment names in `.env.example`: `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`.

### Data read and written

Reads `config.json`, `.env`, the token file (each `gh`/`git` spawn) and the Vertex/Foundry variables from the process environment. Writes `bridge.sqlite`, artifacts and managed clones under `stateDir`, and worktrees under `worktreesRoot` (default `~/workspace/worktrees`).

### Dependencies

Same packages as the personal variant; `gh` and `git` for app-token Git access; a cloud model provider reachable from the host.

### Relevant files

- [profile.js](bridge/slack-fix-code-company-bridge/src/profile.js): profile values
- [config.js](bridge/slack-fix-code-company-bridge/src/config.js): config API bound to the profile
- [cli.js](bridge/slack-fix-code-company-bridge/src/cli.js): entry point
- [package.json](bridge/slack-fix-code-company-bridge/package.json): scripts and dependencies
- [config.example.json](bridge/slack-fix-code-company-bridge/config.example.json): app-mode and cloud-env template
- [.env.example](bridge/slack-fix-code-company-bridge/.env.example): Slack token placeholders
- [slack-app-manifest.json](bridge/slack-fix-code-company-bridge/slack-app-manifest.json): Slack app definition
- [config.test.js](bridge/slack-fix-code-company-bridge/test/config.test.js): config loading, app-mode rules
- [cli-doctor.test.js](bridge/slack-fix-code-company-bridge/test/cli-doctor.test.js): stale and fresh app token in `doctor`
- [README.md](bridge/slack-fix-code-company-bridge/README.md): setup and usage

## Cloud deployment

### Purpose

Files under [bridge/slack-bridge-core/deploy/](bridge/slack-bridge-core/deploy/README.md) run a bridge variant as a systemd service on a Linux VM, with secrets fetched from a cloud secret store. They are variant-agnostic: the instance name selects the variant. Azure is the worked example; AWS, GCP and a plain VM are covered by the deploy README, which holds all step-by-step procedures: [deploy/README.md](bridge/slack-bridge-core/deploy/README.md).

### Interfaces and behavior

- **Systemd template** [fix-code-bridge@.service](bridge/slack-bridge-core/deploy/systemd/fix-code-bridge@.service): the instance name `%i` is the variant directory (the cloud-oriented variants, `slack-fix-code-personal-cloud-bridge` or `slack-fix-code-company-bridge`). It runs as user `fixcode` in `/opt/fix-code/bridge/%i`, with `HOME=/var/lib/%i`, reads optional `EnvironmentFile`s `/etc/%i/bridge.env` (non-secret settings) and `/run/fix-code-secrets/%i/secrets.env` (fetched secrets), runs `fetch-secrets.sh %i` as root (`ExecStartPre=+`, under `env -i` so nothing from the service user's environment reaches root), then `node src/cli.js start --config /etc/%i/config.json`. `Restart=on-failure`, `StateDirectory=%i` (`0700`), plus hardening (`NoNewPrivileges`, `ProtectSystem=full`, `ProtectHome`, `PrivateTmp`, kernel and cgroup protections).
- **Secret fetcher** [fetch-secrets.sh](bridge/slack-bridge-core/deploy/bin/fetch-secrets.sh) `<variant> [--provider azure|aws|gcp|none] [--dry-run]`. Settings come from `/etc/<variant>/deploy.env`, which as root must be root-owned and not group/world-writable: `FIX_CODE_SECRET_PROVIDER` (default `azure`; the `--provider` flag wins, and as root the caller's environment is ignored), `AZURE_KEY_VAULT`, `AWS_SECRET_PREFIX`, `GCP_PROJECT`, `REQUIRED_SECRETS` (extra names from `github-pat`, `anthropic-api-key`) and `GITHUB_TOKEN_SOURCE=external` (company: a timer owns `gh-token`; never fetched or written, and incompatible with a required `github-pat`).
  - Secrets: `slack-bot-token` and `slack-app-token` are always required; `anthropic-api-key` and `github-pat` are optional unless listed. A secret counts as absent only on a confirmed not-found error from the CLI; any other failure aborts and leaves existing files untouched. Azure uses `az login --identity` and Key Vault; AWS Secrets Manager and GCP Secret Manager use the host role.
  - Outputs under `/run/fix-code-secrets/<variant>/` (tmpfs, root-controlled directories, files replaced atomically each start): `secrets.env` (`root:root 0600`: `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, optional `ANTHROPIC_API_KEY`) and `gh-token` (`root:fixcode 0640`, from `github-pat`; removed when the secret is confirmed absent).
  - Safety: re-executes itself under a clean environment as root, refuses symlinked or foreign-owned directories, and runs the cloud CLIs with a root-only `HOME` (`/var/lib/fix-code-secrets`) and scrubbed environment so planted CLI config in the service user's `HOME` cannot execute as root.
- **cloud-init** [fix-code-bridge.yaml](bridge/slack-bridge-core/deploy/cloud-init/fix-code-bridge.yaml): Ubuntu 24.04 template with placeholders `REPO_URL` and `VARIANT` (substituted with `sed`). It installs git, Python, `gh`, Node.js 22 and the Azure CLI, creates the `fixcode` system user, writes placeholder `/etc/VARIANT/{config.json,bridge.env,deploy.env}` (`root:fixcode 0640`) and a service-user `.gitconfig` with `gh` as credential helper and placeholder identity, clones the repository to `/opt/fix-code`, runs `npm ci --omit=dev` in the variant, installs the unit and reloads systemd. The service is not enabled or started.
- **Azure provisioning** [provision.sh](bridge/slack-bridge-core/deploy/azure/provision.sh) `--variant <dir> [--resource-group] [--location] [--name] [--vault] [--foundry-resource-id] [--repo-url] [--dry-run]`: validates all names, renders the cloud-init, then creates a resource group, an RBAC Key Vault and an outbound-only `Ubuntu2404` `Standard_B2s` VM with a system-assigned identity (`--nsg-rule NONE`; Socket Mode needs no inbound traffic), and grants the VM `Key Vault Secrets User` (and `Cognitive Services User` for a Foundry resource id). It prints the manual next steps (store secrets, edit config, enable the unit) rather than doing them.

### Relation to variants

- Personal cloud: `deploy.env` sets `REQUIRED_SECRETS="github-pat"`, so the token file is rewritten from the secret on every start. [scripts/azure-up.sh](bridge/slack-fix-code-personal-cloud-bridge/scripts/azure-up.sh) automates the whole flow (provisioning, secrets, config files, service start; see [its section](#slack-bridge-variant-personal-cloud)) using the same cloud-init, unit and fetcher, but not `provision.sh`; its defaults differ (location, resource group, VM name).
- Company: set `GITHUB_TOKEN_SOURCE=external` and keep `githubTokenFile` on a timer-owned path such as `/run/fix-code-bridge/gh-token`; Vertex/Foundry variables go in `bridge.env` and must be listed in `runtimes.claude.env` (see [company variant](#slack-bridge-variant-company)).

### Data read and written

Reads cloud secret stores and `/etc/<variant>/deploy.env`; writes `/run/fix-code-secrets/<variant>/{secrets.env,gh-token}`, `/etc/<variant>/*`, `/var/lib/<variant>` (state and `HOME`) and Azure resources.

### Dependencies

Linux with systemd, `bash`, and the `az`, `aws` or `gcloud` CLI for the chosen secret provider; the bridge variant under `/opt/fix-code`.

### Tests

[deploy.test.js](bridge/slack-bridge-core/test/deploy.test.js) is offline: fake `az`, `aws` and `gcloud` on `PATH` act as a tripwire for dry runs. It checks `bash -n` on every deploy script, `provision.sh` dry-run output and input rejection, `fetch-secrets.sh` dry runs and file modes, provider selection, required and optional secret handling, not-found detection, scrubbed CLI `HOME`, `GITHUB_TOKEN_SOURCE=external`, `REQUIRED_SECRETS` without glob expansion, and static checks of the unit and cloud-init. Privileged fetch tests are skipped when run as root.

### Relevant files

- [README.md](bridge/slack-bridge-core/deploy/README.md): step-by-step deployment guide
- [fix-code-bridge@.service](bridge/slack-bridge-core/deploy/systemd/fix-code-bridge@.service): systemd template
- [fix-code-bridge.yaml](bridge/slack-bridge-core/deploy/cloud-init/fix-code-bridge.yaml): VM bootstrap
- [provision.sh](bridge/slack-bridge-core/deploy/azure/provision.sh): Azure VM, vault and roles
- [fetch-secrets.sh](bridge/slack-bridge-core/deploy/bin/fetch-secrets.sh): secret fetcher
- [deploy.test.js](bridge/slack-bridge-core/test/deploy.test.js): deploy tests
- [scripts/azure-up.sh](bridge/slack-fix-code-personal-cloud-bridge/scripts/azure-up.sh): personal cloud one-command setup

## Scripts

Helper scripts in [scripts/](scripts) install the skills, validate them, and manage fix-code worktrees and open pull requests. The two worktree and PR scripts are also linked into `$WORKSPACE` by the installer. The scripts have no shared code; all are standard-library Python or Bash.

### install-skills.py

**Purpose.** Makes the skills in this checkout available to Codex and Claude Code, and installs the two helper scripts into the workspace.

**Behavior and important logic.**
- Sources are the direct subfolders of `skills/` that contain a `SKILL.md`, sorted by name; a missing `skills/` folder or no skill folders is an error.
- Targets: `~/.agents/skills` for Codex (the older `~/.codex/skills` is no longer used) and `~/.claude/skills` for Claude Code, the latter only when the `claude` command is on `PATH` or `~/.claude` exists (otherwise a notice is printed). Duplicate targets after resolving symlinks are installed once.
- Each skill is installed as `<target>/<skill-name>`. By default the destination is an absolute symlink to the skill folder in this checkout, so edits are live; with `--copy` it is a frozen copy (`copytree` with symlinks preserved). An existing file, folder, or stale link of the same name is replaced; unrelated entries in the target are left alone.
- Replacement is staged: the new link or copy is created under a hidden `.<name>.staging-<uuid>` name, the existing destination is renamed to `.<name>.backup-<uuid>`, the staged item is renamed into place, and the backup is removed. On failure the backup is restored and the staging item removed. In link mode a destination that already points at the right source is reported as "Already linked" and not touched, so reruns are idempotent; copy mode always replaces.
- Scripts: `scripts/clean-worktrees.sh` goes to `$WORKSPACE/worktrees/clean-worktrees.sh` and `scripts/open-prs.sh` to `$WORKSPACE/open-prs.sh`, with the same link or copy rules. `$WORKSPACE` defaults to `~/workspace`.

**Interfaces.** `install-skills.py [--dry-run] [--copy]`. `--dry-run` prints `Would link|copy ...` lines and changes nothing. Environment: `WORKSPACE`. Exit code 0 on success, 1 on an `OSError` or `RuntimeError` (message `install-skills: ...` on stderr).

**Data read and written.** Reads the `skills/` and `scripts/` folders of the checkout the script lives in (so it must be run from the main checkout, not a worktree, for links to stay valid). Writes symlinks or copies under `~/.agents/skills`, `~/.claude/skills`, and `$WORKSPACE`, plus transient hidden staging and backup entries.

**Dependencies.** Python 3 standard library only.

**Relevant files.** [install-skills.py](scripts/install-skills.py); [test_install_skills.py](scripts/test_install_skills.py): tests for default linking, replacing copies and stale links, idempotence, unrelated skills, `--copy`, and `--dry-run` against a temporary home and workspace.

### validate-skills.sh

**Purpose.** Checks the frontmatter of every skill in `skills/`.

**Behavior and important logic.**
- Locates Codex's `skill-creator` validator at `${CODEX_HOME:-~/.codex}/skills/.system/skill-creator/scripts/quick_validate.py`. If that file is missing the script stops with exit code 2, even when the Ruby fallback below could have run.
- For each `skills/*/` folder with a `SKILL.md`: if `python3` can import `yaml`, it runs the Codex validator on the folder; otherwise, if `ruby` exists, it runs an inline Ruby check; otherwise it fails with exit code 2 ("Need PyYAML ... or Ruby").
- The Ruby fallback requires a leading `---` YAML frontmatter mapping, `name` equal to the folder name, a non-empty string `description` of at most 1024 characters, no keys outside `name`, `description`, `license`, `allowed-tools`, `metadata`, and no `[TODO:` marker; it prints `<name>: frontmatter PASS`.
- A failing check aborts the script (`set -e`). Exit code 1 when no skills are found.

**Interfaces.** No arguments. Environment: `CODEX_HOME`. Exit codes: 0 pass, 1 no skills or a failed Ruby check, 2 missing validator or missing PyYAML and Ruby.

**Data read and written.** Reads `skills/*/SKILL.md`; writes nothing.

**Dependencies.** Bash, the Codex validator file, and Python with PyYAML or Ruby. Not run in CI (see [Build, test and CI](#build-test-and-ci)).

**Relevant files.** [validate-skills.sh](scripts/validate-skills.sh).

### clean-worktrees.sh

**Purpose.** Removes fix-code worktrees (and optionally their branches) under `$WORKSPACE/worktrees`, showing each entry's state first.

**Behavior and important logic.**
- Layout: `ROOT=${WORKSPACE:-~/workspace}/worktrees`. A repository folder `ROOT/<repo>/` holds worktrees directly (recognized by a `.git` file) or task folders (`<repo>/<task>/<worktree>/`) that group the task and unit worktrees of one fix-code change; a task folder is one selectable entry.
- Selection: repositories are chosen with `fzf`, or a numbered prompt when fzf or a terminal is missing. Entries are then picked with `fzf` (all preselected); without fzf, or with `-a`, all entries are used. Each entry shows branch, dirty/unpushed/no-upstream flags, added and last-changed dates, and disk usage.
- Mode: remove worktrees and their branches, or directories only (`-k`); `-y` implies removing branches; `-k` with `-r` is rejected (exit 1). A confirmation (`Proceed? [y/N]`) is skipped by `-y` or `-n`.
- Removal: `git worktree remove --force` (fallback `rm -rf`), then `git branch -D` unless branches are kept; with `-r` the remote upstream branch is also deleted if it still exists. A task folder is removed with `rm -rf` after its members, so leftover files go too; `git worktree prune` runs afterwards and empty repository folders are removed. Exit 1 if any removal failed.

**Interfaces.** `clean-worktrees.sh [options] [repo ...]` with `-k/--keep-branches`, `-r/--remote`, `-a/--all`, `-n/--dry-run` (every mutating command is printed as `[dry-run] ...` and nothing changes), `-y/--yes`, `-h/--help`. Environment: `WORKSPACE`, `TMPDIR`. Exit codes: 0 on success, nothing found, nothing selected, or abort; 1 on an unknown option, `-k` with `-r`, or removal errors.

**Data read and written.** Reads the worktree folders, their Git state, and sizes. Deletes worktree directories, task folders, local branches, optionally remote branches, and empty repository folders; writes only a temporary cache directory.

**Dependencies.** Bash, `git`; optional `fzf` (interactive terminal only); `awk`, `du`, `stat`, `date`.

**Relevant files.** [clean-worktrees.sh](scripts/clean-worktrees.sh); [test_clean_worktrees.py](scripts/test_clean_worktrees.py): non-interactive tests against a temporary `WORKSPACE` (dry run lists a task folder as one entry; task folder and branches are removed; `-k` still removes the folder; confirmation shows sizes; leftover files are removed).

### open-prs.sh

**Purpose.** Lists the open GitHub pull requests of every repository found under one or more folders.

**Behavior and important logic.**
- Discovery: for each folder (default: the current directory) it runs `find` for directories named `.git`, pruning `node_modules`. Linked worktrees have a `.git` file and are therefore not counted. A missing folder is skipped with a message.
- Only github.com remotes count; repositories are de-duplicated case-insensitively, so several checkouts of one remote are queried once.
- Listing: `gh pr list --repo <slug> --state open --limit 1000` per repository, eight in parallel; a failing repository is reported on stderr and the others continue. Output is grouped by repository and sorted by PR number; on a terminal each `PR#N` is an OSC 8 link, otherwise the URL is printed.

**Interfaces.** `open-prs.sh [-h|--help] [dir ...]`. Exit codes: 0 normally; 1 for an unknown option, when `gh` is not installed, or when `gh auth status` fails. No environment variables are read.

**Data read and written.** Reads Git remotes of the checkouts and PR lists from GitHub; writes nothing.

**Dependencies.** Bash, `git`, `find`, `xargs`, an authenticated `gh` CLI.

**Relevant files.** [open-prs.sh](scripts/open-prs.sh). It has no automated tests.

## Build, test and CI

There is no build step and no build artifacts: skills are Markdown plus small scripts, and the Slack bridge packages run directly from source with Node. Dependencies are installed with `npm ci` per bridge package. CI runs on GitHub Actions on `ubuntu-latest`.

### CI workflow

[ci.yml](.github/workflows/ci.yml) runs on pushes to `main`, pull requests, and manual dispatch, with read-only `contents` permission; runs of the same ref cancel each other (`concurrency: ci-<ref>`). Jobs:

| Job | What runs |
|---|---|
| `bridge` (matrix, `fail-fast: false`) | For each of `slack-bridge-core`, `slack-fix-code-personal-bridge`, `slack-fix-code-personal-cloud-bridge`, `slack-fix-code-company-bridge`: in `bridge/<package>`, Node 22 with npm cache, `npm ci`, `npm run check`, `npm test`. The whole repository is checked out so variants resolve `file:../slack-bridge-core`. |
| `git-guard` (named "fix-code git_guard") | Python 3.12: `test_git_guard.py` and `test_git_guard_units.py` in `skills/fix-code/scripts/`, then the eval harness tests in `skills/fix-code/evals/`: `test_sandbox.py`, `test_checks.py`, `test_grade.py`, `test_grade_policy.py`, `test_run.py`, `test_process.py`, `test_local.py`, `test_summarize.py`. |
| `plan-code` | Python 3.12: `test_pm.py`, `test_pm_stop.py`, `test_pm_review.py`, `test_profile_scan.py` in `skills/plan-code/scripts/`. |
| `install-skills` | Python 3.12: `scripts/test_install_skills.py` and `scripts/test_clean_worktrees.py`. |

`npm run check` differs per package. In the core it runs `node --check` on `src/*.js` and `src/providers/*.js` and `bash -n` on `deploy/bin/*.sh` and `deploy/azure/*.sh`. In each variant it runs `node --check` on `src/*.js` and verifies that `slack-bridge-core/cli.js` imports; the personal cloud variant also runs `bash -n scripts/azure-up.sh`. `npm test` is `node --test test/*.test.js` in every package. CI does not run [validate-skills.sh](scripts/validate-skills.sh), which needs a locally installed Codex validator.

### Evals workflow

[evals.yml](.github/workflows/evals.yml) is manual only (`workflow_dispatch`), because the evals call the real `claude` CLI and spend API budget. See [Evals](#evals) for the harness and [skills/fix-code/evals/README.md](skills/fix-code/evals/README.md) for operating instructions and the check catalog.

- **Inputs:** `scenarios` (comma-separated ids or `all`), `variant` (`skill`, `baseline`, `both`), `model` (coordinator, default `opus`; a warning is raised for haiku or sonnet names because the coordinator check needs an architect-class model), `implementer_model`, `runs` (1 to 10 per scenario and variant), `budget_usd` (above 0, at most 50; default 2), `timeout_min` (5 to 50; default 40), `claude_code_version` (`latest` or a version).
- **Jobs:** `plan` validates every input with `skills/fix-code/evals/local.py --matrix` before anything is installed or spent and emits the job matrix (and a plan summary); `eval` runs one matrix entry per job (Python 3.12, Node 22, `npm install -g @anthropic-ai/claude-code@<version>`, a placeholder git identity, `run.py --confirm-bypass` with `--runs 1` and a per-run results file; `max-parallel: 5`, 60-minute job timeout, `fail-fast: false`) and uploads its `results/` as an artifact; `summary` (always runs) downloads all artifacts and appends `summarize.py` output to the job summary.
- **Secrets and safety:** the job needs the `ANTHROPIC_API_KEY` repository secret and fails with an error when it is empty. Checkout uses `persist-credentials: false` because the agent runs with bypassed permissions and must not receive a push-capable token. A concurrency group `fix-code-evals` (no cancellation) serializes workflow runs.

### Running the suites locally

From the repository root, with Python 3.12 and Node 22:

```bash
# bridge packages (repeat for each package under bridge/)
cd bridge/slack-bridge-core && npm ci && npm run check && npm test
# Python suites (each file is a standalone unittest script)
python3 skills/fix-code/scripts/test_git_guard.py
python3 skills/fix-code/scripts/test_git_guard_units.py
python3 skills/fix-code/evals/test_checks.py   # likewise test_sandbox, test_grade, test_grade_policy, test_run, test_process, test_local, test_summarize
python3 skills/plan-code/scripts/test_pm.py    # likewise test_pm_stop, test_pm_review, test_profile_scan
python3 scripts/test_install_skills.py
python3 scripts/test_clean_worktrees.py
# skill frontmatter
scripts/validate-skills.sh
```

[validate-skills.sh](scripts/validate-skills.sh) is local only (see [Scripts](#scripts)). There is no linter or formatter configuration in the repository.

### Relevant files

- [ci.yml](.github/workflows/ci.yml): the CI jobs above.
- [evals.yml](.github/workflows/evals.yml): the manual eval workflow.
- [validate-skills.sh](scripts/validate-skills.sh): local frontmatter validation.

## Security and private data

**Trust model.** The bridge is a tool for trusted users of one coding account, not a multi-tenant sandbox. Allowlists come from local configuration, never from Slack text; Slack requests supply only the task. The provider sandbox settings, the Git guard and the read-only checks detect or limit violations but are not an OS-level isolation boundary. Details and caveats are in [Security boundaries](#security-boundaries) and [Providers and read-only enforcement](#providers-and-read-only-enforcement).

**Secrets handling.**

- Slack tokens (`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`) come from the environment or a `.env` beside the config (mode 0600); they are never forwarded to provider CLIs.
- Provider and `gh`/`git` child processes get an environment allowlist; the GitHub token reaches only `gh` and `git`, read from `githubTokenFile` on every spawn when configured. Credentials in errors and logs pass through `redactSecrets`.
- No secret values are stored in the SQLite database. The state directory is mode 0700 and its files 0600.
- In cloud deployments the secrets live in a cloud secret store (Azure Key Vault in the worked example), are fetched at service start by `fetch-secrets.sh` into a tmpfs directory and passed to the unit as an `EnvironmentFile`; `azure-up.sh` pipes them to `az` and never puts them on a command line. See [Cloud deployment](#cloud-deployment).
- Config files in the repository are examples with placeholders; real `config.json`, `.env` and `azure.env` files are not committed.

**Private data in the repository.** [CONTRIBUTING.md](CONTRIBUTING.md) requires examples to be generic or clearly labeled as project-specific, and private paths, itineraries, media and personal information to be removed before publishing. Project footage, proxies, render outputs and personal production records stay outside this repository ([README.md](README.md)). Plans and the plan-code profile live under `~/.config/plan-code/`, not in a repository, and the profile is never committed or pasted into pull requests.
