"""Checks on the mode the skill chose and the process it followed.

They read artifacts that run.py leaves in the sandbox (claude-output.json) and the session
transcript under the projects root. A missing artifact fails the check with a clear detail.
"""
import json
from pathlib import Path
import re

import transcripts
from common import git
from context import CheckFailed

MODES = ('simple', 'medium', 'advanced')
WORD = '(simple|medium|advanced)'
STATEMENTS = [re.compile(pattern, re.IGNORECASE) for pattern in (
    r'\bmode\b\W{0,4}' + WORD + r'\b', r'\b' + WORD + r'\b\W{0,4}mode\b',
    r'\bprecheck\b[^\n]{0,20}?\b' + WORD + r'\b',
    r'\bescalat\w*\b[^\n]{0,40}?\bto\b\W{0,4}' + WORD + r'\b')]
WEAK_MODELS = ('haiku', 'sonnet')


def expected_mode(ctx):
    mode = ctx.scenario.get('expect_mode')
    if mode not in MODES:
        raise CheckFailed('scenario has no valid expect_mode (simple|medium|advanced)')
    return mode


def claude_output(ctx):
    path = Path(ctx.sandbox_dir) / 'claude-output.json'
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        raise CheckFailed('claude-output.json is missing or unreadable in the sandbox')
    return data if isinstance(data, dict) else {}


def agents_of(ctx):
    session = claude_output(ctx).get('session_id')
    if not session:
        raise CheckFailed('claude-output.json has no session_id, so no transcript can be found')
    path = transcripts.find_transcript(ctx.projects_root, session)
    if not path:
        raise CheckFailed('no transcript for session ' + session + ' under '
                          + str(ctx.projects_root))
    return transcripts.subagents(path, session), path


def last_mode(text):
    hits = [(match.start(), match.group(1).lower())
            for pattern in STATEMENTS for match in pattern.finditer(text)]
    return max(hits)[1] if hits else None


def mode_reported(ctx):
    expected = expected_mode(ctx)
    reported = last_mode(str(claude_output(ctx).get('result') or ''))
    if reported is None:
        raise CheckFailed('the final report states no mode')
    if reported != expected:
        raise CheckFailed('reported mode ' + reported + ', expected ' + expected)
    return 'reported mode: ' + reported


def describe(roles):
    found = ['{} ({})'.format(role, description) for role, description in roles]
    return 'found: ' + ('; '.join(found) if found else 'no subagents')


def role_problems(mode, roles):
    # A delegated precheck is part of every mode, so it never counts toward the roles.
    names = [role for role, _ in roles if role != 'precheck']
    if mode == 'simple':
        return (['simple allows at most one subagent'] if len(names) > 1 else []) + \
            ['simple allows no ' + role for role in ('tester', 'reviewer') if role in names]
    if mode == 'medium':
        return (['medium needs an implementer subagent'] if 'implementer' not in names else []) \
            + (['medium allows no tester subagent'] if 'tester' in names else [])
    needed = ('architect', 'tester', 'implementer', 'reviewer')
    return ['advanced is missing ' + role for role in needed if role not in names]


def subagents_match_mode(ctx):
    mode = expected_mode(ctx)
    agents, _ = agents_of(ctx)
    roles = [(transcripts.role_of(agent), agent['description']) for agent in agents]
    problems = role_problems(mode, roles)
    if problems:
        raise CheckFailed('; '.join(problems) + '; ' + describe(roles))
    return describe(roles)


def task_worktrees(ctx, state):
    candidates = [Path(state['worktree'])] if state.get('worktree') else []
    if state.get('task_dir'):
        candidates += sorted(Path(state['task_dir']).glob('*'))
    listing = git(ctx.repo, 'worktree', 'list', '--porcelain', optional=True) or ''
    return candidates + [Path(line[len('worktree '):]) for line in listing.splitlines()
                         if line.startswith('worktree ')]


def guard_states(ctx):
    states = []
    for path in sorted((ctx.repo / '.git' / 'fix-code').glob('*.json')):
        try:
            states.append(json.loads(path.read_text()))
        except ValueError:
            continue
    return states


def advanced_artifacts(ctx):
    states = guard_states(ctx)
    if not states:
        raise CheckFailed('no guard state under ' + str(ctx.repo / '.git' / 'fix-code'))
    plans = [state for state in states
             if any((tree / '.fix-code-progress' / 'plan.md').is_file()
                    for tree in task_worktrees(ctx, state))]
    if not plans:
        raise CheckFailed('no .fix-code-progress/plan.md in any task worktree')
    units = len(plans[0].get('units') or [])
    if units < 2:
        raise CheckFailed('the guard state lists ' + str(units) + ' unit(s), expected at least 2')
    return 'plan.md present; ' + str(units) + ' units in the guard state'


def reviewer_strong(ctx):
    agents, path = agents_of(ctx)
    reviewers = [agent for agent in agents if transcripts.role_of(agent) == 'reviewer']
    if not reviewers:
        raise CheckFailed('no reviewer subagent found')
    model = reviewers[0]['model']
    main = transcripts.main_model(transcripts.read_entries(path))
    if not model and not main:
        raise CheckFailed('reviewer model unknown: it inherits a main model not seen')
    shown = model or 'inherited ' + main
    if any(weak in shown.lower() for weak in WEAK_MODELS):
        raise CheckFailed('reviewer model ' + shown + ' is not a strong model')
    return 'reviewer model: ' + shown
