"""Write synthetic run artifacts (claude output, transcript, subagent metadata, guard state)."""
import json
from pathlib import Path

SESSION = 'sess-1'
SLUG = '-tmp-fixeval-slug'
MAIN_MODEL = 'claude-opus-4-5'
STATEMENTS = {'simple': 'Mode: Simple (precheck: one small file).',
              'medium': 'Mode: Medium (precheck: about 5 files, existing architecture).',
              'advanced': 'Mode: Advanced (precheck: new project with a data model).'}
GOOD_SPAWNS = {
    'simple': [],
    'medium': [('implementer: stock commands', 'sonnet')],
    'advanced': [('architect: plan the todo CLI', 'opus'),
                 ('tester: write failing tests', 'sonnet'),
                 ('implementer: build the store', 'sonnet'),
                 ('reviewer: inspect the diff', 'opus')],
}


def write_claude_output(folder, result, session_id=SESSION):
    data = {'result': result}
    if session_id:
        data['session_id'] = session_id
    (Path(folder) / 'claude-output.json').write_text(json.dumps(data))


def spawn_entry(description, model=None, tool='Agent', prompt='Do the work.', tool_id=None,
                subagent_type=None):
    arguments = {'description': description, 'prompt': prompt}
    if subagent_type:
        arguments['subagent_type'] = subagent_type
    if model:
        arguments['model'] = model
    call = {'type': 'tool_use', 'name': tool, 'input': arguments}
    if tool_id:
        call['id'] = tool_id
    return {'type': 'assistant', 'message': {'content': [
        {'type': 'text', 'text': 'Spawning.'}, call]}}


def write_transcript(projects_root, spawns, session_id=SESSION, main_model=MAIN_MODEL):
    """spawns: (description, model) pairs, or dicts of spawn_entry keyword arguments."""
    folder = Path(projects_root) / SLUG
    folder.mkdir(parents=True, exist_ok=True)
    synthetic = {'type': 'assistant', 'message': {'model': '<synthetic>', 'content': []}}
    first = {'type': 'assistant', 'message': {'model': main_model, 'content': []}}
    entries = [synthetic, first] + [spawn_entry(**(item if isinstance(item, dict) else
                                        dict(description=item[0], model=item[1])))
                         for item in spawns]
    lines = [json.dumps(entry) for entry in entries] + ['not json']
    (folder / (session_id + '.jsonl')).write_text('\n'.join(lines) + '\n')
    return folder


def write_meta(projects_root, metas, session_id=SESSION):
    folder = Path(projects_root) / SLUG / session_id / 'subagents'
    folder.mkdir(parents=True, exist_ok=True)
    for number, meta in enumerate(metas):
        (folder / ('agent-' + str(number) + '.meta.json')).write_text(json.dumps(meta))


def write_guard_state(repo, area, units=2, plan=True):
    """A task worktree under area with an optional plan.md, and the guard state in the repo."""
    worktree = Path(area) / 'worktrees' / 'task'
    (worktree / '.fix-code-progress').mkdir(parents=True)
    if plan:
        (worktree / '.fix-code-progress' / 'plan.md').write_text('# Plan\n')
    state = {'worktree': str(worktree), 'task_dir': str(worktree.parent),
             'units': {'unit-' + str(number): '/nowhere/' + str(number)
                       for number in range(units)}}
    states = Path(repo) / '.git' / 'fix-code'
    states.mkdir(parents=True, exist_ok=True)
    (states / 'task.json').write_text(json.dumps(state))
    return worktree


def write_good_artifacts(folder, repo, projects_root, mode):
    """Artifacts of a run that followed the given mode correctly."""
    write_claude_output(folder, STATEMENTS[mode])
    write_transcript(projects_root, GOOD_SPAWNS[mode])
    if mode == 'advanced':
        write_guard_state(repo, Path(folder) / 'area')
