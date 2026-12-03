# Code quality and conventions

Applies in every mode to new and changed code. Writers follow it; reviewers check the diff against it.

## Precedence

1. **Enforced repository rules win.** Linter, formatter, and type-checker configs that CI or the repository instructions run, plus explicit style rules in repository instructions (CLAUDE.md, AGENTS.md, CONTRIBUTING, style guides). Never break the build to meet a number below.
2. **Existing conventions for style.** Match the surrounding code's naming, formatting, file layout, idioms, error handling, logging, and test style when they are consistent. Where the codebase is inconsistent, follow the newer or majority pattern in the area being changed.
3. **Clean code standards for size and structure.** For function, class, and file size, parameter count, and responsibilities, prefer the standards below over the existing code's habits, even where the surrounding code is larger.

Scope still rules: apply these standards to the code you write or substantially change. Do not refactor untouched code just to meet them; a needed cleanup outside the request is a separate change (note it in the PR or report). If a change would push an existing function or file far past a limit, extract the new logic into its own unit instead of growing it further.

## Size and structure standards

| Code element | Clean code target | Upper limit | Principle |
| --- | --- | --- | --- |
| Line length | 80 characters | 120 characters | No horizontal scrolling; side-by-side diffs stay readable. |
| Function / method | 5-20 lines | 50 lines | Does one thing at a single level of abstraction. |
| Parameters | 0-2 | 3 | Group 3+ related parameters into a dedicated parameter/config object. |
| Class | ~100 lines | 200-300 lines | Measured by responsibilities (Single Responsibility Principle), not just lines. |
| File | 50-100 lines | 200-500 lines | Most files stay under about 100-130 lines regardless of project size. |

Aim for the target. Exceeding the target is acceptable when splitting would hurt clarity (for example, a flat lookup table, a declarative config, or generated code). Exceeding the upper limit needs a concrete reason stated in the PR. A repository formatter's line length replaces the line-length row.

## Clean code rules

- **Names reveal intent.** Use the domain's vocabulary and the repository's casing conventions. Name functions for what they do (verbs), values for what they hold (nouns), and booleans as predicates (`isReady`, `hasAccess`). Avoid unclear abbreviations, numbered names (`data2`), and misleading names. Consistent names: one word per concept.
- **One responsibility per unit.** Separate decisions from I/O, and keep each function at one level of abstraction. Prefer small composed functions over deep nesting; use early returns over nested conditionals.
- **No duplication.** Reuse existing helpers before adding new ones; extract shared logic rather than copy it.
- **No dead code.** Do not leave commented-out code, unused imports, variables, parameters, or unreachable branches. Do not add speculative options or abstractions the task does not need.
- **No magic values.** Name meaningful constants. Keep configuration out of logic.
- **Explicit errors.** Handle or propagate errors deliberately in the repository's style; never swallow them silently. Validate at boundaries.
- **Comments explain why, not what.** Prefer clearer code over a comment that restates it. Keep public-interface docs in the repository's established format.
- **Tests are code too.** Test names describe the behavior; one behavior per test; arrange/act/assert stays readable; no logic that could itself be wrong (loops, conditionals) where a plain case will do.
- **Mock only at system boundaries.** Mock network and external services, the clock, randomness, and sometimes the filesystem or database. Never mock the repository's own modules.
- **Tests check behavior, not internals.** Test through public interfaces at the seams the plan names, with expected values from the specification or a known-good literal (see the test-first gate in SKILL.md).

## Conventions brief (Medium and Advanced)

Before implementation, the coordinator (Medium) or the architect (Advanced) inspects the existing codebase and writes a short conventions brief into the plan: the enforced tools and their settings, the naming and layout patterns in the areas being changed, the test framework and test style, and where the clean code standards above will apply over existing habits. Every tester and implementer brief includes this conventions brief, so cheap workers do not each rediscover it. In Simple mode, the single agent glances at neighboring code and applies the same precedence without writing a brief.
