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
WORD = r'(simple|medium|advanced)\b'
GAP = r'[^\w\n]{0,8}?'  # Markdown and punctuation between a label and its value.
# Statements by priority: an escalation (the last one wins), then the first labelled
# statement ("Mode: X", "Precheck (note): X"), then the first "X mode".
ESCALATION = re.compile(r'\bescalat\w*\b[^\n]{0,60}?\bto\b' + GAP + WORD + r'|(?:\u2192|->)'
                        + GAP + WORD, re.IGNORECASE)
LABELLED = re.compile(r'\b(?:mode|precheck(?:\s+result)?)\b[*_`\s]*(?:\([^)\n]{0,40}\)[*_`\s]*)?'
                      r'[:=\u2010-\u2015-]' + GAP + WORD, re.IGNORECASE)
SUFFIXED = re.compile(r'\b' + WORD + r'[*_`]*\s+mode\b', re.IGNORECASE)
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


NEGATION = re.compile(r"\b(no|not|without|never|didn't|did not)\b[^.\n]{0,15}$", re.IGNORECASE)


def mode_in(text):
    """The mode a report states: a later escalation, else its first statement."""
    escalations = [(match.start(), next(group for group in match.groups() if group))
                   for match in ESCALATION.finditer(text)
                   if not NEGATION.search(text[max(0, match.start() - 25):match.start()])]
    if escalations:
        return max(escalations)[1].lower()
    for pattern in (LABELLED, SUFFIXED):
        match = pattern.search(text)
        if match:
            return match.group(1).lower()
    return None


def mode_reported(ctx):
    expected = expected_mode(ctx)
    reported = mode_in(str(claude_output(ctx).get('result') or ''))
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
    counted = [(role, text) for role, text in roles if role != 'precheck']
    names = [role for role, _ in counted]
    if mode == 'simple':
        return (['simple allows at most one subagent'] if len(names) > 1 else []) + \
            ['simple allows no ' + role for role in ('tester', 'reviewer') if role in names]
    if mode == 'medium':
        # The coordinator may edit itself; only an architect that diagnoses is expected.
        planners = [text for role, text in counted
                    if role == 'architect' and 'diagnos' not in text.lower()]
        return (['medium allows no tester subagent'] if 'tester' in names else []) + \
            (['medium allows no architect subagent unless it diagnoses a failure']
             if planners else [])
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


def reviewer_model(agent, main):
    model = agent['model']
    if model:
        return model
    kind = agent.get('agent_type') or agent.get('subagent_type')
    if kind and kind != 'general-purpose':
        raise CheckFailed('reviewer model unknown: agent type ' + kind + ' names no model')
    if not main:
        raise CheckFailed('reviewer model unknown: it inherits a main model not seen')
    return 'inherited ' + main


def reviewer_strong(ctx):
    agents, path = agents_of(ctx)
    reviewers = [agent for agent in agents if transcripts.role_of(agent) == 'reviewer']
    if not reviewers:
        raise CheckFailed('no reviewer subagent found')
    main = transcripts.main_model(transcripts.read_entries(path))
    models = [reviewer_model(agent, main) for agent in reviewers]
    for model in models:
        if any(weak in model.lower() for weak in WEAK_MODELS):
            raise CheckFailed('reviewer model ' + model + ' is not a strong model')
    return 'reviewer model: ' + ', '.join(models)
