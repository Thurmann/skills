# Profile

A local profile of the user's coding background, used to tailor questions and recommendations.

## When

- First run, when `~/.config/plan-code/profile.md` does not exist.
- Refresh when the file is older than 180 days (see `generated`) or the user asks. A due refresh first asks one line, worded so "yes" accepts: "Refresh your profile now (same scope: <saved scan choice>)?" (with `no-background`: "Still no coding background?"). Yes: rescan with the saved scope, keep every `confirmed` level, and ask one round only about areas or languages that are new or whose evidence changed notably. No: keep the profile and ask again in 30 days (set `refresh_after` in the front matter).
- The user may edit the file at any time. Keep their corrections on refresh.

## Ask for consent first

Never scan before the user agrees. Ask one question in the [interview](interview.md) format, naming what each option reads. It is the only question in its round, except the folder question below:

- **Local and GitHub** (recommended): Git metadata and root-level manifests of the local repositories, installed toolchains, workflow preferences in `~/.claude/CLAUDE.md` and `AGENTS.md`, which editor or IDE config folders exist, and the user's own GitHub profile and repository languages via their authenticated `gh`.
- **Local only**: the same without GitHub (run the scan without `--github`).
- **None**: nothing is scanned; build the profile from the self-report interview below.
- **No coding background**: nothing is scanned and no further profile questions are asked. Save a minimal profile with `background: none` and every area and language at `none` (confirmed). In plans, every technical detail is then defaulted to industry standards, and questions stay about product, scope, and behavior, in plain language without jargon.

Record the choice as `scan` in the profile's front matter and reuse it on refresh without asking again, unless the user asks to change it. If `~/workspace` does not exist, ask in the same round which folders hold their code, in case the user picks a scan.

## Knowledge scale

Every level uses one scale: **none, beginner, medium, advanced, expert**. The user may answer with 1-10 instead; map it as 1-3 beginner, 4-6 medium, 7-8 advanced, 9-10 expert (0 or "never used" is none), and store the word with the number, for example `advanced (7)`. State the scale, including the 1-10 option, in every question that asks for a level. `unknown` is only for areas nobody has rated yet.

## Self-report interview (scan "None")

With no scan there is no evidence, so ask more. Use rounds of at most five questions in the interview format. The recommendation cannot come from evidence, so offer the common answer for the user's stated role and keep the question easy to answer with a level:

1. Role and years: what they mainly do (frontend, backend, full stack, infra, data, mobile, other) and roughly how long they have written code.
2. Level per area, on the knowledge scale, for frontend, backend, infra/DevOps, data, mobile, and testing.
3. Languages: the ones they can read and write without help, each with a level on the knowledge scale.
4. Frameworks, databases, and cloud or hosting platforms they know well enough to choose between.
5. Preferred stack per area they rated medium or above (the default to recommend later).
6. Workflow preferences: testing habits, Git and review rules, editor, package managers.
7. Areas they want explained in more depth, and areas where they want plan-code to just pick the standard.

Mark every answer `confirmed`, since it came from the user. Skip follow-ups the earlier answers make irrelevant (no stack question for an area rated none or beginner).

## Collect facts (scan "Local and GitHub" or "Local only")

Run (in a background-capable Bash call if it is slow), with `--github` only for "Local and GitHub":

```
python3 <skill>/scripts/profile_scan.py --github
```

Options: `--root DIR` (repeatable; default `~/workspace`, else `~`; when `~/workspace` does not exist, prefer asking the user which folders hold their code and pass them with `--root`; the fallback to `~` skips the macOS privacy-protected and irrelevant top-level folders Library, Applications, Desktop, Documents, Downloads, Movies, Music, Pictures, Public), `--email EMAIL` (extra commit emails, repeatable), `--max-depth N` (default 3), `--max-commits N` (default 500, applied per repository). The `--github` part uses the user's authenticated `gh`, for the user's own profile only.

Output is one JSON object: `generated_at`; `identity` (`name`, `emails`); `roots`; `repos` (per repository: `path`, `authored_commits`, `first_authored`, `last_authored`, `languages`, `frameworks`), sorted by authored commits; aggregate `languages` (file touches by language) and `frameworks` (number of repositories); `toolchains` (tool to version line); `github` (`login`, `name`, `created_at`, `public_repos`, `repo_count`, `repo_languages`, or `{"error": ...}`, or null without `--github`). Identity emails come from the global `user.email`, then `--email`, then each scanned repository's effective `user.email` (so per-repository or included Git identities count). Only when none is found does it exit 2: ask the user for one and pass `--email`.

The scan reads only git metadata and root-level manifests (`package.json`, `pyproject.toml`, `requirements.txt`, `go.mod`, `Cargo.toml`, `pom.xml`, Gradle files, `Gemfile`, Docker and CI files). It never reads shell history, `.env` files, `.ssh`, credentials, keychains, or other file contents. Do not read them yourself either.

With either Local option, add a few cheap local signals the scan lacks, all named in the consent question: editor or IDE config presence (not contents), workflow preferences in `~/.claude/CLAUDE.md` or `AGENTS.md` (such as Git rules), and package managers in use.

## Synthesize `profile.md`

```markdown
---
generated: <YYYY-MM-DD>
scan: <local-and-github | local | none | no-background>
sources: <scan roots, GitHub yes/no, instruction files read>
---

# Profile

## Summary
<2-3 lines>

## Experience by area
- Frontend: <none | beginner | medium | advanced | expert | unknown> (<confirmed | inferred>) - <evidence: repos, commit counts, years>
- Backend: ...
- Infra / DevOps: ...
- Data: ...
- Mobile: ...
- Testing: ...

## Languages
<ranked, with rough weight; each with a level and (confirmed | inferred), as above>

## Frameworks and tools
## Toolchains installed
## Workflow preferences
<Git, testing, review habits found in instructions>

## Unknowns
## Corrections from the user
<kept across refreshes>
```

Derive years from the earliest `first_authored` across repositories or the GitHub `created_at`, whichever is earlier. Say "unknown" instead of guessing.

## Confirm and save

Code in the user's repositories or on GitHub shows exposure, not understanding: with AI assistants, people ship code in languages and frameworks they do not know well. So never set a level from the scan alone. (With "No coding background", skip this. With scan "None", the self-report interview already confirmed the levels: show the summary and save.) Write every level from evidence as `inferred`, show a short summary, and ask one round in the [interview](interview.md) format where the user rates their own knowledge of each area and main language on the knowledge scale (the recommendation is the evidence's guess, worded so "yes" accepts it). Mark each rated level `confirmed`; keep levels the user skips as `inferred`. Also ask about preferences. Then save the file. Keep it local: never commit, upload, or paste it into PRs.

## Use

As in SKILL.md step 0: recommend the familiar stack by default, skip basics in advanced and expert areas, explain trade-offs more at beginner level. An explicit answer always wins. The profile also gates technical questions: ask about areas the user confirmed as medium or above, and default areas at none, beginner, unknown, or missing to industry standards, recorded in the plan. An `inferred` level is only a hint: confirm it with the user before relying on it (see [interview](interview.md)).
