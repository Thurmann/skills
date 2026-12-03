"""Find and read a run's session transcript, and the subagents it spawned."""
import json
from pathlib import Path
import re

SPAWN_TOOLS = ('Agent', 'Task')
# The role keywords, most specific first; the one appearing earliest in the text wins.
ROLES = {'precheck': r'precheck|classif', 'architect': r'architect|\bplan',
         'reviewer': r'review', 'tester': r'test',
         'implementer': r'implement|\bbuild|\bcod(e|ing)\b'}


def find_transcript(projects_root, session_id):
    """The session's JSONL under projects_root, whatever its project folder is called."""
    if not session_id or not Path(projects_root).is_dir():
        return None
    found = sorted(Path(projects_root).glob('*/' + session_id + '.jsonl'))
    return found[0] if found else None


def read_entries(path):
    entries = []
    for line in Path(path).read_text().splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def content_items(entry):
    message = entry.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    return [item for item in content or [] if isinstance(item, dict)]


def spawns(entries):
    """Subagent spawns (tool_use Agent/Task) as dicts with description, prompt and model."""
    found, seen = [], set()
    for entry in entries:
        for item in content_items(entry):
            arguments = item.get('input')
            if item.get('type') == 'tool_use' and item.get('name') in SPAWN_TOOLS \
                    and isinstance(arguments, dict) and item.get('id', id(item)) not in seen:
                # Real transcripts can log one tool call in several entries.
                seen.add(item.get('id', id(item)))
                found.append({'description': str(arguments.get('description') or ''),
                              'prompt': str(arguments.get('prompt') or ''),
                              'model': arguments.get('model') or None})
    return found


def main_model(entries):
    for entry in entries:
        message = entry.get('message')
        if isinstance(message, dict) and message.get('model'):
            return message['model']
    return None


def read_metas(transcript, session_id):
    folder = Path(transcript).parent / session_id / 'subagents'
    metas = []
    for path in sorted(folder.glob('*.meta.json')):
        try:
            data = json.loads(path.read_text())
        except ValueError:
            continue
        if isinstance(data, dict):
            metas.append(data)
    return metas


def subagents(transcript, session_id):
    """Spawns from the transcript; metadata fills in models and adds agents it did not show."""
    agents = spawns(read_entries(transcript))
    for meta in read_metas(transcript, session_id):
        description = str(meta.get('description') or '')
        known = [agent for agent in agents if agent['description'] == description]
        if not known:
            agents.append({'description': description, 'prompt': '',
                           'model': meta.get('model') or None})
        elif not known[0]['model']:
            known[0]['model'] = meta.get('model') or None
    return agents


def role_of(agent):
    """The first role keyword in the description, else in the start of the prompt."""
    for text in (agent['description'], agent['prompt'][:300]):
        hits = {name: match.start() for name, pattern in ROLES.items()
                if (match := re.search(pattern, text, re.IGNORECASE))}
        if hits:
            return min(hits, key=hits.get)
    return 'other'
