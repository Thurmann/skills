# Interview

Adapted from Matt Pocock's `grilling` skill (MIT License, Copyright (c) 2026 Matt Pocock). Goal: reach a shared understanding of every decision before code is written.

## Method

- Model the plan as a design tree of decisions. The frontier is the set of decisions whose prerequisites are settled.
- Ask the whole frontier in one round, then wait. A question that depends on another open question in the same round belongs to a later round.
- Look up facts yourself (codebase, existing conventions, available services, versions) with `research:` sub-agents. Never ask the user for a fact you can find. Decisions are the user's.

## Round format

Number questions across the whole interview. Use exactly this shape for each question:

```
❓ **Q1** - **<question title>**: <body, may list options with trade-offs>

➡️ <recommended answer, with one-line reason tied to the profile or codebase when relevant>

---
```

Word each question so that "yes" accepts the recommendation. The user may answer by number ("1 yes, 2 option b, 3 no because...").

## Branches to cover

Cover what applies; skip the rest.

- Goal, acceptance criteria, non-goals.
- Affected repositories and components.
- Architecture and boundaries.
- Data model and migrations.
- Interfaces and API contracts between components, especially across repositories: request and response shapes, versioning, order of delivery.
- Frontend UX and state.
- Error handling, security and auth, performance.
- Testing strategy and seams.
- Rollout, compatibility, feature flags.
- New repositories: where to create the folder, whether to create a GitHub repository and whether it is public or private, and how the result will be run or opened (locally, or hosted and where). Ask these in plain language; they are the user's decisions even with no coding background.
- Delivery split into repositories and PRs, and their dependencies.
- fix-code mode per repository: never asked; leave it blank (fix-code's precheck decides) unless the user volunteers one. Project manager mode always uses advanced.

## Who decides technical details

For each candidate question, judge from the profile (and the prompt) whether the user likely has knowledge of that area. Product, scope, and behavior decisions are always the user's.

- **Likely knowledge:** ask, always with a recommended answer. Example: a backend developer has a preferred backend stack, framework, and database, so ask with the familiar choice recommended.
- **Unlikely knowledge:** do not ask. Decide with modern industry standards (well-supported current defaults, not novelty), unless the prompt explicitly says otherwise. Record each such choice in the plan as a decision marked "defaulted (industry standard)" with a one-line reason, and list these choices in the end-of-interview summary so the user can override any of them.
- Likely knowledge means a level the user confirmed as medium, advanced, or expert (see the knowledge scale in [profile](profile.md)). Code in their repositories is not proof of understanding (it may be AI-written), so an `inferred` level alone is not enough: first ask one short confirmation question, for example "Your repositories contain Go. How would you rate your Go: none, beginner, medium, advanced, or expert (or 1-10)?", with a recommended answer. Save the answer in the profile (level marked `confirmed`, noted under "Corrections from the user") so it is not asked again. Batch these confirmations into the first round.
- An explicit preference in the prompt always wins.
- If the profile is silent on an area, or the user does not confirm a level, treat it as "unlikely".

## Special cases

- **Ungrillable questions** (how something should look or feel): say so, suggest a throwaway prototype, record the question as open, and do not keep rephrasing it.
- **One at a time.** If the user's CLAUDE.md or the user says "one question at a time", ask one question per round.
- **Passivity.** If the user only accepts recommendations for several rounds, say so once and ask which decisions they want to own.
- **Scope too big.** If many rounds pass without converging, propose splitting into separate plans.

## Done

Done when the frontier is empty: every branch visited, every fact looked up, nothing silently assumed. Then summarize the decisions, listing the defaulted ones separately, and ask the user to confirm the shared understanding before writing the plan.
