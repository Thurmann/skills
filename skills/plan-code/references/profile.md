# Profile

A local profile of the user's coding background, used to tailor questions and recommendations.

## When

- First run, when `~/.config/plan-code/profile.md` does not exist.
- Refresh when the file is older than 180 days (see `generated`) or the user asks.
- The user may edit the file at any time. Keep their corrections on refresh.

## Collect facts

Tell the user in one line what will be scanned, then run (in a background-capable Bash call if it is slow):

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
sources: <scan roots, GitHub yes/no, instruction files read>
---

# Profile

## Summary
<2-3 lines>

## Experience by area
- Frontend: <strong | working | new> - <evidence: repos, commit counts, years>
- Backend: ...
- Infra / DevOps: ...
- Data: ...
- Mobile: ...
- Testing: ...

## Languages
<ranked, with rough weight>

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

Show a short summary and ask one round in the [interview](interview.md) format to correct levels and preferences. Then save the file. Keep it local: never commit, upload, or paste it into PRs.

## Use

As in SKILL.md step 0: recommend the familiar stack by default, skip basics in strong areas, explain trade-offs more where the user is new. An explicit answer always wins. The profile also gates technical questions: ask about areas where the user is strong or working, and default areas that are new or missing from the profile to industry standards, recorded in the plan (see [interview](interview.md)).
