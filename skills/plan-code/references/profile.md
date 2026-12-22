# Profile

A local profile of the user's coding background, used to tailor questions and recommendations.

## When

- First run, when `~/.config/plan-code/profile.md` does not exist.
- Refresh when the file is older than 180 days (see `generated`) or the user asks.
- The user may edit the file at any time. Keep their corrections on refresh.

## Ask for consent first

Never scan before the user agrees. Ask one question in the [interview](interview.md) format, alone in its round, naming what each option reads:

- **Local and GitHub** (recommended): Git metadata and root-level manifests of the local repositories, installed toolchains, and the user's own GitHub profile and repository languages via their authenticated `gh`.
- **Local only**: the same without GitHub (run the scan without `--github`).
- **None**: nothing is scanned; build the profile from the self-report interview below.

Record the choice as `scan` in the profile's front matter and reuse it on refresh without asking again, unless the user asks to change it. If the user picks a scan but `~/workspace` does not exist, ask which folders hold their code in the same round.

## Self-report interview (scan "None")

With no scan there is no evidence, so ask more. Use rounds of at most five questions in the interview format. The recommendation cannot come from evidence, so offer the common answer for the user's stated role and keep the question easy to answer with a level:

1. Role and years: what they mainly do (frontend, backend, full stack, infra, data, mobile, other) and roughly how long they have written code.
2. Level per area: strong, working, new, or none, for frontend, backend, infra/DevOps, data, mobile, and testing.
3. Languages: the ones they can read and write without help, each with a level.
4. Frameworks, databases, and cloud or hosting platforms they know well enough to choose between.
5. Preferred stack per area they rated strong or working (the default to recommend later).
6. Workflow preferences: testing habits, Git and review rules, editor, package managers.
7. Areas they want explained in more depth, and areas where they want plan-code to just pick the standard.

Mark every answer `confirmed`, since it came from the user. Skip follow-ups the earlier answers make irrelevant (no stack question for an area rated new or none).

## Collect facts (scan "Local and GitHub" or "Local only")

Run (in a background-capable Bash call if it is slow), with `--github` only for "Local and GitHub":

```
python3 <skill>/scripts/profile_scan.py --github
```

Options: `--root DIR` (repeatable; default `~/workspace`, else `~`; when `~/workspace` does not exist, prefer asking the user which folders hold their code and pass them with `--root`; the fallback to `~` skips the macOS privacy-protected and irrelevant top-level folders Library, Applications, Desktop, Documents, Downloads, Movies, Music, Pictures, Public), `--email EMAIL` (extra commit emails, repeatable), `--max-depth N` (default 3), `--max-commits N` (default 500, applied per repository). The `--github` part uses the user's authenticated `gh`, for the user's own profile only.

Output is one JSON object: `generated_at`; `identity` (`name`, `emails`); `roots`; `repos` (per repository: `path`, `authored_commits`, `first_authored`, `last_authored`, `languages`, `frameworks`), sorted by authored commits; aggregate `languages` (file touches by language) and `frameworks` (number of repositories); `toolchains` (tool to version line); `github` (`login`, `name`, `created_at`, `public_repos`, `repo_count`, `repo_languages`, or `{"error": ...}`, or null without `--github`). Identity emails come from the global `user.email`, then `--email`, then each scanned repository's effective `user.email` (so per-repository or included Git identities count). Only when none is found does it exit 2: ask the user for one and pass `--email`.

The scan reads only git metadata and root-level manifests (`package.json`, `pyproject.toml`, `requirements.txt`, `go.mod`, `Cargo.toml`, `pom.xml`, Gradle files, `Gemfile`, Docker and CI files). It never reads shell history, `.env` files, `.ssh`, credentials, keychains, or other file contents. Do not read them yourself either.

Optionally add a few cheap local signals the scan lacks: editor or IDE config presence, workflow preferences in `~/.claude/CLAUDE.md` or `AGENTS.md` (such as Git rules), and package managers in use.

## Synthesize `profile.md`

```markdown
---
generated: <YYYY-MM-DD>
scan: <local-and-github | local | none>
sources: <scan roots, GitHub yes/no, instruction files read>
---

# Profile

## Summary
<2-3 lines>

## Experience by area
- Frontend: <strong | working | new | unknown> (<confirmed | inferred>) - <evidence: repos, commit counts, years>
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

Code in the user's repositories or on GitHub shows exposure, not understanding: with AI assistants, people ship code in languages and frameworks they do not know well. So never set a level from the scan alone. (With scan "None", the self-report interview already confirmed the levels: show the summary and save.) Write every level from evidence as `inferred`, show a short summary, and ask one round in the [interview](interview.md) format where the user rates their own knowledge of each area and main language (the recommendation is the evidence's guess, worded so "yes" accepts it). Mark each rated level `confirmed`; keep levels the user skips as `inferred`. Also ask about preferences. Then save the file. Keep it local: never commit, upload, or paste it into PRs.

## Use

As in SKILL.md step 0: recommend the familiar stack by default, skip basics in strong areas, explain trade-offs more where the user is new. An explicit answer always wins. The profile also gates technical questions: ask about areas the user confirmed as strong or working, and default areas that are new, unknown, or missing to industry standards, recorded in the plan. An `inferred` level is only a hint: confirm it with the user before relying on it (see [interview](interview.md)).
