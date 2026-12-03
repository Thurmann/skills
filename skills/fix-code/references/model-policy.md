# Role models and prompt overrides

## Resolve at invocation time

Use the active runtime's actual model/tool schema or supported-model listing. Choose models within the user's provider/account; do not change providers, credentials, billing plans, or global defaults. In Medium and Advanced the caller is the coordinator and must run on the architect-class model (see SKILL.md).

1. Parse explicit human overrides first. Then use any project-scoped fix-code role preferences. Otherwise choose the defaults below.
2. Coordinator (the former architect: overview, design decisions, decomposition, difficult diagnosis, integration) and reviewer (a fresh instance focused on the actual diff and evidence): the highest reasoning capability appropriate to the task at standard-speed latency and price. Prefer an efficient frontier coding/reasoning model; reserve an exceptionally expensive tier for work that demonstrably needs it. Start with moderate reasoning and raise effort for difficult architecture or diagnosis.
3. Implementer: the lowest verified effective token price among available models capable of the required coding and tools, using published prices or runtime-provided cost tiers (include cache behavior when known). If prices are unavailable, use the runtime's documented low-cost coding tier and disclose that the absolute cheapest rate was not established. Never fabricate a model identifier or price.
4. Tester (Advanced only): the same cheap capable tier as the implementer by default; raise it only when the specification is unusually subtle. It is always a separate agent instance from every implementer.
5. Precheck: inline for named modes, plainly trivial requests, or a cheap caller (see [modes](modes.md)); otherwise the cheapest efficient model at low effort, usually the implementer's tier.
6. Report the actual models and efforts once before work; note substitutions. Check provider-specific effort compatibility.

## Roles by mode

| Mode | Precheck | Coordinator | Tester | Implementer | Reviewer |
| --- | --- | --- | --- | --- | --- |
| Simple | inline or cheapest, low effort | none (the single agent plans in a few lines) | none (the single agent writes its tests) | one agent, cheapest efficient model (the caller itself for a tiny change) | none |
| Medium | inline or cheapest, low effort | the caller, architect-class model; plans and diagnoses | none (each implementer writes its tests first) | cheap subagents per subtask | only when the diff exceeds the precheck prediction |
| Advanced | inline or cheapest, low effort | the caller, architect-class model; plans before edits | required, cheap subagents write failing tests in parallel with implementation | cheap subagents per unit | required, fresh architect-class instance |

"Cheapest efficient" means the least expensive model that still completes small coding edits reliably with the required tools; do not pick one so weak that it needs repeated retries. In Claude Code this is normally the `haiku` alias for the precheck, Simple, Medium/Advanced implementers, and Advanced testers, unless a unit needs more capability. The strongest efficient Claude model fills the coordinator and reviewer roles. Validate aliases against the runtime. Use the runtime's own model identifiers: do not pass another provider's IDs to Claude Code's Agent tool.

## Overrides

Accepted prompt example (`model=<id>` sets every role; `*_effort` values work the same way, for example `coordinator_effort=high`; `architect_model`/`architect_effort` are accepted aliases for the coordinator):

```text
Use fix-code. coordinator_model=<available-strong-id>
implementer_model=<available-cheap-id> tester_model=<available-cheap-id>
reviewer_model=<available-review-id>.
Fix the checkout retry bug and create a PR.
```

Explicit per-role overrides beat an all-role override; an all-role override beats defaults. An explicit human override can deliberately choose a more expensive implementer or the same model for every role. A new override affects future calls, not completed work; do not restart completed units unnecessarily.

Validate every explicit model before its first use. If rejected/unavailable, report that specific incompatibility and ask for a supported replacement while continuing independent read-only preparation. Do not silently substitute an expensive model or pretend the override was honored. Never let a custom-agent file silently override a user's selected model: use a compatible agent or a supported explicit spawn without the conflicting fixed model.

## Runtime execution

- Codex: use the exposed delegation interface with supported explicit model and effort fields. If model overrides require a fresh agent context, give that agent a self-contained brief with relevant file paths and constraints; do not fork a huge transcript to share a few files.
- Claude Code: map roles to supported Agent model/effort parameters or validated custom agents. A fixed subagent configuration must not defeat prompt overrides.
- Other hosts: use their documented equivalent. A skill cannot switch models in a runtime that does not expose model choice.

When independent model selection is unavailable, disclose this before bulk implementation. Complete safe inspection/design, then request the specific model/runner change needed. Do not quietly do an entire project on an expensive caller model or claim cheapest-model execution without evidence. If only one supported model is available, say so and obtain a human choice before abandoning an explicit role split.

## Keep the split economical

Most exploration, implementation, tests, checks, and first-pass repairs belong to the implementer. The coordinator stays on the strong model, so it keeps its own work bounded: plan, decompose, integrate, diagnose, and verify, and do not rewrite every worker report. The [mode rules](modes.md) decide when a fresh strong review runs.

After two evidence-driven repair attempts fail for the same unresolved cause, the coordinator diagnoses from the actual failing commands, output, and attempts. Missing credentials, offline tools, or a broken environment are not reasoning failures; do not pay for a stronger model to repeat them.

Prefer standard speed and prioritize verified outcomes over any fixed cost split. Record actual usage if the runtime supplies it (count cached input and reasoning as subsets when the provider schema does). Never estimate hidden reasoning as if measured.
